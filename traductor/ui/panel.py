"""Panel: el proceso de escritorio con el ícono de la bandeja, el menú y el overlay.

- Al arrancar abre el menú de ajustes. El ícono ▼ de la bandeja lo vuelve a abrir
  (clic izquierdo) y tiene un menú contextual: Ajustes…, Mostrar/ocultar overlay
  (temporal) y Salir.
- Vigila config.toml (cada 0.5 s) y aplica [overlay] y [captura] al overlay en vivo.
- Recibe los diálogos del servidor por WebSocket y los muestra en el overlay.
- Muestra la barrita ([control]): el modo Auto/Manual y el botón Traducir, que
  manda el pedido de traducción al servidor por el mismo WebSocket.
- En modo manual registra el atajo global de [control], que hace lo mismo que Traducir.
- Registra otro atajo, en los dos modos, para marcar y traducir otra zona de la pantalla
  (traductor/ui/zona.py).
- Perfiles por juego (perfiles/<nombre>.toml): crea, cambia, renombra y borra, y
  copia cada versión nueva de config.toml al perfil activo (guardado automático).
- Al pasar a la ventana de un juego asociado a un perfil, carga ese perfil.
"""

from __future__ import annotations

import signal
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, replace
from pathlib import Path

from PySide6.QtCore import QDir, QLockFile, QObject, QPoint, QRect, QTimer, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from traductor.avisos import avisar
from traductor.canal import TIPO_ATAJO, TIPO_TRADUCIR_AHORA
from traductor.captura import (
    ErrorCaptura,
    Monitor,
    buscar_monitor,
    capturar_monitor,
    listar_monitores,
)
from traductor import asociaciones, perfiles
from traductor.configuracion import (
    ConfigCaptura,
    Configuracion,
    ConfigZona,
    ErrorConfiguracion,
    cargar_configuracion,
    cargar_configuracion_desde_texto,
    guardar_valores,
    leer_atajo,
    leer_texto_configuracion,
    ruta_glosario_de_perfil,
)
from traductor.historial import ErrorHistorial, Historial
from traductor.ui.acomodar import ModoAcomodar
from traductor.ui.atajo import AtajoGlobal
from traductor.ui.barra import VentanaBarra
from traductor.ui.menu.escritor import EscritorConfig
from traductor.ui.menu.juego import PestanaJuego
from traductor.traduccion.glosario import guardar_glosario, leer_glosario
from traductor.ui.menu.lectura import PestanaLectura, TrabajadorVistaPrevia
from traductor.ui.menu.traduccion import PestanaTraduccion, TrabajadorPrueba
from traductor.ui.menu.pantalla import PestanaPantalla
from traductor.ui.menu.ventana import VentanaAjustes
from traductor.ui.modelo_overlay import (
    EstadoOverlay,
    Rectangulo,
    Vista,
    calcular_rectangulo,
    ubicar_barra,
    url_websocket,
)
from traductor.ui.overlay import (
    ClienteWebSocket,
    VentanaOverlay,
    alto_de_opciones,
    config_de_opciones,
    crear_icono,
    excluir_de_captura,
    rectangulo_logico,
    ubicar_opciones,
)
from traductor.ui.pantallas import pantalla_del_monitor
from traductor.ui.selector_region import seleccionar_region
from traductor.ui.zona import TrabajadorZona, VentanaZona, llevar_al_frente, ventana_al_frente
from traductor.ui.ventanas import ventana_al_frente as leer_ventana_al_frente
from traductor.vigilancia import VigilanteConfiguracion

