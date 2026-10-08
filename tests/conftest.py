"""Fixtures compartidas por las pruebas."""

import sys

import pytest


@pytest.fixture(scope="session")
def app():
    """QApplication única para las pruebas con ventanas (va antes que mss: fija el DPI)."""
    if sys.platform != "win32":
        pytest.skip("las ventanas del panel solo existen en Windows")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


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
