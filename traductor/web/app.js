"use strict";

// Recibe por WebSocket los diálogos y sus traducciones y los muestra.
// Mensajes: ver traductor/canal.py. Todo el texto se inserta con textContent.

const ESCALAS = [0.8, 0.9, 1, 1.15, 1.3, 1.5, 1.75, 2];
const ESCALA_INICIAL = 2; // índice de 1
const CLAVE_PREFERENCIAS = "traductor.preferencias";
const ESPERA_MAXIMA_MS = 5000;
const MOVIMIENTO_REDUCIDO = matchMedia("(prefers-reduced-motion: reduce)");

const $ = (id) => document.getElementById(id);

// Así nombra traductor/traduccion/respaldo.py al motor mientras traduce el respaldo.
const RESPALDO = /^(.+) \(respaldo: (.+) no disponible\)$/;

const estado = {
  entradas: [],
  limite: 50,
  conectado: false,
  intentos: 0,
  socket: null,
  // Desde cuándo lo que se ve puede estar viejo (sin conexión o captura detenida).
  fallaDesde: null,
  servidor: {
    capturando: false,
    motor: null,
    error: null,
    dialogo_visible: false,
    modo: "automatico",
    leyendo: false,
  },
};

// ---------- Preferencias (guardadas en este navegador) ----------

let preferencias = leerPreferencias();

function leerPreferencias() {
  const predeterminadas = { escala: ESCALA_INICIAL, original: true };
  try {
    const guardadas = JSON.parse(localStorage.getItem(CLAVE_PREFERENCIAS) || "{}");
    const combinadas = { ...predeterminadas, ...guardadas };
    combinadas.escala = Math.min(Math.max(Number(combinadas.escala) || 0, 0), ESCALAS.length - 1);
    return combinadas;
  } catch {
    return predeterminadas;
  }
}

function guardarPreferencias() {
  try {
    localStorage.setItem(CLAVE_PREFERENCIAS, JSON.stringify(preferencias));
  } catch {
    // Sin almacenamiento (modo privado, etc.): las preferencias duran esta sesión.
  }
}

function aplicarPreferencias() {
  document.documentElement.style.setProperty("--escala", ESCALAS[preferencias.escala]);
  document.body.classList.toggle("sin-original", !preferencias.original);
  $("boton-original").setAttribute("aria-pressed", String(preferencias.original));
  $("boton-menos").disabled = preferencias.escala === 0;
  $("boton-mas").disabled = preferencias.escala === ESCALAS.length - 1;
}

function cambiarEscala(paso) {
  const nueva = Math.min(Math.max(preferencias.escala + paso, 0), ESCALAS.length - 1);
  if (nueva === preferencias.escala) return;
  preferencias.escala = nueva;
  guardarPreferencias();
  aplicarPreferencias();
}

function alternarOriginal() {
  preferencias.original = !preferencias.original;
  guardarPreferencias();
  aplicarPreferencias();
}

// ---------- Conexión ----------

function conectar() {
  const protocolo = location.protocol === "https:" ? "wss" : "ws";
  const socket = new WebSocket(`${protocolo}://${location.host}/ws`);
  estado.socket = socket;

  socket.addEventListener("open", () => {
    estado.conectado = true;
    estado.intentos = 0;
    pintarEstado();
  });

  socket.addEventListener("message", (evento) => {
    try {
      procesar(JSON.parse(evento.data));
    } catch (error) {
      console.error("Mensaje inválido del servidor", error);
    }
  });

  socket.addEventListener("close", () => {
    estado.conectado = false;
    estado.socket = null;
    estado.intentos += 1;
    pintarEstado();
    pintarTodo({ animar: false });
    if (editor.guardando) fallarEditor("Se cortó la conexión. Tu texto sigue aquí: guarda cuando vuelva.");
    const espera = Math.min(ESPERA_MAXIMA_MS, 500 * 2 ** (estado.intentos - 1));
    setTimeout(conectar, espera);
  });
}

