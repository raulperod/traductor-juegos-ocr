"""Pruebas de los avisos al usuario, con y sin consola (pythonw.exe no tiene)."""

import io
import sys

import pytest

from traductor import avisos


@pytest.fixture(autouse=True)
def salidas_restauradas(monkeypatch):
    # ejecutar_con_avisos puede reemplazar sys.stdout/sys.stderr; monkeypatch los restaura.
    monkeypatch.setattr(sys, "stdout", sys.stdout)
    monkeypatch.setattr(sys, "stderr", sys.stderr)
    monkeypatch.setattr(avisos, "_sin_consola", False, raising=False)


@pytest.fixture
def ventanas(monkeypatch):
    mostradas = []
    monkeypatch.setattr(avisos, "mostrar_ventana", mostradas.append)
    return mostradas


def test_con_consola_el_aviso_se_imprime(ventanas, capsys):
    avisos.avisar("Error: puerto ocupado")
    assert capsys.readouterr().err == "Error: puerto ocupado\n"
    assert ventanas == []


def test_sin_consola_el_aviso_va_a_una_ventana(ventanas, monkeypatch):
    monkeypatch.setattr(sys, "stderr", None)
    avisos.avisar("Error: puerto ocupado")
    assert ventanas == ["Error: puerto ocupado"]


def test_sin_consola_un_error_inesperado_se_muestra_y_no_se_pierde(ventanas, monkeypatch):
    monkeypatch.setattr(sys, "stderr", None)
    assert avisos.ejecutar_con_avisos(lambda: 1 / 0) == 1
    assert ventanas == ["Error inesperado: division by zero"]


def test_con_consola_un_error_inesperado_sigue_con_su_traceback(ventanas):
    with pytest.raises(ZeroDivisionError):
        avisos.ejecutar_con_avisos(lambda: 1 / 0)
    assert ventanas == []


def test_ejecutar_con_avisos_devuelve_el_codigo_de_salida(ventanas):
    assert avisos.ejecutar_con_avisos(lambda: 0) == 0


def test_sin_consola_las_bibliotecas_pueden_escribir_en_la_salida(ventanas, monkeypatch):
    # uvicorn consulta sys.stdout.isatty() al configurar sus registros: con pythonw.exe
    # (acceso directo) sys.stdout es None y el traductor no arrancaba.
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)

    def principal():
        sys.stdout.isatty()
        print("sin consola nadie lo ve")
        avisos.avisar("Error: algo")
        return 0

    assert avisos.ejecutar_con_avisos(principal) == 0
    assert ventanas == ["Error: algo"]


def test_una_salida_redirigida_sin_un_caracter_no_hace_caer_el_programa(ventanas, monkeypatch):
    # Con la salida redirigida a un archivo, Windows usa cp1252, que no tiene "▼":
    # print() lanzaba UnicodeEncodeError, el panel se cerraba y con él el traductor.
    # Python abre así una salida redirigida (stdout con "surrogateescape", que también
    # falla con "▼"); stderr con errores estrictos cubre cualquier otra salida.
    salidas = {}
    for nombre, errores in (("stdout", "surrogateescape"), ("stderr", "strict")):
        salidas[nombre] = io.BytesIO()
        texto = io.TextIOWrapper(salidas[nombre], encoding="cp1252", errors=errores, newline="\n")
        monkeypatch.setattr(sys, nombre, texto)

    def principal():
        print("Panel activo: ícono ▼ en la bandeja")
        avisos.avisar("El panel ya está abierto (ícono ▼ en la bandeja).")
        return 0

    assert avisos.ejecutar_con_avisos(principal) == 0
    sys.stdout.flush()
    sys.stderr.flush()
    assert salidas["stdout"].getvalue().decode("cp1252") == "Panel activo: ícono ? en la bandeja\n"
    assert salidas["stderr"].getvalue().decode("cp1252") == "El panel ya está abierto (ícono ? en la bandeja).\n"
    assert ventanas == []

