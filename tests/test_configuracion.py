from pathlib import Path

import pytest

from traductor.configuracion import (
    RUTA_PREDETERMINADA,
    ConfigCaptura,
    ErrorConfiguracion,
    cargar_configuracion,
)

CAPTURA_VALIDA = """
[captura]
monitor = 1
izquierda = 10
arriba = 20
ancho = 300
alto = 400
"""


def escribir_config(carpeta: Path, contenido: str) -> Path:
    ruta = carpeta / "config.toml"
    ruta.write_text(contenido, encoding="utf-8")
    return ruta


def test_carga_seccion_captura(tmp_path):
    config = cargar_configuracion(escribir_config(tmp_path, CAPTURA_VALIDA))
    assert config.captura == ConfigCaptura(monitor=1, izquierda=10, arriba=20, ancho=300, alto=400)


def test_acepta_archivo_con_bom(tmp_path):
    ruta = tmp_path / "config.toml"
    ruta.write_text(CAPTURA_VALIDA, encoding="utf-8-sig")
    assert cargar_configuracion(ruta).captura.monitor == 1


def test_config_del_proyecto_es_valida():
    cargar_configuracion(RUTA_PREDETERMINADA)


def test_archivo_inexistente(tmp_path):
    with pytest.raises(ErrorConfiguracion, match="No se encontró"):
        cargar_configuracion(tmp_path / "no_existe.toml")


def test_sintaxis_invalida(tmp_path):
    with pytest.raises(ErrorConfiguracion, match="Error de sintaxis"):
        cargar_configuracion(escribir_config(tmp_path, "[captura\nmonitor = 1"))


def test_falta_seccion(tmp_path):
    with pytest.raises(ErrorConfiguracion, match=r"Falta la sección \[captura\]"):
        cargar_configuracion(escribir_config(tmp_path, "[otra]\nvalor = 1\n"))


def test_falta_valor(tmp_path):
    contenido = CAPTURA_VALIDA.replace("alto = 400\n", "")
    with pytest.raises(ErrorConfiguracion, match="Falta el valor 'alto'"):
        cargar_configuracion(escribir_config(tmp_path, contenido))


@pytest.mark.parametrize("valor", ['"100"', "100.5", "true"])
def test_rechaza_valores_no_enteros(tmp_path, valor):
    contenido = CAPTURA_VALIDA.replace("ancho = 300", f"ancho = {valor}")
    with pytest.raises(ErrorConfiguracion, match="debe ser un número entero"):
        cargar_configuracion(escribir_config(tmp_path, contenido))


@pytest.mark.parametrize(
    "original, invalido",
    [
        ("monitor = 1", "monitor = 0"),
        ("izquierda = 10", "izquierda = -1"),
        ("arriba = 20", "arriba = -5"),
        ("ancho = 300", "ancho = 0"),
        ("alto = 400", "alto = 0"),
    ],
)
def test_rechaza_valores_bajo_el_minimo(tmp_path, original, invalido):
    contenido = CAPTURA_VALIDA.replace(original, invalido)
    with pytest.raises(ErrorConfiguracion, match="debe ser mayor o igual"):
        cargar_configuracion(escribir_config(tmp_path, contenido))
