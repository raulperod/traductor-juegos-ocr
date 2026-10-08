"""Piezas del servidor que se reconfiguran en vivo cuando cambia config.toml."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, fields

from traductor.bucle import BucleCaptura
from traductor.captura import CapturadorRegion
from traductor.configuracion import ConfigCaptura, Configuracion
from traductor.estabilizador import Dialogo, FinDialogo
from traductor.ocr import MotorOCR, OCRWindows, validar_tamano
from traductor.traduccion.base import Traductor


def secciones_cambiadas(anterior: Configuracion, nueva: Configuracion) -> set[str]:
    """Nombres de las secciones (campos de Configuracion) cuyo valor difiere."""
    return {
        campo.name
        for campo in fields(Configuracion)
        if getattr(anterior, campo.name) != getattr(nueva, campo.name)
    }


def lineas_de_contexto(config: Configuracion) -> int:
    """Diálogos anteriores que recibe el traductor; solo Ollama aprovecha el contexto."""
    return config.ollama.contexto if config.traduccion.motor == "ollama" else 0


@dataclass
class ReferenciaTraductor:
    """Traductor vigente; la tarea de traducción lo lee en cada vuelta, así se
    puede intercambiar entre dos traducciones."""

    traductor: Traductor
    lineas_contexto: int


class CapturaEnVivo:
    """Captura → OCR → estabilizador, reconfigurable sin cortar (ver aplicar)."""

    def __init__(
        self,
        config: Configuracion,
        crear_capturador: Callable[[ConfigCaptura], CapturadorRegion] = CapturadorRegion,
        crear_motor_ocr: Callable[[str], MotorOCR] = OCRWindows,
    ) -> None:
        self._config = config
        self._crear_capturador = crear_capturador
        self._crear_motor_ocr = crear_motor_ocr
        self._capturador: CapturadorRegion | None = None
        self._bucle: BucleCaptura | None = None

    @property
    def config(self) -> Configuracion:
        return self._config

    async def eventos(self) -> AsyncIterator[Dialogo | FinDialogo]:
        """Diálogos y cierres de diálogo; abre el capturador al empezar y lo cierra al terminar."""
        motor = self._crear_motor_ocr(self._config.ocr.idioma)
        self._capturador = self._crear_capturador(self._config.captura)
        try:
            self._bucle = BucleCaptura(
                self._capturador, motor, self._config.preprocesado, self._config.bucle
            )
            async for resultado in self._bucle.ejecutar():
                if resultado.dialogo is not None:
                    yield resultado.dialogo
                elif resultado.fin_dialogo:
                    yield FinDialogo(instante=time.monotonic())
        finally:
            self._capturador.cerrar()
            self._capturador = None
            self._bucle = None

    def aplicar(self, config: Configuracion) -> None:
        """Aplica [captura], [preprocesado], [bucle] y [ocr] sin cortar la captura.

        Si no se puede (región fuera del monitor, idioma de OCR no instalado,
        región × escala más grande de lo que acepta el OCR), lanza ErrorCaptura u
        ErrorOCR y no cambia nada.
        """
        # Sin esto, el primer ciclo con la imagen grande detendría la captura.
        escala = config.preprocesado.escala
        validar_tamano(round(config.captura.ancho * escala), round(config.captura.alto * escala))
        if self._bucle is None or self._capturador is None:
            self._config = config  # eventos() todavía no empezó: la usará al empezar
            return

        cambios = secciones_cambiadas(self._config, config)
        # Primero se crean las piezas nuevas; si alguna falla, no se toca nada.
        capturador = self._crear_capturador(config.captura) if "captura" in cambios else None
        try:
            motor = self._crear_motor_ocr(config.ocr.idioma) if "ocr" in cambios else None
        except Exception:
            if capturador is not None:
                capturador.cerrar()
            raise

        if capturador is not None:
            self._bucle.cambiar_capturador(capturador)
            self._capturador.cerrar()
            self._capturador = capturador
        if motor is not None:
            self._bucle.cambiar_motor(motor)
        if cambios & {"preprocesado", "bucle"}:
            self._bucle.reconfigurar(config.preprocesado, config.bucle)
        self._config = config
