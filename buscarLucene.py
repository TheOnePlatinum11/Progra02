import configparser
import glob
import json
import os
import re
import shutil
import subprocess
import sys

import normalizar as norm

RUTA_BASE = os.path.dirname(os.path.abspath(__file__))
RUTA_LUCENE = os.path.join(RUTA_BASE, "lucene")
RUTA_FUENTE = os.path.join(RUTA_LUCENE, "LuceneBridge.java")
RUTA_CLASES = os.path.join(RUTA_LUCENE, "build")
CLASE = "LuceneBridge"
TIMEOUT_BUSQUEDA = 60

# config del indexador que corresponde a cada variante en el nombre de la carpeta
CONFIGS_POR_NOMBRE = (
    ("sin-stemming", "indexer-sin-stemming.conf"),
    ("sin-tesauro", "indexer-sin-tesauro.conf"),
    ("lematizado", "indexer-lematizado.conf"),
)


def esIndiceLucene(ruta: str) -> bool:
    """Un directorio es un índice Lucene si tiene un archivo segments_*."""
    return os.path.isdir(ruta) and bool(glob.glob(os.path.join(ruta, "segments*")))


# ---------------------------------------------------------------------------
# JVM, javac y lucene-core
# ---------------------------------------------------------------------------

def _candidatos(nombre: str):
    vistos = set()

    def agregar(ruta):
        if ruta and ruta not in vistos and os.path.isfile(ruta):
            vistos.add(ruta)
            yield ruta

    entorno = os.environ.get("JAVA_HOME")
    if entorno:
        yield from agregar(os.path.join(entorno, "bin", nombre))
    yield from agregar(shutil.which(nombre))
    for patron in (
        os.path.expanduser("~/.local/jdk/*/bin/" + nombre),
        os.path.expanduser("~/.local/opt/*/bin/" + nombre),
        os.path.expanduser("~/.sdkman/candidates/java/*/bin/" + nombre),
        "/usr/lib/jvm/*/bin/" + nombre,
        "/usr/java/*/bin/" + nombre,
    ):
        for ruta in sorted(glob.glob(patron), reverse=True):
            yield from agregar(ruta)


def _buscarJava() -> str:
    for ruta in _candidatos("java"):
        return ruta
    raise RuntimeError(
        "No se encontró el ejecutable java. Lucene necesita un JRE/JDK 21+.")


def _buscarJavac():
    for ruta in _candidatos("javac"):
        return ruta
    return None


def _buscarLuceneJar() -> str:
    candidatos = []
    if os.environ.get("LUCENE_JAR"):
        candidatos.append(os.environ["LUCENE_JAR"])
    candidatos += sorted(glob.glob(os.path.join(RUTA_LUCENE, "lib", "lucene-core-*.jar")),
                         reverse=True)
    candidatos += sorted(glob.glob(os.path.expanduser(
        "~/.m2/repository/org/apache/lucene/lucene-core/*/lucene-core-*.jar")), reverse=True)
    candidatos += sorted(glob.glob(os.path.join(
        os.path.dirname(RUTA_BASE), "rit-indexador", "impLucene", "target", "lib",
        "lucene-core-*.jar")), reverse=True)
    for ruta in candidatos:
        if os.path.isfile(ruta):
            return ruta
    raise RuntimeError(
        "No se encontró lucene-core-*.jar. Copie el jar a lucene/lib/ o indique "
        "la ruta con la variable de entorno LUCENE_JAR.")


def _asegurarPuente():
    """Compila LuceneBridge.class si falta o si el .java es más nuevo."""
    os.makedirs(RUTA_CLASES, exist_ok=True)
    clase = os.path.join(RUTA_CLASES, CLASE + ".class")
    alDia = (os.path.isfile(clase)
             and os.path.getmtime(clase) >= os.path.getmtime(RUTA_FUENTE))
    if alDia:
        return
    javac = _buscarJavac()
    if not javac:
        if os.path.isfile(clase):
            return  # se puede usar la clase ya compilada
        raise RuntimeError(
            "Falta compilar lucene/LuceneBridge.java y no se encontró javac. "
            "Instale un JDK 21+ o ejecute lucene/compilar.sh.")
    jar = _buscarLuceneJar()
    orden = [javac, "-cp", jar, "-d", RUTA_CLASES, RUTA_FUENTE]
    proceso = subprocess.run(orden, capture_output=True, text=True)
    if proceso.returncode != 0:
        raise RuntimeError("No se pudo compilar LuceneBridge:\n" + proceso.stderr.strip())


