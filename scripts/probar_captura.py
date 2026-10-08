"""Captura la región configurada y guarda PNG para verificar el recorte.

Guarda dos imágenes en capturas/:
  - region_<fecha>.png:   el recorte que se usará para el OCR.
  - contexto_<fecha>.png: el monitor completo con la región marcada en rojo.

Uso:
    python scripts/probar_captura.py
    python scripts/probar_captura.py --retraso 5
    python scripts/probar_captura.py --listar-monitores
    python scripts/probar_captura.py --config otra_config.toml
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))  # permite ejecutar el script sin instalar el paquete

import cv2  # noqa: E402

from traductor.captura import CapturadorRegion, ErrorCaptura, listar_monitores  # noqa: E402
from traductor.configuracion import (  # noqa: E402
    RUTA_PREDETERMINADA,
    ErrorConfiguracion,
    cargar_configuracion,
)
from traductor.imagen import guardar_png  # noqa: E402

CARPETA_CAPTURAS = RAIZ / "capturas"
COLOR_MARCO = (0, 0, 255)  # rojo en BGR
GROSOR_MARCO = 4


def leer_argumentos() -> argparse.Namespace:
    analizador = argparse.ArgumentParser(
        description="Captura la región configurada y guarda PNG para verificar el recorte."
    )
    analizador.add_argument(
        "--config", type=Path, default=RUTA_PREDETERMINADA, help="ruta al archivo config.toml"
    )
    analizador.add_argument(
        "--retraso",
        type=int,
        default=0,
        metavar="SEGUNDOS",
        help="espera antes de capturar, para cambiar a la ventana del juego",
    )
    analizador.add_argument(
        "--listar-monitores",
        action="store_true",
        help="muestra los monitores detectados y termina",
    )
    return analizador.parse_args()


def mostrar_monitores() -> None:
    print("Monitores detectados (píxeles físicos):")
    for monitor in listar_monitores():
        print(
            f"  {monitor.numero}: {monitor.ancho}x{monitor.alto} "
            f"en la posición ({monitor.izquierda}, {monitor.arriba})"
        )


def esperar(segundos: int) -> None:
    for restante in range(segundos, 0, -1):
        print(f"Capturando en {restante}...")
        time.sleep(1)


def main() -> int:
    argumentos = leer_argumentos()

    if argumentos.listar_monitores:
        mostrar_monitores()
        return 0

    try:
        config = cargar_configuracion(argumentos.config)
        esperar(argumentos.retraso)
        with CapturadorRegion(config.captura) as capturador:
            region = capturador.capturar()
            pantalla = capturador.capturar_monitor()
            monitor = capturador.monitor
    except (ErrorConfiguracion, ErrorCaptura) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    c = config.captura
    cv2.rectangle(
        pantalla,
        (c.izquierda, c.arriba),
        (c.izquierda + c.ancho - 1, c.arriba + c.alto - 1),
        COLOR_MARCO,
        GROSOR_MARCO,
    )

    marca = datetime.now().strftime("%Y%m%d_%H%M%S")
    ruta_region = CARPETA_CAPTURAS / f"region_{marca}.png"
    ruta_contexto = CARPETA_CAPTURAS / f"contexto_{marca}.png"
    guardar_png(ruta_region, region)
    guardar_png(ruta_contexto, pantalla)

    print(f"Monitor {monitor.numero}: {monitor.ancho}x{monitor.alto}")
    print(f"Región: ({c.izquierda}, {c.arriba}) de {c.ancho}x{c.alto}")
    print(f"Recorte guardado en:  {ruta_region}")
    print(f"Contexto guardado en: {ruta_contexto}")

    if region.max() == 0:
        print(
            "Aviso: la captura salió completamente negra. Si el juego está en pantalla "
            "completa exclusiva, cámbialo a ventana sin bordes."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
