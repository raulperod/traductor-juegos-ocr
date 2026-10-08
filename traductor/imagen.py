"""Utilidades de imagen compartidas por el proyecto."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np


def leer_imagen(ruta: Path) -> np.ndarray:
    """Lee una imagen como arreglo BGR.

    Se usa cv2.imdecode en lugar de cv2.imread porque este último falla en
    silencio con rutas que contienen caracteres no ASCII en Windows.
    """
    if not ruta.is_file():
        raise FileNotFoundError(f"No existe la imagen: {ruta}")
    imagen = cv2.imdecode(np.fromfile(ruta, dtype=np.uint8), cv2.IMREAD_COLOR)
    if imagen is None:
        raise ValueError(f"No se pudo leer la imagen (formato no reconocido): {ruta}")
    return imagen


def guardar_png(ruta: Path, imagen: np.ndarray) -> None:
    """Guarda la imagen como PNG creando la carpeta si no existe.

    Se usa cv2.imencode en lugar de cv2.imwrite por el mismo motivo que en
    leer_imagen.
    """
    correcto, datos = cv2.imencode(".png", imagen)
    if not correcto:
        raise ValueError(f"No se pudo codificar la imagen como PNG: {ruta}")
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_bytes(datos.tobytes())
