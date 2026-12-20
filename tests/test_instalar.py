"""Pruebas del instalador de un solo paso (scripts/instalar.py).

Los comandos no se ejecutan: un ejecutor falso los anota y devuelve el código que
se le pida. La instalación real se verifica corriendo el script en una copia limpia.
"""

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from scripts.instalar import (
    MODELO_POR_DEFECTO,
    Instalador,
    ollama_responde,
    preguntar,
    version_compatible,
)


@pytest.mark.parametrize(
    ("version", "esperado"),
    [((3, 12, 0), True), ((3, 12, 9), True), ((3, 11, 9), False), ((3, 13, 1), False), ((3, 14, 0), False)],
)
def test_solo_acepta_python_3_12(version, esperado):
    assert version_compatible(version) is esperado


@pytest.mark.parametrize(("respuesta", "esperado"), [("", True), ("s", True), ("S", True), ("sí", True), ("n", False), ("No", False)])
def test_preguntar_por_defecto_es_si(respuesta, esperado):
    assert preguntar("¿Seguir?", si_a_todo=False, entrada=lambda _: respuesta) is esperado


def test_con_si_a_todo_no_pregunta():
    def no_llamar(_):
        raise AssertionError("no debía preguntar")

    assert preguntar("¿Seguir?", si_a_todo=True, entrada=no_llamar) is True


def test_sin_teclado_contesta_que_si():
    def sin_entrada(_):
        raise EOFError

    assert preguntar("¿Seguir?", si_a_todo=False, entrada=sin_entrada) is True


@pytest.fixture
def ollama_falso():
    class Manejador(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"models": []}')

        def log_message(self, *_):
            pass

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{servidor.server_address[1]}"
    servidor.shutdown()
    servidor.server_close()


def test_detecta_ollama_si_responde(ollama_falso):
    assert ollama_responde(ollama_falso) is True


def test_sin_ollama_no_lo_detecta():
    assert ollama_responde("http://127.0.0.1:9", espera_s=0.5) is False


MARCAS = ("venv", "pip", "configuracion", "instalar_modelo_argos", "ocr", "instalar_hy_mt", "crear_acceso_directo")


class EjecutorFalso:
    """Anota cada comando; devuelve 1 a los pasos nombrados en `fallan`."""

    def __init__(self, fallan=()):
        self.comandos = []
        self.fallan = fallan
        self.raiz = ""

    def paso(self, comando):
        """Qué hace el comando (el script o el módulo que corre), sin el ejecutable ni la
        carpeta del proyecto (la de pytest lleva el nombre de la prueba)."""
        texto = " ".join(str(parte) for parte in comando[1:]).replace(self.raiz, "")
        return next((marca for marca in MARCAS if marca in texto), None)

    def __call__(self, comando):
        self.comandos.append(comando)
        return 1 if self.paso(comando) in self.fallan else 0

    def nombres(self):
        return [self.paso(comando) for comando in self.comandos]


def crear_instalador(tmp_path, ejecutor, respuestas="", ollama=True, con_venv=False, modelo=MODELO_POR_DEFECTO):
    if con_venv:
        python = tmp_path / ".venv" / "Scripts" / "python.exe"
        python.parent.mkdir(parents=True)
        python.write_bytes(b"")
    ejecutor.raiz = str(tmp_path)
    respuestas = iter(respuestas)
    return Instalador(
        raiz=tmp_path,
        ejecutor=ejecutor,
        si_a_todo=False,
        entrada=lambda _: next(respuestas, ""),
        detectar_ollama=lambda _url: ollama,
        modelo_ollama=lambda: modelo,
        salida=lambda *_: None,
    )


def test_instala_todo_en_orden(tmp_path):
    ejecutor = EjecutorFalso()
    assert crear_instalador(tmp_path, ejecutor).ejecutar() == 0
    assert ejecutor.nombres() == [
        "venv", "pip", "configuracion", "instalar_modelo_argos", "ocr", "instalar_hy_mt", "crear_acceso_directo",
    ]


