"""Instala RapidOCR, el motor de OCR opcional para textos sobre fondos difíciles.

Descarga de PyPI unos 55 MB (120 MB ya instalados) y los agrega al entorno .venv del
proyecto. Las versiones y sus huellas están fijas en requirements-rapidocr.txt.

Uso:
    python scripts/instalar_rapidocr.py
Después, elígelo en Ajustes > Lectura > Motor.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PYTHON = RAIZ / ".venv" / "Scripts" / "python.exe"
PROGRAMA_PRUEBA = (
    "import sys, asyncio; sys.path.insert(0, sys.argv[1]); import cv2, numpy as np\n"
    "from traductor.ocr_rapido import OCRRapido\n"
    "imagen = np.zeros((80, 400, 3), np.uint8)\n"
    "cv2.putText(imagen, 'Hello', (20, 55), cv2.FONT_HERSHEY_SIMPLEX, 1.5, (255, 255, 255), 3)\n"
    "sys.exit('Hello' not in ' '.join(asyncio.run(OCRRapido().reconocer(imagen)).lineas))"
)


def comandos(raiz: Path = RAIZ, python: Path = PYTHON) -> list[list[str]]:
    """Instalar y comprobar que lee."""
    return [
        [str(python), "-m", "pip", "install", "--disable-pip-version-check", "--no-deps",
         "--only-binary", ":all:", "--require-hashes", "-r", str(raiz / "requirements-rapidocr.txt")],
        [str(python), "-c", PROGRAMA_PRUEBA, str(raiz)],
    ]


def main() -> int:
    if not PYTHON.exists():
        print("Error: falta el entorno .venv. Primero ejecuta: py -3.12 scripts\\instalar.py", file=sys.stderr)
        return 1
    instalar, probar = comandos()
    if subprocess.call(instalar) != 0:
        print("Error: no se pudo instalar RapidOCR (revisa el mensaje de arriba).", file=sys.stderr)
        return 1
    if subprocess.call(probar) != 0:
        print("Error: RapidOCR se instaló, pero no pudo leer una imagen de prueba.", file=sys.stderr)
        return 1
    print("Listo. Elígelo en Ajustes > Lectura > Motor. Si el traductor está abierto, reinícialo.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
