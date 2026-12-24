"""Ventana de la zona suelta, el trabajador que la llena y el selector rápido, con Qt real."""

import sys

import numpy as np
import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="solo en Windows")

from PySide6.QtCore import QPoint, QRect, Qt, QTimer  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from tests.ayudantes import CONFIG_VALIDA, escribir_config  # noqa: E402
from tests.conftest import capturar_centro, esperar_qt, procesar_eventos, tiene_fondo_del_overlay  # noqa: E402
from traductor.configuracion import cargar_configuracion, guardar_valores  # noqa: E402
from traductor.ocr import MotorOCR, ResultadoOCR  # noqa: E402
from traductor.traduccion.base import ErrorTraduccion  # noqa: E402
from traductor.ui.selector_region import SelectorRegion  # noqa: E402
from traductor.ui.zona import SIN_TEXTO, TrabajadorZona, VentanaZona, ubicar_junto  # noqa: E402

PANTALLA = QRect(0, 0, 1920, 1080)


@pytest.mark.parametrize(
    ("zona", "esperado"),
    [
        (QRect(400, 100, 600, 200), QPoint(400, 308)),  # debajo
        (QRect(400, 800, 600, 200), QPoint(400, 492)),  # arriba
        (QRect(100, 50, 600, 1000), QPoint(708, 50)),  # a la derecha
        (QRect(1200, 50, 700, 1000), QPoint(692, 50)),  # a la izquierda
        (QRect(1800, 100, 100, 100), QPoint(1420, 208)),  # sin salirse
        (QRect(0, 0, 1920, 1080), QPoint(0, 780)),  # no hay lugar: encima, abajo
    ],
)
def test_ubicar_junto(zona, esperado):
    assert ubicar_junto(zona, 500, 300, PANTALLA) == esperado


@pytest.fixture
def ventana(app):
    ventana = VentanaZona()
    yield ventana
    ventana.close()


def test_se_cierra_con_esc_o_con_un_clic(ventana):
    cierres = []
    ventana.cerrada.connect(lambda: cierres.append(1))
    for cerrar in (
        lambda: QTest.keyClick(ventana, Qt.Key.Key_Escape),
        lambda: QTest.mouseClick(ventana.etiqueta, Qt.MouseButton.LeftButton),
    ):
        ventana.abrir(QRect(100, 100, 400, 100), PANTALLA)
        ventana.poner_texto("Hola")
        assert ventana.isVisible()
        cerrar()
        assert not ventana.isVisible()
    assert cierres == [1, 1]


def test_un_texto_largo_se_desplaza_sin_salirse(ventana):
    ventana.abrir(QRect(100, 100, 400, 100), PANTALLA)
    ventana.poner_texto("Había una vez un rey. " * 400)
    assert PANTALLA.contains(ventana.geometry())
    assert ventana.area.verticalScrollBar().maximum() > 0


def test_la_captura_no_ve_la_ventana(ventana, fondo_distintivo):
    assert ventana.excluida
    ventana.abrir(QRect(200, 200, 400, 100), PANTALLA)
    ventana.poner_texto("Hola " * 40)
    procesar_eventos(150)
    assert not tiene_fondo_del_overlay(capturar_centro(ventana))


# ---- Trabajador ----


class Motor(MotorOCR):
    def __init__(self, lineas):
        self.lineas = lineas

    async def reconocer(self, imagen):
        return ResultadoOCR(self.lineas)


class Traductor:
    nombre = "falso"

    async def traducir(self, texto, contexto=(), hablante=""):
        if "falla" in texto:
            raise ErrorTraduccion("Ollama no responde")
        return f"ES:{texto}"


IMAGEN = np.zeros((20, 100, 3), np.uint8)


@pytest.mark.parametrize(
    ("lineas", "esperado"),
    [
        (("Dear sister,",), "ES:Dear sister,"),
        ((), SIN_TEXTO),
        (("falla",), "No se pudo traducir: Ollama no responde"),
    ],
)
def test_el_trabajador_informa_siempre(app, tmp_path, lineas, esperado):
    config = cargar_configuracion(escribir_config(tmp_path, CONFIG_VALIDA))
    trabajador = TrabajadorZona(lambda _idioma: Motor(lineas), lambda _config: Traductor())
    avisos = []
    for senal in (trabajador.avance, trabajador.fallo):
        senal.connect(avisos.append)
    trabajador.empezar(IMAGEN, config)
    esperar_qt(lambda: avisos)
    assert avisos[-1] == esperado


def test_el_traductor_se_arma_una_vez_por_configuracion(app, tmp_path):
    ruta = escribir_config(tmp_path, CONFIG_VALIDA)
    creados, avisos = [], []
    trabajador = TrabajadorZona(
        lambda _idioma: Motor(("Hi there",)), lambda config: creados.append(1) or Traductor()
    )
    trabajador.avance.connect(avisos.append)

    def pedir(cantidad):
        trabajador.empezar(IMAGEN, cargar_configuracion(ruta))
        esperar_qt(lambda: len(avisos) == cantidad)

    pedir(1)
    pedir(2)
    assert len(creados) == 1
    guardar_valores(ruta, {"perfil": {"activo": "Otro"}})  # otro glosario
    pedir(3)
    assert len(creados) == 2


def test_un_pedido_cancelado_no_avisa(app, tmp_path):
    config = cargar_configuracion(escribir_config(tmp_path, CONFIG_VALIDA))
    trabajador = TrabajadorZona(lambda _idioma: Motor(("Hi there",)), lambda _config: Traductor())
    avisos = []
    trabajador.avance.connect(avisos.append)
    trabajador.empezar(IMAGEN, config)
    trabajador.cancelar()
    procesar_eventos(300)
    assert avisos == []


# ---- Selector rápido ----


def test_el_selector_rapido_termina_al_soltar(app):
    selector = SelectorRegion(np.zeros((400, 800, 3), np.uint8), rapido=True)
    selector.resize(800, 400)
    selector.show()
    QTest.mousePress(selector, Qt.MouseButton.LeftButton, pos=QPoint(100, 100))
    QTest.mouseMove(selector, QPoint(105, 102))
    QTest.mouseRelease(selector, Qt.MouseButton.LeftButton, pos=QPoint(105, 102))
    assert selector.isVisible() and selector.resultado is None  # un clic no es una zona
    QTest.mousePress(selector, Qt.MouseButton.LeftButton, pos=QPoint(100, 100))
    QTest.mouseMove(selector, QPoint(300, 200))
    QTest.mouseRelease(selector, Qt.MouseButton.LeftButton, pos=QPoint(300, 200))
    assert not selector.isVisible()
    assert selector.resultado == QRect(100, 100, 200, 100)


def test_el_selector_no_sale_en_la_captura(app, monkeypatch):
    # En automático el servidor sigue leyendo: debe ver el juego y no la imagen congelada.
    from traductor.captura import listar_monitores
    from traductor.ui import selector_region

    excluidas = []
    monkeypatch.setattr(selector_region, "excluir_de_captura", excluidas.append, raising=False)
    monkeypatch.setattr(SelectorRegion, "showFullScreen", lambda self: QTimer.singleShot(0, self.close))
    selector_region.seleccionar_region(np.zeros((400, 800, 3), np.uint8), listar_monitores()[0], None)
    assert len(excluidas) == 1
