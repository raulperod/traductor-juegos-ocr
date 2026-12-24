"""Carga y validación de config.toml.

Cada sección del archivo se convierte en una dataclass inmutable. Los errores
del usuario (archivo faltante, sintaxis, valores inválidos) se reportan con
ErrorConfiguracion y un mensaje en español que indica qué corregir.
"""

from __future__ import annotations

import hashlib
import re
import time
import tomllib
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, get_type_hints

RUTA_PREDETERMINADA = Path(__file__).resolve().parent.parent / "config.toml"
# La plantilla que va en git; config.toml es de cada usuario (git lo ignora) y se crea
# copiándola la primera vez.
RUTA_EJEMPLO = RUTA_PREDETERMINADA.with_name("config.ejemplo.toml")

BINARIZACIONES = ("ninguna", "otsu", "umbral")
MOTORES_TRADUCCION = ("argos", "ollama")
POSICIONES_OVERLAY = ("sobre_region", "encima_de_region", "debajo_de_region", "personalizada")
# Límites (mínimo, máximo) de los valores numéricos; el menú usa los mismos en sus controles.
LIMITES_PREPROCESADO = {"escala": (0.25, 4.0), "contraste": (0.1, 5.0), "umbral": (0, 255)}
LIMITES_BUCLE = {
    "intervalo_ms": (50, 5000),
    "umbral_cambio": (0.0, 255.0),
    "tiempo_estable_ms": (0, 10_000),
    "min_caracteres": (1, 100),
    "similitud_repetida": (0.5, 1.0),
}
# Los valores de fábrica del bucle (los de config.ejemplo.toml): "Valores por defecto" del menú.
BUCLE_POR_DEFECTO = {
    "intervalo_ms": 200,
    "umbral_cambio": 12.0,
    "tiempo_estable_ms": 500,
    "min_caracteres": 3,
    "similitud_repetida": 0.9,
}
LIMITES_OVERLAY = {
    "alto": (40, 4000),
    "izquierda": (0, 20_000),
    "arriba": (0, 20_000),
    "ancho": (40, 10_000),
}
# Claves de [overlay] que llegaron con el menú de control: un config.toml anterior
# no las tiene y se carga igual con estos valores.
OVERLAY_POR_DEFECTO = {"activo": True, "izquierda": 0, "arriba": 0, "ancho": 1200}
LIMITES_OLLAMA = {
    "contexto": (0, 30),
    "tiempo_espera_s": (1.0, 300.0),
    "reintento_s": (0.0, 3600.0),
    "temperatura": (0.0, 2.0),
}
MODOS_CONTROL = ("automatico", "manual")
# Modificadores de un atajo, en el orden en que se escriben.
MODIFICADORES_ATAJO = ("Ctrl", "Alt", "Shift", "Win")
LIMITES_CONTROL = {"barra_izquierda": (0, 20_000), "barra_arriba": (0, 20_000)}
# [control] llegó con el modo manual: un config.toml anterior no la tiene y se
# carga igual con estos valores.
CONTROL_POR_DEFECTO = {
    "modo": "automatico",
    "atajo": "F9",
    "atajo_zona": "F10",
    "barra": True,
    "barra_izquierda": 40,
    "barra_arriba": 40,
}
MOTORES_OCR = ("windows", "rapidocr")
# [zona_nombre] y [zona_opciones] llegaron después; apagadas hasta que se marcan.
ZONA_POR_DEFECTO = {"activa": False, "izquierda": 0, "arriba": 0, "ancho": 400, "alto": 60}
# [perfil] llegó con los perfiles por juego: vacío = sin perfil.
PERFIL_POR_DEFECTO = {"activo": ""}
LARGO_MAXIMO_PERFIL = 40
CARPETA_PERFILES = "perfiles"
NOMBRE_SIN_PERFIL = "(sin perfil)"
"""Cómo se muestra "sin perfil" en el menú: no puede ser el nombre de un perfil."""
# Caracteres que Windows no acepta en un nombre de archivo (el perfil es un archivo),
# y DEL, que dejaría el archivo del perfil ilegible para TOML.
_PROHIBIDOS_EN_NOMBRE = set('<>:"/\\|?*') | {chr(codigo) for codigo in [*range(32), 127]}
# Nombres de dispositivo de Windows: "CON.toml" no es un archivo en Windows 10.
_NOMBRES_RESERVADOS = frozenset(
    {"con", "prn", "aux", "nul", *(f"com{n}" for n in range(1, 10)), *(f"lpt{n}" for n in range(1, 10))}
)

