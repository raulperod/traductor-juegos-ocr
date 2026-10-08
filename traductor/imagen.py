"""Utilidades de imagen compartidas por el proyecto."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np


def guardar_png(ruta: Path, imagen: np.ndarray) -> None:
    """Guarda la imagen como PNG creando la carpeta si no existe.

    Se usa cv2.imencode en lugar de cv2.imwrite porque este último falla en
    silencio con rutas que contienen caracteres no ASCII en Windows.
    """
    correcto, datos = cv2.imencode(".png", imagen)
    if not correcto:
        raise ValueError(f"No se pudo codificar la imagen como PNG: {ruta}")
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_bytes(datos.tobytes())
