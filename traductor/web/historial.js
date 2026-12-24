"use strict";

// Historial guardado: busca, exporta y borra con /api/historial (traductor/servidor.py).
// Todo el texto se inserta con textContent: el OCR puede leer "<".

const API = "api/historial";
const TODOS = "todos";
const DE_PERFIL = "perfil:"; // delante del nombre: un perfil se puede llamar "todos"
const ESPERA_BUSQUEDA_MS = 250;

const $ = (id) => document.getElementById(id);
const numero = new Intl.NumberFormat("es-MX");
const formatoDia = new Intl.DateTimeFormat("es-MX", { weekday: "long", day: "numeric", month: "long", year: "numeric" });

let perfiles = [];
let ultimoId = null;
let ultimoDia = null;
let pedido = 0; // solo se pinta la respuesta del último

function perfilElegido() {
  const valor = $("perfil").value;
  return valor.startsWith(DE_PERFIL) ? valor.slice(DE_PERFIL.length) : null;
}

function nombreDePerfil(nombre) {
  return nombre || "Sin perfil";
}

function lineas(cantidad) {
  return `${numero.format(cantidad)} ${cantidad === 1 ? "línea" : "líneas"}`;
}

function cantidadElegida() {
  const elegido = perfilElegido();
  return perfiles
    .filter((perfil) => elegido === null || perfil.nombre === elegido)
    .reduce((suma, perfil) => suma + perfil.lineas, 0);
}

function parametros(extra = {}) {
  const valores = new URLSearchParams(extra);
  const texto = $("texto").value.trim();
  if (texto) valores.set("texto", texto);
  if (perfilElegido() !== null) valores.set("perfil", perfilElegido());
  return valores;
}

async function pedir(direccion, opciones) {
  let respuesta;
  try {
    respuesta = await fetch(direccion, opciones);
  } catch {
    throw new Error("Sin conexión con el traductor. Si lo cerraste, ábrelo y recarga esta página.");
  }
  if (respuesta.status === 404) {
    throw new Error("El traductor abierto es de una versión anterior. Reinícialo para ver el historial.");
  }
  const datos = await respuesta.json().catch(() => ({}));
  if (!respuesta.ok) throw new Error(datos.detail || `El traductor respondió con el error ${respuesta.status}.`);
  return datos;
}

async function cargar({ seguir = false } = {}) {
  const propio = ++pedido;
  let datos;
  try {
    datos = await pedir(`${API}?${parametros(seguir ? { antes: ultimoId } : {})}`);
  } catch (error) {
    if (propio !== pedido) return;
    $("error").textContent = error.message;
    $("error").hidden = false;
    return;
  }
  if (propio !== pedido) return;
  $("error").hidden = true;
  perfiles = datos.perfiles;
  pintarPerfiles();
  if (!seguir) {
    $("lista").replaceChildren();
    ultimoDia = null;
  }
  const primera = pintarLineas(datos.lineas);
  if (seguir) primera?.focus(); // el botón pudo ocultarse: el foco sigue en lo nuevo
  $("mas").hidden = !datos.hay_mas;
  $("apagado").hidden = datos.activo;
  pintarVacio(datos.activo);
  pintarAcciones();
}

function pintarPerfiles() {
  const elegido = $("perfil").value || TODOS;
  const opciones = [new Option("Todos los juegos", TODOS)];
  for (const { nombre, lineas: cantidad } of perfiles) {
    opciones.push(new Option(`${nombreDePerfil(nombre)} (${numero.format(cantidad)})`, DE_PERFIL + nombre));
  }
  $("perfil").replaceChildren(...opciones);
  $("perfil").value = elegido;
  if (!$("perfil").value) {
    // Se renombró o se borró desde otro lado.
    $("perfil").value = TODOS;
    cargar();
  }
}

function crear(etiqueta, clase, texto) {
  const elemento = document.createElement(etiqueta);
  elemento.className = clase;
  elemento.textContent = texto;
  return elemento;
}

function pintarLineas(nuevas) {
  let primera = null;
  for (const linea of nuevas) {
    const [dia, hora] = linea.fecha.split(" ");
    if (dia !== ultimoDia) {
      ultimoDia = dia;
      $("lista").append(crear("li", "dia", formatoDia.format(new Date(`${dia}T12:00:00`))));
    }
    const nodo = document.createElement("li");
    nodo.tabIndex = -1;
    const original = crear("p", "original", linea.original);
    original.lang = "en";
    const traduccion = crear("p", "traduccion", linea.traduccion);
    if (linea.hablante) traduccion.dataset.hablante = linea.hablante;
    nodo.append(crear("span", "hora", hora.slice(0, 5)), traduccion, original);
    if (perfilElegido() === null) nodo.append(crear("p", "nota", nombreDePerfil(linea.perfil)));
    $("lista").append(nodo);
    primera ??= nodo;
    ultimoId = linea.id;
  }
  return primera;
}

function pintarVacio(activo) {
  let texto = "";
  if (!$("lista").children.length) {
    if (cantidadElegida()) texto = "No hay líneas con ese texto.";
    else texto = activo ? "Aquí aparecerá cada diálogo que se traduzca." : "No hay nada guardado.";
  }
  $("vacio").textContent = texto;
}

function pintarAcciones() {
  const hayLineas = $("lista").children.length > 0;
  $("acciones").hidden = cantidadElegida() === 0;
  for (const formato of ["txt", "csv"]) {
    const enlace = $(`exportar-${formato}`);
    if (hayLineas) enlace.href = `${API}/exportar?${parametros({ formato })}`;
    else enlace.removeAttribute("href");
  }
  $("borrar").textContent = perfilElegido() === null ? "Borrar todo…" : "Borrar este juego…";
}

// ---------- Borrar ----------

function preguntar() {
  const elegido = perfilElegido();
  const de = elegido === null ? "de todos los juegos" : elegido ? `de «${elegido}»` : "guardadas sin perfil";
  const busqueda = $("texto").value.trim() ? " No solo las de tu búsqueda." : "";
  const una = cantidadElegida() === 1;
  $("confirmar-texto").textContent =
    `Se ${una ? "borrará" : "borrarán"} ${lineas(cantidadElegida())} ${de}.${busqueda} No se puede deshacer.`;
  $("confirmar-error").textContent = "";
  $("confirmar").showModal();
}

async function borrar() {
  const elegido = perfilElegido();
  const filtro = elegido === null ? "" : `?${new URLSearchParams({ perfil: elegido })}`;
  $("confirmar-si").disabled = true;
  try {
    await pedir(API + filtro, { method: "DELETE" });
    $("confirmar").close();
    $("perfil").value = TODOS;
    await cargar();
    $("texto").focus();
  } catch (error) {
    $("confirmar-error").textContent = error.message;
  } finally {
    $("confirmar-si").disabled = false;
  }
}

// ---------- Inicio ----------

let espera;
$("texto").addEventListener("input", () => {
  clearTimeout(espera);
  espera = setTimeout(cargar, ESPERA_BUSQUEDA_MS);
});
$("filtros").addEventListener("submit", (evento) => {
  evento.preventDefault();
  clearTimeout(espera);
  cargar();
});
$("perfil").addEventListener("change", () => cargar());
$("mas").addEventListener("click", () => cargar({ seguir: true }));
$("borrar").addEventListener("click", preguntar);
$("confirmar-no").addEventListener("click", () => $("confirmar").close());
$("confirmar-si").addEventListener("click", borrar);

cargar();
