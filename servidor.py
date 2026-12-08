# uso: python servidor.py [--indice RUTA] [--config RUTA] [--thesaurus RUTA] [--puerto 8000]
# /api/... responde json, lo demas son archivos de web/
import argparse
import json
import mimetypes
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from buscar import Indice, buscar
from buscarLucene import IndiceLucene, esIndiceLucene
from evaluacion import calcularEstadisticas, guardarEnvio, validarEnvio

RUTA_BASE = os.path.dirname(os.path.abspath(__file__))
RUTA_WEB = os.path.join(RUTA_BASE, "web")
# indexAPata/ esta en el .gitignore
RUTA_INDICE_DEFECTO = os.path.join(RUTA_BASE, "indexAPata")
# índice de Lucene que suele acompañar al proyecto
RUTA_LUCENE_DEFECTO = os.path.join(RUTA_BASE, "indexLucene-sin-stemming")
MAX_RESULTADOS = 50
MAX_BYTES_POST = 64 * 1024  # un envio de 10 resultados pesa ~2 KB

# permite abrir el html directo (file://) o desde otro puerto/servidor
CABECERAS_CORS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type",
    "Access-Control-Allow-Private-Network": "true",
}

indice = None  # se carga una vez en main()


def apiBuscar(parametros: dict) -> dict:
    consulta = parametros.get("q", [""])[0].strip()
    try:
        k = min(int(parametros.get("k", ["10"])[0]), MAX_RESULTADOS)
    except ValueError:
        k = 10
    if not consulta:
        return {"consulta": "", "total": 0, "tiempo": 0, "terminos": [], "resultados": []}

    inicio = time.time()
    resultados, total, terminos = buscar(indice, consulta, k)
    return {
        "consulta": consulta,
        "total": total,
        "tiempo": round(time.time() - inicio, 4),
        "terminos": terminos,
        "resultados": [
            # TODO: snippets
            {**r, "puntaje": round(r["puntaje"], 4), "snippet": ""}
            for r in resultados
        ],
    }


class Manejador(BaseHTTPRequestHandler):
    def do_OPTIONS(self):
        # preflight del navegador cuando el frontend corre en otro origen
        self.send_response(204)
        for nombre, valor in CABECERAS_CORS.items():
            self.send_header(nombre, valor)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        ruta = urlparse(self.path)

        if ruta.path == "/api/buscar":
            self.responderJSON(apiBuscar(parse_qs(ruta.query)))
        elif ruta.path == "/api/estadisticas":
            self.responderJSON(calcularEstadisticas(indice))
        else:
            self.servirArchivo(ruta.path)

    def do_POST(self):
        if urlparse(self.path).path != "/api/resultados":
            self.responderJSON({"error": "no existe"}, 404)
            return
        try:
            largo = int(self.headers.get("Content-Length", 0))
        except ValueError:
            largo = 0
        if not 0 < largo <= MAX_BYTES_POST:
            self.responderJSON({"error": "envio vacio o muy grande"}, 413)
            return
        try:
            datos = json.loads(self.rfile.read(largo).decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            self.responderJSON({"error": "json invalido"}, 400)
            return

        envio, error = validarEnvio(datos, indice)
        if error:
            self.responderJSON({"error": error}, 400)
            return
        archivo = guardarEnvio(envio)
        print(f"resultados de {envio['nombre']} guardados en resultados/{archivo}")
        self.responderJSON({"ok": True})

    def responder(self, datos: bytes, tipo: str, codigo: int = 200):
        self.send_response(codigo)
        for nombre, valor in CABECERAS_CORS.items():
            self.send_header(nombre, valor)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(datos)))
        self.end_headers()
        self.wfile.write(datos)

    def responderJSON(self, objeto: dict, codigo: int = 200):
        datos = json.dumps(objeto, ensure_ascii=False).encode("utf-8")
        self.responder(datos, "application/json; charset=utf-8", codigo)

    def servirArchivo(self, rutaURL: str):
        if rutaURL == "/":
            rutaURL = "/index.html"
        elif "." not in os.path.basename(rutaURL):
            rutaURL += ".html"  # /evaluar -> /evaluar.html

        # que no se salga de web/ con ../
        ruta = os.path.realpath(os.path.join(RUTA_WEB, rutaURL.lstrip("/")))
        if not ruta.startswith(os.path.realpath(RUTA_WEB) + os.sep) or not os.path.isfile(ruta):
            self.servirError404()
            return

        tipo = mimetypes.guess_type(ruta)[0] or "application/octet-stream"
        if tipo.startswith("text/") or tipo in ("application/javascript",):
            tipo += "; charset=utf-8"
        with open(ruta, "rb") as archivo:
            self.responder(archivo.read(), tipo)

    def servirError404(self):
        ruta404 = os.path.join(RUTA_WEB, "404.html")
        if os.path.isfile(ruta404):
            with open(ruta404, "rb") as archivo:
                self.responder(archivo.read(), "text/html; charset=utf-8", 404)
        else:
            self.responder(b"404", "text/plain", 404)


def main():
    global indice
    parser = argparse.ArgumentParser(description="Servidor web de El Desclasificador")
    parser.add_argument("--indice", default=None,
                        help="carpeta del índice (default: indexAPata, o "
                             "indexLucene-sin-stemming si no existe)")
    parser.add_argument("--config", default=None,
                        help="config de normalización para un índice Lucene "
                             "(default: según el nombre de la carpeta)")
    parser.add_argument("--thesaurus", default=None,
                        help="tesauro para un índice Lucene (default: el de --config)")
    parser.add_argument("--puerto", type=int, default=8000)
    args = parser.parse_args()

    # en windows .js a veces viene con otro tipo
    mimetypes.add_type("application/javascript", ".js")
    mimetypes.add_type("text/css", ".css")

    if args.indice is None:
        args.indice = next(
            (ruta for ruta in (RUTA_INDICE_DEFECTO, RUTA_LUCENE_DEFECTO)
             if os.path.isdir(ruta)),
            RUTA_INDICE_DEFECTO)
    args.indice = os.path.abspath(args.indice)

    if not os.path.isdir(args.indice):
        print(f"No se encontró un índice en {args.indice}")
        raise SystemExit(1)

    inicio = time.time()
    if esIndiceLucene(args.indice):
        print(f"Cargando índice Lucene desde {args.indice}...")
        indice = IndiceLucene(args.indice, args.config, args.thesaurus)
        print(f"Índice Lucene cargado: {len(indice.docs)} docs, "
              f"{indice.totalTerminos} términos ({time.time() - inicio:.1f} s)")
    else:
        if not os.path.isfile(os.path.join(args.indice, "lexico.bin")):
            print(f"No se encontró un índice en {args.indice}\n"
                  "Créelo con indexadorAPata.py o indique otra carpeta con --indice")
            raise SystemExit(1)
        print(f"Cargando índice desde {args.indice}...")
        indice = Indice(args.indice)
        print(f"Índice cargado: {len(indice.docs)} docs, {len(indice.lexico)} términos "
              f"({time.time() - inicio:.1f} s)")

    servidor = ThreadingHTTPServer(("127.0.0.1", args.puerto), Manejador)
    print(f"El Desclasificador en http://localhost:{args.puerto} "
          f"(o http://127.0.0.1:{args.puerto})")
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        indice.cerrar()


if __name__ == "__main__":
    main()
