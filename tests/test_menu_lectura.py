"""Pruebas de la pestaña Lectura y su vista previa del OCR, con Qt real y fuentes falsas."""

import sys
import threading
import time
from dataclasses import replace

import numpy as np
import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="solo en Windows")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QAbstractSpinBox, QTabWidget  # noqa: E402

from tests.ayudantes import CONFIG_VALIDA, escribir_config  # noqa: E402
from tests.conftest import esperar_qt, procesar_eventos  # noqa: E402
from tests.test_bucle import MotorFalso  # noqa: E402
from traductor.captura import ErrorCaptura, Monitor  # noqa: E402
from traductor.configuracion import (  # noqa: E402
    BUCLE_POR_DEFECTO,
    LIMITES_BUCLE,
    LIMITES_PREPROCESADO,
    cargar_configuracion,
    guardar_valores,
)
from traductor.ocr import ErrorOCR, MotorOCR, ResultadoOCR  # noqa: E402
from traductor.ui.menu.escritor import EscritorConfig  # noqa: E402
from traductor.ui.menu.lectura import (  # noqa: E402
    PestanaLectura,
    ResultadoVistaPrevia,
    TrabajadorVistaPrevia,
)
from traductor.ui.menu.pantalla import PestanaPantalla  # noqa: E402
from traductor.ui.menu.ventana import VentanaAjustes  # noqa: E402

GRIS = 100


class CapturadorFalso:
    """Devuelve siempre una imagen gris uniforme del tamaño de la región."""

    def __init__(self, captura):
        self.captura = captura
        self.cerrado = False

    def capturar(self) -> np.ndarray:
        return np.full((self.captura.alto, self.captura.ancho, 3), GRIS, np.uint8)

    def cerrar(self) -> None:
        self.cerrado = True

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.cerrar()


class MotorEnHilo(MotorOCR):
    """Responde siempre el mismo texto; anota en qué hilo corrió y puede tardar."""

    def __init__(self, texto, espera_s=0.0):
        self.texto = texto
        self.espera_s = espera_s
        self.llamadas = 0
        self.hilos = []

    async def reconocer(self, imagen):
        self.llamadas += 1
        self.hilos.append(threading.get_ident())
        time.sleep(self.espera_s)
        return ResultadoOCR(lineas=(self.texto,))


@pytest.fixture
def ruta(tmp_path):
    return escribir_config(tmp_path, CONFIG_VALIDA)


@pytest.fixture
def config(ruta):
    # Sin escala, contraste ni binarización: el gris medio llega intacto al motor falso.
    config = cargar_configuracion(ruta)
    return replace(
        config,
        preprocesado=replace(config.preprocesado, escala=1.0, contraste=1.0, binarizacion="ninguna"),
    )


def crear_trabajador(motor=None, crear_capturador=CapturadorFalso):
    motor = motor or MotorFalso({GRIS: "Hello there"})
    trabajador = TrabajadorVistaPrevia(crear_capturador=crear_capturador, crear_motor_ocr=lambda idioma: motor)
    return trabajador, motor


@pytest.fixture
def pestana(app, ruta):
    escritor = EscritorConfig(ruta, retardo_ms=200)
    escritor.veces_guardando = []
    escritor.guardando.connect(lambda: escritor.veces_guardando.append(1))
    trabajador, _ = crear_trabajador(motor=MotorEnHilo("Hello there"))
    pestana = PestanaLectura(escritor, trabajador)
    pestana.cargar(cargar_configuracion(ruta))
    yield pestana
    pestana.detener()
    pestana.close()


# ---- Trabajador (síncrono) ----


def test_procesar_devuelve_texto_e_imagenes(config):
    trabajador, _ = crear_trabajador()

    resultado = trabajador.procesar(config)

    assert resultado.error is None
    assert resultado.lineas == ("Hello there",)
    assert resultado.original.shape == (config.captura.alto, config.captura.ancho, 3)
    assert resultado.procesada.ndim == 2  # escala_grises = true
    assert resultado.ocr_ms >= 0

    en_color = replace(config, preprocesado=replace(config.preprocesado, escala_grises=False))
    assert trabajador.procesar(en_color).procesada.ndim == 3


def test_procesar_con_region_invalida_devuelve_error(config):
    def fallar(_captura):
        raise ErrorCaptura("La región se sale del monitor 1")

    trabajador, _ = crear_trabajador(crear_capturador=fallar)

    resultado = trabajador.procesar(config)

    assert resultado.error == "La región se sale del monitor 1"
    assert resultado.lineas == ()
    assert resultado.original is None