// Los servidores anteriores a "reintentar" tampoco mandan el atajo en el estado:
// sin él, el botón no haría nada.
function puedeReintentar() {
  return estado.conectado && "atajo" in estado.servidor;
}

function reintentar(id) {
  if (!puedeReintentar() || estado.socket?.readyState !== WebSocket.OPEN) return;
  const entrada = estado.entradas.find((candidata) => candidata.id === id);
  if (!entrada?.error) return;
  entrada.reintentando = true;
  estado.socket.send(JSON.stringify({ tipo: "reintentar", id }));
}

// Un servidor anterior no manda "corregida" y no sabría qué hacer con el pedido.
function admiteCambios(entrada) {
  return Boolean(estado.conectado && entrada && "corregida" in entrada && !entrada.error);
}

function puedeCambiar(entrada) {
  return admiteCambios(entrada) && entrada.traduccion !== null;
}

function traducirOtraVez(id) {
  if (!puedeCambiar(estado.entradas.find((candidata) => candidata.id === id))) return;
  if (estado.socket?.readyState !== WebSocket.OPEN) return;
  estado.socket.send(JSON.stringify({ tipo: "traducir_otra_vez", id }));
}

function procesar(mensaje) {
  switch (mensaje.tipo) {
    case "estado": {
      const antes = claveDePintado();
      estado.servidor = mensaje;
      pintarEstado();
      pintarVisibilidad();
      if (claveDePintado() !== antes) pintarTodo({ animar: false });
      break;
    }

    case "opciones":
      pintarOpciones(mensaje.opciones);
      break;

    case "historial":
      pintarOpciones([]); // si hay, llegan enseguida
      estado.entradas = mensaje.entradas;
      estado.limite = mensaje.limite;
      pintarTodo({ animar: false });
      pintarVisibilidad();
      // Lo que ya estaba al conectar no se anuncia.
      anunciarActual({ callado: true });
      break;

    case "dialogo": {
      const esAmpliacion = mensaje.reemplaza !== null;
      if (esAmpliacion) {
        estado.entradas = estado.entradas.filter((entrada) => entrada.id !== mensaje.reemplaza);
      }
      const { tipo, reemplaza, ...entrada } = mensaje;
      estado.entradas.push(entrada);
      estado.entradas = estado.entradas.slice(-estado.limite);
      estado.servidor.dialogo_visible = true;
      pintarTodo({ animar: !esAmpliacion });
      pintarVisibilidad();
      anunciarActual();
      if (!esAmpliacion && !cajaALaVista()) $("ir-al-actual").hidden = false;
      break;
    }

    case "traduccion": {
      const entrada = estado.entradas.find((candidata) => candidata.id === mensaje.id);
      if (!entrada) return;
      entrada.traduccion = mensaje.traduccion;
      entrada.error = mensaje.error;
      if ("corregida" in mensaje) entrada.corregida = mensaje.corregida;
      delete entrada.aviso;
      const pendiente = entrada.traduccion === null && !entrada.error;
      const reintentada = entrada.reintentando && !pendiente;
      if (reintentada) delete entrada.reintentando;
      pintarTodo({ animar: false });
      if (entrada === estado.entradas.at(-1)) {
        // Lo que se volvió a pedir se anuncia aunque el resultado sea el mismo.
        if (pendiente) olvidarAnuncio();
        anunciarActual();
      } else if (pendiente && entrada.reintentando) {
        olvidarAnuncio({ soloTexto: true });
      } else if (reintentada) {
        $("anuncio").textContent = textoParaAnunciar(entrada);
      }
      if (editor.id === mensaje.id && editor.guardando && mensaje.corregida) cerrarEditor();
      break;
    }

    case "aviso_linea": {
      if (editor.id === mensaje.id && editor.guardando) {
        fallarEditor(mensaje.texto);
        break;
      }
      const entrada = estado.entradas.find((candidata) => candidata.id === mensaje.id);
      if (!entrada) return;
      entrada.aviso = mensaje.texto;
      pintarTodo({ animar: false });
      $("anuncio").textContent = mensaje.texto;
      break;
    }
  }
}

