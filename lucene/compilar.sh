#!/usr/bin/env bash
# Compila el puente Java que usa buscarLucene.py.
# Hace falta un JDK 21+ (Lucene 10 lo exige) y lucene/lib/lucene-core-*.jar.
set -euo pipefail

cd "$(dirname "$0")/.."

JAVAC="${JAVAC:-$(command -v javac || true)}"
if [ -z "$JAVAC" ]; then
  for candidato in "$HOME"/.local/jdk/*/bin/javac "$HOME"/.local/opt/*/bin/javac \
                   "$HOME"/.sdkman/candidates/java/*/bin/javac /usr/lib/jvm/*/bin/javac; do
    if [ -x "$candidato" ]; then JAVAC="$candidato"; break; fi
  done
fi
if [ -z "$JAVAC" ]; then
  echo "No se encontró javac. Instale un JDK 21+ o defina JAVAC." >&2
  exit 1
fi

JAR="${LUCENE_JAR:-$(ls lucene/lib/lucene-core-*.jar 2>/dev/null | tail -n 1)}"
if [ -z "$JAR" ]; then
  echo "No se encontró lucene-core-*.jar en lucene/lib/." >&2
  exit 1
fi

mkdir -p lucene/build
"$JAVAC" -cp "$JAR" -d lucene/build lucene/LuceneBridge.java
echo "Compilado lucene/build/LuceneBridge.class con $("$JAVAC" -version 2>&1)"
