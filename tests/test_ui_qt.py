"""Pruebas con ventanas reales de Qt: exclusión de la captura y dibujo del overlay.

Abren ventanas durante menos de un segundo. Solo en Windows.
"""

import sys
from dataclasses import replace

import numpy as np
import pytest

pytestmark = [
    pytest.mark.skipif(sys.platform != "win32", reason="solo en Windows"),
    pytest.mark.usefixtures("fondo_distintivo"),
]

from PySide6.QtCore import QPoint, QRect  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402

from tests.conftest import capturar_centro, esperar_qt, procesar_eventos, tiene_fondo_del_overlay  # noqa: E402
from traductor.configuracion import ConfigOverlay  # noqa: E402
from traductor.ui.modelo_overlay import Vista  # noqa: E402
from traductor.ui.overlay import VentanaOverlay, excluir_de_captura  # noqa: E402
from traductor.ui.selector_region import SelectorRegion  # noqa: E402

CONFIG = ConfigOverlay(
    activo=True,
    posicion="sobre_region",
    alto=260,
    izquierda=0,
    arriba=0,
    ancho=1200,
    tamano_letra=34,
    opacidad_fondo=1.0,
    mostrar_original=True,
)
VISTA = Vista(traduccion="¡Bienvenido, viajero!", original="Welcome, traveler!", pendiente=False)


def crear_overlay(vista: Vista | None) -> VentanaOverlay:
    ventana = VentanaOverlay(QRect(120, 120, 700, 180), 1.0, CONFIG)
    ventana.mostrar(vista)
    ventana.show()
    return ventana


def test_el_overlay_se_dibuja(app):
    ventana = crear_overlay(VISTA)
    try:
        procesar_eventos(400)
        assert tiene_fondo_del_overlay(capturar_centro(ventana))
    finally:
        ventana.close()


def test_el_overlay_excluido_no_aparece_en_la_captura(app):
    # Garantía clave: con el overlay sobre la región, el OCR no puede leer la traducción.
    ventana = crear_overlay(VISTA)
    try:
        assert excluir_de_captura(ventana)
        procesar_eventos(400)
        assert not tiene_fondo_del_overlay(capturar_centro(ventana))
    finally:
        ventana.close()


def test_aplicar_cambia_geometria_y_estilo(app):
    ventana = crear_overlay(VISTA)
    try:
        nueva = replace(CONFIG, opacidad_fondo=0.0)
        ventana.aplicar(QRect(200, 200, 500, 120), 1.0, nueva)
        procesar_eventos(300)
        assert ventana.geometry() == QRect(200, 200, 500, 120)
        assert not tiene_fondo_del_overlay(capturar_centro(ventana))  # sin fondo
    finally:
        ventana.close()


def test_sin_vista_la_ventana_es_transparente(app):
    ventana = crear_overlay(None)
    try:
        procesar_eventos(400)
        assert not tiene_fondo_del_overlay(capturar_centro(ventana))
    finally:
        ventana.close()


def test_selector_convierte_la_seleccion_a_pixeles_de_la_captura(app):
    captura = np.zeros((2160, 3840, 3), np.uint8)
    selector = SelectorRegion(captura, QRect(10, 20, 300, 100))
    selector.resize(1920, 1080)  # la ventana muestra la captura a la mitad
    assert selector._a_imagen(100, 50) == QPoint(200, 100)
    assert selector._en_ventana(QRect(200, 100, 400, 200)).toRect() == QRect(100, 50, 200, 100)
    assert QColor(selector._imagen.pixel(0, 0)) == QColor(0, 0, 0)


def test_seleccionar_region_corre_su_propio_bucle_y_devuelve_la_seleccion(app):
    # Desde el panel ya hay un bucle de Qt corriendo: el selector no puede usar app.exec().
    from PySide6.QtCore import QObject, QTimer, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from traductor.captura import Monitor
    from traductor.ui.selector_region import seleccionar_region

    def confirmar():
        selector = next(w for w in QApplication.topLevelWidgets() if isinstance(w, SelectorRegion))
        QTest.keyClick(selector, Qt.Key.Key_Return)

    captura = np.zeros((2160, 3840, 3), np.uint8)
    monitor = Monitor(numero=1, izquierda=0, arriba=0, ancho=3840, alto=2160)
    resultados = []

    # El mouse real puede estar encima: un clic cambiaría la selección.
    class SinMouse(QObject):
        def eventFilter(self, _objeto, evento):  # noqa: N802 (nombre de Qt)
            return isinstance(evento, QMouseEvent)

    filtro = SinMouse()

    def elegir():  # se ejecuta con un bucle de eventos ya en marcha, como en el panel
        QTimer.singleShot(300, confirmar)
        resultados.append(seleccionar_region(captura, monitor, QRect(100, 200, 800, 300)))

    app.installEventFilter(filtro)
    try:
        QTimer.singleShot(0, elegir)
        esperar_qt(lambda: resultados, milisegundos=5000)
    finally:
        app.removeEventFilter(filtro)
    assert resultados == [QRect(100, 200, 800, 300)]


@pytest.mark.parametrize(
    ("dialogo", "zona", "arriba"),
    [
        (QRect(100, 100, 600, 200), None, 306),  # debajo
        (QRect(100, 800, 600, 200), None, 594),  # encima
        (QRect(100, 100, 600, 200), QRect(400, 350, 300, 200), 556),  # sin tapar las del juego
        (QRect(100, 800, 600, 200), QRect(400, 550, 300, 200), 344),
        (QRect(0, 0, 1920, 1000), None, 880),  # no hay lugar
    ],
)
def test_ubicar_opciones(dialogo, zona, arriba):
    from traductor.ui.overlay import ubicar_opciones

    lugar = ubicar_opciones(dialogo, zona, 200, QRect(0, 0, 1920, 1080))
    assert (lugar.top(), lugar.height(), lugar.width()) == (arriba, 200, dialogo.width())
