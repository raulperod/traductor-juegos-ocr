"""Pruebas con el OCR real de Windows sobre texto sintético.

Se omiten si el idioma de OCR en inglés no está instalado.
"""

import asyncio

import cv2
import numpy as np
import pytest

from traductor.ocr import ErrorOCR, OCRWindows, ResultadoOCR


@pytest.fixture(scope="module")
def motor():
    try:
        return OCRWindows("en-US")
    except ErrorOCR:
        pytest.skip("El OCR de Windows en inglés (en-US) no está instalado")


def imagen_con_texto(lineas: list[str], ancho: int = 601) -> np.ndarray:
    """Texto negro sobre fondo blanco; ancho impar para probar el relleno de filas."""
    imagen = np.full((30 + 60 * len(lineas), ancho, 3), 255, np.uint8)
    for indice, linea in enumerate(lineas):
        posicion = (10, 50 + 60 * indice)
        cv2.putText(imagen, linea, posicion, cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 0), 2)
    return imagen


def reconocer(motor: OCRWindows, imagen: np.ndarray) -> ResultadoOCR:
    return asyncio.run(motor.reconocer(imagen))


def test_reconoce_imagen_bgr(motor):
    assert reconocer(motor, imagen_con_texto(["HELLO WORLD"])).lineas == ("HELLO WORLD",)


def test_reconoce_imagen_gris(motor):
    gris = cv2.cvtColor(imagen_con_texto(["HELLO WORLD"]), cv2.COLOR_BGR2GRAY)
    assert reconocer(motor, gris).lineas == ("HELLO WORLD",)


def test_separa_lineas(motor):
    resultado = reconocer(motor, imagen_con_texto(["HELLO WORLD", "Second line here"]))
    assert resultado.lineas == ("HELLO WORLD", "Second line here")
    assert resultado.texto == "HELLO WORLD\nSecond line here"


def test_imagen_sin_texto(motor):
    assert reconocer(motor, np.full((50, 333), 255, np.uint8)).lineas == ()


def test_rechaza_imagen_demasiado_grande(motor):
    with pytest.raises(ErrorOCR, match="como máximo"):
        reconocer(motor, np.zeros((10, 10_001), np.uint8))


def test_rechaza_formato_no_soportado(motor):
    with pytest.raises(ErrorOCR, match="Formato de imagen no compatible"):
        reconocer(motor, np.zeros((10, 10), np.float32))


def test_idioma_no_instalado_explica_como_agregarlo():
    # El zulú no tiene OCR en Windows, así que nunca está instalado.
    with pytest.raises(ErrorOCR, match="Language.OCR~~~zu-ZA~0.0.1.0"):
        OCRWindows("zu-ZA")


def test_etiqueta_de_idioma_invalida():
    with pytest.raises(ErrorOCR, match="no es una etiqueta de idioma válida"):
        OCRWindows("esto no es un idioma")
