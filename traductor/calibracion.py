"""Calibración de la lectura: busca el [preprocesado] que mejor lee un juego.

No se sabe qué dice el diálogo, así que se comparan las lecturas entre sí: las malas se
equivocan cada una a su manera y las buenas coinciden. Gana el ajuste cuyas lecturas se
parecen más a todas las demás, en varias capturas para que cuente el fondo en movimiento.
"""

from __future__ import annotations

import asyncio
import math
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

import numpy as np

from traductor.configuracion import ConfigPreprocesado
from traductor.estabilizador import normalizar, similitud
from traductor.ocr import MotorOCR
from traductor.preprocesado import preprocesar

CUADROS = 4
PAUSA_S = 0.5
ESCALAS = (0.25, 0.35, 0.5, 0.75, 1.0, 1.5, 2.0)
PASOS = (
    {},
    {"contraste": 1.6},
    {"binarizacion": "otsu"},
    {"invertir": True},
)
MAXIMO_PIXELES = 4_000_000
"""Una imagen más grande tarda demasiado en leerse para usarla en vivo."""
TOLERANCIA = 0.01
"""Con menos diferencia de acuerdo que esta, dos ajustes leen igual de bien."""
ACUERDO_BAJO = 0.6
"""Por debajo, ningún ajuste leyó bien de forma constante."""


class CalibracionCancelada(Exception):
    """Se pidió dejar de calibrar (p. ej., se cierra el panel)."""


@dataclass(frozen=True)
class Calibracion:
    preprocesado: ConfigPreprocesado
    """El ajuste elegido; el actual si ninguno lo mejora."""
    texto: str
    texto_actual: str
    """Lo que se lee con el ajuste actual."""
    acuerdo: float
    """De 0 a 1: cuánto coinciden las demás lecturas con la elegida."""
    mejora: bool


def combinaciones(actual: ConfigPreprocesado, ancho: int, alto: int) -> list[ConfigPreprocesado]:
    """El ajuste actual, primero, y los que se prueban contra él."""
    base = ConfigPreprocesado(1.0, True, 1.0, "ninguna", actual.umbral, False)
    candidatas = [actual]
    for escala in ESCALAS:
        if ancho * alto * escala**2 > MAXIMO_PIXELES:
            continue
        for paso in PASOS:
            candidata = replace(base, escala=escala, **paso)
            if candidata not in candidatas:
                candidatas.append(candidata)
    return candidatas


def acuerdos(lecturas: Sequence[Sequence[str]]) -> list[float]:
    """Por ajuste, cuánto se parecen sus lecturas (una por captura) a las de todos."""
    parecido = _parecido_a_todas(lecturas)
    return [sum(parecido[texto] for texto in textos) / len(textos) for textos in lecturas]


def _parecido_a_todas(lecturas: Sequence[Sequence[str]]) -> dict[str, float]:
    veces = Counter(texto for textos in lecturas for texto in textos if texto)
    parecido = {"": 0.0}
    for texto in veces:
        suma = sum(similitud(texto, otro) * cantidad for otro, cantidad in veces.items())
        parecido[texto] = suma / veces.total()
    return parecido


def elegir(candidatas: Sequence[ConfigPreprocesado], puntos: Sequence[float]) -> int:
    """El de más acuerdo; entre los casi iguales, el que menos toca la imagen: una escala
    al borde de lo legible lee bien este diálogo y falla en el siguiente."""
    minimo = max(puntos) - TOLERANCIA
    return min(
        (indice for indice, punto in enumerate(puntos) if punto >= minimo),
        key=lambda indice: (_retoque(candidatas[indice]), -puntos[indice]),
    )


def _retoque(config: ConfigPreprocesado) -> tuple[float, int]:
    pasos = (config.contraste != 1.0) + (config.binarizacion != "ninguna") + config.invertir
    return round(abs(math.log2(config.escala)), 3), pasos


async def calibrar(
    capturar: Callable[[], np.ndarray],
    motor: MotorOCR,
    actual: ConfigPreprocesado,
    al_avanzar: Callable[[float], None] = lambda _avance: None,
    cancelada: Callable[[], bool] = lambda: False,
    pausa_s: float = PAUSA_S,
) -> Calibracion | None:
    """Captura CUADROS veces y las lee con cada ajuste; None si no se leyó texto.

    al_avanzar recibe la parte hecha (0 a 1). Lanza CalibracionCancelada si cancelada()
    devuelve True, y deja pasar los errores de la captura y del OCR.
    """
    imagenes = []
    for numero in range(CUADROS):
        if numero:
            await asyncio.sleep(pausa_s)
        if cancelada():
            raise CalibracionCancelada
        imagenes.append(capturar())
    alto, ancho = imagenes[0].shape[:2]
    candidatas = combinaciones(actual, ancho, alto)
    lecturas: list[list[str]] = []
    for hechas, candidata in enumerate(candidatas, start=1):
        textos = []
        for imagen in imagenes:
            if cancelada():
                raise CalibracionCancelada
            resultado = await motor.reconocer(preprocesar(imagen, candidata))
            textos.append(normalizar(resultado.lineas))
        lecturas.append(textos)
        al_avanzar(hechas / len(candidatas))

    puntos = acuerdos(lecturas)
    if max(puntos) == 0:
        return None
    parecido = _parecido_a_todas(lecturas)
    elegida = elegir(candidatas, puntos)
    texto_actual = max(lecturas[0], key=parecido.__getitem__)
    texto = max(lecturas[elegida], key=parecido.__getitem__)
    # Si leen igual de bien, cambiar solo aporta margen: vale la pena si la escala es muy distinta.
    distancia = abs(math.log2(candidatas[elegida].escala / actual.escala))
    mejora = puntos[elegida] - puntos[0] > TOLERANCIA or distancia > 1
    if not mejora:
        elegida, texto = 0, texto_actual
    return Calibracion(candidatas[elegida], texto, texto_actual, puntos[elegida], mejora)
