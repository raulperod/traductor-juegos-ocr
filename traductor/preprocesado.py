"""Preprocesado de la captura para mejorar el reconocimiento del OCR.

Los pasos se aplican en este orden, cada uno solo si está activado en
[preprocesado]: escala → escala de grises → contraste → binarización → inversión.
"""

from __future__ import annotations

import cv2
import numpy as np

from traductor.configuracion import ConfigPreprocesado

GRIS_MEDIO = 128


def preprocesar(imagen: np.ndarray, config: ConfigPreprocesado) -> np.ndarray:
    """Devuelve una imagen nueva lista para el OCR; no modifica la original.

    El resultado es BGR (alto, ancho, 3) o, si se aplicó escala de grises o
    binarización, gris (alto, ancho).
    """
    resultado = imagen
    if config.escala != 1.0:
        # INTER_CUBIC conserva mejor los bordes al ampliar; INTER_AREA evita
        # artefactos al reducir.
        interpolacion = cv2.INTER_CUBIC if config.escala > 1.0 else cv2.INTER_AREA
        resultado = cv2.resize(
            resultado, None, fx=config.escala, fy=config.escala, interpolation=interpolacion
        )
    # La binarización solo tiene sentido sobre una imagen de un canal.
    if config.escala_grises or config.binarizacion != "ninguna":
        resultado = a_grises(resultado)
    if config.contraste != 1.0:
        resultado = ajustar_contraste(resultado, config.contraste)
    if config.binarizacion == "otsu":
        _, resultado = cv2.threshold(resultado, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    elif config.binarizacion == "umbral":
        _, resultado = cv2.threshold(resultado, config.umbral, 255, cv2.THRESH_BINARY)
    if config.invertir:
        resultado = cv2.bitwise_not(resultado)
    if resultado is imagen:
        resultado = imagen.copy()
    return resultado


def a_grises(imagen: np.ndarray) -> np.ndarray:
    """Convierte BGR a gris; si ya es gris la devuelve tal cual."""
    if imagen.ndim == 2:
        return imagen
    return cv2.cvtColor(imagen, cv2.COLOR_BGR2GRAY)


def ajustar_contraste(imagen: np.ndarray, factor: float) -> np.ndarray:
    """Aleja (factor > 1) o acerca (factor < 1) cada píxel del gris medio."""
    ajustada = (imagen.astype(np.float32) - GRIS_MEDIO) * factor + GRIS_MEDIO
    return np.clip(ajustada, 0, 255).astype(np.uint8)
