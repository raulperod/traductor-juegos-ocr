"""Barrita flotante: el modo (Auto | Manual) y el botón Traducir, siempre a la vista.

- Siempre encima del juego, sin bordes y sin entrada en la barra de tareas.
- No toma el foco (WS_EX_NOACTIVATE): un clic no le saca el teclado al juego,
  que de otro modo podría pausarse o soltar el mouse.
- Excluida de la captura, como el overlay: el OCR no la lee aunque quede sobre la región.
- Se arrastra desde cualquier parte que no sea un botón; al soltarla avisa su
  posición en píxeles físicos y el panel la guarda en [control].
- Los avisos (atajo ocupado, no excluida de la captura) se escriben en la barra
  misma: una ventana que nunca está activa no muestra ayudas emergentes, y la de
  Qt sería otra ventana, sin excluir de la captura.

El panel (traductor/ui/panel.py) la crea, la ubica y la conecta con el servidor.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes

from PySide6.QtCore import QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QMouseEvent
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QLabel, QPushButton, QWidget

from traductor.ui import overlay
from traductor.ui.menu.controles import cambiar_tono
from traductor.ui.overlay import excluir_de_captura

TEXTO_TRADUCIR = "Traducir"
TEXTO_AJUSTES = "Ajustes"
ANCHO_MAXIMO_AVISO = 240
"""Píxeles lógicos: un aviso largo se recorta, no ensancha la barra sobre el juego."""
TEXTO_LEYENDO = "Leyendo…"
DURACION_ANUNCIO_MS = 4000
AYUDA_TRADUCIR = "Pide la traducción del diálogo en pantalla (modo manual)"
AYUDA_BARRA = (
    "Auto: traduce cada diálogo nuevo. Manual: solo cuando lo pides (aligera el juego).\n"
    "Arrástrala para moverla."
)
AVISO_SIN_EXCLUIR = "El OCR puede leerla, así que déjala fuera de la caja del diálogo"

GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000

# Instancia propia: los prototipos de abajo no tocan los de ctypes.windll.user32.
_user32 = ctypes.WinDLL("user32")
_user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
_user32.GetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int)
_user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
_user32.SetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t)


class VentanaBarra(QWidget):
    pedido_traduccion = Signal()
    modo_elegido = Signal(str)
    """El usuario eligió otro modo ("automatico" o "manual")."""
    ajustes_pedidos = Signal()
    movida = Signal(int, int)
    """Posición tras arrastrarla: píxeles físicos, relativos al monitor (ver ubicar)."""
    ancho_cambiado = Signal()
    """Un anuncio la ensanchó o la dejó como estaba: conviene volver a ubicarla."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("barra")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.excluida = False
        self._preparada = False
        self._modo = "automatico"
        self._origen = QPoint(0, 0)
        self._escala = 1.0
        self._arrastre: QPoint | None = None
        """Mientras se arrastra: dónde se tomó la barra, respecto de su esquina."""
        self._se_movio = False
        self._aviso: str | None = None
        self._atajo: str | None = None
        self._anuncio: str | None = None
        self._fin_anuncio = QTimer(self)
        self._fin_anuncio.setSingleShot(True)
        self._fin_anuncio.timeout.connect(lambda: self._poner_anuncio(None))

        asa = QLabel("⋮⋮")
        asa.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)  # se arrastra la barra
        # El ▼ del producto, dibujado (no un carácter), y con su nombre: sin texto no se
        # entendía y su ayuda emergente no se ve en una ventana que no toma el foco.
        self.boton_ajustes = QPushButton(TEXTO_AJUSTES)
        self.boton_ajustes.setObjectName("ajustes")
        self.boton_ajustes.setIcon(QIcon(overlay.pintar_icono(32)))
        self.boton_ajustes.setIconSize(QSize(10, 10))
        # El modo es un selector discreto; la acción principal (en manual) es Traducir.
        self.boton_auto = QPushButton("Auto")
        self.boton_manual = QPushButton("Manual")
        self._grupo = QButtonGroup(self)
        self._grupo.setExclusive(True)
        for boton in (self.boton_auto, self.boton_manual):
            boton.setObjectName("modo")
            boton.setCheckable(True)
            self._grupo.addButton(boton)
        self.boton_traducir = QPushButton(TEXTO_TRADUCIR)
        self.boton_traducir.setObjectName("traducir")
        self.etiqueta_aviso = QLabel()
        self.etiqueta_aviso.setObjectName("aviso")
        self.etiqueta_aviso.setMaximumWidth(ANCHO_MAXIMO_AVISO)
        self.etiqueta_aviso.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.etiqueta_aviso.hide()
        for boton in (self.boton_ajustes, self.boton_auto, self.boton_manual, self.boton_traducir):
            boton.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            boton.setCursor(Qt.CursorShape.PointingHandCursor)

        diseno = QHBoxLayout(self)
        diseno.setContentsMargins(6, 4, 6, 4)
        diseno.setSpacing(4)
        diseno.addWidget(asa)
        diseno.addWidget(self.boton_ajustes)
        diseno.addSpacing(4)
        diseno.addWidget(self.boton_auto)
        diseno.addWidget(self.boton_manual)
        diseno.addSpacing(4)
        diseno.addWidget(self.boton_traducir)
        diseno.addWidget(self.etiqueta_aviso)

        self.boton_ajustes.clicked.connect(self.ajustes_pedidos.emit)
        self.boton_traducir.clicked.connect(self.pedido_traduccion.emit)
        self.boton_auto.clicked.connect(lambda: self._elegir("automatico"))
        self.boton_manual.clicked.connect(lambda: self._elegir("manual"))

        self.setStyleSheet(_estilo())
        self._fijar_ancho_traducir()
        self.mostrar_estado("automatico", servidor_listo=False, leyendo=False)
        self._actualizar_ayuda()
        self.adjustSize()

    # ---- Lo que hace el panel ----

    def mostrar_estado(self, modo: str, servidor_listo: bool, leyendo: bool) -> None:
        """Marca el modo y habilita Traducir solo en manual, con el servidor listo
        (conectado y con el modo manual ya aplicado) y sin ráfaga en curso."""
        self._modo = modo
        (self.boton_manual if modo == "manual" else self.boton_auto).setChecked(True)
        # En automático no hay nada que pedir: Traducir no ocupa lugar sobre el juego.
        self.boton_traducir.setVisible(modo == "manual")
        self.boton_traducir.setEnabled(modo == "manual" and servidor_listo and not leyendo)
        self.boton_traducir.setText(TEXTO_LEYENDO if leyendo else self._texto_traducir())
        # Leyendo es un estado activo: en ámbar, no con el gris de deshabilitado.
        if self.boton_traducir.property("leyendo") != leyendo:
            self.boton_traducir.setProperty("leyendo", leyendo)
            self.boton_traducir.style().unpolish(self.boton_traducir)
            self.boton_traducir.style().polish(self.boton_traducir)
        self.adjustSize()

    def mostrar_atajo(self, atajo: str | None) -> None:
        """El atajo que pide la traducción ("F9"), dicho en el botón; None si no funciona."""
        self._atajo = atajo
        self._fijar_ancho_traducir()
        if not self.boton_traducir.property("leyendo"):
            self.boton_traducir.setText(self._texto_traducir())
        self.adjustSize()

    def ubicar(self, punto: QPoint, origen: QPoint, escala: float) -> None:
        """Mueve la barra a punto (lógico). origen es la esquina de la pantalla del monitor y
        escala su devicePixelRatio: con ellos se calcula la posición física al soltarla."""
        self._origen = QPoint(origen)
        self._escala = escala
        self.move(punto)

    def avisar(self, texto: str | None) -> None:
        """Un problema que conviene ver al pasar el mouse (p. ej. el atajo ocupado); None lo quita."""
        self._aviso = texto
        self._actualizar_ayuda()

    def anunciar(self, texto: str) -> None:
        """Una novedad (p. ej. el perfil que se cargó): unos segundos en lugar de los avisos."""
        self._fin_anuncio.start(DURACION_ANUNCIO_MS)
        self._poner_anuncio(texto)

    # ---- Interno ----

    def _poner_anuncio(self, texto: str | None) -> None:
        self._anuncio = texto
        self._actualizar_ayuda()
        self.ancho_cambiado.emit()

    def _texto_traducir(self) -> str:
        return f"{TEXTO_TRADUCIR} · {self._atajo}" if self._atajo else TEXTO_TRADUCIR

    def _fijar_ancho_traducir(self) -> None:
        """El mismo ancho con los dos textos: la barra no cambia de tamaño en cada ráfaga."""
        actual = self.boton_traducir.text()
        anchos = []
        for texto in (TEXTO_LEYENDO, self._texto_traducir()):
            self.boton_traducir.setText(texto)
            self.boton_traducir.ensurePolished()
            anchos.append(self.boton_traducir.sizeHint().width())
        self.boton_traducir.setText(actual)
        self.boton_traducir.setMinimumWidth(max(anchos))

    def _elegir(self, modo: str) -> None:
        if modo != self._modo:
            self._modo = modo
            self.modo_elegido.emit(modo)

    def _actualizar_ayuda(self) -> None:
        avisos = [aviso for aviso in (self._aviso,) if aviso]
        if self._preparada and not self.excluida:
            avisos.append(AVISO_SIN_EXCLUIR)
        extra = "".join(f"\n⚠ {aviso}" for aviso in avisos)
        self.setToolTip(AYUDA_BARRA + extra)
        self.boton_traducir.setToolTip(AYUDA_TRADUCIR + extra)
        completo = self._anuncio or "  ".join(f"⚠ {aviso}" for aviso in avisos)
        cambiar_tono(self.etiqueta_aviso, "anuncio" if self._anuncio else "")
        recortado = self.etiqueta_aviso.fontMetrics().elidedText(
            completo, Qt.TextElideMode.ElideRight, ANCHO_MAXIMO_AVISO - 8
        )
        self.etiqueta_aviso.setText(recortado)
        self.etiqueta_aviso.setToolTip(completo)
        self.etiqueta_aviso.setAccessibleName(completo)
        self.etiqueta_aviso.setVisible(bool(completo))
        self.adjustSize()

    def showEvent(self, evento) -> None:  # noqa: N802 (nombre de Qt)
        if not self._preparada:
            self._preparada = True
            # Antes de verse sobre el juego: que el OCR no la lea y que no tome el foco.
            self.excluida = excluir_de_captura(self)
            hwnd = int(self.winId())
            estilo = _user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
            _user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, estilo | WS_EX_NOACTIVATE)
            self._actualizar_ayuda()
        super().showEvent(evento)

    def mousePressEvent(self, evento: QMouseEvent) -> None:  # noqa: N802 (nombre de Qt)
        if evento.button() == Qt.MouseButton.LeftButton:
            self._arrastre = evento.globalPosition().toPoint() - self.pos()
            self._se_movio = False

    def mouseMoveEvent(self, evento: QMouseEvent) -> None:  # noqa: N802
        if self._arrastre is None:
            return
        nueva = evento.globalPosition().toPoint() - self._arrastre
        if nueva != self.pos():
            self.move(nueva)
            self._se_movio = True

    def mouseReleaseEvent(self, _evento: QMouseEvent) -> None:  # noqa: N802
        if self._arrastre is None:
            return
        self._arrastre = None
        if self._se_movio:
            self.movida.emit(
                round((self.x() - self._origen.x()) * self._escala),
                round((self.y() - self._origen.y()) * self._escala),
            )


