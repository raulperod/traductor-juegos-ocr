"""Pestaña Juego del menú: lo que se toca jugando ([control] y si se ve el overlay).

Modo automático o manual, el atajo que pide la traducción en manual, y qué se
muestra sobre el juego (la barrita y el overlay). La calibración del OCR vive en
la pestaña Lectura; la región y el aspecto del overlay, en Pantalla.
"""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from traductor.configuracion import Configuracion, ErrorConfiguracion, Valor, leer_atajo
from traductor.ui.menu.controles import conectar_control, mostrar_valor
from traductor.ui.menu.escritor import EscritorConfig
from traductor.ui.menu.ventana_juego import PanelVentanaJuego

MODOS = [("automatico", "Automático"), ("manual", "Manual")]
AYUDA_MODO = {
    "automatico": "Traduce cada diálogo nuevo apenas aparece.",
    "manual": (
        "No captura nada hasta que presionas «Traducir» en la barrita o el atajo, "
        "así el juego corre más ligero."
    ),
}
AYUDA_ATAJO = "Haz clic en el campo y presiona la tecla. En modo manual, esa tecla ya no le llega al juego."

AYUDA_ATAJO_ZONA = (
    "Congela la pantalla para marcar una carta, una misión o un objeto y traducirlo. Funciona en "
    "los dos modos; mientras tenga tecla, ningún otro programa la recibe."
)

_MODIFICADORES_QT = (
    ("Ctrl", Qt.KeyboardModifier.ControlModifier),
    ("Alt", Qt.KeyboardModifier.AltModifier),
    ("Shift", Qt.KeyboardModifier.ShiftModifier),
    ("Win", Qt.KeyboardModifier.MetaModifier),
)


def tecla_de_virtual(virtual: int) -> str | None:
    """La tecla de atajo (F1-F24, A-Z, 0-9) de un código virtual de Windows, o None."""
    if 0x70 <= virtual <= 0x87:
        return f"F{virtual - 0x6F}"
    if 0x41 <= virtual <= 0x5A or 0x30 <= virtual <= 0x39:
        return chr(virtual)
    return None


class CampoAtajo(QKeySequenceEdit):
    """Campo del atajo que recuerda la tecla física (código virtual de Windows), no el
    símbolo que escribe: para Qt, Ctrl+Shift+5 en un teclado español es "Ctrl+Shift+%"."""

    def __init__(self) -> None:
        super().__init__()
        self.setMaximumSequenceLength(1)
        self._pulsado: str | None = None

    def keyPressEvent(self, evento) -> None:  # noqa: N802 (nombre de Qt)
        if evento.key() == Qt.Key.Key_Escape:
            self.clearFocus()  # sale del campo sin grabar "Esc"
            return
        tecla = tecla_de_virtual(evento.nativeVirtualKey())
        if tecla is not None:
            modificadores = [nombre for nombre, bandera in _MODIFICADORES_QT if evento.modifiers() & bandera]
            self._pulsado = "+".join((*modificadores, tecla))
        # Con una sola combinación, Qt termina la edición acá mismo (editingFinished).
        super().keyPressEvent(evento)

    def texto(self) -> str:
        """Lo último pulsado o, si no se pulsó nada (se fijó desde el código, o solo se
        entró y salió del campo), el texto de la secuencia."""
        texto, self._pulsado = self._pulsado, None
        return texto or texto_de_secuencia(self.keySequence())


def texto_de_secuencia(secuencia: QKeySequence) -> str:
    """El atajo como lo escribe config.toml ("Ctrl+Shift+T"); Qt llama "Meta" a Win."""
    texto = secuencia.toString(QKeySequence.SequenceFormat.PortableText)
    return "+".join("Win" if parte == "Meta" else parte for parte in texto.split("+"))


def secuencia_de_texto(atajo: str) -> QKeySequence:
    texto = "+".join("Meta" if parte == "Win" else parte for parte in atajo.split("+"))
    return QKeySequence.fromString(texto, QKeySequence.SequenceFormat.PortableText)


def _ayuda(texto: str = "") -> QLabel:
    etiqueta = QLabel(texto)
    etiqueta.setObjectName("ayuda")
    etiqueta.setWordWrap(True)
    return etiqueta


