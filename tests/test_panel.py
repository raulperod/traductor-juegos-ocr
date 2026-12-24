"""Pruebas del panel (bandeja, overlay en vivo y vigilancia), con ventanas Qt reales."""

import sys
from dataclasses import replace
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="solo en Windows")

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QTabWidget  # noqa: E402

from tests.ayudantes import CONFIG_VALIDA, escribir_config  # noqa: E402
from tests.conftest import esperar_qt, procesar_eventos  # noqa: E402
from traductor.asociaciones import Ventana, asociar, leer_asociaciones  # noqa: E402
from traductor.captura import ErrorCaptura, buscar_monitor  # noqa: E402
from traductor.configuracion import (  # noqa: E402
    ErrorArchivoEnUso,
    ErrorConfiguracion,
    cargar_configuracion,
    guardar_valores,
    hash_configuracion,
    leer_atajo,
)
from traductor.ui.atajo import AtajoGlobal  # noqa: E402
from traductor.ui.modelo_overlay import Rectangulo  # noqa: E402
from traductor.ui.overlay import rectangulo_logico  # noqa: E402
from traductor.traduccion.glosario import guardar_glosario, leer_glosario  # noqa: E402
from PySide6.QtCore import QRect  # noqa: E402
from traductor.perfiles import (  # noqa: E402
    guardar_perfil,
    leer_perfil,
    listar_perfiles,
    secciones_de_perfil,
)
from traductor.ui import panel as panel_modulo  # noqa: E402
from traductor.ui.menu.ventana import TEXTO_APLICADO, TEXTO_SIN_CONEXION, VentanaAjustes  # noqa: E402
from traductor.ui.panel import AppPanel, bloquear_instancia_unica, ejecutar_panel  # noqa: E402


# Desde que el panel registra el atajo en modo manual, las pruebas nunca deben tomar F9.
CONTROL_DE_PRUEBA = '\n[control]\natajo = "Ctrl+Alt+Shift+F22"\natajo_zona = ""\n'


@pytest.fixture
def ruta(tmp_path):
    return escribir_config(tmp_path, CONFIG_VALIDA + CONTROL_DE_PRUEBA)


@pytest.fixture
def panel(app, ruta):
    panel = AppPanel(app, ruta, cargar_configuracion(ruta), conectar=False)
    yield panel
    panel.cerrar()


def con_overlay(config, **campos):
    return replace(config, overlay=replace(config.overlay, **campos))


def con_control(config, **campos):
    return replace(config, control=replace(config.control, **campos))


def cliente_falso(panel):
    """Reemplaza el cliente WebSocket del panel; devuelve la lista de mensajes enviados."""
    enviados = []
    panel._cliente = SimpleNamespace(enviar=enviados.append, detener=lambda: None)
    return enviados


def test_aplicar_mueve_el_overlay(panel):
    # Las pruebas del panel usan el monitor real: posiciones que entran en uno de 1920×1080
    # (Windows recorta una ventana que se sale de la pantalla).
    antes = panel.overlay.geometry()
    nueva = con_overlay(
        panel.config, posicion="personalizada", izquierda=300, arriba=500, ancho=1200, alto=300
    )
    panel.aplicar_configuracion(nueva)
    esperado, _ = rectangulo_logico(Rectangulo(300, 500, 1200, 300), buscar_monitor(1))
    assert panel.overlay.geometry() == esperado
    assert panel.overlay.geometry() != antes
    assert panel.config == nueva


def test_overlay_inactivo_se_oculta(panel):
    assert panel.overlay.isVisible()
    panel.aplicar_configuracion(con_overlay(panel.config, activo=False))
    assert not panel.overlay.isVisible()
    panel.aplicar_configuracion(con_overlay(panel.config, activo=True))
    assert panel.overlay.isVisible()


def test_cambio_externo_se_aplica_por_vigilancia(panel, ruta):
    recibidas = []
    panel.configuracion_cambiada.connect(recibidas.append)
    guardar_valores(ruta, {"overlay": {"tamano_letra": 40}})
    esperar_qt(lambda: recibidas, milisegundos=1500)
    assert recibidas[-1].overlay.tamano_letra == 40
    assert panel.config.overlay.tamano_letra == 40


def test_la_version_al_abrir_no_cuenta_como_cambio(panel):
    recibidas = []
    panel.configuracion_cambiada.connect(recibidas.append)
    procesar_eventos(700)
    assert recibidas == []


def test_error_de_configuracion_se_guarda_y_conserva_la_anterior(panel, ruta):
    escribir_config(ruta.parent, CONFIG_VALIDA.replace("intervalo_ms = 200", "intervalo_ms = 10"))
    esperar_qt(lambda: panel.ultimo_error_config is not None, milisegundos=1500)
    assert "intervalo_ms" in panel.ultimo_error_config
    assert panel.config.bucle.intervalo_ms == 200


def test_mensajes_del_servidor_llegan_al_overlay_y_a_las_senales(panel):
    estados, conexiones = [], []
    panel.estado_servidor.connect(estados.append)
    panel.conexion_servidor.connect(conexiones.append)
    panel.cambiar_conexion(True)
    panel.recibir_mensaje({"tipo": "estado", "dialogo_visible": False, "motor": "argos"})
    panel.recibir_mensaje(
        {"tipo": "dialogo", "id": 1, "original": "Hello", "traduccion": None, "error": None,
         "hora": "12:00:00", "reemplaza": None}
    )
    assert conexiones == [True]
    assert estados == [{"tipo": "estado", "dialogo_visible": False, "motor": "argos"}]
    assert panel.overlay.vista is not None
    assert panel.overlay.vista.original == "Hello"


def test_segunda_instancia_se_niega(tmp_path):
    ruta_candado = str(tmp_path / "panel.lock")
    primero = bloquear_instancia_unica(ruta_candado)
    assert primero is not None
    assert bloquear_instancia_unica(ruta_candado) is None
    primero.unlock()
    assert bloquear_instancia_unica(ruta_candado) is not None


def test_el_panel_tiene_la_ventana_de_ajustes(panel):
    assert panel.ventana_ajustes is not None
    panel.abrir_ajustes()
    assert panel.ventana_ajustes.isVisible()


def test_la_vista_previa_de_la_pestana_mueve_el_overlay_al_instante(panel):
    panel.pestana_pantalla.overlay_letra.setValue(60)
    assert panel.config.overlay.tamano_letra == 60  # sin esperar al escritor ni a la vigilancia


