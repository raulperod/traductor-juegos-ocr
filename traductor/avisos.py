"""Mensajes para el usuario, también cuando el traductor corre sin consola.

El acceso directo abre el traductor con pythonw.exe, que no tiene consola:
sys.stdout y sys.stderr son None y lo que se imprime se pierde. En ese caso
los avisos se muestran en una ventana de Windows.
"""

from __future__ import annotations

import ctypes
import io
import logging
import os
import sys
from collections.abc import Callable

TITULO = "Traductor de diálogos"
# Estilos de MessageBoxW: botón Aceptar, ícono de advertencia, al frente.
MB_OK = 0x0
MB_ICONWARNING = 0x30
MB_SETFOREGROUND = 0x10000
MB_TOPMOST = 0x40000

_sin_consola = False
"""Se arrancó sin consola (las salidas se reemplazaron por os.devnull)."""


def hay_consola() -> bool:
    return not _sin_consola and sys.stderr is not None


def preparar_salidas() -> None:
    """Deja sys.stdout y sys.stderr listos para escribir cualquier texto.

    - Sin consola (None) los reemplaza por os.devnull: algunas bibliotecas no
      esperan None (uvicorn consulta sys.stdout.isatty() al configurar sus
      registros y el traductor no arrancaba). Se recuerda que no hay consola,
      para que los avisos sigan yendo a una ventana.
    - Con la salida redirigida a un archivo o a otro programa, Windows usa
      cp1252, que no tiene caracteres como "▼" o "→": se escriben como "?" en
      lugar de lanzar UnicodeEncodeError (el panel se cerraba al imprimir su
      mensaje de arranque, y con él el traductor).
    """
    global _sin_consola
    if sys.stdout is None or sys.stderr is None:
        _sin_consola = True
        nulo = open(os.devnull, "w", encoding="utf-8")  # vive lo que el proceso
        sys.stdout = sys.stdout or nulo
        sys.stderr = sys.stderr or nulo
    for salida in (sys.stdout, sys.stderr):
        # Python abre stdout redirigido con "surrogateescape", que también falla con "▼".
        if isinstance(salida, io.TextIOWrapper) and salida.errors in ("strict", "surrogateescape"):
            salida.reconfigure(errors="replace")


def avisar(mensaje: str) -> None:
    """Muestra el mensaje en la consola o, si no hay, en una ventana."""
    if hay_consola():
        print(mensaje, file=sys.stderr)
    else:
        mostrar_ventana(mensaje)


def mostrar_ventana(mensaje: str) -> None:
    """Ventana de aviso de Windows; espera a que el usuario la cierre."""
    ctypes.windll.user32.MessageBoxW(
        None, mensaje, TITULO, MB_OK | MB_ICONWARNING | MB_SETFOREGROUND | MB_TOPMOST
    )


def ejecutar_con_avisos(principal: Callable[[], int]) -> int:
    """Corre principal() y devuelve su código de salida.

    Sin consola, un error inesperado se muestra en una ventana (si no, el
    traductor simplemente no abriría); con consola se deja pasar con su traceback.
    """
    preparar_salidas()
    try:
        return principal()
    except Exception as error:
        from traductor.registro import archivo_actual

        logging.getLogger("traductor").exception("Error inesperado")
        if hay_consola():
            raise
        ruta = archivo_actual()
        detalles = f"\n\nDetalles en {ruta}" if ruta is not None else ""
        mostrar_ventana(f"Error inesperado: {error}{detalles}")
        return 1