INTERVALO_VIGILANCIA_MS = 500
ESPERA_MONITORES_MS = 1000  # Windows tarda un momento en acomodar un monitor recién conectado
INSTRUCCIONES_ZONA = {
    "zona_nombre": "Arrastra para marcar dónde sale el nombre  ·  Enter guarda  ·  Esc cancela",
    "zona_opciones": "Arrastra para marcar todo el espacio de las opciones  ·  Enter guarda  ·  Esc cancela",
}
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
    perfiles_actualizados = Signal(list, object)
    """La lista de perfiles y el activo (None = sin perfil), tras cada operación."""

    def __init__(
        self, app: QApplication, ruta_config: Path, config: Configuracion, conectar: bool = True
    ) -> None:
        super().__init__()
        self._app = app
        self.ruta_config = Path(ruta_config)
        self.carpeta_perfiles = perfiles.carpeta_de_perfiles(self.ruta_config)
        self.config = config
        self.ultimo_error_config: str | None = None
        self._estado = EstadoOverlay()
        # Mientras se acomoda o se elige la región, el overlay real y la barrita no se
        # muestran aunque llegue un cambio (taparían los marcos o la captura congelada).
        self._overlay_suspendido = False
        self._leyendo = False
        """El servidor está haciendo una ráfaga (modo manual)."""
        self._modo_servidor: str | None = None
        """El modo que el servidor aplicó (llega en cada "estado"); None sin conexión."""
        self._cliente: ClienteWebSocket | None = None
        # Leerlos abre una sesión de mss: se leen una vez (y de nuevo si falta uno o si Qt
        # avisa que se conectó o se quitó un monitor).
        self._monitores = listar_monitores()
        self._espera_monitores = QTimer(self)
        self._espera_monitores.setSingleShot(True)
        self._espera_monitores.setInterval(ESPERA_MONITORES_MS)
        self._espera_monitores.timeout.connect(self._releer_monitores)
        app.screenAdded.connect(self._al_cambiar_pantallas)
        app.screenRemoved.connect(self._al_cambiar_pantallas)

        self.vigilante = VigilanteConfiguracion(self.ruta_config)
        self.vigilante.revisar()  # la versión con la que se abre no cuenta como cambio

        monitor = self._buscar_monitor(config.captura.monitor)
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
        self.overlay_opciones = VentanaOverlay(geometria, escala, config_de_opciones(config.overlay))
        self._opciones_excluidas = excluir_de_captura(self.overlay_opciones)
        self._ver_overlay(self._overlay_visible(config))

        self._crear_menu(config)
        self._crear_icono()
        # El último perfil activo que vio o escribió el panel: si config.toml trae otro,
        # se cambió a mano (ver _cambio_de_perfil_a_mano).
        self._activo_conocido = config.perfil.activo
        # Lo que se cambió a mano con el panel cerrado (o un perfil activo borrado) se
        # guarda en el perfil ya al arrancar.
        self._guardar_perfil_activo(self.vigilante.texto_actual, config.perfil.activo)
        self.barra = VentanaBarra()
        self.barra.pedido_traduccion.connect(self.pedir_traduccion)
        self.barra.modo_elegido.connect(self.elegir_modo)
        self.barra.ajustes_pedidos.connect(self.abrir_ajustes)
        self.barra.movida.connect(self._guardar_posicion_barra)
        self.barra.ancho_cambiado.connect(self._reubicar_barra)
        self._leer_ventana = leer_ventana_al_frente
        self._ventana_vista: asociaciones.Ventana | None = None
        self._perfil_del_juego: str | None = None
        """El del último juego asociado que estuvo al frente (ver _revisar_juego)."""
        self.atajo = AtajoGlobal()
        self.atajo.pulsado.connect(self.pedir_traduccion)
        self._atajo_aplicado: tuple[str, str] | None = None
        self.atajo_zona = AtajoGlobal()
        self.atajo_zona.pulsado.connect(self.traducir_zona)
        self._atajo_zona_aplicado: str | None = None
        self._avisos_atajos: dict[str, str | None] = {}
        self.ventana_zona = VentanaZona()
        self.trabajador_zona = TrabajadorZona()
        self.trabajador_zona.avance.connect(self.ventana_zona.poner_texto)
        self.trabajador_zona.fallo.connect(lambda motivo: self.ventana_zona.poner_texto(motivo, "error"))
        self.ventana_zona.cerrada.connect(self._al_cerrar_zona)
        self._ventana_del_juego: int | None = None
        # Primero el atajo: alarga "Traducir · F9", y la barrita se ubica con su ancho final.
        self._aplicar_atajos(config)
        self._aplicar_barra(config, monitor)
        self._temporizador = QTimer(self)
        self._temporizador.timeout.connect(self._revisar_configuracion)
        self._temporizador.timeout.connect(self._revisar_juego)
        self._temporizador.start(INTERVALO_VIGILANCIA_MS)
        self._emitir_perfiles()

        if conectar:
            self._cliente = ClienteWebSocket(url_websocket(config.servidor))
            self._cliente.mensaje.connect(self.recibir_mensaje)
            self._cliente.conexion.connect(self.cambiar_conexion)
            self._cliente.start()

    # ---- Configuración ----

    def aplicar_configuracion(self, config: Configuracion) -> None:
        """Aplica [captura] y [overlay] al overlay en vivo (y la región a la vista previa),
        y [control] a la barrita y al atajo."""
        self.pestana_lectura.usar_captura(config.captura)
        self.pestana_traduccion.usar_perfil(config.perfil)
        try:
            monitor = self._buscar_monitor(config.captura.monitor)
        except ErrorCaptura as error:
            # Como el servidor, todo o nada: tampoco el modo ni el atajo cambian.
            self._informar_error(str(error))
            return
        self.config = config
        self._aplicar_atajos(config)
        geometria, escala = rectangulo_logico(
            calcular_rectangulo(config.captura, monitor, config.overlay), monitor
        )
        self.overlay.aplicar(geometria, escala, config.overlay)
        self._mostrar_opciones()
        self._ver_overlay(self._overlay_visible(config))
        self._aplicar_barra(config, monitor)

    def _aplicar_barra(self, config: Configuracion, monitor: Monitor) -> None:
        """Ubica la barrita donde dice [control] (dentro del monitor de [captura]) y la
        muestra si está activa."""
        control = config.control
        # Primero el estado (en manual aparece Traducir): la posición se recorta con el
        # ancho final, si no la barrita crecería fuera del monitor.
        self._mostrar_estado_barra()
        pantalla = pantalla_del_monitor(monitor)
        escala = pantalla.devicePixelRatio()
        origen = pantalla.geometry().topLeft()
        izquierda, arriba = self._dentro_del_monitor(
            control.barra_izquierda, control.barra_arriba, monitor
        )
        self.barra.ubicar(
            QPoint(origen.x() + round(izquierda / escala), origen.y() + round(arriba / escala)),
            origen,
            escala,
        )
        self.barra.setVisible(control.barra and not self._overlay_suspendido)

    def _ver_overlay(self, visible: bool) -> None:
        self.overlay.setVisible(visible)
        self.overlay_opciones.setVisible(visible and self._opciones_excluidas)

    def _mostrar_opciones(self) -> None:
        """Las opciones de respuesta, en su ventana junto al overlay del diálogo."""
        vista = self._estado.opciones
        self.overlay_opciones.mostrar(vista)
        if vista is None:
            return
        try:
            monitor = self._buscar_monitor(self.config.captura.monitor)
        except ErrorCaptura:
            return
        dialogo, zona = self.overlay.geometry(), self.config.zona_opciones
        config = config_de_opciones(self.config.overlay)
        lugar = None
        if zona.activa:
            lugar, _ = rectangulo_logico(
                Rectangulo(zona.izquierda, zona.arriba, zona.ancho, zona.alto), monitor
            )
        pantalla = pantalla_del_monitor(monitor)
        alto = min(alto_de_opciones(vista, dialogo.width(), config), pantalla.geometry().height())
        geometria = ubicar_opciones(dialogo, lugar, alto, pantalla.geometry())
        self.overlay_opciones.aplicar(geometria, pantalla.devicePixelRatio(), config)

    def _reubicar_barra(self) -> None:
        try:
            self._aplicar_barra(self.config, self._buscar_monitor(self.config.captura.monitor))
        except ErrorCaptura:
            pass  # ya se informó al aplicar la configuración

    def _aplicar_atajos(self, config: Configuracion) -> None:
        if config.control.atajo_zona != self._atajo_zona_aplicado:
            # Suelta su tecla antes: el otro atajo puede ser el que la quiere ahora.
            self.atajo_zona.quitar()
            self._atajo_zona_aplicado = None
        self._aplicar_atajo(config)
        self._aplicar_atajo_zona(config)

    def _aplicar_atajo(self, config: Configuracion) -> None:
        """En manual registra el atajo; en automático lo quita, para que la tecla llegue al
        juego. Si no se pudo registrar, lo vuelve a intentar con el próximo cambio."""
        deseado = (config.control.modo, config.control.atajo)
        if deseado == self._atajo_aplicado:
            return
        motivo = None
        if config.control.modo == "manual":
            motivo = self.atajo.registrar(leer_atajo(config.control.atajo))
        else:
            self.atajo.quitar()
        self._atajo_aplicado = deseado if motivo is None else None
        self._avisar_atajo("traducir", motivo)
        self.barra.avisar(motivo)
        # El botón dice el atajo solo si de verdad funciona.
        registrado = config.control.modo == "manual" and motivo is None
        self.barra.mostrar_atajo(config.control.atajo if registrado else None)
        self._informar_atajo()

    def _informar_atajo(self) -> None:
        """Le dice al servidor qué tecla traduce de verdad, para que la página no mencione una
        que otro programa tiene ocupada."""
        if self._cliente is not None:
            registrado = self.atajo.registrado
            self._cliente.enviar({"tipo": TIPO_ATAJO, "atajo": str(registrado) if registrado else None})

    def _aplicar_atajo_zona(self, config: Configuracion) -> None:
        """En los dos modos; vacío lo quita. También lo reintenta con el próximo cambio."""
        control = config.control
        motivo = None
        if control.atajo_zona and control.atajo_zona == control.atajo:
            self.atajo_zona.quitar()
            motivo = f"Traducir y Otra zona tienen el mismo atajo ({control.atajo_zona}): cambia uno"
        elif control.atajo_zona == self._atajo_zona_aplicado:
            return
        elif control.atajo_zona:
            motivo = self.atajo_zona.registrar(leer_atajo(control.atajo_zona))
        self._atajo_zona_aplicado = control.atajo_zona if motivo is None else None
        self._avisar_atajo("zona", motivo)

    def _avisar_atajo(self, cual: str, motivo: str | None) -> None:
        self._avisos_atajos[cual] = motivo
        motivos = [texto for texto in self._avisos_atajos.values() if texto]
        self.ventana_ajustes.mostrar_aviso_atajo(" · ".join(motivos) or None)

    def _dentro_del_monitor(self, izquierda: int, arriba: int, monitor: Monitor) -> tuple[int, int]:
        """Posición física de la barrita recortada para que entre entera en el monitor."""
        escala = pantalla_del_monitor(monitor).devicePixelRatio()
        tamano = self.barra.sizeHint()
        return ubicar_barra(
            izquierda,
            arriba,
            round(tamano.width() * escala),
            round(tamano.height() * escala),
            monitor.ancho,
            monitor.alto,
        )

    def _mostrar_estado_barra(self) -> None:
        # Traducir espera a que el servidor haya aplicado el modo manual: antes, el
        # pedido se descartaría en silencio.
        servidor_listo = self._estado.conectado and self._modo_servidor == "manual"
        self.barra.mostrar_estado(self.config.control.modo, servidor_listo, self._leyendo)

    def _buscar_monitor(self, numero: int) -> Monitor:
        try:
            return buscar_monitor(numero, self._monitores)
        except ErrorCaptura:
            self._monitores = listar_monitores()  # quizá se conectó después de abrir el panel
            return buscar_monitor(numero, self._monitores)

    def _al_cambiar_pantallas(self, _pantalla) -> None:
        self._espera_monitores.start()

    def _releer_monitores(self) -> None:
        self._monitores = listar_monitores()
        self.pestana_pantalla.usar_monitores(self._monitores)

    def _overlay_visible(self, config: Configuracion) -> bool:
        if self._overlay_suspendido:
            return False
        tapa_la_region = config.overlay.posicion == "sobre_region"
        return config.overlay.activo and (self._overlay_excluido or not tapa_la_region)

    def _aplicar_vista_previa(self, de_pantalla: Configuracion) -> None:
        """La pestaña Pantalla manda su copia entera, cuyas otras secciones pueden estar
        viejas (no se recarga con los cambios propios de otras pestañas): de ella valen
        solo la región y el overlay."""
        # Si el overlay se muestra o no lo decide la pestaña Juego.
        overlay = replace(de_pantalla.overlay, activo=self.config.overlay.activo)
        self.aplicar_configuracion(replace(self.config, captura=de_pantalla.captura, overlay=overlay))

    def _al_cambiar_overlay_activo(self, activo: bool) -> None:
        """Mostrar u ocultar el overlay desde la pestaña Juego, en el acto (antes de escribir)."""
        if activo != self.config.overlay.activo:
            self.aplicar_configuracion(replace(self.config, overlay=replace(self.config.overlay, activo=activo)))

    def _informar_error(self, mensaje: str | None) -> None:
        """Errores que ve el panel (config.toml inválido, monitor inexistente, Acomodar):
        van a la barra del menú, también con el servidor apagado. None los retira."""
        self.ultimo_error_config = mensaje
        self.ventana_ajustes.mostrar_error_local(mensaje)

    def _revisar_configuracion(self) -> None:
        resultado = self.vigilante.revisar()
        if isinstance(resultado, ErrorConfiguracion):
            self._informar_error(str(resultado))
        elif resultado is not None:
            self._informar_error(None)
            if self._cambio_de_perfil_a_mano(resultado.perfil.activo):
                return  # se cargó ese perfil: la próxima revisión trae sus valores
            if self.escritor.hay_pendientes:
                # El menú tiene cambios sin escribir: la región y el overlay siguen como
                # en el menú (si no, retrocederían hasta que se escriban).
                resultado = replace(resultado, captura=self.config.captura, overlay=self.config.overlay)
            self.aplicar_configuracion(resultado)
            self.configuracion_cambiada.emit(resultado)
            # El perfil sale del texto leído, no de self.config: si no se pudo aplicar
            # (p. ej., falta el monitor), self.config sigue siendo la anterior.
            self._guardar_perfil_activo(self.vigilante.texto_actual, resultado.perfil.activo)
            if resultado.perfil.activo != self._activo_conocido:
                # Un nombre nuevo escrito a mano: el guardado de recién lo creó.
                self._activo_conocido = resultado.perfil.activo
                self._emitir_perfiles()

    # ---- Perfiles ----

    def crear_perfil(self, nombre: str) -> None:
        """Guarda los ajustes actuales como un perfil nuevo y lo deja activo."""
        try:
            nombre = perfiles.validar_nombre(nombre)
            existente = perfiles.existe_perfil(self.carpeta_perfiles, nombre)
            if existente is not None:
                raise ErrorConfiguracion(f"Ya hay un perfil «{existente}»")
            texto, actual = self._leer_actual()
            valores = perfiles.secciones_de_perfil(texto)
            if actual.perfil.activo:
                perfiles.guardar_perfil(self.carpeta_perfiles, actual.perfil.activo, valores)
            # Primero activo: si config.toml no se puede escribir, no queda nada creado. Si
            # falla el archivo, el guardado automático lo crea con el próximo cambio.
            self._escribir_config({"perfil": {"activo": nombre}})
            self._activo_conocido = nombre
            perfiles.guardar_perfil(self.carpeta_perfiles, nombre, valores)
            glosario = leer_glosario(actual.perfil.ruta_glosario)
            if glosario:
                guardar_glosario(ruta_glosario_de_perfil(self.carpeta_perfiles, nombre), glosario)
        except ErrorConfiguracion as error:
            self._avisar_perfil(f"No se pudo crear el perfil: {error}")
        else:
            self._avisar_perfil(None)
            self._aplicar_desde_archivo()
        finally:
            self._emitir_perfiles()

    def cambiar_perfil(self, nombre: str | None) -> bool:
        """Aplica el perfil elegido (None = sin perfil, sin cambiar los ajustes). Antes
        guarda el perfil activo con lo último, también lo pendiente del menú. Devuelve si pudo."""
        try:
            texto, actual = self._leer_actual()
            if actual.perfil.activo:
                perfiles.guardar_perfil(
                    self.carpeta_perfiles, actual.perfil.activo, perfiles.secciones_de_perfil(texto)
                )
            valores = self._valores_de_perfil(nombre) if nombre else {}
            # Una sola escritura, validada entera: un valor inválido no cambia nada.
            self._escribir_config({**valores, "perfil": {"activo": nombre or ""}})
            self._activo_conocido = nombre or ""
            nueva = self._leer_configuracion()
        except ErrorConfiguracion as error:
            self._avisar_perfil(f"No se pudo cambiar de perfil: {error}")
            return False
        else:
            self._avisar_perfil(None)
            self._informar_error(None)
            self.aplicar_configuracion(nueva)
            self.ventana_ajustes.cambiar_de_perfil(nueva)
            return True
        finally:
            self._emitir_perfiles()

    def _revisar_juego(self) -> None:
        """Al pasar a la ventana de otro juego asociado, carga su perfil. Volver al mismo
        juego no hace nada: así se respeta un perfil elegido a mano."""
        if self._overlay_suspendido or QApplication.activeModalWidget() is not None:
            return
        ventana = self._leer_ventana()
        if ventana == self._ventana_vista:
            return
        self._ventana_vista = ventana
        if ventana is None:
            return
        activo = self._activo_conocido
        try:
            guardadas = asociaciones.leer_asociaciones(self.carpeta_perfiles)
        except ErrorConfiguracion:
            return  # la pestaña Juego muestra el motivo
        nombre = asociaciones.perfil_de(ventana, guardadas, activo)
        nombre = nombre and perfiles.existe_perfil(self.carpeta_perfiles, nombre)
        if not nombre or nombre == self._perfil_del_juego:
            return
        self._perfil_del_juego = nombre
        if nombre.casefold() == activo.casefold():
            return
        if self.cambiar_perfil(nombre):
            self.barra.anunciar(f"Perfil: {nombre}")
        else:
            self.barra.anunciar(f"No se pudo cargar el perfil «{nombre}»")

    def renombrar_perfil(self, viejo: str, nuevo: str) -> None:
        try:
            _, actual = self._leer_actual()
            nuevo = perfiles.renombrar_perfil(self.carpeta_perfiles, viejo, nuevo)
            if actual.perfil.activo.casefold() == viejo.casefold():
                try:
                    self._escribir_config({"perfil": {"activo": nuevo}})
                except ErrorConfiguracion:
                    perfiles.renombrar_perfil(self.carpeta_perfiles, nuevo, viejo)  # deshacer
                    raise
                self._activo_conocido = nuevo
        except ErrorConfiguracion as error:
            self._avisar_perfil(f"No se pudo renombrar el perfil: {error}")
        else:
            if self._perfil_del_juego == viejo:
                self._perfil_del_juego = nuevo
            self._avisar_perfil(None)
            try:
                asociaciones.renombrar(self.carpeta_perfiles, viejo, nuevo)
            except ErrorConfiguracion as error:
                self._avisar_perfil(f"Se renombró el perfil, pero hay que asociar otra vez su juego: {error}")
            try:
                Historial(self.config.traduccion.ruta_historial).renombrar(viejo, nuevo)
            except ErrorHistorial as error:
                self._avisar_perfil(f"Se renombró el perfil, pero su historial no: {error}")
            self._aplicar_desde_archivo()
        finally:
            self._emitir_perfiles()

    def borrar_perfil(self, nombre: str) -> None:
        """Borra el perfil; si era el activo, queda sin perfil con los ajustes como están."""
        try:
            _, actual = self._leer_actual()
            if actual.perfil.activo.casefold() == nombre.casefold():
                # Primero se desactiva: si config.toml no se puede escribir, no se borra nada
                # (si no, el guardado automático lo volvería a crear).
                self._escribir_config({"perfil": {"activo": ""}})
                self._activo_conocido = ""
            perfiles.borrar_perfil(self.carpeta_perfiles, nombre)
        except ErrorConfiguracion as error:
            self._avisar_perfil(f"No se pudo borrar el perfil: {error}")
        else:
            self._avisar_perfil(None)
            try:
                asociaciones.quitar(self.carpeta_perfiles, nombre)
            except ErrorConfiguracion as error:
                self._avisar_perfil(f"Se borró el perfil, pero no su asociación con el juego: {error}")
            self._aplicar_desde_archivo()
        finally:
            self._emitir_perfiles()

    def _leer_actual(self) -> tuple[str, Configuracion]:
        """Escribe lo pendiente del menú y devuelve config.toml tal como está (texto y
        configuración). Si un ajuste no se pudo escribir (archivo en uso), cancela: se
        escribiría después, con otro perfil activo, y quedaría en el perfil equivocado.
        Durante Acomodar también: al Guardar escribiría la región del perfil anterior."""
        if self.modo_acomodar is not None:
            raise ErrorConfiguracion(
                "termina «Acomodar en pantalla» (Guardar o Cancelar) antes de cambiar los perfiles"
            )
        if not self.escritor.escribir_ya() and self.escritor.hay_pendientes:
            raise ErrorConfiguracion(
                "un ajuste del menú todavía no se pudo guardar porque el archivo está en uso. "
                "Vuelve a intentarlo"
            )
        texto = leer_texto_configuracion(self.ruta_config)
        config = cargar_configuracion_desde_texto(texto, self.ruta_config.parent, origen=str(self.ruta_config))
        return texto, config

    def _cambio_de_perfil_a_mano(self, activo: str) -> bool:
        """config.toml trae otro perfil activo que el que conoce el panel: se cambió a
        mano. Si ese perfil existe, se cargan sus ajustes en lugar de pisarlo con los
        actuales (devuelve True). Un nombre nuevo sigue el camino normal: el guardado
        automático lo crea con los ajustes actuales."""
        if activo == self._activo_conocido or not activo:
            return False
        if perfiles.existe_perfil(self.carpeta_perfiles, activo) is None:
            return False
        self._activo_conocido = activo
        try:
            self._escribir_config(self._valores_de_perfil(activo))
            nueva = self._leer_configuracion()
        except ErrorConfiguracion as error:
            self._avisar_perfil(f"No se pudo cargar el perfil «{activo}»: {error}")
        else:
            self.aplicar_configuracion(nueva)
            self.ventana_ajustes.cambiar_de_perfil(nueva)
        finally:
            self._emitir_perfiles()
        return True

    def _valores_de_perfil(self, nombre: str) -> dict:
        return perfiles.ZONAS_APAGADAS | perfiles.leer_perfil(self.carpeta_perfiles, nombre)

    def _avisar_perfil(self, mensaje: str | None) -> None:
        self.ventana_ajustes.mostrar_aviso_perfil(mensaje)

    def _escribir_config(self, cambios: dict) -> None:
        """Escribe en config.toml y registra la escritura como propia del menú: la barra
        de estado la sigue hasta que el servidor la aplica."""
        self.escritor.registrar_propio(guardar_valores(self.ruta_config, cambios))

    def _leer_configuracion(self) -> Configuracion:
        """config.toml ahora; todo problema (también un bloqueo momentáneo de OneDrive)
        sale como ErrorConfiguracion."""
        texto = leer_texto_configuracion(self.ruta_config)
        return cargar_configuracion_desde_texto(texto, self.ruta_config.parent, origen=str(self.ruta_config))

    def _aplicar_desde_archivo(self) -> None:
        """Aplica config.toml ya, sin esperar a la vigilancia (p. ej., el perfil activo)."""
        try:
            self.aplicar_configuracion(self._leer_configuracion())
        except ErrorConfiguracion as error:
            self._informar_error(str(error))

    def _guardar_perfil_activo(self, texto: str | None, activo: str) -> None:
        """Guardado automático: copia config.toml (el texto que se aplicó) al perfil activo."""
        if not activo or texto is None:
            return
        try:
            perfiles.guardar_perfil(self.carpeta_perfiles, activo, perfiles.secciones_de_perfil(texto))
        except ErrorConfiguracion as error:
            self._informar_error(f"No se pudo guardar el perfil «{activo}»: {error}")

    def _emitir_perfiles(self) -> None:
        try:
            activo = self._leer_configuracion().perfil.activo
        except ErrorConfiguracion:
            activo = self._activo_conocido
        self.perfiles_actualizados.emit(perfiles.listar_perfiles(self.carpeta_perfiles), activo or None)

    # ---- Menú de ajustes ----

    def _crear_menu(self, config: Configuracion) -> None:
        self.escritor = EscritorConfig(self.ruta_config)
        self.pestana_juego = PestanaJuego(self.escritor)
        self.pestana_pantalla = PestanaPantalla(self.escritor, self._monitores)
        self.pestana_lectura = PestanaLectura(self.escritor, TrabajadorVistaPrevia())
        self.pestana_traduccion = PestanaTraduccion(self.escritor, TrabajadorPrueba())
        self.ventana_ajustes = VentanaAjustes(
            self.escritor,
            config,
            [
                ("Juego", self.pestana_juego),
                ("Pantalla", self.pestana_pantalla),
                ("Lectura", self.pestana_lectura),
                ("Traducción", self.pestana_traduccion),
            ],
        )
        # El overlay sigue a los controles en el acto; el archivo se escribe después.
        self.pestana_pantalla.vista_previa.connect(self._aplicar_vista_previa)
        self.pestana_pantalla.elegir_sobre_captura_pedido.connect(self.elegir_sobre_captura)
        self.pestana_pantalla.acomodar_pedido.connect(self.acomodar)
        self.pestana_pantalla.marcar_zona_pedido.connect(self.marcar_zona)
        self.modo_acomodar: ModoAcomodar | None = None
        self._ajustes_visibles_al_acomodar = False
        self.configuracion_cambiada.connect(
            lambda nueva: self.ventana_ajustes.cambio_externo(nueva, self.vigilante.hash_actual)
        )
        self.estado_servidor.connect(self.ventana_ajustes.mostrar_estado_servidor)
        self.pestana_juego.aviso_atajo.connect(self.ventana_ajustes.mostrar_aviso_atajo)
        self.pestana_juego.overlay_elegido.connect(self._al_cambiar_overlay_activo)
        self.perfiles_actualizados.connect(self.ventana_ajustes.mostrar_perfiles)
        self.perfiles_actualizados.connect(
            lambda _lista, activo: self.pestana_juego.ventana_juego.mostrar(self.carpeta_perfiles, activo)
        )
        barra_perfiles = self.ventana_ajustes.barra_perfiles
        barra_perfiles.cambio_pedido.connect(self.cambiar_perfil)
        barra_perfiles.nuevo_pedido.connect(self.crear_perfil)
        barra_perfiles.renombrar_pedido.connect(self.renombrar_perfil)
        barra_perfiles.borrar_pedido.connect(self.borrar_perfil)
        self.conexion_servidor.connect(self.ventana_ajustes.cambiar_conexion)

    def acomodar(self) -> None:
        """Abre el modo "Acomodar en pantalla" con la región y el overlay sobre el juego."""
        if self.modo_acomodar is not None:
            return
        try:
            monitor = self._buscar_monitor(self.config.captura.monitor)
        except ErrorCaptura as error:
            self._informar_error(str(error))
            return
        vista = self.overlay.vista or Vista(
            traduccion="Así se verá la traducción del diálogo.", original="", pendiente=False
        )
        modo = ModoAcomodar(self.config, monitor, vista, self.escritor)
        self._ajustes_visibles_al_acomodar = self.ventana_ajustes.isVisible()
        self._overlay_suspendido = True
        self._ver_overlay(False)
        self.barra.hide()
        self.ventana_ajustes.hide()  # no tapar los marcos
        if not modo.abrir():
            self._informar_error(
                "No se pudieron excluir los marcos de la captura (hace falta Windows 10 2004 o "
                "posterior). Usa los valores numéricos del menú."
            )
            self._al_terminar_acomodar(False)
            return
        modo.terminado.connect(self._al_terminar_acomodar)
        self.modo_acomodar = modo

    def _al_terminar_acomodar(self, guardado: bool) -> None:
        modo, self.modo_acomodar = self.modo_acomodar, None
        if guardado and modo is not None and modo.config_resultante is not None:
            # Solo la pestaña Pantalla: las otras pueden tener cambios más nuevos que
            # self.config (recién escritos, todavía sin pasar por la vigilancia).
            self.pestana_pantalla.cargar(modo.config_resultante)
            self.aplicar_configuracion(modo.config_resultante)
        self._overlay_suspendido = False
        self._ver_overlay(self._overlay_visible(self.config))
        self.barra.setVisible(self.config.control.barra)
        if self._ajustes_visibles_al_acomodar:
            self.ventana_ajustes.show()

    @contextmanager
    def _pantalla_libre(self) -> Iterator[None]:
        """Oculta las ventanas del panel mientras se marca sobre la captura congelada."""
        ajustes_visibles = self.ventana_ajustes.isVisible()
        self._overlay_suspendido = True
        self._ver_overlay(False)
        self.barra.hide()
        self.ventana_ajustes.hide()
        try:
            yield
        except ErrorCaptura as error:
            self._informar_error(str(error))
        finally:
            self._overlay_suspendido = False
            self._ver_overlay(self._overlay_visible(self.config))
            self.barra.setVisible(self.config.control.barra)
            if ajustes_visibles:
                self.ventana_ajustes.show()

    def elegir_sobre_captura(self) -> None:
        """Congela el monitor y deja marcar la región con el selector."""
        with self._pantalla_libre():
            monitor, captura = capturar_monitor(self.config.captura.monitor)
            actual = self.config.captura
            seleccion = seleccionar_region(
                captura, monitor, QRect(actual.izquierda, actual.arriba, actual.ancho, actual.alto)
            )
            if seleccion is not None:
                region = ConfigCaptura(
                    monitor=monitor.numero,
                    izquierda=seleccion.x(),
                    arriba=seleccion.y(),
                    ancho=seleccion.width(),
                    alto=seleccion.height(),
                )
                for clave, valor in asdict(region).items():
                    self.escritor.cambiar("captura", clave, valor)
                self.escritor.escribir_ya()
                nueva = replace(self.config, captura=region)
                self.pestana_pantalla.cargar(nueva)  # solo esta pestaña (ver _al_terminar_acomodar)
                self.aplicar_configuracion(nueva)

    def marcar_zona(self, seccion: str) -> None:
        """Congela el monitor y deja marcar una zona opcional (el nombre o las opciones)."""
        with self._pantalla_libre():
            monitor, captura = capturar_monitor(self.config.captura.monitor)
            actual = getattr(self.config, seccion)
            inicial = QRect(actual.izquierda, actual.arriba, actual.ancho, actual.alto)
            seleccion = seleccionar_region(
                captura, monitor, inicial if actual.activa else None, instrucciones=INSTRUCCIONES_ZONA[seccion]
            )
            if seleccion is None:
                return
            zona = ConfigZona(True, seleccion.x(), seleccion.y(), seleccion.width(), seleccion.height())
            for clave, valor in asdict(zona).items():
                self.escritor.cambiar(seccion, clave, valor)
            self.escritor.escribir_ya()
            nueva = replace(self.config, **{seccion: zona})
            self.pestana_pantalla.cargar(nueva)
            self.aplicar_configuracion(nueva)

    # ---- Traducir otra zona ----

    def traducir_zona(self) -> None:
        """Atajo de zona: congela el monitor, deja marcar una zona y muestra su traducción.
        Con la ventana abierta, la cierra."""
        if self.ventana_zona.isVisible():
            self.ventana_zona.close()
            return
        if self._overlay_suspendido:
            return  # ya se está marcando algo (también en Acomodar)
        self._ventana_del_juego = ventana_al_frente()
        seleccion = None
        with self._pantalla_libre():
            monitor, captura = capturar_monitor(self.config.captura.monitor)
            seleccion = seleccionar_region(captura, monitor, None, rapido=True)
        if seleccion is None:
            llevar_al_frente(self._ventana_del_juego)
            return
        if not self.ventana_zona.excluida:
            self._informar_error(
                "Windows no permitió excluir la ventana de la captura (hace falta Windows 10 2004 o "
                "posterior), así que no se puede traducir otra zona."
            )
            return
        rectangulo = Rectangulo(seleccion.x(), seleccion.y(), seleccion.width(), seleccion.height())
        zona, _ = rectangulo_logico(rectangulo, monitor)
        self.ventana_zona.abrir(zona, pantalla_del_monitor(monitor).geometry())
        recorte = captura[
            seleccion.y() : seleccion.y() + seleccion.height(),
            seleccion.x() : seleccion.x() + seleccion.width(),
        ]
        self.trabajador_zona.empezar(recorte.copy(), self.config)

    def _al_cerrar_zona(self) -> None:
        self.trabajador_zona.cancelar()
        llevar_al_frente(self._ventana_del_juego)
        self._ventana_del_juego = None

    # ---- Servidor ----

    def recibir_mensaje(self, mensaje: dict) -> None:
        self._estado.procesar(mensaje)
        self.overlay.mostrar(self._estado.vista)
        if mensaje.get("tipo") in ("opciones", "historial"):
            self._mostrar_opciones()
        if mensaje.get("tipo") == "estado":
            self._leyendo = bool(mensaje.get("leyendo"))
            self._modo_servidor = mensaje.get("modo")
            self._mostrar_estado_barra()
            self.estado_servidor.emit(mensaje)

    def cambiar_conexion(self, conectado: bool) -> None:
        self._estado.cambiar_conexion(conectado)
        if not conectado:
            self._leyendo = False
            self._modo_servidor = None
        else:
            self._informar_atajo()
        self.overlay.mostrar(self._estado.vista)
        self._mostrar_opciones()
        self._actualizar_tooltip()
        self._mostrar_estado_barra()
        self.conexion_servidor.emit(conectado)

    def pedir_traduccion(self) -> None:
        """Botón Traducir o atajo: pide una ráfaga al servidor (sin conexión no pasa nada)."""
        if self._cliente is not None:
            self._cliente.enviar({"tipo": TIPO_TRADUCIR_AHORA})

    # ---- Barrita ----

    def elegir_modo(self, modo: str) -> None:
        """Modo elegido en la barrita: se escribe enseguida, sin el retardo del menú."""
        self.escritor.cambiar("control", "modo", modo)
        if not self.escritor.escribir_ya() and not self.escritor.hay_pendientes:
            # Se descartó (otro cambio pendiente era inválido; la barra de estado dice
            # cuál): la barrita vuelve al modo vigente. Con el archivo en uso, en cambio,
            # el escritor lo reintenta solo y se aplica ya.
            self._mostrar_estado_barra()
            return
        # El menú no se recarga con un cambio propio (es_propio): se le avisa aparte.
        self.pestana_juego.mostrar_modo(modo)
        self.aplicar_configuracion(replace(self.config, control=replace(self.config.control, modo=modo)))

    def _guardar_posicion_barra(self, izquierda: int, arriba: int) -> None:
        # Soltada contra el borde (o hacia otro monitor) puede dar negativos, que
        # config.toml no acepta: se guarda la posición recortada al monitor.
        try:
            monitor = self._buscar_monitor(self.config.captura.monitor)
        except ErrorCaptura:
            izquierda, arriba = max(0, izquierda), max(0, arriba)
        else:
            izquierda, arriba = self._dentro_del_monitor(izquierda, arriba, monitor)
        self.escritor.cambiar("control", "barra_izquierda", izquierda)
        self.escritor.cambiar("control", "barra_arriba", arriba)
        self.escritor.escribir_ya()
        # Aplicarla también lleva la barra a la posición recortada.
        control = replace(self.config.control, barra_izquierda=izquierda, barra_arriba=arriba)
        self.aplicar_configuracion(replace(self.config, control=control))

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
        self._emitir_perfiles()  # un perfil copiado a mano a perfiles/ aparece en la lista
        self.ventana_ajustes.abrir()

    def _alternar_overlay(self) -> None:
        self.overlay.alternar()
        self.overlay_opciones.alternar()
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
        self._espera_monitores.stop()
        self.atajo.quitar()
        self.atajo_zona.quitar()
        self.ventana_zona.close()
        self.pestana_lectura.detener()
        if self.modo_acomodar is not None:
            self.modo_acomodar.cancelar()
        if self._cliente is not None:
            self._cliente.detener()
        self.escritor.escribir_ya()  # no perder cambios del menú aún sin escribir
        self.ventana_ajustes.close()
        self.overlay.close()
        self.overlay_opciones.close()
        self.barra.close()
        self.icono.hide()


def ejecutar_panel(app: QApplication, ruta_config: Path, conectar: bool = True) -> int:
    """Crea el panel, abre los ajustes y corre el bucle de Qt hasta Salir o Ctrl+C.

    conectar=False no se conecta al servidor (pruebas).
    """
    try:
        config = cargar_configuracion(ruta_config)
        panel = AppPanel(app, ruta_config, config, conectar=conectar)
    except (ErrorConfiguracion, ErrorCaptura) as error:
        avisar(f"Error: {error}")
        return 1
    panel.abrir_ajustes()

    # Qt no deja que Python procese Ctrl+C mientras corre su bucle: un temporizador
    # le devuelve el control cada tanto.
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    despertador = QTimer()
    despertador.timeout.connect(lambda: None)
    despertador.start(200)

    print(
        "Panel activo: ícono ▼ en la bandeja (clic para abrir los ajustes, clic derecho para "
        "ocultar el overlay o salir). Ctrl+C también lo cierra."
    )
    try:
        return app.exec()
    finally:
        panel.cerrar()
