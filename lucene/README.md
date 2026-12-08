# Índices Lucene

El servidor puede leer tanto el índice propio (`lexico.bin`, `docs.bin`,
`postings.bin`) como un índice de Apache Lucene. Un directorio se reconoce
como Lucene si tiene archivos `segments_*`; por ejemplo
`indexLucene-sin-stemming/`.

Lucene es Java, así que `buscarLucene.py` usa un puente mínimo
(`LuceneBridge.java`) que se compila a `lucene/build/`. La normalización de la
consulta se hace en Python con `normalizar.py`, que reproduce exactamente la
del indexador; el puente solo recibe los términos ya normalizados.

## Requisitos

- JDK 21 o superior (`java` y, la primera vez, `javac`).
- `lucene/lib/lucene-core-10.6.0.jar` (incluido).
- Si se usa un índice con tesauro, `lucene/thesaurus.txt` (incluido).

Si el puente no está compilado, `python servidor.py` lo compila solo cuando
encuentra un `javac`. También se puede compilar a mano:

```bash
lucene/compilar.sh
```

## Uso

```bash
# índice Lucene sin stemming
python servidor.py --indice indexLucene-sin-stemming

# otro Lucene: la config se elige por el nombre de la carpeta
# (sin-stemming, sin-tesauro, lematizado) o se indica a mano
python servidor.py --indice /ruta/al/indice \
  --config lucene/config/indexer-sin-stemming.conf \
  --thesaurus lucene/thesaurus.txt
```

La config de normalización tiene que ser la misma con la que se construyó el
índice. Las variantes incluidas son las del proyecto indexador:

| Carpeta del índice          | Config                                |
| :-------------------------- | :------------------------------------ |
| `indexLucene-sin-stemming`  | `lucene/config/indexer-sin-stemming.conf` |
| `indexLucene-sin-tesauro`   | `lucene/config/indexer-sin-tesauro.conf`  |
| `indexLucene-lematizado`    | no soportado (faltan los lemas)       |
| otro                        | `lucene/config/indexer.conf`          |

La búsqueda usa BM25 de Lucene y la misma convención del `Buscador.java`:
los términos de un grupo se combinan con AND y los grupos separados por `OR`
con OR. El total de resultados es exacto.
