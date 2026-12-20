"""Pruebas del acceso directo que abre el traductor sin consola."""

import os
import struct
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="solo en Windows")

from scripts.crear_acceso_directo import (  # noqa: E402
    RAIZ,
    TAMANOS_ICONO,
    carpetas_destino,
    crear_acceso_directo,
    datos_del_acceso,
    escribir_icono,
)


def leer_acceso(ruta: Path) -> list[str]:
    """Destino, argumentos, carpeta de inicio e ícono del .lnk, leídos por Windows."""
    script = (
        "$a = (New-Object -ComObject WScript.Shell).CreateShortcut($env:TRADUCTOR_LNK); "
        "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
        "$a.TargetPath; $a.Arguments; $a.WorkingDirectory; $a.IconLocation"
    )
    salida = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        check=True,
        env={**os.environ, "TRADUCTOR_LNK": str(ruta)},
    )
    return salida.stdout.decode("utf-8").splitlines()


def test_datos_del_acceso_abren_iniciar_servidor_con_pythonw():
    datos = datos_del_acceso()
    assert datos.objetivo.name == "pythonw.exe"  # sin consola
    assert datos.objetivo.exists()
    assert datos.argumentos == f'"{datos.carpeta / "scripts" / "iniciar_servidor.py"}"'
    assert (datos.carpeta / "config.ejemplo.toml").exists()


def test_los_destinos_son_escritorio_inicio_y_la_carpeta_del_proyecto():
    destinos = carpetas_destino()
    assert len(destinos) == 3
    assert destinos[-1] == RAIZ
    assert all(carpeta.is_dir() for carpeta in destinos)


def test_crea_el_acceso_directo(tmp_path):
    destino = tmp_path / "Traductor de diálogos.lnk"
    icono = tmp_path / "traductor.ico"
    icono.write_bytes(b"")
    objetivo = Path(sys.executable).with_name("pythonw.exe")
    crear_acceso_directo(destino, objetivo, '"C:\\x y\\iniciar_servidor.py"', tmp_path, icono, "Prueba")
    assert leer_acceso(destino) == [
        str(objetivo),
        '"C:\\x y\\iniciar_servidor.py"',
        str(tmp_path),
        f"{icono},0",
    ]


def test_termina_bien_con_la_salida_redirigida(tmp_path):
    # Con la salida en un pipe Windows usa cp1252, sin "▼": el mensaje final lanzaba
    # UnicodeEncodeError y el script terminaba con error después de crear los accesos.
    programa = (
        "import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
        "import scripts.crear_acceso_directo as m; carpeta = Path(sys.argv[2]); "
        "m.carpetas_destino = lambda: [carpeta]; m.RUTA_ICONO = carpeta / 'traductor.ico'; "
        "sys.exit(m.main())"
    )
    entorno = {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING", "PYTHONUTF8")}
    resultado = subprocess.run(
        [sys.executable, "-c", programa, str(RAIZ), str(tmp_path)],
        capture_output=True,
        env=entorno,
    )
    assert resultado.returncode == 0, resultado.stderr.decode("cp1252", errors="replace")
    assert (tmp_path / "Traductor de diálogos.lnk").exists()
    assert b"Dale doble clic" in resultado.stdout


def test_escribe_un_icono_con_varios_tamanos(app, tmp_path):
    ruta = tmp_path / "traductor.ico"
    escribir_icono(ruta)
    datos = ruta.read_bytes()
    reservado, tipo, cantidad = struct.unpack_from("<HHH", datos)
    assert (reservado, tipo, cantidad) == (0, 1, len(TAMANOS_ICONO))
    for indice, lado in enumerate(TAMANOS_ICONO):
        ancho, alto, *_, largo, inicio = struct.unpack_from("<BBBBHHII", datos, 6 + 16 * indice)
        assert (ancho, alto) == (lado % 256, lado % 256)  # 0 significa 256
        assert datos[inicio : inicio + 8] == b"\x89PNG\r\n\x1a\n"
        assert inicio + largo <= len(datos)