def test_un_cambio_externo_actualiza_la_pestana(panel, ruta):
    # Con la región de 400 px de alto, 500 entra en un monitor de 1080 px (máximo 680).
    guardar_valores(ruta, {"captura": {"arriba": 500}})
    esperar_qt(lambda: panel.pestana_pantalla.region_arriba.value() == 500, milisegundos=1500)


def test_el_estado_del_servidor_llega_a_la_barra(panel):
    panel.cambiar_conexion(False)
    assert panel.ventana_ajustes.texto_estado() == TEXTO_SIN_CONEXION


def test_acomodar_oculta_el_overlay_y_cancelar_lo_restaura(panel):
    panel.pestana_pantalla.boton_acomodar.click()
    assert panel.modo_acomodar is not None
    assert not panel.overlay.isVisible()
    panel.modo_acomodar.cancelar()
    assert panel.modo_acomodar is None
    assert panel.overlay.isVisible()


def test_acomodar_y_guardar_actualiza_el_menu_y_el_overlay(panel, ruta):
    panel.acomodar()
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    QTest.keyClick(panel.modo_acomodar.marco_region, Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier)
    QTest.keyClick(panel.modo_acomodar.marco_region, Qt.Key.Key_Return)
    assert cargar_configuracion(ruta).captura.izquierda == 20
    assert panel.pestana_pantalla.region_izquierda.value() == 20
    assert panel.config.captura.izquierda == 20
    assert panel.overlay.isVisible()


def test_el_menu_tiene_las_cuatro_pestanas_con_juego_primero(panel):
    pestanas = panel.ventana_ajustes.findChild(QTabWidget)
    nombres = [pestanas.tabText(i) for i in range(pestanas.count())]
    assert nombres == ["Juego", "Pantalla", "Lectura", "Traducción"]
    assert pestanas.widget(0) is panel.pestana_juego
    assert pestanas.widget(2) is panel.pestana_lectura
    assert pestanas.widget(3) is panel.pestana_traduccion


def test_la_vista_previa_de_lectura_sigue_a_la_region(panel):
    panel.pestana_pantalla.region_izquierda.setValue(50)
    assert panel.pestana_lectura.config.captura.izquierda == 50


def test_cerrar_detiene_la_vista_previa(panel):
    lectura = panel.pestana_lectura
    panel.abrir_ajustes()
    panel.ventana_ajustes.findChild(QTabWidget).setCurrentWidget(lectura)
    # Captura y OCR reales de un rincón de la pantalla: basta con que llegue un resultado.
    esperar_qt(lambda: lectura.texto.toPlainText() != "")
    panel.cerrar()
    assert not lectura.temporizador.isActive()
    assert lectura._hilo is None  # el QThread terminó (destruirlo en marcha cierra el proceso)


def test_restaurar_tras_acomodar_vuelve_a_lo_de_al_abrir(panel, ruta):
    # Acomodar oculta y vuelve a mostrar los ajustes: eso no cambia "lo de al abrir".
    panel.abrir_ajustes()
    panel.pestana_pantalla.overlay_letra.setValue(60)
    esperar_qt(lambda: panel.ventana_ajustes._config.overlay.tamano_letra == 60)  # vía vigilancia
    panel.acomodar()
    panel.modo_acomodar.cancelar()
    assert panel.ventana_ajustes.isVisible()
    panel.ventana_ajustes.restaurar_al_abrir()
    assert cargar_configuracion(ruta).overlay.tamano_letra == 34


def test_error_de_config_se_ve_en_el_menu_aunque_el_servidor_este_apagado(panel, ruta):
    panel.cambiar_conexion(False)
    texto = ruta.read_text(encoding="utf-8")
    ruta.write_text(texto.replace("intervalo_ms = 200", "intervalo_ms = 1"), encoding="utf-8")
    esperar_qt(lambda: "intervalo_ms" in panel.ventana_ajustes.texto_estado(), milisegundos=1500)
    ruta.write_text(texto, encoding="utf-8")
    esperar_qt(lambda: "intervalo_ms" not in panel.ventana_ajustes.texto_estado(), milisegundos=1500)


def test_acomodar_que_no_puede_abrir_dice_por_que(panel, monkeypatch):
    from traductor.ui import acomodar as modulo_acomodar

    monkeypatch.setattr(modulo_acomodar, "excluir_de_captura", lambda ventana: False)
    panel.abrir_ajustes()
    panel.acomodar()
    assert panel.modo_acomodar is None
    assert "No se pudieron excluir" in panel.ventana_ajustes.texto_estado()


# ---- El overlay no reaparece mientras se acomoda o se elige la región ----


def test_un_cambio_durante_acomodar_no_vuelve_a_mostrar_el_overlay(panel):
    panel.acomodar()
    panel.aplicar_configuracion(panel.config)  # p. ej., llega un cambio por la vigilancia
    assert not panel.overlay.isVisible()
    panel.modo_acomodar.cancelar()
    assert panel.overlay.isVisible()


def test_un_cambio_durante_el_selector_no_vuelve_a_mostrar_el_overlay(panel, monkeypatch):
    from traductor.ui import panel as modulo_panel

    visible_durante = []

    def seleccionar(captura, monitor, inicial):
        panel.aplicar_configuracion(panel.config)
        visible_durante.append(panel.overlay.isVisible())
        return None

    monkeypatch.setattr(modulo_panel, "seleccionar_region", seleccionar)
    panel.elegir_sobre_captura()
    assert visible_durante == [False]
    assert panel.overlay.isVisible()


# ---- La copia de la pestaña Pantalla no pisa lo demás ----


def test_la_vista_previa_de_pantalla_no_pisa_las_otras_secciones(panel):
    panel.pestana_lectura.intervalo_ms.setValue(300)
    esperar_qt(lambda: panel.config.bucle.intervalo_ms == 300)  # escrito y visto por la vigilancia
    # La pestaña Pantalla no recarga su copia con cambios propios de otra pestaña.
    panel.pestana_pantalla.overlay_letra.setValue(60)
    assert panel.config.overlay.tamano_letra == 60
    assert panel.config.bucle.intervalo_ms == 300


def test_acomodar_no_pisa_lo_que_otra_pestana_aun_no_escribio(panel, ruta):
    panel.pestana_lectura.escala.setValue(1.5)  # pendiente: el escritor espera 500 ms
    panel.acomodar()
    panel.modo_acomodar.guardar()  # escribe todo lo pendiente
    assert panel.pestana_lectura.escala.value() == 1.5
    assert cargar_configuracion(ruta).preprocesado.escala == 1.5


