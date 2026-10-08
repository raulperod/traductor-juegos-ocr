"""Marca con el mouse la región de captura y la guarda en config.toml.

La pantalla se congela unos segundos después de ejecutar el script, para que
puedas cambiar al juego con un diálogo visible. Luego arrastra un rectángulo
sobre la caja de diálogo: Enter guarda, Esc cancela.

Uso:
    python scripts/seleccionar_region.py
    python scripts/seleccionar_region.py --retraso 5
    python scripts/seleccionar_region.py --monitor 2
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))  # permite ejecutar el script sin instalar el paquete

from PySide6.QtCore import QRect  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from traductor.captura import ErrorCaptura, capturar_monitor  # noqa: E402
from traductor.configuracion import (  # noqa: E402
    RUTA_PREDETERMINADA,
    ConfigCaptura,
    ErrorConfiguracion,
    cargar_configuracion,
    guardar_region,
)
from traductor.ui.selector_region import seleccionar_region  # noqa: E402


def leer_argumentos() -> argparse.Namespace:
    analizador = argparse.ArgumentParser(
        description="Marca con el mouse la región de captura y la guarda en config.toml."
    )
    analizador.add_argument(
        "--config", type=Path, default=RUTA_PREDETERMINADA, help="ruta al archivo config.toml"
    )
    analizador.add_argument(
        "--monitor", type=int, help="monitor a usar (por defecto, el de [captura])"
    )
    analizador.add_argument(
        "--retraso",
        type=int,
        default=3,
        metavar="SEGUNDOS",
        help="espera antes de congelar la pantalla, para cambiar al juego (por defecto 3)",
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
    # Se guarda en una variable para que viva mientras se usa el selector.
    _app = QApplication(sys.argv)
    numero = argumentos.monitor or config.captura.monitor
    for restante in range(argumentos.retraso, 0, -1):
        print(f"Cambia al juego; la pantalla se congela en {restante}...")
        time.sleep(1)
    try:
        monitor, captura = capturar_monitor(numero)
    except ErrorCaptura as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    actual = config.captura
    inicial = (
        QRect(actual.izquierda, actual.arriba, actual.ancho, actual.alto)
        if actual.monitor == numero
        else None
    )
    seleccion = seleccionar_region(captura, monitor, inicial)
    if seleccion is None:
        print("Cancelado: no se cambió la configuración.")
        return 0

    nueva = ConfigCaptura(
        monitor=numero,
        izquierda=seleccion.x(),
        arriba=seleccion.y(),
        ancho=seleccion.width(),
        alto=seleccion.height(),
    )
    try:
        guardar_region(argumentos.config, nueva)
        cargar_configuracion(argumentos.config)  # comprueba que el archivo sigue siendo válido
    except ErrorConfiguracion as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    print(
        f"Región guardada: monitor {nueva.monitor}, ({nueva.izquierda}, {nueva.arriba}) "
        f"de {nueva.ancho}x{nueva.alto}.\n"
        "Pruébala con: python scripts\\diagnosticar_ocr.py --retraso 5"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
