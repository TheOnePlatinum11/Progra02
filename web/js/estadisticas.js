// numeros y graficos de /api/estadisticas, barras hechas con divs

function formato(valor) {
  return valor.toFixed(2);
}

function crearElemento(etiqueta, clase, texto) {
  const elemento = document.createElement(etiqueta);
  if (clase) elemento.className = clase;
  if (texto !== undefined) elemento.textContent = texto;
  return elemento;
}

// barras horizontales: [{etiqueta, valor, texto}], valor de 0 a maximo
function barrasHorizontales(contenedor, filas, maximo) {
  contenedor.replaceChildren();
  if (filas.length === 0) {
    contenedor.appendChild(crearElemento("p", "vacio fotocopia", "Sin datos todavía."));
    return;
  }
  for (const fila of filas) {
    const linea = crearElemento("div", "fila");
    const barra = crearElemento("span", "barra");
    const relleno = crearElemento("span", "relleno");
    relleno.style.width = `${(fila.valor / maximo) * 100}%`;
    barra.appendChild(relleno);
    const etiqueta = crearElemento("span", "etiqueta-barra fotocopia", fila.etiqueta);
    etiqueta.title = fila.etiqueta;
    linea.append(etiqueta, barra, crearElemento("span", "valor-barra fotocopia", fila.texto));
    contenedor.appendChild(linea);
  }
}

// barras verticales de precision por posicion 1..10
function barrasVerticales(contenedor, posiciones) {
  contenedor.replaceChildren();
  for (const p of posiciones) {
    const columna = crearElemento("div", "columna");
    const valor = crearElemento("span", "valor-barra fotocopia", p.n ? formato(p.precision) : "—");
    const barra = crearElemento("span", "barra");
    const relleno = crearElemento("span", "relleno");
    relleno.style.height = `${p.precision * 100}%`;
    barra.appendChild(relleno);
    columna.append(valor, barra, crearElemento("span", "etiqueta-barra fotocopia", `#${p.posicion}`));
    contenedor.appendChild(columna);
  }
}

async function cargarEstadisticas() {
  const aviso = document.getElementById("aviso");
  let datos;
  try {
    const respuesta = await fetch(`${API}/api/estadisticas`);
    if (!respuesta.ok) throw new Error(`HTTP ${respuesta.status}`);
    datos = await respuesta.json();
  } catch (error) {
    aviso.textContent = "No se pudieron cargar las estadísticas. Revisa que el servidor esté corriendo.";
    return;
  }

  if (datos.evaluaciones === 0) {
    aviso.textContent = "Todavía no hay expedientes evaluados. Ve a Evaluar y envía el primero.";
  }

  document.getElementById("evaluaciones").textContent = datos.evaluaciones;
  document.getElementById("participantes").textContent = datos.participantes;
  for (const metrica of ["precision", "map", "mrr"]) {
    document.getElementById(metrica).textContent = datos.evaluaciones ? formato(datos[metrica]) : "—";
  }

  barrasHorizontales(
    document.getElementById("grafico-consultas"),
    datos.porConsulta.map((c) => ({
      etiqueta: c.consulta,
      valor: c.precision,
      texto: formato(c.precision) + (c.evaluaciones > 1 ? ` (${c.evaluaciones})` : ""),
    })),
    1,
  );

  const maximoVeces = Math.max(1, ...datos.terminos.map((t) => t.veces));
  barrasHorizontales(
    document.getElementById("grafico-terminos"),
    datos.terminos.map((t) => ({ etiqueta: t.termino, valor: t.veces, texto: String(t.veces) })),
    maximoVeces,
  );

  barrasVerticales(document.getElementById("grafico-posiciones"), datos.porPosicion);
}

cargarEstadisticas();