def test_un_cambio_ajeno_con_cambios_pendientes_no_hace_retroceder_el_overlay(panel, ruta):
    panel.pestana_pantalla.overlay_letra.setValue(60)  # pendiente
    guardar_valores(ruta, {"bucle": {"min_caracteres": 5}})  # otro programa edita el archivo
    panel._revisar_configuracion()  # la vigilancia lo ve antes de que se escriba el 60
    assert panel.config.overlay.tamano_letra == 60
    assert panel.config.bucle.min_caracteres == 5


# ---- Rendimiento ----


def test_mover_un_control_no_vuelve_a_enumerar_monitores(panel, monkeypatch):
    import mss

    sesiones = []
    original = mss.MSS

    def contar(*args, **kwargs):
        sesiones.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(mss, "MSS", contar)
    for valor in (40, 41, 42, 43):
        panel.pestana_pantalla.overlay_letra.setValue(valor)
    assert sesiones == []



# ---- La barrita ----


def test_la_barra_se_muestra_en_su_lugar(panel):
    esperado, _ = rectangulo_logico(Rectangulo(40, 40, 1, 1), buscar_monitor(1))
    assert panel.barra.isVisible()
    assert panel.barra.pos() == esperado.topLeft()


def test_barra_falsa_la_oculta(panel):
    panel.aplicar_configuracion(con_control(panel.config, barra=False))
    assert not panel.barra.isVisible()
    panel.aplicar_configuracion(con_control(panel.config, barra=True))
    assert panel.barra.isVisible()


ESTADO_MANUAL = {"tipo": "estado", "modo": "manual", "leyendo": False, "dialogo_visible": False}


def test_la_barra_sigue_al_modo_la_conexion_y_la_rafaga(panel):
    panel.aplicar_configuracion(con_control(panel.config, modo="manual"))
    panel.cambiar_conexion(True)
    panel.recibir_mensaje(ESTADO_MANUAL)
    assert panel.barra.boton_manual.isChecked() and panel.barra.boton_traducir.isEnabled()
    panel.recibir_mensaje({**ESTADO_MANUAL, "leyendo": True})
    assert not panel.barra.boton_traducir.isEnabled()
    panel.recibir_mensaje(ESTADO_MANUAL)
    assert panel.barra.boton_traducir.isEnabled()


def test_traducir_espera_a_que_el_servidor_aplique_el_modo_manual(panel):
    panel.cambiar_conexion(True)
    panel.recibir_mensaje({**ESTADO_MANUAL, "modo": "automatico"})
    panel.aplicar_configuracion(con_control(panel.config, modo="manual"))
    assert panel.barra.boton_manual.isChecked()
    assert not panel.barra.boton_traducir.isEnabled()  # el servidor todavía captura sin parar
    panel.recibir_mensaje(ESTADO_MANUAL)
    assert panel.barra.boton_traducir.isEnabled()
    panel.cambiar_conexion(False)
    panel.cambiar_conexion(True)  # al reconectar, hasta que llegue el estado no se sabe
    assert not panel.barra.boton_traducir.isEnabled()


def test_el_pedido_de_la_barra_se_envia_al_servidor(panel):
    enviados = cliente_falso(panel)
    panel.aplicar_configuracion(con_control(panel.config, modo="manual"))
    panel.cambiar_conexion(True)
    panel.recibir_mensaje(ESTADO_MANUAL)
    panel.barra.boton_traducir.click()
    assert [m for m in enviados if m["tipo"] != "atajo_registrado"] == [{"tipo": "traducir_ahora"}]


def test_elegir_modo_en_la_barra_lo_escribe_enseguida(panel, ruta):
    panel.barra.boton_manual.click()
    assert cargar_configuracion(ruta).control.modo == "manual"  # sin esperar los 500 ms
    assert panel.config.control.modo == "manual"


def test_soltar_la_barra_fuera_del_borde_la_guarda_adentro_sin_perder_cambios(panel, ruta):
    panel.escritor.cambiar("overlay", "tamano_letra", 31)  # un cambio del menú aún sin escribir
    panel.barra.movida.emit(-12, 30)
    config = cargar_configuracion(ruta)
    assert (config.control.barra_izquierda, config.control.barra_arriba) == (0, 30)
    assert config.overlay.tamano_letra == 31
    assert panel.config.control.barra_izquierda == 0


def test_mover_la_barra_guarda_su_posicion(panel, ruta):
    panel.barra.movida.emit(300, 200)
    control = cargar_configuracion(ruta).control
    assert (control.barra_izquierda, control.barra_arriba) == (300, 200)


def test_el_boton_de_ajustes_de_la_barra_abre_el_menu(panel):
    assert not panel.ventana_ajustes.isVisible()
    panel.barra.boton_ajustes.click()
    assert panel.ventana_ajustes.isVisible()


def test_acomodar_oculta_la_barra_y_la_restaura(panel):
    panel.acomodar()
    assert not panel.barra.isVisible()
    panel.aplicar_configuracion(panel.config)  # un cambio mientras tanto no la vuelve a mostrar
    assert not panel.barra.isVisible()
    panel.modo_acomodar.cancelar()
    assert panel.barra.isVisible()


def test_el_selector_oculta_la_barra_y_la_restaura(panel, monkeypatch):
    from traductor.ui import panel as modulo_panel

    visible_durante = []

    def seleccionar(captura, monitor, inicial):
        panel.aplicar_configuracion(panel.config)
        visible_durante.append(panel.barra.isVisible())
        return None

    monkeypatch.setattr(modulo_panel, "seleccionar_region", seleccionar)
    panel.elegir_sobre_captura()
    assert visible_durante == [False]
    assert panel.barra.isVisible()


# ---- El atajo global ----

ATAJO_DE_PRUEBA = "Ctrl+Alt+Shift+F24"


def test_el_atajo_se_registra_solo_en_manual(panel):
    con_atajo = con_control(panel.config, atajo=ATAJO_DE_PRUEBA)
    panel.aplicar_configuracion(con_atajo)
    assert panel.atajo.registrado is None
    panel.aplicar_configuracion(con_control(con_atajo, modo="manual"))
    assert str(panel.atajo.registrado) == ATAJO_DE_PRUEBA
    panel.aplicar_configuracion(con_atajo)
    assert panel.atajo.registrado is None


def test_el_atajo_pulsado_pide_la_traduccion(panel):
    enviados = cliente_falso(panel)
    panel.aplicar_configuracion(con_control(panel.config, modo="manual"))
    panel.cambiar_conexion(True)
    panel.atajo.pulsado.emit()
    assert [m for m in enviados if m["tipo"] != "atajo_registrado"] == [{"tipo": "traducir_ahora"}]


