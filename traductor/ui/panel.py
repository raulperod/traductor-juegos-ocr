"""Panel: el proceso de escritorio con el ícono de la bandeja, el menú y el overlay.

- El ícono ▼ de la bandeja abre el menú de ajustes (clic izquierdo) y tiene un
  menú contextual: Ajustes…, Mostrar/ocultar overlay (temporal) y Salir.
- Vigila config.toml (cada 0.5 s) y aplica [overlay] y [captura] al overlay en vivo.
- Recibe los diálogos del servidor por WebSocket y los muestra en el overlay.
"""

from __future__ import annotations

import signal
from pathlib import Path

from PySide6.QtCore import QDir, QLockFile, QObject, QTimer, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon, QWidget

from traductor.captura import ErrorCaptura, buscar_monitor
from traductor.configuracion import (
    Configuracion,
    ErrorConfiguracion,
    cargar_configuracion,
)
from traductor.ui.modelo_overlay import EstadoOverlay, calcular_rectangulo, url_websocket
from traductor.ui.overlay import (
    ClienteWebSocket,
    VentanaOverlay,
    crear_icono,
    excluir_de_captura,
    rectangulo_logico,
)
from traductor.vigilancia import VigilanteConfiguracion

INTERVALO_VIGILANCIA_MS = 500
NOMBRE_CANDADO = "traductor_panel.lock"


def bloquear_instancia_unica(ruta: str | None = None) -> QLockFile | None:
    """Toma el candado del panel; None si ya hay otro panel abierto.

    El candado se libera al terminar el proceso (o con unlock()); si el proceso
    murió sin liberarlo, Qt lo detecta por su PID.
    """
    candado = QLockFile(ruta or f"{QDir.tempPath()}/{NOMBRE_CANDADO}")
    # Sin caducidad por antigüedad: un panel abierto muchas horas sigue siendo el único.
    candado.setStaleLockTime(0)
    return candado if candado.tryLock(0) else None


