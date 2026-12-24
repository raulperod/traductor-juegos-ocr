"""Overlay: ventana transparente que muestra la traducción encima del juego.

- No recibe clics ni foco: el mouse y el teclado siguen yendo al juego.
- Está excluida de la captura de pantalla (WDA_EXCLUDEFROMCAPTURE): tú la ves,
  pero mss no, así que el OCR nunca lee la traducción aunque tape la región.
- Recibe los diálogos del servidor por WebSocket, como la página web.

El proceso que lo muestra (con el ícono de la bandeja y el menú) es el panel:
ver traductor/ui/panel.py.
"""

from __future__ import annotations

import ctypes
import json
import queue
from dataclasses import replace

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QThread, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPixmap, QPolygonF
from PySide6.QtWidgets import QWidget
from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

from traductor.captura import Monitor
from traductor.configuracion import ConfigOverlay
from traductor.ui.modelo_overlay import Rectangulo, Vista
from traductor.ui.pantallas import pantalla_del_monitor

WDA_EXCLUDEFROMCAPTURE = 0x11
ESPERA_RECONEXION_MAXIMA_S = 5.0
# Cada cuánto se deja de esperar mensajes para mandar los pedidos del panel.
ESPERA_RECEPCION_S = 0.1
ESCALA_MINIMA_LETRA = 0.5  # si el texto no entra, la letra se reduce hasta la mitad
ESCALA_NOMBRE = 0.65
ESCALA_OPCIONES = 0.75
SEPARACION_OPCIONES = 6  # píxeles lógicos entre el overlay y las opciones
DESPLAZAMIENTO_SOMBRA_PX = 2  # píxeles físicos

COLOR_FONDO = QColor(14, 13, 11)
COLOR_TEXTO = QColor(241, 232, 212)
COLOR_TENUE = QColor(179, 168, 143)
COLOR_AMBAR = QColor(240, 164, 58)
FUENTE_TRADUCCION = "Sitka Subheading"
FUENTE_ORIGINAL = "Cascadia Mono"


def excluir_de_captura(ventana: QWidget) -> bool:
    """Hace que la ventana no aparezca en capturas de pantalla (Windows 10 2004 o posterior)."""
    return bool(
        ctypes.windll.user32.SetWindowDisplayAffinity(int(ventana.winId()), WDA_EXCLUDEFROMCAPTURE)
    )


def rectangulo_logico(rectangulo: Rectangulo, monitor: Monitor) -> tuple[QRect, float]:
    """Convierte píxeles físicos del monitor a la geometría lógica de Qt."""
    pantalla = pantalla_del_monitor(monitor)
    escala = pantalla.devicePixelRatio()
    origen = pantalla.geometry().topLeft()
    return (
        QRect(
            origen.x() + round(rectangulo.izquierda / escala),
            origen.y() + round(rectangulo.arriba / escala),
            round(rectangulo.ancho / escala),
            round(rectangulo.alto / escala),
        ),
        escala,
    )


class VentanaOverlay(QWidget):
    def __init__(self, geometria: QRect, escala: float, config: ConfigOverlay) -> None:
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setGeometry(geometria)
        self._config = config
        self._escala = escala
        self._vista: Vista | None = None
        self.oculto_por_usuario = False

    @property
    def vista(self) -> Vista | None:
        return self._vista

    def mostrar(self, vista: Vista | None) -> None:
        self._vista = vista
        self.update()

    def aplicar(self, geometria: QRect, escala: float, config: ConfigOverlay) -> None:
        """Cambia posición, tamaño y estilo en vivo."""
        self._config = config
        self._escala = escala
        self.setGeometry(geometria)
        self.update()

    def alternar(self) -> None:
        self.oculto_por_usuario = not self.oculto_por_usuario
        self.update()

    def paintEvent(self, _evento) -> None:  # noqa: N802 (nombre de Qt)
        if self._vista is None or self.oculto_por_usuario:
            return  # ventana totalmente transparente
        pintor = QPainter(self)
        dibujar_overlay(pintor, self.rect(), self._vista, self._config, self._escala)