def test_atajo_ocupado_se_avisa_en_el_menu_y_en_la_barra(panel):
    otro = AtajoGlobal()
    assert otro.registrar(leer_atajo(ATAJO_DE_PRUEBA)) is None
    try:
        panel.aplicar_configuracion(con_control(panel.config, modo="manual", atajo=ATAJO_DE_PRUEBA))
        assert "ya lo usa otro programa" in panel.ventana_ajustes.texto_estado()
        assert "ya lo usa otro programa" in panel.barra.toolTip()
        panel.aplicar_configuracion(con_control(panel.config, modo="automatico"))
        assert "ya lo usa" not in panel.ventana_ajustes.texto_estado()
        assert "ya lo usa" not in panel.barra.toolTip()
    finally:
        otro.quitar()


def test_cerrar_el_panel_quita_el_atajo(app, tmp_path):
    ruta = escribir_config(
        tmp_path, CONFIG_VALIDA + f'\n[control]\nmodo = "manual"\natajo = "{ATAJO_DE_PRUEBA}"\natajo_zona = ""\n'
    )
    panel = AppPanel(app, ruta, cargar_configuracion(ruta), conectar=False)
    assert str(panel.atajo.registrado) == ATAJO_DE_PRUEBA
    panel.cerrar()
    otro = AtajoGlobal()
    try:
        assert otro.registrar(leer_atajo(ATAJO_DE_PRUEBA)) is None
    finally:
        otro.quitar()


# ---- Ajustes abiertos al arrancar y el grupo Modo del menú ----


def test_ejecutar_panel_abre_los_ajustes(app, ruta, monkeypatch):
    monkeypatch.setattr(panel_modulo.signal, "signal", lambda *args: None)  # no tocar el Ctrl+C de pytest
    visibles = []

    def revisar():
        visibles.append(
            any(isinstance(ventana, VentanaAjustes) and ventana.isVisible() for ventana in app.topLevelWidgets())
        )
        app.quit()

    QTimer.singleShot(300, revisar)
    assert ejecutar_panel(app, ruta, conectar=False) == 0
    assert visibles == [True]


def test_elegir_modo_en_la_barra_actualiza_el_menu(panel):
    panel.barra.boton_manual.click()
    assert panel.pestana_juego.modo.currentData() == "manual"


def test_un_atajo_invalido_en_el_menu_se_ve_en_la_barra_de_estado(panel):
    panel.pestana_juego.aviso_atajo.emit("Atajo no válido 'T': una letra o un número solos…")
    assert "Atajo no válido" in panel.ventana_ajustes.texto_estado()


def test_restaurar_al_abrir_incluye_el_modo(panel, ruta):
    panel.abrir_ajustes()
    panel.barra.boton_manual.click()
    assert cargar_configuracion(ruta).control.modo == "manual"
    panel.ventana_ajustes.boton_restaurar.click()
    assert cargar_configuracion(ruta).control.modo == "automatico"


# ---- Consistencia del modo cuando algo falla ----


def test_si_falta_el_monitor_no_se_aplica_nada_tampoco_el_atajo(panel, monkeypatch):
    # Como el servidor, que aplica todo o nada: el modo y el atajo siguen como estaban.
    def sin_monitor(numero):
        raise ErrorCaptura(f"No existe el monitor {numero}")

    monkeypatch.setattr(panel, "_buscar_monitor", sin_monitor)
    panel.aplicar_configuracion(con_control(panel.config, modo="manual", atajo=ATAJO_DE_PRUEBA))
    assert panel.atajo.registrado is None
    assert panel.config.control.modo == "automatico"
    assert panel.barra.boton_auto.isChecked()


def test_si_el_modo_no_se_pudo_guardar_la_barra_sigue_en_el_vigente(panel, monkeypatch):
    # Otro cambio pendiente del menú era inválido: el escritor descarta todo, también el modo.
    from traductor.ui.menu import escritor as modulo_escritor

    def invalido(ruta, cambios):
        raise ErrorConfiguracion("[captura].ancho debe ser mayor o igual a 1 (valor recibido: 0)")

    monkeypatch.setattr(modulo_escritor, "guardar_valores", invalido)
    panel.barra.boton_manual.click()
    assert panel.config.control.modo == "automatico"
    assert panel.barra.boton_auto.isChecked()
    assert panel.atajo.registrado is None


def test_con_el_archivo_en_uso_el_modo_se_aplica_y_se_guarda_al_reintentar(panel, monkeypatch):
    # El escritor conserva el cambio y lo reintenta solo: no hay que esperarlo para aplicarlo.
    from traductor.ui.menu import escritor as modulo_escritor

    def en_uso(ruta, cambios):
        raise ErrorArchivoEnUso("No se pudo escribir config.toml: el archivo está en uso")

    monkeypatch.setattr(modulo_escritor, "guardar_valores", en_uso)
    panel.barra.boton_manual.click()
    assert panel.config.control.modo == "manual"
    assert panel.escritor.hay_pendientes


# ---- Perfiles por juego ----


def lanzar(error):
    def funcion(*_args, **_kwargs):
        raise error

    return funcion


def perfil_b(panel):
    """Un perfil "B" con el overlay en otro lugar y otra letra."""
    guardar_perfil(
        panel.carpeta_perfiles,
        "B",
        {"overlay": {"tamano_letra": 60, "posicion": "personalizada", "izquierda": 300, "arriba": 500,
                     "ancho": 1200, "alto": 300}},
    )


def test_crear_perfil_guarda_los_ajustes_y_lo_activa(panel, ruta):
    emitidos = []
    panel.perfiles_actualizados.connect(lambda lista, activo: emitidos.append((lista, activo)))
    panel.crear_perfil("Witcher 3")
    assert cargar_configuracion(ruta).perfil.activo == "Witcher 3"
    texto = ruta.read_bytes().decode("utf-8")
    assert leer_perfil(panel.carpeta_perfiles, "Witcher 3") == secciones_de_perfil(texto)
    assert emitidos[-1] == (["Witcher 3"], "Witcher 3")


def test_un_nombre_repetido_no_crea_nada(panel):
    panel.crear_perfil("Witcher 3")
    panel.crear_perfil("witcher 3")
    assert listar_perfiles(panel.carpeta_perfiles) == ["Witcher 3"]
    assert "Ya hay un perfil «Witcher 3»" in panel.ventana_ajustes.texto_estado()


