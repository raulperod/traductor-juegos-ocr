"""Pruebas de la ventana de ajustes y la pestaña Pantalla, con Qt real."""

import sys
from dataclasses import replace

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="solo en Windows")

from PySide6.QtWidgets import QAbstractSpinBox  # noqa: E402

from tests.ayudantes import CONFIG_VALIDA, escribir_config  # noqa: E402
from tests.conftest import esperar_qt, procesar_eventos  # noqa: E402
from traductor.captura import Monitor  # noqa: E402
from traductor.configuracion import cargar_configuracion, guardar_valores  # noqa: E402
from traductor.ui.menu.escritor import EscritorConfig  # noqa: E402
from traductor.ui.menu.pantalla import PestanaPantalla  # noqa: E402
from traductor.ui.menu.ventana import (  # noqa: E402
    TEXTO_APLICADO,
    TEXTO_SIN_CONEXION,
    VentanaAjustes,
)

MONITORES = [Monitor(numero=1, izquierda=0, arriba=0, ancho=3840, alto=2160)]


@pytest.fixture
def ruta(tmp_path):
    return escribir_config(tmp_path, CONFIG_VALIDA)


@pytest.fixture
def menu(app, ruta):
    config = cargar_configuracion(ruta)
    escritor = EscritorConfig(ruta, retardo_ms=200)
    escritor.guardados = []
    escritor.veces_guardando = []
    escritor.guardado.connect(escritor.guardados.append)
    escritor.guardando.connect(lambda: escritor.veces_guardando.append(1))
    pestana = PestanaPantalla(escritor, MONITORES)
    ventana = VentanaAjustes(escritor, config, [("Pantalla", pestana)])
    yield ventana, pestana, escritor, config
    ventana.close()


def test_cambiar_spinbox_escribe_el_valor(menu, ruta):
    _, pestana, _, _ = menu
    pestana.region_arriba.setValue(1500)
    procesar_eventos(500)
    assert cargar_configuracion(ruta).captura.arriba == 1500


def test_spinbox_no_escribe_mientras_se_teclea(menu):
    _, pestana, _, _ = menu
    spinboxes = pestana.findChildren(QAbstractSpinBox)
    assert spinboxes
    assert all(spinbox.keyboardTracking() is False for spinbox in spinboxes)


def test_limites_de_la_region_segun_el_monitor(menu):
    _, pestana, _, _ = menu
    pestana.region_ancho.setValue(3000)
    assert pestana.region_izquierda.maximum() == 3840 - 3000
    pestana.region_izquierda.setValue(500)
    assert pestana.region_ancho.maximum() == 3840 - 500


def test_cargar_muestra_los_valores_y_no_escribe(menu):
    ventana, pestana, escritor, config = menu
    otra = replace(config, captura=replace(config.captura, arriba=900))
    ventana.cargar(otra)
    procesar_eventos(400)
    assert pestana.region_arriba.value() == 900
    assert escritor.veces_guardando == []


def test_cambio_propio_no_recarga_controles(menu, ruta):
    ventana, pestana, escritor, _ = menu
    pestana.overlay_letra.setValue(40)
    escritor.escribir_ya()
    hash_propio = escritor.guardados[-1]
    pestana.region_arriba.setValue(1500)  # el usuario sigue tocando; aún sin escribir
    ventana.cambio_externo(cargar_configuracion(ruta), hash_propio)
    assert pestana.region_arriba.value() == 1500


def test_cambio_externo_recarga_controles(menu):
    ventana, pestana, _, config = menu
    externa = replace(config, captura=replace(config.captura, arriba=900))
    ventana.cambio_externo(externa, "hashexterno0")
    assert pestana.region_arriba.value() == 900


def test_cambio_de_overlay_se_previsualiza_al_instante(menu):
    _, pestana, escritor, _ = menu
    vistas = []
    pestana.vista_previa.connect(vistas.append)
    pestana.overlay_letra.setValue(40)
    assert vistas[-1].overlay.tamano_letra == 40
    assert escritor.veces_guardando == []  # todavía no se escribió nada


