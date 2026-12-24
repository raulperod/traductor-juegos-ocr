"""Barra de perfiles del menú: elegir, crear, renombrar y borrar el perfil del juego.

Solo pide: el panel (traductor/ui/panel.py) hace el trabajo con los archivos,
informa los errores en la barra de estado y vuelve a llamar a mostrar(). Los
diálogos se excluyen de la captura, como toda ventana que puede quedar sobre el
juego (en modo automático, el OCR los leería).
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QWidget,
)

from traductor.configuracion import NOMBRE_SIN_PERFIL
from traductor.ui.overlay import excluir_de_captura

SIN_PERFIL = NOMBRE_SIN_PERFIL
ETIQUETA_NOMBRE = "Nombre del juego:"


def pedir_nombre_con_dialogo(padre: QWidget, titulo: str, inicial: str) -> str | None:
    """Pide un nombre; None si se cancela."""
    dialogo = QInputDialog(padre)
    dialogo.setWindowTitle(titulo)
    dialogo.setLabelText(ETIQUETA_NOMBRE)
    dialogo.setTextEchoMode(QLineEdit.EchoMode.Normal)
    dialogo.setTextValue(inicial)
    excluir_de_captura(dialogo)
    if dialogo.exec() != QInputDialog.DialogCode.Accepted:
        return None
    return dialogo.textValue()


def confirmar_con_dialogo(padre: QWidget, nombre: str) -> bool:
    dialogo = QMessageBox(
        QMessageBox.Icon.Question,
        "Borrar perfil",
        f"¿Borrar el perfil «{nombre}»? También se borra su glosario. Los ajustes actuales no cambian.",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        padre,
    )
    dialogo.setDefaultButton(QMessageBox.StandardButton.No)
    excluir_de_captura(dialogo)
    return dialogo.exec() == QMessageBox.StandardButton.Yes


class BarraPerfiles(QWidget):
    cambio_pedido = Signal(object)
    """El perfil elegido en la lista (str), o None para "sin perfil"."""
    nuevo_pedido = Signal(str)
    renombrar_pedido = Signal(str, str)
    """Nombre actual y nombre nuevo."""
    borrar_pedido = Signal(str)

    def __init__(
        self,
        pedir_nombre: Callable[[QWidget, str, str], str | None] = pedir_nombre_con_dialogo,
        confirmar_borrado: Callable[[QWidget, str], bool] = confirmar_con_dialogo,
    ) -> None:
        super().__init__()
        self._pedir_nombre = pedir_nombre
        self._confirmar_borrado = confirmar_borrado

        self.lista = QComboBox()
        self.lista.setToolTip("Los ajustes se guardan solos en el perfil elegido")
        self.lista.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.boton_nuevo = QPushButton("Nuevo…")
        self.boton_nuevo.setToolTip("Guarda los ajustes actuales como un perfil nuevo")
        self.boton_renombrar = QPushButton("Renombrar…")
        self.boton_borrar = QPushButton("Borrar")
        self.boton_borrar.setObjectName("peligro")  # sin el peso de "Nuevo…"

        diseno = QHBoxLayout(self)
        diseno.setContentsMargins(0, 0, 0, 0)
        diseno.addWidget(QLabel("Perfil"))
        diseno.addWidget(self.lista, 1)
        diseno.addWidget(self.boton_nuevo)
        diseno.addWidget(self.boton_renombrar)
        diseno.addWidget(self.boton_borrar)

        self.lista.currentIndexChanged.connect(lambda _indice: self.cambio_pedido.emit(self.lista.currentData()))
        # Cada paso de la rueda sería un cambio de perfil completo (también de modelo en el
        # servidor): con la lista cerrada, la rueda no hace nada.
        self.lista.installEventFilter(self)
        self.boton_nuevo.clicked.connect(self._nuevo)
        self.boton_renombrar.clicked.connect(self._renombrar)
        self.boton_borrar.clicked.connect(self._borrar)
        self.mostrar([], None)

    def mostrar(self, perfiles: list[str], activo: str | None) -> None:
        """Muestra la lista y el activo sin emitir cambio_pedido."""
        self.lista.blockSignals(True)
        try:
            self.lista.clear()
            self.lista.addItem(SIN_PERFIL, None)
            for nombre in perfiles:
                self.lista.addItem(nombre, nombre)
            indice = self.lista.findData(activo) if activo is not None else 0
            self.lista.setCurrentIndex(max(indice, 0))
        finally:
            self.lista.blockSignals(False)
        hay_perfil = self.lista.currentData() is not None
        self.boton_renombrar.setEnabled(hay_perfil)
        self.boton_borrar.setEnabled(hay_perfil)

    def eventFilter(self, objeto: QObject, evento: QEvent) -> bool:  # noqa: N802 (nombre de Qt)
        if objeto is self.lista and evento.type() == QEvent.Type.Wheel and not self.lista.view().isVisible():
            return True
        return super().eventFilter(objeto, evento)

    def _nuevo(self) -> None:
        nombre = self._pedir_nombre(self, "Nuevo perfil", "")
        if nombre is not None:
            self.nuevo_pedido.emit(nombre)

    def _renombrar(self) -> None:
        actual = self.lista.currentData()
        if actual is None:
            return
        nombre = self._pedir_nombre(self, "Renombrar perfil", actual)
        if nombre is not None:
            self.renombrar_pedido.emit(actual, nombre)

    def _borrar(self) -> None:
        actual = self.lista.currentData()
        if actual is not None and self._confirmar_borrado(self, actual):
            self.borrar_pedido.emit(actual)