class PestanaJuego(QWidget):
    aviso_atajo = Signal(object)
    """Por qué no se aceptó el atajo tecleado (str), o None si se aceptó."""
    overlay_elegido = Signal(bool)
    """El usuario tocó la casilla del overlay (no sale al cargar la configuración)."""

    def __init__(self, escritor: EscritorConfig) -> None:
        super().__init__()
        self._escritor = escritor
        self._config: Configuracion | None = None
        self._cargando = False
        self._controles: dict[tuple[str, str], QWidget] = {}

        diseno = QVBoxLayout(self)
        diseno.addWidget(self._crear_grupo_modo())
        diseno.addWidget(self._crear_grupo_zona())
        self.ventana_juego = PanelVentanaJuego()
        diseno.addWidget(self.ventana_juego)
        diseno.addWidget(self._crear_grupo_pantalla())
        diseno.addStretch()

    # ---- Construcción ----

    def _crear_grupo_modo(self) -> QGroupBox:
        grupo = QGroupBox("Cuándo se traduce")
        formulario = QFormLayout(grupo)
        modo = QComboBox()
        for valor, texto in MODOS:
            modo.addItem(texto, valor)
        self.ayuda_modo = _ayuda()
        self.atajo = CampoAtajo()
        self.atajo.editingFinished.connect(lambda: self._al_terminar_atajo("atajo"))
        self._registrar("control", "modo", modo)
        modo.currentIndexChanged.connect(self._pintar_ayuda_modo)
        formulario.addRow("Modo", modo)
        formulario.addRow(self.ayuda_modo)
        formulario.addRow("Atajo", self.atajo)
        formulario.addRow(_ayuda(AYUDA_ATAJO))
        self._pintar_ayuda_modo()
        return grupo

    def _crear_grupo_zona(self) -> QGroupBox:
        grupo = QGroupBox("Traducir otra zona")
        formulario = QFormLayout(grupo)
        self.atajo_zona = CampoAtajo()
        self.atajo_zona.editingFinished.connect(lambda: self._al_terminar_atajo("atajo_zona"))
        self.boton_quitar_zona = QPushButton("Quitar")
        self.boton_quitar_zona.setToolTip("Deja la tecla libre para el juego")
        self.boton_quitar_zona.clicked.connect(self._quitar_atajo_zona)
        fila = QHBoxLayout()
        fila.addWidget(self.atajo_zona, 1)
        fila.addWidget(self.boton_quitar_zona)
        formulario.addRow("Atajo", fila)
        formulario.addRow(_ayuda(AYUDA_ATAJO_ZONA))
        return grupo

    def _crear_grupo_pantalla(self) -> QGroupBox:
        grupo = QGroupBox("Qué se ve sobre el juego")
        formulario = QFormLayout(grupo)
        barra = QCheckBox("Mostrar la barrita (modo y botón Traducir)")
        overlay = QCheckBox("Mostrar el overlay (la traducción encima del juego)")
        self._registrar("control", "barra", barra)
        self._registrar("overlay", "activo", overlay, atributo="overlay_activo")
        overlay.toggled.connect(lambda activo: self._cargando or self.overlay_elegido.emit(activo))
        formulario.addRow(barra)
        formulario.addRow(overlay)
        return grupo

    def _registrar(self, seccion: str, clave: str, control: QWidget, atributo: str | None = None) -> None:
        """Publica el control (self.<clave> o self.<atributo>) y lo une a su clave de config.toml."""
        setattr(self, atributo or clave, control)
        self._controles[(seccion, clave)] = control
        conectar_control(control, lambda valor: self._cambiar(seccion, clave, valor))

    # ---- Carga y cambios ----

    def cargar(self, config: Configuracion) -> None:
        """Muestra la configuración sin escribir nada."""
        self._cargando = True
        try:
            self._config = config
            for (seccion, clave), control in self._controles.items():
                mostrar_valor(control, getattr(getattr(config, seccion), clave))
            self.atajo.setKeySequence(secuencia_de_texto(config.control.atajo))
            self.atajo_zona.setKeySequence(secuencia_de_texto(config.control.atajo_zona))
            self._pintar_ayuda_modo()
        finally:
            self._cargando = False

    def mostrar_modo(self, modo: str) -> None:
        """El modo cambió fuera del menú (la barrita): lo muestra sin escribir nada."""
        if self._config is not None:
            self._config = replace(self._config, control=replace(self._config.control, modo=modo))
        self._cargando = True
        try:
            mostrar_valor(self.modo, modo)
            self._pintar_ayuda_modo()
        finally:
            self._cargando = False

    def _cambiar(self, seccion: str, clave: str, valor: Valor) -> None:
        if self._cargando or self._config is None:
            return
        actual = getattr(self._config, seccion)
        if getattr(actual, clave) == valor:
            return
        self._config = replace(self._config, **{seccion: replace(actual, **{clave: valor})})
        self._escritor.cambiar(seccion, clave, valor)

    def _pintar_ayuda_modo(self) -> None:
        self.ayuda_modo.setText(AYUDA_MODO.get(self.modo.currentData(), ""))

    def _quitar_atajo_zona(self) -> None:
        self.atajo_zona.setKeySequence(QKeySequence())
        self._cambiar("control", "atajo_zona", "")
        self.aviso_atajo.emit(None)

    def _al_terminar_atajo(self, clave: str) -> None:
        if self._cargando or self._config is None:
            return
        campo, vigente = getattr(self, clave), getattr(self._config.control, clave)
        texto = campo.texto()
        if not texto and not vigente:
            return  # se entró y se salió de un campo sin atajo
        try:
            atajo = leer_atajo(texto)
        except ErrorConfiguracion as error:
            self.aviso_atajo.emit(str(error))
            # Vuelve al vigente: lo que quedó en el campo no se escribió.
            campo.setKeySequence(secuencia_de_texto(vigente))
            return
        # Lo que grabó Qt ("Ctrl+Shift+%") pasa a mostrarse como se guarda.
        campo.setKeySequence(secuencia_de_texto(str(atajo)))
        if str(atajo) == vigente:
            return  # sin cambios (p. ej., un clic en el campo y afuera): el aviso vigente queda
        self._cambiar("control", clave, str(atajo))
        self.aviso_atajo.emit(None)
