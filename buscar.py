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
CANDIDATOS_TITULO = 300   # cuantos de los mejores se revisan por titulo


def buscar(indice: Indice, consulta: str, topk: int = 10):
    # bm25 con OR, devuelve (resultados, total, terminos)
    # TODO: NOT, frase exacta, filtros y snippets
    N = indice.stats["N"]
    avgdl = indice.stats["avgdl"]
    docs = indice.docs
    puntajes = defaultdict(float)

    # bm25 ya es OR, se quita si lo escriben
    consulta = re.sub(r"\s+OR\s+", " ", consulta, flags=re.IGNORECASE)
    terminos = list(dict.fromkeys(t for t in norm.normalizarTexto(consulta, indice.opciones) if t))

    coincidencias = defaultdict(int)  # docId -> terminos que tiene

    for termino in terminos:
        lista = indice.leerPostings(termino)
        if not lista:
            continue
        df = len(lista)
        idf = math.log(1 + (N - df + 0.5) / (df + 0.5))
        for docId, tf in lista.items():
            normaLargo = K1 * (1 - B + B * docs[docId]["largo"] / avgdl)
            puntajes[docId] += idf * tf * (K1 + 1) / (tf + normaLargo)
            coincidencias[docId] += 1

    # coordinacion: premia tener todos los terminos, no repetir uno
    if len(terminos) > 1:
        for docId in puntajes:
            puntajes[docId] *= coincidencias[docId] / len(terminos)

    # bono por titulo, solo a los primeros porque normalizar es caro
    candidatos = sorted(puntajes.items(), key=lambda x: -x[1])[:CANDIDATOS_TITULO]
    consultaSet = set(terminos)
    for docId, puntaje in candidatos:
        doc = docs[docId]
        enTitulo = consultaSet & set(norm.normalizarTexto(doc["titulo"], indice.opciones, doc["idioma"]))
        if enTitulo:
            puntajes[docId] = puntaje * (1 + PESO_TITULO * len(enTitulo) / len(consultaSet))

    ordenados = sorted(puntajes.items(), key=lambda x: (-x[1], x[0]))

    # quitar duplicados por titulo (copias de archive.org, redirects de wiki)
    vistos = set()
    mejores = []
    for docId, puntaje in ordenados:
        clave = docs[docId]["titulo"].strip().lower() or docId
        if clave in vistos:
            continue
        vistos.add(clave)
        mejores.append((docId, puntaje))
        if len(mejores) == topk:
            break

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