def test_cambio_de_region_se_previsualiza_al_instante(menu):
    _, pestana, _, _ = menu
    vistas = []
    pestana.vista_previa.connect(vistas.append)
    pestana.region_arriba.setValue(1500)
    assert vistas[-1].captura.arriba == 1500


def test_barra_de_estado(menu):
    ventana, pestana, escritor, _ = menu
    ventana.cambiar_conexion(True)
    pestana.overlay_letra.setValue(40)
    escritor.escribir_ya()
    hash_escrito = escritor.guardados[-1]

    ventana.mostrar_estado_servidor({"config_aplicada": hash_escrito, "config_error": None, "config_aviso": None})
    assert TEXTO_APLICADO in ventana.texto_estado()
    assert TEXTO_APLICADO == "✓ Aplicado"

    ventana.mostrar_estado_servidor({"config_aplicada": "viejo", "config_error": "región fuera del monitor", "config_aviso": None})
    assert "región fuera del monitor" in ventana.texto_estado()

    ventana.mostrar_estado_servidor({"config_aplicada": hash_escrito, "config_error": None, "config_aviso": "Los cambios de [servidor] se aplican al reiniciar"})
    assert "se aplican al reiniciar" in ventana.texto_estado()

    # Aplicado, pero la captura está detenida: no se muestra el "✓".
    ventana.mostrar_estado_servidor(
        {"config_aplicada": hash_escrito, "config_error": None, "error": "La captura se detuvo: X"}
    )
    assert "La captura se detuvo: X" in ventana.texto_estado()
    assert TEXTO_APLICADO not in ventana.texto_estado()

    ventana.cambiar_conexion(False)
    assert ventana.texto_estado() == TEXTO_SIN_CONEXION
    assert TEXTO_SIN_CONEXION == "Se guardó en config.toml (el servidor no está conectado)"


def test_fallo_al_escribir_se_muestra(menu):
    ventana, _, escritor, _ = menu
    escritor.cambiar("bucle", "intervalo_ms", 10)
    escritor.escribir_ya()
    assert "intervalo_ms" in ventana.texto_estado()


def test_restaurar_al_abrir(menu, ruta):
    ventana, pestana, escritor, _ = menu
    ventana.show()
    pestana.overlay_letra.setValue(40)
    escritor.escribir_ya()
    ventana.cambio_externo(cargar_configuracion(ruta), escritor.guardados[-1])
    assert cargar_configuracion(ruta).overlay.tamano_letra == 40

    ventana.boton_restaurar.click()
    esperar_qt(lambda: cargar_configuracion(ruta).overlay.tamano_letra == 34)
    assert pestana.overlay_letra.value() == 34
    # Deshacer no toca las rutas del archivo (siguen relativas a config.toml).
    assert 'ruta_modelo = "modelos/argos-en_es"' in ruta.read_text(encoding="utf-8")


def test_restaurar_sin_esperar_a_la_vigilancia(menu, ruta):
    # Se restaura antes de que la vigilancia avise del cambio propio: igual debe restaurar.
    ventana, pestana, escritor, _ = menu
    ventana.show()
    pestana.overlay_letra.setValue(40)
    escritor.escribir_ya()
    ventana.boton_restaurar.click()
    assert cargar_configuracion(ruta).overlay.tamano_letra == 34
    assert pestana.overlay_letra.value() == 34


def test_restaurar_conserva_lo_de_al_abrir_tras_minimizar(menu, ruta):
    # Minimizar y restaurar la ventana (algo común mientras se juega) no es "abrirla".
    ventana, pestana, escritor, _ = menu
    ventana.show()
    pestana.overlay_letra.setValue(60)
    escritor.escribir_ya()
    ventana.cambio_externo(cargar_configuracion(ruta), escritor.guardados[-1])
    ventana.showMinimized()
    procesar_eventos(200)
    ventana.showNormal()
    procesar_eventos(200)
    ventana.boton_restaurar.click()
    assert cargar_configuracion(ruta).overlay.tamano_letra == 34


