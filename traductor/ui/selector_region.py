"""Selector visual de la región de captura.

Muestra a pantalla completa una captura congelada del monitor; se arrastra un
rectángulo sobre la caja de diálogo. La selección se calcula sobre la propia
captura, así que sale en píxeles físicos aunque Windows tenga escalado.
"""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QEventLoop, QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QKeyEvent, QMouseEvent, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from traductor.captura import Monitor
from traductor.ui.modelo_overlay import a_coordenadas_de_imagen, seleccion_valida
from traductor.ui.overlay import excluir_de_captura
from traductor.ui.pantallas import pantalla_del_monitor

COLOR_AMBAR = QColor(240, 164, 58)
COLOR_OSCURECER = QColor(0, 0, 0, 150)
INSTRUCCIONES = "Arrastra para marcar la caja de diálogo  ·  Enter guarda  ·  Esc cancela"
INSTRUCCIONES_RAPIDO = "Arrastra sobre el texto que quieres traducir  ·  Esc cancela"


class SelectorRegion(QWidget):
    cerrado = Signal()

    def __init__(
        self, captura: np.ndarray, inicial: QRect | None = None, rapido: bool = False, instrucciones: str = ""
    ) -> None:
        """rapido: termina al soltar el mouse, sin esperar Enter."""
        super().__init__()
        self._rapido = rapido
        self._instrucciones = instrucciones or (INSTRUCCIONES_RAPIDO if rapido else INSTRUCCIONES)
        alto, ancho = captura.shape[:2]
        datos = np.ascontiguousarray(captura)
        self._imagen = QImage(datos.data, ancho, alto, datos.strides[0], QImage.Format.Format_BGR888).copy()
        self._seleccion: QRect | None = inicial
        self._origen: QPoint | None = None
        self.resultado: QRect | None = None
        """Región elegida en píxeles físicos, o None si se canceló."""
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setCursor(Qt.CursorShape.CrossCursor)

    # ---- Eventos ----

    def mousePressEvent(self, evento: QMouseEvent) -> None:  # noqa: N802 (nombre de Qt)
        if evento.button() == Qt.MouseButton.LeftButton:
            self._origen = self._a_imagen(evento.position().x(), evento.position().y())
            self._seleccion = _rectangulo_entre(self._origen, self._origen)
            self.update()

    def mouseMoveEvent(self, evento: QMouseEvent) -> None:  # noqa: N802
        if self._origen is not None:
            punto = self._a_imagen(evento.position().x(), evento.position().y())
            self._seleccion = _rectangulo_entre(self._origen, punto)
            self.update()

    def mouseReleaseEvent(self, _evento: QMouseEvent) -> None:  # noqa: N802
        self._origen = None
        if self._rapido:
            self._aceptar()

    def _aceptar(self) -> None:
        if self._seleccion is not None and seleccion_valida(
            self._seleccion.width(), self._seleccion.height()
        ):
            self.resultado = QRect(self._seleccion)
            self.close()

    def keyPressEvent(self, evento: QKeyEvent) -> None:  # noqa: N802
        if evento.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._aceptar()
        elif evento.key() == Qt.Key.Key_Escape:
            self.close()

    def closeEvent(self, evento) -> None:  # noqa: N802
        super().closeEvent(evento)
        self.cerrado.emit()

    def paintEvent(self, _evento) -> None:  # noqa: N802
        pintor = QPainter(self)
        pintor.setRenderHint(QPainter.RenderHint.Antialiasing)
        pintor.drawImage(QRectF(self.rect()), self._imagen)

        oscuro = QPainterPath()
        oscuro.addRect(QRectF(self.rect()))
        seleccion = self._en_ventana(self._seleccion) if self._seleccion else None
        if seleccion is not None:
            recorte = QPainterPath()
            recorte.addRect(seleccion)
            oscuro = oscuro.subtracted(recorte)
        pintor.fillPath(oscuro, COLOR_OSCURECER)

        if seleccion is not None:
            pintor.setPen(QPen(COLOR_AMBAR, 2))
            pintor.setBrush(Qt.BrushStyle.NoBrush)
            pintor.drawRect(seleccion)
            self._dibujar_medidas(pintor, seleccion)
        self._dibujar_instrucciones(pintor)

    # ---- Ayudantes ----

    def _a_imagen(self, x: float, y: float) -> QPoint:
        columna, fila = a_coordenadas_de_imagen(
            x, y, (self.width(), self.height()), (self._imagen.width(), self._imagen.height())
        )
        return QPoint(columna, fila)

    def _en_ventana(self, rectangulo: QRect) -> QRectF:
        escala_x = self.width() / self._imagen.width()
        escala_y = self.height() / self._imagen.height()
        return QRectF(
            rectangulo.x() * escala_x,
            rectangulo.y() * escala_y,
            rectangulo.width() * escala_x,
            rectangulo.height() * escala_y,
        )

    def _dibujar_medidas(self, pintor: QPainter, seleccion: QRectF) -> None:
        s = self._seleccion
        valida = seleccion_valida(s.width(), s.height())
        texto = f"{s.x()}, {s.y()}  ·  {s.width()} × {s.height()} px"
        if not valida:
            texto += "  (demasiado pequeña)"
        pintor.setFont(_fuente(13))
        medidas = pintor.fontMetrics().boundingRect(texto).adjusted(-10, -6, 10, 6)
        arriba = seleccion.top() - medidas.height() - 8
        if arriba < 0:
            arriba = seleccion.bottom() + 8
        caja = QRectF(seleccion.left(), arriba, medidas.width(), medidas.height())
        pintor.setPen(Qt.PenStyle.NoPen)
        pintor.setBrush(COLOR_AMBAR if valida else QColor(228, 105, 76))
        pintor.drawRoundedRect(caja, 6, 6)
        pintor.setPen(QColor(14, 13, 11))
        pintor.drawText(caja, Qt.AlignmentFlag.AlignCenter, texto)

    def _dibujar_instrucciones(self, pintor: QPainter) -> None:
        texto = self._instrucciones
        pintor.setFont(_fuente(15))
        medidas = pintor.fontMetrics().boundingRect(texto).adjusted(-18, -10, 18, 10)
        caja = QRectF((self.width() - medidas.width()) / 2, 24, medidas.width(), medidas.height())
        pintor.setPen(Qt.PenStyle.NoPen)
        pintor.setBrush(QColor(14, 13, 11, 230))
        pintor.drawRoundedRect(caja, 8, 8)
        pintor.setPen(QColor(241, 232, 212))
        pintor.drawText(caja, Qt.AlignmentFlag.AlignCenter, texto)