def test_procesar_con_error_de_ocr_conserva_las_imagenes(config):
    class MotorQueFalla(MotorOCR):
        async def reconocer(self, imagen):
            raise ErrorOCR("La imagen mide 12000x900")

    trabajador, _ = crear_trabajador(motor=MotorQueFalla())

    resultado = trabajador.procesar(config)

    assert resultado.error == "La imagen mide 12000x900"
    assert resultado.original is not None and resultado.procesada is not None


def test_procesar_reusa_el_motor_mientras_no_cambie_el_idioma(config):
    creados = []
    trabajador = TrabajadorVistaPrevia(
        crear_capturador=CapturadorFalso,
        crear_motor_ocr=lambda idioma: creados.append(idioma.idioma) or MotorFalso({GRIS: "Hi"}),
    )
    trabajador.procesar(config)
    trabajador.procesar(config)
    trabajador.procesar(replace(config, ocr=replace(config.ocr, idioma="es-MX")))
    assert creados == ["en-US", "es-MX"]


# ---- Controles ----


def test_cargar_no_escribe(pestana, ruta):
    antes = ruta.read_text(encoding="utf-8")
    config = cargar_configuracion(ruta)
    pestana.cargar(replace(config, bucle=replace(config.bucle, intervalo_ms=750)))
    procesar_eventos(400)
    assert pestana.intervalo_ms.value() == 750
    assert pestana._escritor.veces_guardando == []
    assert ruta.read_text(encoding="utf-8") == antes


def test_cambiar_control_escribe(pestana, ruta):
    pestana.escala.setValue(0.5)
    pestana.similitud_repetida.setValue(0.85)
    procesar_eventos(500)
    config = cargar_configuracion(ruta)
    assert config.preprocesado.escala == 0.5
    assert config.bucle.similitud_repetida == 0.85
    assert "escala = 0.5\n" in ruta.read_text(encoding="utf-8")


def test_limites_de_los_controles_son_los_de_la_configuracion(pestana):
    for clave, (minimo, maximo) in {**LIMITES_PREPROCESADO, **LIMITES_BUCLE}.items():
        control = getattr(pestana, clave)
        assert (control.minimum(), control.maximum()) == (minimo, maximo), clave


def test_spinbox_no_escribe_mientras_se_teclea(pestana):
    spinboxes = pestana.findChildren(QAbstractSpinBox)
    assert len(spinboxes) >= 7
    assert all(spinbox.keyboardTracking() is False for spinbox in spinboxes)


def test_umbral_solo_con_binarizacion_umbral(pestana):
    assert not pestana.umbral.isEnabled()  # CONFIG_VALIDA: "otsu"
    pestana.binarizacion.setCurrentIndex(pestana.binarizacion.findData("umbral"))
    assert pestana.umbral.isEnabled()


# ---- Vista previa ----


def test_muestra_el_resultado_como_texto_plano(pestana):
    imagen = np.full((40, 300, 3), GRIS, np.uint8)
    pestana.mostrar_resultado(
        ResultadoVistaPrevia(
            original=imagen, procesada=imagen[:, :, 0], lineas=("<b>Hola</b>",), ocr_ms=34.2, error=None
        )
    )
    assert pestana.texto.toPlainText() == "<b>Hola</b>"
    assert "34 ms" in pestana.medidas.text()
    assert not pestana.imagen_original.pixmap().isNull()
    assert not pestana.imagen_procesada.pixmap().isNull()

    pestana.mostrar_resultado(
        ResultadoVistaPrevia(original=None, procesada=None, lineas=(), ocr_ms=0.0, error="Sin región")
    )
    assert pestana.texto.toPlainText() == "Sin región"
    assert pestana.imagen_original.pixmap().isNull()


def test_vista_previa_solo_corre_visible(app, ruta):
    config = cargar_configuracion(ruta)
    escritor = EscritorConfig(ruta)
    trabajador, _ = crear_trabajador()
    lectura = PestanaLectura(escritor, trabajador)
    pantalla = PestanaPantalla(escritor, [Monitor(numero=1, izquierda=0, arriba=0, ancho=3840, alto=2160)])
    ventana = VentanaAjustes(escritor, config, [("Pantalla", pantalla), ("Lectura", lectura)])
    try:
        ventana.show()
        procesar_eventos(50)
        assert not lectura.temporizador.isActive()  # la pestaña Pantalla está al frente

        ventana.findChild(QTabWidget).setCurrentWidget(lectura)
        procesar_eventos(50)
        assert lectura.temporizador.isActive()
        assert lectura.temporizador.interval() == 1000

        ventana.hide()
        procesar_eventos(50)
        assert not lectura.temporizador.isActive()
    finally:
        lectura.detener()
        ventana.close()


