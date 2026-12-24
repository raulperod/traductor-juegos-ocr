"""Motores de OCR: el nativo de Windows (Windows.Media.Ocr) y, opcional, RapidOCR.

crear_motor_ocr() da el que pide [ocr].motor; si RapidOCR falta o falla, sigue el de Windows.

Requiere el paquete de idioma con OCR instalado en Windows. OCRWindows lo
verifica al crearse y, si falta, lanza ErrorOCR con las instrucciones para
agregarlo.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

import cv2
import numpy as np
from winrt.windows.globalization import Language
from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
from winrt.windows.media.ocr import OcrEngine

from traductor.configuracion import ConfigOCR, ConfigPreprocesado
from traductor.preprocesado import preprocesar

registro = logging.getLogger(__name__)

FALTA_RAPIDOCR = (
    "RapidOCR no está instalado, así que lee el OCR de Windows. "
    "Para instalarlo: python scripts\\instalar_rapidocr.py"
)
FALLO_RAPIDOCR = "RapidOCR falló, así que lee el OCR de Windows. El motivo está en el registro."


class ErrorOCR(Exception):
    """El OCR no está disponible para el idioma pedido o la imagen no es válida."""


@dataclass(frozen=True)
class ResultadoOCR:
    lineas: tuple[str, ...]

    @property
    def texto(self) -> str:
        return "\n".join(self.lineas)


class MotorOCR(Protocol):
    """Interfaz común para motores de OCR."""

    imagen_cruda: bool = False
    """Lee la imagen tal cual: el preprocesado y sus variantes no lo ayudan."""
    descanso_s: float = 0.0
    """Tiempo mínimo entre lecturas cuando el fondo se mueve pero el texto no cambia."""
    aviso: str | None = None
    """Lo que el usuario tiene que saber del motor (p. ej., que falta RapidOCR)."""

    async def reconocer(self, imagen: np.ndarray) -> ResultadoOCR: ...


class OCRWindows(MotorOCR):
    """Motor de OCR de Windows para un idioma fijo.

    Acepta imágenes uint8 BGR (alto, ancho, 3) o grises (alto, ancho).
    """

    def __init__(self, idioma: str) -> None:
        try:
            motor = OcrEngine.try_create_from_language(Language(idioma))
        except OSError:
            raise ErrorOCR(
                f'"{idioma}" no es una etiqueta de idioma válida. Usa el formato "en-US".'
            ) from None
        if motor is None:
            raise ErrorOCR(_mensaje_idioma_faltante(idioma))
        self._motor = motor
        self.idioma = motor.recognizer_language.language_tag

    async def reconocer(self, imagen: np.ndarray) -> ResultadoOCR:
        mapa_de_bits = _a_mapa_de_bits(imagen)
        resultado = await self._motor.recognize_async(mapa_de_bits)
        return ResultadoOCR(lineas=tuple(linea.text for linea in resultado.lines))


class OCRConRespaldo(MotorOCR):
    """Usa el motor principal hasta que falla; desde ahí, el de respaldo."""

    def __init__(self, principal: MotorOCR, crear_respaldo: Callable[[], MotorOCR]) -> None:
        self._motor = principal
        self._crear_respaldo: Callable[[], MotorOCR] | None = crear_respaldo
        self.aviso: str | None = None

    @property
    def imagen_cruda(self) -> bool:
        return self._motor.imagen_cruda

    @property
    def descanso_s(self) -> float:
        return self._motor.descanso_s

    async def reconocer(self, imagen: np.ndarray) -> ResultadoOCR:
        try:
            return await self._motor.reconocer(imagen)
        except Exception:
            if self._crear_respaldo is None:
                raise
            registro.exception("Falló el motor de OCR; sigue el de respaldo")
            self._motor, self._crear_respaldo = self._crear_respaldo(), None
            self.aviso = FALLO_RAPIDOCR
            return await self._motor.reconocer(imagen)


def crear_motor_ocr(config: ConfigOCR) -> MotorOCR:
    if config.motor == "rapidocr":
        from traductor.ocr_rapido import OCRRapido, instalado

        if instalado():
            return OCRConRespaldo(OCRRapido(), lambda: OCRWindows(config.idioma))
        motor = OCRWindows(config.idioma)
        motor.aviso = FALTA_RAPIDOCR
        return motor
    return OCRWindows(config.idioma)


async def leer_imagen_capturada(
    imagen: np.ndarray, motor: MotorOCR, config: ConfigPreprocesado
) -> ResultadoOCR:
    """Lee una captura, preprocesada si el motor lo aprovecha."""
    return await motor.reconocer(imagen if motor.imagen_cruda else preprocesar(imagen, config))


def validar_tamano(ancho: int, alto: int) -> None:
    """Lanza ErrorOCR si la imagen supera el máximo por lado que acepta el OCR de Windows."""
    maximo = OcrEngine.max_image_dimension
    if max(ancho, alto) > maximo:
        raise ErrorOCR(
            f"La imagen mide {ancho}x{alto} y el OCR de Windows acepta como máximo "
            f"{maximo} px por lado. Reduce [preprocesado].escala o el tamaño de la región."
        )


def idiomas_ocr_instalados() -> list[str]:
    return [idioma.language_tag for idioma in OcrEngine.available_recognizer_languages]


def _mensaje_idioma_faltante(idioma: str) -> str:
    instalados = ", ".join(idiomas_ocr_instalados()) or "ninguno"
    return (
        f'El OCR de Windows para el idioma "{idioma}" no está instalado.\n'
        f"Idiomas de OCR instalados: {instalados}\n"
        "\n"
        "Para agregarlo, elige una opción y luego vuelve a ejecutar el programa:\n"
        "  1) Configuración > Hora e idioma > Idioma y región > Agregar un idioma >\n"
        "     elige el idioma (p. ej. English (United States)) e instálalo.\n"
        "  2) En PowerShell como administrador:\n"
        f'     Add-WindowsCapability -Online -Name "Language.OCR~~~{idioma}~0.0.1.0"'
    )


def _a_mapa_de_bits(imagen: np.ndarray) -> SoftwareBitmap:
    """Convierte un arreglo numpy al SoftwareBitmap que recibe el OCR de Windows."""
    if imagen.dtype != np.uint8 or imagen.ndim not in (2, 3):
        raise ErrorOCR(
            f"Formato de imagen no compatible: {imagen.dtype}, forma {imagen.shape}. "
            "Se espera uint8 BGR o gris."
        )
    alto, ancho = imagen.shape[:2]
    validar_tamano(ancho, alto)
    if imagen.ndim == 2:
        return SoftwareBitmap.create_copy_from_buffer(
            np.ascontiguousarray(imagen), BitmapPixelFormat.GRAY8, ancho, alto
        )
    bgra = cv2.cvtColor(imagen, cv2.COLOR_BGR2BGRA)
    return SoftwareBitmap.create_copy_from_buffer(bgra, BitmapPixelFormat.BGRA8, ancho, alto)
