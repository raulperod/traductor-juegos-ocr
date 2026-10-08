"""Detección de cambios entre capturas, para no ejecutar el OCR sobre imágenes iguales."""

from __future__ import annotations

import math

import cv2
import numpy as np

from traductor.preprocesado import a_grises

# Las imágenes se reducen a este ancho antes de comparar; cada píxel reducido
# es el promedio de un bloque pequeño, lo que acelera la comparación sin
# diluir el cambio que produce una sola letra nueva.
ANCHO_COMPARACION = 640


class DetectorCambios:
    """Compara cada captura con una imagen de referencia, normalmente la del último OCR.

    La diferencia es la máxima entre bloques, no la media de toda la imagen:
    una letra nueva cambia mucho unos pocos bloques pero casi nada la media
    de una región grande. Comparar con la referencia (y no con la captura
    anterior) detecta también los cambios lentos, como un texto que aparece
    desvaneciéndose.
    """

    def __init__(self) -> None:
        self._referencia: np.ndarray | None = None

    def diferencia(self, imagen: np.ndarray) -> float:
        """Diferencia máxima de gris (0 a 255) entre bloques de la imagen y de la referencia.

        Devuelve infinito si todavía no hay referencia o si cambió el tamaño.
        """
        if self._referencia is None:
            return math.inf
        reducida = _reducir(imagen)
        if reducida.shape != self._referencia.shape:
            return math.inf
        return float(cv2.absdiff(reducida, self._referencia).max())

    def fijar_referencia(self, imagen: np.ndarray) -> None:
        self._referencia = _reducir(imagen)


def _reducir(imagen: np.ndarray) -> np.ndarray:
    gris = a_grises(imagen)
    alto, ancho = gris.shape
    if ancho <= ANCHO_COMPARACION:
        return gris.copy()
    nuevo_alto = max(1, round(alto * ANCHO_COMPARACION / ancho))
    return cv2.resize(gris, (ANCHO_COMPARACION, nuevo_alto), interpolation=cv2.INTER_AREA)
