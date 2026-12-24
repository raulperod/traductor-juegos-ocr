"""Atajo global: una tecla que funciona con el juego en primer plano. Hay dos: pedir la
traducción en modo manual y marcar otra zona.

Usa RegisterHotKey de Windows (no toca el proceso del juego). Mientras está
registrado, Windows no le pasa esa tecla a ninguna otra ventana: por eso el panel
registra el de traducir solo en modo manual, y el de otra zona se puede dejar vacío. WM_HOTKEY llega como mensaje del hilo de Qt (el
que lo registró) y lo ve un filtro de eventos nativos.
"""

from __future__ import annotations

import ctypes
import itertools
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication, QObject, Signal

from traductor.configuracion import Atajo

WM_HOTKEY = 0x0312
MOD_ALT = 0x1
MOD_CONTROL = 0x2
MOD_SHIFT = 0x4
MOD_WIN = 0x8
MOD_NOREPEAT = 0x4000  # mantener la tecla apretada no repite el pedido
ERROR_HOTKEY_ALREADY_REGISTERED = 1409
VK_F1 = 0x70

_MODIFICADORES = {"Ctrl": MOD_CONTROL, "Alt": MOD_ALT, "Shift": MOD_SHIFT, "Win": MOD_WIN}
# Cada atajo del proceso necesita su propio id.
_ids = itertools.count(0xA000)

# Instancia propia (con el último error de Windows): los prototipos no tocan ctypes.windll.
_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.RegisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT)
_user32.RegisterHotKey.restype = wintypes.BOOL
_user32.UnregisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int)
_user32.UnregisterHotKey.restype = wintypes.BOOL


def codigos_win32(atajo: Atajo) -> tuple[int, int]:
    """(modificadores, tecla virtual) para RegisterHotKey."""
    modificadores = MOD_NOREPEAT
    for modificador in atajo.modificadores:
        modificadores |= _MODIFICADORES[modificador]
    tecla = atajo.tecla
    # F1-F24 son consecutivas; letras y números usan su código ASCII en mayúscula.
    virtual = VK_F1 + int(tecla[1:]) - 1 if len(tecla) > 1 else ord(tecla)
    return modificadores, virtual


class AtajoGlobal(QObject):
    pulsado = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.id = next(_ids)
        self._registrado: Atajo | None = None
        self._filtro = _FiltroAtajo(self)

    @property
    def registrado(self) -> Atajo | None:
        return self._registrado

    def registrar(self, atajo: Atajo) -> str | None:
        """Registra el atajo (quita el anterior). Devuelve None si se pudo; si no, el motivo."""
        self.quitar()
        if not _user32.RegisterHotKey(None, self.id, *codigos_win32(atajo)):
            codigo = ctypes.get_last_error()
            if codigo == ERROR_HOTKEY_ALREADY_REGISTERED:
                return f"El atajo {atajo} ya lo usa otro programa"
            return f"No se pudo registrar el atajo {atajo} (error {codigo})"
        self._registrado = atajo
        # El filtro está instalado solo mientras hay un atajo registrado.
        QCoreApplication.instance().installNativeEventFilter(self._filtro)
        return None

    def quitar(self) -> None:
        """Libera la tecla para las demás ventanas."""
        if self._registrado is None:
            return
        _user32.UnregisterHotKey(None, self.id)
        QCoreApplication.instance().removeNativeEventFilter(self._filtro)
        self._registrado = None


class _FiltroAtajo(QAbstractNativeEventFilter):
    def __init__(self, atajo: AtajoGlobal) -> None:
        super().__init__()
        self._atajo = atajo

    def nativeEventFilter(self, tipo, mensaje):  # noqa: N802 (nombre de Qt)
        if bytes(tipo) == b"windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(mensaje))
            if msg.message == WM_HOTKEY and msg.wParam == self._atajo.id:
                self._atajo.pulsado.emit()
        return False, 0
