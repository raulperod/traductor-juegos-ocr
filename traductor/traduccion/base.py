"""Interfaz común de los motores de traducción (inglés → español)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol


class ErrorTraduccion(Exception):
    """El motor de traducción no está disponible o falló."""


@dataclass(frozen=True)
class LineaContexto:
    """Un diálogo anterior ya traducido, para dar contexto al motor."""

    original: str
    traduccion: str


class Traductor(Protocol):
    nombre: str
    """Identifica al motor: la caché lo usa como clave y la página lo muestra.
    Un motor compuesto puede cambiarlo para indicar cuál está activo."""

    async def traducir(
        self, texto: str, contexto: Sequence[LineaContexto] = (), hablante: str = ""
    ) -> str:
        """Traduce el texto del inglés al español.

        contexto son los diálogos anteriores, del más antiguo al más reciente.
        hablante es quien lo dice, si se sabe.
        Los motores que no los aprovechan los ignoran.
        """
        ...


async def traducir_de_nuevo(
    traductor: Traductor, texto: str, contexto: Sequence[LineaContexto] = (), hablante: str = ""
) -> str:
    """Pide otra versión de una línea ya traducida: sin caché y, si el motor sabe variar
    (tiene su propio traducir_de_nuevo), con más variación."""
    metodo = getattr(traductor, "traducir_de_nuevo", traductor.traducir)
    return await metodo(texto, contexto, hablante)
