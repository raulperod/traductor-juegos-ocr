"""Fixtures compartidas por las pruebas."""

import sys

import pytest

COLOR_DE_PRUEBA = (255, 0, 255)
"""Fondo del overlay en las pruebas (RGB): un magenta que no aparece por casualidad en pantalla."""


@pytest.fixture(scope="session")
def app():
    """QApplication única para las pruebas con ventanas (va antes que mss: fija el DPI)."""
    if sys.platform != "win32":
        pytest.skip("las ventanas del panel solo existen en Windows")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


@pytest.fixture
def fondo_distintivo(monkeypatch):
    """Pinta el fondo del overlay de COLOR_DE_PRUEBA. El fondo real (casi negro) se
    parece a cualquier ventana con tema oscuro que esté detrás, y la prueba de que
    no aparece en la captura fallaba según lo que hubiera en pantalla."""
    from PySide6.QtGui import QColor

    from traductor.ui import overlay

    monkeypatch.setattr(overlay, "COLOR_FONDO", QColor(*COLOR_DE_PRUEBA))


def procesar_eventos(milisegundos: int) -> None:
    """Deja correr el bucle de Qt durante un tiempo (temporizadores, señales, pintado)."""
    from PySide6.QtCore import QEventLoop, QTimer

    bucle = QEventLoop()
    QTimer.singleShot(milisegundos, bucle.quit)
    bucle.exec()


def esperar_qt(condicion, milisegundos: int = 2000) -> None:
    """Procesa eventos de Qt hasta que la condición se cumpla o se acabe el tiempo."""
    for _ in range(milisegundos // 50):
        if condicion():
            return
        procesar_eventos(50)
    assert condicion(), "la condición no se cumplió a tiempo"


def capturar_centro(ventana):
    """Captura con mss (como el OCR) un trozo del centro de la ventana."""
    import mss
    import numpy as np

    escala = ventana.screen().devicePixelRatio()
    centro = ventana.geometry().center()
    with mss.MSS() as sesion:
        rectangulo = {
            "left": round((centro.x() - 40) * escala),
            "top": round((centro.y() - 20) * escala),
            "width": round(80 * escala),
            "height": round(40 * escala),
        }
        return np.asarray(sesion.grab(rectangulo))[:, :, :3]


def tiene_fondo_del_overlay(imagen) -> bool:
    """Si la captura (BGR) muestra el fondo opaco del overlay; requiere fondo_distintivo."""
    import numpy as np

    rojo, verde, azul = COLOR_DE_PRUEBA
    return bool(np.all(np.abs(imagen.astype(int) - [azul, verde, rojo]) <= 3, axis=-1).mean() > 0.3)