def test_vista_previa_corre_en_otro_hilo(app, ruta):
    escritor = EscritorConfig(ruta)
    motor = MotorEnHilo("Hello there")
    trabajador, _ = crear_trabajador(motor=motor)
    lectura = PestanaLectura(escritor, trabajador)
    lectura.cargar(cargar_configuracion(ruta))
    try:
        lectura.show()
        esperar_qt(lambda: lectura.texto.toPlainText() == "Hello there")
        assert motor.hilos and threading.get_ident() not in motor.hilos
    finally:
        lectura.detener()
        lectura.close()


def test_pedidos_durante_el_ocr_se_juntan_en_uno(app, ruta):
    escritor = EscritorConfig(ruta)
    motor = MotorEnHilo("Hi", espera_s=0.3)
    trabajador, _ = crear_trabajador(motor=motor)
    lectura = PestanaLectura(escritor, trabajador)
    lectura.cargar(cargar_configuracion(ruta))
    try:
        lectura.show()  # primer pedido, en el acto
        lectura.temporizador.stop()  # solo cuentan los pedidos de abajo
        for _ in range(5):
            lectura.pedir_vista_previa()  # p. ej., el usuario mueve un control
        esperar_qt(lambda: motor.llamadas == 2)
        procesar_eventos(600)
        # Uno en curso y uno con los últimos valores; nunca una cola de pedidos viejos.
        assert motor.llamadas == 2
    finally:
        lectura.detener()
        lectura.close()


# ---- Calibrar la lectura ----


class MotorSegunEscala(MotorOCR):
    """Lee bien desde la mitad del tamaño; con menos, cada tamaño se equivoca distinto."""

    def __init__(self, ancho, espera_s=0.0):
        self.ancho = ancho
        self.espera_s = espera_s
        self.llamadas = 0

    async def reconocer(self, imagen):
        self.llamadas += 1
        time.sleep(self.espera_s)
        ancho = imagen.shape[1]
        texto = "<b>Hold</b> the line" if ancho >= self.ancho // 2 else chr(97 + ancho % 26) * 9
        return ResultadoOCR(lineas=(texto,))


@pytest.fixture
def calibrable(app, ruta, monkeypatch):
    monkeypatch.setattr("traductor.calibracion.PAUSA_S", 0)
    guardar_valores(ruta, {"captura": {"ancho": 400, "alto": 60}, "preprocesado": {"escala": 0.25}})
    creadas = []

    def crear(motor=None, visible=True):
        trabajador, _ = crear_trabajador(motor=motor or MotorSegunEscala(400))
        pestana = PestanaLectura(EscritorConfig(ruta, retardo_ms=50), trabajador)
        pestana.cargar(cargar_configuracion(ruta))
        if visible:
            pestana.show()
        creadas.append(pestana)
        return pestana

    yield crear
    for pestana in creadas:
        pestana.detener()
        pestana.close()


def test_calibrar_propone_y_solo_cambia_al_aceptar(calibrable, ruta):
    pestana = calibrable()
    calibrar = pestana.calibrar
    calibrar.boton.click()
    assert not calibrar.boton.isEnabled()
    esperar_qt(lambda: calibrar.propuesta.isVisible())
    assert calibrar.boton.isEnabled()
    assert calibrar.texto_nuevo.text() == "<b>Hold</b> the line"
    assert calibrar.texto_nuevo.textFormat() == Qt.TextFormat.PlainText
    assert calibrar.texto_actual.text() == "w" * 9
    assert "1 ×" in calibrar.ajuste.text()
    procesar_eventos(150)
    assert cargar_configuracion(ruta).preprocesado.escala == 0.25

    calibrar.boton_usar.click()
    procesar_eventos(250)
    preprocesado = cargar_configuracion(ruta).preprocesado
    assert (preprocesado.escala, preprocesado.binarizacion) == (1.0, "ninguna")
    assert pestana.escala.value() == 1.0
    assert not calibrar.propuesta.isVisible()


def test_descartar_la_propuesta_no_cambia_nada(calibrable, ruta):
    pestana = calibrable()
    pestana.calibrar.boton.click()
    esperar_qt(lambda: pestana.calibrar.propuesta.isVisible())
    pestana.calibrar.boton_descartar.click()
    procesar_eventos(150)
    assert not pestana.calibrar.propuesta.isVisible()
    assert cargar_configuracion(ruta).preprocesado.escala == 0.25


def test_calibrar_sin_texto_o_con_error_lo_dice(calibrable):
    class MotorCiego(MotorOCR):
        async def reconocer(self, imagen):
            return ResultadoOCR(lineas=())

    class MotorRoto(MotorOCR):
        async def reconocer(self, imagen):
            raise ErrorOCR("Se cayó el OCR")

    for motor, texto in ((MotorCiego(), "No se leyó ningún texto"), (MotorRoto(), "Se cayó el OCR")):
        calibrar = calibrable(motor).calibrar
        calibrar.boton.click()
        esperar_qt(lambda: texto in calibrar.estado.text())
        assert calibrar.boton.isEnabled() and not calibrar.propuesta.isVisible()


