"""Leer y traducir una zona suelta de la pantalla (una carta, una misión, un objeto).

No pasa por el estabilizador ni por el servidor: se lee una sola imagen, ya marcada por el
usuario. Los ajustes de [preprocesado] son los de la caja de diálogo y aquí la letra puede
ser de otro tamaño, así que se prueban varios y gana la lectura con más palabras en común
con las demás (la idea de calibracion.py, con una sola captura).
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Sequence

import numpy as np

from traductor.calibracion import combinaciones
from traductor.configuracion import ConfigPreprocesado
from traductor.ocr import MotorOCR
from traductor.preprocesado import preprocesar
from traductor.traduccion.base import LineaContexto, Traductor
from traductor.traduccion.correcciones import Correcciones

LARGO_TROZO = 400
"""Más largo, la traducción no entraría en la respuesta máxima que se le pide a Ollama."""
RENGLON_CORTO = 0.6
"""Un renglón de menos de esta parte del más largo cierra su bloque: el texto no llegó al
borde porque terminaba ahí."""
_FIN_DE_FRASE = re.compile(r"(?<=[.!?…])\s+")


async def leer_zona(
    imagen: np.ndarray,
    motor: MotorOCR,
    actual: ConfigPreprocesado,
    cancelada: Callable[[], bool] = lambda: False,
) -> tuple[str, ...]:
    """Las líneas de la mejor lectura; vacío si no hay texto."""
    alto, ancho = imagen.shape[:2]
    lecturas: list[tuple[str, ...]] = []
    for candidata in combinaciones(actual, ancho, alto):
        if cancelada():
            return ()
        lecturas.append((await motor.reconocer(preprocesar(imagen, candidata))).lineas)
    palabras = [Counter(" ".join(lineas).split()) for lineas in lecturas]
    puntos = [sum(_en_comun(propias, otras) for otras in palabras) for propias in palabras]
    return lecturas[max(range(len(lecturas)), key=puntos.__getitem__)]


def _en_comun(a: Counter[str], b: Counter[str]) -> float:
    total = a.total() + b.total()
    return 2 * (a & b).total() / total if total else 0.0


def separar_bloques(lineas: Sequence[str]) -> list[str]:
    """Une los renglones de un mismo párrafo; títulos y listas quedan aparte."""
    bloques: list[str] = []
    abierto = False
    mas_largo = max(map(len, lineas), default=0)
    for linea in lineas:
        if abierto:
            bloques[-1] += f" {linea}"
        else:
            bloques.append(linea)
        abierto = len(linea) >= RENGLON_CORTO * mas_largo
    return bloques


def partir(texto: str) -> list[str]:
    """Trozos de hasta LARGO_TROZO, cortados al final de una frase o, si no hay, entre palabras."""
    trozos = [""]
    for frase in _FIN_DE_FRASE.split(texto):
        for parte in [frase] if len(frase) <= LARGO_TROZO else frase.split():
            junto = f"{trozos[-1]} {parte}".strip()
            if len(junto) <= LARGO_TROZO:
                trozos[-1] = junto
            else:
                trozos.append(parte)
    return [trozo for trozo in trozos if trozo]


async def traducir_bloques(
    bloques: Sequence[str],
    traductor: Traductor,
    correcciones: Correcciones,
    lineas_contexto: int,
    al_avanzar: Callable[[str], None] = lambda _texto: None,
    cancelada: Callable[[], bool] = lambda: False,
) -> str:
    """Un bloque por renglón. al_avanzar recibe lo traducido hasta el momento."""
    hechos: list[str] = []
    anteriores: list[LineaContexto] = []
    for bloque in bloques:
        hechos.append("")
        for trozo in partir(bloque):
            if cancelada():
                return "\n".join(hechos)
            traduccion = correcciones.buscar(trozo)
            if traduccion is None:
                contexto = anteriores[-lineas_contexto:] if lineas_contexto else []
                traduccion = await traductor.traducir(trozo, contexto)
            anteriores.append(LineaContexto(trozo, traduccion))
            hechos[-1] = f"{hechos[-1]} {traduccion}".strip()
            al_avanzar("\n".join(hechos))
    return "\n".join(hechos)
