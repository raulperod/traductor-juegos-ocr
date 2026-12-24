"""Botón "Calibrar lectura" de la pestaña Lectura: avance, resultado y propuesta.

Solo muestra; PestanaLectura le pasa el resultado y aplica el ajuste si se acepta.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from traductor.calibracion import ACUERDO_BAJO, Calibracion
from traductor.configuracion import ConfigPreprocesado
from traductor.ui.menu.controles import cambiar_tono

AYUDA = "Con un diálogo completo en pantalla, busca el ajuste que mejor lo lee."


class PanelCalibrar(QWidget):
    pedida = Signal()
    aceptada = Signal(object)
    """El ConfigPreprocesado propuesto."""

    def __init__(self) -> None:
        super().__init__()
        self._propuesto: ConfigPreprocesado | None = None
        self.boton = QPushButton("Calibrar lectura")
        self.boton.clicked.connect(self._empezar)
        self.estado = QLabel(AYUDA)
        self.estado.setObjectName("calibrar")
        self.estado.setWordWrap(True)
        # Puede traer un error o, en la propuesta, texto del OCR: nunca como HTML.
        self.estado.setTextFormat(Qt.TextFormat.PlainText)
        fila = QHBoxLayout()
        fila.addWidget(self.boton)
        fila.addWidget(self.estado, 1)

        diseno = QVBoxLayout(self)
        diseno.setContentsMargins(0, 0, 0, 0)
        diseno.addLayout(fila)
        diseno.addWidget(self._crear_propuesta())

    def _crear_propuesta(self) -> QWidget:
        self.propuesta = QWidget()
        self.propuesta.hide()
        self.texto_actual, self.texto_nuevo, self.ajuste = QLabel(), QLabel(), QLabel()
        cuadricula = QGridLayout(self.propuesta)
        cuadricula.setContentsMargins(0, 4, 0, 0)
        cuadricula.setColumnStretch(1, 1)
        filas = (
            ("Ahora lee", self.texto_actual),
            ("Leería", self.texto_nuevo),
            ("Ajuste", self.ajuste),
        )
        for numero, (titulo, etiqueta) in enumerate(filas):
            etiqueta.setTextFormat(Qt.TextFormat.PlainText)
            etiqueta.setWordWrap(True)
            cuadricula.addWidget(QLabel(titulo), numero, 0, Qt.AlignmentFlag.AlignTop)
            cuadricula.addWidget(etiqueta, numero, 1)
        self.boton_usar = QPushButton("Usar este ajuste")
        self.boton_usar.clicked.connect(self._aceptar)
        self.boton_descartar = QPushButton("Dejar como está")
        self.boton_descartar.clicked.connect(self.descartar)
        botones = QHBoxLayout()
        botones.addWidget(self.boton_usar)
        botones.addWidget(self.boton_descartar)
        botones.addStretch()
        cuadricula.addLayout(botones, len(filas), 1)
        return self.propuesta

    def _empezar(self) -> None:
        self.descartar()
        self.boton.setEnabled(False)
        self._decir("Leyendo la pantalla…")
        self.pedida.emit()

    def mostrar_avance(self, avance: float) -> None:
        self._decir(f"Probando ajustes: {avance:.0%}. Deja el diálogo en pantalla.")

    def mostrar_error(self, motivo: str) -> None:
        self.boton.setEnabled(True)
        self._decir(motivo, "error")

    def mostrar(self, resultado: Calibracion | None) -> None:
        self.boton.setEnabled(True)
        if resultado is None:
            self._decir(
                "No se leyó ningún texto. Deja un diálogo en pantalla y revisa que la región lo cubra.",
                "aviso",
            )
            return
        dudosa = resultado.acuerdo < ACUERDO_BAJO
        if not resultado.mejora:
            if dudosa:
                self._decir("Ningún ajuste leyó bien este diálogo. Prueba con otro fondo o ajusta la región.", "aviso")
            else:
                self._decir("Tu ajuste actual ya es de los que mejor leen este diálogo.", "ok")
            return
        if dudosa:
            self._decir("Ningún ajuste leyó bien de forma constante. Este es el mejor que encontré:", "aviso")
        elif resultado.texto == resultado.texto_actual:
            self._decir("Lee igual este diálogo, pero con más margen para letra pequeña:", "ok")
        else:
            self._decir("Encontré un ajuste que lee mejor:", "ok")
        self._propuesto = resultado.preprocesado
        self.texto_actual.setText(resultado.texto_actual or "(no se leyó texto)")
        self.texto_nuevo.setText(resultado.texto)
        self.ajuste.setText(describir(resultado.preprocesado))
        self.propuesta.show()

    def descartar(self) -> None:
        """Retira la propuesta, si hay una."""
        if self._propuesto is None:
            return
        self._propuesto = None
        self.propuesta.hide()
        self._decir(AYUDA)

    def _aceptar(self) -> None:
        propuesto = self._propuesto
        self.descartar()
        if propuesto is not None:
            self.aceptada.emit(propuesto)
            self._decir("Ajuste aplicado.", "ok")

    def _decir(self, texto: str, tono: str = "") -> None:
        self.estado.setText(texto)
        cambiar_tono(self.estado, tono)


def describir(config: ConfigPreprocesado) -> str:
    """El ajuste con los nombres de los controles: "Escala 0.5 × · Blanco y negro automático"."""
    partes = [f"Escala {config.escala:g} ×"]
    if config.contraste != 1.0:
        partes.append(f"Contraste {config.contraste:g}")
    if config.binarizacion == "otsu":
        partes.append("Blanco y negro automático")
    elif config.binarizacion == "umbral":
        partes.append(f"Blanco y negro con umbral {config.umbral}")
    if config.invertir:
        partes.append("Colores invertidos")
    return " · ".join(partes)
