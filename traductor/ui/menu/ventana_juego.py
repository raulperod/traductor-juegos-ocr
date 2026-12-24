"""Grupo de la pestaña Juego que asocia el perfil activo a la ventana de su juego.

Guarda en el acto en perfiles/ventanas.json; el cambio de perfil lo hace el panel.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from PySide6.QtWidgets import (
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from traductor.asociaciones import Ventana, asociar, leer_asociaciones, quitar, ventana_de
from traductor.configuracion import ErrorConfiguracion
from traductor.ui.menu.controles import cambiar_tono
from traductor.ui.overlay import excluir_de_captura
from traductor.ui.ventanas import clase_estable, ventanas_abiertas

SIN_PERFIL = "Elige o crea un perfil arriba para asociarlo a un juego."
SIN_ASOCIAR = "Con el juego abierto, asócialo a este perfil. Al pasar a su ventana, el perfil se carga solo."
ASOCIADO = "Se carga cuando el título de la ventana contiene este texto. Puedes acortarlo si el título cambia."


def elegir_con_dialogo(padre: QWidget, ventanas: list[Ventana]) -> Ventana | None:
    """Pide una ventana de la lista; None si se cancela."""
    titulos = [ventana.titulo for ventana in ventanas]
    textos = [
        f"{v.titulo} ({v.clase})" if titulos.count(v.titulo) > 1 else v.titulo for v in ventanas
    ]
    dialogo = QInputDialog(padre)
    dialogo.setWindowTitle("Asociar a un juego")
    dialogo.setLabelText("Ventana del juego:" if ventanas else "No hay ventanas abiertas. Abre el juego y vuelve.")
    dialogo.setComboBoxItems(textos)
    excluir_de_captura(dialogo)
    if dialogo.exec() != QInputDialog.DialogCode.Accepted or dialogo.textValue() not in textos:
        return None
    return ventanas[textos.index(dialogo.textValue())]


class PanelVentanaJuego(QGroupBox):
    def __init__(
        self,
        elegir: Callable[[QWidget, list[Ventana]], Ventana | None] = elegir_con_dialogo,
        listar: Callable[[], list[Ventana]] = ventanas_abiertas,
    ) -> None:
        super().__init__("Cargar este perfil con su juego")
        self._elegir = elegir
        self._listar = listar
        self._carpeta: Path | None = None
        self._perfil: str | None = None
        self._ventana: Ventana | None = None
        self.titulo = QLineEdit()
        self.titulo.setAccessibleName("Título de la ventana del juego")
        self.titulo.editingFinished.connect(self._al_editar)
        self.boton_asociar = QPushButton("Asociar a un juego…")
        self.boton_asociar.clicked.connect(self._asociar)
        self.boton_quitar = QPushButton("Quitar")
        self.boton_quitar.clicked.connect(lambda: self._guardar(None))
        self.ayuda = QLabel()
        self.ayuda.setObjectName("calibrar")  # mismo estilo: texto chico con tono
        self.ayuda.setWordWrap(True)
        fila = QHBoxLayout()
        fila.addWidget(self.titulo, 1)
        fila.addWidget(self.boton_asociar)
        fila.addWidget(self.boton_quitar)
        fila.addStretch()
        diseno = QVBoxLayout(self)
        diseno.addLayout(fila)
        diseno.addWidget(self.ayuda)
        self._pintar()

    def mostrar(self, carpeta: Path, perfil: str | None) -> None:
        """La asociación guardada de ese perfil (None = sin perfil)."""
        self._carpeta, self._perfil, self._ventana = carpeta, perfil, None
        error = ""
        if perfil is not None:
            try:
                self._ventana = ventana_de(leer_asociaciones(carpeta), perfil)
            except ErrorConfiguracion as falla:
                error = str(falla)
        self._pintar(error)

    def _asociar(self) -> None:
        elegida = self._elegir(self, self._listar())
        if elegida is not None:
            self._guardar(replace(elegida, clase=clase_estable(elegida.clase)))

    def _al_editar(self) -> None:
        texto = self.titulo.text().strip()
        if self._ventana is None or texto == self._ventana.titulo:
            return
        if texto:
            self._guardar(replace(self._ventana, titulo=texto))
        else:
            self._pintar()  # vacío serviría para cualquier ventana: vuelve el anterior

    def _guardar(self, ventana: Ventana | None) -> None:
        if self._carpeta is None or self._perfil is None:
            return
        try:
            if ventana is None:
                quitar(self._carpeta, self._perfil)
            else:
                asociar(self._carpeta, self._perfil, ventana)
        except ErrorConfiguracion as error:
            self._pintar(str(error))
            return
        self._ventana = ventana
        self._pintar()

    def _pintar(self, error: str = "") -> None:
        asociada = self._ventana is not None
        self.titulo.setText(self._ventana.titulo if asociada else "")
        self.titulo.setCursorPosition(0)
        self.titulo.setVisible(asociada)
        self.boton_quitar.setVisible(asociada)
        self.boton_asociar.setText("Cambiar…" if asociada else "Asociar a un juego…")
        self.boton_asociar.setEnabled(self._perfil is not None)
        ayuda = SIN_PERFIL if self._perfil is None else ASOCIADO if asociada else SIN_ASOCIAR
        self.ayuda.setText(error or ayuda)
        cambiar_tono(self.ayuda, "error" if error else "")
