"""Inicia el panel: ícono ▼ en la bandeja, menú de ajustes y overlay.

iniciar_servidor.py ya lo inicia solo (y su "Salir" cierra también el
servidor); este script sirve para abrirlo por separado, por ejemplo junto a
un servidor iniciado con --sin-panel. Si el panel ya está abierto, no abre otro.

El overlay necesita el juego en ventana sin bordes: sobre la pantalla
completa exclusiva ninguna ventana puede dibujarse.

Uso:
    python scripts/iniciar_panel.py
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))  # permite ejecutar el script sin instalar el paquete

from PySide6.QtWidgets import QApplication  # noqa: E402

from traductor.avisos import avisar, ejecutar_con_avisos  # noqa: E402
from traductor.configuracion import RUTA_PREDETERMINADA  # noqa: E402
from traductor.registro import configurar_registro  # noqa: E402
from traductor.ui.panel import bloquear_instancia_unica, ejecutar_panel  # noqa: E402


def leer_argumentos() -> argparse.Namespace:
    analizador = argparse.ArgumentParser(
        description="Inicia el panel del traductor (bandeja, ajustes y overlay)."
    )
    analizador.add_argument(
        "--config", type=Path, default=RUTA_PREDETERMINADA, help="ruta al archivo config.toml"
    )
    return analizador.parse_args()


def main() -> int:
    argumentos = leer_argumentos()
    configurar_registro("panel")
    # QApplication va antes que mss: Qt fija la conciencia de DPI del proceso.
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)  # vive en la bandeja del sistema
    candado = bloquear_instancia_unica()
    if candado is None:
        avisar("El panel ya está abierto (ícono ▼ en la bandeja).")
        return 0
    try:
        return ejecutar_panel(app, argumentos.config)
    finally:
        candado.unlock()


if __name__ == "__main__":
    sys.exit(ejecutar_con_avisos(main))
