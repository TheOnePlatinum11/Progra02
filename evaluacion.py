import json
import os
import re
import uuid
from collections import Counter, defaultdict
from datetime import datetime

from buscar import norm

RUTA_RESULTADOS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "resultados")
K = 10  # se evaluan los primeros 10


# guardar

def validarEnvio(datos, indice):
    # revisa lo que manda el navegador, devuelve (envio limpio, error)
    if not isinstance(datos, dict):
        return None, "formato invalido"
    nombre = str(datos.get("nombre", "")).strip()
    consulta = str(datos.get("consulta", "")).strip()
    resultados = datos.get("resultados")
    if not 1 <= len(nombre) <= 60:
        return None, "falta el nombre"
    if not 1 <= len(consulta) <= 300:
        return None, "falta la consulta"
    if not isinstance(resultados, list) or not 1 <= len(resultados) <= K:
        return None, "resultados invalidos"

    limpios = []
    for posicion, r in enumerate(resultados, start=1):
        if not isinstance(r, dict):
            return None, "resultados invalidos"
        docId = r.get("docId")
        relevante = r.get("relevante")
        if not isinstance(docId, int) or not 0 <= docId < len(indice.docs):
            return None, "docId invalido"
        if not isinstance(relevante, bool):
            return None, "faltan resultados por evaluar"
        try:
            puntaje = round(float(r.get("puntaje", 0)), 4)
        except (TypeError, ValueError):
            puntaje = 0.0
        # titulo y url salen del indice, no del navegador
        doc = indice.docs[docId]
        limpios.append({
            "posicion": posicion,
            "docId": docId,
            "titulo": doc["titulo"],
            "url": doc["url"],
            "idioma": doc["idioma"],
            "puntaje": puntaje,
            "relevante": relevante,
        })

    terminos = list(dict.fromkeys(norm.normalizarTexto(consulta, indice.opciones)))
    return {
        "nombre": nombre,
        "fecha": datetime.now().isoformat(timespec="seconds"),
        "consulta": consulta,
        "terminos": terminos,
        "total": datos.get("total") if isinstance(datos.get("total"), int) else None,
        "tiempo": datos.get("tiempo") if isinstance(datos.get("tiempo"), (int, float)) else None,
        "resultados": limpios,
    }, None


def guardarEnvio(envio) -> str:
    # un json por envio en resultados/, nombre con fecha y quien evaluo
    os.makedirs(RUTA_RESULTADOS, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", norm.quitarAcentos(envio["nombre"].lower())).strip("-")[:30]
    fecha = envio["fecha"].replace(":", "-").replace("T", "_")
    nombreArchivo = f"{fecha}_{slug or 'anonimo'}_{uuid.uuid4().hex[:6]}.json"
    with open(os.path.join(RUTA_RESULTADOS, nombreArchivo), "w", encoding="utf-8") as archivo:
        json.dump(envio, archivo, ensure_ascii=False, indent=2)
    return nombreArchivo


# metricas

def cargarEnvios():
    envios = []
    if not os.path.isdir(RUTA_RESULTADOS):
        return envios
    for nombre in sorted(os.listdir(RUTA_RESULTADOS)):
        if not nombre.endswith(".json"):
            continue
        try:
            with open(os.path.join(RUTA_RESULTADOS, nombre), encoding="utf-8") as archivo:
                envios.append(json.load(archivo))
        except (OSError, ValueError):
            continue  # archivo roto, se salta
    return envios


def precisionEnK(relevantes):
    return sum(relevantes) / K


def precisionPromedio(relevantes):
    # AP sobre los relevantes que aparecieron en el top K
    aciertos = 0
    suma = 0.0
    for i, relevante in enumerate(relevantes, start=1):
        if relevante:
            aciertos += 1
            suma += aciertos / i
    return suma / aciertos if aciertos else 0.0


def rangoReciproco(relevantes):
    # 1 / posicion del primer relevante
    for i, relevante in enumerate(relevantes, start=1):
        if relevante:
            return 1 / i
    return 0.0


def promedio(valores):
    return sum(valores) / len(valores) if valores else 0.0


def calcularEstadisticas(indice) -> dict:
    envios = cargarEnvios()
    precisiones, aps, rrs = [], [], []
    porConsulta = defaultdict(list)   # consulta -> [P@10 de cada envio]
    textoConsulta = {}
    porPosicion = defaultdict(list)   # posicion -> [relevante, ...]
    terminos = Counter()
    sinStemming = {**indice.opciones, "stemming": False}

    for envio in envios:
        relevantes = [r["relevante"] for r in sorted(envio["resultados"], key=lambda r: r["posicion"])]
        p = precisionEnK(relevantes)
        precisiones.append(p)
        aps.append(precisionPromedio(relevantes))
        rrs.append(rangoReciproco(relevantes))

        clave = envio["consulta"].strip().lower()
        porConsulta[clave].append(p)
        textoConsulta.setdefault(clave, envio["consulta"].strip())

        for i, relevante in enumerate(relevantes, start=1):
            porPosicion[i].append(relevante)

        # sin stemming para que se lean bien ("golpe" y no "golp")
        terminos.update(set(norm.normalizarTexto(envio["consulta"], sinStemming)))

    return {
        "evaluaciones": len(envios),
        "participantes": len({e["nombre"].strip().lower() for e in envios}),
        "precision": round(promedio(precisiones), 4),
        "map": round(promedio(aps), 4),
        "mrr": round(promedio(rrs), 4),
        "porConsulta": sorted(
            ({"consulta": textoConsulta[c], "precision": round(promedio(v), 4), "evaluaciones": len(v)}
             for c, v in porConsulta.items()),
            key=lambda x: -x["precision"]),
        "terminos": [{"termino": t, "veces": n} for t, n in terminos.most_common(10)],
        "porPosicion": [
            {"posicion": i, "precision": round(promedio(porPosicion[i]), 4), "n": len(porPosicion[i])}
            for i in range(1, K + 1)
        ],
    }
