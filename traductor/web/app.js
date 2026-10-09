"use strict";

// Recibe por WebSocket los diálogos y sus traducciones y los muestra.
// Mensajes: ver traductor/canal.py. Todo el texto se inserta con textContent.

const ESCALAS = [0.8, 0.9, 1, 1.15, 1.3, 1.5, 1.75, 2];
const ESCALA_INICIAL = 2; // índice de 1
const CLAVE_PREFERENCIAS = "traductor.preferencias";
const ESPERA_MAXIMA_MS = 5000;

const $ = (id) => document.getElementById(id);

const estado = {
  entradas: [],
  limite: 50,
  conectado: false,
  intentos: 0,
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
    estado.intentos += 1;
    pintarEstado();
    const espera = Math.min(ESPERA_MAXIMA_MS, 500 * 2 ** (estado.intentos - 1));
    setTimeout(conectar, espera);
  });
}

function procesar(mensaje) {
  switch (mensaje.tipo) {
    case "estado":
      estado.servidor = mensaje;
      pintarEstado();
      pintarVisibilidad();
      break;

    case "historial":
      estado.entradas = mensaje.entradas;
      estado.limite = mensaje.limite;
      pintarTodo({ animar: false });
      pintarVisibilidad();
      break;

    case "dialogo": {
      const esAmpliacion = mensaje.reemplaza !== null;
      if (esAmpliacion) {
        estado.entradas = estado.entradas.filter((entrada) => entrada.id !== mensaje.reemplaza);
      }
      const { id, original, hora, traduccion, error } = mensaje;
      estado.entradas.push({ id, original, hora, traduccion, error });
      estado.entradas = estado.entradas.slice(-estado.limite);
      estado.servidor.dialogo_visible = true;
      pintarTodo({ animar: !esAmpliacion });
      pintarVisibilidad();
      break;
    }

    case "traduccion": {
      const entrada = estado.entradas.find((candidata) => candidata.id === mensaje.id);
      if (!entrada) return;
      entrada.traduccion = mensaje.traduccion;
      entrada.error = mensaje.error;
      pintarTodo({ animar: false });
      break;
    }
  }
}

// ---------- Pintado ----------

function pintarEstado() {
  const contenedor = $("estado");
  const texto = $("estado-texto");
  const { capturando, motor, error, config_error, config_aviso, modo, leyendo } = estado.servidor;
  let clase;
  let mensaje;

  if (!estado.conectado) {
    clase = estado.intentos > 0 ? "reconectando" : "conectando";
    mensaje = estado.intentos > 0 ? "Sin conexión, reintentando…" : "Conectando…";
  } else if (error) {
    clase = "error";
    mensaje = error;
  } else if (config_error) {
    // config.toml tiene un error: el traductor sigue con la configuración anterior.
    clase = "error";
    mensaje = `Configuración: ${config_error}`;
  } else if (capturando) {
    clase = "conectado";
    mensaje = motor ? `Capturando · ${motor}` : "Capturando";
  } else if (modo === "manual") {
    // En manual no se captura hasta que el panel lo pide (botón Traducir o el atajo).
    clase = leyendo ? "conectado" : "pausa";
    mensaje = leyendo ? "Leyendo…" : "Modo manual · en espera";
  } else {
    clase = "pausa";
    mensaje = "Captura detenida";
  }

  contenedor.dataset.estado = clase;
  texto.textContent = mensaje;
  contenedor.title = estado.conectado && config_aviso ? `${mensaje}\n${config_aviso}` : mensaje;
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

function pintarTraduccion(elemento, entrada) {
  delete elemento.dataset.pendiente;
  delete elemento.dataset.error;
  if (entrada.error) {
    elemento.dataset.error = "";
    elemento.textContent = `No se pudo traducir: ${entrada.error}`;
  } else if (entrada.traduccion === null) {
    elemento.dataset.pendiente = "";
    elemento.textContent = "traduciendo…";
  } else {
    elemento.textContent = entrada.traduccion;
  }
}

function pintarActual(entrada, animar) {
  const caja = $("actual");
  const traduccion = $("actual-traduccion");

  if (!entrada) {
    caja.dataset.vacio = "";
    delete caja.dataset.traduciendo;
    delete traduccion.dataset.pendiente;
    delete traduccion.dataset.error;
    traduccion.textContent = "Esperando el primer diálogo…";
    $("actual-original").textContent = "";
    $("actual-hora").textContent = "";
    return;
  }

  delete caja.dataset.vacio;
  pintarTraduccion(traduccion, entrada);
  if (entrada.traduccion === null && !entrada.error) {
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
    nodo.querySelector(".original").textContent = entrada.original;
    return nodo;
  });

  lista.replaceChildren(...nodos);
  $("contador").textContent = previas.length ? String(previas.length) : "";
  $("historial-vacio").hidden = previas.length > 0;
}

function crearNodoHistorial() {
  const nodo = document.createElement("li");
  const hora = document.createElement("span");
  hora.className = "hora";
  const traduccion = document.createElement("p");
  traduccion.className = "traduccion";
  const original = document.createElement("p");
  original.className = "original";
  original.lang = "en";
  nodo.append(hora, traduccion, original);
  return nodo;
}

function reiniciarAnimacion(elemento) {
  elemento.classList.remove("entra");
  void elemento.offsetWidth; // fuerza el reinicio de la animación
  elemento.classList.add("entra");
  elemento.addEventListener("animationend", () => elemento.classList.remove("entra"), { once: true });
}

// ---------- Inicio ----------

$("boton-menos").addEventListener("click", () => cambiarEscala(-1));
$("boton-mas").addEventListener("click", () => cambiarEscala(1));
$("boton-original").addEventListener("click", alternarOriginal);

document.addEventListener("keydown", (evento) => {
  if (evento.ctrlKey || evento.metaKey || evento.altKey) return;
  if (evento.key === "+" || evento.key === "=") cambiarEscala(1);
  else if (evento.key === "-") cambiarEscala(-1);
  else if (evento.key.toLowerCase() === "o") alternarOriginal();
});

aplicarPreferencias();
pintarTodo({ animar: false });
pintarEstado();
conectar();
