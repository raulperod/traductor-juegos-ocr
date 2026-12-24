"""Ventana de ajustes: pestañas que escriben config.toml y una barra de estado.

La barra dice si el último cambio se guardó y si el servidor ya lo aplicó
(comparando el hash escrito con el config_aplicada que informa el servidor).
"""

from __future__ import annotations

import re
from dataclasses import asdict
from pathlib import Path
from typing import Protocol

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from traductor.configuracion import Configuracion, ErrorConfiguracion, cargar_configuracion
from traductor.ui.menu.controles import cambiar_tono
from traductor.ui.menu.escritor import EscritorConfig
from traductor.ui.menu.perfiles import BarraPerfiles
from traductor.ui.overlay import crear_icono, excluir_de_captura

TEXTO_GUARDANDO = "Guardando…"
TEXTO_ESPERANDO = "Guardado. Esperando al servidor…"
TEXTO_APLICADO = "✓ Aplicado"
TEXTO_SIN_CONEXION = "Se guardó en config.toml (el servidor no está conectado)"
TITULO = "Traductor · Ajustes"
MODOS_LEGIBLES = {"automatico": "Automático", "manual": "Manual"}
# A qué pestaña lleva un error: la sección que nombra ("Reduce [preprocesado].escala")
# y, si no nombra ninguna, lo que menciona (la primera que coincide). Las secciones
# que el menú no edita ([ocr], [argos], [servidor], [perfil]) no llevan a ninguna.
PESTANA_DE_SECCION = {
    "captura": "Pantalla",
    "zona_nombre": "Pantalla",
    "zona_opciones": "Pantalla",
    "overlay": "Pantalla",
    "control": "Juego",
    "preprocesado": "Lectura",
    "bucle": "Lectura",
    "traduccion": "Traducción",
    "ollama": "Traducción",
}
PALABRAS_DE_PESTANA = (
    ("Pantalla", ("monitor", "región", "overlay", "zona")),
    ("Juego", ("atajo", "barrita")),
    ("Traducción", ("ollama", "argos", "modelo", "caché")),
    ("Lectura", ("ocr", "preprocesado")),
)
SIN_PESTANA = ("idioma",)
"""El idioma del OCR se instala en Windows ("Idioma y región" no es la región de captura)."""
# Una ruta llega hasta los dos puntos que la siguen; no se mira ("...\TRADUCTOR\config.toml"
# no habla de la traducción).
_RUTA = re.compile(r"[A-Za-z]:\\[^:\n]*")
_SECCION = re.compile(r"\[(\w+)\]")
# Secciones que edita el menú; "Deshacer cambios" solo toca estas.
SECCIONES_EDITABLES = (
    "captura", "zona_nombre", "zona_opciones", "overlay", "ocr", "preprocesado", "bucle",
    "traduccion", "ollama", "control",
)