def test_un_ajuste_cambiado_se_guarda_solo_en_el_perfil_activo(panel, ruta):
    panel.crear_perfil("A")
    guardar_valores(ruta, {"overlay": {"tamano_letra": 40}})
    esperar_qt(lambda: leer_perfil(panel.carpeta_perfiles, "A")["overlay"]["tamano_letra"] == 40, 1500)


def test_cambiar_de_perfil_aplica_sus_valores_y_conserva_el_anterior(panel, ruta):
    panel.crear_perfil("A")
    perfil_b(panel)
    panel.escritor.cambiar("overlay", "tamano_letra", 41)  # pendiente, sin escribir todavía
    panel.cambiar_perfil("B")
    config = cargar_configuracion(ruta)
    assert (config.perfil.activo, config.overlay.tamano_letra) == ("B", 60)
    assert leer_perfil(panel.carpeta_perfiles, "A")["overlay"]["tamano_letra"] == 41
    esperado, _ = rectangulo_logico(Rectangulo(300, 500, 1200, 300), buscar_monitor(1))
    assert panel.overlay.geometry() == esperado
    assert panel.pestana_pantalla.overlay_letra.value() == 60  # el menú se recargó


def test_cambiar_a_sin_perfil_no_cambia_los_ajustes(panel, ruta):
    panel.crear_perfil("A")
    antes = cargar_configuracion(ruta)
    panel.cambiar_perfil(None)
    despues = cargar_configuracion(ruta)
    assert despues.perfil.activo == ""
    assert despues.overlay == antes.overlay


def test_renombrar_el_perfil_activo(panel, ruta):
    panel.crear_perfil("A")
    panel.renombrar_perfil("A", "Hollow Knight")
    assert cargar_configuracion(ruta).perfil.activo == "Hollow Knight"
    assert listar_perfiles(panel.carpeta_perfiles) == ["Hollow Knight"]


def test_renombrar_otro_perfil_no_cambia_el_activo(panel, ruta):
    panel.crear_perfil("A")
    perfil_b(panel)
    panel.renombrar_perfil("B", "C")
    assert cargar_configuracion(ruta).perfil.activo == "A"
    assert listar_perfiles(panel.carpeta_perfiles) == ["A", "C"]


def test_borrar_el_perfil_activo_deja_sin_perfil(panel, ruta):
    panel.crear_perfil("A")
    panel.borrar_perfil("A")
    assert cargar_configuracion(ruta).perfil.activo == ""
    assert listar_perfiles(panel.carpeta_perfiles) == []


def test_un_perfil_invalido_no_toca_la_configuracion(panel, ruta):
    panel.crear_perfil("A")
    guardar_perfil(panel.carpeta_perfiles, "Malo", {"overlay": {"tamano_letra": 5000}})
    antes = ruta.read_bytes()
    panel.cambiar_perfil("Malo")
    assert ruta.read_bytes() == antes
    assert "tamano_letra" in panel.ventana_ajustes.texto_estado()


def test_con_un_ajuste_pendiente_sin_escribir_no_se_cambia_de_perfil(panel, ruta, monkeypatch):
    # Archivo en uso: el escritor conserva el cambio. Seguir lo escribiría después con
    # otro perfil activo y terminaría guardado en el perfil equivocado.
    from traductor.ui.menu import escritor as modulo_escritor

    panel.crear_perfil("A")
    perfil_b(panel)
    monkeypatch.setattr(modulo_escritor, "guardar_valores", lanzar(ErrorArchivoEnUso("en uso")))
    panel.escritor.cambiar("overlay", "tamano_letra", 41)
    panel.cambiar_perfil("B")
    assert cargar_configuracion(ruta).perfil.activo == "A"
    assert "No se pudo cambiar de perfil" in panel.ventana_ajustes.texto_estado()


def test_al_arrancar_se_vuelve_a_crear_el_perfil_activo(app, tmp_path):
    ruta = escribir_config(tmp_path, CONFIG_VALIDA + CONTROL_DE_PRUEBA + '\n[perfil]\nactivo = "A"\n')
    panel = AppPanel(app, ruta, cargar_configuracion(ruta), conectar=False)
    try:
        assert listar_perfiles(tmp_path / "perfiles") == ["A"]
    finally:
        panel.cerrar()


def test_restaurar_al_abrir_tras_cambiar_de_perfil(panel, ruta):
    panel.abrir_ajustes()
    panel.crear_perfil("A")
    perfil_b(panel)
    panel.cambiar_perfil("B")
    panel.ventana_ajustes.boton_restaurar.click()
    assert cargar_configuracion(ruta).overlay.tamano_letra == 60


def test_el_guardado_automatico_usa_el_perfil_del_archivo(panel, ruta, monkeypatch):
    # Sin el monitor el panel no aplica nada: self.config queda sin perfil, pero el
    # archivo dice "A" y el perfil igual se guarda.
    monkeypatch.setattr(panel, "_buscar_monitor", lanzar(ErrorCaptura("No existe el monitor 1")))
    panel.crear_perfil("A")
    assert panel.config.perfil.activo == ""
    guardar_valores(ruta, {"overlay": {"tamano_letra": 44}})
    esperar_qt(lambda: leer_perfil(panel.carpeta_perfiles, "A")["overlay"]["tamano_letra"] == 44, 1500)


def test_la_barra_de_perfiles_sigue_al_panel(panel):
    barra = panel.ventana_ajustes.barra_perfiles
    panel.crear_perfil("A")
    assert barra.lista.currentData() == "A"
    assert panel.ventana_ajustes.windowTitle() == "Traductor · Ajustes — A"
    panel.cambiar_perfil(None)
    assert barra.lista.currentData() is None
    assert panel.ventana_ajustes.windowTitle() == "Traductor · Ajustes"


def test_elegir_en_la_barra_cambia_de_perfil(panel, ruta):
    panel.crear_perfil("A")
    perfil_b(panel)
    panel.cambiar_perfil("A")  # la barra se actualiza con la lista nueva (A y B)
    barra = panel.ventana_ajustes.barra_perfiles
    barra.lista.setCurrentIndex(barra.lista.findData("B"))
    assert cargar_configuracion(ruta).perfil.activo == "B"


# ---- Revisión de la rama perfiles ----


def test_un_perfil_con_un_valor_raro_avisa_y_la_lista_sigue_al_activo(panel, ruta):
    panel.crear_perfil("A")
    (panel.carpeta_perfiles / "Lista.toml").write_text("[overlay]\ntamano_letra = [60]\n", encoding="utf-8")
    emitidos = []
    panel.perfiles_actualizados.connect(lambda lista, activo: emitidos.append((lista, activo)))
    panel.cambiar_perfil("Lista")
    assert cargar_configuracion(ruta).perfil.activo == "A"
    assert "tamano_letra" in panel.ventana_ajustes.texto_estado()
    assert emitidos[-1] == (["A", "Lista"], "A")


