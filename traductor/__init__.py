"""Traductor de diálogos de juegos en pantalla."""

import os
import sys

# La versión publicada; al cambiarla, agrega su entrada en CHANGELOG.md.
__version__ = "1.0.0"


def _precargar_runtime_cpp() -> None:
    """Carga el runtime de C++ del sistema antes que el que trae el paquete winrt.

    winrt incluye su propia msvcp140.dll (14.29). Si se carga primero, Windows
    la reutiliza para todo el proceso y sentencepiece, compilado con un Visual
    C++ más nuevo (requiere 14.40 o superior), se cierra con un access
    violation al importarse. Windows reutiliza una DLL ya cargada con el mismo
    nombre, así que cargar antes la del sistema, que es más nueva y compatible
    hacia atrás, evita el conflicto. Este paquete se importa antes que
    cualquiera de sus módulos, incluido el que usa winrt.
    """
    ruta = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "msvcp140.dll")
    try:
        import ctypes

        ctypes.WinDLL(ruta)
    except OSError:
        # Sin el redistribuible de Visual C++ instalado; winrt usará su copia.
        pass


if sys.platform == "win32":
    _precargar_runtime_cpp()
