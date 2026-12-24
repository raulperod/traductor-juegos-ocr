"""Controles compartidos por las pestañas del menú."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QLineEdit,
    QScrollArea,
    QSlider,
    QSpinBox,
    QWidget,
)

from traductor.configuracion import Valor


class _EscDescarta:
    """Esc deja el número como estaba si se escribió a medias; si no, sigue a la ventana (que
    se cierra). Sin esto, cerrar la ventana confirmaba lo que hubiera en el campo."""

    def keyPressEvent(self, evento) -> None:  # noqa: N802 (nombre de Qt)
        guardado = self.prefix() + self.textFromValue(self.value()) + self.suffix()
        if evento.key() == Qt.Key.Key_Escape and self.text() != guardado:
            self.setValue(self.value())
            return
        super().keyPressEvent(evento)


class _Spinbox(_EscDescarta, QSpinBox):
    pass


class _SpinboxDecimal(_EscDescarta, QDoubleSpinBox):
    pass


def crear_spinbox(minimo: int, maximo: int, sufijo: str = "") -> QSpinBox:
    """Spinbox que solo avisa el valor al confirmar (Enter o al salir), no a cada tecla."""
    spinbox = _Spinbox()
    spinbox.setRange(minimo, maximo)
    spinbox.setSuffix(sufijo)
    spinbox.setKeyboardTracking(False)  # escribir "3000" no debe guardar "3" por el camino
    return spinbox


def crear_spinbox_decimal(
    minimo: float, maximo: float, paso: float, decimales: int = 2, sufijo: str = ""
) -> QDoubleSpinBox:
    """Como crear_spinbox, para valores con decimales."""
    spinbox = _SpinboxDecimal()
    spinbox.setDecimals(decimales)
    spinbox.setRange(minimo, maximo)
    spinbox.setSingleStep(paso)
    spinbox.setSuffix(sufijo)
    spinbox.setKeyboardTracking(False)
    return spinbox


class DesplazableVertical(QScrollArea):
    """Se desplaza solo en vertical; a lo ancho, la ventana se agranda hasta que el
    contenido entre (con pantallas bajas, como 4K al 300 %, sobra ancho y falta alto)."""

    def __init__(self, contenido: QWidget) -> None:
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWidget(contenido)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (nombre de Qt)
        ancho = self.widget().minimumSizeHint().width() + self.verticalScrollBar().sizeHint().width()
        return QSize(ancho, super().minimumSizeHint().height())


def crear_deslizador(minimo: int, maximo: int) -> QSlider:
    deslizador = QSlider(Qt.Orientation.Horizontal)
    deslizador.setRange(minimo, maximo)
    return deslizador


def conectar_control(control: QWidget, avisar: Callable[[Valor], None]) -> None:
    """Llama a avisar(valor) cada vez que el control cambia, con el valor como va en
    config.toml (decimales redondeados, el dato del combo, el texto sin espacios)."""
    if isinstance(control, QDoubleSpinBox):
        control.valueChanged.connect(lambda valor: avisar(round(valor, control.decimals())))
    elif isinstance(control, QSpinBox):
        control.valueChanged.connect(avisar)
    elif isinstance(control, QCheckBox):
        control.toggled.connect(avisar)
    elif isinstance(control, QComboBox):
        control.currentIndexChanged.connect(lambda _indice: avisar(control.currentData()))
    elif isinstance(control, QLineEdit):
        control.editingFinished.connect(lambda: avisar(control.text().strip()))
    else:
        raise TypeError(f"Control no compatible: {type(control).__name__}")


def mostrar_valor(control: QWidget, valor: Valor) -> None:
    """Muestra el valor en el control; un combo agrega el valor si no lo tiene."""
    if isinstance(control, (QSpinBox, QDoubleSpinBox)):
        control.setValue(valor)
    elif isinstance(control, QCheckBox):
        control.setChecked(bool(valor))
    elif isinstance(control, QComboBox):
        if control.findData(valor) < 0:
            control.addItem(str(valor), valor)
        control.setCurrentIndex(control.findData(valor))
    elif isinstance(control, QLineEdit):
        control.setText(str(valor))
    else:
        raise TypeError(f"Control no compatible: {type(control).__name__}")


def cambiar_tono(etiqueta: QWidget, tono: str) -> None:
    """Cambia la propiedad "tono" que usa la hoja de estilos y repinta."""
    etiqueta.setProperty("tono", tono)
    etiqueta.style().unpolish(etiqueta)
    etiqueta.style().polish(etiqueta)
