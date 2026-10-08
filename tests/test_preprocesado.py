import numpy as np
import pytest

from traductor.configuracion import ConfigPreprocesado
from traductor.preprocesado import preprocesar


def config(**cambios) -> ConfigPreprocesado:
    """Configuración neutra (no cambia la imagen) con los cambios indicados."""
    neutra = dict(
        escala=1.0,
        escala_grises=False,
        contraste=1.0,
        binarizacion="ninguna",
        umbral=128,
        invertir=False,
    )
    return ConfigPreprocesado(**(neutra | cambios))


@pytest.fixture
def imagen_bgr():
    generador = np.random.default_rng(0)
    return generador.integers(0, 256, size=(40, 60, 3), dtype=np.uint8)


def test_config_neutra_devuelve_copia_identica(imagen_bgr):
    resultado = preprocesar(imagen_bgr, config())
    assert np.array_equal(resultado, imagen_bgr)
    assert resultado is not imagen_bgr


def test_no_modifica_la_original(imagen_bgr):
    copia = imagen_bgr.copy()
    preprocesar(imagen_bgr, config(escala=2.0, contraste=2.0, binarizacion="otsu", invertir=True))
    assert np.array_equal(imagen_bgr, copia)


@pytest.mark.parametrize("escala, forma", [(2.0, (80, 120, 3)), (0.5, (20, 30, 3))])
def test_escala_cambia_el_tamano(imagen_bgr, escala, forma):
    assert preprocesar(imagen_bgr, config(escala=escala)).shape == forma


def test_escala_grises_devuelve_un_canal(imagen_bgr):
    assert preprocesar(imagen_bgr, config(escala_grises=True)).shape == (40, 60)


def test_otsu_binariza_aunque_no_se_pidan_grises(imagen_bgr):
    resultado = preprocesar(imagen_bgr, config(binarizacion="otsu"))
    assert resultado.ndim == 2
    assert set(np.unique(resultado)) <= {0, 255}


def test_umbral_fijo():
    imagen = np.array([[100, 128, 129, 200]], dtype=np.uint8)
    resultado = preprocesar(imagen, config(binarizacion="umbral", umbral=128))
    assert resultado.tolist() == [[0, 0, 255, 255]]


def test_contraste_se_aleja_del_gris_medio_y_satura():
    imagen = np.array([[0, 100, 128, 200]], dtype=np.uint8)
    resultado = preprocesar(imagen, config(contraste=2.0))
    assert resultado.tolist() == [[0, 72, 128, 255]]


def test_invertir():
    imagen = np.array([[0, 55, 255]], dtype=np.uint8)
    assert preprocesar(imagen, config(invertir=True)).tolist() == [[255, 200, 0]]