def test_volver_a_abrir_toma_los_valores_de_ese_momento(menu, ruta):
    ventana, pestana, escritor, _ = menu
    ventana.abrir()
    pestana.overlay_letra.setValue(60)
    escritor.escribir_ya()
    ventana.cambio_externo(cargar_configuracion(ruta), escritor.guardados[-1])
    ventana.close()
    ventana.abrir()
    pestana.overlay_letra.setValue(70)
    ventana.boton_restaurar.click()
    assert cargar_configuracion(ruta).overlay.tamano_letra == 60


def test_alto_del_overlay_solo_activo_si_la_posicion_lo_usa(menu):
    ventana, pestana, _, config = menu
    assert not pestana.overlay_alto.isEnabled()  # CONFIG_VALIDA usa "sobre_region"
    pestana.overlay_posicion.setCurrentIndex(pestana.overlay_posicion.findData("encima_de_region"))
    assert pestana.overlay_alto.isEnabled()
    ventana.cargar(config)
    assert not pestana.overlay_alto.isEnabled()


def test_cambiar_a_un_monitor_mas_chico_ajusta_la_region_sin_negativos(app, ruta):
    guardar_valores(ruta, {"captura": {"izquierda": 0, "arriba": 1640, "ancho": 3840, "alto": 520}})
    escritor = EscritorConfig(ruta, retardo_ms=200)
    fallos = []
    escritor.fallo.connect(fallos.append)
    monitores = MONITORES + [Monitor(numero=2, izquierda=3840, arriba=0, ancho=1920, alto=1080)]
    pestana = PestanaPantalla(escritor, monitores)
    pestana.cargar(cargar_configuracion(ruta))
    vistas = []
    pestana.vista_previa.connect(vistas.append)

    pestana.monitor.setCurrentIndex(pestana.monitor.findData(2))

    # Una sola vista previa, ya con la región entera dentro del monitor 2.
    assert len(vistas) == 1
    captura = vistas[0].captura
    assert (captura.monitor, captura.izquierda, captura.arriba, captura.ancho, captura.alto) == (
        2, 0, 560, 1920, 520,
    )
    assert pestana.region_izquierda.minimum() == 0
    procesar_eventos(500)
    assert fallos == []
    guardada = cargar_configuracion(ruta).captura
    assert (guardada.monitor, guardada.izquierda, guardada.arriba, guardada.ancho, guardada.alto) == (
        2, 0, 560, 1920, 520,
    )
    pestana.close()


# ---- Estados y errores ----


def test_un_monitor_que_no_esta_se_muestra_como_tal(menu, ruta):
    ventana, pestana, escritor, config = menu
    ausente = max(monitor.numero for monitor in MONITORES) + 1
    ventana.cargar(replace(config, captura=replace(config.captura, monitor=ausente)))
    assert pestana.monitor.currentData() == ausente
    assert "no conectado" in pestana.monitor.currentText()
    pestana.monitor.setCurrentIndex(pestana.monitor.findData(MONITORES[0].numero))  # elegir uno real es un cambio
    escritor.escribir_ya()
    assert cargar_configuracion(ruta).captura.monitor == MONITORES[0].numero


def test_un_error_marca_su_pestana_y_lleva_a_ella(app, ruta):
    from PySide6.QtWidgets import QTabWidget, QWidget

    config = cargar_configuracion(ruta)
    escritor = EscritorConfig(ruta)
    pantalla = PestanaPantalla(escritor, MONITORES)
    otra = QWidget()
    otra.cargar = lambda config: None
    ventana = VentanaAjustes(escritor, config, [("Juego", otra), ("Pantalla", pantalla)])
    try:
        pestanas = ventana.findChild(QTabWidget)
        ventana.mostrar_error_local("No existe el monitor 2. Monitores disponibles: 1")
        assert "No existe el monitor 2" in ventana.texto_estado()
        assert pestanas.tabText(1) == "⚠ Pantalla"
        assert not ventana.boton_ir.isHidden() and ventana.boton_ir.text() == "Ir a Pantalla"
        ventana.boton_ir.click()
        assert pestanas.currentIndex() == 1
        ventana.mostrar_error_local(None)
        assert pestanas.tabText(1) == "Pantalla"
        assert ventana.boton_ir.isHidden()
    finally:
        ventana.close()