# ---------------------------------------------------------------------------
# Configuración de normalización
# ---------------------------------------------------------------------------

def _configPorNombre(rutaIndice: str) -> str:
    nombre = os.path.basename(os.path.normpath(rutaIndice)).lower()
    for clave, archivo in CONFIGS_POR_NOMBRE:
        if clave in nombre:
            return os.path.join(RUTA_LUCENE, "config", archivo)
    return os.path.join(RUTA_LUCENE, "config", "indexer.conf")


def _lematizacionActiva(rutaConfig: str) -> bool:
    parser = configparser.ConfigParser()
    parser.read(rutaConfig, encoding="utf-8")
    return parser.getboolean("Normalizacion", "lematizacion", fallback=False)


def _resolverThesaurus(rutaConfig: str, rutaThesaurus):
    if rutaThesaurus:
        return os.path.abspath(rutaThesaurus)
    parser = configparser.ConfigParser()
    parser.read(rutaConfig, encoding="utf-8")
    ruta = parser.get("Thesaurus", "ruta", fallback="thesaurus.txt")
    if os.path.isabs(ruta):
        return ruta
    for base in (os.path.dirname(rutaConfig), RUTA_LUCENE, RUTA_BASE):
        candidato = os.path.abspath(os.path.join(base, ruta))
        if os.path.isfile(candidato):
            return candidato
    return os.path.abspath(os.path.join(RUTA_LUCENE, ruta))


# ---------------------------------------------------------------------------
# Índice
# ---------------------------------------------------------------------------

class DocsLucene:
    """Vista liviana de los metadatos: guarda listas y arma el dict al pedirlo.

    Un dict por cada uno de los 257k documentos ocupa cientos de MB; así solo
    se arman los pocos que la evaluación necesita.
    """

    __slots__ = ("titulos", "urls", "idiomas")

    def __init__(self, titulos, urls, idiomas):
        self.titulos = titulos
        self.urls = urls
        self.idiomas = idiomas

    def __len__(self):
        return len(self.titulos)

    def __getitem__(self, docId):
        return {"titulo": self.titulos[docId], "url": self.urls[docId],
                "idioma": self.idiomas[docId]}

    def __iter__(self):
        for docId in range(len(self)):
            yield self[docId]


