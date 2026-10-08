import math

import numpy as np
import pytest

from traductor.cambios import DetectorCambios


def imagen(valor: int, ancho: int = 1000, alto: int = 100) -> np.ndarray:
    return np.full((alto, ancho, 3), valor, np.uint8)


def test_sin_referencia_la_diferencia_es_infinita():
    assert DetectorCambios().diferencia(imagen(0)) == math.inf


def test_imagen_igual_a_la_referencia():
    detector = DetectorCambios()
    detector.fijar_referencia(imagen(50))
    assert detector.diferencia(imagen(50)) == 0.0


def test_diferencia_absoluta_en_ambos_sentidos():
    detector = DetectorCambios()
    detector.fijar_referencia(imagen(50))
    assert detector.diferencia(imagen(80)) == pytest.approx(30.0)
    assert detector.diferencia(imagen(20)) == pytest.approx(30.0)


def test_una_letra_nueva_en_una_region_grande_se_detecta_con_fuerza():
    # Una caja de diálogo de 3840x520 donde aparece una sola letra: la media de
    # toda la imagen apenas cambia, pero el detector debe notarlo.
    detector = DetectorCambios()
    caja = np.full((520, 3840, 3), 30, np.uint8)
    detector.fijar_referencia(caja)
    con_letra = caja.copy()
    con_letra[200:250, 1000:1006] = 235  # trazo vertical de 6 px de ancho
    assert detector.diferencia(con_letra) > 100


def test_cambio_suave_en_toda_la_imagen_da_diferencia_baja():
    detector = DetectorCambios()
    # Fondo que se desplaza 12 px entre capturas.
    degradado = np.tile(np.linspace(40, 140, 3852), (520, 1)).astype(np.uint8)
    detector.fijar_referencia(degradado[:, :3840])
    assert detector.diferencia(degradado[:, 12:]) < 12


def test_comparar_no_cambia_la_referencia():
    # Los cambios lentos se acumulan respecto de la referencia fija.
    detector = DetectorCambios()
    detector.fijar_referencia(imagen(100))
    assert detector.diferencia(imagen(101)) == pytest.approx(1.0)
    assert detector.diferencia(imagen(102)) == pytest.approx(2.0)
    assert detector.diferencia(imagen(103)) == pytest.approx(3.0)


def test_cambio_de_tamano_cuenta_como_cambio_total():
    detector = DetectorCambios()
    detector.fijar_referencia(imagen(0, ancho=1000))
    assert detector.diferencia(imagen(0, ancho=800)) == math.inf


def test_acepta_imagenes_pequenas_y_grises():
    detector = DetectorCambios()
    detector.fijar_referencia(np.full((10, 20), 10, np.uint8))
    assert detector.diferencia(np.full((10, 20), 15, np.uint8)) == pytest.approx(5.0)