def dibujar_overlay(
    pintor: QPainter, area: QRect, vista: Vista, config: ConfigOverlay, escala: float
) -> None:
    """Dibuja el overlay (fondo, barra ámbar y texto) dentro de area.

    escala es la de la pantalla (píxeles físicos por lógico), para la sombra.
    """
    pintor.setRenderHint(QPainter.RenderHint.Antialiasing)
    pintor.setRenderHint(QPainter.RenderHint.TextAntialiasing)

    fondo = QColor(COLOR_FONDO)
    fondo.setAlphaF(config.opacidad_fondo)
    pintor.setPen(Qt.PenStyle.NoPen)
    pintor.setBrush(fondo)
    pintor.drawRoundedRect(QRectF(area), 10, 10)
    pintor.setBrush(COLOR_AMBAR)
    pintor.drawRect(QRectF(area.left(), area.top() + 10, 3, area.height() - 20))

    margen = max(12, round(area.height() * 0.08))
    interior = area.adjusted(margen + 6, margen, -margen, -margen)
    if vista.hablante:
        fuente_nombre = _fuente_traduccion(config, ESCALA_NOMBRE)
        alto_nombre = QFontMetrics(fuente_nombre).height()
        zona_nombre = QRect(interior.left(), interior.top(), interior.width(), alto_nombre)
        _dibujar_texto(pintor, zona_nombre, vista.hablante, fuente_nombre, COLOR_AMBAR, escala)
        interior.setTop(interior.top() + alto_nombre)
    if vista.pendiente:
        _dibujar_texto(pintor, interior, "…", _fuente_traduccion(config, 1.0), COLOR_TENUE, escala)
        return

    original = vista.original if config.mostrar_original else ""
    fuente, alto_original = _ajustar_fuente(interior, vista.traduccion, original, config)
    alto_traduccion = QFontMetrics(fuente).boundingRect(
        interior, Qt.TextFlag.TextWordWrap, vista.traduccion
    ).height()
    separacion = round(alto_traduccion * 0.15) if original else 0
    arriba = interior.top() + (interior.height() - alto_traduccion - separacion - alto_original) // 2
    zona_traduccion = QRect(interior.left(), arriba, interior.width(), alto_traduccion)
    _dibujar_texto(pintor, zona_traduccion, vista.traduccion, fuente, COLOR_TEXTO, escala)
    if original:
        zona_original = QRect(
            interior.left(), arriba + alto_traduccion + separacion, interior.width(), alto_original
        )
        _dibujar_texto(pintor, zona_original, original, _fuente_original(fuente), COLOR_TENUE, escala)


def config_de_opciones(config: ConfigOverlay) -> ConfigOverlay:
    """Letra más chica que la del diálogo y sin el original."""
    letra = max(10, round(config.tamano_letra * ESCALA_OPCIONES))
    return replace(config, tamano_letra=letra, mostrar_original=False)


def alto_de_opciones(vista: Vista, ancho: int, config: ConfigOverlay) -> int:
    """El alto que necesita la lista con ese ancho (config ya es la de las opciones). El margen
    es el mínimo de dibujar_overlay, o su 8 % si la lista es alta."""
    fuente = QFontMetrics(_fuente_traduccion(config, 1.0))
    texto = fuente.boundingRect(QRect(0, 0, ancho - 42, 10_000), Qt.TextFlag.TextWordWrap, vista.traduccion)
    return max(texto.height() + 26, round(texto.height() / 0.82))


def ubicar_opciones(dialogo: QRect, zona: QRect | None, alto: int, pantalla: QRect) -> QRect:
    """Debajo del overlay del diálogo o, si no cabe o taparía las opciones del juego, encima.
    Si ninguna sirve, debajo sin salirse de la pantalla."""
    debajo = QRect(dialogo.left(), dialogo.top() + dialogo.height() + SEPARACION_OPCIONES, dialogo.width(), alto)
    encima = QRect(dialogo.left(), dialogo.top() - SEPARACION_OPCIONES - alto, dialogo.width(), alto)
    lados = [debajo, encima]
    if zona is not None:
        # Junto a las opciones del juego, si el diálogo no deja lugar.
        lados += [
            QRect(dialogo.left(), zona.top() - SEPARACION_OPCIONES - alto, dialogo.width(), alto),
            QRect(dialogo.left(), zona.top() + zona.height() + SEPARACION_OPCIONES, dialogo.width(), alto),
        ]
    for lugar in lados:
        tapa = lugar.intersects(dialogo) or (zona is not None and lugar.intersects(zona))
        if pantalla.contains(lugar) and not tapa:
            return lugar
    debajo.moveTop(max(pantalla.top(), min(debajo.top(), pantalla.top() + pantalla.height() - alto)))
    return debajo


def _ajustar_fuente(
    area: QRect, traduccion: str, original: str, config: ConfigOverlay
) -> tuple[QFont, int]:
    """La fuente más grande (hasta tamano_letra) con la que el texto entra en el área."""
    escala_letra = 1.0
    while True:
        fuente = _fuente_traduccion(config, escala_letra)
        alto = QFontMetrics(fuente).boundingRect(area, Qt.TextFlag.TextWordWrap, traduccion).height()
        alto_original = 0
        if original:
            alto_original = QFontMetrics(_fuente_original(fuente)).boundingRect(
                area, Qt.TextFlag.TextWordWrap, original
            ).height()
        if alto + alto_original <= area.height() or escala_letra <= ESCALA_MINIMA_LETRA:
            return fuente, alto_original
        escala_letra -= 0.05


