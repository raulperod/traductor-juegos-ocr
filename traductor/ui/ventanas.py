"""Qué ventanas hay abiertas y cuál está al frente: solo su título y su clase.

Nunca se abre el proceso del juego: los anti-trampas podrían sancionarlo. GetWindowTextW
lee el título que guarda Windows, sin mandarle ningún mensaje al otro programa.
"""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes

from traductor.asociaciones import Ventana

DWMWA_CLOAKED = 14
LARGO_CLASE = 256
CLASES_DEL_ESCRITORIO = frozenset({"Progman", "WorkerW", "Shell_TrayWnd"})
# Estos prefijos llevan un número que cambia cada vez que se abre el programa.
CLASES_VARIABLES = ("Afx:", "HwndWrapper[")

_user32 = ctypes.WinDLL("user32")
_dwmapi = ctypes.WinDLL("dwmapi")
_AVISO_VENTANA = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
_user32.GetForegroundWindow.restype = wintypes.HWND
_user32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
_user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
_user32.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
_user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
_user32.IsWindowVisible.argtypes = (wintypes.HWND,)
_user32.EnumWindows.argtypes = (_AVISO_VENTANA, wintypes.LPARAM)
_dwmapi.DwmGetWindowAttribute.argtypes = (wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD)


def ventana_al_frente() -> Ventana | None:
    """None si no hay, no tiene título o es del traductor."""
    hwnd = _user32.GetForegroundWindow()
    return _leer(hwnd) if hwnd else None


def ventanas_abiertas() -> list[Ventana]:
    """Las que se ven en la barra de tareas, más o menos: visibles y con título."""
    encontradas: list[Ventana] = []

    @_AVISO_VENTANA
    def anotar(hwnd: int, _dato: int) -> bool:
        if _user32.IsWindowVisible(hwnd) and not _oculta_por_windows(hwnd):
            ventana = _leer(hwnd)
            if ventana is not None and ventana not in encontradas:
                encontradas.append(ventana)
        return True

    _user32.EnumWindows(anotar, 0)
    return sorted(encontradas, key=lambda ventana: ventana.titulo.casefold())


def clase_estable(clase: str) -> str:
    """La clase para guardar en una asociación; vacía si cambia en cada arranque."""
    return "" if clase.startswith(CLASES_VARIABLES) else clase


def _leer(hwnd: int) -> Ventana | None:
    proceso = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(proceso))
    if proceso.value == os.getpid():
        return None
    texto = ctypes.create_unicode_buffer(_user32.GetWindowTextLengthW(hwnd) + 1)
    _user32.GetWindowTextW(hwnd, texto, len(texto))
    clase = ctypes.create_unicode_buffer(LARGO_CLASE)
    _user32.GetClassNameW(hwnd, clase, LARGO_CLASE)
    if not texto.value.strip() or clase.value in CLASES_DEL_ESCRITORIO:
        return None
    return Ventana(texto.value.strip(), clase.value)


def _oculta_por_windows(hwnd: int) -> bool:
    # Las aplicaciones de la Tienda suspendidas figuran como visibles sin estarlo.
    oculta = wintypes.DWORD()
    _dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(oculta), ctypes.sizeof(oculta))
    return bool(oculta.value)
