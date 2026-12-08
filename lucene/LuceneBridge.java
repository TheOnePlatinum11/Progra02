import java.io.BufferedWriter;
import java.io.OutputStreamWriter;
import java.io.PrintWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Paths;
import java.util.Locale;

import org.apache.lucene.document.Document;
import org.apache.lucene.index.DirectoryReader;
import org.apache.lucene.index.IndexReader;
import org.apache.lucene.index.MultiTerms;
import org.apache.lucene.index.StoredFields;
import org.apache.lucene.index.Term;
import org.apache.lucene.search.BooleanClause.Occur;
import org.apache.lucene.search.BooleanQuery;
import org.apache.lucene.search.IndexSearcher;
import org.apache.lucene.search.Query;
import org.apache.lucene.search.ScoreDoc;
import org.apache.lucene.search.TermQuery;
import org.apache.lucene.search.TopDocs;
import org.apache.lucene.store.Directory;
import org.apache.lucene.store.FSDirectory;

/**
 * Puente entre el servidor Python y un índice Lucene.
 *
 * No reimplementa la normalización: el servidor Python envía los términos ya
 * normalizados (los mismos que se indexaron en "contents"). Cada argumento de
 * búsqueda es un grupo; los términos de un grupo se unen con AND y los grupos
 * con OR, igual que Buscador.java.
 *
 * Uso:
 *   java LuceneBridge dump   RUTA_INDICE
 *   java LuceneBridge search RUTA_INDICE TOPK "termino1 termino2" "termino3"
 *
 * La salida es JSON (una línea por documento en dump).
 */
public class LuceneBridge {

  public static void main(String[] args) throws Exception {
    if (args.length < 2) {
      System.err.println("uso: LuceneBridge dump|search RUTA_INDICE [TOPK] [GRUPO...]");
      System.exit(2);
    }
    PrintWriter salida = new PrintWriter(
        new BufferedWriter(new OutputStreamWriter(System.out, StandardCharsets.UTF_8), 1 << 16));

    try (Directory directorio = FSDirectory.open(Paths.get(args[1]));
         DirectoryReader lector = DirectoryReader.open(directorio)) {
      switch (args[0]) {
        case "dump" -> dump(lector, salida);
        case "search" -> {
          if (args.length < 3) {
            throw new IllegalArgumentException("falta TOPK");
          }
          int topk = Integer.parseInt(args[2]);
          buscar(lector, topk, args, salida);
        }
        default -> throw new IllegalArgumentException("comando desconocido: " + args[0]);
      }
    }
    salida.flush();
  }

  private static void dump(IndexReader lector, PrintWriter salida) throws Exception {
    StoredFields almacenados = lector.storedFields();
    long terminos = MultiTerms.getTerms(lector, "contents") == null
        ? 0 : MultiTerms.getTerms(lector, "contents").size();
    salida.println("{\"numDocs\":" + lector.numDocs()
        + ",\"maxDoc\":" + lector.maxDoc()
        + ",\"terms\":" + terminos + "}");

    for (int docId = 0; docId < lector.maxDoc(); docId++) {
      Document doc = almacenados.document(docId);
      salida.print("{\"docId\":");
      salida.print(docId);
      salida.print(",\"url\":");
      texto(salida, doc.get("url"));
      salida.print(",\"titulo\":");
      texto(salida, doc.get("titulo"));
      salida.print(",\"idioma\":");
      texto(salida, doc.get("idioma"));
      salida.println('}');
    }
  }

  private static void buscar(IndexReader lector, int topk, String[] args, PrintWriter salida)
      throws Exception {
    BooleanQuery.Builder exterior = new BooleanQuery.Builder();
    int grupos = 0;
    for (int i = 3; i < args.length; i++) {
      BooleanQuery.Builder interior = new BooleanQuery.Builder();
      int terminos = 0;
      for (String termino : args[i].trim().split("\\s+")) {
        if (termino.isEmpty()) {
          continue;
        }
        interior.add(new TermQuery(new Term("contents", termino)), Occur.MUST);
        terminos++;
      }
      if (terminos > 0) {
        exterior.add(interior.build(), Occur.SHOULD);
        grupos++;
      }
    }
    if (grupos == 0) {
      salida.println("{\"total\":0,\"hits\":[]}");
      return;
    }

    Query consulta = exterior.build();
    IndexSearcher buscador = new IndexSearcher(lector);
    int total = buscador.count(consulta);
    TopDocs resultados = buscador.search(consulta, Math.max(1, topk));
    StoredFields almacenados = lector.storedFields();

    salida.print("{\"total\":");
    salida.print(total);
    salida.print(",\"hits\":[");
    boolean primero = true;
    for (ScoreDoc hit : resultados.scoreDocs) {
      Document doc = almacenados.document(hit.doc);
      if (!primero) {
        salida.print(',');
      }
      primero = false;
      salida.print("{\"docId\":");
      salida.print(hit.doc);
      salida.print(",\"score\":");
      salida.print(String.format(Locale.ROOT, "%.6f", hit.score));
      salida.print(",\"url\":");
      texto(salida, doc.get("url"));
      salida.print(",\"titulo\":");
      texto(salida, doc.get("titulo"));
      salida.print(",\"fecha\":");
      texto(salida, doc.get("fecha"));
      salida.print(",\"idioma\":");
      texto(salida, doc.get("idioma"));
      salida.print(",\"relativa\":");
      texto(salida, doc.get("relativa"));
      salida.print('}');
    }
    salida.println("]}");
  }

  private static void texto(PrintWriter salida, String valor) {
    if (valor == null) {
      salida.print("null");
      return;
    }
    salida.print('"');
    for (int i = 0; i < valor.length(); i++) {
      char c = valor.charAt(i);
      switch (c) {
        case '"' -> salida.print("\\\"");
        case '\\' -> salida.print("\\\\");
        case '\n' -> salida.print("\\n");
        case '\r' -> salida.print("\\r");
        case '\t' -> salida.print("\\t");
        case '\b' -> salida.print("\\b");
        case '\f' -> salida.print("\\f");
        default -> {
          if (c < 0x20) {
            salida.print(String.format(Locale.ROOT, "\\u%04x", (int) c));
          } else {
            salida.print(c);
          }
        }
      }
    }
    salida.print('"');
  }
}