// ---------- Pintado ----------

// Lo del estado que cambia cómo se pintan las líneas (Reintentar y la espera en manual).
function claveDePintado() {
  const { modo, atajo } = estado.servidor;
  return `${puedeReintentar()}|${modo}|${atajo}`;
}

// "ollama/hy-mt2:1.8b" → "Ollama (hy-mt2:1.8b)"; "argos" → "Argos".
function motorLegible(nombre) {
  if (nombre === "argos") return "Argos";
  if (nombre.startsWith("ollama/")) return `Ollama (${nombre.slice("ollama/".length)})`;
  return nombre;
}

function textoDeEspera() {
  const { modo, atajo } = estado.servidor;
  if (modo !== "manual") return "Esperando el primer diálogo…";
  return atajo
    ? `Presiona ${atajo} para traducir el diálogo en pantalla.`
    : "Presiona «Traducir» en la barrita para traducir el diálogo en pantalla.";
}

// Escribir el mismo texto en una región viva puede volver a anunciarlo.
function fijarTexto(elemento, texto) {
  if (elemento.textContent !== texto) elemento.textContent = texto;
}

// "La captura se detuvo: No existe el monitor 2" → qué pasó y por qué.
function partirError(texto) {
  const corte = texto.indexOf(": ");
  return corte < 0 ? [texto, ""] : [texto.slice(0, corte), texto.slice(corte + 2)];
}

// El motor de respaldo que está traduciendo, o null: {suplente, principal}.
function respaldoActivo(motor) {
  const partes = motor?.match(RESPALDO);
  return partes ? { suplente: motorLegible(partes[1]), principal: motorLegible(partes[2]) } : null;
}

function tipoDeFalla() {
  if (!estado.conectado) return estado.intentos > 0 ? "sin-conexion" : null;
  return estado.servidor.error ? "error" : null;
}

function pintarEstado() {
  const contenedor = $("estado");
  const { capturando, motor, error, config_error, config_aviso, ocr_aviso, modo, leyendo, atajo } = estado.servidor;
  let clase;
  let mensaje;
  const respaldo = respaldoActivo(motor);

  // La píldora resume; el detalle de una falla va en el aviso del escenario.
  if (!estado.conectado) {
    clase = estado.intentos > 0 ? "reconectando" : "conectando";
    mensaje = estado.intentos > 0 ? "Sin conexión" : "Conectando…";
  } else if (error) {
    clase = "error";
    [mensaje] = partirError(error);
  } else if (config_error) {
    // config.toml tiene un error: el traductor sigue con la configuración anterior.
    clase = "aviso";
    mensaje = "Configuración sin aplicar";
  } else if (capturando) {
    clase = respaldo ? "aviso" : "conectado";
    if (respaldo) mensaje = `Traduce ${respaldo.suplente} (respaldo)`;
    else mensaje = motor ? `Capturando · ${motorLegible(motor)}` : "Capturando";
  } else if (modo === "manual") {
    // En manual no se captura hasta que el panel lo pide (botón Traducir o el atajo).
    clase = respaldo ? "aviso" : leyendo ? "conectado" : "pausa";
    if (leyendo) mensaje = "Leyendo…";
    else if (respaldo) mensaje = `Manual · traduce ${respaldo.suplente} (respaldo)`;
    else mensaje = atajo ? `Manual · presiona ${atajo}` : "Manual · en espera";
  } else {
    clase = "pausa";
    mensaje = "Captura detenida";
  }

  contenedor.dataset.estado = clase;
  fijarTexto($("estado-texto"), mensaje);
  const detalle = respaldo
    ? `${respaldo.principal} no responde, así que traduce ${respaldo.suplente} hasta que vuelva.`
    : "";
  const avisos = [estado.conectado && !error ? detalle : "", ...(estado.conectado ? [config_aviso, ocr_aviso] : [])].filter(Boolean);
  contenedor.title = [mensaje, ...avisos].join("\n");
  pintarAlerta();
  pintarFalla();
}

