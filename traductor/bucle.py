"""Bucle de captura: captura → detección de cambio → preprocesado → OCR → estabilizador.

El OCR solo se ejecuta cuando la captura cambió respecto de la imagen del
último OCR; si no, se reutiliza el texto anterior. El estabilizador decide
cuándo ese texto forma un diálogo completo y nuevo.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Protocol

import numpy as np

from traductor.cambios import DetectorCambios
from traductor.configuracion import ConfigBucle, ConfigPreprocesado
from traductor.estabilizador import Dialogo, EstabilizadorTexto, FinDialogo, normalizar
from traductor.ocr import MotorOCR
from traductor.preprocesado import preprocesar


class Capturador(Protocol):
    def capturar(self) -> np.ndarray: ...


@dataclass(frozen=True)
class ResultadoCiclo:
    diferencia: float
    """Diferencia máxima entre bloques de la captura y de la imagen del último OCR (0 a 255)."""
    ocr_ms: float | None
    """Duración del OCR, o None si no se ejecutó porque la imagen no cambió."""
    texto: str
    """Texto vigente en este ciclo (leído ahora o reutilizado)."""
    dialogo: Dialogo | None
    """Diálogo emitido en este ciclo, si lo hubo."""
    fin_dialogo: bool = False
    """True si en este ciclo se detectó que el diálogo en pantalla se cerró."""


class BucleCaptura:
    def __init__(
        self,
        capturador: Capturador,
        motor: MotorOCR,
        config_preprocesado: ConfigPreprocesado,
        config_bucle: ConfigBucle,
        reloj: Callable[[], float] = time.monotonic,
        clase_estabilizador: type[EstabilizadorTexto] = EstabilizadorTexto,
    ) -> None:
        self._capturador = capturador
        self._motor = motor
        self._config_preprocesado = config_preprocesado
        self._config = config_bucle
        self._reloj = reloj
        self._detector = DetectorCambios()
        self._estabilizador = clase_estabilizador(
            tiempo_estable_s=config_bucle.tiempo_estable_ms / 1000,
            min_caracteres=config_bucle.min_caracteres,
            similitud_repetida=config_bucle.similitud_repetida,
        )
        self._lineas: tuple[str, ...] = ()

    def reconfigurar(
        self, config_preprocesado: ConfigPreprocesado, config_bucle: ConfigBucle
    ) -> None:
        """Aplica una configuración nueva sin cortar: el estabilizador conserva su memoria,
        así que el diálogo que ya está en pantalla no se vuelve a emitir."""
        if config_preprocesado != self._config_preprocesado:
            # Con otro preprocesado el OCR puede leer distinto: se vuelve a leer ya.
            self._detector = DetectorCambios()
        self._config_preprocesado = config_preprocesado
        self._config = config_bucle
        self._estabilizador.reconfigurar(
            tiempo_estable_s=config_bucle.tiempo_estable_ms / 1000,
            min_caracteres=config_bucle.min_caracteres,
            similitud_repetida=config_bucle.similitud_repetida,
        )

    def cambiar_capturador(self, capturador: Capturador) -> None:
        """Usa otro capturador (otra región); la próxima vuelta vuelve a ejecutar el OCR."""
        self._capturador = capturador
        self._detector = DetectorCambios()

    def cambiar_motor(self, motor: MotorOCR) -> None:
        """Usa otro motor de OCR (otro idioma); la próxima vuelta vuelve a ejecutar el OCR."""
        self._motor = motor
        self._detector = DetectorCambios()

    async def ciclo(self) -> ResultadoCiclo:
        """Ejecuta una sola vuelta del bucle."""
        imagen = self._capturador.capturar()
        diferencia = self._detector.diferencia(imagen)
        ocr_ms = None
        if diferencia > self._config.umbral_cambio:
            self._detector.fijar_referencia(imagen)
            inicio = time.perf_counter()
            resultado = await self._motor.reconocer(preprocesar(imagen, self._config_preprocesado))
            ocr_ms = (time.perf_counter() - inicio) * 1000
            self._lineas = resultado.lineas
        evento = self._estabilizador.procesar(self._lineas, self._reloj())
        return ResultadoCiclo(
            diferencia=diferencia,
            ocr_ms=ocr_ms,
            texto=normalizar(self._lineas),
            dialogo=evento if isinstance(evento, Dialogo) else None,
            fin_dialogo=isinstance(evento, FinDialogo),
        )

    async def ejecutar(self) -> AsyncIterator[ResultadoCiclo]:
        """Ejecuta ciclos sin fin, uno cada intervalo_ms, y entrega el resultado de cada uno."""
        while True:
            inicio = time.monotonic()
            yield await self.ciclo()
            # El intervalo se lee en cada vuelta: puede cambiar con reconfigurar().
            intervalo_s = self._config.intervalo_ms / 1000
            await asyncio.sleep(max(0.0, intervalo_s - (time.monotonic() - inicio)))