ESTILO = """
QWidget { background: #0e0d0b; color: #f1e8d4; font-family: "Bahnschrift", "Segoe UI";
          font-size: 10pt; }
QTabWidget::pane { border: 1px solid #2a261f; border-radius: 6px; top: -1px; }
QTabBar::tab { background: transparent; color: #b3a88f; padding: 8px 16px;
               border-bottom: 2px solid transparent; }
QTabBar::tab:selected { color: #f0a43a; border-bottom: 2px solid #f0a43a; }
QGroupBox { border: 1px solid #2a261f; border-radius: 6px; margin-top: 14px; padding: 10px; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; color: #b3a88f;
                   letter-spacing: 1px; }
QSpinBox, QDoubleSpinBox, QComboBox, QLineEdit { background: #1a1712; border: 1px solid #3a342a;
          border-radius: 4px; padding: 3px 6px; selection-background-color: #f0a43a;
          selection-color: #0e0d0b; }
QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QLineEdit:focus { border-color: #f0a43a; }
QComboBox QAbstractItemView { background: #1a1712; border: 1px solid #3a342a;
          selection-background-color: #3a2a12; }
QPushButton { background: #1a1712; border: 1px solid #3a342a; border-radius: 4px;
              padding: 6px 12px; }
QPushButton:hover { border-color: #f0a43a; color: #f0a43a; }
QTableWidget { background: #1a1712; border: 1px solid #2a261f; border-radius: 4px;
               gridline-color: #2a261f; selection-background-color: #3a2a12;
               selection-color: #f1e8d4; }
QTableWidget QLineEdit { border: 1px solid #f0a43a; border-radius: 0; padding: 0 2px; }
QHeaderView::section { background: #14120e; color: #b3a88f; border: none; padding: 4px 6px; }
QSlider::groove:horizontal { height: 4px; background: #3a342a; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #f0a43a; border-radius: 2px; }
QSlider::handle:horizontal { background: #f1e8d4; width: 14px; margin: -6px 0; border-radius: 7px; }
QCheckBox::indicator { width: 16px; height: 16px; border: 1px solid #3a342a; border-radius: 3px;
                       background: #1a1712; }
QCheckBox::indicator:checked { background: #f0a43a; border-color: #f0a43a; }
QLabel#estado { color: #b3a88f; padding: 4px 2px; }
QLabel#estado[tono="ok"] { color: #9cc46f; }
QLabel#estado[tono="error"] { color: #e4694c; }
QLabel#estado[tono="aviso"] { color: #f0a43a; }
QLabel#imagen { background: #1a1712; border: 1px solid #2a261f; border-radius: 4px;
                color: #6f6656; }
QPlainTextEdit#texto_ocr { background: #1a1712; border: 1px solid #2a261f; border-radius: 4px;
                           font-family: "Cascadia Mono", "Consolas"; font-size: 9pt; }
QPlainTextEdit#texto_ocr[tono="error"] { color: #e4694c; }
QPlainTextEdit#texto_ocr[tono="vacio"] { color: #6f6656; }
QLabel#calibrar { color: #b3a88f; font-size: 9pt; }
QLabel#calibrar[tono="ok"] { color: #9cc46f; }
QLabel#calibrar[tono="aviso"] { color: #f0a43a; }
QLabel#calibrar[tono="error"] { color: #e4694c; }
QLabel#medidas { color: #b3a88f; font-size: 9pt; }
QLabel#estado_ollama[tono="ok"] { color: #9cc46f; }
QLabel#estado_ollama[tono="aviso"] { color: #f0a43a; }
QLabel#estado_ollama[tono="error"] { color: #e4694c; }
QLabel#resultado_prueba { font-size: 11pt; }
QLabel#resultado_prueba[tono="error"] { color: #e4694c; }
QLabel#resultado_prueba[tono="vacio"] { color: #6f6656; }
QLabel#detalle_prueba { color: #b3a88f; font-size: 9pt; }
QLabel#ayuda { color: #b3a88f; font-size: 9pt; }
QToolButton#plegable { background: transparent; border: none; color: #b3a88f; padding: 6px 2px; }
QToolButton#plegable:hover { color: #f0a43a; }
QPushButton#peligro { background: transparent; border-color: transparent; color: #e4694c; }
QPushButton#peligro:hover { border-color: #e4694c; color: #e4694c; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle { background: #3a342a; border-radius: 3px; }
QScrollBar::handle:vertical { min-height: 28px; }
QScrollBar::handle:horizontal { min-width: 28px; }
QScrollBar::handle:hover { background: #5a5143; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QWidget:disabled { color: #5e574a; }
QPushButton#peligro:disabled { color: #5e574a; }
"""


def pestana_del_error(error: str) -> str | None:
    """Nombre de la pestaña donde se arregla el error, o None si no es ninguna."""
    texto = _RUTA.sub("", error).casefold()
    seccion = _SECCION.search(texto)
    if seccion is not None:
        return PESTANA_DE_SECCION.get(seccion.group(1))
    if any(palabra in texto for palabra in SIN_PESTANA):
        return None
    return next(
        (pestana for pestana, palabras in PALABRAS_DE_PESTANA if any(p in texto for p in palabras)),
        None,
    )


class PestanaMenu(Protocol):
    def cargar(self, config: Configuracion) -> None:
        """Muestra la configuración en los controles sin escribir nada."""
        ...


