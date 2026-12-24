"""Pruebas de la barrita flotante (modo y botón Traducir), con ventanas Qt reales."""

import ctypes
import sys
from ctypes import wintypes

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="solo en Windows")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tests.conftest import esperar_qt, procesar_eventos  # noqa: E402
from traductor.ui import barra as barra_modulo  # noqa: E402
from traductor.ui.barra import (  # noqa: E402
    ANCHO_MAXIMO_AVISO,
    TEXTO_LEYENDO,
    TEXTO_TRADUCIR,
    VentanaBarra,
)
from traductor.ui.overlay import WDA_EXCLUDEFROMCAPTURE  # noqa: E402

GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000


@pytest.fixture
def barra(app):
    barra = VentanaBarra()
    barra.show()
    procesar_eventos(50)
    yield barra
    barra.close()


def test_traducir_solo_en_manual_con_conexion_y_sin_rafaga(barra):
    barra.mostrar_estado("automatico", True, False)
    assert barra.boton_auto.isChecked() and barra.boton_traducir.isHidden()  # en Auto no hace falta
    barra.mostrar_estado("manual", False, False)
    assert barra.boton_manual.isChecked() and not barra.boton_traducir.isHidden()
    assert not barra.boton_traducir.isEnabled()
    barra.mostrar_estado("manual", True, False)
    assert barra.boton_traducir.isEnabled() and barra.boton_traducir.text() == TEXTO_TRADUCIR
    barra.mostrar_estado("manual", True, True)
    assert not barra.boton_traducir.isEnabled() and barra.boton_traducir.text() == TEXTO_LEYENDO
    assert barra.boton_traducir.property("leyendo") is True  # en ámbar, no como deshabilitado


def test_traducir_muestra_el_atajo(barra):
    barra.mostrar_estado("manual", True, False)
    barra.mostrar_atajo("F9")
    assert barra.boton_traducir.text() == "Traducir · F9"
    barra.mostrar_atajo(None)
    assert barra.boton_traducir.text() == TEXTO_TRADUCIR


def test_ajustes_tiene_texto_e_icono(barra):
    assert barra.boton_ajustes.text() == "Ajustes"
    assert not barra.boton_ajustes.icon().isNull()


def test_un_aviso_largo_no_ensancha_la_barra_sin_limite(barra):
    largo = "El atajo Ctrl+Alt+Shift+F24 ya lo usa otro programa y no se pudo registrar"
    barra.avisar(largo)
    procesar_eventos(50)
    assert barra.etiqueta_aviso.width() <= ANCHO_MAXIMO_AVISO
    assert largo in barra.etiqueta_aviso.toolTip()


def test_botones_emiten_sus_senales_y_mostrar_estado_no(barra):
    pedidos, modos, ajustes = [], [], []
    barra.pedido_traduccion.connect(lambda: pedidos.append(1))
    barra.modo_elegido.connect(modos.append)
    barra.ajustes_pedidos.connect(lambda: ajustes.append(1))
    barra.mostrar_estado("automatico", True, False)
    barra.boton_auto.click()  # el modo que ya está: no emite
    barra.boton_manual.click()
    barra.mostrar_estado("manual", True, False)
    barra.boton_traducir.click()
    barra.boton_auto.click()
    barra.boton_ajustes.click()
    assert (pedidos, modos, ajustes) == ([1], ["manual", "automatico"], [1])


