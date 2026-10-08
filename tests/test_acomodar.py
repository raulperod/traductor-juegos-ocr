"""Pruebas del modo "Acomodar en pantalla" con ventanas Qt reales (menos de 1 s cada una)."""

import sys
from dataclasses import replace

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="solo en Windows")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from tests.ayudantes import CONFIG_VALIDA, escribir_config  # noqa: E402
from tests.conftest import capturar_centro, procesar_eventos, tiene_fondo_del_overlay  # noqa: E402
from traductor.captura import buscar_monitor  # noqa: E402
from traductor.configuracion import cargar_configuracion, guardar_valores  # noqa: E402
from traductor.ui import acomodar as modulo_acomodar  # noqa: E402
from traductor.ui.acomodar import ModoAcomodar  # noqa: E402
from traductor.ui.menu.escritor import EscritorConfig  # noqa: E402
from traductor.ui.modelo_overlay import Rectangulo, Vista  # noqa: E402

VISTA = Vista(traduccion="¡Bienvenido, viajero!", original="Welcome, traveler!", pendiente=False)


@pytest.fixture
def ruta(tmp_path):
    return escribir_config(tmp_path, CONFIG_VALIDA)


def crear_modo(ruta, **overlay):
    # Como en el uso real, el archivo y la configuración del modo coinciden.
    guardar_valores(ruta, {"overlay": {"opacidad_fondo": 1.0, **overlay}})
    config = cargar_configuracion(ruta)
    modo = ModoAcomodar(config, buscar_monitor(1), VISTA, EscritorConfig(ruta))
    modo.resultados = []
    modo.terminado.connect(modo.resultados.append)
    return modo


@pytest.fixture
def modo_encima(app, ruta):
    modo = crear_modo(ruta, posicion="encima_de_region", alto=200)
    assert modo.abrir()
    yield modo
    modo.cancelar()


def test_sobre_la_region_hay_un_solo_marco(app, ruta):
    modo = crear_modo(ruta)  # CONFIG_VALIDA: "sobre_region"
    try:
        assert modo.abrir()
        assert modo.marco_overlay is None
        assert modo.marco_region.isVisible()
    finally:
        modo.cancelar()


def test_flechas_mueven_el_marco_seleccionado(modo_encima):
    marco = modo_encima.marco_region
    inicial = marco.rectangulo
    QTest.keyClick(marco, Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier)
    QTest.keyClick(marco, Qt.Key.Key_Down)
    assert marco.rectangulo == replace(inicial, izquierda=inicial.izquierda + 10, arriba=inicial.arriba + 1)


def test_arrastrar_con_el_mouse_convierte_a_pixeles_fisicos(modo_encima):
    marco = modo_encima.marco_region
    inicial = marco.rectangulo
    escala = marco.screen().devicePixelRatio()
    centro = marco.rect_logico().center() - marco.geometry().topLeft()
    QTest.mousePress(marco, Qt.MouseButton.LeftButton, pos=centro)
    QTest.mouseMove(marco, centro + QPoint(10, 5))
    QTest.mouseRelease(marco, Qt.MouseButton.LeftButton, pos=centro + QPoint(10, 5))
    assert marco.rectangulo.izquierda == inicial.izquierda + round(10 * escala)
    assert marco.rectangulo.arriba == inicial.arriba + round(5 * escala)


def test_el_overlay_sigue_a_la_region_mientras_no_se_mueva(modo_encima):
    region = modo_encima.marco_region
    QTest.keyClick(region, Qt.Key.Key_Down, Qt.KeyboardModifier.ShiftModifier)
    procesar_eventos(50)
    overlay = modo_encima.marco_overlay.rectangulo
    # "encima_de_region": el overlay termina donde empieza la región (o queda en el borde).
    assert overlay.izquierda == region.rectangulo.izquierda
    assert overlay.arriba == max(0, region.rectangulo.arriba - overlay.alto)


def test_guardar_escribe_region_y_overlay_personalizado(modo_encima, ruta):
    QTest.keyClick(modo_encima.marco_region, Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier)
    overlay = modo_encima.marco_overlay
    for _ in range(3):
        QTest.keyClick(overlay, Qt.Key.Key_Down, Qt.KeyboardModifier.ShiftModifier)
    rect_overlay, rect_region = overlay.rectangulo, modo_encima.marco_region.rectangulo
    modo_encima.guardar()

    config = cargar_configuracion(ruta)
    assert (config.captura.izquierda, config.captura.arriba) == (rect_region.izquierda, rect_region.arriba)
    assert config.overlay.posicion == "personalizada"
    assert Rectangulo(
        config.overlay.izquierda, config.overlay.arriba, config.overlay.ancho, config.overlay.alto
    ) == rect_overlay
    assert modo_encima.resultados == [True]
    assert modo_encima.config_resultante.overlay.posicion == "personalizada"


def test_guardar_sin_mover_el_overlay_no_lo_vuelve_personalizado(modo_encima, ruta):
    QTest.keyClick(modo_encima.marco_region, Qt.Key.Key_Right)
    modo_encima.guardar()
    config = cargar_configuracion(ruta)
    assert config.captura.izquierda == 11
    assert config.overlay.posicion == "encima_de_region"


def test_cancelar_no_escribe(modo_encima, ruta):
    antes = ruta.read_text(encoding="utf-8")
    QTest.keyClick(modo_encima.marco_region, Qt.Key.Key_Right)
    modo_encima.cancelar()
    assert ruta.read_text(encoding="utf-8") == antes
    assert modo_encima.resultados == [False]
    assert not modo_encima.marco_region.isVisible()


def test_enter_guarda_y_esc_cancela(app, ruta):
    modo = crear_modo(ruta, posicion="encima_de_region")
    assert modo.abrir()
    QTest.keyClick(modo.marco_region, Qt.Key.Key_Return)
    assert modo.resultados == [True]

    otro = crear_modo(ruta, posicion="encima_de_region")
    assert otro.abrir()
    QTest.keyClick(otro.marco_overlay, Qt.Key.Key_Escape)
    assert otro.resultados == [False]


@pytest.mark.usefixtures("fondo_distintivo")
def test_marcos_no_aparecen_en_la_captura(modo_encima):
    procesar_eventos(400)
    assert not tiene_fondo_del_overlay(capturar_centro(modo_encima.marco_overlay))


def test_no_abre_si_no_se_puede_excluir(app, ruta, monkeypatch):
    monkeypatch.setattr(modulo_acomodar, "excluir_de_captura", lambda ventana: False)
    modo = crear_modo(ruta, posicion="encima_de_region")
    assert modo.abrir() is False
    assert not modo.marco_region.isVisible()
    assert not modo.marco_overlay.isVisible()


def test_achicar_el_overlay_no_baja_del_alto_que_acepta_config(modo_encima, ruta):
    # [overlay].alto exige al menos 40 px: un marco más bajo hacía fallar todo el guardado.
    marco = modo_encima.marco_overlay
    borde = QPoint(marco.width() // 2, marco.height() - 1)
    QTest.mousePress(marco, Qt.MouseButton.LeftButton, pos=borde)
    QTest.mouseMove(marco, borde - QPoint(0, marco.height() * 2))
    QTest.mouseRelease(marco, Qt.MouseButton.LeftButton, pos=borde - QPoint(0, marco.height() * 2))
    assert marco.rectangulo.alto == 40

    modo_encima.guardar()
    overlay = cargar_configuracion(ruta).overlay
    assert (overlay.posicion, overlay.alto) == ("personalizada", 40)
