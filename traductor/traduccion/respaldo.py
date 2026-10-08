"""Combinación de un motor principal con uno de respaldo."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence

from traductor.traduccion.base import ErrorTraduccion, LineaContexto, Traductor

registro = logging.getLogger(__name__)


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

    async def traducir(self, texto: str, contexto: Sequence[LineaContexto] = ()) -> str:
        if self._reloj() >= self._pausado_hasta:
            try:
                traduccion = await self._principal.traducir(texto, contexto)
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
        return await self._respaldo.traducir(texto, contexto)
