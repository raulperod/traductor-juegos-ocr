"""Muestra la traducción en una ventana transparente encima del juego.

Se conecta al servidor del traductor, que tiene que estar en marcha:
    python scripts/iniciar_servidor.py            (y en otra consola este script)
    python scripts/iniciar_servidor.py --overlay  (inicia los dos juntos)

El juego tiene que estar en ventana sin bordes: sobre la pantalla completa
exclusiva ninguna ventana puede dibujarse.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))  # permite ejecutar el script sin instalar el paquete

from PySide6.QtWidgets import QApplication  # noqa: E402

from traductor.captura import ErrorCaptura, buscar_monitor, calcular_region  # noqa: E402
from traductor.configuracion import (  # noqa: E402
    RUTA_PREDETERMINADA,
    ErrorConfiguracion,
    cargar_configuracion,
)
from traductor.ui.overlay import ejecutar_overlay  # noqa: E402


def leer_argumentos() -> argparse.Namespace:
    analizador = argparse.ArgumentParser(
        description="Muestra la traducción en una ventana transparente encima del juego."
    )
    analizador.add_argument(
        "--config", type=Path, default=RUTA_PREDETERMINADA, help="ruta al archivo config.toml"
    )
    return analizador.parse_args()


def main() -> int:
    argumentos = leer_argumentos()
    try:
        config = cargar_configuracion(argumentos.config)
    except ErrorConfiguracion as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    # QApplication va antes que mss: Qt fija la conciencia de DPI del proceso.
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)  # vive en la bandeja del sistema
    try:
        monitor = buscar_monitor(config.captura.monitor)
        calcular_region(config.captura, monitor)  # valida que la región entre en el monitor
    except ErrorCaptura as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return ejecutar_overlay(app, config, monitor)


if __name__ == "__main__":
    sys.exit(main())
