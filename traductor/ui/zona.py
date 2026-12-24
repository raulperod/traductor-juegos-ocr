"""Traducir otra zona: la ventana con la traducción y el trabajo de leerla y traducirla.

La zona la marca el usuario con el selector (panel.py). La ventana toma el foco para
cerrarse con Esc; al cerrarla, el panel se lo devuelve al juego.
"""

from __future__ import annotations

import asyncio
import ctypes
import threading
from collections.abc import Callable
from ctypes import wintypes

import numpy as np
from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt, Signal
from PySide6.QtWidgets import QFrame, QLabel, QScrollArea, QVBoxLayout, QWidget

from traductor.configuracion import ConfigOCR, Configuracion
from traductor.en_vivo import lineas_de_contexto
from traductor.ocr import ErrorOCR, MotorOCR, crear_motor_ocr
from traductor.traduccion import ErrorTraduccion, Traductor, crear_traductor
from traductor.traduccion.correcciones import Correcciones
from traductor.ui.menu.controles import cambiar_tono
from traductor.ui.overlay import excluir_de_captura
from traductor.zona import leer_zona, separar_bloques, traducir_bloques

SIN_TEXTO = "No se leyó texto en esa zona. Prueba a marcarla con un poco de margen."
LEYENDO = "Leyendo…"
SEPARACION = 8
ANCHO_MINIMO = 380
PARTE_MAXIMA = 0.6
"""De la pantalla, a lo ancho y a lo alto."""
ESTILO = """
QWidget#zona { background: #0e0d0b; border: 1px solid #3a342a; border-left: 3px solid #f0a43a; }
QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }
QLabel { color: #f1e8d4; font-family: "Sitka Text", "Georgia"; font-size: 19px; }
QLabel[tono="tenue"] { color: #b3a88f; }
QLabel[tono="error"] { color: #e4694c; font-family: "Bahnschrift"; font-size: 15px; }
QScrollBar:vertical { background: transparent; width: 10px; }
QScrollBar::handle { background: #3a342a; border-radius: 3px; min-height: 28px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
"""

_user32 = ctypes.WinDLL("user32")
_user32.GetForegroundWindow.restype = wintypes.HWND
_user32.SetForegroundWindow.argtypes = (wintypes.HWND,)


def ventana_al_frente() -> int | None:
    return _user32.GetForegroundWindow()


def llevar_al_frente(ventana: int | None) -> None:
    if ventana:
        _user32.SetForegroundWindow(ventana)


def ubicar_junto(zona: QRect, ancho: int, alto: int, pantalla: QRect) -> QPoint:
    """Dónde poner la ventana sin tapar la zona: debajo, arriba o a un lado; si no hay
    lugar, encima, pegada abajo."""
    x = max(pantalla.left(), min(zona.left(), pantalla.left() + pantalla.width() - ancho))
    y = max(pantalla.top(), min(zona.top(), pantalla.top() + pantalla.height() - alto))
    debajo = zona.top() + zona.height() + SEPARACION
    if debajo + alto <= pantalla.top() + pantalla.height():
        return QPoint(x, debajo)
    if zona.top() - SEPARACION - alto >= pantalla.top():
        return QPoint(x, zona.top() - SEPARACION - alto)
    derecha = zona.left() + zona.width() + SEPARACION
    if derecha + ancho <= pantalla.left() + pantalla.width():
        return QPoint(derecha, y)
    if zona.left() - SEPARACION - ancho >= pantalla.left():
        return QPoint(zona.left() - SEPARACION - ancho, y)
    return QPoint(x, pantalla.top() + pantalla.height() - alto)