// El aviso grande del escenario: qué pasó y qué hacer.
function pintarAlerta() {
  const { error, config_error, modo } = estado.servidor;
  let tono = null;
  let titulo = "";
  let detalle = "";
  let ayuda = "";

  if (!estado.conectado) {
    if (estado.intentos > 0) {
      tono = "aviso";
      titulo = "Sin conexión con el traductor";
      ayuda = "Si lo cerraste, vuelve a abrirlo y esta página se reconecta sola.";
    }
  } else if (error) {
    tono = "error";
    [titulo, detalle] = partirError(error);
    ayuda =
      modo === "manual"
        ? "Se intenta otra vez la próxima vez que presiones Traducir o el atajo."
        : "Corrígelo en Ajustes (el ▼ de la bandeja) y la captura vuelve a arrancar en cuanto guardes.";
  } else if (config_error) {
    tono = "aviso";
    titulo = "Tu último cambio no se aplicó";
    detalle = config_error.replace(/^No se pudo aplicar la configuración: /, "");
    ayuda = "Mientras tanto sigue la configuración anterior. Corrígelo en Ajustes (el ▼ de la bandeja).";
  }

  const alerta = $("alerta");
  alerta.hidden = tono === null;
  if (tono === null) return;
  alerta.dataset.tono = tono;
  fijarTexto($("alerta-titulo"), titulo);
  fijarTexto($("alerta-detalle"), detalle);
  fijarTexto($("alerta-ayuda"), ayuda);
}