def test_tras_cambiar_de_perfil_la_barra_de_estado_sigue_al_servidor(panel, ruta):
    panel.cambiar_conexion(True)
    panel.escritor.cambiar("overlay", "tamano_letra", 40)  # un cambio del menú en la sesión
    panel.escritor.escribir_ya()
    panel.crear_perfil("A")
    perfil_b(panel)
    panel.cambiar_perfil("B")
    estado = {"tipo": "estado", "config_aplicada": hash_configuracion(ruta.read_bytes())}
    panel.recibir_mensaje(estado)
    assert panel.ventana_ajustes.texto_estado().startswith(TEXTO_APLICADO)


def test_editar_activo_a_mano_carga_ese_perfil(panel, ruta):
    panel.crear_perfil("A")
    perfil_b(panel)
    guardar_valores(ruta, {"perfil": {"activo": "B"}})
    esperar_qt(lambda: cargar_configuracion(ruta).overlay.tamano_letra == 60, 2000)
    assert leer_perfil(panel.carpeta_perfiles, "B")["overlay"]["tamano_letra"] == 60  # B no se pisó
    esperar_qt(lambda: panel.ventana_ajustes.barra_perfiles.lista.currentData() == "B", 1000)


def test_activo_a_mano_con_un_nombre_nuevo_crea_el_perfil(panel, ruta):
    guardar_valores(ruta, {"perfil": {"activo": "Nuevo"}})
    esperar_qt(lambda: listar_perfiles(panel.carpeta_perfiles) == ["Nuevo"], 1500)


# ---- Menores de los perfiles ----


def falla_escribir_config(monkeypatch):
    """config.toml en uso (p. ej., OneDrive) para las escrituras de los perfiles."""
    monkeypatch.setattr(panel_modulo, "guardar_valores", lanzar(ErrorArchivoEnUso("config.toml está en uso")))


def test_crear_sin_poder_escribir_la_configuracion_no_deja_nada(panel, ruta, monkeypatch):
    falla_escribir_config(monkeypatch)
    panel.crear_perfil("A")
    assert listar_perfiles(panel.carpeta_perfiles) == []
    assert cargar_configuracion(ruta).perfil.activo == ""


def test_renombrar_el_activo_sin_poder_escribir_la_configuracion_lo_deshace(panel, ruta, monkeypatch):
    panel.crear_perfil("A")
    falla_escribir_config(monkeypatch)
    panel.renombrar_perfil("A", "Z")
    assert listar_perfiles(panel.carpeta_perfiles) == ["A"]
    assert cargar_configuracion(ruta).perfil.activo == "A"


def test_borrar_el_activo_sin_poder_escribir_la_configuracion_no_lo_borra(panel, ruta, monkeypatch):
    panel.crear_perfil("A")
    falla_escribir_config(monkeypatch)
    panel.borrar_perfil("A")
    assert listar_perfiles(panel.carpeta_perfiles) == ["A"]
    assert cargar_configuracion(ruta).perfil.activo == "A"


def test_una_operacion_que_sale_bien_retira_el_aviso_anterior(panel):
    panel.crear_perfil("A")
    perfil_b(panel)
    panel.crear_perfil("b")  # repetido: aviso
    assert "Ya hay un perfil" in panel.ventana_ajustes.texto_estado()
    panel.renombrar_perfil("B", "C")  # no es el activo: config.toml no cambia
    assert "Ya hay un perfil" not in panel.ventana_ajustes.texto_estado()


def test_no_se_cambia_de_perfil_durante_acomodar(panel, ruta):
    panel.crear_perfil("A")
    perfil_b(panel)
    panel.acomodar()
    try:
        panel.cambiar_perfil("B")
        assert cargar_configuracion(ruta).perfil.activo == "A"
        assert "Acomodar" in panel.ventana_ajustes.texto_estado()
    finally:
        panel.modo_acomodar.cancelar()


def test_el_aviso_de_cambio_cancelado_dura_hasta_la_siguiente_operacion(panel, ruta, monkeypatch):
    from traductor.ui.menu import escritor as modulo_escritor

    panel.crear_perfil("A")
    perfil_b(panel)
    original = modulo_escritor.guardar_valores
    intentos = []

    def en_uso_una_vez(ruta_config, cambios):
        intentos.append(1)
        if len(intentos) == 1:
            raise ErrorArchivoEnUso("en uso")
        return original(ruta_config, cambios)

    monkeypatch.setattr(modulo_escritor, "guardar_valores", en_uso_una_vez)
    panel.escritor.cambiar("overlay", "tamano_letra", 41)
    panel.cambiar_perfil("B")
    # El escritor reintenta solo y la vigilancia ve el cambio: el aviso no debe irse.
    esperar_qt(lambda: cargar_configuracion(ruta).overlay.tamano_letra == 41, 2000)
    procesar_eventos(800)
    assert "No se pudo cambiar de perfil" in panel.ventana_ajustes.texto_estado()


def test_un_perfil_copiado_a_mano_aparece_al_abrir_los_ajustes(panel):
    guardar_perfil(panel.carpeta_perfiles, "Copiado", {"bucle": {"intervalo_ms": 300}})
    panel.abrir_ajustes()
    barra = panel.ventana_ajustes.barra_perfiles
    assert barra.lista.findData("Copiado") >= 0


def test_renombrar_el_activo_solo_cambiando_mayusculas(panel, ruta):
    panel.crear_perfil("witcher 3")
    panel.renombrar_perfil("witcher 3", "Witcher 3")
    assert cargar_configuracion(ruta).perfil.activo == "Witcher 3"
    assert listar_perfiles(panel.carpeta_perfiles) == ["Witcher 3"]


# ---- Pulido del menú ----


def test_esc_cierra_los_ajustes(panel):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    panel.abrir_ajustes()
    assert panel.ventana_ajustes.isVisible()
    QTest.keyClick(panel.ventana_ajustes, Qt.Key.Key_Escape)
    assert not panel.ventana_ajustes.isVisible()


def test_mostrar_overlay_en_juego_lo_oculta_al_instante(panel):
    assert panel.overlay.isVisible()
    panel.pestana_juego.overlay_activo.setChecked(False)
    assert not panel.overlay.isVisible()  # sin esperar a que se escriba
    panel.pestana_pantalla.overlay_letra.setValue(41)  # la copia de Pantalla no lo vuelve a mostrar
    assert not panel.overlay.isVisible()


