"""Modo "Acomodar en pantalla": la región y el overlay se arrastran sobre el juego.

Se muestran marcos encima del juego, en vivo (no sobre una captura congelada):
se arrastra el centro para mover, los bordes o esquinas para redimensionar, y
las flechas mueven el marco seleccionado 1 px (10 px con Shift). Nada se
escribe mientras se arrastra: Guardar (Enter) escribe config.toml una vez y
Cancelar (Esc) descarta. Los marcos se excluyen de la captura, así el OCR no
los lee.

Con el overlay "sobre la región" hay un solo marco (la región, con la vista
previa del overlay adentro): dos marcos superpuestos no se podrían agarrar
por separado.
"""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import QObject, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QKeyEvent, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from traductor.captura import Monitor
from traductor.configuracion import LIMITES_OVERLAY, ConfigOverlay, Configuracion
from traductor.ui.geometria import Manija, arrastrar, desplazar, manija_en
from traductor.ui.menu.escritor import EscritorConfig
from traductor.ui.menu.ventana import ESTILO
from traductor.ui.modelo_overlay import (
    ALTO_MINIMO_SELECCION,
    ANCHO_MINIMO_SELECCION,
    Rectangulo,
    Vista,
    calcular_rectangulo,
)
from traductor.ui.overlay import dibujar_overlay, excluir_de_captura, rectangulo_logico
from traductor.ui.pantallas import pantalla_del_monitor

MARGEN_MANIJA = 8  # píxeles lógicos alrededor de bordes y esquinas
LADO_MANIJA = 8
COLOR_AMBAR = QColor(240, 164, 58)
COLOR_RELLENO = QColor(240, 164, 58, 28)  # casi transparente, pero recibe el mouse
INSTRUCCIONES = "Arrastra los marcos · flechas: 1 px (Shift: 10) · Enter guarda · Esc cancela"

CURSORES: dict[Manija, Qt.CursorShape] = {
    "mover": Qt.CursorShape.SizeAllCursor,
    "n": Qt.CursorShape.SizeVerCursor,
    "s": Qt.CursorShape.SizeVerCursor,
    "e": Qt.CursorShape.SizeHorCursor,
    "o": Qt.CursorShape.SizeHorCursor,
    "no": Qt.CursorShape.SizeFDiagCursor,
    "se": Qt.CursorShape.SizeFDiagCursor,
    "ne": Qt.CursorShape.SizeBDiagCursor,
    "so": Qt.CursorShape.SizeBDiagCursor,
}
FLECHAS = {
    Qt.Key.Key_Left: "izquierda",
    Qt.Key.Key_Right: "derecha",
    Qt.Key.Key_Up: "arriba",
    Qt.Key.Key_Down: "abajo",
}