Valor = int | float | bool | str
BOM = "﻿"
REINTENTOS_ESCRITURA = 5
ESPERA_REINTENTO_S = 0.05

# Para guardar_valores: líneas de config.toml que se reconocen al editarlo.
_CABECERA_SECCION = re.compile(r"^\s*\[")
# Escapes de las cadenas básicas de TOML; el resto de los caracteres de control como \uXXXX.
_ESCAPES_TOML = {"\\": "\\\\", '"': '\\"', "\b": "\\b", "\t": "\\t", "\n": "\\n", "\f": "\\f", "\r": "\\r"}
_ESCAPES_TOML |= {chr(c): f"\\u{c:04x}" for c in range(0x20) if chr(c) not in _ESCAPES_TOML}
_ESCAPES_TOML[chr(0x7F)] = "\\u007f"
# "clave = valor  # comentario": se conserva todo menos el valor. Una cadena
# ("…" o '…') puede tener "#" adentro sin que sea un comentario.
_CLAVE_VALOR = re.compile(
    r"^(?P<antes>\s*(?P<clave>\w+)\s*=\s*)"
    r'(?P<valor>"(?:[^"\\\r\n]|\\.)*"|' + r"'[^'\r\n]*'|[^#\r\n]*?)"
    r"(?P<despues>\s*(#[^\r\n]*)?\r?\n?)$"
)


class ErrorConfiguracion(Exception):
    """El archivo de configuración falta, no se puede leer o tiene valores inválidos."""


class ErrorArchivoEnUso(ErrorConfiguracion):
    """No se pudo escribir config.toml porque otro programa lo tenía abierto; se puede reintentar."""


@dataclass(frozen=True)
class ConfigCaptura:
    """Región de pantalla a capturar, en píxeles físicos relativos al monitor."""

    monitor: int
    izquierda: int
    arriba: int
    ancho: int
    alto: int


@dataclass(frozen=True)
class ConfigZona:
    """Una zona opcional, en píxeles físicos relativos al monitor de [captura]."""

    activa: bool = False
    izquierda: int = 0
    arriba: int = 0
    ancho: int = 400
    alto: int = 60

    def region(self, monitor: int) -> ConfigCaptura:
        return ConfigCaptura(monitor, self.izquierda, self.arriba, self.ancho, self.alto)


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
    motor: str = "windows"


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
    guardar_historial: bool = False
    """Guardar el texto de los diálogos y su traducción (ver historial.py)."""

    @property
    def ruta_historial(self) -> Path:
        return self.ruta_cache.parent / "historial.sqlite"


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
    activo: bool
    posicion: str
    alto: int
    """Alto en píxeles físicos; para encima_de_region, debajo_de_region y personalizada."""
    izquierda: int
    """Solo para personalizada: píxeles físicos, relativos al monitor de [captura]."""
    arriba: int
    ancho: int
    tamano_letra: int
    """Tamaño de la traducción en píxeles lógicos (respeta el escalado de Windows)."""
    opacidad_fondo: float
    mostrar_original: bool


@dataclass(frozen=True)
class ConfigControl:
    modo: str
    """"automatico" (captura continua) o "manual" (solo cuando se pide)."""
    atajo: str
    """Tecla que pide la traducción en modo manual, normalizada ("Ctrl+Shift+T")."""
    atajo_zona: str
    """Tecla para marcar y traducir otra zona, en los dos modos; vacío = sin atajo."""
    barra: bool
    barra_izquierda: int
    """Posición de la barrita: píxeles físicos, relativos al monitor de [captura]."""
    barra_arriba: int


