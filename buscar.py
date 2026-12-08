import json
import math
import os
import re
import sys
import threading
from collections import defaultdict

import nltk

# stopwords en nltk_data/ del proyecto, se bajan la primera vez
RUTA_NLTK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "nltk_data")
nltk.data.path.insert(0, RUTA_NLTK)
if not os.path.isdir(os.path.join(RUTA_NLTK, "corpora", "stopwords")):
    nltk.download("stopwords", download_dir=RUTA_NLTK, quiet=True)

# copia del normalizar del indexador, si cambia alla hay que copiarlo
import normalizar as norm  # noqa: E402

IDIOMAS = ("es", "en", "pt", "otro")
MAGIA_DOCS = b"APATA3\x00\x00"
MAX_BYTES_VARINT = 5  # un int de 32 bits ocupa max 5 bytes


# varints y texto

def leerVarint(datos: bytes, posicion: int):
    # lee de bytes en memoria, devuelve (numero, siguiente posicion)
    resultado = 0
    desplazamiento = 0
    while True:
        byte = datos[posicion]
        posicion += 1
        resultado |= (byte & 0x7f) << desplazamiento
        if not byte & 0x80:
            return resultado, posicion
        desplazamiento += 7


def leerTexto(datos: bytes, posicion: int):
    largo, posicion = leerVarint(datos, posicion)
    texto = datos[posicion:posicion + largo].decode("utf-8", errors="replace")
    return texto, posicion + largo


# indice

class Indice:
    def __init__(self, rutaIndice: str):
        self.rutaIndice = rutaIndice
        self.lexico = {}   # termino -> (df, offset)
        self.docs = []     # docId -> dict con url, titulo, largo, idioma...
        self.stats = {}
        self.postings = None
        self.candado = threading.Lock()
        self.cargarIndice()

    def cargarIndice(self):
        with open(os.path.join(self.rutaIndice, "lexico.bin"), "rb") as archivo:
            datos = archivo.read()
        posicion = 0
        while posicion < len(datos):
            termino, posicion = leerTexto(datos, posicion)
            df, posicion = leerVarint(datos, posicion)
            offset, posicion = leerVarint(datos, posicion)
            self.lexico[termino] = (df, offset)

        with open(os.path.join(self.rutaIndice, "docs.bin"), "rb") as archivo:
            datos = archivo.read()
        if datos[:8] != MAGIA_DOCS:
            raise ValueError("docs.bin con formato desconocido (se esperaba APATA3)")
        cantidad, posicion = leerVarint(datos, 8)
        for _ in range(cantidad):
            url, posicion = leerTexto(datos, posicion)
            titulo, posicion = leerTexto(datos, posicion)
            fecha, posicion = leerTexto(datos, posicion)
            largo, posicion = leerVarint(datos, posicion)
            codigo = datos[posicion]
            posicion += 1
            relativa, posicion = leerTexto(datos, posicion)
            self.docs.append({
                "url": url, "titulo": titulo, "fecha": fecha,
                "largo": largo, "idioma": IDIOMAS[codigo],
                "relativa": relativa,
            })

        self.idiomaDoc = [doc["idioma"] for doc in self.docs]  # para filtrar postings rapido

        with open(os.path.join(self.rutaIndice, "stats.json"), encoding="utf-8") as archivo:
            self.stats = json.load(archivo)
        # mismas opciones con las que se indexo
        self.opciones = {**norm.opcionesDefault, **self.stats.get("opciones", {})}

        # abierto para hacer seek en cada consulta
        self.postings = open(os.path.join(self.rutaIndice, "postings.bin"), "rb")

    def leerPostings(self, termino: str) -> dict:
        # {docId: tf}, o {} si no esta
        if termino not in self.lexico:
            return {}
        df, offset = self.lexico[termino]
        # se lee la cota maxima (2 varints por par) y se decodifica en memoria
        # lock: el servidor atiende en hilos y comparten el mismo archivo
        with self.candado:
            self.postings.seek(offset)
            datos = self.postings.read(df * 2 * MAX_BYTES_VARINT)
        lista = {}
        posicion = 0
        docId = 0
        for _ in range(df):
            gap, posicion = leerVarint(datos, posicion)
            tf, posicion = leerVarint(datos, posicion)
            docId += gap  # delta
            lista[docId] = tf
        return lista

    def cerrar(self):
        if self.postings:
            self.postings.close()


