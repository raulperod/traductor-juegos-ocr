"""Registro en archivo de lo que pasa en el traductor, para entender las fallas.

Cada proceso escribe el suyo (registro/servidor.log y registro/panel.log): en Windows dos
procesos no pueden reciclar el mismo archivo mientras el otro lo tiene abierto. Se
recicla solo (TAMANO_MAXIMO y COPIAS anteriores). Guarda INFO del traductor y WARNING de
las bibliotecas; nunca el texto de los diálogos, para poder compartirlo en un reporte.

Los errores no capturados (sys.excepthook, también los de los slots de Qt, y
threading.excepthook) quedan con su traceback.
"""

from __future__ import annotations

import logging
import platform
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

CARPETA_REGISTRO = Path(__file__).resolve().parent.parent / "registro"
TAMANO_MAXIMO = 1_000_000  # bytes por archivo
COPIAS = 3
FORMATO = "%(asctime)s %(levelname)s %(name)s: %(message)s"
FORMATO_FECHA = "%Y-%m-%d %H:%M:%S"

_registro = logging.getLogger("traductor.registro")
_manejadores: list[logging.Handler] = []
_ganchos_originales: tuple | None = None
_archivo: Path | None = None


class _FiltroTraductor(logging.Filter):
    """INFO y más del traductor; de las bibliotecas, solo advertencias y errores."""

    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno >= logging.WARNING or record.name.startswith("traductor")


def configurar_registro(
    proceso: str, carpeta: Path = CARPETA_REGISTRO, consola: bool | None = None
) -> Path:
    """Empieza a registrar en carpeta/<proceso>.log y devuelve esa ruta.

    Con consola (por defecto, si el proceso tiene una) las advertencias también se ven
    en pantalla, como antes. Llamarla otra vez reemplaza la configuración anterior.
    """
    global _archivo
    restablecer_registro()
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / f"{proceso}.log"

    archivo = RotatingFileHandler(ruta, maxBytes=TAMANO_MAXIMO, backupCount=COPIAS, encoding="utf-8")
    archivo.setFormatter(logging.Formatter(FORMATO, FORMATO_FECHA))
    archivo.addFilter(_FiltroTraductor())
    _manejadores.append(archivo)
    if consola is None:
        from traductor.avisos import hay_consola  # aquí: avisos usa este módulo

        consola = hay_consola()
    if consola:
        pantalla = logging.StreamHandler(sys.stderr)
        pantalla.setLevel(logging.WARNING)
        pantalla.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
        _manejadores.append(pantalla)

    raiz = logging.getLogger()
    for manejador in _manejadores:
        raiz.addHandler(manejador)
    raiz.setLevel(logging.INFO)
    _instalar_ganchos()
    _archivo = ruta
    from traductor import __version__

    _registro.info(
        "Inicio del %s: traductor %s, Python %s, Windows %s (%s)",
        proceso, __version__, platform.python_version(), platform.release(), platform.version(),
    )
    return ruta


def archivo_actual() -> Path | None:
    """El archivo donde se está registrando, o None si no se configuró."""
    return _archivo


def restablecer_registro() -> None:
    """Quita lo que puso configurar_registro (cierra el archivo y devuelve los ganchos)."""
    global _ganchos_originales, _archivo
    raiz = logging.getLogger()
    for manejador in _manejadores:
        raiz.removeHandler(manejador)
        manejador.close()
    _manejadores.clear()
    if _ganchos_originales is not None:
        sys.excepthook, threading.excepthook = _ganchos_originales
        _ganchos_originales = None
    _archivo = None


def _instalar_ganchos() -> None:
    global _ganchos_originales
    anterior_sys, anterior_hilos = sys.excepthook, threading.excepthook
    _ganchos_originales = (anterior_sys, anterior_hilos)

    def gancho_sys(tipo, valor, traza):
        if not issubclass(tipo, KeyboardInterrupt):
            _registro.critical("Error no capturado", exc_info=(tipo, valor, traza))
        anterior_sys(tipo, valor, traza)

    def gancho_hilos(argumentos):
        if argumentos.exc_type is not SystemExit:
            _registro.critical(
                "Error no capturado en el hilo %s",
                argumentos.thread.name if argumentos.thread else "?",
                exc_info=(argumentos.exc_type, argumentos.exc_value, argumentos.exc_traceback),
            )
        anterior_hilos(argumentos)

    sys.excepthook = gancho_sys
    threading.excepthook = gancho_hilos