@dataclass(frozen=True)
class ConfigPerfil:
    activo: str
    """Perfil del juego en uso (perfiles/<activo>.toml); vacío = sin perfil."""
    ruta_glosario: Path = field(default=Path("glosario.json"), compare=False, metadata={"derivado": True})
    """El glosario de ese perfil. No está en config.toml: sale de activo."""


@dataclass(frozen=True)
class Atajo:
    modificadores: tuple[str, ...]
    """Los de MODIFICADORES_ATAJO, en ese orden."""
    tecla: str
    """F1-F24, A-Z o 0-9."""

    def __str__(self) -> str:
        return "+".join((*self.modificadores, self.tecla))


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
    control: ConfigControl
    perfil: ConfigPerfil
    zona_nombre: ConfigZona = ConfigZona()
    """Dónde sale el nombre de quien habla."""
    zona_opciones: ConfigZona = ConfigZona()
    """Dónde salen las opciones de respuesta."""


# Las claves que conoce el traductor en cada sección (los campos de su dataclass).
CLAVES_POR_SECCION: dict[str, tuple[str, ...]] = {
    nombre: tuple(campo.name for campo in fields(tipo) if not campo.metadata.get("derivado"))
    for nombre, tipo in get_type_hints(Configuracion).items()
}


def crear_configuracion_si_falta(ruta: Path, plantilla: Path = RUTA_EJEMPLO) -> bool:
    """Copia la plantilla a ruta si ruta no existe; nunca pisa un archivo existente.

    Devuelve True si lo creó.
    """
    if ruta.exists():
        return False
    try:
        datos = plantilla.read_bytes()
    except FileNotFoundError:
        raise ErrorConfiguracion(
            f"No se encontró {ruta.name} ni la plantilla {plantilla.name} para crearlo: {plantilla}"
        ) from None
    escribir_atomico(ruta, datos)
    return True


def cargar_configuracion(ruta: Path | str = RUTA_PREDETERMINADA) -> Configuracion:
    """Lee el archivo TOML y devuelve la configuración validada.

    El config.toml del proyecto se crea desde la plantilla si todavía no existe.
    """
    ruta = Path(ruta)
    if ruta == RUTA_PREDETERMINADA:
        crear_configuracion_si_falta(ruta)
    try:
        # utf-8-sig acepta archivos guardados con BOM (PowerShell 5.1, algunos editores).
        texto = ruta.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise ErrorConfiguracion(f"No se encontró el archivo de configuración: {ruta}") from None
    return cargar_configuracion_desde_texto(texto, ruta.parent, origen=str(ruta))


def cargar_configuracion_desde_texto(
    texto: str, carpeta_base: Path, origen: str = "config.toml"
) -> Configuracion:
    """Valida el contenido de un config.toml; las rutas relativas se toman desde carpeta_base."""
    try:
        datos = tomllib.loads(texto.removeprefix(BOM))
    except tomllib.TOMLDecodeError as error:
        raise ErrorConfiguracion(f"Error de sintaxis en {origen}: {error}") from None

    return Configuracion(
        captura=_leer_captura(_obtener_seccion(datos, "captura")),
        preprocesado=_leer_preprocesado(_obtener_seccion(datos, "preprocesado")),
        ocr=_leer_ocr(_obtener_seccion(datos, "ocr")),
        bucle=_leer_bucle(_obtener_seccion(datos, "bucle")),
        traduccion=_leer_traduccion(_obtener_seccion(datos, "traduccion"), carpeta_base),
        argos=_leer_argos(_obtener_seccion(datos, "argos"), carpeta_base),
        ollama=_leer_ollama(_obtener_seccion(datos, "ollama")),
        servidor=_leer_servidor(_obtener_seccion(datos, "servidor")),
        overlay=_leer_overlay(_obtener_seccion(datos, "overlay")),
        control=_leer_control(_seccion_opcional(datos, "control")),
        perfil=_leer_perfil(_seccion_opcional(datos, "perfil"), carpeta_base),
        zona_nombre=_leer_zona("zona_nombre", datos),
        zona_opciones=_leer_zona("zona_opciones", datos),
    )


