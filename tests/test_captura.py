import pytest

from traductor.captura import ErrorCaptura, Monitor, calcular_region
from traductor.configuracion import ConfigCaptura

MONITOR_SECUNDARIO = Monitor(numero=2, izquierda=1920, arriba=0, ancho=1280, alto=720)


def region(izquierda, arriba, ancho, alto):
    return ConfigCaptura(monitor=2, izquierda=izquierda, arriba=arriba, ancho=ancho, alto=alto)


def test_suma_la_posicion_del_monitor():
    assert calcular_region(region(100, 500, 800, 200), MONITOR_SECUNDARIO) == {
        "left": 2020,
        "top": 500,
        "width": 800,
        "height": 200,
    }


def test_acepta_region_que_llega_justo_al_borde():
    calcular_region(region(0, 0, 1280, 720), MONITOR_SECUNDARIO)


@pytest.mark.parametrize(
    "config",
    [
        region(1000, 0, 281, 100),  # se sale por la derecha
        region(0, 700, 100, 21),  # se sale por abajo
    ],
)
def test_rechaza_region_fuera_del_monitor(config):
    with pytest.raises(ErrorCaptura, match="se sale del monitor 2"):
        calcular_region(config, MONITOR_SECUNDARIO)