def test_en_estado_normal_la_barra_resume_conexion_perfil_y_modo(menu):
    ventana, _, _, _ = menu
    ventana.cambiar_conexion(True)
    ventana.mostrar_perfiles(["Witcher 3"], "Witcher 3")
    ventana.mostrar_estado_servidor({"modo": "manual", "config_aplicada": None})
    assert ventana.texto_estado() == "Conectado · Witcher 3 · Manual"
    ventana.mostrar_perfiles([], None)
    ventana.mostrar_estado_servidor({"modo": "automatico", "config_aplicada": None})
    assert ventana.texto_estado() == "Conectado · Automático"


def etiquetas(widget):
    from PySide6.QtWidgets import QLabel

    return {etiqueta.text() for etiqueta in widget.findChildren(QLabel)}


def test_los_textos_hablan_como_el_jugador(menu):
    ventana, pestana, _, config = menu
    assert ventana.boton_restaurar.text() == "Deshacer cambios"
    textos = etiquetas(pestana)
    assert {"Ubicación", "Tamaño de letra", "Opacidad del fondo"} <= textos
    assert f"{config.overlay.tamano_letra} px" in textos  # con su unidad
    assert "Fondo" not in textos


# ---- A qué pestaña lleva cada error (mensajes reales del proyecto) ----

RUTA_COMO_LA_DEL_USUARIO = r"C:\Users\Ana\OneDrive\proyectos\TRADUCTOR\config.toml"


@pytest.mark.parametrize(
    ("error", "pestana"),
    [
        # Problemas del archivo: ninguna pestaña los arregla (y "TRADUCTOR" no es Traducción).
        (f"Error de sintaxis en {RUTA_COMO_LA_DEL_USUARIO}: Expected '=' (at line 5, column 3)", None),
        (f"No se pudo leer {RUTA_COMO_LA_DEL_USUARIO}: [WinError 32] El proceso no tiene acceso", None),
        (f"{RUTA_COMO_LA_DEL_USUARIO} no está guardado en UTF-8: 'utf-8' codec can't decode", None),
        (f"No se pudo guardar: No se pudo escribir {RUTA_COMO_LA_DEL_USUARIO}.tmp: Permission denied", None),
        ("No se pudo guardar el perfil «Witcher 3»: No se pudo escribir "
         r"C:\Users\Ana\TRADUCTOR\perfiles\Witcher 3.toml.tmp: denied", None),
        # El idioma del OCR se instala en Windows ("Idioma y región" no es la región de captura).
        ('No se pudo aplicar la configuración: El OCR de Windows para el idioma "en-US" no está '
         "instalado.\n  1) Configuración > Hora e idioma > Idioma y región > Agregar un idioma", None),
        ("[ocr].idioma debe ser un texto no vacío (valor recibido: '')", None),
        ("[servidor].puerto debe ser mayor o igual a 1024 (valor recibido: 80)", None),
        # La sección nombrada manda, aunque el mensaje empiece por "La captura se detuvo".
        ("La captura se detuvo: La imagen mide 12000x1040 y el OCR de Windows acepta como máximo "
         "10000 px por lado. Reduce [preprocesado].escala o el tamaño de la región.", "Lectura"),
        ("[overlay].alto debe ser mayor o igual a 40 (valor recibido: 10)", "Pantalla"),
        ("[bucle].intervalo_ms debe ser mayor o igual a 50 (valor recibido: 10)", "Lectura"),
        ("[control].atajo: Atajo no válido 'Q': una letra o un número solos no valen", "Juego"),
        # Sin sección, por lo que nombra.
        ("No existe el monitor 2. Monitores disponibles: 1", "Pantalla"),
        ("La captura se detuvo: La región (100, 100) de 800x200 termina en (900, 300) y se sale "
         "del monitor 1, que mide 640x480", "Pantalla"),
        ("El atajo F9 ya lo usa otro programa", "Juego"),
        ("No se pudo aplicar la configuración: No se encontró el modelo de Argos", "Traducción"),
    ],
)
def test_cada_error_lleva_a_la_pestana_donde_se_arregla(error, pestana):
    from traductor.ui.menu.ventana import pestana_del_error

    assert pestana_del_error(error) == pestana


