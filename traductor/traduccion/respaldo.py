"""Combinación de un motor principal con uno de respaldo."""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable, Sequence

from traductor.traduccion.base import (
    ErrorTraduccion,
    LineaContexto,
    Traductor,
    traducir_de_nuevo,
)

registro = logging.getLogger(__name__)

# El nombre mientras traduce el respaldo (ver TraductorConRespaldo.traducir); la página
# lo reconoce con la misma forma (RESPALDO en traductor/web/app.js).
_NOMBRE_RESPALDO = re.compile(r"^(.+) \(respaldo: (.+) no disponible\)$")


def nombre_legible(nombre: str) -> str:
    """El nombre de un motor para mostrarlo: "ollama/hy-mt2:1.8b" → "Ollama (hy-mt2:1.8b)",
    "argos" → "Argos" y, mientras traduce el respaldo, "Argos (respaldo)"."""
    respaldo = _NOMBRE_RESPALDO.match(nombre)
    if respaldo is not None:
        return f"{nombre_legible(respaldo.group(1))} (respaldo)"
    if nombre in ("argos", "ollama"):
        return nombre.capitalize()
    if nombre.startswith("ollama/"):
        return f"Ollama ({nombre.removeprefix('ollama/')})"
    return nombre


class TraductorConRespaldo:
    """Usa el motor principal y, si falla, el de respaldo.

    Tras un fallo, el principal se saltea durante reintento_s segundos para no
    esperar su límite de tiempo en cada diálogo; después se vuelve a probar.
    nombre indica el motor que tradujo la última línea, para mostrarlo en la página.
    """

    def __init__(
        self,
        principal: Traductor,
        respaldo: Traductor,
        reintento_s: float,
        reloj: Callable[[], float] = time.monotonic,
    ) -> None:
        self._principal = principal
        self._respaldo = respaldo
        self._reintento_s = reintento_s
        self._reloj = reloj
        self._pausado_hasta = 0.0
        self.nombre = principal.nombre
        self.motivo: str | None = None
        """Por qué se está usando el respaldo, o None si el principal funciona."""

    async def traducir(
        self, texto: str, contexto: Sequence[LineaContexto] = (), hablante: str = ""
    ) -> str:
        return await self._traducir(texto, contexto, hablante, de_nuevo=False)

    async def traducir_de_nuevo(
        self, texto: str, contexto: Sequence[LineaContexto] = (), hablante: str = ""
    ) -> str:
        return await self._traducir(texto, contexto, hablante, de_nuevo=True)

    async def _traducir(
        self, texto: str, contexto: Sequence[LineaContexto], hablante: str, de_nuevo: bool
    ) -> str:
        async def pedir(motor: Traductor) -> str:
            if de_nuevo:
                return await traducir_de_nuevo(motor, texto, contexto, hablante)
            return await motor.traducir(texto, contexto, hablante)

        if self._reloj() >= self._pausado_hasta:
            try:
                traduccion = await pedir(self._principal)
            except ErrorTraduccion as error:
                self._pausado_hasta = self._reloj() + self._reintento_s
                if self.motivo is None:
                    registro.warning(
                        "%s falló (%s); se usa %s y se reintentará en %.0f s",
                        self._principal.nombre,
                        error,
                        self._respaldo.nombre,
                        self._reintento_s,
                    )
                self.motivo = str(error)
            else:
                if self.motivo is not None:
                    registro.warning("%s vuelve a funcionar", self._principal.nombre)
                self.motivo = None
                self.nombre = self._principal.nombre
                return traduccion

        self.nombre = f"{self._respaldo.nombre} (respaldo: {self._principal.nombre} no disponible)"
        return await pedir(self._respaldo)