class MarcoEditable(QWidget):
    """Ventana sin bordes sobre un rectángulo de la pantalla, que se mueve y redimensiona."""

    cambiado = Signal()
    seleccionado = Signal()
    guardar_pedido = Signal()
    cancelar_pedido = Signal()
    TAMANO_MINIMO = (ANCHO_MINIMO_SELECCION, ALTO_MINIMO_SELECCION)
    """Ancho y alto mínimos (píxeles físicos) al redimensionar."""

    def __init__(self, rectangulo: Rectangulo, monitor: Monitor, etiqueta: str) -> None:
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.rectangulo = rectangulo
        """En píxeles físicos, relativo al monitor."""
        self._monitor = monitor
        self._etiqueta = etiqueta
        self._escala = pantalla_del_monitor(monitor).devicePixelRatio()
        self._seleccionado = False
        self._arrastre: tuple[Manija, QPointF, Rectangulo] | None = None
        self.setGeometry(self.rect_logico())

    def rect_logico(self) -> QRect:
        return rectangulo_logico(self.rectangulo, self._monitor)[0]

    def cambiar_rectangulo(self, nuevo: Rectangulo, avisar: bool = True) -> None:
        self.rectangulo = nuevo
        self.setGeometry(self.rect_logico())
        self.update()
        if avisar:
            self.cambiado.emit()

    def seleccionar(self, seleccionado: bool) -> None:
        self._seleccionado = seleccionado
        self.update()

    def dibujar_contenido(self, pintor: QPainter, area: QRect) -> None:
        pintor.fillRect(area, COLOR_RELLENO)

    # ---- Mouse y teclado ----

    def mousePressEvent(self, evento: QMouseEvent) -> None:  # noqa: N802 (nombre de Qt)
        if evento.button() != Qt.MouseButton.LeftButton:
            return
        manija = self._manija_en(evento.position()) or "mover"
        self._arrastre = (manija, evento.globalPosition(), self.rectangulo)
        self.seleccionado.emit()
        self.setFocus()
        self.activateWindow()

    def mouseMoveEvent(self, evento: QMouseEvent) -> None:  # noqa: N802
        if self._arrastre is None:
            manija = self._manija_en(evento.position())
            self.setCursor(CURSORES.get(manija, Qt.CursorShape.ArrowCursor) if manija else Qt.CursorShape.ArrowCursor)
            return
        manija, inicio, base = self._arrastre
        # El mouse se mueve en píxeles lógicos; la geometría trabaja en físicos.
        delta = evento.globalPosition() - inicio
        dx, dy = round(delta.x() * self._escala), round(delta.y() * self._escala)
        ancho_minimo, alto_minimo = self.TAMANO_MINIMO
        self.cambiar_rectangulo(
            arrastrar(
                base, manija, dx, dy, self._monitor.ancho, self._monitor.alto,
                ancho_minimo=ancho_minimo, alto_minimo=alto_minimo,
            )
        )

    def mouseReleaseEvent(self, _evento: QMouseEvent) -> None:  # noqa: N802
        self._arrastre = None

    def keyPressEvent(self, evento: QKeyEvent) -> None:  # noqa: N802
        tecla = evento.key()
        if tecla in FLECHAS:
            grande = bool(evento.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            self.cambiar_rectangulo(
                desplazar(self.rectangulo, FLECHAS[tecla], grande, self._monitor.ancho, self._monitor.alto)
            )
        elif tecla in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.guardar_pedido.emit()
        elif tecla == Qt.Key.Key_Escape:
            self.cancelar_pedido.emit()
        else:
            super().keyPressEvent(evento)

    def _manija_en(self, posicion: QPointF) -> Manija | None:
        x = self.rectangulo.izquierda + round(posicion.x() * self._escala)
        y = self.rectangulo.arriba + round(posicion.y() * self._escala)
        return manija_en(x, y, self.rectangulo, margen=round(MARGEN_MANIJA * self._escala))

    # ---- Dibujo ----

    def paintEvent(self, _evento) -> None:  # noqa: N802
        pintor = QPainter(self)
        pintor.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = QRect(0, 0, self.width(), self.height())
        self.dibujar_contenido(pintor, area)

        pluma = QPen(COLOR_AMBAR, 3 if self._seleccionado else 2)
        pluma.setStyle(Qt.PenStyle.SolidLine if self._seleccionado else Qt.PenStyle.DashLine)
        pintor.setPen(pluma)
        pintor.setBrush(Qt.BrushStyle.NoBrush)
        pintor.drawRect(QRectF(area).adjusted(1, 1, -1, -1))
        if self._seleccionado:
            self._dibujar_manijas(pintor, area)
        self._dibujar_etiqueta(pintor)

    def _dibujar_manijas(self, pintor: QPainter, area: QRect) -> None:
        pintor.setPen(Qt.PenStyle.NoPen)
        pintor.setBrush(COLOR_AMBAR)
        medio = LADO_MANIJA / 2
        for x in (area.left(), area.center().x(), area.right()):
            for y in (area.top(), area.center().y(), area.bottom()):
                if (x, y) != (area.center().x(), area.center().y()):
                    pintor.drawRect(QRectF(x - medio, y - medio, LADO_MANIJA, LADO_MANIJA))

    def _dibujar_etiqueta(self, pintor: QPainter) -> None:
        r = self.rectangulo
        texto = f"{self._etiqueta} · {r.izquierda}, {r.arriba} · {r.ancho} × {r.alto} px"
        fuente = QFont("Bahnschrift")
        fuente.setPointSize(9)
        pintor.setFont(fuente)
        medidas = pintor.fontMetrics().boundingRect(texto).adjusted(-8, -4, 8, 4)
        caja = QRectF(6, 6, medidas.width(), medidas.height())
        pintor.setPen(Qt.PenStyle.NoPen)
        pintor.setBrush(COLOR_AMBAR)
        pintor.drawRoundedRect(caja, 4, 4)
        pintor.setPen(QColor(14, 13, 11))
        pintor.drawText(caja, Qt.AlignmentFlag.AlignCenter, texto)


class MarcoRegion(MarcoEditable):
    """La región de captura; con el overlay "sobre la región", lo muestra adentro."""

    def __init__(
        self,
        rectangulo: Rectangulo,
        monitor: Monitor,
        vista_overlay: tuple[Vista, ConfigOverlay] | None = None,
    ) -> None:
        super().__init__(rectangulo, monitor, "Lo que lee el OCR")
        self._vista_overlay = vista_overlay

    def dibujar_contenido(self, pintor: QPainter, area: QRect) -> None:
        if self._vista_overlay is not None:
            vista, config = self._vista_overlay
            pintor.save()
            pintor.setOpacity(0.75)  # se ve el juego debajo para alinear la región
            dibujar_overlay(pintor, area, vista, config, self._escala)
            pintor.restore()
        super().dibujar_contenido(pintor, area)


class MarcoOverlay(MarcoEditable):
    """El overlay, dibujado tal como se verá en el juego."""

    # Lo que acepta [overlay]: más chico, Guardar fallaría (y no guardaría ni la región).
    TAMANO_MINIMO = (LIMITES_OVERLAY["ancho"][0], LIMITES_OVERLAY["alto"][0])

    def __init__(self, rectangulo: Rectangulo, monitor: Monitor, vista: Vista, config: ConfigOverlay) -> None:
        super().__init__(rectangulo, monitor, "Overlay")
        self._vista = vista
        self._config = config

    def dibujar_contenido(self, pintor: QPainter, area: QRect) -> None:
        dibujar_overlay(pintor, area, self._vista, self._config, self._escala)


class BarraAcomodar(QWidget):
    """Instrucciones y botones Guardar / Cancelar, arriba al centro del monitor."""

    def __init__(self, monitor: Monitor) -> None:
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setStyleSheet(ESTILO + "QWidget { border-radius: 6px; }")
        self.boton_guardar = QPushButton("Guardar")
        self.boton_cancelar = QPushButton("Cancelar")
        diseno = QHBoxLayout(self)
        diseno.addWidget(QLabel(INSTRUCCIONES))
        diseno.addWidget(self.boton_guardar)
        diseno.addWidget(self.boton_cancelar)
        self.adjustSize()
        pantalla = pantalla_del_monitor(monitor).geometry()
        self.move(pantalla.center().x() - self.width() // 2, pantalla.top() + 24)


class ModoAcomodar(QObject):
    terminado = Signal(bool)
    """True si se guardó; False si se canceló."""

    def __init__(
        self, config: Configuracion, monitor: Monitor, vista: Vista, escritor: EscritorConfig
    ) -> None:
        super().__init__()
        self._config = config
        self._monitor = monitor
        self._escritor = escritor
        self._abierto = False
        self._overlay_movido = False
        self.config_resultante: Configuracion | None = None

        overlay = config.overlay
        un_solo_marco = overlay.posicion == "sobre_region" or not overlay.activo
        captura = config.captura
        self.marco_region = MarcoRegion(
            Rectangulo(captura.izquierda, captura.arriba, captura.ancho, captura.alto),
            monitor,
            (vista, overlay) if un_solo_marco and overlay.activo else None,
        )
        self.marco_overlay: MarcoOverlay | None = None
        if not un_solo_marco:
            self.marco_overlay = MarcoOverlay(
                calcular_rectangulo(captura, monitor, overlay), monitor, vista, overlay
            )
            self.marco_overlay.cambiado.connect(self._al_mover_overlay)
        self.barra = BarraAcomodar(monitor)

        self.marco_region.cambiado.connect(self._al_mover_region)
        for marco in self._marcos():
            marco.seleccionado.connect(lambda marco=marco: self._seleccionar(marco))
            marco.guardar_pedido.connect(self.guardar)
            marco.cancelar_pedido.connect(self.cancelar)
        self.barra.boton_guardar.clicked.connect(self.guardar)
        self.barra.boton_cancelar.clicked.connect(self.cancelar)

    def _marcos(self) -> list[MarcoEditable]:
        return [m for m in (self.marco_region, self.marco_overlay) if m is not None]

    def _ventanas(self) -> list[QWidget]:
        return [*self._marcos(), self.barra]

    def abrir(self) -> bool:
        """Muestra los marcos; False (y nada visible) si no se pueden excluir de la captura."""
        for ventana in self._ventanas():
            if not excluir_de_captura(ventana):
                self._cerrar()
                return False
        for ventana in self._ventanas():
            ventana.show()
        self._abierto = True
        self._seleccionar(self.marco_region)
        self.marco_region.activateWindow()
        self.marco_region.setFocus()
        return True

    def guardar(self) -> None:
        if not self._abierto:
            return
        r = self.marco_region.rectangulo
        captura = replace(self._config.captura, izquierda=r.izquierda, arriba=r.arriba, ancho=r.ancho, alto=r.alto)
        for clave in ("izquierda", "arriba", "ancho", "alto"):
            self._escritor.cambiar("captura", clave, getattr(captura, clave))
        overlay = self._config.overlay
        if self.marco_overlay is not None and self._overlay_movido:
            o = self.marco_overlay.rectangulo
            overlay = replace(
                overlay, posicion="personalizada", izquierda=o.izquierda, arriba=o.arriba, ancho=o.ancho, alto=o.alto
            )
            for clave in ("posicion", "izquierda", "arriba", "ancho", "alto"):
                self._escritor.cambiar("overlay", clave, getattr(overlay, clave))
        self._escritor.escribir_ya()
        self.config_resultante = replace(self._config, captura=captura, overlay=overlay)
        self._cerrar()
        self.terminado.emit(True)

    def cancelar(self) -> None:
        if not self._abierto:
            self._cerrar()
            return
        self._cerrar()
        self.terminado.emit(False)

    def _cerrar(self) -> None:
        self._abierto = False
        for ventana in self._ventanas():
            ventana.close()

    def _seleccionar(self, elegido: MarcoEditable) -> None:
        for marco in self._marcos():
            marco.seleccionar(marco is elegido)

    def _al_mover_region(self) -> None:
        # Mientras el overlay no se mueva por su cuenta, sigue a la región (encima/debajo).
        if self.marco_overlay is not None and not self._overlay_movido:
            r = self.marco_region.rectangulo
            region = replace(self._config.captura, izquierda=r.izquierda, arriba=r.arriba, ancho=r.ancho, alto=r.alto)
            self.marco_overlay.cambiar_rectangulo(
                calcular_rectangulo(region, self._monitor, self._config.overlay), avisar=False
            )

    def _al_mover_overlay(self) -> None:
        self._overlay_movido = True