def ruta_glosario_de_perfil(carpeta_perfiles: Path, nombre: str) -> Path:
    return carpeta_perfiles / f"{nombre}.glosario.json"


def hash_configuracion(datos: bytes) -> str:
    """Identifica una versión del archivo entre procesos: 12 hexadecimales del SHA-1."""
    return hashlib.sha1(datos).hexdigest()[:12]


def guardar_valores(ruta: Path | str, cambios: dict[str, dict[str, Valor]]) -> str:
    """Escribe valores en config.toml conservando el resto del archivo, comentarios incluidos.

    cambios es {seccion: {clave: valor}}. Solo se reemplaza el valor de cada
    clave dentro de su sección; una clave que no está se agrega al final de su
    sección. Si el resultado no es una configuración válida, no escribe nada.
    Devuelve el hash del contenido escrito.
    """
    ruta = Path(ruta)
    original = leer_texto_configuracion(ruta)
    fin_de_linea = "\r\n" if "\r\n" in original else "\n"
    lineas = original.removeprefix(BOM).splitlines(keepends=True)
    for seccion, valores in cambios.items():
        _escribir_en_seccion(lineas, seccion, valores, fin_de_linea, ruta)

    nuevo = "".join(lineas)
    cargar_configuracion_desde_texto(nuevo, ruta.parent, origen=str(ruta))
    _verificar_edicion(original.removeprefix(BOM), nuevo, cambios, ruta)
    datos = ((BOM if original.startswith(BOM) else "") + nuevo).encode("utf-8")
    escribir_atomico(ruta, datos)
    return hash_configuracion(datos)


def _verificar_edicion(
    original: str, nuevo: str, cambios: dict[str, dict[str, Valor]], ruta: Path
) -> None:
    """Comprueba que la edición línea por línea cambió esos valores y nada más.

    Una cadena de varias líneas puede contener algo que parece "clave = valor";
    editarlo cambiaría el texto de la cadena y no la clave.
    """
    try:
        esperado = tomllib.loads(original)
    except tomllib.TOMLDecodeError:
        return  # el original no se podía leer; alcanza con que el nuevo sea válido
    for seccion, valores in cambios.items():
        esperado.setdefault(seccion, {}).update(valores)
    if tomllib.loads(nuevo) != esperado:
        raise ErrorConfiguracion(
            f"No se pudo editar {ruta} sin alterar otras partes (¿una cadena de varias "
            "líneas con algo parecido a una clave?). Edita ese valor a mano."
        )


def leer_texto_configuracion(ruta: Path) -> str:
    """El texto de config.toml; los problemas de lectura salen como ErrorConfiguracion."""
    try:
        datos = ruta.read_bytes()
    except FileNotFoundError:
        raise ErrorConfiguracion(f"No se encontró el archivo de configuración: {ruta}") from None
    except OSError as error:
        # Casi siempre un bloqueo momentáneo (otro programa leyéndolo): vale reintentar.
        raise ErrorArchivoEnUso(f"No se pudo leer {ruta}: el archivo está en uso ({error})") from None
    try:
        # Se decodifican los bytes (y no read_text) para conservar los finales de línea \r\n.
        return datos.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ErrorConfiguracion(f"{ruta} no está guardado en UTF-8: {error}") from None


def guardar_region(ruta: Path | str, region: ConfigCaptura) -> str:
    """Escribe la región en [captura] (ver guardar_valores) y devuelve el hash escrito."""
    return guardar_valores(ruta, {"captura": asdict(region)})


def reemplazar_preprocesado(base: ConfigPreprocesado, **cambios: Any) -> ConfigPreprocesado:
    """Devuelve una copia con los cambios indicados, validados igual que al cargar el archivo."""
    return _leer_preprocesado(asdict(base) | cambios)


