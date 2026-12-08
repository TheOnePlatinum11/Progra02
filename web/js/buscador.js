// busqueda de inicio y evaluar, en evaluar lleva sellos de relevancia y envio

function iniciarBuscador({ modo = "buscar" } = {}) {
  const formulario = document.getElementById("formulario");
  const entrada = document.getElementById("consulta");
  const estado = document.getElementById("estado");
  const lista = document.getElementById("resultados");
  const contador = document.getElementById("contador-juicios");
  const envio = document.getElementById("envio");
  const botonEnviar = document.getElementById("enviar");
  const mensajeEnvio = document.getElementById("mensaje-envio");
  const campoNombre = document.getElementById("nombre");

  let juicios = {};          // docId -> true/false
  let ultimaBusqueda = null; // respuesta de /api/buscar
  let enviado = false;

  // el nombre se recuerda entre visitas
  if (campoNombre) {
    campoNombre.value = localStorage.getItem("nombreEvaluador") || "";
    campoNombre.addEventListener("input", () => {
      localStorage.setItem("nombreEvaluador", campoNombre.value.trim());
    });
  }

  async function buscar(consulta) {
    estado.textContent = "Desclasificando...";
    lista.replaceChildren();
    juicios = {};
    ultimaBusqueda = null;
    enviado = false;
    if (mensajeEnvio) mensajeEnvio.textContent = "";
    actualizarContador();

    try {
      const respuesta = await fetch(`${API}/api/buscar?q=${encodeURIComponent(consulta)}&k=10`);
      if (!respuesta.ok) throw new Error(`HTTP ${respuesta.status}`);
      const datos = await respuesta.json();
      ultimaBusqueda = datos;
      mostrar(datos);
    } catch (error) {
      estado.textContent = "No se pudo hacer la búsqueda. Revisa que el servidor esté corriendo.";
    }
    actualizarContador();
  }

  function mostrar(datos) {
    if (datos.resultados.length === 0) {
      estado.textContent = "Nada que desclasificar. Prueba con otras palabras.";
      return;
    }
    estado.textContent =
      `${datos.total.toLocaleString("es")} expedientes encontrados en ${datos.tiempo} s`;

    datos.resultados.forEach((r, posicion) => {
      lista.appendChild(crearResultado(r, posicion + 1));
    });
  }

  function crearResultado(r, posicion) {
    const item = document.createElement("li");
    item.className = "resultado";

    const titulo = document.createElement("a");
    titulo.className = "titulo titular";
    titulo.href = r.url;
    titulo.target = "_blank";
    titulo.rel = "noopener";
    titulo.textContent = r.titulo;

    const url = document.createElement("a");
    url.className = "url oliva";
    url.href = r.url;
    url.target = "_blank";
    url.rel = "noopener";
    url.textContent = `Visit ${r.url.replace(/^https?:\/\//, "")}`;

    item.append(titulo, url);

    if (r.snippet) {
      const snippet = document.createElement("p");
      snippet.className = "snippet fotocopia";
      snippet.textContent = r.snippet; // TODO: resaltar terminos
      item.appendChild(snippet);
    }

    const meta = document.createElement("p");
    meta.className = "meta oliva";
    meta.textContent = `Exp. ${String(posicion).padStart(3, "0")} · idioma: ${r.idioma} · puntaje: ${r.puntaje}`;
    item.appendChild(meta);

    if (modo === "evaluar") item.appendChild(crearSellos(r.docId));
    return item;
  }

  function crearSellos(docId) {
    const contenedor = document.createElement("div");
    contenedor.className = "juicio";
    const relevante = crearSello("Relevante", true);
    const noRelevante = crearSello("No relevante", false);

    function crearSello(texto, valor) {
      const boton = document.createElement("button");
      boton.type = "button";
      boton.className = "sello";
      boton.textContent = texto;
      boton.setAttribute("aria-pressed", "false");
      boton.addEventListener("click", () => {
        if (enviado) return; // ya enviado, no se cambia
        const yaMarcado = juicios[docId] === valor;
        if (yaMarcado) delete juicios[docId];
        else juicios[docId] = valor;
        relevante.setAttribute("aria-pressed", String(juicios[docId] === true));
        noRelevante.setAttribute("aria-pressed", String(juicios[docId] === false));
        actualizarContador();
      });
      return boton;
    }

    contenedor.append(relevante, noRelevante);
    return contenedor;
  }

  function actualizarContador() {
    if (!contador) return;
    const cantidad = ultimaBusqueda ? ultimaBusqueda.resultados.length : 0;
    const evaluados = Object.keys(juicios).length;
    contador.textContent = cantidad ? `${evaluados} de ${cantidad} resultados evaluados` : "";

    // el boton solo se activa con todos los resultados evaluados
    if (envio) {
      envio.hidden = cantidad === 0;
      botonEnviar.disabled = enviado || evaluados < cantidad;
      botonEnviar.textContent = enviado ? "Enviado" : "Enviar resultados";
    }
  }

  async function enviar() {
    const nombre = campoNombre.value.trim();
    if (!nombre) {
      mensajeEnvio.textContent = "Escribe tu nombre arriba antes de enviar.";
      campoNombre.focus();
      return;
    }
    botonEnviar.disabled = true;
    mensajeEnvio.textContent = "Enviando expediente...";

    const datos = {
      nombre,
      consulta: ultimaBusqueda.consulta,
      total: ultimaBusqueda.total,
      tiempo: ultimaBusqueda.tiempo,
      resultados: ultimaBusqueda.resultados.map((r) => ({
        docId: r.docId,
        puntaje: r.puntaje,
        relevante: juicios[r.docId],
      })),
    };

    try {
      const respuesta = await fetch(`${API}/api/resultados`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(datos),
      });
      const cuerpo = await respuesta.json();
      if (!respuesta.ok) throw new Error(cuerpo.error || `HTTP ${respuesta.status}`);
      enviado = true;
      mensajeEnvio.textContent = `Expediente recibido. Gracias, ${nombre}. Puedes evaluar otra consulta.`;
    } catch (error) {
      mensajeEnvio.textContent = `No se pudo enviar: ${error.message}`;
    }
    actualizarContador();
  }

  if (botonEnviar) botonEnviar.addEventListener("click", enviar);

  formulario.addEventListener("submit", (evento) => {
    evento.preventDefault();
    const consulta = entrada.value.trim();
    if (!consulta) return;
    // ?q= en la url para recargar o compartir
    try {
      history.replaceState(null, "", `?q=${encodeURIComponent(consulta)}#buscar`);
    } catch {
      // algunos navegadores no dejan cambiar la url en file://
    }
    buscar(consulta);
  });

  // si viene ?q= se busca de una
  const consultaInicial = new URLSearchParams(location.search).get("q");
  if (consultaInicial) {
    entrada.value = consultaInicial;
    buscar(consultaInicial);
    document.getElementById("buscar").scrollIntoView();
  }
}