def _fuente_traduccion(config: ConfigOverlay, escala_letra: float) -> QFont:
    # tamano_letra está en píxeles lógicos: respeta el escalado de Windows.
    fuente = QFont(FUENTE_TRADUCCION)
    fuente.setPixelSize(max(8, round(config.tamano_letra * escala_letra)))
    return fuente


def _fuente_original(fuente_traduccion: QFont) -> QFont:
    fuente = QFont(FUENTE_ORIGINAL)
    fuente.setPixelSize(max(8, round(fuente_traduccion.pixelSize() * 0.55)))
    return fuente


def _dibujar_texto(
    pintor: QPainter, zona: QRect, texto: str, fuente: QFont, color: QColor, escala: float
) -> None:
    opciones = Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
    pintor.setFont(fuente)
    # Sombra de 2 píxeles reales (no lógicos: con escalado alto se vería como texto doble)
    # para que se lea sobre cualquier fondo del juego.
    desplazamiento = DESPLAZAMIENTO_SOMBRA_PX / escala
    pintor.setPen(QColor(0, 0, 0, 170))
    pintor.drawText(QRectF(zona).translated(desplazamiento, desplazamiento), opciones, texto)
    pintor.setPen(color)
    pintor.drawText(QRectF(zona), opciones, texto)


class ClienteWebSocket(QThread):
    """Recibe los mensajes del servidor en otro hilo y los entrega como señales de Qt;
    enviar() le manda mensajes desde el hilo de Qt (el pedido de traducción manual)."""

    mensaje = Signal(dict)
    conexion = Signal(bool)

    def __init__(self, url: str) -> None:
        super().__init__()
        self._url = url
        self._detener = False
        self._conectado = False
        self._salientes: queue.Queue[dict] = queue.Queue()

    def run(self) -> None:
        espera = 0.5
        while not self._detener:
            try:
                # Sin proxy: el servidor es local.
                with connect(self._url, open_timeout=3, proxy=None) as websocket:
                    # Lo que enviar() encoló justo cuando se cortaba la conexión anterior
                    # es un pedido viejo: no sale con esta.
                    self._descartar_salientes()
                    self._conectado = True
                    self.conexion.emit(True)
                    espera = 0.5
                    while not self._detener:
                        self._mandar_salientes(websocket)
                        try:
                            datos = websocket.recv(timeout=ESPERA_RECEPCION_S)
                        except TimeoutError:
                            continue
                        self.mensaje.emit(json.loads(datos))
            except (OSError, WebSocketException, ValueError):
                pass
            self._conectado = False
            self._descartar_salientes()
            self.conexion.emit(False)
            self._esperar(espera)
            espera = min(espera * 2, ESPERA_RECONEXION_MAXIMA_S)

    def enviar(self, mensaje: dict) -> None:
        """Lo manda el hilo del cliente en cuanto puede; sin conexión, se descarta (un
        pedido viejo no debe dispararse al reconectar)."""
        if self._conectado:
            self._salientes.put(mensaje)

    def detener(self) -> None:
        self._detener = True
        self.wait(3000)

    def _mandar_salientes(self, websocket) -> None:
        while True:
            try:
                mensaje = self._salientes.get_nowait()
            except queue.Empty:
                return
            websocket.send(json.dumps(mensaje, ensure_ascii=False))

    def _descartar_salientes(self) -> None:
        while True:
            try:
                self._salientes.get_nowait()
            except queue.Empty:
                return

    def _esperar(self, segundos: float) -> None:
        restante = segundos
        while restante > 0 and not self._detener:
            self.msleep(100)
            restante -= 0.1


def crear_icono() -> QIcon:
    """El "▼" ámbar de la página, dibujado sin archivos externos."""
    return QIcon(pintar_icono(64))


def pintar_icono(lado: int) -> QPixmap:
    """El "▼" de crear_icono() en un cuadrado de lado×lado píxeles (también para el .ico)."""
    imagen = QPixmap(lado, lado)
    imagen.fill(Qt.GlobalColor.transparent)
    escala = lado / 64
    pintor = QPainter(imagen)
    pintor.setRenderHint(QPainter.RenderHint.Antialiasing)
    pintor.setPen(Qt.PenStyle.NoPen)
    pintor.setBrush(COLOR_AMBAR)
    pintor.drawPolygon(
        QPolygonF([QPointF(8 * escala, 16 * escala), QPointF(56 * escala, 16 * escala), QPointF(32 * escala, 54 * escala)])
    )
    pintor.end()
    return imagen