def _rectangulo_entre(a: QPoint, b: QPoint) -> QRect:
    # No se usa QRect(a, b): toma la esquina inferior derecha como incluida y
    # en el borde la región se pasaría por un píxel del monitor.
    return QRect(min(a.x(), b.x()), min(a.y(), b.y()), abs(a.x() - b.x()), abs(a.y() - b.y()))


def _fuente(tamano: int) -> QFont:
    fuente = QFont("Bahnschrift")
    fuente.setPointSize(tamano)
    return fuente


def seleccionar_region(
    captura: np.ndarray,
    monitor: Monitor,
    inicial: QRect | None,
    rapido: bool = False,
    instrucciones: str = "",
) -> QRect | None:
    """Abre el selector a pantalla completa sobre el monitor y devuelve la región elegida.

    Corre su propio bucle de eventos hasta que se cierra, así funciona igual
    desde un script como desde el panel, que ya tiene su bucle en marcha.
    """
    pantalla = pantalla_del_monitor(monitor)
    selector = SelectorRegion(captura, inicial, rapido, instrucciones)
    selector.setScreen(pantalla)
    selector.setGeometry(pantalla.geometry())
    # En automático el servidor sigue leyendo la región: que vea el juego y no la imagen congelada.
    excluir_de_captura(selector)
    bucle = QEventLoop()
    selector.cerrado.connect(bucle.quit)
    selector.showFullScreen()
    selector.activateWindow()
    bucle.exec()
    return selector.resultado
