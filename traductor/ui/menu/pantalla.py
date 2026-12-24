"""Pestaña Pantalla del menú: monitor, región de captura y overlay."""

from __future__ import annotations

from dataclasses import asdict, replace

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from traductor.captura import Monitor, listar_monitores
from traductor.configuracion import LIMITES_OVERLAY, ConfigCaptura, Configuracion, Valor
from traductor.ui.menu.controles import crear_deslizador, crear_spinbox
from traductor.ui.menu.escritor import EscritorConfig
from traductor.ui.modelo_overlay import ALTO_MINIMO_SELECCION, ANCHO_MINIMO_SELECCION

POSICIONES = [
    ("sobre_region", "Sobre la región (tapa el texto del juego)"),
    ("encima_de_region", "Encima de la región"),
    ("debajo_de_region", "Debajo de la región"),
    ("personalizada", "Personalizada (se fija con Acomodar)"),
]


ZONAS = {
    "zona_nombre": ("Nombre de quien habla", "Sale arriba de la traducción y ayuda a elegir «cansado» o «cansada»."),
    "zona_opciones": ("Opciones de respuesta", "Marca el espacio completo, con lugar para la lista más larga."),
}


class PestanaPantalla(QWidget):
    vista_previa = Signal(object)
    """La Configuracion con el cambio aplicado, en el acto (antes de escribir)."""
    acomodar_pedido = Signal()
    elegir_sobre_captura_pedido = Signal()
    marcar_zona_pedido = Signal(str)
    """La sección de config.toml de la zona ("zona_nombre" o "zona_opciones")."""

    def __init__(self, escritor: EscritorConfig, monitores: list[Monitor] | None = None) -> None:
        super().__init__()
        self._escritor = escritor
        self._monitores = monitores if monitores is not None else listar_monitores()
        self._config: Configuracion | None = None
        self._cargando = False

        diseno = QVBoxLayout(self)
        diseno.addWidget(self._crear_grupo_region())
        diseno.addWidget(self._crear_grupo_zonas())
        diseno.addWidget(self._crear_grupo_overlay())
        diseno.addStretch()

    # ---- Construcción ----

    def _crear_grupo_region(self) -> QGroupBox:
        grupo = QGroupBox("Qué parte de la pantalla se lee")
        formulario = QFormLayout(grupo)

        self.monitor = QComboBox()
        self._llenar_monitores(self._monitores[0].numero if self._monitores else 1)
        self.monitor.currentIndexChanged.connect(self._al_cambiar_monitor)
        formulario.addRow("Monitor", self.monitor)

        self.region_izquierda = crear_spinbox(0, 20_000, " px")
        self.region_arriba = crear_spinbox(0, 20_000, " px")
        self.region_ancho = crear_spinbox(ANCHO_MINIMO_SELECCION, 20_000, " px")
        self.region_alto = crear_spinbox(ALTO_MINIMO_SELECCION, 20_000, " px")
        for clave, spinbox in self._spinboxes_region().items():
            spinbox.valueChanged.connect(lambda valor, clave=clave: self._cambiar("captura", clave, valor))
        posicion = QHBoxLayout()
        for etiqueta, spinbox in (("x", self.region_izquierda), ("y", self.region_arriba)):
            posicion.addWidget(QLabel(etiqueta))
            posicion.addWidget(spinbox)
        tamano = QHBoxLayout()
        for etiqueta, spinbox in (("ancho", self.region_ancho), ("alto", self.region_alto)):
            tamano.addWidget(QLabel(etiqueta))
            tamano.addWidget(spinbox)
        formulario.addRow("Posición", posicion)
        formulario.addRow("Tamaño", tamano)

        self.boton_acomodar = QPushButton("Acomodar en pantalla")
        self.boton_acomodar.setToolTip("Arrastra la región y el overlay sobre el juego")
        self.boton_acomodar.clicked.connect(self.acomodar_pedido)
        self.boton_elegir = QPushButton("Elegir sobre captura")
        self.boton_elegir.setToolTip("Congela la pantalla y marca la caja de diálogo con el mouse")
        self.boton_elegir.clicked.connect(self.elegir_sobre_captura_pedido)
        botones = QHBoxLayout()
        botones.addWidget(self.boton_acomodar)
        botones.addWidget(self.boton_elegir)
        formulario.addRow(botones)
        return grupo

    def _crear_grupo_zonas(self) -> QGroupBox:
        grupo = QGroupBox("Zonas opcionales")
        cuadricula = QGridLayout(grupo)
        cuadricula.setColumnStretch(1, 1)
        self.estado_zona: dict[str, QLabel] = {}
        self.marcar_zona: dict[str, QPushButton] = {}
        self.quitar_zona: dict[str, QPushButton] = {}
        for fila, (zona, (titulo, ayuda)) in enumerate(ZONAS.items()):
            self.estado_zona[zona] = QLabel()
            self.marcar_zona[zona] = QPushButton("Marcar…")
            self.marcar_zona[zona].setAccessibleName(f"Marcar: {titulo}")
            self.marcar_zona[zona].setToolTip(ayuda)
            self.marcar_zona[zona].clicked.connect(lambda _=False, z=zona: self.marcar_zona_pedido.emit(z))
            self.quitar_zona[zona] = QPushButton("Quitar")
            self.quitar_zona[zona].setAccessibleName(f"Quitar: {titulo}")
            self.quitar_zona[zona].clicked.connect(lambda _=False, z=zona: self._quitar_zona(z))
            cuadricula.addWidget(QLabel(titulo), fila, 0)
            cuadricula.addWidget(self.estado_zona[zona], fila, 1)
            cuadricula.addWidget(self.marcar_zona[zona], fila, 2)
            cuadricula.addWidget(self.quitar_zona[zona], fila, 3)
        return grupo

    def _quitar_zona(self, zona: str) -> None:
        self._cambiar(zona, "activa", False)
        self._mostrar_zonas()

    def _mostrar_zonas(self) -> None:
        for zona in ZONAS:
            config = getattr(self._config, zona)
            self.estado_zona[zona].setText(f"{config.ancho} × {config.alto} px" if config.activa else "Sin marcar")
            self.quitar_zona[zona].setEnabled(config.activa)

    def _crear_grupo_overlay(self) -> QGroupBox:
        grupo = QGroupBox("La traducción sobre el juego")
        formulario = QFormLayout(grupo)

        self.overlay_posicion = QComboBox()
        for valor, texto in POSICIONES:
            self.overlay_posicion.addItem(texto, valor)
        self.overlay_posicion.currentIndexChanged.connect(self._al_cambiar_posicion)
        formulario.addRow("Ubicación", self.overlay_posicion)

        self.overlay_alto = crear_spinbox(*LIMITES_OVERLAY["alto"], " px")
        self.overlay_alto.setToolTip("Solo cuenta si la ubicación es Encima, Debajo o Personalizada")
        self.overlay_alto.valueChanged.connect(lambda valor: self._cambiar("overlay", "alto", valor))
        formulario.addRow("Alto", self.overlay_alto)

        self.overlay_letra = crear_deslizador(10, 200)
        self._valor_letra = QLabel()
        self.overlay_letra.valueChanged.connect(self._al_cambiar_letra)
        formulario.addRow("Tamaño de letra", self._fila(self.overlay_letra, self._valor_letra))

        self.overlay_opacidad = crear_deslizador(0, 100)
        self._valor_opacidad = QLabel()
        self.overlay_opacidad.valueChanged.connect(self._al_cambiar_opacidad)
        formulario.addRow("Opacidad del fondo", self._fila(self.overlay_opacidad, self._valor_opacidad))

        self.overlay_original = QCheckBox("Mostrar también el texto en inglés")
        self.overlay_original.toggled.connect(
            lambda valor: self._cambiar("overlay", "mostrar_original", valor)
        )
        formulario.addRow(self.overlay_original)
        return grupo

    @staticmethod
    def _fila(control: QWidget, valor: QLabel) -> QHBoxLayout:
        fila = QHBoxLayout()
        fila.addWidget(control, 1)
        valor.setMinimumWidth(48)
        fila.addWidget(valor)
        return fila

    def _spinboxes_region(self) -> dict[str, QSpinBox]:
        return {
            "izquierda": self.region_izquierda,
            "arriba": self.region_arriba,
            "ancho": self.region_ancho,
            "alto": self.region_alto,
        }

    # ---- Carga y cambios ----

    def cargar(self, config: Configuracion) -> None:
        """Muestra la configuración sin escribir nada."""
        self._cargando = True
        try:
            self._config = config
            self._llenar_monitores(config.captura.monitor)
            self._mostrar_region(config.captura)
            self._mostrar_zonas()

            overlay = config.overlay
            self.overlay_posicion.setCurrentIndex(max(self.overlay_posicion.findData(overlay.posicion), 0))
            self.overlay_alto.setValue(overlay.alto)
            self.overlay_letra.setValue(overlay.tamano_letra)
            self.overlay_opacidad.setValue(round(overlay.opacidad_fondo * 100))
            self.overlay_original.setChecked(overlay.mostrar_original)
            self._pintar_valores()
            self._habilitar_alto()
        finally:
            self._cargando = False

    def usar_monitores(self, monitores: list[Monitor]) -> None:
        """Se conectó o se quitó un monitor: rehace la lista sin cambiar el elegido."""
        if not monitores:
            return  # todas las pantallas apagadas por un momento
        self._monitores = monitores
        self._cargando = True
        try:
            self._llenar_monitores(self.monitor.currentData())
            if self._config is not None:
                self._mostrar_region(self._config.captura)
        finally:
            self._cargando = False

    def _llenar_monitores(self, elegido: int) -> None:
        """Los monitores conectados y, si config.toml pide uno que no está, también ese
        ("2 · no conectado"): el combo no debe mostrar otro como si fuera el elegido, y
        elegir uno real tiene que ser un cambio."""
        self.monitor.clear()
        for monitor in self._monitores:
            self.monitor.addItem(f"{monitor.numero} · {monitor.ancho}×{monitor.alto}", monitor.numero)
        if self.monitor.findData(elegido) < 0:
            self.monitor.addItem(f"{elegido} · no conectado", elegido)
            # Se ve como el elegido, pero no se puede volver a elegir: no hay región que
            # calcular para un monitor que no está.
            self.monitor.model().item(self.monitor.count() - 1).setEnabled(False)
        self.monitor.setCurrentIndex(self.monitor.findData(elegido))

    def _mostrar_region(self, captura: ConfigCaptura) -> None:
        monitor = self._monitor_actual()
        # Primero límites amplios, para que ningún valor se recorte por el orden de carga.
        self.region_izquierda.setMaximum(monitor.ancho - ANCHO_MINIMO_SELECCION)
        self.region_arriba.setMaximum(monitor.alto - ALTO_MINIMO_SELECCION)
        self.region_ancho.setMaximum(monitor.ancho)
        self.region_alto.setMaximum(monitor.alto)
        for clave, spinbox in self._spinboxes_region().items():
            spinbox.setValue(getattr(captura, clave))
        self._actualizar_limites()

    def _cambiar(self, seccion: str, clave: str, valor: Valor) -> None:
        if self._cargando:
            return
        self._cambiar_varios(seccion, {clave: valor})

    def _cambiar_varios(self, seccion: str, valores: dict[str, Valor]) -> None:
        """Escribe los valores que cambiaron y emite una sola vista previa."""
        if self._config is None:
            return
        actual = getattr(self._config, seccion)
        distintos = {clave: valor for clave, valor in valores.items() if getattr(actual, clave) != valor}
        if not distintos:
            return
        self._config = replace(self._config, **{seccion: replace(actual, **distintos)})
        for clave, valor in distintos.items():
            self._escritor.cambiar(seccion, clave, valor)
        if seccion == "captura":
            self._actualizar_limites()
        self.vista_previa.emit(self._config)

    def _al_cambiar_monitor(self, _indice: int) -> None:
        if self._cargando or self._config is None:
            return
        if self.monitor.currentData() not in {monitor.numero for monitor in self._monitores}:
            return  # el "no conectado": _monitor_actual() daría otro y se escribiría ese
        monitor = self._monitor_actual()
        actual = self._config.captura
        # La región tiene que entrar en el monitor nuevo; se calcula entera antes de
        # mostrarla, así no se escriben ni se previsualizan valores intermedios.
        ancho = min(actual.ancho, monitor.ancho)
        alto = min(actual.alto, monitor.alto)
        region = ConfigCaptura(
            monitor=monitor.numero,
            izquierda=min(actual.izquierda, monitor.ancho - ancho),
            arriba=min(actual.arriba, monitor.alto - alto),
            ancho=ancho,
            alto=alto,
        )
        self._cargando = True
        try:
            self._mostrar_region(region)
        finally:
            self._cargando = False
        # Una zona que no cabe en el monitor nuevo haría fallar toda la captura.
        for zona in ZONAS:
            config = getattr(self._config, zona)
            if config.izquierda + config.ancho > monitor.ancho or config.arriba + config.alto > monitor.alto:
                self._cambiar_varios(zona, {"activa": False})
        self._mostrar_zonas()
        self._cambiar_varios("captura", asdict(region))

    def _al_cambiar_posicion(self, _indice: int) -> None:
        self._habilitar_alto()
        self._cambiar("overlay", "posicion", self.overlay_posicion.currentData())

    def _habilitar_alto(self) -> None:
        # Con "sobre la región" el overlay toma el alto de la región; el campo no aplica.
        self.overlay_alto.setEnabled(self.overlay_posicion.currentData() != "sobre_region")

    def _al_cambiar_letra(self, valor: int) -> None:
        self._pintar_valores()
        self._cambiar("overlay", "tamano_letra", valor)

    def _al_cambiar_opacidad(self, valor: int) -> None:
        self._pintar_valores()
        self._cambiar("overlay", "opacidad_fondo", round(valor / 100, 2))

    def _pintar_valores(self) -> None:
        self._valor_letra.setText(f"{self.overlay_letra.value()} px")
        self._valor_opacidad.setText(f"{self.overlay_opacidad.value()} %")

    def _actualizar_limites(self) -> None:
        """La región no puede salirse del monitor: cada valor limita a su pareja."""
        monitor = self._monitor_actual()
        for spinbox, maximo in (
            (self.region_izquierda, monitor.ancho - self.region_ancho.value()),
            (self.region_ancho, monitor.ancho - self.region_izquierda.value()),
            (self.region_arriba, monitor.alto - self.region_alto.value()),
            (self.region_alto, monitor.alto - self.region_arriba.value()),
        ):
            # Un máximo por debajo del mínimo también bajaría el mínimo (y daría negativos).
            spinbox.setMaximum(max(spinbox.minimum(), maximo))

    def _monitor_actual(self) -> Monitor:
        numero = self.monitor.currentData()
        return next((m for m in self._monitores if m.numero == numero), self._monitores[0])