def _raton(barra, tipo, local: QPoint, global_: QPoint, botones) -> None:
    evento = QMouseEvent(
        tipo, QPointF(local), QPointF(global_), Qt.MouseButton.LeftButton, botones,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(barra, evento)


def test_soltar_tras_arrastrar_avisa_la_posicion_fisica(barra):
    movidas = []
    barra.movida.connect(lambda x, y: movidas.append((x, y)))
    barra.ubicar(QPoint(100, 100), QPoint(0, 0), 1.5)
    procesar_eventos(50)
    izquierdo = Qt.MouseButton.LeftButton
    _raton(barra, QEvent.Type.MouseButtonPress, QPoint(5, 5), QPoint(105, 105), izquierdo)
    _raton(barra, QEvent.Type.MouseMove, QPoint(25, 15), QPoint(125, 115), izquierdo)
    _raton(barra, QEvent.Type.MouseButtonRelease, QPoint(25, 15), QPoint(125, 115), Qt.MouseButton.NoButton)
    assert barra.pos() == QPoint(120, 110)
    assert movidas == [(180, 165)]


def test_un_clic_sin_arrastrar_no_mueve_la_barra(barra):
    movidas = []
    barra.movida.connect(lambda x, y: movidas.append((x, y)))
    barra.ubicar(QPoint(100, 100), QPoint(0, 0), 1.0)
    izquierdo = Qt.MouseButton.LeftButton
    _raton(barra, QEvent.Type.MouseButtonPress, QPoint(5, 5), QPoint(105, 105), izquierdo)
    _raton(barra, QEvent.Type.MouseButtonRelease, QPoint(5, 5), QPoint(105, 105), Qt.MouseButton.NoButton)
    assert movidas == []


def test_la_barra_no_toma_el_foco_ni_sale_en_la_captura(barra):
    # El centro de la barrita son botones, no fondo: en lugar de buscar el color en una
    # captura, se lee la afinidad de la ventana (lo mismo que mira mss).
    esperar_qt(lambda: barra.excluida)
    hwnd = int(barra.winId())
    afinidad = wintypes.DWORD()
    assert ctypes.windll.user32.GetWindowDisplayAffinity(hwnd, ctypes.byref(afinidad))
    assert afinidad.value == WDA_EXCLUDEFROMCAPTURE
    estilo = ctypes.windll.user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    assert estilo & WS_EX_NOACTIVATE


def test_avisar_agrega_el_motivo_a_la_ayuda(barra):
    barra.avisar("El atajo F9 ya lo usa otro programa")
    assert "ya lo usa otro programa" in barra.toolTip()
    barra.avisar(None)
    assert "ya lo usa" not in barra.toolTip()


def test_leyendo_no_corta_el_texto_ni_cambia_el_tamano(barra):
    barra.mostrar_estado("manual", True, False)
    procesar_eventos(50)
    tamano = barra.size()
    barra.mostrar_estado("manual", True, True)
    procesar_eventos(50)
    assert barra.boton_traducir.width() >= barra.boton_traducir.sizeHint().width()
    assert barra.size() == tamano


def test_un_aviso_se_ve_en_la_barra(barra):
    # Una ventana que no toma el foco no muestra ayudas emergentes: el aviso va a la vista.
    barra.avisar("El atajo F9 ya lo usa otro programa")
    procesar_eventos(50)
    assert barra.etiqueta_aviso.isVisible()
    assert "ya lo usa otro programa" in barra.etiqueta_aviso.text()
    barra.avisar(None)
    assert not barra.etiqueta_aviso.isVisible()


def test_si_no_se_puede_excluir_de_la_captura_lo_dice_en_la_barra(app, monkeypatch):
    monkeypatch.setattr(barra_modulo, "excluir_de_captura", lambda ventana: False)
    barra = VentanaBarra()
    barra.show()
    procesar_eventos(50)
    try:
        assert barra.etiqueta_aviso.isVisible()
        assert "OCR" in barra.etiqueta_aviso.text()
    finally:
        barra.close()


def test_un_anuncio_reemplaza_los_avisos_y_se_va_solo(barra, monkeypatch):
    from traductor.ui import barra as modulo

    monkeypatch.setattr(modulo, "DURACION_ANUNCIO_MS", 50)
    barra.avisar("El atajo F9 ya lo usa otro programa")
    cambios = []
    barra.ancho_cambiado.connect(lambda: cambios.append(1))
    barra.anunciar("Perfil: Witcher")
    assert barra.etiqueta_aviso.text() == "Perfil: Witcher"
    esperar_qt(lambda: len(cambios) == 2)
    assert "F9" in barra.etiqueta_aviso.toolTip()