# busqueda

K1 = 1.2                  # saturacion del tf
B = 0.75                  # castigo por largo del doc
PESO_TITULO = 0.5         # bono si los terminos estan en el titulo
CANDIDATOS_TITULO = 300   # cuantos de los mejores se revisan por titulo y url
# max de resultados por sitio, argenpress tiene muchas paginas de archivo diario
MAX_POR_SITIO = {"argenpress.info": 2}
# cada resultado repetido del mismo sitio vale un poco menos (como MMR)
DECAIMIENTO_SITIO = 0.85
# prior por forma de url (Kraaij et al. 2002): listados y wikis en otros idiomas valen menos
PRIOR_LISTADO = 0.5
PRIOR_OTRA_WIKI = 0.6
LISTADOS = re.compile(
    r"/(tags?|etiquetas?|category|categor(i|%c3%ad)as?|archives?|archivos?|page|pagina|search|label|authors?|autor)(/|$)"
    r"|[?&](s|q|page|paged)="
    r"|_archive\.html"
    r"|/\d{4}/\d{2}(/\d{2})?/?$"
    r"|/wiki/(category|categor(i|%c3%ad)a|special|especial|talk|discusi(o|%c3%b3)n|portal|plantilla|template|wikipedia|anexo):"
    r"|action=history|diff=|especial:diferencia",
    re.IGNORECASE,
)
# paginas de error que quedaron en la coleccion
TITULOS_ERROR = re.compile(r"p(a|á)gina no encontrada|page not found|not found|error 404|404 error", re.IGNORECASE)
WIKI_IDIOMA = re.compile(r"^([a-z\-]+)\.(m\.)?wikipedia\.org$")
WIKIS_PROPIAS = {"es", "en", "pt"}
# en la consulta se quita lo que sea stopword en cualquier idioma
STOPWORDS_CONSULTA = set().union(*norm.stopWordsPorIdioma.values())
ESPECIALES = re.compile(r"<num>|\d{4}-\d{2}-\d{2}|\d{4}-\d{4}")  # no se stemmean
RUTA_DICCIONARIO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "diccionario.txt")


# grupos: cada palabra o frase de la consulta es un grupo
# {idioma: alternativas}, cada alternativa es una tupla de terminos del indice
# que tienen que estar todos en el doc (una frase sin posiciones)

def superficie(texto: str, opciones: dict) -> list:
    # tokens sin stemming ni stopwords, solo fechas, siglas, numeros y acentos
    return norm.normalizarTexto(texto, {**opciones, "stemming": False, "stopwords": False})


def terminoIndice(token: str, idioma: str) -> str:
    # como quedo el token en el indice para un doc de ese idioma
    if idioma == "otro" or ESPECIALES.fullmatch(token):
        return token  # "otro" se indexa sin stemming
    return norm.stemmers[idioma].stem(token)


def grupoDe(expresiones: list) -> dict:
    # cada expresion se convierte con el stemmer y las stopwords de cada idioma
    grupo = {}
    for idioma in IDIOMAS:
        stop = norm.stopWordsPorIdioma.get(idioma, set())
        alternativas = set()
        for tokens in expresiones:
            terminos = tuple(sorted({terminoIndice(t, idioma) for t in tokens if t not in stop}))
            if terminos:
                alternativas.add(terminos)
        # si una alternativa contiene a otra sobra, la mas corta ya la cubre
        grupo[idioma] = tuple(sorted(
            a for a in alternativas
            if not any(b != a and set(b) <= set(a) for b in alternativas)
        ))
    return grupo


def cargarDiccionario(ruta: str, opciones: dict) -> dict:
    # primer token -> [(tokens de la frase, expresiones del concepto)], frases largas primero
    frases = defaultdict(list)
    if not os.path.isfile(ruta):
        return frases
    with open(ruta, encoding="utf-8") as archivo:
        for linea in archivo:
            linea = linea.split("#", 1)[0].strip()
            if not linea:
                continue
            expresiones = [tuple(superficie(e, opciones)) for e in linea.split("|")]
            expresiones = [e for e in expresiones if e]
            for e in expresiones:
                frases[e[0]].append((e, expresiones))
    for lista in frases.values():
        lista.sort(key=lambda x: -len(x[0]))
    return frases


