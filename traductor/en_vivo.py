"""Piezas del servidor que se reconfiguran en vivo cuando cambia config.toml."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Callable
from contextlib import aclosing
from dataclasses import dataclass, fields

from traductor.bucle import BucleCaptura
from traductor.captura import CapturadorRegion
from traductor.configuracion import ConfigCaptura, ConfigOllama, Configuracion
from traductor.estabilizador import Dialogo, FinDialogo, es_ruido
from traductor.ocr import MotorOCR, OCRWindows, validar_tamano
from traductor.traduccion.base import Traductor
from traductor.traduccion.correcciones import Correcciones

TOPE_RAFAGA_S = 5.0
"""Duración máxima de una lectura a pedido (modo manual)."""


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


def modelo_ollama_a_liberar(anterior: Configuracion, nueva: Configuracion) -> ConfigOllama | None:
    """El modelo de Ollama que queda sin uso al pasar de anterior a nueva: si se dejó de
    usar Ollama o se cambió de modelo (o de servidor). Ollama lo mantendría en la memoria
    de video MANTENER_CARGADO sin que nadie lo use, quitándosela al juego."""
    if anterior.traduccion.motor != "ollama":
        return None
    sigue = (nueva.ollama.url, nueva.ollama.modelo) == (anterior.ollama.url, anterior.ollama.modelo)
    if nueva.traduccion.motor == "ollama" and sigue:
        return None
    return anterior.ollama


@dataclass
class ReferenciaTraductor:
    """Traductor vigente; la tarea de traducción lo lee en cada vuelta, así se
    puede intercambiar entre dos traducciones."""

    traductor: Traductor
    lineas_contexto: int
    correcciones: Correcciones | None = None
    """Lo que el usuario corrigió a mano; le gana al traductor."""


class CapturaEnVivo:
    """Captura → OCR → estabilizador, reconfigurable sin cortar (ver aplicar).

    Dos formas de leer: eventos() captura sin parar (modo automático) y
    leer_una_vez() hace una ráfaga corta a pedido (modo manual).
    """

    def __init__(
        self,
        config: Configuracion,
        crear_capturador: Callable[[ConfigCaptura], CapturadorRegion] = CapturadorRegion,
        crear_motor_ocr: Callable[[str], MotorOCR] = OCRWindows,
        tope_rafaga_s: float = TOPE_RAFAGA_S,
        reloj: Callable[[], float] = time.monotonic,
    ) -> None:
        self._config = config
        self._crear_capturador = crear_capturador
        self._crear_motor_ocr = crear_motor_ocr
        self._tope_rafaga_s = tope_rafaga_s
        self._reloj = reloj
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
                self._capturador, motor, self._config.preprocesado, self._config.bucle, self._reloj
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

    async def leer_una_vez(self) -> Dialogo | None:
        """Ráfaga del modo manual: captura hasta que el texto se queda quieto
        tiempo_estable_ms y lo devuelve (None si no hay texto). Abre su propio
        capturador y lo cierra al terminar.

        El estabilizador empieza sin memoria: el pedido siempre emite, aunque sea el
        mismo texto que el anterior. Si el texto no se aquieta en tope_rafaga_s, se
        devuelve la última lectura. No toca la captura continua: aplicar() durante una
        ráfaga solo guarda la configuración para la próxima.
        """
        config = self._config
        motor = self._crear_motor_ocr(config.ocr.idioma)
        capturador = self._crear_capturador(config.captura)
        try:
            bucle = BucleCaptura(capturador, motor, config.preprocesado, config.bucle, self._reloj)
            estable_s = config.bucle.tiempo_estable_ms / 1000
            minimo = config.bucle.min_caracteres
            inicio = self._reloj()
            texto, desde = None, inicio
            async with aclosing(bucle.ejecutar()) as ciclos:
                async for resultado in ciclos:
                    if resultado.dialogo is not None:
                        return resultado.dialogo
                    ahora = self._reloj()
                    if resultado.texto != texto:
                        texto, desde = resultado.texto, ahora
                    elif ahora - desde >= estable_s and es_ruido(texto, minimo):
                        return None  # quieto y sin texto (o solo ruido)
                    if ahora - inicio >= self._tope_rafaga_s:
                        if not es_ruido(texto, minimo):
                            return Dialogo(texto, (texto,), amplia_anterior=False, instante=ahora)
                        return None
        finally:
            capturador.cerrar()
        return None  # no se llega: ejecutar() no termina nunca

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
