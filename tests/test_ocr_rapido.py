"""Pruebas de la elección de motor y de RapidOCR (el real se omite si no está instalado)."""

import asyncio
import socket

import numpy as np
import pytest

from tests.test_ocr import imagen_con_texto
from traductor import ocr
from traductor.configuracion import ConfigOCR, ConfigPreprocesado
from traductor.ocr import (
    FALLO_RAPIDOCR,
    FALTA_RAPIDOCR,
    MotorOCR,
    OCRConRespaldo,
    ResultadoOCR,
    crear_motor_ocr,
    leer_imagen_capturada,
)
from traductor.ocr_rapido import OCRRapido, instalado, juntar_renglones

IMAGEN = np.zeros((20, 100, 3), np.uint8)
con_rapidocr = pytest.mark.skipif(not instalado(), reason="RapidOCR no está instalado")


class Motor(MotorOCR):
    def __init__(self, cruda=False, falla=False):
        self.imagen_cruda = cruda
        self.falla = falla
        self.anchos = []

    async def reconocer(self, imagen):
        self.anchos.append(imagen.shape[1])
        if self.falla:
            raise RuntimeError("se rompió")
        return ResultadoOCR(("Hi",))


def test_si_falla_sigue_el_respaldo_y_no_se_vuelve_a_intentar():
    roto, sano = Motor(cruda=True, falla=True), Motor()
    motor = OCRConRespaldo(roto, lambda: sano)
    mitad = ConfigPreprocesado(0.5, True, 1.0, "ninguna", 128, False)
    assert motor.imagen_cruda and motor.aviso is None
    for _ in range(2):
        assert asyncio.run(leer_imagen_capturada(IMAGEN, motor, mitad)).lineas == ("Hi",)
    assert motor.aviso == FALLO_RAPIDOCR
    assert roto.anchos == [100]
    assert sano.anchos == [100, 50]  # ya como respaldo, con el preprocesado de Windows


def test_sin_instalar_lee_windows_y_avisa(monkeypatch):
    monkeypatch.setattr("traductor.ocr_rapido.instalado", lambda: False)
    monkeypatch.setattr(ocr, "OCRWindows", lambda _idioma: Motor())
    assert crear_motor_ocr(ConfigOCR("en-US", "rapidocr")).aviso == FALTA_RAPIDOCR
    assert crear_motor_ocr(ConfigOCR("en-US")).aviso is None


def test_juntar_renglones():
    def caja(x, y):
        return np.array([[x, y], [x + 50, y], [x + 50, y + 20], [x, y + 20]], np.float32)

    cajas = [caja(200, 42), caja(10, 40), caja(10, 10)]
    assert juntar_renglones(cajas, ["there.", "Not", "Hello"]) == ("Hello", "Not there.")


@con_rapidocr
def test_rapidocr_lee_sin_salir_a_internet(monkeypatch):
    def prohibido(*_args, **_kwargs):
        raise AssertionError("quiso usar la red")

    motor = OCRRapido()
    imagen = imagen_con_texto(["Welcome, traveler!"])

    async def leer(una):
        monkeypatch.setattr(socket, "getaddrinfo", prohibido)
        return await motor.reconocer(una)

    assert asyncio.run(leer(imagen)).lineas == ("Welcome, traveler!",)
    assert asyncio.run(leer(np.zeros((60, 300, 3), np.uint8))).lineas == ()
    assert asyncio.run(leer(imagen[:, :, 0])).lineas == ("Welcome, traveler!",)
