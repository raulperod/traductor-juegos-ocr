"""Pruebas de la calibración: qué se prueba y cómo se elige, con un OCR falso."""

import asyncio
from dataclasses import replace

import numpy as np
import pytest

from traductor.calibracion import (
    CUADROS,
    MAXIMO_PIXELES,
    Calibracion,
    CalibracionCancelada,
    acuerdos,
    calibrar,
    combinaciones,
    elegir,
)
from traductor.configuracion import ConfigPreprocesado
from traductor.ocr import MotorOCR, ResultadoOCR

FABRICA = ConfigPreprocesado(1.0, True, 1.0, "ninguna", 128, False)
BUENA = "Meet me at the old mill"


# ---- Qué se prueba ----


def test_se_prueba_lo_actual_y_cada_combinacion_una_vez():
    actual = replace(FABRICA, escala=0.6, binarizacion="umbral", umbral=90)
    lista = combinaciones(actual, 1000, 200)
    assert lista[0] == actual
    assert len(lista) == len(set(lista))
    assert {c.escala for c in lista} >= {0.25, 0.5, 1.0, 2.0}
    assert any(c.binarizacion == "otsu" for c in lista) and any(c.invertir for c in lista)
    assert combinaciones(FABRICA, 1000, 200).count(FABRICA) == 1


def test_no_se_prueban_imagenes_enormes_pero_si_lo_actual():
    lista = combinaciones(replace(FABRICA, escala=2.0), 3840, 600)
    assert lista[0].escala == 2.0
    assert all(3840 * 600 * c.escala**2 <= MAXIMO_PIXELES for c in lista[1:])


# ---- Cómo se elige ----


def test_gana_la_lectura_en_la_que_coinciden_las_demas():
    lecturas = [["Mee1 rne al"] * 2, [BUENA] * 2, [BUENA, "Meet me at the old mil"], ["", "~~"]]
    puntos = acuerdos(lecturas)
    assert max(range(4), key=puntos.__getitem__) == 1
    assert puntos[3] < 0.3


def test_sin_texto_no_hay_acuerdo():
    assert acuerdos([["", ""], ["", ""]]) == [0.0, 0.0]


def test_entre_casi_iguales_gana_lo_mas_cercano_a_no_tocar_la_imagen():
    candidatas = [replace(FABRICA, escala=0.25), replace(FABRICA, escala=0.75, binarizacion="otsu"),
                  replace(FABRICA, escala=0.75), replace(FABRICA, escala=2.0)]
    assert elegir(candidatas, [1.0, 0.995, 0.995, 0.995]) == 2
    assert elegir(candidatas, [1.0, 0.5, 0.5, 0.5]) == 0


# ---- El recorrido completo ----


class MotorPorTamano(MotorOCR):
    """Lee bien solo si la imagen tiene uno de los anchos dados."""

    def __init__(self, anchos_buenos):
        self.anchos_buenos = anchos_buenos
        self.llamadas = 0

    async def reconocer(self, imagen):
        self.llamadas += 1
        ancho = imagen.shape[1]
        return ResultadoOCR((BUENA,) if ancho in self.anchos_buenos else (chr(97 + ancho % 26) * 9,))


def correr(motor, actual, **opciones) -> Calibracion | None:
    imagen = np.full((20, 100, 3), 90, np.uint8)
    capturas = []

    def capturar():
        capturas.append(1)
        return imagen

    resultado = asyncio.run(calibrar(capturar, motor, actual, pausa_s=0, **opciones))
    assert len(capturas) <= CUADROS
    return resultado


def test_calibrar_propone_el_ajuste_que_lee_bien():
    avances = []
    resultado = correr(
        MotorPorTamano({50, 75, 100}), replace(FABRICA, escala=0.25), al_avanzar=avances.append
    )
    assert resultado.preprocesado == FABRICA
    assert resultado.texto == BUENA
    assert resultado.texto_actual == "z" * 9
    assert resultado.mejora
    assert avances[-1] == 1.0 and avances == sorted(avances)


def test_si_lo_actual_ya_lee_igual_no_hay_mejora():
    resultado = correr(MotorPorTamano({35, 50, 75, 100}), replace(FABRICA, escala=0.5))
    assert resultado.texto == resultado.texto_actual == BUENA
    assert not resultado.mejora
    assert resultado.preprocesado == replace(FABRICA, escala=0.5)


def test_una_escala_al_limite_se_cambia_aunque_lea_igual():
    # Con 0.25 lee este diálogo, pero uno con letra más pequeña no.
    resultado = correr(MotorPorTamano({25, 35, 50, 75, 100}), replace(FABRICA, escala=0.25))
    assert resultado.preprocesado == FABRICA
    assert resultado.texto == resultado.texto_actual == BUENA
    assert resultado.mejora


def test_sin_texto_devuelve_none():
    class MotorCiego(MotorOCR):
        async def reconocer(self, imagen):
            return ResultadoOCR(())

    assert correr(MotorCiego(), FABRICA) is None


def test_se_puede_cancelar():
    motor = MotorPorTamano({100})
    with pytest.raises(CalibracionCancelada):
        correr(motor, FABRICA, cancelada=lambda: motor.llamadas >= 3)
    assert motor.llamadas == 3