// Filete del color de la falla y el sello "sin actualizar desde las 21:31".
function pintarFalla() {
  const tipo = tipoDeFalla();
  if (tipo === null) estado.fallaDesde = null;
  else estado.fallaDesde ??= new Date();

  const caja = $("actual");
  const sello = $("sello");
  if (tipo === null) {
    delete caja.dataset.falla;
    sello.hidden = true;
    return;
  }
  caja.dataset.falla = tipo;
  // La hora de un error la sabe el servidor; la de quedarse sin conexión, esta página.
  const delServidor = tipo === "error" ? estado.servidor.error_desde?.slice(0, 5) : null;
  const desde =
    delServidor ?? estado.fallaDesde.toLocaleTimeString("es", { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  // "desde la 01:05" (la una), "desde las 21:31".
  const articulo = Number.parseInt(desde, 10) === 1 ? "la" : "las";
  fijarTexto(sello, `Sin actualizar desde ${articulo} ${desde}`);
  sello.hidden = false;
}

// Atenúa el diálogo actual cuando la caja del juego ya se cerró.
function pintarVisibilidad() {
  const caja = $("actual");
  if (estado.servidor.dialogo_visible || estado.entradas.length === 0) {
    delete caja.dataset.cerrado;
  } else {
    caja.dataset.cerrado = "";
  }
}

function pintarTodo({ animar }) {
  const entradas = estado.entradas;
  pintarActual(entradas.at(-1), animar);
  pintarHistorial(entradas.slice(0, -1).reverse(), animar);
}

function textoDeError(entrada) {
  return `No se pudo traducir: ${entrada.error}`;
}

function pintarOpciones(opciones) {
  $("opciones").hidden = opciones.length === 0;
  const nodos = opciones.map((opcion) => {
    const nodo = document.createElement("li");
    const texto = document.createElement("span");
    // La que no se pudo traducir queda en inglés, no con un error.
    texto.textContent = opcion.traduccion ?? (opcion.error ? opcion.original : "traduciendo…");
    nodo.append(texto);
    if (opcion.traduccion !== null) {
      const original = document.createElement("p");
      original.className = "original";
      original.lang = "en";
      original.textContent = opcion.original;
      nodo.append(original);
    }
    return nodo;
  });
  $("lista-opciones").replaceChildren(...nodos);
}

function pintarTraduccion(elemento, entrada) {
  // Se pinta con ::before: así el nombre no se mezcla con el texto que se copia o se corrige.
  if (entrada.hablante) elemento.dataset.hablante = entrada.hablante;
  else delete elemento.dataset.hablante;
  delete elemento.dataset.pendiente;
  delete elemento.dataset.error;
  if (entrada.error) {
    elemento.dataset.error = "";
    elemento.textContent = textoDeError(entrada);
  } else if (entrada.traduccion === null) {
    elemento.dataset.pendiente = "";
    elemento.textContent = "traduciendo…";
  } else {
    elemento.textContent = entrada.traduccion;
  }
}

function pintarAcciones(contenedor, nota, entrada) {
  if (entrada) contenedor.dataset.id = String(entrada.id);
  const reintentar = contenedor.querySelector(".reintentar");
  const teniaElFoco = document.activeElement === reintentar;
  // Mientras se reintenta sigue ahí, apagado: ocultarlo le quitaría el foco al teclado.
  reintentar.hidden = !((entrada?.error || entrada?.reintentando) && puedeReintentar());
  reintentar.setAttribute("aria-disabled", String(!entrada?.error));
  for (const boton of contenedor.querySelectorAll(".accion")) {
    boton.hidden = !admiteCambios(entrada);
    // Mientras traduce se apagan sin ocultarse ni usar disabled: perderían el foco del teclado.
    boton.setAttribute("aria-disabled", String(!puedeCambiar(entrada)));
  }
  if (teniaElFoco && reintentar.hidden) contenedor.querySelector(".accion:not([hidden])")?.focus();
  nota.textContent = entrada?.aviso ?? (entrada?.corregida ? "Corregida por ti" : "");
  nota.toggleAttribute("data-aviso", Boolean(entrada?.aviso));
}

function crearBoton(clase, texto, accion) {
  const boton = document.createElement("button");
  boton.type = "button";
  boton.className = clase;
  boton.textContent = texto;
  boton.hidden = true;
  if (accion) boton.dataset.accion = accion;
  return boton;
}

function pintarActual(entrada, animar) {
  const caja = $("actual");
  const traduccion = $("actual-traduccion");
  pintarAcciones($("actual-acciones"), $("actual-nota"), entrada);

  if (!entrada) {
    caja.dataset.vacio = "";
    caja.style.minHeight = "";
    delete caja.dataset.traduciendo;
    delete traduccion.dataset.pendiente;
    delete traduccion.dataset.error;
    delete traduccion.dataset.hablante;
    traduccion.textContent = textoDeEspera();
    $("actual-original").textContent = "";
    $("actual-hora").textContent = "";
    return;
  }

  delete caja.dataset.vacio;
  const traduciendo = entrada.traduccion === null && !entrada.error;
  // Mientras traduce, la caja no se encoge: cambia de alto una vez y no dos.
  if (traduciendo && caja.dataset.traduciendo === undefined) {
    caja.style.minHeight = `${caja.offsetHeight}px`;
  } else if (!traduciendo) {
    caja.style.minHeight = "";
  }
  pintarTraduccion(traduccion, entrada);
  if (traduciendo) {
    caja.dataset.traduciendo = "";
  } else {
    delete caja.dataset.traduciendo;
  }
  $("actual-original").textContent = entrada.original;
  $("actual-hora").textContent = entrada.hora;

  if (animar) reiniciarAnimacion(caja);
}

const nodosHistorial = new Map();

function pintarHistorial(previas, animar) {
  const lista = $("lista");
  const vigentes = new Set(previas.map((entrada) => entrada.id));
  for (const id of nodosHistorial.keys()) {
    if (!vigentes.has(id)) nodosHistorial.delete(id);
  }

  const nodos = previas.map((entrada) => {
    let nodo = nodosHistorial.get(entrada.id);
    if (!nodo) {
      nodo = crearNodoHistorial();
      nodosHistorial.set(entrada.id, nodo);
      if (animar) reiniciarAnimacion(nodo);
    }
    nodo.querySelector(".hora").textContent = entrada.hora;
    pintarTraduccion(nodo.querySelector(".traduccion"), entrada);
    pintarAcciones(nodo.querySelector(".acciones"), nodo.querySelector(".nota"), entrada);
    nodo.querySelector(".original").textContent = entrada.original;
    // El lector de pantalla recorre los botones sin leer la línea: su nombre dice cuál es.
    for (const boton of nodo.querySelectorAll(".acciones button")) {
      boton.setAttribute("aria-label", `${boton.textContent}: ${entrada.original}`);
    }
    return nodo;
  });

  // Volver a poner los mismos nodos le quitaría el foco al botón recién usado.
  const iguales = nodos.length === lista.children.length && nodos.every((nodo, i) => nodo === lista.children[i]);
  if (!iguales) lista.replaceChildren(...nodos);
  $("contador").textContent = previas.length ? String(previas.length) : "";
  $("historial-vacio").hidden = previas.length > 0;
}

function crearNodoHistorial() {
  const nodo = document.createElement("li");
  const hora = document.createElement("span");
  hora.className = "hora";
  const traduccion = document.createElement("p");
  traduccion.className = "traduccion";
  const nota = document.createElement("p");
  nota.className = "nota";
  const acciones = document.createElement("div");
  acciones.className = "acciones";
  acciones.append(
    crearBoton("reintentar", "Reintentar"),
    crearBoton("accion", "Corregir", "corregir"),
    crearBoton("accion", "Traducir otra vez", "otra-vez"),
  );
  const original = document.createElement("p");
  original.className = "original";
  original.lang = "en";
  nodo.append(hora, traduccion, nota, original, acciones);
  return nodo;
}

function reiniciarAnimacion(elemento) {
  elemento.classList.remove("entra");
  elemento.getBoundingClientRect(); // (el ▼ es un SVG, sin offsetWidth) fuerza el reinicio de la animación
  elemento.classList.add("entra");
  elemento.addEventListener("animationend", () => elemento.classList.remove("entra"), { once: true });
}

// ---------- Corregir una traducción ----------

// Una ventana aparte y no un campo en la línea: mientras se escribe llegan diálogos, y
// la línea pasa al historial o se vuelve a pintar.
const editor = { id: null, guardando: false };

function abrirEditor(id) {
  const entrada = estado.entradas.find((candidata) => candidata.id === id);
  if (!puedeCambiar(entrada)) return;
  editor.id = id;
  marcarGuardando(false);
  $("editor-original").textContent = entrada.original;
  $("editor-texto").value = entrada.traduccion;
  $("editor-error").textContent = "";
  $("editor").showModal();
  $("editor-texto").select();
}

function marcarGuardando(guardando) {
  editor.guardando = guardando;
  document.querySelector(".editor-guardar").disabled = guardando;
}

function guardarCorreccion() {
  const traduccion = $("editor-texto").value.trim();
  if (!traduccion) return fallarEditor("Escribe la traducción antes de guardar.");
  if (!estado.entradas.some((entrada) => entrada.id === editor.id)) {
    return fallarEditor("Esta línea ya salió del historial y no se puede corregir.");
  }
  if (estado.socket?.readyState !== WebSocket.OPEN) {
    return fallarEditor("No hay conexión con el traductor. Tu texto sigue aquí: guarda cuando vuelva.");
  }
  $("editor-error").textContent = "";
  marcarGuardando(true);
  estado.socket.send(JSON.stringify({ tipo: "corregir", id: editor.id, traduccion }));
}

function fallarEditor(motivo) {
  marcarGuardando(false);
  $("editor-error").textContent = motivo;
}

function cerrarEditor() {
  $("editor").close();
}

$("editor").addEventListener("close", () => {
  editor.id = null;
  marcarGuardando(false);
});
$("editor-cancelar").addEventListener("click", cerrarEditor);
$("editor-formulario").addEventListener("submit", (evento) => {
  evento.preventDefault();
  guardarCorreccion();
});
$("editor-texto").addEventListener("keydown", (evento) => {
  if (evento.key !== "Enter" || !evento.ctrlKey) return;
  evento.preventDefault();
  guardarCorreccion();
});

// ---------- Lector de pantalla ----------

// Un anuncio por línea, cuando su traducción termina (no el "traduciendo…"); es
// también el momento en que el ▼ invita a seguir, como en el juego.
let ultimoAnuncio = "";

function textoParaAnunciar(entrada) {
  const dicho = entrada.error ? textoDeError(entrada) : entrada.traduccion;
  return entrada.hablante ? `${entrada.hablante}: ${dicho}` : dicho;
}

function olvidarAnuncio({ soloTexto = false } = {}) {
  if (!soloTexto) ultimoAnuncio = "";
  $("anuncio").textContent = "";
}

function anunciarActual({ callado = false } = {}) {
  const entrada = estado.entradas.at(-1);
  if (!entrada || (entrada.traduccion === null && !entrada.error)) return;
  const texto = textoParaAnunciar(entrada);
  const clave = `${entrada.id}\n${texto}`;
  if (clave === ultimoAnuncio) return;
  ultimoAnuncio = clave;
  if (callado) return;
  $("anuncio").textContent = texto;
  if (!entrada.error) reiniciarAnimacion(document.querySelector(".siguiente"));
}

// ---------- Volver a la línea actual ----------

// Se ve la mitad de la caja o, si es más alta que la ventana (celular con letra grande), ocupa
// la mitad de la ventana.
function cajaALaVista() {
  const { top, bottom, height } = $("actual").getBoundingClientRect();
  return Math.min(bottom, innerHeight) - Math.max(top, 0) >= Math.min(height, innerHeight) / 2;
}

function ocultarIrAlActual() {
  if (!$("ir-al-actual").hidden && cajaALaVista()) $("ir-al-actual").hidden = true;
}

addEventListener("scroll", ocultarIrAlActual, { passive: true });
addEventListener("resize", ocultarIrAlActual);

$("ir-al-actual").addEventListener("click", () => {
  window.scrollTo({ top: 0, behavior: MOVIMIENTO_REDUCIDO.matches ? "auto" : "smooth" });
});

// ---------- Inicio ----------

$("boton-menos").addEventListener("click", () => cambiarEscala(-1));
$("boton-mas").addEventListener("click", () => cambiarEscala(1));
$("boton-original").addEventListener("click", alternarOriginal);

document.addEventListener("click", (evento) => {
  const boton = evento.target.closest(".acciones button");
  if (!boton) return;
  const id = Number(boton.parentElement.dataset.id);
  if (boton.dataset.accion === "corregir") abrirEditor(id);
  else if (boton.dataset.accion === "otra-vez") traducirOtraVez(id);
  else reintentar(id);
});

// Con Alt: una tecla sola chocaría con los atajos del lector de pantalla (WCAG 2.1.4).
document.addEventListener("keydown", (evento) => {
  if (!evento.altKey || evento.ctrlKey || evento.metaKey) return;
  const tecla = evento.key.toLowerCase();
  if (tecla === "+" || tecla === "=" || evento.code === "NumpadAdd") cambiarEscala(1);
  else if (tecla === "-" || evento.code === "NumpadSubtract") cambiarEscala(-1);
  else if (tecla === "o") alternarOriginal();
  else return;
  evento.preventDefault();
});

$("ayuda-direccion").textContent = `http://IP-de-esta-computadora${location.port ? `:${location.port}` : ""}/`;

// Vista desde otro equipo, la red ya está abierta: los pasos sobran.
const enEstaPc = ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname);
$("ayuda-pasos").hidden = !enEstaPc;
$("ayuda-abierta").hidden = enEstaPc;

aplicarPreferencias();
pintarTodo({ animar: false });
pintarEstado();
conectar();
