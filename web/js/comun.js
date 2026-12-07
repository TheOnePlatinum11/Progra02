// partes comunes: filtros, menu, pie y toner

const PAGINAS = [
  { ruta: "/", nombre: "Buscar" },
  { ruta: "/evaluar", nombre: "Evaluar" },
  { ruta: "/estadisticas", nombre: "Estadísticas" },
  { ruta: "/mision", nombre: "Nuestra misión" },
  { ruta: "/memes", nombre: "Memes" },
];

// filtro svg de fotocopia: bordes feos y disparejos
// #xerox para titulos, #xerox-suave para texto pequeño
function crearFiltro(id, difuminado, k2, k3, k4, corrimiento) {
  return `
    <filter id="${id}" x="-5%" y="-15%" width="110%" height="130%" color-interpolation-filters="sRGB">
      <feTurbulence type="fractalNoise" baseFrequency="0.75" numOctaves="2" seed="4" result="ruido"/>
      <feGaussianBlur in="SourceAlpha" stdDeviation="${difuminado}" result="borroso"/>
      <feComposite in="borroso" in2="ruido" operator="arithmetic" k1="0" k2="${k2}" k3="${k3}" k4="${k4}" result="mezcla"/>
      <feComponentTransfer in="mezcla" result="forma"><feFuncA type="discrete" tableValues="0 1"/></feComponentTransfer>
      <feFlood flood-color="#b9a800"/><feComposite in2="forma" operator="in"/>
      <feOffset dx="${corrimiento}" dy="${corrimiento / 2}" result="amarillo"/>
      <feFlood flood-color="#3f8f3a"/><feComposite in2="forma" operator="in"/>
      <feOffset dx="${-corrimiento * 0.7}" dy="${-corrimiento / 3}" result="verde"/>
      <feFlood flood-color="#0b0b0b"/><feComposite in2="forma" operator="in" result="tinta"/>
      <feMerge><feMergeNode in="amarillo"/><feMergeNode in="verde"/><feMergeNode in="tinta"/></feMerge>
    </filter>`;
}

function insertarFiltros() {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("width", "0");
  svg.setAttribute("height", "0");
  svg.setAttribute("aria-hidden", "true");
  svg.style.position = "absolute";
  svg.innerHTML =
    crearFiltro("xerox", 0.9, 1.5, 0.7, -0.62, 1.2) +
    crearFiltro("xerox-suave", 0.35, 1.25, 0.35, -0.42, 0.6);
  document.body.prepend(svg);
}

function insertarEncabezado() {
  const rutaActual = location.pathname.replace(/\.html$/, "").replace(/\/index$/, "/");

  const encabezado = document.createElement("header");
  encabezado.className = "encabezado";

  const creditos = document.createElement("span");
  creditos.className = "creditos condensada fotocopia";
  creditos.textContent = `Proyecto02 RIT, Los Ramirez`;

  const nav = document.createElement("nav");
  nav.setAttribute("aria-label", "Menú principal");
  const menu = document.createElement("ul");
  menu.className = "menu";
  for (const pagina of PAGINAS) {
    const item = document.createElement("li");
    const enlace = document.createElement("a");
    enlace.href = pagina.ruta;
    enlace.textContent = pagina.nombre;
    if (pagina.ruta === rutaActual) enlace.setAttribute("aria-current", "page");
    item.appendChild(enlace);
    menu.appendChild(item);
  }
  nav.appendChild(menu);

  encabezado.append(creditos, nav);
  document.body.prepend(encabezado);
}

function insertarPie() {
  const pie = document.createElement("footer");
  pie.className = "pie";
  pie.innerHTML = `
    <img class="quemada" src="/img/logoCrawler.png" alt="Logo: araña con sombrero del Tío Sam sobre América Latina">
    <span class="fotocopia">El Desclasificador &middot; Recuperación de la Información Textual &middot; 2026<br>
    <span class="oliva">Visit www.eldesclasificador.local</span></span>`;
  document.body.appendChild(pie);
}

// toner: canvas como fondo de una capa fija, mas liviano que un filtro
function insertarToner() {
  const lado = 300;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = lado;
  const ctx = canvas.getContext("2d");
  for (let i = 0; i < 70; i++) {
    const tamano = Math.random() < 0.85 ? 1 : 2;
    ctx.fillStyle = Math.random() < 0.8 ? "rgba(11,11,11,0.55)" : "rgba(111,122,28,0.5)";
    ctx.fillRect(Math.random() * lado, Math.random() * lado, tamano, tamano);
  }
  const capa = document.createElement("div");
  capa.className = "toner";
  capa.setAttribute("aria-hidden", "true");
  capa.style.backgroundImage = `url(${canvas.toDataURL()})`;
  document.body.appendChild(capa);
}

insertarFiltros();
insertarEncabezado();
insertarPie();
insertarToner();