def validar_nombre(nombre: str) -> str:
    """El nombre de un perfil sin espacios al principio ni al final. El perfil es un
    archivo (perfiles/<nombre>.toml): no se aceptan los caracteres que Windows rechaza
    ni un punto final (Windows lo quita del nombre del archivo)."""
    limpio = nombre.strip()

    def invalido(motivo: str) -> ErrorConfiguracion:
        return ErrorConfiguracion(f"Nombre de perfil no válido {nombre!r}: {motivo}")

    if not limpio:
        raise invalido("está vacío")
    if len(limpio) > LARGO_MAXIMO_PERFIL:
        raise invalido(f"tiene más de {LARGO_MAXIMO_PERFIL} caracteres")
    if any(caracter in _PROHIBIDOS_EN_NOMBRE for caracter in limpio):
        raise invalido('no puede tener < > : " / \\ | ? * ni caracteres de control')
    if limpio.endswith("."):
        raise invalido("no puede terminar en punto")
    if limpio.casefold() == NOMBRE_SIN_PERFIL.casefold():
        raise invalido("es el de la opción «sin perfil»")
    if limpio.split(".")[0].strip().casefold() in _NOMBRES_RESERVADOS:
        raise invalido("Windows lo reserva para un dispositivo")
    return limpio


def leer_atajo(texto: str) -> Atajo:
    """Lee un atajo como "Ctrl+Shift+T": modificadores (Ctrl, Alt, Shift, Win; "Meta",
    como lo llama Qt, es Win) y al final una tecla F1-F24, A-Z o 0-9. No distingue
    mayúsculas. Una letra o un número solos no valen: robarían esa tecla al escribir."""

    def invalido(motivo: str) -> ErrorConfiguracion:
        return ErrorConfiguracion(f"Atajo no válido {texto!r}: {motivo}")

    if not texto.strip():
        raise invalido("está vacío")
    partes = [parte.strip() for parte in texto.split("+")]
    modificadores: list[str] = []
    teclas: list[tuple[int, str]] = []
    for indice, parte in enumerate(partes):
        modificador = _MODIFICADORES_POR_NOMBRE.get(parte.lower())
        if modificador is not None:
            if modificador in modificadores:
                raise invalido(f"{modificador} está repetido")
            modificadores.append(modificador)
            continue
        tecla = _tecla_de_atajo(parte)
        if tecla is None:
            raise invalido(
                f"parte desconocida: {parte!r} (usa F1-F24, A-Z o 0-9 con Ctrl, Alt, Shift o Win)"
            )
        teclas.append((indice, tecla))
    if len(teclas) != 1 or teclas[0][0] != len(partes) - 1:
        raise invalido("debe terminar en una tecla: F1-F24, A-Z o 0-9")
    tecla = teclas[0][1]
    if not modificadores and tecla not in _TECLAS_F:
        raise invalido("una letra o un número solos necesitan Ctrl, Alt, Shift o Win")
    return Atajo(tuple(sorted(modificadores, key=MODIFICADORES_ATAJO.index)), tecla)


_MODIFICADORES_POR_NOMBRE = {"ctrl": "Ctrl", "alt": "Alt", "shift": "Shift", "win": "Win", "meta": "Win"}
_TECLAS_F = frozenset(f"F{numero}" for numero in range(1, 25))


def _tecla_de_atajo(parte: str) -> str | None:
    """La tecla en su forma normal, o None si no es una tecla de atajo admitida."""
    mayuscula = parte.upper()
    if mayuscula in _TECLAS_F:
        return mayuscula
    if len(mayuscula) == 1 and ("A" <= mayuscula <= "Z" or "0" <= mayuscula <= "9"):
        return mayuscula
    return None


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
        escala=seccion.decimal("escala", *LIMITES_PREPROCESADO["escala"]),
        escala_grises=seccion.booleano("escala_grises"),
        contraste=seccion.decimal("contraste", *LIMITES_PREPROCESADO["contraste"]),
        binarizacion=seccion.opcion("binarizacion", BINARIZACIONES),
        umbral=seccion.entero("umbral", *LIMITES_PREPROCESADO["umbral"]),
        invertir=seccion.booleano("invertir"),
    )


def _leer_ocr(valores: dict[str, Any]) -> ConfigOCR:
    seccion = _LectorSeccion("ocr", valores)
    return ConfigOCR(
        idioma=seccion.texto("idioma"),
        motor=seccion.opcion("motor", MOTORES_OCR, por_defecto="windows"),
    )


