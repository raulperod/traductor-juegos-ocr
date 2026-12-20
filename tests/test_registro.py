"""Pruebas del registro en archivo (traductor/registro.py)."""

import logging
import sys
import threading

import pytest

import traductor
from traductor import avisos, registro


@pytest.fixture(autouse=True)
def restablecer():
    yield
    registro.restablecer_registro()


def leer(ruta):
    for manejador in logging.getLogger().handlers:
        manejador.flush()
    return ruta.read_text(encoding="utf-8")


def test_crea_el_archivo_del_proceso_y_escribe_en_el(tmp_path):
    ruta = registro.configurar_registro("servidor", tmp_path, consola=False)
    assert ruta == tmp_path / "servidor.log"
    logging.getLogger("traductor.prueba").warning("algo falló")
    texto = leer(ruta)
    assert "WARNING traductor.prueba: algo falló" in texto


def test_la_primera_linea_dice_las_versiones(tmp_path):
    ruta = registro.configurar_registro("panel", tmp_path, consola=False)
    primera = leer(ruta).splitlines()[0]
    assert "Python" in primera and "Windows" in primera
    assert f"traductor {traductor.__version__}" in primera


def test_guarda_info_del_traductor_pero_solo_advertencias_de_bibliotecas(tmp_path):
    ruta = registro.configurar_registro("servidor", tmp_path, consola=False)
    logging.getLogger("traductor.servidor").info("captura en marcha")
    logging.getLogger("biblioteca.cualquiera").info("ruido de la biblioteca")
    logging.getLogger("biblioteca.cualquiera").warning("aviso de la biblioteca")
    texto = leer(ruta)
    assert "captura en marcha" in texto
    assert "ruido de la biblioteca" not in texto
    assert "aviso de la biblioteca" in texto


def test_configurar_dos_veces_no_duplica_las_lineas(tmp_path):
    registro.configurar_registro("servidor", tmp_path, consola=False)
    ruta = registro.configurar_registro("servidor", tmp_path, consola=False)
    logging.getLogger("traductor.prueba").warning("una sola vez")
    assert leer(ruta).count("una sola vez") == 1


def test_recicla_el_archivo_al_pasar_del_tamano(tmp_path, monkeypatch):
    monkeypatch.setattr(registro, "TAMANO_MAXIMO", 2000)
    ruta = registro.configurar_registro("servidor", tmp_path, consola=False)
    for numero in range(100):
        logging.getLogger("traductor.prueba").warning("línea de relleno %03d", numero)
    leer(ruta)
    assert (tmp_path / "servidor.log.1").exists()
    assert not (tmp_path / f"servidor.log.{registro.COPIAS + 1}").exists()
    assert ruta.stat().st_size <= 2000


def test_un_error_no_capturado_queda_con_su_traceback(tmp_path):
    ruta = registro.configurar_registro("panel", tmp_path, consola=False)
    try:
        raise ValueError("se rompió el slot")
    except ValueError:
        sys.excepthook(*sys.exc_info())
    texto = leer(ruta)
    assert "se rompió el slot" in texto
    assert "Traceback" in texto


# El gancho le pasa el error al anterior, que en las pruebas es el de pytest y avisa.
@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_un_error_en_un_hilo_queda_en_el_registro(tmp_path):
    ruta = registro.configurar_registro("panel", tmp_path, consola=False)

    def fallar():
        raise RuntimeError("falló la consulta a Ollama")

    hilo = threading.Thread(target=fallar)
    hilo.start()
    hilo.join()
    texto = leer(ruta)
    assert "falló la consulta a Ollama" in texto
    assert "Traceback" in texto


def test_restablecer_devuelve_los_ganchos_originales(tmp_path):
    original_sys, original_hilos = sys.excepthook, threading.excepthook
    registro.configurar_registro("panel", tmp_path, consola=False)
    registro.restablecer_registro()
    assert sys.excepthook is original_sys
    assert threading.excepthook is original_hilos
    assert registro.archivo_actual() is None


def test_ejecutar_con_avisos_registra_el_error_y_lo_dice_en_la_ventana(tmp_path, monkeypatch):
    ruta = registro.configurar_registro("servidor", tmp_path, consola=False)
    ventanas = []
    monkeypatch.setattr(avisos, "hay_consola", lambda: False)
    monkeypatch.setattr(avisos, "mostrar_ventana", ventanas.append)
    monkeypatch.setattr(avisos, "preparar_salidas", lambda: None)

    def principal():
        raise KeyError("config rara")

    assert avisos.ejecutar_con_avisos(principal) == 1
    assert "config rara" in leer(ruta) and "Traceback" in leer(ruta)
    assert str(ruta) in ventanas[0]