class VentanaAjustes(QWidget):
    def __init__(
        self,
        escritor: EscritorConfig,
        config: Configuracion,
        pestanas: list[tuple[str, PestanaMenu]],
    ) -> None:
        super().__init__()
        self.setWindowTitle(TITULO)
        self.setWindowIcon(crear_icono())
        # Encima del juego mientras se ajusta; se cierra o se minimiza como cualquier ventana.
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
        self.setStyleSheet(ESTILO)
        self.resize(560, 620)

        self._escritor = escritor
        self._pestanas = [pestana for _, pestana in pestanas]
        self._config = config
        self._config_al_abrir = config
        self._excluida = False
        # Datos de la barra de estado.
        self._conectado: bool | None = None
        self._estado_servidor: dict = {}
        self._ultimo_hash: str | None = None
        self._guardando = False
        self._fallo: str | None = None
        self._error_local: str | None = None
        self._aviso_atajo: str | None = None
        self._aviso_perfil: str | None = None
        self._perfil_activo: str | None = None

        # Arriba de las pestañas: el perfil del juego se ve y se cambia desde cualquiera.
        self.barra_perfiles = BarraPerfiles()
        pestanas_qt = QTabWidget()
        for nombre, pestana in pestanas:
            pestanas_qt.addTab(pestana, nombre)
        self._pestanas_qt = pestanas_qt
        self._nombres = [nombre for nombre, _ in pestanas]
        self._pestana_del_error: str | None = None
        pestanas_qt.currentChanged.connect(lambda _indice: self._pintar_estado())
        self._etiqueta_estado = QLabel()
        self._etiqueta_estado.setObjectName("estado")
        self._etiqueta_estado.setWordWrap(True)
        self.boton_restaurar = QPushButton("Deshacer cambios")
        self.boton_restaurar.setToolTip("Vuelve a los valores que había al abrir esta ventana")
        self.boton_restaurar.clicked.connect(self.restaurar_al_abrir)
        # Un error lleva a la pestaña donde se arregla.
        self.boton_ir = QPushButton()
        self.boton_ir.clicked.connect(self._ir_a_la_pestana_del_error)
        self.boton_ir.hide()
        barra = QHBoxLayout()
        barra.addWidget(self._etiqueta_estado, 1)
        barra.addWidget(self.boton_ir)
        barra.addWidget(self.boton_restaurar)
        diseno = QVBoxLayout(self)
        diseno.addWidget(self.barra_perfiles)
        diseno.addWidget(pestanas_qt, 1)
        diseno.addLayout(barra)

        escritor.guardando.connect(self._al_guardar)
        escritor.guardado.connect(self._al_guardado)
        escritor.fallo.connect(self._al_fallar)
        self.cargar(config)
        self._pintar_estado()

    # ---- Configuración ----

    def cargar(self, config: Configuracion) -> None:
        self._config = config
        for pestana in self._pestanas:
            pestana.cargar(config)

    def cambio_externo(self, config: Configuracion, hash_: str | None) -> None:
        """config.toml cambió (lo vio la vigilancia): recarga los controles salvo que el
        cambio sea propio o haya cambios del usuario sin escribir, para no pisarlos."""
        propio = self._escritor.es_propio(hash_)
        if not propio:
            # El servidor ya no va a informar el hash que escribió el menú: no hay qué esperar.
            self._ultimo_hash = None
            self._pintar_estado()
        if propio or self._escritor.hay_pendientes:
            self._config = config
            return
        self.cargar(config)

    def mostrar_perfiles(self, perfiles: list[str], activo: str | None) -> None:
        """La lista de perfiles y el activo, también en el título de la ventana."""
        self.barra_perfiles.mostrar(perfiles, activo)
        self.setWindowTitle(f"{TITULO} — {activo}" if activo else TITULO)
        self._perfil_activo = activo
        self._pintar_estado()

    def cambiar_de_perfil(self, config: Configuracion) -> None:
        """Se eligió otro perfil: todas las pestañas muestran sus valores y "Deshacer
        cambios" vuelve a ellos (si no, metería los del perfil anterior en el nuevo)."""
        self.cargar(config)
        self._config_al_abrir = config

    def restaurar_al_abrir(self) -> None:
        self._escritor.descartar_pendientes()
        # Se compara con el archivo tal como está ahora: self._config puede no reflejar
        # todavía los cambios propios (llegan por la vigilancia, hasta 0.5 s después).
        try:
            en_archivo: Configuracion | None = cargar_configuracion(self._escritor.ruta)
        except ErrorConfiguracion:
            en_archivo = None  # ilegible: se escriben todos los valores de entonces
        for seccion in SECCIONES_EDITABLES:
            al_abrir = asdict(getattr(self._config_al_abrir, seccion))
            actual = asdict(getattr(en_archivo, seccion)) if en_archivo else {}
            for clave, valor in al_abrir.items():
                # Las rutas no se tocan: en el archivo son relativas y aquí absolutas.
                if not isinstance(valor, Path) and actual.get(clave) != valor:
                    self._escritor.cambiar(seccion, clave, valor)
        self._escritor.escribir_ya()
        self.cargar(self._config_al_abrir)

    def abrir(self) -> None:
        """Muestra la ventana al frente. Si estaba cerrada, lo que hay ahora pasa a ser
        "lo de al abrir"; minimizarla o que el panel la oculte un momento (Acomodar,
        Elegir sobre captura) no cuenta como abrirla."""
        if not self.isVisible():
            self._config_al_abrir = self._config
            self.show()
        elif self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()

    def keyPressEvent(self, evento) -> None:  # noqa: N802 (nombre de Qt)
        if evento.key() == Qt.Key.Key_Escape:
            self.close()  # se oculta: el ▼ de la bandeja o de la barrita la vuelve a abrir
            return
        super().keyPressEvent(evento)

    def showEvent(self, evento) -> None:  # noqa: N802 (nombre de Qt)
        if not self._excluida:
            # Puede quedar encima de la región: el OCR no debe leer la ventana.
            self._excluida = excluir_de_captura(self)
        super().showEvent(evento)

    # ---- Barra de estado ----

    def mostrar_estado_servidor(self, estado: dict) -> None:
        self._estado_servidor = estado
        self._pintar_estado()

    def cambiar_conexion(self, conectado: bool) -> None:
        self._conectado = conectado
        self._pintar_estado()

    def mostrar_error_local(self, mensaje: str | None) -> None:
        """Un error que detectó el panel mismo (no el servidor); None lo retira."""
        self._error_local = mensaje
        self._pintar_estado()

    def mostrar_aviso_atajo(self, mensaje: str | None) -> None:
        """El atajo no se pudo registrar o no es válido; None lo retira."""
        self._aviso_atajo = mensaje
        self._pintar_estado()

    def mostrar_aviso_perfil(self, mensaje: str | None) -> None:
        """Una operación de perfil que no se pudo hacer. Queda hasta la siguiente que salga
        bien (None): la vigilancia no lo retira, así no se pierde en menos de un segundo."""
        self._aviso_perfil = mensaje
        self._pintar_estado()

    def texto_estado(self) -> str:
        return self._etiqueta_estado.text()

    def _al_guardar(self) -> None:
        self._guardando = True
        self._fallo = None
        self._pintar_estado()

    def _al_guardado(self, hash_: str) -> None:
        self._guardando = False
        self._ultimo_hash = hash_
        self._pintar_estado()

    def _al_fallar(self, motivo: str) -> None:
        self._guardando = False
        self._fallo = motivo
        self._pintar_estado()

    def _ir_a_la_pestana_del_error(self) -> None:
        if self._pestana_del_error in self._nombres:
            self._pestanas_qt.setCurrentIndex(self._nombres.index(self._pestana_del_error))

    def _marcar_pestana(self, error: str | None) -> None:
        """⚠ en la pestaña donde se arregla el error y un botón para ir a ella."""
        destino = pestana_del_error(error) if error else None
        if destino not in self._nombres:
            destino = None
        self._pestana_del_error = destino
        for indice, nombre in enumerate(self._nombres):
            self._pestanas_qt.setTabText(indice, f"⚠ {nombre}" if nombre == destino else nombre)
        actual = self._nombres[self._pestanas_qt.currentIndex()] if self._nombres else None
        self.boton_ir.setText(f"Ir a {destino}" if destino else "")
        self.boton_ir.setVisible(destino is not None and destino != actual)

    def _resumen(self) -> list[str]:
        """En estado normal: conexión, perfil y modo ("Conectado · Witcher 3 · Manual")."""
        partes = []
        if self._conectado is None:
            partes.append("Conectando…")
        elif self._conectado:
            partes.append("Conectado")
        if self._perfil_activo:
            partes.append(self._perfil_activo)
        modo = MODOS_LEGIBLES.get(self._estado_servidor.get("modo"))
        if self._conectado and modo:
            partes.append(modo)
        return partes

    def _pintar_estado(self) -> None:
        error_servidor = self._estado_servidor.get("config_error")
        # Por ejemplo, "La captura se detuvo: …": aplicado o no, el traductor no anda.
        error_captura = self._estado_servidor.get("error")
        aviso = self._estado_servidor.get("config_aviso") or self._estado_servidor.get("ocr_aviso")
        error = None
        if self._fallo:
            texto, tono = f"No se pudo guardar: {self._fallo}", "error"
            # Lo que el fallo impidió (p. ej., cambiar de perfil) también tiene que verse.
            otro = self._error_local or self._aviso_perfil or self._aviso_atajo
            if otro:
                texto += f" · ⚠ {otro}"
            error = texto
        elif self._guardando:
            texto, tono = TEXTO_GUARDANDO, ""
        elif self._error_local or self._aviso_perfil or self._aviso_atajo:
            error = self._error_local or self._aviso_perfil or self._aviso_atajo
            texto, tono = f"⚠ {error}", "error"
        elif self._conectado is False:
            texto, tono = TEXTO_SIN_CONEXION, "aviso"
        elif error_servidor:
            error = error_servidor
            texto, tono = f"⚠ {error_servidor}", "error"
        elif error_captura:
            error = error_captura
            texto, tono = f"⚠ {error_captura}", "error"
        else:
            partes, tono = [], ""
            if self._ultimo_hash is not None:
                aplicado = self._estado_servidor.get("config_aplicada") == self._ultimo_hash
                partes.append(TEXTO_APLICADO if aplicado else TEXTO_ESPERANDO)
                tono = "ok" if aplicado else ""
            partes.extend(self._resumen())
            if aviso:
                partes.append(aviso)
                tono = "aviso"
            texto = " · ".join(partes)
        self._marcar_pestana(error)
        self._etiqueta_estado.setText(texto)
        cambiar_tono(self._etiqueta_estado, tono)
