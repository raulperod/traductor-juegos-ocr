"""Pruebas de la pestaña Lectura y su vista previa del OCR, con Qt real y fuentes falsas."""

import sys
import threading
import time
from dataclasses import replace

import numpy as np
import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="solo en Windows")

from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent, QKeySequence  # noqa: E402
from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QTabWidget  # noqa: E402

from tests.ayudantes import CONFIG_VALIDA, escribir_config  # noqa: E402
from tests.conftest import esperar_qt, procesar_eventos  # noqa: E402
from tests.test_bucle import MotorFalso  # noqa: E402
from traductor.captura import ErrorCaptura, Monitor  # noqa: E402
from traductor.configuracion import (  # noqa: E402
    LIMITES_BUCLE,
    LIMITES_PREPROCESADO,
    cargar_configuracion,
)
from traductor.ocr import ErrorOCR, ResultadoOCR  # noqa: E402
from traductor.ui.menu.escritor import EscritorConfig  # noqa: E402
from traductor.ui.menu.lectura import (  # noqa: E402
    PestanaLectura,
    ResultadoVistaPrevia,
    TrabajadorVistaPrevia,
    texto_de_secuencia,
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


class MotorEnHilo:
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
    class MotorQueFalla:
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
        crear_motor_ocr=lambda idioma: creados.append(idioma) or MotorFalso({GRIS: "Hi"}),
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


# ---- Grupo Modo: automático/manual, atajo y barrita ----


def test_el_grupo_modo_escribe_modo_y_barra(pestana, ruta):
    pestana.modo.setCurrentIndex(pestana.modo.findData("manual"))
    pestana.barra.setChecked(False)
    procesar_eventos(500)
    control = cargar_configuracion(ruta).control
    assert (control.modo, control.barra) == ("manual", False)


def test_un_atajo_valido_se_escribe_normalizado(pestana, ruta):
    avisos = []
    pestana.aviso_atajo.connect(avisos.append)
    pestana.atajo.setKeySequence(QKeySequence("Ctrl+Shift+T"))
    pestana.atajo.editingFinished.emit()
    procesar_eventos(500)
    assert cargar_configuracion(ruta).control.atajo == "Ctrl+Shift+T"
    assert avisos == [None]


def test_un_atajo_invalido_avisa_y_no_se_escribe(pestana, ruta):
    avisos = []
    pestana.aviso_atajo.connect(avisos.append)
    pestana.atajo.setKeySequence(QKeySequence("T"))
    pestana.atajo.editingFinished.emit()
    procesar_eventos(500)
    assert "Atajo no válido" in avisos[-1]
    assert cargar_configuracion(ruta).control.atajo == "F9"
    assert texto_de_secuencia(pestana.atajo.keySequence()) == "F9"  # vuelve al vigente


def test_cargar_muestra_el_atajo(pestana, ruta):
    config = cargar_configuracion(ruta)
    pestana.cargar(replace(config, control=replace(config.control, atajo="Win+F12")))
    assert texto_de_secuencia(pestana.atajo.keySequence()) == "Win+F12"


def test_texto_de_secuencia_usa_win():
    assert texto_de_secuencia(QKeySequence("Meta+F12")) == "Win+F12"
    assert texto_de_secuencia(QKeySequence("Alt+Ctrl+F9")) == "Ctrl+Alt+F9"


def test_mostrar_modo_no_escribe(pestana, ruta):
    antes = ruta.read_text(encoding="utf-8")
    pestana.mostrar_modo("manual")
    procesar_eventos(400)
    assert pestana.modo.currentData() == "manual"
    assert ruta.read_text(encoding="utf-8") == antes


def pulsar(campo, tecla, modificadores, virtual: int, texto: str = "") -> None:
    """Una tecla como la manda Windows: el código de Qt y el código virtual (la tecla física)."""
    for tipo in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        QApplication.sendEvent(campo, QKeyEvent(tipo, tecla, modificadores, 0, virtual, 0, texto))


def test_salir_del_campo_sin_cambiar_el_atajo_no_avisa(pestana):
    # Un clic en el campo y afuera no debe borrar un aviso vigente ("ya lo usa otro programa").
    avisos = []
    pestana.aviso_atajo.connect(avisos.append)
    pestana.atajo.editingFinished.emit()
    assert avisos == []


def test_el_atajo_se_graba_con_la_tecla_fisica(pestana, ruta):
    # Ctrl+Shift+5 en un teclado español: Qt lo llama "Ctrl+Shift+%".
    ctrl_shift = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
    pulsar(pestana.atajo, Qt.Key.Key_Percent, ctrl_shift, 0x35)
    procesar_eventos(500)
    assert cargar_configuracion(ruta).control.atajo == "Ctrl+Shift+5"
    assert texto_de_secuencia(pestana.atajo.keySequence()) == "Ctrl+Shift+5"


def test_el_atajo_con_win_y_una_f(pestana, ruta):
    pulsar(pestana.atajo, Qt.Key.Key_F12, Qt.KeyboardModifier.MetaModifier, 0x7B)
    procesar_eventos(500)
    assert cargar_configuracion(ruta).control.atajo == "Win+F12"
