"""Overlay: ventana transparente que muestra la traducción encima del juego.

- No recibe clics ni foco: el mouse y el teclado siguen yendo al juego.
- Está excluida de la captura de pantalla (WDA_EXCLUDEFROMCAPTURE): tú la ves,
  pero mss no, así que el OCR nunca lee la traducción aunque tape la región.
- Recibe los diálogos del servidor por WebSocket, como la página web.
"""

from __future__ import annotations

import ctypes
import json
import signal

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QFontMetrics, QIcon, QPainter, QPixmap, QPolygonF
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon, QWidget
from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

from traductor.captura import Monitor
from traductor.configuracion import Configuracion, ConfigOverlay
from traductor.ui.modelo_overlay import (
    EstadoOverlay,
    Rectangulo,
    Vista,
    calcular_rectangulo,
    url_websocket,
)
from traductor.ui.pantallas import pantalla_del_monitor

WDA_EXCLUDEFROMCAPTURE = 0x11
ESPERA_RECONEXION_MAXIMA_S = 5.0
ESCALA_MINIMA_LETRA = 0.5  # si el texto no entra, la letra se reduce hasta la mitad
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

    def mostrar(self, vista: Vista | None) -> None:
        self._vista = vista
        self.update()

    def alternar(self) -> None:
        self.oculto_por_usuario = not self.oculto_por_usuario
        self.update()

    def paintEvent(self, _evento) -> None:  # noqa: N802 (nombre de Qt)
        vista = self._vista
        if vista is None or self.oculto_por_usuario:
            return  # ventana totalmente transparente
        pintor = QPainter(self)
        pintor.setRenderHint(QPainter.RenderHint.Antialiasing)
        pintor.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        fondo = QColor(COLOR_FONDO)
        fondo.setAlphaF(self._config.opacidad_fondo)
        pintor.setPen(Qt.PenStyle.NoPen)
        pintor.setBrush(fondo)
        pintor.drawRoundedRect(QRectF(self.rect()), 10, 10)
        pintor.setBrush(COLOR_AMBAR)
        pintor.drawRect(QRectF(0, 10, 3, self.height() - 20))

        margen = max(12, round(self.height() * 0.08))
        area = self.rect().adjusted(margen + 6, margen, -margen, -margen)
        if vista.pendiente:
            self._dibujar_texto(pintor, area, "…", self._fuente_traduccion(1.0), COLOR_TENUE, self._escala)
            return

        original = vista.original if self._config.mostrar_original else ""
        fuente, alto_original = self._ajustar_fuente(area, vista.traduccion, original)
        alto_traduccion = QFontMetrics(fuente).boundingRect(
            area, Qt.TextFlag.TextWordWrap, vista.traduccion
        ).height()
        separacion = round(alto_traduccion * 0.15) if original else 0
        arriba = area.top() + (area.height() - alto_traduccion - separacion - alto_original) // 2
        zona_traduccion = QRect(area.left(), arriba, area.width(), alto_traduccion)
        self._dibujar_texto(pintor, zona_traduccion, vista.traduccion, fuente, COLOR_TEXTO, self._escala)
        if original:
            zona_original = QRect(
                area.left(), arriba + alto_traduccion + separacion, area.width(), alto_original
            )
            self._dibujar_texto(
                pintor, zona_original, original, self._fuente_original(fuente), COLOR_TENUE, self._escala
            )

    def _ajustar_fuente(self, area: QRect, traduccion: str, original: str) -> tuple[QFont, int]:
        """La fuente más grande (hasta tamano_letra) con la que el texto entra en el área."""
        escala = 1.0
        while True:
            fuente = self._fuente_traduccion(escala)
            alto = QFontMetrics(fuente).boundingRect(area, Qt.TextFlag.TextWordWrap, traduccion).height()
            alto_original = 0
            if original:
                alto_original = QFontMetrics(self._fuente_original(fuente)).boundingRect(
                    area, Qt.TextFlag.TextWordWrap, original
                ).height()
            if alto + alto_original <= area.height() or escala <= ESCALA_MINIMA_LETRA:
                return fuente, alto_original
            escala -= 0.05

    def _fuente_traduccion(self, escala: float) -> QFont:
        # tamano_letra está en píxeles lógicos: respeta el escalado de Windows.
        fuente = QFont(FUENTE_TRADUCCION)
        fuente.setPixelSize(max(8, round(self._config.tamano_letra * escala)))
        return fuente

    def _fuente_original(self, fuente_traduccion: QFont) -> QFont:
        fuente = QFont(FUENTE_ORIGINAL)
        fuente.setPixelSize(max(8, round(fuente_traduccion.pixelSize() * 0.55)))
        return fuente

    @staticmethod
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
    """Recibe los mensajes del servidor en otro hilo y los entrega como señales de Qt."""

    mensaje = Signal(dict)
    conexion = Signal(bool)

    def __init__(self, url: str) -> None:
        super().__init__()
        self._url = url
        self._detener = False

    def run(self) -> None:
        espera = 0.5
        while not self._detener:
            try:
                # Sin proxy: el servidor es local.
                with connect(self._url, open_timeout=3, proxy=None) as websocket:
                    self.conexion.emit(True)
                    espera = 0.5
                    while not self._detener:
                        try:
                            datos = websocket.recv(timeout=0.5)
                        except TimeoutError:
                            continue
                        self.mensaje.emit(json.loads(datos))
            except (OSError, WebSocketException, ValueError):
                pass
            self.conexion.emit(False)
            self._esperar(espera)
            espera = min(espera * 2, ESPERA_RECONEXION_MAXIMA_S)

    def detener(self) -> None:
        self._detener = True
        self.wait(3000)

    def _esperar(self, segundos: float) -> None:
        restante = segundos
        while restante > 0 and not self._detener:
            self.msleep(100)
            restante -= 0.1


