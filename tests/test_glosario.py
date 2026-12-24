"""Glosario por juego: archivo, qué términos aparecen en una línea y su efecto en la caché."""

import asyncio
import os

import pytest

from traductor.configuracion import ErrorConfiguracion
from traductor.traduccion.cache import TraductorConCache
from traductor.traduccion.glosario import Glosario, guardar_glosario, leer_glosario


@pytest.fixture
def ruta(tmp_path):
    return tmp_path / "perfiles" / "Skyrim.glosario.json"


def test_guardar_y_leer(ruta):
    assert leer_glosario(ruta) == {}
    terminos = {"Whiterun": "Carrera Blanca", "soul gem": "gema de alma"}
    guardar_glosario(ruta, terminos)
    assert leer_glosario(ruta) == terminos
    assert "Carrera Blanca" in ruta.read_text(encoding="utf-8")


@pytest.mark.parametrize("contenido", ["{", "[1]", '{"Whiterun": 3}', "\xff"])
def test_un_archivo_danado_se_informa_pero_no_impide_traducir(ruta, contenido):
    ruta.parent.mkdir()
    ruta.write_bytes(contenido.encode("latin-1"))
    with pytest.raises(ErrorConfiguracion, match="glosario"):
        leer_glosario(ruta)
    assert Glosario(ruta).en("Whiterun") == {}


@pytest.mark.parametrize(
    ("termino", "texto", "aparece"),
    [
        ("Whiterun", "Welcome to Whiterun!", True),
        ("Whiterun", "WELCOME TO WHITERUN", True),
        ("Whiterun", "Whiterun's gates", True),
        ("Whiterun", "Whiteruner", False),
        ("Ash", "Tell Ash I'm sorry", True),
        ("Ash", "covered in ash", False),  # con mayúscula es un nombre
        ("soul gem", "Three Soul Gems left", True),
        ("The Watch", "Call the Watch!", True),
        ("The Watch", "Look at the watch.", False),
        ("Zyx'il (old)", "I met Zyx'il (old) today", True),
    ],
)
def test_que_terminos_aparecen(ruta, termino, texto, aparece):
    guardar_glosario(ruta, {termino: "X"})
    assert Glosario(ruta).en(texto) == ({termino: "X"} if aparece else {})


def test_gana_el_termino_mas_largo_y_van_en_orden(ruta):
    guardar_glosario(ruta, {"Ash": "Ash", "Ash Lord": "Señor de Ceniza", "Milly": "Mili"})
    glosario = Glosario(ruta)
    assert list(glosario.en("Milly saw the Ash Lord").items()) == [
        ("Milly", "Mili"), ("Ash Lord", "Señor de Ceniza")
    ]
    assert list(glosario.en("Ash is not the Ash Lord")) == ["Ash", "Ash Lord"]


def test_relee_el_archivo_cuando_cambia(ruta):
    glosario = Glosario(ruta)
    assert glosario.en("Whiterun") == {}
    guardar_glosario(ruta, {"Whiterun": "Carrera Blanca"})
    assert glosario.en("Whiterun") == {"Whiterun": "Carrera Blanca"}
    guardar_glosario(ruta, {"Whiterun": "Carrera Blanco"})  # mismo tamaño
    os.utime(ruta, ns=(1, 1))
    assert glosario.en("Whiterun") == {"Whiterun": "Carrera Blanco"}
    ruta.unlink()
    assert glosario.en("Whiterun") == {}


def test_cambiar_un_termino_retraduce_solo_las_lineas_que_lo_llevan(ruta, tmp_path):
    from traductor.traduccion.ollama import TraductorOllama

    class Motor(TraductorOllama):
        llamadas = []

        async def traducir(self, texto, contexto=(), hablante=""):
            self.llamadas.append(texto)
            return f"ES:{texto}"

    motor = Motor("http://x", "m", "español", 0.0, 5.0, Glosario(ruta))
    cache = TraductorConCache(motor, tmp_path / "c.sqlite")

    def ambas():
        for texto in ("Whiterun burns", "Hello"):
            asyncio.run(cache.traducir(texto))

    ambas()
    guardar_glosario(ruta, {"Whiterun": "Carrera Blanca"})
    ambas()
    ambas()
    assert motor.llamadas == ["Whiterun burns", "Hello", "Whiterun burns"]