class IndiceLucene:
    """Misma interfaz que buscar.Indice para que servidor y evaluación lo usen."""

    esLucene = True

    def __init__(self, rutaIndice: str, rutaConfig: str = None, rutaThesaurus: str = None):
        self.rutaIndice = os.path.abspath(rutaIndice)
        if not esIndiceLucene(self.rutaIndice):
            raise ValueError(f"{self.rutaIndice} no parece un índice Lucene")

        self.rutaConfig = os.path.abspath(rutaConfig) if rutaConfig else _configPorNombre(
            self.rutaIndice)
        if not os.path.isfile(self.rutaConfig):
            raise RuntimeError(f"No se encontró la configuración {self.rutaConfig}")
        if _lematizacionActiva(self.rutaConfig):
            raise RuntimeError(
                "Los índices Lucene con lematización no son compatibles: "
                "normalizar.py no tiene los diccionarios de lemas. Use un índice "
                "con stemming o sin stemming.")

        completa = norm.cargarConfiguracionCompleta(self.rutaConfig)
        self.opciones = completa["normalizacion"]
        self.rutaThesaurus = _resolverThesaurus(self.rutaConfig, rutaThesaurus)
        if self.opciones.get("thesaurus"):
            if os.path.isfile(self.rutaThesaurus):
                norm.cargarThesaurus(self.rutaThesaurus)
            else:
                print(f"aviso: no se encontró el tesauro {self.rutaThesaurus}; "
                      "las consultas pueden no coincidir con el índice", file=sys.stderr)

        self.java = _buscarJava()
        self.luceneJar = _buscarLuceneJar()
        _asegurarPuente()
        self.classpath = os.pathsep.join((RUTA_CLASES, self.luceneJar))

        self.docs = DocsLucene([], [], [])
        self.idiomaDoc = []
        self.lexico = {}
        self.stats = {}
        self.totalTerminos = 0
        self.cargarDocs()

    # -- carga de metadatos ------------------------------------------------

    def _comando(self, *argumentos):
        return [self.java, "-cp", self.classpath, CLASE, *argumentos]

    def cargarDocs(self):
        proceso = subprocess.Popen(
            self._comando("dump", self.rutaIndice),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", bufsize=1 << 16)

        cabecera = proceso.stdout.readline()
        if not cabecera:
            error = proceso.stderr.read()
            proceso.wait()
            raise RuntimeError("No se pudo leer el índice Lucene:\n" + error.strip())
        datos = json.loads(cabecera)
        total = datos["maxDoc"]
        self.totalTerminos = datos.get("terms", 0)

        titulos = [""] * total
        urls = [""] * total
        idiomas = ["otro"] * total
        for linea in proceso.stdout:
            if not linea.strip():
                continue
            doc = json.loads(linea)
            docId = doc["docId"]
            titulos[docId] = doc.get("titulo") or ""
            urls[docId] = doc.get("url") or ""
            idioma = doc.get("idioma")
            idiomas[docId] = idioma if idioma in ("es", "en", "pt") else "otro"

        proceso.wait()
        if proceso.returncode != 0:
            raise RuntimeError("Falló la lectura del índice Lucene:\n"
                               + proceso.stderr.read().strip())

        self.docs = DocsLucene(titulos, urls, idiomas)
        self.idiomaDoc = idiomas
        self.stats = {"N": datos["numDocs"], "avgdl": 1}

    # -- búsqueda ----------------------------------------------------------

    def normalizarConsulta(self, consulta: str):
        # igual que Buscador.java: los grupos se separan con OR y cada grupo se
        # convierte con la normalización con la que se indexó
        grupos = []
        for texto in re.split(r"\s+OR\s+", consulta, flags=re.IGNORECASE):
            tokens = list(dict.fromkeys(
                t for t in norm.normalizarTexto(texto, self.opciones) if t))
            if tokens:
                grupos.append(tokens)
        return grupos

    def buscar(self, consulta: str, topk: int = 10, **_):
        topk = max(1, min(int(topk), 50))
        grupos = self.normalizarConsulta(consulta)
        terminos = ["/".join(tokens) for tokens in grupos]
        if not grupos:
            return [], 0, terminos

        orden = self._comando("search", self.rutaIndice, str(topk),
                              *[" ".join(tokens) for tokens in grupos])
        proceso = subprocess.run(orden, capture_output=True, text=True,
                                 encoding="utf-8", timeout=TIMEOUT_BUSQUEDA)
        if proceso.returncode != 0:
            raise RuntimeError("Falló la búsqueda en Lucene:\n" + proceso.stderr.strip())
        respuesta = json.loads(proceso.stdout)

        resultados = []
        for hit in respuesta.get("hits", []):
            docId = hit["docId"]
            doc = self.docs[docId] if 0 <= docId < len(self.docs) else {}
            resultados.append({
                "docId": docId,
                "puntaje": float(hit.get("score", 0.0)),
                "titulo": hit.get("titulo") or hit.get("relativa")
                          or doc.get("titulo") or doc.get("relativa") or hit.get("url", ""),
                "url": hit.get("url") or doc.get("url", ""),
                "idioma": hit.get("idioma") or doc.get("idioma", "otro"),
            })
        return resultados, int(respuesta.get("total", 0)), terminos

    def cerrar(self):
        pass


if __name__ == "__main__":
    # prueba: python buscarLucene.py RUTA_INDICE "consulta" [config]
    indice = IndiceLucene(sys.argv[1], sys.argv[3] if len(sys.argv) > 3 else None)
    resultados, total, terminos = indice.buscar(sys.argv[2])
    print(f"términos: {terminos}  |  {total} documentos coinciden")
    for r in resultados:
        print(f"{r['puntaje']:.3f}\t{r['url']}")