def test_la_barra_muestra_el_atajo_registrado(panel):
    panel.aplicar_configuracion(con_control(panel.config, modo="manual", atajo=ATAJO_DE_PRUEBA))
    assert panel.barra.boton_traducir.text() == f"Traducir · {ATAJO_DE_PRUEBA}"


def test_con_el_atajo_ocupado_la_barra_no_lo_promete(panel):
    otro = AtajoGlobal()
    assert otro.registrar(leer_atajo(ATAJO_DE_PRUEBA)) is None
    try:
        panel.aplicar_configuracion(con_control(panel.config, modo="manual", atajo=ATAJO_DE_PRUEBA))
        assert panel.barra.boton_traducir.text() == "Traducir"
    finally:
        otro.quitar()


def test_al_pasar_a_manual_la_barra_crece_sin_salirse_del_monitor(panel):
    # En automático, pegada al borde derecho; en manual aparece "Traducir · atajo".
    monitor = buscar_monitor(panel.config.captura.monitor)
    pantalla = panel_modulo.pantalla_del_monitor(monitor)
    panel.aplicar_configuracion(
        con_control(panel.config, modo="automatico", barra_izquierda=monitor.ancho, barra_arriba=0)
    )
    panel.aplicar_configuracion(con_control(panel.config, modo="manual", atajo=ATAJO_DE_PRUEBA))
    assert panel.barra.boton_traducir.isVisibleTo(panel.barra)
    assert panel.barra.geometry().right() <= pantalla.geometry().right()


# ---- Glosario por perfil ----


def test_un_perfil_nuevo_se_lleva_el_glosario_y_cambiar_muestra_el_suyo(panel, ruta):
    glosario = panel.pestana_traduccion.glosario
    guardar_glosario(ruta.parent / "glosario.json", {"Ash": "Ash"})
    panel.crear_perfil("A")
    assert leer_glosario(panel.carpeta_perfiles / "A.glosario.json") == {"Ash": "Ash"}
    assert glosario.terminos() == {"Ash": "Ash"}
    perfil_b(panel)
    panel.cambiar_perfil("B")
    assert glosario.terminos() == {}
    panel.cambiar_perfil("A")
    assert glosario.terminos() == {"Ash": "Ash"}
    panel.renombrar_perfil("A", "C")
    glosario.agregar("Milly", "Mili")
    assert leer_glosario(panel.carpeta_perfiles / "C.glosario.json") == {"Ash": "Ash", "Milly": "Mili"}


# ---- Traducir otra zona ----

ATAJO_DE_ZONA = "Ctrl+Alt+Shift+F21"


def test_el_atajo_de_zona_funciona_en_los_dos_modos_y_vacio_se_apaga(panel):
    for modo in ("automatico", "manual"):
        panel.aplicar_configuracion(con_control(panel.config, modo=modo, atajo_zona=ATAJO_DE_ZONA))
        assert str(panel.atajo_zona.registrado) == ATAJO_DE_ZONA
    panel.aplicar_configuracion(con_control(panel.config, atajo_zona=""))
    assert panel.atajo_zona.registrado is None


def test_los_dos_atajos_iguales_se_avisan(panel):
    panel.aplicar_configuracion(con_control(panel.config, atajo_zona=panel.config.control.atajo))
    assert panel.atajo_zona.registrado is None
    assert "mismo atajo" in panel.ventana_ajustes.texto_estado()
    panel.aplicar_configuracion(con_control(panel.config, atajo_zona=""))
    assert "mismo atajo" not in panel.ventana_ajustes.texto_estado()


def marcar(panel, monkeypatch, seleccion):
    """Simula la selección y anota lo que se manda a traducir, sin OCR ni modelo."""
    from traductor.ui import panel as modulo_panel

    pedidos = []
    monkeypatch.setattr(modulo_panel, "seleccionar_region", lambda *_a, **_k: seleccion)
    monkeypatch.setattr(panel.trabajador_zona, "empezar", lambda imagen, config: pedidos.append(imagen))
    return pedidos


def test_marcar_una_zona_muestra_su_traduccion_y_el_atajo_la_cierra(panel, monkeypatch):
    pedidos = marcar(panel, monkeypatch, QRect(10, 20, 300, 80))
    panel.atajo_zona.pulsado.emit()
    assert pedidos[0].shape == (80, 300, 3)
    assert panel.ventana_zona.isVisible()
    assert panel.overlay.isVisible() == panel._overlay_visible(panel.config)
    panel.trabajador_zona.avance.emit("Querida <b>hermana</b>:")
    assert panel.ventana_zona.texto() == "Querida <b>hermana</b>:"
    panel.atajo_zona.pulsado.emit()
    assert not panel.ventana_zona.isVisible()
    assert len(pedidos) == 1


def test_cancelar_la_seleccion_no_muestra_nada(panel, monkeypatch):
    pedidos = marcar(panel, monkeypatch, None)
    panel.traducir_zona()
    assert pedidos == [] and not panel.ventana_zona.isVisible()


def test_durante_acomodar_el_atajo_de_zona_no_hace_nada(panel, monkeypatch):
    pedidos = marcar(panel, monkeypatch, QRect(10, 20, 300, 80))
    panel._overlay_suspendido = True
    panel.traducir_zona()
    assert pedidos == []


def test_los_atajos_se_pueden_intercambiar(panel):
    uno, otro = ATAJO_DE_PRUEBA, ATAJO_DE_ZONA
    panel.aplicar_configuracion(con_control(panel.config, modo="manual", atajo=uno, atajo_zona=otro))
    panel.aplicar_configuracion(con_control(panel.config, atajo=otro, atajo_zona=uno))
    assert str(panel.atajo.registrado) == otro
    assert str(panel.atajo_zona.registrado) == uno


def test_renombrar_un_perfil_conserva_su_historial(panel, ruta):
    from traductor.historial import Historial

    historial = Historial(panel.config.traduccion.ruta_historial)
    historial.guardar("A", "Hi", "Hola")
    panel.crear_perfil("A")
    panel.renombrar_perfil("A", "C")
    assert historial.perfiles() == {"C": 1}


# ---- Cambio automático de perfil ----