class VentanaZona(QWidget):
    cerrada = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("zona")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
        )
        self.setStyleSheet(ESTILO)
        self._zona = self._pantalla = QRect()
        self.etiqueta = QLabel()
        self.etiqueta.setTextFormat(Qt.TextFormat.PlainText)  # el OCR puede leer "<b>"
        self.etiqueta.setWordWrap(True)
        self.etiqueta.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.area.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.area.setWidget(self.etiqueta)
        diseno = QVBoxLayout(self)
        diseno.setContentsMargins(18, 14, 12, 14)
        diseno.addWidget(self.area)
        self.etiqueta.installEventFilter(self)
        # Antes de mostrarla: el OCR de los diálogos nunca debe leerla.
        self.excluida = excluir_de_captura(self)

    def abrir(self, zona: QRect, pantalla: QRect) -> None:
        """La muestra junto a la zona marcada (coordenadas lógicas), con el foco."""
        self._zona, self._pantalla = zona, pantalla
        self.poner_texto(LEYENDO, "tenue")
        self.show()
        self.raise_()
        self.activateWindow()

    def texto(self) -> str:
        return self.etiqueta.text()

    def poner_texto(self, texto: str, tono: str = "") -> None:
        self.etiqueta.setText(texto)
        cambiar_tono(self.etiqueta, tono)
        self._acomodar()

    def _acomodar(self) -> None:
        margenes = self.layout().contentsMargins()
        ancho_maximo = round(self._pantalla.width() * PARTE_MAXIMA)
        ancho = min(max(self._zona.width(), ANCHO_MINIMO), ancho_maximo)
        interior = ancho - margenes.left() - margenes.right() - self.area.verticalScrollBar().sizeHint().width()
        alto = self.etiqueta.heightForWidth(interior) + margenes.top() + margenes.bottom()
        alto = min(alto, round(self._pantalla.height() * PARTE_MAXIMA))
        self.setGeometry(QRect(ubicar_junto(self._zona, ancho, alto, self._pantalla), self.size()))
        self.resize(ancho, alto)

    def eventFilter(self, objeto: QObject, evento: QEvent) -> bool:  # noqa: N802 (nombre de Qt)
        # Al soltar y no al presionar: si no, el juego recibiría la otra mitad del clic.
        if evento.type() == QEvent.Type.MouseButtonRelease:
            self.close()
            return True
        return super().eventFilter(objeto, evento)

    def keyPressEvent(self, evento) -> None:  # noqa: N802 (nombre de Qt)
        if evento.key() == Qt.Key.Key_Escape:
            self.close()

    def closeEvent(self, evento) -> None:  # noqa: N802 (nombre de Qt)
        super().closeEvent(evento)
        self.cerrada.emit()


class TrabajadorZona(QObject):
    """Lee y traduce en un hilo de Python (daemon): una traducción puede tardar hasta el
    límite de Ollama y un QThread habría que esperarlo al cerrar el panel."""

    avance = Signal(str)
    """Lo traducido hasta el momento (completo en el último aviso)."""
    fallo = Signal(str)

    def __init__(
        self,
        crear_motor_ocr: Callable[[ConfigOCR], MotorOCR] = crear_motor_ocr,
        fabrica_traductor: Callable[[Configuracion], Traductor] = crear_traductor,
    ) -> None:
        super().__init__()
        self._crear_motor_ocr = crear_motor_ocr
        self._fabrica_traductor = fabrica_traductor
        self._traductor: Traductor | None = None
        self._armado_con: tuple | None = None
        self._vigente = 0
        self._cerrojo = threading.Lock()  # un pedido a la vez: comparten traductor

    def empezar(self, imagen: np.ndarray, config: Configuracion) -> None:
        self._vigente += 1
        threading.Thread(target=self._trabajar, args=(self._vigente, imagen, config), daemon=True).start()

    def cancelar(self) -> None:
        """El pedido en curso deja de avisar y termina en cuanto puede."""
        self._vigente += 1

    def _trabajar(self, pedido: int, imagen: np.ndarray, config: Configuracion) -> None:
        def cancelada() -> bool:
            return pedido != self._vigente

        def avisar(senal, texto: str) -> None:
            if not cancelada():
                senal.emit(texto)

        with self._cerrojo:
            try:
                asyncio.run(self._leer_y_traducir(imagen, config, avisar, cancelada))
            except ErrorOCR as error:
                avisar(self.fallo, str(error))
            except ErrorTraduccion as error:
                avisar(self.fallo, f"No se pudo traducir: {error}")
            except Exception as error:  # noqa: BLE001
                # Sin aviso la ventana quedaría en "Leyendo…" para siempre.
                avisar(self.fallo, f"Error inesperado: {error}")

    async def _leer_y_traducir(self, imagen, config: Configuracion, avisar, cancelada) -> None:
        motor = self._crear_motor_ocr(config.ocr)
        lineas = await leer_zona(imagen, motor, config.preprocesado, cancelada)
        if not lineas:
            avisar(self.fallo, SIN_TEXTO)
            return
        await traducir_bloques(
            separar_bloques(lineas),
            self._traductor_para(config),
            Correcciones(config.traduccion.ruta_cache),
            lineas_de_contexto(config),
            lambda texto: avisar(self.avance, texto),
            cancelada,
        )

    def _traductor_para(self, config: Configuracion) -> Traductor:
        piezas = (config.traduccion, config.ollama, config.argos, config.perfil)
        if self._traductor is None or piezas != self._armado_con:
            self._traductor = self._fabrica_traductor(config)
            self._armado_con = piezas
        return self._traductor