def _leer_bucle(valores: dict[str, Any]) -> ConfigBucle:
    seccion = _LectorSeccion("bucle", valores)
    return ConfigBucle(
        intervalo_ms=seccion.entero("intervalo_ms", *LIMITES_BUCLE["intervalo_ms"]),
        umbral_cambio=seccion.decimal("umbral_cambio", *LIMITES_BUCLE["umbral_cambio"]),
        tiempo_estable_ms=seccion.entero("tiempo_estable_ms", *LIMITES_BUCLE["tiempo_estable_ms"]),
        min_caracteres=seccion.entero("min_caracteres", *LIMITES_BUCLE["min_caracteres"]),
        similitud_repetida=seccion.decimal("similitud_repetida", *LIMITES_BUCLE["similitud_repetida"]),
    )


def _leer_traduccion(valores: dict[str, Any], carpeta_base: Path) -> ConfigTraduccion:
    seccion = _LectorSeccion("traduccion", valores)
    return ConfigTraduccion(
        motor=seccion.opcion("motor", MOTORES_TRADUCCION),
        cache=seccion.booleano("cache"),
        ruta_cache=seccion.ruta("ruta_cache", carpeta_base),
        guardar_historial=seccion.booleano("guardar_historial", por_defecto=False),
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
        contexto=seccion.entero("contexto", *LIMITES_OLLAMA["contexto"]),
        tiempo_espera_s=seccion.decimal("tiempo_espera_s", *LIMITES_OLLAMA["tiempo_espera_s"]),
        reintento_s=seccion.decimal("reintento_s", *LIMITES_OLLAMA["reintento_s"]),
        temperatura=seccion.decimal("temperatura", *LIMITES_OLLAMA["temperatura"]),
    )


def _leer_zona(nombre: str, datos: dict[str, Any]) -> ConfigZona:
    seccion = _LectorSeccion(nombre, _seccion_opcional(datos, nombre))
    defecto = ZONA_POR_DEFECTO
    return ConfigZona(
        activa=seccion.booleano("activa", por_defecto=defecto["activa"]),
        izquierda=seccion.entero("izquierda", 0, 20_000, por_defecto=defecto["izquierda"]),
        arriba=seccion.entero("arriba", 0, 20_000, por_defecto=defecto["arriba"]),
        ancho=seccion.entero("ancho", 1, 20_000, por_defecto=defecto["ancho"]),
        alto=seccion.entero("alto", 1, 20_000, por_defecto=defecto["alto"]),
    )