@pytest.fixture
def juegos(panel):
    """Perfiles A y B (activo) con su juego; devuelve cómo poner una ventana al frente."""
    panel._temporizador.stop()  # la prueba decide cuándo se revisa
    for nombre in ("A", "B"):
        panel.crear_perfil(nombre)
        asociar(panel.carpeta_perfiles, nombre, Ventana(f"Juego {nombre}", "Clase"))

    def al_frente(titulo, clase="Clase"):
        panel._leer_ventana = lambda: titulo and Ventana(titulo, clase)
        panel._revisar_juego()
        return cargar_configuracion(panel.ruta_config).perfil.activo

    return al_frente


def test_al_pasar_a_otro_juego_se_carga_su_perfil(panel, juegos):
    assert juegos("Juego A v2") == "A"
    assert panel.barra.etiqueta_aviso.text() == "Perfil: A"
    assert juegos("Navegador") == "A"
    assert juegos("Juego B", clase="Chrome_WidgetWin_1") == "A"
    assert juegos("Juego B") == "B"


def test_un_perfil_elegido_a_mano_se_respeta_en_el_mismo_juego(panel, juegos):
    juegos("Juego A")
    panel.cambiar_perfil("B")
    assert juegos(None) == "B"  # los ajustes al frente
    assert juegos("Juego A") == "B"
    juegos("Juego B")
    assert juegos("Juego A") == "A"


def test_no_cambia_de_perfil_mientras_se_acomoda(panel, juegos):
    panel._overlay_suspendido = True
    assert juegos("Juego A") == "B"
    panel._overlay_suspendido = False
    assert juegos("Juego A") == "A"  # al terminar, sí


def test_un_perfil_danado_se_avisa_una_vez(panel, juegos):
    (panel.carpeta_perfiles / "A.toml").write_text("[[", encoding="utf-8")
    assert juegos("Juego A") == "B"
    assert "No se pudo cargar" in panel.barra.etiqueta_aviso.toolTip()


def test_renombrar_y_borrar_un_perfil_mueven_su_asociacion(panel, juegos):
    panel.renombrar_perfil("A", "Z")
    assert set(leer_asociaciones(panel.carpeta_perfiles)) == {"Z", "B"}
    assert juegos("Juego A") == "Z"
    panel.borrar_perfil("Z")
    assert set(leer_asociaciones(panel.carpeta_perfiles)) == {"B"}


def test_la_pestana_juego_muestra_la_asociacion_del_perfil(panel, juegos):
    grupo = panel.pestana_juego.ventana_juego
    panel.cambiar_perfil("A")
    assert grupo.titulo.text() == "Juego A"
    panel.cambiar_perfil(None)
    assert grupo.titulo.isHidden() and not grupo.boton_asociar.isEnabled()


# ---- Zonas del nombre y de las opciones ----


def test_marcar_y_quitar_una_zona(panel, ruta, monkeypatch):
    marcar(panel, monkeypatch, QRect(10, 20, 300, 50))
    panel.pestana_pantalla.marcar_zona["zona_nombre"].click()
    zona = cargar_configuracion(ruta).zona_nombre
    assert (zona.activa, zona.izquierda, zona.arriba, zona.ancho, zona.alto) == (True, 10, 20, 300, 50)
    assert panel.config.zona_nombre == zona
    assert "300 × 50" in panel.pestana_pantalla.estado_zona["zona_nombre"].text()
    panel.pestana_pantalla.quitar_zona["zona_nombre"].click()
    panel.escritor.escribir_ya()
    assert cargar_configuracion(ruta).zona_nombre.activa is False


def test_un_perfil_anterior_no_hereda_las_zonas_del_otro_juego(panel, ruta):
    panel.crear_perfil("Viejo")
    guardar_perfil(panel.carpeta_perfiles, "Viejo", secciones_de_perfil(CONFIG_VALIDA))
    panel.crear_perfil("Nuevo")
    guardar_valores(ruta, {"zona_opciones": {"activa": True}})
    panel.cambiar_perfil("Viejo")
    assert cargar_configuracion(ruta).zona_opciones.activa is False
    panel.cambiar_perfil("Nuevo")
    assert cargar_configuracion(ruta).zona_opciones.activa is True


def test_las_opciones_se_ven_junto_al_dialogo_y_se_van(panel):
    panel.cambiar_conexion(True)
    panel.recibir_mensaje(
        {"tipo": "opciones", "opciones": [{"original": "Yes.", "traduccion": "Sí.", "error": None}]}
    )
    assert panel.overlay_opciones.vista.traduccion == "1. Sí."
    assert panel.overlay_opciones.isVisible()
    assert not panel.overlay_opciones.geometry().intersects(panel.overlay.geometry())
    panel.aplicar_configuracion(con_overlay(panel.config, activo=False))
    assert not panel.overlay_opciones.isVisible()
    panel.recibir_mensaje({"tipo": "opciones", "opciones": []})
    assert panel.overlay_opciones.vista is None


def test_el_panel_dice_al_servidor_que_atajo_funciona(panel):
    enviados = cliente_falso(panel)
    panel.cambiar_conexion(True)
    assert enviados == [{"tipo": "atajo_registrado", "atajo": None}]  # en automático no se registra
    panel.aplicar_configuracion(con_control(panel.config, modo="manual", atajo=ATAJO_DE_PRUEBA))
    assert enviados[-1] == {"tipo": "atajo_registrado", "atajo": ATAJO_DE_PRUEBA}
    ocupado = AtajoGlobal()
    try:
        assert ocupado.registrar(leer_atajo("Ctrl+Alt+Shift+F21")) is None
        panel.aplicar_configuracion(con_control(panel.config, atajo="Ctrl+Alt+Shift+F21"))
        assert enviados[-1] == {"tipo": "atajo_registrado", "atajo": None}
    finally:
        ocupado.quitar()


def test_un_perfil_que_no_se_pudo_aplicar_no_cambia_el_overlay(panel, ruta):
    panel.crear_perfil("Dos")
    valores = secciones_de_perfil(ruta.read_text(encoding="utf-8"))
    valores["captura"]["monitor"] = 9
    valores["overlay"]["activo"] = False
    guardar_perfil(panel.carpeta_perfiles, "Sin monitor", valores)
    panel.cambiar_perfil("Sin monitor")
    assert panel.config.overlay.activo and panel.overlay.isVisible()


def test_al_conectar_un_monitor_se_actualiza_la_lista(panel, monkeypatch):
    from traductor.captura import Monitor

    nuevos = [*panel._monitores, Monitor(9, 9000, 0, 1280, 720)]
    monkeypatch.setattr(panel_modulo, "listar_monitores", lambda: nuevos)
    panel._releer_monitores()
    assert panel.pestana_pantalla.monitor.findData(9) >= 0