diccionario = None  # se carga la primera vez que se usa


def gruposMonolingue(consulta: str, opciones: dict) -> list:
    # version vieja: toda la consulta con el stemmer de un solo idioma
    terminos = dict.fromkeys(t for t in norm.normalizarTexto(consulta, opciones) if t)
    return [{idioma: ((t,),) for idioma in IDIOMAS} for t in terminos]


def gruposMultilingue(consulta: str, opciones: dict, usarDiccionario: bool = True) -> list:
    # cada doc se indexo con el stemmer de su idioma, entonces la palabra
    # se stemmea igual que el doc: chile -> chil (es) y chile (en)
    # con diccionario las frases conocidas se traducen: golpe de estado -> coup
    global diccionario
    if usarDiccionario and diccionario is None:
        diccionario = cargarDiccionario(RUTA_DICCIONARIO, opciones)
    tokens = superficie(consulta, opciones)
    grupos = {}
    i = 0
    while i < len(tokens):
        frase = None
        if usarDiccionario:
            frase = next((f for f in diccionario.get(tokens[i], ())
                          if tuple(tokens[i:i + len(f[0])]) == f[0]), None)
        if frase:
            grupo = grupoDe(frase[1])
            i += len(frase[0])
        else:
            token = tokens[i]
            i += 1
            if not token or token in STOPWORDS_CONSULTA:
                continue
            grupo = grupoDe([(token,)])
        if any(grupo.values()):
            grupos[tuple(sorted(grupo.items()))] = grupo
    return list(grupos.values())


def postingsGrupo(indice: Indice, grupo: dict, cache: dict) -> dict:
    # {docId: tf}, cada doc cuenta solo con las alternativas de su idioma
    # tf de una frase = el menor tf de sus palabras, el del grupo = suma (Pirkola 1998)
    porAlternativa = defaultdict(set)
    for idioma, alternativas in grupo.items():
        for alternativa in alternativas:
            porAlternativa[alternativa].add(idioma)
    idiomaDoc = indice.idiomaDoc
    lista = defaultdict(int)
    for alternativa, idiomas in porAlternativa.items():
        listas = []
        for termino in alternativa:
            if termino not in cache:
                cache[termino] = indice.leerPostings(termino)
            listas.append(cache[termino])
        menor = min(listas, key=len)
        todos = len(idiomas) == len(IDIOMAS)
        for docId, tf in menor.items():
            if not todos and idiomaDoc[docId] not in idiomas:
                continue
            tf = min(tf, *(l.get(docId, 0) for l in listas))
            if tf:
                lista[docId] += tf
    return lista


def sitioDe(url: str) -> str:
    # host sin www, si es de archive.org el de la pagina guardada
    m = re.match(r"https?://web\.archive\.org/web/[^/]+/(.+)", url)
    if m:
        url = m.group(1)
    host = re.sub(r"^[a-z]+:/+", "", url.lower()).split("/", 1)[0].split(":", 1)[0]
    return host[4:] if host.startswith("www.") else host


def priorDoc(doc: dict) -> float:
    # prior por forma de url (y titulos de error)
    url = doc["url"]
    if LISTADOS.search(url) or TITULOS_ERROR.search(doc["titulo"]):
        return PRIOR_LISTADO
    m = WIKI_IDIOMA.match(sitioDe(url))
    if m and m.group(1) not in WIKIS_PROPIAS:
        return PRIOR_OTRA_WIKI
    return 1.0


