"""Leer y traducir una zona suelta: lectura elegida, bloques, trozos y traducción."""

import asyncio

import numpy as np
import pytest

from traductor.configuracion import ConfigPreprocesado
from traductor.ocr import ResultadoOCR
from traductor.traduccion.correcciones import Correcciones
from traductor.zona import LARGO_TROZO, leer_zona, partir, separar_bloques, traducir_bloques

PREPROCESADO = ConfigPreprocesado(0.25, True, 1.0, "ninguna", 128, False)


def test_gana_la_lectura_con_mas_palabras_en_comun():
    class Motor:
        async def reconocer(self, imagen):
            ancho = imagen.shape[1]
            if ancho < 50:
                return ResultadoOCR((f"x{ancho}", "?"))
            return ResultadoOCR(("Dear sister,", "come home" if ancho != 75 else "c0me h0me"))

    imagen = np.zeros((20, 100, 3), np.uint8)
    assert asyncio.run(leer_zona(imagen, Motor(), PREPROCESADO)) == ("Dear sister,", "come home")


def test_sin_texto_no_hay_lineas():
    class Motor:
        async def reconocer(self, imagen):
            return ResultadoOCR(())

    assert asyncio.run(leer_zona(np.zeros((20, 100, 3), np.uint8), Motor(), PREPROCESADO)) == ()


@pytest.mark.parametrize(
    ("lineas", "bloques"),
    [
        # Un párrafo sigue en el renglón de abajo.
        (("The king is dead and nobody", "knows who will rule us now."),
         ["The king is dead and nobody knows who will rule us now."]),
        # Un renglón corto cierra su bloque: títulos, saludos, atributos de un objeto.
        (("Iron Sword", "Damage 15", "Forged in the old mines by", "a blacksmith without name."),
         ["Iron Sword", "Damage 15", "Forged in the old mines by a blacksmith without name."]),
        # Con pocos renglones de largo parecido y sin punto, es una sola frase.
        (("Bring me the", "golden key"), ["Bring me the golden key"]),
        ((), []),
    ],
)
def test_separar_bloques(lineas, bloques):
    assert separar_bloques(lineas) == bloques


def test_partir_un_texto_largo_por_frases():
    frase = "The road goes ever on and on. "
    trozos = partir((frase * 40).strip())
    assert " ".join(trozos) == (frase * 40).strip()
    assert len(trozos) > 1
    assert all(len(trozo) <= LARGO_TROZO and trozo.endswith(".") for trozo in trozos)
    sin_puntos = "word " * 300
    assert all(len(trozo) <= LARGO_TROZO for trozo in partir(sin_puntos))
    assert " ".join(partir(sin_puntos)) == sin_puntos.strip()


class Traductor:
    nombre = "falso"

    def __init__(self):
        self.contextos = []

    async def traducir(self, texto, contexto=()):
        self.contextos.append([linea.original for linea in contexto])
        return f"ES:{texto}"


def test_traduce_bloque_por_bloque_con_los_anteriores_de_contexto(tmp_path):
    correcciones = Correcciones(tmp_path / "c.sqlite")
    correcciones.guardar("Two.", "Dos.")
    traductor, avances = Traductor(), []
    final = asyncio.run(
        traducir_bloques(["One.", "Two.", "Three."], traductor, correcciones, 1, avances.append)
    )
    assert final == "ES:One.\nDos.\nES:Three."
    assert avances == ["ES:One.", "ES:One.\nDos.", final]
    assert traductor.contextos == [[], ["Two."]]


def test_los_trozos_de_un_bloque_quedan_en_el_mismo_parrafo(tmp_path):
    largo = ("The road goes ever on and on. " * 30).strip()
    final = asyncio.run(
        traducir_bloques([largo], Traductor(), Correcciones(tmp_path / "c.sqlite"), 0)
    )
    assert "\n" not in final and final.count("ES:") > 1


def test_se_puede_cancelar_entre_bloques(tmp_path):
    traductor = Traductor()
    asyncio.run(
        traducir_bloques(
            ["One.", "Two."], traductor, Correcciones(tmp_path / "c.sqlite"), 0,
            cancelada=lambda: len(traductor.contextos) == 1,
        )
    )
    assert len(traductor.contextos) == 1
