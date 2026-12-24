"""Pestaña Traducción del menú: motor, caché, ajustes de Ollama y una prueba rápida.

Consultar a Ollama y traducir pueden tardar segundos (hasta tiempo_espera_s),
así que corren en hilos de Python (daemon) y avisan con señales de Qt, que
llegan al hilo principal. No se usa un QThread: al cerrar el panel habría que
esperarlo (o el proceso cae si se destruye en marcha), y un daemon no demora
el cierre. Las señales salen de objetos propios (TrabajadorPrueba,
ConsultaOllama), que siguen vivos aunque la pestaña se cierre antes.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from traductor.configuracion import LIMITES_OLLAMA, Configuracion, ConfigOllama, ConfigPerfil, Valor
from traductor.traduccion import ErrorTraduccion, Traductor, crear_traductor, crear_traductor_ollama
from traductor.traduccion.ollama import TraductorOllama, comando_para_instalar
from traductor.traduccion.respaldo import nombre_legible
from traductor.ui.menu.controles import (
    DesplazableVertical,
    cambiar_tono,
    conectar_control,
    crear_spinbox,
    crear_spinbox_decimal,
    mostrar_valor,
)
from traductor.ui.menu.escritor import EscritorConfig
from traductor.ui.menu.glosario import PanelGlosario

MOTORES = [
    ("argos", "Argos · rápido, sin GPU"),
    ("ollama", "Ollama · mejor calidad, con respaldo a Argos"),
]
AYUDA_HISTORIAL = (
    "Guarda en tu PC el texto de los diálogos y su traducción, separados por perfil. "
    "Lo ves, lo exportas y lo borras en la página web."
)
TEXTO_CONSULTANDO = "Consultando…"
TEXTO_TRADUCIENDO = "Traduciendo…"


@dataclass(frozen=True)
class EstadoOllama:
    modelos: tuple[str, ...]
    """Modelos descargados; vacío si Ollama no respondió."""
    texto: str
    tono: str


def consultar_ollama(traductor: TraductorOllama) -> EstadoOllama:
    """Si Ollama responde, qué modelos tiene y si el elegido está en memoria."""
    try:
        modelos = tuple(traductor.listar_modelos())
        if not traductor.modelo_instalado(modelos):
            texto = f"Falta el modelo. Instálalo con: {comando_para_instalar(traductor.modelo)}"
            return EstadoOllama(modelos, texto, "aviso")
        cargado = traductor.modelo_cargado()
    except ErrorTraduccion as error:
        return EstadoOllama((), str(error), "error")  # ya dice "Ollama no responde en …"
    if cargado:
        return EstadoOllama(modelos, "Listo, con el modelo cargado", "ok")
    return EstadoOllama(modelos, "Listo. El modelo se carga con la primera línea", "")


class ConsultaOllama(QObject):
    listo = Signal(object)
    """El EstadoOllama de la consulta."""

    def __init__(self, crear_ollama: Callable[[ConfigOllama], TraductorOllama]) -> None:
        super().__init__()
        self._crear_ollama = crear_ollama

    def ejecutar(self, config: ConfigOllama) -> None:
        """Para correr en otro hilo: siempre avisa con listo."""
        try:
            estado = consultar_ollama(self._crear_ollama(config))
        except Exception as error:  # noqa: BLE001
            # Sin aviso la pestaña quedaría "consultando…" para siempre.
            estado = EstadoOllama((), f"No se pudo consultar a Ollama: {error}", "error")
        self.listo.emit(estado)


class TrabajadorPrueba(QObject):
    listo = Signal(str, float, str)
    """Traducción, milisegundos y motor que tradujo."""
    fallo = Signal(str)

    def __init__(self, fabrica_traductor: Callable[[Configuracion], Traductor] = crear_traductor) -> None:
        super().__init__()
        self._fabrica_traductor = fabrica_traductor

    def traducir(self, config: Configuracion, texto: str) -> tuple[str, float, str]:
        """Traduce con un traductor nuevo y sin caché, así el tiempo es el real."""
        sin_cache = replace(config, traduccion=replace(config.traduccion, cache=False))
        traductor = self._fabrica_traductor(sin_cache)
        inicio = time.perf_counter()
        traduccion = asyncio.run(traductor.traducir(texto))
        ms = (time.perf_counter() - inicio) * 1000
        motor = nombre_legible(traductor.nombre)  # con respaldo, "Argos (respaldo)"
        motivo = getattr(traductor, "motivo", None)  # TraductorConRespaldo: por qué falló Ollama
        if motivo:
            motor = f"{motor} · {motivo}"
        return traduccion, ms, motor

    def ejecutar(self, config: Configuracion, texto: str) -> None:
        """Para correr en otro hilo: avisa con listo o fallo."""
        try:
            traduccion, ms, motor = self.traducir(config, texto)
        except ErrorTraduccion as error:
            self.fallo.emit(str(error))
        except Exception as error:  # noqa: BLE001
            self.fallo.emit(f"Error inesperado: {error}")
        else:
            self.listo.emit(traduccion, ms, motor)


class PestanaTraduccion(QWidget):
    def __init__(
        self,
        escritor: EscritorConfig,
        trabajador: TrabajadorPrueba,
        crear_ollama: Callable[[ConfigOllama], TraductorOllama] = crear_traductor_ollama,
    ) -> None:
        super().__init__()
        self._escritor = escritor
        self._trabajador = trabajador
        self._config: Configuracion | None = None
        self._cargando = False
        self._controles: dict[tuple[str, str], QWidget] = {}
        # Estado de Ollama: una consulta a la vez; las pedidas mientras tanto se juntan en una.
        self._consulta = ConsultaOllama(crear_ollama)
        self._consulta.listo.connect(self._al_recibir_estado)
        self._consultando = False
        self._consulta_pendiente = False
        trabajador.listo.connect(self._al_traducir)
        trabajador.fallo.connect(self._al_fallar_prueba)

        contenido = QWidget()
        diseno = QVBoxLayout(contenido)
        diseno.addWidget(self._crear_grupo_motor())
        diseno.addWidget(self._crear_grupo_ollama())
        self.glosario = PanelGlosario()
        diseno.addWidget(self.glosario)
        diseno.addWidget(self._crear_grupo_prueba())
        diseno.addStretch()
        exterior = QVBoxLayout(self)
        exterior.setContentsMargins(0, 0, 0, 0)
        exterior.addWidget(DesplazableVertical(contenido))

    # ---- Construcción ----

    def _crear_grupo_motor(self) -> QGroupBox:
        grupo = QGroupBox("Quién traduce")
        cuadricula = QGridLayout(grupo)
        cuadricula.setColumnStretch(1, 1)
        motor = QComboBox()
        for valor, texto in MOTORES:
            motor.addItem(texto, valor)
        cache = QCheckBox("Guardar las traducciones en caché")
        cache.setToolTip("Así la misma línea no se traduce dos veces, aunque cierres el traductor")
        self._agregar(cuadricula, 0, "Motor", "traduccion", "motor", motor)
        self._agregar(cuadricula, 1, None, "traduccion", "cache", cache)
        historial = QCheckBox("Guardar el historial de diálogos")
        self._agregar(cuadricula, 2, None, "traduccion", "guardar_historial", historial)
        ayuda = QLabel(AYUDA_HISTORIAL)
        ayuda.setObjectName("ayuda")
        ayuda.setWordWrap(True)
        cuadricula.addWidget(ayuda, 3, 0, 1, 4)
        motor.currentIndexChanged.connect(self._al_cambiar_motor)
        return grupo

    def _crear_grupo_ollama(self) -> QGroupBox:
        self.grupo_ollama = QGroupBox("Ollama (modelo local)")
        cuadricula = QGridLayout(self.grupo_ollama)
        cuadricula.setColumnStretch(1, 1)
        cuadricula.setColumnStretch(3, 1)
        cuadricula.setHorizontalSpacing(10)

        modelo = QComboBox()
        modelo.setToolTip("Modelos descargados en Ollama (ollama pull <modelo>)")
        self.boton_actualizar = QPushButton("Actualizar")
        self.boton_actualizar.setToolTip("Vuelve a consultar a Ollama")
        self.boton_actualizar.clicked.connect(self.actualizar_estado)
        self.estado_ollama = QLabel()
        self.estado_ollama.setObjectName("estado_ollama")
        self.estado_ollama.setWordWrap(True)
        variante = QLineEdit()
        variante.setToolTip("Variante del español que se pide al modelo")
        contexto = crear_spinbox(*LIMITES_OLLAMA["contexto"], sufijo=" líneas")
        contexto.setToolTip("Cuántos diálogos anteriores (original y traducción) recibe el modelo como contexto")
        temperatura = crear_spinbox_decimal(*LIMITES_OLLAMA["temperatura"], paso=0.1)
        temperatura.setToolTip("0 = traducciones más fieles y estables; valores altos = más variadas")
        espera = crear_spinbox_decimal(*LIMITES_OLLAMA["tiempo_espera_s"], paso=1, decimales=0, sufijo=" s")
        espera.setToolTip("Si Ollama tarda más que esto, esa línea la traduce Argos")
        reintento = crear_spinbox_decimal(*LIMITES_OLLAMA["reintento_s"], paso=5, decimales=0, sufijo=" s")
        reintento.setToolTip("Después de una falla, traduce solo Argos durante este tiempo y luego vuelve a probar Ollama")

        cuadricula.addWidget(QLabel("Modelo"), 0, 0)
        cuadricula.addWidget(modelo, 0, 1, 1, 2)
        cuadricula.addWidget(self.boton_actualizar, 0, 3, Qt.AlignmentFlag.AlignLeft)
        self._registrar("ollama", "modelo", modelo)
        modelo.currentIndexChanged.connect(self._al_cambiar_modelo)
        cuadricula.addWidget(QLabel("Estado"), 1, 0)
        cuadricula.addWidget(self.estado_ollama, 1, 1, 1, 3)
        self._agregar(cuadricula, 2, "Variante", "ollama", "variante", variante)
        cuadricula.addWidget(QLabel("Contexto"), 3, 0)
        cuadricula.addWidget(contexto, 3, 1)
        cuadricula.addWidget(QLabel("Creatividad"), 3, 2)
        cuadricula.addWidget(temperatura, 3, 3)
        cuadricula.addWidget(QLabel("Pasar a Argos tras"), 4, 0)
        cuadricula.addWidget(espera, 4, 1)
        cuadricula.addWidget(QLabel("Volver a Ollama tras"), 4, 2)
        cuadricula.addWidget(reintento, 4, 3)
        self._registrar("ollama", "contexto", contexto)
        self._registrar("ollama", "temperatura", temperatura)
        self._registrar("ollama", "tiempo_espera_s", espera)
        self._registrar("ollama", "reintento_s", reintento)
        return self.grupo_ollama

    def _crear_grupo_prueba(self) -> QGroupBox:
        grupo = QGroupBox("Prueba rápida")
        diseno = QVBoxLayout(grupo)
        self.texto_prueba = QLineEdit()
        self.texto_prueba.setPlaceholderText("Escribe una frase en inglés")
        self.texto_prueba.returnPressed.connect(self.traducir_prueba)
        self.boton_probar = QPushButton("Probar")
        self.boton_probar.setToolTip("Traduce sin caché y con los valores de arriba, aunque no estén guardados")
        self.boton_probar.clicked.connect(self.traducir_prueba)
        fila = QHBoxLayout()
        fila.addWidget(self.texto_prueba, 1)
        fila.addWidget(self.boton_probar)
        self.resultado_prueba = QLabel()
        self.resultado_prueba.setObjectName("resultado_prueba")
        self.resultado_prueba.setTextFormat(Qt.TextFormat.PlainText)  # puede traer "<" del modelo
        self.resultado_prueba.setWordWrap(True)
        self.resultado_prueba.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.detalle_prueba = QLabel()
        self.detalle_prueba.setObjectName("detalle_prueba")
        self.detalle_prueba.setWordWrap(True)
        diseno.addLayout(fila)
        diseno.addWidget(self.resultado_prueba)
        diseno.addWidget(self.detalle_prueba)
        return grupo

    def _agregar(
        self, cuadricula: QGridLayout, fila: int, etiqueta: str | None, seccion: str, clave: str, control: QWidget
    ) -> None:
        """Una fila de ancho completo: etiqueta y control (o solo el control)."""
        if etiqueta is None:
            cuadricula.addWidget(control, fila, 0, 1, 4)
        else:
            cuadricula.addWidget(QLabel(etiqueta), fila, 0)
            cuadricula.addWidget(control, fila, 1, 1, 3)
        self._registrar(seccion, clave, control)

    def _registrar(self, seccion: str, clave: str, control: QWidget) -> None:
        """Publica el control como self.<clave> y lo une a su clave de config.toml."""
        setattr(self, clave, control)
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
            self._mostrar_ollama()
            self.glosario.mostrar(config.perfil.ruta_glosario)
        finally:
            self._cargando = False

    def usar_perfil(self, perfil: ConfigPerfil) -> None:
        """El perfil activo cambió sin recargar la pestaña (se creó, renombró o borró)."""
        if self._config is not None and perfil != self._config.perfil:
            self._config = replace(self._config, perfil=perfil)
            self.glosario.mostrar(perfil.ruta_glosario)

    def _cambiar(self, seccion: str, clave: str, valor: Valor) -> None:
        if self._cargando or self._config is None:
            return
        actual = getattr(self._config, seccion)
        if isinstance(valor, str) and not valor:
            # Un texto vacío no es válido en config.toml: vuelve el anterior.
            mostrar_valor(self._controles[(seccion, clave)], getattr(actual, clave))
            return
        if getattr(actual, clave) == valor:
            return
        self._config = replace(self._config, **{seccion: replace(actual, **{clave: valor})})
        self._escritor.cambiar(seccion, clave, valor)

    def _al_cambiar_motor(self, _indice: int) -> None:
        self._mostrar_ollama()

    def _al_cambiar_modelo(self, _indice: int) -> None:
        if not self._cargando:
            self.actualizar_estado()  # ¿el modelo nuevo está en memoria?

    def _mostrar_ollama(self) -> None:
        # Con Argos no se muestra: en gris no se leía y no sirve para nada.
        con_ollama = self.motor.currentData() == "ollama"
        self.grupo_ollama.setVisible(con_ollama)
        self.glosario.setVisible(con_ollama)  # Argos no puede usarlo

    # ---- Estado de Ollama ----

    def actualizar_estado(self) -> None:
        """Consulta a Ollama en otro hilo; el resultado llega a la etiqueta de estado."""
        if self._config is None:
            return
        if self._consultando:
            self._consulta_pendiente = True
            return
        self._consultando = True
        self.estado_ollama.setText(TEXTO_CONSULTANDO)
        cambiar_tono(self.estado_ollama, "")
        threading.Thread(
            target=self._consulta.ejecutar, args=(self._config.ollama,), daemon=True
        ).start()

    def _al_recibir_estado(self, estado: EstadoOllama) -> None:
        self._consultando = False
        if self._config is not None:
            actual = self._config.ollama.modelo
            self._cargando = True  # llenar la lista no es un cambio del usuario
            try:
                self.modelo.clear()
                for nombre in sorted(set(estado.modelos) | {actual}):
                    falta = bool(estado.modelos) and nombre not in estado.modelos
                    self.modelo.addItem(f"{nombre} (no descargado)" if falta else nombre, nombre)
                self.modelo.setCurrentIndex(self.modelo.findData(actual))
            finally:
                self._cargando = False
        self.estado_ollama.setText(estado.texto)
        cambiar_tono(self.estado_ollama, estado.tono)
        if self._consulta_pendiente:
            self._consulta_pendiente = False
            self.actualizar_estado()

    def showEvent(self, evento) -> None:  # noqa: N802 (nombre de Qt)
        super().showEvent(evento)
        self.actualizar_estado()

    # ---- Prueba rápida ----

    def traducir_prueba(self) -> None:
        texto = self.texto_prueba.text().strip()
        if not texto or self._config is None or not self.boton_probar.isEnabled():
            return
        self.boton_probar.setEnabled(False)
        self._mostrar_prueba(TEXTO_TRADUCIENDO, "", "vacio")
        threading.Thread(
            target=self._trabajador.ejecutar, args=(self._config, texto), daemon=True
        ).start()

    def _al_traducir(self, traduccion: str, ms: float, motor: str) -> None:
        self.boton_probar.setEnabled(True)
        self._mostrar_prueba(traduccion, f"{motor} · {ms:.0f} ms", "")

    def _al_fallar_prueba(self, motivo: str) -> None:
        self.boton_probar.setEnabled(True)
        self._mostrar_prueba(motivo, "", "error")

    def _mostrar_prueba(self, texto: str, detalle: str, tono: str) -> None:
        self.resultado_prueba.setText(texto)
        cambiar_tono(self.resultado_prueba, tono)
        self.detalle_prueba.setText(detalle)
