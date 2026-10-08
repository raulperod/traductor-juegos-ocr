"""Interfaz común de los motores de traducción (inglés → español)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol


class ErrorTraduccion(Exception):
    """El motor de traducción no está disponible o falló."""


class Traductor(Protocol):
    nombre: str
    """Identifica al motor; forma parte de la clave de la caché."""

    async def traducir(self, texto: str, contexto: Sequence[str] = ()) -> str:
        """Traduce el texto del inglés al español.

        contexto son los diálogos anteriores, del más antiguo al más reciente.
        Los motores que no lo aprovechan lo ignoran.
        """
        ...