def crear_icono() -> QIcon:
    """El "▼" ámbar de la página, dibujado sin archivos externos."""
    imagen = QPixmap(64, 64)
    imagen.fill(Qt.GlobalColor.transparent)
    pintor = QPainter(imagen)
    pintor.setRenderHint(QPainter.RenderHint.Antialiasing)
    pintor.setPen(Qt.PenStyle.NoPen)
    pintor.setBrush(COLOR_AMBAR)
    pintor.drawPolygon(QPolygonF([QPointF(8, 16), QPointF(56, 16), QPointF(32, 54)]))
    pintor.end()
    return QIcon(imagen)


def ejecutar_overlay(app: QApplication, config: Configuracion, monitor: Monitor) -> int:
    """Crea el overlay, el ícono de la bandeja y la conexión; corre hasta que se cierre."""
    rectangulo = calcular_rectangulo(config.captura, monitor, config.overlay)
    geometria, escala = rectangulo_logico(rectangulo, monitor)
    ventana = VentanaOverlay(geometria, escala, config.overlay)
    ventana.show()
    if not excluir_de_captura(ventana) and config.overlay.posicion == "sobre_region":
        print(
            "Error: Windows no permitió excluir el overlay de la captura (requiere Windows 10 "
            "2004 o posterior). Sobre la región, el OCR leería la traducción. Usa "
            '[overlay].posicion = "encima_de_region" o "debajo_de_region".'
        )
        return 1

    estado = EstadoOverlay()
    url = url_websocket(config.servidor)
    cliente = ClienteWebSocket(url)
    icono = QSystemTrayIcon(crear_icono())

    def actualizar_tooltip() -> None:
        conexion = "conectado" if estado.conectado else "sin conexión con el servidor"
        oculto = " (oculto)" if ventana.oculto_por_usuario else ""
        icono.setToolTip(f"Traductor: overlay {conexion}{oculto}")

    def al_recibir(mensaje: dict) -> None:
        estado.procesar(mensaje)
        ventana.mostrar(estado.vista)

    def al_cambiar_conexion(conectado: bool) -> None:
        estado.cambiar_conexion(conectado)
        ventana.mostrar(estado.vista)
        actualizar_tooltip()

    accion_alternar = QAction("Ocultar overlay")

    def alternar() -> None:
        ventana.alternar()
        accion_alternar.setText("Mostrar overlay" if ventana.oculto_por_usuario else "Ocultar overlay")
        actualizar_tooltip()

    accion_alternar.triggered.connect(alternar)
    accion_salir = QAction("Salir")
    accion_salir.triggered.connect(app.quit)
    menu = QMenu()
    menu.addAction(accion_alternar)
    menu.addSeparator()
    menu.addAction(accion_salir)
    icono.setContextMenu(menu)
    icono.activated.connect(
        lambda motivo: alternar() if motivo == QSystemTrayIcon.ActivationReason.Trigger else None
    )
    actualizar_tooltip()
    icono.show()

    cliente.mensaje.connect(al_recibir)
    cliente.conexion.connect(al_cambiar_conexion)
    cliente.start()

    # Qt no deja que Python procese Ctrl+C mientras corre su bucle: un temporizador
    # le devuelve el control cada tanto.
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    despertador = QTimer()
    despertador.timeout.connect(lambda: None)
    despertador.start(200)

    print(
        f"Overlay activo, conectándose a {url}. Clic en el ícono de la bandeja para "
        "ocultarlo o mostrarlo; clic derecho → Salir (o Ctrl+C) para cerrarlo."
    )
    try:
        return app.exec()
    finally:
        cliente.detener()
        icono.hide()
