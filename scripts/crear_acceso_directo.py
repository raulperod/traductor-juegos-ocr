"""Crea el acceso directo "Traductor de diálogos" en el escritorio, en el menú Inicio
y en la carpeta del proyecto.

El acceso directo abre el traductor (scripts/iniciar_servidor.py) con el
pythonw.exe del entorno virtual, sin ventana de consola: aparece el ícono ▼ en
la bandeja y "Salir" en ese ícono cierra todo. Si algo falla al arrancar, se
muestra en una ventana de aviso.

El ícono se genera en traductor.ico (junto a config.toml) a partir del mismo ▼.
Los accesos guardan rutas absolutas (por eso el de la carpeta del proyecto no va
en git): si mueves la carpeta o recreas el entorno virtual, vuelve a ejecutar
este script.

Uso (con el entorno virtual activado):
    python scripts/crear_acceso_directo.py
"""

from __future__ import annotations

import os
import struct
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))  # permite ejecutar el script sin instalar el paquete

from PySide6.QtCore import QBuffer, QByteArray, QIODevice  # noqa: E402
from PySide6.QtGui import QGuiApplication, QPixmap  # noqa: E402

from traductor.avisos import preparar_salidas  # noqa: E402
from traductor.ui.overlay import pintar_icono  # noqa: E402

NOMBRE = "Traductor de diálogos"
DESCRIPCION = "Lee los diálogos del juego, los traduce al español y los muestra"
RUTA_ICONO = RAIZ / "traductor.ico"
TAMANOS_ICONO = (16, 24, 32, 48, 64, 128, 256)

# Los valores llegan por variables de entorno: así no hay que escapar comillas ni espacios.
_SCRIPT_ACCESO = (
    "$a = (New-Object -ComObject WScript.Shell).CreateShortcut($env:ACCESO_RUTA); "
    "$a.TargetPath = $env:ACCESO_OBJETIVO; "
    "$a.Arguments = $env:ACCESO_ARGUMENTOS; "
    "$a.WorkingDirectory = $env:ACCESO_CARPETA; "
    "$a.IconLocation = $env:ACCESO_ICONO + ',0'; "
    "$a.Description = $env:ACCESO_DESCRIPCION; "
    "$a.Save()"
)
_SCRIPT_CARPETAS = (
    "[Environment]::GetFolderPath('Desktop'); [Environment]::GetFolderPath('Programs')"
)


class ErrorAcceso(Exception):
    pass


@dataclass(frozen=True)
class DatosAcceso:
    objetivo: Path
    """pythonw.exe: el Python sin consola."""
    argumentos: str
    carpeta: Path
    """Carpeta de inicio: la del proyecto."""


def datos_del_acceso() -> DatosAcceso:
    """El pythonw.exe del entorno virtual que ejecuta este script, con iniciar_servidor.py."""
    return DatosAcceso(
        objetivo=Path(sys.executable).with_name("pythonw.exe"),
        argumentos=f'"{RAIZ / "scripts" / "iniciar_servidor.py"}"',
        carpeta=RAIZ,
    )


def escribir_icono(ruta: Path) -> None:
    """Escribe un .ico con el ▼ en varios tamaños (cada uno como PNG, que Windows admite)."""
    imagenes = [_png(pintar_icono(lado)) for lado in TAMANOS_ICONO]
    inicio = 6 + 16 * len(imagenes)  # encabezado + una entrada de 16 bytes por imagen
    entradas = []
    for lado, png in zip(TAMANOS_ICONO, imagenes):
        # Ancho y alto ocupan un byte: 0 significa 256.
        entradas.append(struct.pack("<BBBBHHII", lado % 256, lado % 256, 0, 0, 1, 32, len(png), inicio))
        inicio += len(png)
    ruta.write_bytes(struct.pack("<HHH", 0, 1, len(imagenes)) + b"".join(entradas) + b"".join(imagenes))


def crear_acceso_directo(
    destino: Path, objetivo: Path, argumentos: str, carpeta: Path, icono: Path, descripcion: str
) -> None:
    """Crea (o reemplaza) el .lnk con WScript.Shell desde PowerShell: sin dependencias."""
    _powershell(
        _SCRIPT_ACCESO,
        {
            "ACCESO_RUTA": str(destino),
            "ACCESO_OBJETIVO": str(objetivo),
            "ACCESO_ARGUMENTOS": argumentos,
            "ACCESO_CARPETA": str(carpeta),
            "ACCESO_ICONO": str(icono),
            "ACCESO_DESCRIPCION": descripcion,
        },
    )


def carpetas_de_windows() -> list[Path]:
    """Escritorio y menú Inicio del usuario, como los informa Windows (pueden estar redirigidos)."""
    return [Path(linea) for linea in _powershell(_SCRIPT_CARPETAS).splitlines() if linea.strip()]


def carpetas_destino() -> list[Path]:
    """Dónde va el acceso directo: escritorio, menú Inicio y la carpeta del proyecto."""
    return [*carpetas_de_windows(), RAIZ]


def _png(imagen: QPixmap) -> bytes:
    contenido = QByteArray()
    buffer = QBuffer(contenido)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    imagen.save(buffer, "PNG")
    buffer.close()
    return bytes(contenido.data())


def _powershell(script: str, variables: dict[str, str] | None = None) -> str:
    resultado = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "[Console]::OutputEncoding = [Text.Encoding]::UTF8; " + script,
        ],
        capture_output=True,
        env={**os.environ, **(variables or {})},
    )
    if resultado.returncode != 0:
        detalle = resultado.stderr.decode("utf-8", errors="replace").strip()
        raise ErrorAcceso(f"PowerShell falló: {detalle or resultado.returncode}")
    return resultado.stdout.decode("utf-8")


def main() -> int:
    preparar_salidas()  # con la salida redirigida, el "▼" del mensaje final no la rompe
    datos = datos_del_acceso()
    if not datos.objetivo.exists():
        print(
            f"Error: no se encontró {datos.objetivo}. Ejecuta este script con el Python del "
            "entorno virtual (.venv\\Scripts\\python.exe).",
            file=sys.stderr,
        )
        return 1
    _app = QGuiApplication(sys.argv)  # para dibujar el ícono
    try:
        escribir_icono(RUTA_ICONO)
        for carpeta in carpetas_destino():
            destino = carpeta / f"{NOMBRE}.lnk"
            crear_acceso_directo(
                destino, datos.objetivo, datos.argumentos, datos.carpeta, RUTA_ICONO, DESCRIPCION
            )
            print(f"Acceso directo creado: {destino}")
    except (ErrorAcceso, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    print("Dale doble clic para abrir el traductor. Para cerrarlo, usa «Salir» en el ícono ▼.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