def test_no_vuelve_a_crear_el_entorno(tmp_path):
    ejecutor = EjecutorFalso()
    crear_instalador(tmp_path, ejecutor, con_venv=True).ejecutar()
    assert "venv" not in ejecutor.nombres()
    assert ejecutor.nombres()[0] == "pip"


def test_los_pasos_corren_con_el_python_del_entorno(tmp_path):
    ejecutor = EjecutorFalso()
    crear_instalador(tmp_path, ejecutor).ejecutar()
    python_venv = tmp_path / ".venv" / "Scripts" / "python.exe"
    assert all(comando[0] == python_venv for comando in ejecutor.comandos[1:])


def test_si_falla_pip_se_detiene(tmp_path):
    ejecutor = EjecutorFalso(fallan=("pip",))
    assert crear_instalador(tmp_path, ejecutor).ejecutar() == 1
    assert ejecutor.nombres() == ["venv", "pip"]


def test_sin_ocr_en_ingles_sigue_y_lo_reporta(tmp_path):
    ejecutor = EjecutorFalso(fallan=("ocr",))
    instalador = crear_instalador(tmp_path, ejecutor)
    assert instalador.ejecutar() == 1
    assert ejecutor.nombres()[-2:] == ["instalar_hy_mt", "crear_acceso_directo"]
    assert any("OCR" in pendiente for pendiente in instalador.pendientes)


def test_contestar_que_no_salta_el_modelo_y_el_acceso_directo(tmp_path):
    ejecutor = EjecutorFalso()
    crear_instalador(tmp_path, ejecutor, respuestas=["n", "n"]).ejecutar()
    assert "instalar_hy_mt" not in ejecutor.nombres()
    assert "crear_acceso_directo" not in ejecutor.nombres()


def test_sin_ollama_no_instala_el_modelo_y_dice_como_instalarlo(tmp_path):
    ejecutor = EjecutorFalso()
    instalador = crear_instalador(tmp_path, ejecutor, ollama=False)
    assert instalador.ejecutar() == 0
    assert "instalar_hy_mt" not in ejecutor.nombres()
    assert any("winget install Ollama.Ollama" in nota for nota in instalador.notas)


def test_con_un_modelo_que_no_es_hy_mt_indica_ollama_pull(tmp_path):
    ejecutor = EjecutorFalso()
    instalador = crear_instalador(tmp_path, ejecutor, modelo="gemma2:9b")
    instalador.ejecutar()
    assert "instalar_hy_mt" not in ejecutor.nombres()
    assert any("ollama pull gemma2:9b" in nota for nota in instalador.notas)


def test_instala_el_modelo_de_la_configuracion(tmp_path):
    ejecutor = EjecutorFalso()
    crear_instalador(tmp_path, ejecutor, modelo="hy-mt3:7b").ejecutar()
    comando = next(c for c in ejecutor.comandos if "instalar_hy_mt" in " ".join(map(str, c)))
    assert comando[-2:] == ["--modelo", "hy-mt3:7b"]


def test_el_resumen_incluye_el_entorno_creado(tmp_path):
    instalador = crear_instalador(tmp_path, EjecutorFalso())
    instalador.ejecutar()
    assert instalador.listo[0] == "Entorno virtual (.venv)"


def test_sin_acceso_directo_el_resumen_no_lo_menciona(tmp_path):
    lineas = []
    instalador = crear_instalador(tmp_path, EjecutorFalso(), respuestas=["s", "n"])
    instalador._salida = lambda *partes: lineas.append(" ".join(map(str, partes)))
    instalador.ejecutar()
    final = "\n".join(lineas)
    assert "iniciar_servidor.py" in final
    assert "acceso directo" not in final.split("== Resumen ==")[1]


def test_los_mensajes_salen_al_momento(capsys):
    from scripts.instalar import escribir

    escribir("hola")
    assert capsys.readouterr().out == "hola\n"