def buscar(indice, consulta: str, topk: int = 10, multilingue: bool = True,
           usarDiccionario: bool = True, priores: bool = True, diversidad: bool = True):
    # bm25 con OR, devuelve (resultados, total, terminos)
    # TODO: NOT, frase exacta, filtros y snippets
    if getattr(indice, "esLucene", False):
        # el índice Lucene se busca con Lucene; el adaptador normaliza la
        # consulta y devuelve el mismo formato que este buscador
        return indice.buscar(consulta, topk)
    N = indice.stats["N"]
    avgdl = indice.stats["avgdl"]
    docs = indice.docs
    puntajes = defaultdict(float)

    # bm25 ya es OR, se quita si lo escriben
    consulta = re.sub(r"\s+OR\s+", " ", consulta, flags=re.IGNORECASE)
    if multilingue:
        grupos = gruposMultilingue(consulta, indice.opciones, usarDiccionario)
    else:
        grupos = gruposMonolingue(consulta, indice.opciones)
    terminos = ["/".join(dict.fromkeys(" ".join(a) for i, alts in g.items() if i != "otro" for a in alts))
                for g in grupos]

    coincidencias = defaultdict(int)  # docId -> grupos que tiene
    cache = {}  # postings ya leidos en esta consulta

    # cada grupo cuenta como un solo termino (Pirkola 1998)
    for grupo in grupos:
        lista = postingsGrupo(indice, grupo, cache)
        if not lista:
            continue
        df = len(lista)
        idf = math.log(1 + (N - df + 0.5) / (df + 0.5))
        for docId, tf in lista.items():
            normaLargo = K1 * (1 - B + B * docs[docId]["largo"] / avgdl)
            puntajes[docId] += idf * tf * (K1 + 1) / (tf + normaLargo)
            coincidencias[docId] += 1

    # coordinacion: premia tener todos los terminos, no repetir uno
    if len(grupos) > 1:
        for docId in puntajes:
            puntajes[docId] *= coincidencias[docId] / len(grupos)

    # bono por titulo y prior por url, solo a los primeros porque es caro
    candidatos = sorted(puntajes.items(), key=lambda x: -x[1])[:CANDIDATOS_TITULO]
    for docId, puntaje in candidatos:
        doc = docs[docId]
        titulo = set(norm.normalizarTexto(doc["titulo"], indice.opciones, doc["idioma"]))
        enTitulo = sum(1 for g in grupos if any(set(a) <= titulo for a in g[doc["idioma"]]))
        if enTitulo:
            puntaje *= 1 + PESO_TITULO * enTitulo / len(grupos)
        if priores:
            puntaje *= priorDoc(doc)
        puntajes[docId] = puntaje

    ordenados = sorted(puntajes.items(), key=lambda x: (-x[1], x[0]))

    # quitar duplicados por titulo (copias de archive.org, redirects de wiki)
    vistos = set()
    pozo = []  # (docId, puntaje, sitio)
    for docId, puntaje in ordenados:
        clave = docs[docId]["titulo"].strip().lower() or docId
        if clave in vistos:
            continue
        vistos.add(clave)
        pozo.append((docId, puntaje, sitioDe(docs[docId]["url"])))
        if len(pozo) == topk * 4 + 50:
            break

    # se elige de a uno el mejor, castigando sitios que ya salieron (Carbonell y Goldstein 1998)
    porSitio = defaultdict(int)
    mejores = []
    while pozo and len(mejores) < topk:
        elegido = None
        for i, (docId, puntaje, sitio) in enumerate(pozo):
            tope = next((n for s, n in MAX_POR_SITIO.items() if sitio == s or sitio.endswith("." + s)), None)
            if tope is not None and porSitio[sitio] >= tope:
                continue
            if diversidad:
                puntaje *= DECAIMIENTO_SITIO ** porSitio[sitio]
            if elegido is None or puntaje > elegido[1]:
                elegido = (i, puntaje)
        if elegido is None:
            break
        docId, _, sitio = pozo.pop(elegido[0])
        porSitio[sitio] += 1
        mejores.append((docId, elegido[1]))

    resultados = []
    for docId, puntaje in mejores:
        doc = docs[docId]
        resultados.append({
            "docId": docId,
            "puntaje": puntaje,
            "titulo": doc["titulo"] or doc["relativa"],
            "url": doc["url"],
            "idioma": doc["idioma"],
        })
    return resultados, len(puntajes), terminos


if __name__ == "__main__":
    # prueba: python buscar.py RUTA_INDICE "consulta"
    indice = Indice(sys.argv[1])
    resultados, total, terminos = buscar(indice, sys.argv[2])
    print(f"términos: {terminos}  |  {total} documentos coinciden")
    for r in resultados:
        print(f"{r['puntaje']:.3f}\t{r['url']}")
