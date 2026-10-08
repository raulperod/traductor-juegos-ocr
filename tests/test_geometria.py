import pytest

from traductor.ui.geometria import arrastrar, desplazar, manija_en
from traductor.ui.modelo_overlay import Rectangulo

R = Rectangulo(100, 100, 400, 200)
ANCHO, ALTO = 3840, 2160


@pytest.mark.parametrize(
    "punto, esperado",
    [
        ((100, 100), "no"),
        ((500, 300), "se"),
        ((496, 104), "ne"),  # dentro del margen de la esquina
        ((300, 100), "n"),
        ((300, 305), "s"),  # apenas fuera, dentro del margen
        ((100, 200), "o"),
        ((500, 200), "e"),
        ((300, 200), "mover"),
        ((50, 50), None),
        ((520, 200), None),
    ],
)
def test_manija_en_esquina_y_borde(punto, esperado):
    assert manija_en(*punto, R, margen=8) == esperado


def test_arrastrar_mueve():
    assert arrastrar(R, "mover", 10, -5, ANCHO, ALTO) == Rectangulo(110, 95, 400, 200)


def test_arrastrar_esquina_se():
    assert arrastrar(R, "se", 50, 30, ANCHO, ALTO) == Rectangulo(100, 100, 450, 230)


def test_arrastrar_esquina_no_deja_fija_la_opuesta():
    assert arrastrar(R, "no", -20, 10, ANCHO, ALTO) == Rectangulo(80, 110, 420, 190)


def test_arrastrar_borde_o_deja_fijo_el_derecho():
    assert arrastrar(R, "o", 20, 0, ANCHO, ALTO) == Rectangulo(120, 100, 380, 200)


def test_arrastrar_borde_n_ignora_el_desplazamiento_horizontal():
    assert arrastrar(R, "n", 999, -30, ANCHO, ALTO) == Rectangulo(100, 70, 400, 230)


def test_tamano_minimo():
    assert arrastrar(R, "e", -1000, 0, ANCHO, ALTO).ancho == 40
    assert arrastrar(R, "n", 0, 1000, ANCHO, ALTO).alto == 20


def test_no_sale_del_monitor_al_mover():
    assert arrastrar(R, "mover", -500, 0, ANCHO, ALTO).izquierda == 0
    assert arrastrar(R, "mover", 0, 5000, ANCHO, ALTO) == Rectangulo(100, ALTO - 200, 400, 200)


def test_no_sale_del_monitor_al_redimensionar():
    assert arrastrar(R, "se", 9000, 9000, ANCHO, ALTO) == Rectangulo(100, 100, ANCHO - 100, ALTO - 100)
    assert arrastrar(R, "no", -500, -500, ANCHO, ALTO) == Rectangulo(0, 0, 500, 300)


def test_desplazar():
    assert desplazar(R, "derecha", False, ANCHO, ALTO).izquierda == 101
    assert desplazar(R, "abajo", True, ANCHO, ALTO).arriba == 110
    assert desplazar(R, "izquierda", True, ANCHO, ALTO).izquierda == 90
    assert desplazar(R, "arriba", False, ANCHO, ALTO).arriba == 99


def test_desplazar_en_el_borde_no_sale_del_monitor():
    en_el_borde = Rectangulo(ANCHO - 400, 0, 400, 200)
    assert desplazar(en_el_borde, "derecha", True, ANCHO, ALTO) == en_el_borde
    assert desplazar(en_el_borde, "arriba", False, ANCHO, ALTO) == en_el_borde


def test_arrastrar_respeta_un_minimo_propio():
    rect = Rectangulo(100, 100, 300, 200)
    assert arrastrar(rect, "s", 0, -1000, 3840, 2160, alto_minimo=40).alto == 40
    assert arrastrar(rect, "n", 0, 1000, 3840, 2160, alto_minimo=40) == Rectangulo(100, 260, 300, 40)
    assert arrastrar(rect, "e", -1000, 0, 3840, 2160, ancho_minimo=60).ancho == 60
