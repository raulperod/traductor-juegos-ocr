"""Glosario de la pestaña Traducción: una tabla que se guarda al completar cada fila."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from traductor.configuracion import ErrorConfiguracion
from traductor.traduccion.glosario import guardar_glosario, leer_glosario
from traductor.ui.menu.controles import cambiar_tono

AYUDA = (
    "Nombres y términos que siempre se traducen igual. Para dejar uno en inglés, escríbelo "
    "igual en las dos columnas."
)
ALTO_TABLA = 150


class PanelGlosario(QGroupBox):
    def __init__(self) -> None:
        super().__init__("Glosario del juego")
        self._ruta: Path | None = None
        self._guardados: dict[str, str] = {}
        self._cargando = False
        self.tabla = QTableWidget(0, 2)
        self.tabla.setHorizontalHeaderLabels(["En inglés", "En español"])
        self.tabla.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tabla.verticalHeader().hide()
        self.tabla.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tabla.setFixedHeight(ALTO_TABLA)
        self.tabla.cellChanged.connect(self._al_cambiar)
        self.boton_agregar = QPushButton("Agregar")
        self.boton_agregar.clicked.connect(self._agregar_fila_vacia)
        self.boton_quitar = QPushButton("Quitar")
        self.boton_quitar.setToolTip("Quita los términos seleccionados")
        self.boton_quitar.clicked.connect(self._quitar)
        self.aviso = QLabel(AYUDA)
        self.aviso.setObjectName("calibrar")  # mismo estilo: texto chico con tono
        self.aviso.setTextFormat(Qt.TextFormat.PlainText)
        self.aviso.setWordWrap(True)
        botones = QHBoxLayout()
        botones.addWidget(self.boton_agregar)
        botones.addWidget(self.boton_quitar)
        botones.addStretch()
        diseno = QVBoxLayout(self)
        diseno.addWidget(self.aviso)
        diseno.addWidget(self.tabla)
        diseno.addLayout(botones)

    def mostrar(self, ruta: Path) -> None:
        """Muestra el glosario de esa ruta. Si es el que ya está a la vista, se conserva
        la fila que se esté escribiendo."""
        if ruta == self._ruta and self._hay_incompletas():
            return
        self._ruta = ruta
        try:
            terminos, error = leer_glosario(ruta), ""
        except ErrorConfiguracion as falla:
            terminos, error = {}, str(falla)
        self._guardados = terminos
        # Un archivo ilegible no se edita: guardar lo pisaría.
        for control in (self.tabla, self.boton_agregar, self.boton_quitar):
            control.setEnabled(not error)
        self._cargando = True
        try:
            self.tabla.setRowCount(0)
            for termino, valor in terminos.items():
                self._insertar(termino, valor)
        finally:
            self._cargando = False
        self._decir(error or AYUDA, "error" if error else "")

    def terminos(self) -> dict[str, str]:
        """Las filas completas."""
        return {termino: valor for termino, valor in self._filas() if termino and valor}

    def agregar(self, termino: str, valor: str) -> None:
        self._cargando = True
        try:
            self._insertar(termino, valor)
        finally:
            self._cargando = False
        self._guardar()

    def _agregar_fila_vacia(self) -> None:
        self._cargando = True
        try:
            fila = self._insertar("", "")
        finally:
            self._cargando = False
        self.tabla.setCurrentCell(fila, 0)
        self.tabla.editItem(self.tabla.item(fila, 0))

    def _insertar(self, termino: str, valor: str) -> int:
        fila = self.tabla.rowCount()
        self.tabla.insertRow(fila)
        self.tabla.setItem(fila, 0, QTableWidgetItem(termino))
        self.tabla.setItem(fila, 1, QTableWidgetItem(valor))
        return fila

    def _quitar(self) -> None:
        filas = {indice.row() for indice in self.tabla.selectedIndexes()}
        for fila in sorted(filas, reverse=True):
            self.tabla.removeRow(fila)
        if filas:
            self._guardar()

    def _al_cambiar(self, _fila: int, _columna: int) -> None:
        if not self._cargando:
            self._guardar()

    def _filas(self) -> list[tuple[str, str]]:
        return [
            tuple(" ".join(self.tabla.item(fila, columna).text().split()) for columna in (0, 1))
            for fila in range(self.tabla.rowCount())
        ]

    def _hay_incompletas(self) -> bool:
        return any(bool(termino) != bool(valor) for termino, valor in self._filas())

    def _guardar(self) -> None:
        if self._ruta is None:
            return
        completos = [termino for termino, valor in self._filas() if termino and valor]
        terminos = self.terminos()
        try:
            if terminos != self._guardados:
                guardar_glosario(self._ruta, terminos)
                self._guardados = terminos
        except ErrorConfiguracion as error:
            self._decir(str(error), "error")
            return
        repetidos = {termino for termino in completos if completos.count(termino) > 1}
        if repetidos:
            self._decir(f"Término repetido: {', '.join(sorted(repetidos))}. Vale el último.", "aviso")
        elif self._hay_incompletas():
            self._decir("Falta una de las dos columnas: esa fila todavía no se usa.", "aviso")
        else:
            self._decir(AYUDA)

    def _decir(self, texto: str, tono: str = "") -> None:
        self.aviso.setText(texto)
        cambiar_tono(self.aviso, tono)