def _estilo() -> str:
    # Los colores se leen del módulo al crear la barra (las pruebas pueden cambiarlos).
    fondo = overlay.COLOR_FONDO.name()
    ambar = overlay.COLOR_AMBAR.name()
    texto = overlay.COLOR_TEXTO.name()
    tenue = overlay.COLOR_TENUE.name()
    return f"""
#barra {{ background: {fondo}; border: 1px solid #3a352c; }}
QLabel {{ color: {tenue}; font-size: 13px; padding: 0 2px; }}
QPushButton {{
    background: transparent; color: {texto}; border: 1px solid transparent; border-radius: 4px;
    padding: 3px 8px; font-family: "Bahnschrift", "Segoe UI"; font-size: 13px;
}}
QPushButton:hover:!disabled {{ color: {ambar}; }}
QPushButton#ajustes {{ color: {tenue}; }}
QPushButton#modo {{
    color: {tenue}; border: none; border-bottom: 2px solid transparent; border-radius: 0;
    padding: 3px 6px;
}}
QPushButton#modo:checked {{ color: {ambar}; border-bottom: 2px solid {ambar}; }}
QPushButton#traducir {{
    background: {ambar}; color: {fondo}; border-color: {ambar}; font-weight: 600; padding: 3px 12px;
}}
QPushButton#traducir:hover {{ background: #f5b863; color: {fondo}; }}
QPushButton#traducir:disabled {{ background: transparent; color: #8f8672; border-color: #3a352c; }}
QPushButton#traducir[leyendo="true"]:disabled {{ color: {ambar}; border-color: {ambar}; }}
QLabel#aviso {{ color: #e0795a; padding-left: 4px; }}
QLabel#aviso[tono="anuncio"] {{ color: {ambar}; }}
"""
