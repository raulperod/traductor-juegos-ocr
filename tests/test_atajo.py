"""Pruebas del atajo global (RegisterHotKey). Nunca usan F9 ni otra tecla común:
mientras un atajo está registrado, las demás ventanas no reciben esa tecla."""

import ctypes
import sys

import pytest

from traductor.configuracion import leer_atajo

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="solo en Windows")

from tests.conftest import esperar_qt  # noqa: E402
from traductor.ui.atajo import WM_HOTKEY, AtajoGlobal, codigos_win32  # noqa: E402

PRUEBA = leer_atajo("Ctrl+Alt+Shift+F24")
OTRO = leer_atajo("Ctrl+Alt+Shift+F23")


@pytest.mark.parametrize(
    "texto, codigos",
    [
        ("F9", (0x4000, 0x78)),
        ("F1", (0x4000, 0x70)),
        ("F24", (0x4000, 0x87)),
        ("Ctrl+Shift+T", (0x4006, 0x54)),
        ("Alt+5", (0x4001, 0x35)),
        ("Win+F12", (0x4008, 0x7B)),
    ],
)
def test_codigos_win32(texto, codigos):
    assert codigos_win32(leer_atajo(texto)) == codigos


def test_wm_hotkey_emite_pulsado(app):
    atajo = AtajoGlobal()
    assert atajo.registrar(PRUEBA) is None
    try:
        pulsos = []
        atajo.pulsado.connect(lambda: pulsos.append(1))
        # Sin pulsar teclas de verdad: el mismo mensaje que mandaría Windows, a este hilo.
        hilo = ctypes.windll.kernel32.GetCurrentThreadId()
        assert ctypes.windll.user32.PostThreadMessageW(hilo, WM_HOTKEY, atajo.id, 0)
        esperar_qt(lambda: pulsos)
        assert pulsos == [1]
    finally:
        atajo.quitar()


def test_un_atajo_ocupado_devuelve_el_motivo(app):
    primero, segundo = AtajoGlobal(), AtajoGlobal()
    assert primero.registrar(PRUEBA) is None
    try:
        assert segundo.registrar(PRUEBA) == "El atajo Ctrl+Alt+Shift+F24 ya lo usa otro programa"
        assert segundo.registrado is None
    finally:
        primero.quitar()
        segundo.quitar()


def test_quitar_y_registrar_otro_liberan_la_tecla(app):
    primero, segundo, tercero = AtajoGlobal(), AtajoGlobal(), AtajoGlobal()
    try:
        assert primero.registrar(PRUEBA) is None
        assert primero.registrar(OTRO) is None  # reemplaza al anterior
        assert primero.registrado == OTRO
        assert segundo.registrar(PRUEBA) is None
        primero.quitar()
        assert primero.registrado is None
        assert tercero.registrar(OTRO) is None
    finally:
        for atajo in (primero, segundo, tercero):
            atajo.quitar()