def test_el_monitor_no_conectado_no_se_puede_volver_a_elegir(app, ruta):
    # Están el 1 y el 3; config.toml pide el 2.
    monitores = [MONITORES[0], Monitor(numero=3, izquierda=3840, arriba=0, ancho=2560, alto=1080)]
    config = cargar_configuracion(ruta)
    escritor = EscritorConfig(ruta)
    pestana = PestanaPantalla(escritor, monitores)
    try:
        pestana.cargar(replace(config, captura=replace(config.captura, monitor=2)))
        assert not pestana.monitor.model().item(pestana.monitor.findData(2)).isEnabled()
        pestana.monitor.setCurrentIndex(pestana.monitor.findData(3))
        escritor.escribir_ya()
        assert cargar_configuracion(ruta).captura.monitor == 3
        pestana.monitor.setCurrentIndex(pestana.monitor.findData(2))  # a la fuerza
        escritor.escribir_ya()
        assert cargar_configuracion(ruta).captura.monitor == 3  # no escribe el 1 en silencio
    finally:
        pestana.close()


def test_esc_descarta_el_numero_a_medio_escribir(menu):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    ventana, pestana, _, _ = menu
    ventana.show()
    campo = pestana.region_ancho
    antes, texto = campo.value(), campo.text()
    campo.setFocus()
    campo.selectAll()
    QTest.keyClicks(campo, "77")
    QTest.keyClick(campo, Qt.Key.Key_Escape)
    assert (campo.value(), campo.text()) == (antes, texto)
    assert ventana.isVisible()  # la primera vez solo deja el número como estaba
    QTest.keyClick(campo, Qt.Key.Key_Escape)
    assert not ventana.isVisible()
    assert campo.value() == antes


def test_la_barra_dice_que_se_esta_conectando(menu):
    ventana, _, _, _ = menu
    ventana.mostrar_perfiles(["Witcher 3"], "Witcher 3")
    assert ventana.texto_estado() == "Conectando… · Witcher 3"


def test_editar_a_mano_no_deja_la_barra_esperando(menu, ruta):
    ventana, pestana, escritor, _ = menu
    ventana.cambiar_conexion(True)
    pestana.overlay_letra.setValue(41)
    escritor.escribir_ya()
    assert "Esperando" in ventana.texto_estado()
    hash_a_mano = guardar_valores(ruta, {"overlay": {"tamano_letra": 50}})
    ventana.cambio_externo(cargar_configuracion(ruta), hash_a_mano)
    ventana.mostrar_estado_servidor({"config_aplicada": hash_a_mano})
    assert "Esperando" not in ventana.texto_estado()


def test_deshacer_cambios_incluye_el_motor_y_las_zonas(menu, ruta):
    ventana, _, escritor, _ = menu
    escritor.cambiar("ocr", "motor", "rapidocr")
    escritor.cambiar("zona_nombre", "activa", True)
    escritor.escribir_ya()
    ventana.restaurar_al_abrir()
    config = cargar_configuracion(ruta)
    assert (config.ocr.motor, config.zona_nombre.activa) == ("windows", False)


def test_un_monitor_conectado_despues_aparece_en_la_lista(menu):
    _, pestana, _, _ = menu
    elegido = pestana.monitor.currentData()
    pestana.usar_monitores([*pestana._monitores, Monitor(9, 5000, 0, 1280, 720)])
    assert pestana.monitor.findData(9) >= 0
    assert pestana.monitor.currentData() == elegido
