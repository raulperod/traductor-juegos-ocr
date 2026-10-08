"""Correspondencia entre los monitores de mss y las pantallas de Qt."""

from __future__ import annotations

from PySide6.QtGui import QScreen
from PySide6.QtWidgets import QApplication

from traductor.captura import Monitor
from traductor.ui.modelo_overlay import elegir_pantalla


def pantalla_del_monitor(monitor: Monitor) -> QScreen:
    pantallas = QApplication.screens()
    datos = [
        (
            pantalla.geometry().x(),
            pantalla.geometry().y(),
            pantalla.geometry().width(),
            pantalla.geometry().height(),
            pantalla.devicePixelRatio(),
        )
        for pantalla in pantallas
    ]
    return pantallas[elegir_pantalla(monitor, datos)]