def test_cambiar_la_region_retira_la_propuesta(calibrable):
    pestana = calibrable()
    pestana.calibrar.boton.click()
    esperar_qt(lambda: pestana.calibrar.propuesta.isVisible())
    pestana.usar_captura(replace(pestana.config.captura, izquierda=5))
    assert not pestana.calibrar.propuesta.isVisible()


def test_una_calibracion_de_otra_region_no_se_propone(calibrable):
    pestana = calibrable(MotorSegunEscala(400, espera_s=0.005))
    pestana.calibrar.boton.click()
    pestana.usar_captura(replace(pestana.config.captura, izquierda=5))
    esperar_qt(lambda: pestana.calibrar.boton.isEnabled())
    assert not pestana.calibrar.propuesta.isVisible()
    assert "Presiona otra vez" in pestana.calibrar.estado.text()


def test_cerrar_durante_la_calibracion_no_espera_a_que_termine(calibrable):
    motor = MotorSegunEscala(400, espera_s=0.05)  # entera tardaría más de 5 s
    pestana = calibrable(motor)
    pestana.calibrar.boton.click()
    esperar_qt(lambda: motor.llamadas > 2)
    inicio = time.monotonic()
    pestana.detener()
    assert time.monotonic() - inicio < 1


# ---- Avanzado: el bucle, plegado y con valores por defecto ----


def test_el_bucle_esta_en_avanzado_plegado(pestana):
    assert pestana.contenido_avanzado.isHidden()
    pestana.boton_avanzado.click()
    assert not pestana.contenido_avanzado.isHidden()
    pestana.boton_avanzado.click()
    assert pestana.contenido_avanzado.isHidden()


def test_valores_por_defecto_del_bucle(pestana, ruta):
    pestana.intervalo_ms.setValue(750)
    pestana.min_caracteres.setValue(9)
    procesar_eventos(400)
    pestana.boton_por_defecto.click()
    procesar_eventos(500)
    bucle = cargar_configuracion(ruta).bucle
    assert {clave: getattr(bucle, clave) for clave in BUCLE_POR_DEFECTO} == BUCLE_POR_DEFECTO
    assert pestana.intervalo_ms.value() == BUCLE_POR_DEFECTO["intervalo_ms"]


def etiquetas(widget):
    from PySide6.QtWidgets import QLabel

    return {etiqueta.text() for etiqueta in widget.findChildren(QLabel)}


def test_los_textos_hablan_como_el_jugador(pestana):
    textos = etiquetas(pestana)
    assert {"Blanco y negro", "Capturar cada", "Completo tras", "Cambio para releer",
            "Mínimo de letras", "Actualizar desde"} <= textos
    assert not {"Binarización", "Umbral de cambio", "Similitud repetida"} & textos
    combo = pestana._controles[("preprocesado", "binarizacion")]
    assert [combo.itemText(i) for i in range(combo.count())] == ["No", "Automático", "Con umbral fijo"]


def test_con_rapidocr_se_apaga_lo_que_es_solo_de_windows(pestana, ruta, monkeypatch):
    monkeypatch.setattr("traductor.ui.menu.lectura.instalado", lambda: True)
    pestana.motor.setCurrentIndex(pestana.motor.findData("rapidocr"))
    pestana._escritor.escribir_ya()
    assert cargar_configuracion(ruta).ocr.motor == "rapidocr"
    assert not pestana.grupo_preprocesado.isEnabled()
    assert pestana.calibrar.isHidden() and not pestana.nota_motor.isHidden()
    pestana.motor.setCurrentIndex(pestana.motor.findData("windows"))
    assert pestana.grupo_preprocesado.isEnabled()
    assert not pestana.calibrar.isHidden() and pestana.nota_motor.isHidden()


def test_sin_rapidocr_instalado_dice_como_instalarlo(pestana, monkeypatch):
    monkeypatch.setattr("traductor.ui.menu.lectura.instalado", lambda: False)
    pestana.motor.setCurrentIndex(pestana.motor.findData("rapidocr"))
    assert "instalar_rapidocr.py" in pestana.nota_motor.text()
    assert pestana.grupo_preprocesado.isEnabled()  # lee Windows: sus ajustes cuentan


def test_la_vista_previa_no_prepara_la_imagen_si_el_motor_no_lo_usa(config):
    motor = MotorEnHilo("Hi")
    motor.imagen_cruda = True
    trabajador = TrabajadorVistaPrevia(CapturadorFalso, lambda _config: motor)
    mitad = replace(config, preprocesado=replace(config.preprocesado, escala=0.5))
    resultado = trabajador.procesar(mitad)
    assert resultado.procesada.shape == resultado.original.shape
