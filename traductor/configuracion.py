"""Carga y validación de config.toml.

Cada sección del archivo se convierte en una dataclass inmutable. Los errores
del usuario (archivo faltante, sintaxis, valores inválidos) se reportan con
ErrorConfiguracion y un mensaje en español que indica qué corregir.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

RUTA_PREDETERMINADA = Path(__file__).resolve().parent.parent / "config.toml"

BINARIZACIONES = ("ninguna", "otsu", "umbral")
MOTORES_TRADUCCION = ("argos", "ollama")
POSICIONES_OVERLAY = ("sobre_region", "encima_de_region", "debajo_de_region")

# Para guardar_region: líneas de config.toml que se reconocen al editarlo.
_CABECERA_CAPTURA = re.compile(r"^\s*\[captura\]\s*(#.*)?$")
_CABECERA_SECCION = re.compile(r"^\s*\[")
# "clave = valor  # comentario": se conserva todo menos el valor.
_CLAVE_VALOR = re.compile(
    r"^(?P<antes>\s*(?P<clave>\w+)\s*=\s*)(?P<valor>[^#\r\n]*?)"
    r"(?P<despues>\s*(#[^\r\n]*)?\r?\n?)$"
)


class ErrorConfiguracion(Exception):
    """El archivo de configuración falta, no se puede leer o tiene valores inválidos."""


@dataclass(frozen=True)
class ConfigCaptura:
    """Región de pantalla a capturar, en píxeles físicos relativos al monitor."""

    monitor: int
    izquierda: int
    arriba: int
    ancho: int
    alto: int


@dataclass(frozen=True)
class ConfigPreprocesado:
    """Pasos aplicados a la captura antes del OCR (ver traductor/preprocesado.py)."""

    escala: float
    escala_grises: bool
    contraste: float
    binarizacion: str
    umbral: int
    invertir: bool


@dataclass(frozen=True)
class ConfigOCR:
    idioma: str


@dataclass(frozen=True)
class ConfigBucle:
    """Ritmo de captura y criterios para emitir un diálogo (ver traductor/bucle.py)."""

    intervalo_ms: int
    umbral_cambio: float
    tiempo_estable_ms: int
    min_caracteres: int
    similitud_repetida: float


@dataclass(frozen=True)
class ConfigTraduccion:
    motor: str
    cache: bool
    ruta_cache: Path
    """Ruta absoluta; en el archivo puede ser relativa a la carpeta de config.toml."""


@dataclass(frozen=True)
class ConfigArgos:
    ruta_modelo: Path
    """Ruta absoluta; en el archivo puede ser relativa a la carpeta de config.toml."""
    hilos: int
    """Hilos de CPU para CTranslate2; 0 = automático."""


@dataclass(frozen=True)
class ConfigOllama:
    url: str
    modelo: str
    variante: str
    """Variante del español que se pide en el prompt."""
    contexto: int
    """Cantidad de diálogos anteriores que se envían como contexto."""
    tiempo_espera_s: float
    reintento_s: float
    """Tras un fallo, cuánto se usa solo el respaldo antes de volver a probar Ollama."""
    temperatura: float


@dataclass(frozen=True)
class ConfigServidor:
    host: str
    puerto: int
    historial: int
    """Cantidad de diálogos que guarda el servidor y muestra la página."""
    abrir_navegador: bool

    def direccion(self, esquema: str = "http") -> str:
        """Dirección con la que se llega al servidor desde esta PC (sin barra final)."""
        # 0.0.0.0 y :: significan "todas las interfaces"; desde esta PC se entra por 127.0.0.1.
        host = "127.0.0.1" if self.host in ("0.0.0.0", "::") else self.host
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        return f"{esquema}://{host}:{self.puerto}"


@dataclass(frozen=True)
class ConfigOverlay:
    posicion: str
    alto: int
    """Alto en píxeles físicos; solo para encima_de_region y debajo_de_region."""
    tamano_letra: int
    """Tamaño de la traducción en píxeles lógicos (respeta el escalado de Windows)."""
    opacidad_fondo: float
    mostrar_original: bool


@dataclass(frozen=True)
class Configuracion:
    captura: ConfigCaptura
    preprocesado: ConfigPreprocesado
    ocr: ConfigOCR
    bucle: ConfigBucle
    traduccion: ConfigTraduccion
    argos: ConfigArgos
    ollama: ConfigOllama
    servidor: ConfigServidor
    overlay: ConfigOverlay


def cargar_configuracion(ruta: Path | str = RUTA_PREDETERMINADA) -> Configuracion:
    """Lee el archivo TOML y devuelve la configuración validada."""
    ruta = Path(ruta)
    try:
        # utf-8-sig acepta archivos guardados con BOM (PowerShell 5.1, algunos editores).
        datos = tomllib.loads(ruta.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise ErrorConfiguracion(f"No se encontró el archivo de configuración: {ruta}") from None
    except tomllib.TOMLDecodeError as error:
        raise ErrorConfiguracion(f"Error de sintaxis en {ruta}: {error}") from None

    return Configuracion(
        captura=_leer_captura(_obtener_seccion(datos, "captura")),
        preprocesado=_leer_preprocesado(_obtener_seccion(datos, "preprocesado")),
        ocr=_leer_ocr(_obtener_seccion(datos, "ocr")),
        bucle=_leer_bucle(_obtener_seccion(datos, "bucle")),
        traduccion=_leer_traduccion(_obtener_seccion(datos, "traduccion"), ruta.parent),
        argos=_leer_argos(_obtener_seccion(datos, "argos"), ruta.parent),
        ollama=_leer_ollama(_obtener_seccion(datos, "ollama")),
        servidor=_leer_servidor(_obtener_seccion(datos, "servidor")),
        overlay=_leer_overlay(_obtener_seccion(datos, "overlay")),
    )


def guardar_region(ruta: Path | str, region: ConfigCaptura) -> None:
    """Escribe la región en [captura] conservando el resto del archivo, comentarios incluidos.

    Solo reemplaza el valor de cada clave dentro de [captura]; si alguna falta,
    no escribe nada.
    """
    ruta = Path(ruta)
    # Se decodifican los bytes (y no read_text) para conservar los finales de línea \r\n.
    lineas = ruta.read_bytes().decode("utf-8-sig").splitlines(keepends=True)
    inicio = next(
        (i for i, linea in enumerate(lineas) if _CABECERA_CAPTURA.match(linea)), None
    )
    if inicio is None:
        raise ErrorConfiguracion(f"Falta la sección [captura] en {ruta}")
    fin = next(
        (i for i in range(inicio + 1, len(lineas)) if _CABECERA_SECCION.match(lineas[i])),
        len(lineas),
    )

    valores = asdict(region)
    pendientes = set(valores)
    for indice in range(inicio + 1, fin):
        coincidencia = _CLAVE_VALOR.match(lineas[indice])
        if coincidencia and coincidencia["clave"] in valores:
            clave = coincidencia["clave"]
            lineas[indice] = (
                f"{coincidencia['antes']}{valores[clave]}{coincidencia['despues']}"
            )
            pendientes.discard(clave)
    if pendientes:
        faltan = ", ".join(sorted(pendientes))
        raise ErrorConfiguracion(f"Falta {faltan} en la sección [captura] de {ruta}")

    temporal = ruta.with_name(ruta.name + ".tmp")
    temporal.write_text("".join(lineas), encoding="utf-8", newline="")
    temporal.replace(ruta)


def reemplazar_preprocesado(base: ConfigPreprocesado, **cambios: Any) -> ConfigPreprocesado:
    """Devuelve una copia con los cambios indicados, validados igual que al cargar el archivo."""
    return _leer_preprocesado(asdict(base) | cambios)


def _leer_captura(valores: dict[str, Any]) -> ConfigCaptura:
    seccion = _LectorSeccion("captura", valores)
    return ConfigCaptura(
        monitor=seccion.entero("monitor", minimo=1),
        izquierda=seccion.entero("izquierda", minimo=0),
        arriba=seccion.entero("arriba", minimo=0),
        ancho=seccion.entero("ancho", minimo=1),
        alto=seccion.entero("alto", minimo=1),
    )


def _leer_preprocesado(valores: dict[str, Any]) -> ConfigPreprocesado:
    seccion = _LectorSeccion("preprocesado", valores)
    return ConfigPreprocesado(
        escala=seccion.decimal("escala", minimo=0.25, maximo=4.0),
        escala_grises=seccion.booleano("escala_grises"),
        contraste=seccion.decimal("contraste", minimo=0.1, maximo=5.0),
        binarizacion=seccion.opcion("binarizacion", BINARIZACIONES),
        umbral=seccion.entero("umbral", minimo=0, maximo=255),
        invertir=seccion.booleano("invertir"),
    )


def _leer_ocr(valores: dict[str, Any]) -> ConfigOCR:
    seccion = _LectorSeccion("ocr", valores)
    return ConfigOCR(idioma=seccion.texto("idioma"))


def _leer_bucle(valores: dict[str, Any]) -> ConfigBucle:
    seccion = _LectorSeccion("bucle", valores)
    return ConfigBucle(
        intervalo_ms=seccion.entero("intervalo_ms", minimo=50, maximo=5000),
        umbral_cambio=seccion.decimal("umbral_cambio", minimo=0.0, maximo=255.0),
        tiempo_estable_ms=seccion.entero("tiempo_estable_ms", minimo=0, maximo=10_000),
        min_caracteres=seccion.entero("min_caracteres", minimo=1, maximo=100),
        similitud_repetida=seccion.decimal("similitud_repetida", minimo=0.5, maximo=1.0),
    )


def _leer_traduccion(valores: dict[str, Any], carpeta_base: Path) -> ConfigTraduccion:
    seccion = _LectorSeccion("traduccion", valores)
    return ConfigTraduccion(
        motor=seccion.opcion("motor", MOTORES_TRADUCCION),
        cache=seccion.booleano("cache"),
        ruta_cache=seccion.ruta("ruta_cache", carpeta_base),
    )


def _leer_argos(valores: dict[str, Any], carpeta_base: Path) -> ConfigArgos:
    seccion = _LectorSeccion("argos", valores)
    return ConfigArgos(
        ruta_modelo=seccion.ruta("ruta_modelo", carpeta_base),
        hilos=seccion.entero("hilos", minimo=0, maximo=64),
    )


def _leer_ollama(valores: dict[str, Any]) -> ConfigOllama:
    seccion = _LectorSeccion("ollama", valores)
    return ConfigOllama(
        url=seccion.texto("url"),
        modelo=seccion.texto("modelo"),
        variante=seccion.texto("variante"),
        contexto=seccion.entero("contexto", minimo=0, maximo=30),
        tiempo_espera_s=seccion.decimal("tiempo_espera_s", minimo=1.0, maximo=300.0),
        reintento_s=seccion.decimal("reintento_s", minimo=0.0, maximo=3600.0),
        temperatura=seccion.decimal("temperatura", minimo=0.0, maximo=2.0),
    )


def _leer_overlay(valores: dict[str, Any]) -> ConfigOverlay:
    seccion = _LectorSeccion("overlay", valores)
    return ConfigOverlay(
        posicion=seccion.opcion("posicion", POSICIONES_OVERLAY),
        alto=seccion.entero("alto", minimo=40, maximo=4000),
        tamano_letra=seccion.entero("tamano_letra", minimo=10, maximo=200),
        opacidad_fondo=seccion.decimal("opacidad_fondo", minimo=0.0, maximo=1.0),
        mostrar_original=seccion.booleano("mostrar_original"),
    )


def _leer_servidor(valores: dict[str, Any]) -> ConfigServidor:
    seccion = _LectorSeccion("servidor", valores)
    return ConfigServidor(
        host=seccion.texto("host"),
        puerto=seccion.entero("puerto", minimo=1024, maximo=65535),
        historial=seccion.entero("historial", minimo=1, maximo=1000),
        abrir_navegador=seccion.booleano("abrir_navegador"),
    )


def _obtener_seccion(datos: dict[str, Any], nombre: str) -> dict[str, Any]:
    seccion = datos.get(nombre)
    if not isinstance(seccion, dict):
        raise ErrorConfiguracion(f"Falta la sección [{nombre}] en config.toml")
    return seccion


class _LectorSeccion:
    """Lee valores de una sección validando tipo y rango, con mensajes que dicen dónde está el error."""

    def __init__(self, nombre: str, valores: dict[str, Any]) -> None:
        self._nombre = nombre
        self._valores = valores

    def entero(self, clave: str, minimo: int, maximo: int | None = None) -> int:
        valor = self._obtener(clave)
        # bool es subclase de int en Python; true/false no son números válidos aquí.
        if isinstance(valor, bool) or not isinstance(valor, int):
            raise self._error(clave, "debe ser un número entero", valor)
        self._validar_rango(clave, valor, minimo, maximo)
        return valor

    def decimal(self, clave: str, minimo: float, maximo: float) -> float:
        valor = self._obtener(clave)
        if isinstance(valor, bool) or not isinstance(valor, (int, float)):
            raise self._error(clave, "debe ser un número", valor)
        self._validar_rango(clave, valor, minimo, maximo)
        return float(valor)

    def booleano(self, clave: str) -> bool:
        valor = self._obtener(clave)
        if not isinstance(valor, bool):
            raise self._error(clave, "debe ser true o false", valor)
        return valor

    def opcion(self, clave: str, opciones: tuple[str, ...]) -> str:
        valor = self._obtener(clave)
        if valor not in opciones:
            lista = ", ".join(f'"{opcion}"' for opcion in opciones)
            raise self._error(clave, f"debe ser uno de: {lista}", valor)
        return valor

    def texto(self, clave: str) -> str:
        valor = self._obtener(clave)
        if not isinstance(valor, str) or not valor.strip():
            raise self._error(clave, "debe ser un texto no vacío", valor)
        return valor.strip()

    def ruta(self, clave: str, carpeta_base: Path) -> Path:
        """Ruta absoluta; si en el archivo es relativa, se toma desde carpeta_base."""
        ruta = Path(self.texto(clave))
        return ruta if ruta.is_absolute() else (carpeta_base / ruta).resolve()

    def _obtener(self, clave: str) -> Any:
        if clave not in self._valores:
            raise ErrorConfiguracion(f"Falta el valor '{clave}' en la sección [{self._nombre}]")
        return self._valores[clave]

    def _validar_rango(
        self, clave: str, valor: float, minimo: float, maximo: float | None
    ) -> None:
        if valor < minimo:
            raise self._error(clave, f"debe ser mayor o igual a {minimo}", valor)
        if maximo is not None and valor > maximo:
            raise self._error(clave, f"debe ser menor o igual a {maximo}", valor)

    def _error(self, clave: str, problema: str, valor: Any) -> ErrorConfiguracion:
        return ErrorConfiguracion(
            f"[{self._nombre}].{clave} {problema} (valor recibido: {valor!r})"
        )