def _leer_overlay(valores: dict[str, Any]) -> ConfigOverlay:
    seccion = _LectorSeccion("overlay", valores)
    defecto = OVERLAY_POR_DEFECTO
    return ConfigOverlay(
        activo=seccion.booleano("activo", por_defecto=defecto["activo"]),
        posicion=seccion.opcion("posicion", POSICIONES_OVERLAY),
        alto=seccion.entero("alto", *LIMITES_OVERLAY["alto"]),
        izquierda=seccion.entero("izquierda", *LIMITES_OVERLAY["izquierda"], por_defecto=defecto["izquierda"]),
        arriba=seccion.entero("arriba", *LIMITES_OVERLAY["arriba"], por_defecto=defecto["arriba"]),
        ancho=seccion.entero("ancho", *LIMITES_OVERLAY["ancho"], por_defecto=defecto["ancho"]),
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


def _leer_control(valores: dict[str, Any]) -> ConfigControl:
    seccion = _LectorSeccion("control", valores)
    defecto = CONTROL_POR_DEFECTO
    texto_atajo = seccion.texto("atajo", por_defecto=defecto["atajo"])
    try:
        atajo = leer_atajo(texto_atajo)
    except ErrorConfiguracion as error:
        raise ErrorConfiguracion(f"[control].atajo: {error}") from None
    return ConfigControl(
        modo=seccion.opcion("modo", MODOS_CONTROL, por_defecto=defecto["modo"]),
        atajo=str(atajo),
        atajo_zona=_leer_atajo_zona(valores, str(atajo)),
        barra=seccion.booleano("barra", por_defecto=defecto["barra"]),
        barra_izquierda=seccion.entero(
            "barra_izquierda", *LIMITES_CONTROL["barra_izquierda"], por_defecto=defecto["barra_izquierda"]
        ),
        barra_arriba=seccion.entero(
            "barra_arriba", *LIMITES_CONTROL["barra_arriba"], por_defecto=defecto["barra_arriba"]
        ),
    )


def _leer_atajo_zona(valores: dict[str, Any], atajo: str) -> str:
    texto = valores.get("atajo_zona")
    if texto is None:
        # La clave llegó después: no le quita su tecla a quien ya la usaba para traducir.
        de_fabrica = CONTROL_POR_DEFECTO["atajo_zona"]
        return "" if atajo == de_fabrica else de_fabrica
    if not isinstance(texto, str):
        raise ErrorConfiguracion(f"[control].atajo_zona debe ser un texto (valor recibido: {texto!r})")
    if not texto.strip():
        return ""
    try:
        return str(leer_atajo(texto))
    except ErrorConfiguracion as error:
        raise ErrorConfiguracion(f"[control].atajo_zona: {error}") from None


def _leer_perfil(valores: dict[str, Any], carpeta_base: Path) -> ConfigPerfil:
    # _LectorSeccion.texto exige un texto no vacío; acá vacío significa "sin perfil".
    activo = valores.get("activo", PERFIL_POR_DEFECTO["activo"])
    if not isinstance(activo, str):
        raise ErrorConfiguracion(
            f"[perfil].activo debe ser un texto (valor recibido: {activo!r})"
        )
    if not activo.strip():
        return ConfigPerfil("", carpeta_base / "glosario.json")
    try:
        nombre = validar_nombre(activo)
        return ConfigPerfil(nombre, ruta_glosario_de_perfil(carpeta_base / CARPETA_PERFILES, nombre))
    except ErrorConfiguracion as error:
        raise ErrorConfiguracion(f"[perfil].activo: {error}") from None


def _escribir_en_seccion(
    lineas: list[str], seccion: str, valores: dict[str, Valor], fin_de_linea: str, ruta: Path
) -> None:
    cabecera = re.compile(rf"^\s*\[{re.escape(seccion)}\]\s*(#.*)?$")
    inicio = next((i for i, linea in enumerate(lineas) if cabecera.match(linea)), None)
    if inicio is None:
        if seccion not in {campo.name for campo in fields(Configuracion)}:
            raise ErrorConfiguracion(f"Sección desconocida [{seccion}] en {ruta}")
        _agregar_seccion(lineas, seccion, valores, fin_de_linea)
        return
    fin = next(
        (i for i in range(inicio + 1, len(lineas)) if _CABECERA_SECCION.match(lineas[i])),
        len(lineas),
    )

    pendientes = dict(valores)
    for indice in range(inicio + 1, fin):
        coincidencia = _CLAVE_VALOR.match(lineas[indice])
        if coincidencia and coincidencia["clave"] in pendientes:
            valor = formatear_valor(pendientes.pop(coincidencia["clave"]))
            lineas[indice] = f"{coincidencia['antes']}{valor}{coincidencia['despues']}"
    if not pendientes:
        return

    # Las claves que faltan van tras la última línea con contenido de la sección.
    ultima = fin
    while ultima > inicio + 1 and not lineas[ultima - 1].strip():
        ultima -= 1
    if not lineas[ultima - 1].endswith(("\n", "\r")):
        lineas[ultima - 1] += fin_de_linea
    lineas[ultima:ultima] = [
        f"{clave} = {formatear_valor(valor)}{fin_de_linea}" for clave, valor in pendientes.items()
    ]


def _agregar_seccion(
    lineas: list[str], seccion: str, valores: dict[str, Valor], fin_de_linea: str
) -> None:
    """Una sección que el archivo no tiene (un config.toml anterior) va al final,
    tras una línea en blanco."""
    if lineas and not lineas[-1].endswith(("\n", "\r")):
        lineas[-1] += fin_de_linea
    if lineas and lineas[-1].strip():
        lineas.append(fin_de_linea)
    lineas.append(f"[{seccion}]{fin_de_linea}")
    lineas.extend(f"{clave} = {formatear_valor(valor)}{fin_de_linea}" for clave, valor in valores.items())


def formatear_valor(valor: Valor) -> str:
    if isinstance(valor, bool):
        return "true" if valor else "false"
    if isinstance(valor, (int, float)):
        return repr(valor)
    if isinstance(valor, str):
        return '"' + "".join(_ESCAPES_TOML.get(c, c) for c in valor) + '"'
    raise TypeError(f"Tipo de valor no compatible con config.toml: {type(valor).__name__}")


def escribir_atomico(ruta: Path, datos: bytes) -> None:
    temporal = ruta.with_name(ruta.name + ".tmp")
    try:
        temporal.write_bytes(datos)
    except OSError as error:
        raise ErrorArchivoEnUso(f"No se pudo escribir {temporal}: {error}") from None
    for intento in range(1, REINTENTOS_ESCRITURA + 1):
        try:
            temporal.replace(ruta)
            return
        except PermissionError:
            # Otro proceso (servidor o panel) puede estar leyendo el archivo justo ahora.
            if intento == REINTENTOS_ESCRITURA:
                temporal.unlink(missing_ok=True)
                raise ErrorArchivoEnUso(
                    f"No se pudo escribir {ruta}: el archivo está en uso por otro programa"
                ) from None
            time.sleep(ESPERA_REINTENTO_S)


def _obtener_seccion(datos: dict[str, Any], nombre: str) -> dict[str, Any]:
    seccion = datos.get(nombre)
    if not isinstance(seccion, dict):
        raise ErrorConfiguracion(f"Falta la sección [{nombre}] en config.toml")
    return seccion


def _seccion_opcional(datos: dict[str, Any], nombre: str) -> dict[str, Any]:
    """Una sección que puede faltar (llegó después: un config.toml anterior no la tiene)."""
    seccion = datos.get(nombre, {})
    if not isinstance(seccion, dict):
        raise ErrorConfiguracion(
            f"[{nombre}] debe ser una sección: una línea [{nombre}] y sus valores debajo"
        )
    return seccion


class _LectorSeccion:
    """Lee valores de una sección validando tipo y rango, con mensajes que dicen dónde está el error."""

    def __init__(self, nombre: str, valores: dict[str, Any]) -> None:
        self._nombre = nombre
        self._valores = valores

    def entero(
        self, clave: str, minimo: int, maximo: int | None = None, por_defecto: int | None = None
    ) -> int:
        valor = self._obtener(clave, por_defecto)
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

    def booleano(self, clave: str, por_defecto: bool | None = None) -> bool:
        valor = self._obtener(clave, por_defecto)
        if not isinstance(valor, bool):
            raise self._error(clave, "debe ser true o false", valor)
        return valor

    def opcion(self, clave: str, opciones: tuple[str, ...], por_defecto: str | None = None) -> str:
        valor = self._obtener(clave, por_defecto)
        if valor not in opciones:
            lista = ", ".join(f'"{opcion}"' for opcion in opciones)
            raise self._error(clave, f"debe ser uno de: {lista}", valor)
        return valor

    def texto(self, clave: str, por_defecto: str | None = None) -> str:
        valor = self._obtener(clave, por_defecto)
        if not isinstance(valor, str) or not valor.strip():
            raise self._error(clave, "debe ser un texto no vacío", valor)
        return valor.strip()

    def ruta(self, clave: str, carpeta_base: Path) -> Path:
        """Ruta absoluta; si en el archivo es relativa, se toma desde carpeta_base."""
        ruta = Path(self.texto(clave))
        return ruta if ruta.is_absolute() else (carpeta_base / ruta).resolve()

    def _obtener(self, clave: str, por_defecto: Any = None) -> Any:
        if clave not in self._valores:
            if por_defecto is not None:
                return por_defecto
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