class AppPanel(QObject):
    configuracion_cambiada = Signal(object)
    """La Configuracion nueva, ya aplicada al overlay (también si la escribió el propio menú)."""
    estado_servidor = Signal(dict)
    """Mensajes "estado" del servidor, tal cual llegan por el WebSocket."""
    conexion_servidor = Signal(bool)

    def __init__(
        self, app: QApplication, ruta_config: Path, config: Configuracion, conectar: bool = True
    ) -> None:
        super().__init__()
        self._app = app
        self.ruta_config = Path(ruta_config)
        self.config = config
        self.ventana_ajustes: QWidget | None = None
        self.ultimo_error_config: str | None = None
        self._estado = EstadoOverlay()

        self.vigilante = VigilanteConfiguracion(self.ruta_config)
        self.vigilante.revisar()  # la versión con la que se abre no cuenta como cambio

        monitor = buscar_monitor(config.captura.monitor)
        geometria, escala = rectangulo_logico(
            calcular_rectangulo(config.captura, monitor, config.overlay), monitor
        )
        self.overlay = VentanaOverlay(geometria, escala, config.overlay)
        # Excluir de la captura antes de mostrarla: el OCR nunca debe ver la traducción.
        self._overlay_excluido = excluir_de_captura(self.overlay)
        if not self._overlay_excluido:
            print(
                "Aviso: Windows no permitió excluir el overlay de la captura (requiere Windows 10 "
                '2004 o posterior). No se mostrará con posicion = "sobre_region", porque el '
                "OCR leería la traducción."
            )
        self.overlay.setVisible(self._overlay_visible(config))

        self._crear_icono()
        self._temporizador = QTimer(self)
        self._temporizador.timeout.connect(self._revisar_configuracion)
        self._temporizador.start(INTERVALO_VIGILANCIA_MS)

        self._cliente: ClienteWebSocket | None = None
        if conectar:
            self._cliente = ClienteWebSocket(url_websocket(config.servidor))
            self._cliente.mensaje.connect(self.recibir_mensaje)
            self._cliente.conexion.connect(self.cambiar_conexion)
            self._cliente.start()

    # ---- Configuración ----

    def aplicar_configuracion(self, config: Configuracion) -> None:
        """Aplica [captura] y [overlay] al overlay en vivo."""
        try:
            monitor = buscar_monitor(config.captura.monitor)
        except ErrorCaptura as error:
            self.ultimo_error_config = str(error)
            return
        self.config = config
        geometria, escala = rectangulo_logico(
            calcular_rectangulo(config.captura, monitor, config.overlay), monitor
        )
        self.overlay.aplicar(geometria, escala, config.overlay)
        self.overlay.setVisible(self._overlay_visible(config))

    def _overlay_visible(self, config: Configuracion) -> bool:
        tapa_la_region = config.overlay.posicion == "sobre_region"
        return config.overlay.activo and (self._overlay_excluido or not tapa_la_region)

    def _revisar_configuracion(self) -> None:
        resultado = self.vigilante.revisar()
        if isinstance(resultado, ErrorConfiguracion):
            self.ultimo_error_config = str(resultado)
        elif resultado is not None:
            self.ultimo_error_config = None
            self.aplicar_configuracion(resultado)
            self.configuracion_cambiada.emit(resultado)

    # ---- Servidor ----

    def recibir_mensaje(self, mensaje: dict) -> None:
        self._estado.procesar(mensaje)
        self.overlay.mostrar(self._estado.vista)
        if mensaje.get("tipo") == "estado":
            self.estado_servidor.emit(mensaje)

    def cambiar_conexion(self, conectado: bool) -> None:
        self._estado.cambiar_conexion(conectado)
        self.overlay.mostrar(self._estado.vista)
        self._actualizar_tooltip()
        self.conexion_servidor.emit(conectado)

    # ---- Bandeja ----

    def _crear_icono(self) -> None:
        self.icono = QSystemTrayIcon(crear_icono())
        self._accion_ajustes = QAction("Ajustes…")
        self._accion_ajustes.triggered.connect(self.abrir_ajustes)
        self._accion_alternar = QAction("Ocultar overlay")
        self._accion_alternar.triggered.connect(self._alternar_overlay)
        self._accion_salir = QAction("Salir")
        self._accion_salir.triggered.connect(self._app.quit)
        self._menu = QMenu()
        self._menu.addAction(self._accion_ajustes)
        self._menu.addAction(self._accion_alternar)
        self._menu.addSeparator()
        self._menu.addAction(self._accion_salir)
        self.icono.setContextMenu(self._menu)
        self.icono.activated.connect(self._al_activar_icono)
        self._actualizar_tooltip()
        self.icono.show()

    def _al_activar_icono(self, motivo: QSystemTrayIcon.ActivationReason) -> None:
        if motivo == QSystemTrayIcon.ActivationReason.Trigger:  # clic izquierdo
            self.abrir_ajustes()

    def abrir_ajustes(self) -> None:
        if self.ventana_ajustes is not None:
            self.ventana_ajustes.show()
            self.ventana_ajustes.raise_()
            self.ventana_ajustes.activateWindow()

    def _alternar_overlay(self) -> None:
        self.overlay.alternar()
        oculto = self.overlay.oculto_por_usuario
        self._accion_alternar.setText("Mostrar overlay" if oculto else "Ocultar overlay")
        self._actualizar_tooltip()

    def _actualizar_tooltip(self) -> None:
        conexion = "conectado" if self._estado.conectado else "sin conexión con el servidor"
        oculto = " · overlay oculto" if self.overlay.oculto_por_usuario else ""
        self.icono.setToolTip(f"Traductor: {conexion}{oculto}")

    def cerrar(self) -> None:
        """Detiene la conexión y la vigilancia y cierra las ventanas."""
        self._temporizador.stop()
        if self._cliente is not None:
            self._cliente.detener()
        if self.ventana_ajustes is not None:
            self.ventana_ajustes.close()
        self.overlay.close()
        self.icono.hide()


def ejecutar_panel(app: QApplication, ruta_config: Path) -> int:
    """Crea el panel y corre el bucle de Qt hasta Salir o Ctrl+C."""
    try:
        config = cargar_configuracion(ruta_config)
        panel = AppPanel(app, ruta_config, config)
    except (ErrorConfiguracion, ErrorCaptura) as error:
        print(f"Error: {error}")
        return 1

    # Qt no deja que Python procese Ctrl+C mientras corre su bucle: un temporizador
    # le devuelve el control cada tanto.
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    despertador = QTimer()
    despertador.timeout.connect(lambda: None)
    despertador.start(200)

    print(
        "Panel activo: ícono ▼ en la bandeja (clic para los ajustes; clic derecho para "
        "ocultar el overlay o salir). Ctrl+C también lo cierra."
    )
    try:
        return app.exec()
    finally:
        panel.cerrar()
