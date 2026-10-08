"""Traduce texto suelto con el motor configurado, para probar la traducción y la caché.

Uso:
    python scripts/traducir_texto.py "Welcome, traveler!"
    python scripts/traducir_texto.py              modo interactivo: una línea por traducción
    python scripts/traducir_texto.py --sin-cache "Hello there"
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from dataclasses import replace
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))  # permite ejecutar el script sin instalar el paquete

from traductor.configuracion import (  # noqa: E402
    RUTA_PREDETERMINADA,
    ErrorConfiguracion,
    cargar_configuracion,
)
from traductor.traduccion import ErrorTraduccion, Traductor, crear_traductor  # noqa: E402
from traductor.traduccion.cache import TraductorConCache  # noqa: E402


def leer_argumentos() -> argparse.Namespace:
    analizador = argparse.ArgumentParser(description="Traduce texto del inglés al español.")
    analizador.add_argument("texto", nargs="?", help="texto a traducir; sin él, modo interactivo")
    analizador.add_argument(
        "--config", type=Path, default=RUTA_PREDETERMINADA, help="ruta al archivo config.toml"
    )
    analizador.add_argument("--sin-cache", action="store_true", help="no usa la caché")
    return analizador.parse_args()


async def traducir_y_mostrar(traductor: Traductor, texto: str) -> None:
    en_cache = isinstance(traductor, TraductorConCache) and traductor.buscar(texto) is not None
    inicio = time.perf_counter()
    traduccion = await traductor.traducir(texto)
    milisegundos = (time.perf_counter() - inicio) * 1000
    origen = "caché" if en_cache else traductor.nombre
    print(f"{traduccion}\n    ({origen}, {milisegundos:.0f} ms)")


async def modo_interactivo(traductor: Traductor) -> None:
    print("Escribe un texto en inglés y presiona Enter. Línea vacía o Ctrl+C para salir.")
    while texto := (await asyncio.to_thread(input, "> ")).strip():
        await traducir_y_mostrar(traductor, texto)


def main() -> int:
    argumentos = leer_argumentos()
    try:
        config = cargar_configuracion(argumentos.config)
        if argumentos.sin_cache:
            config = replace(config, traduccion=replace(config.traduccion, cache=False))
        inicio = time.perf_counter()
        traductor = crear_traductor(config)
        print(f"Motor {traductor.nombre} listo en {(time.perf_counter() - inicio) * 1000:.0f} ms")
    except (ErrorConfiguracion, ErrorTraduccion) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    try:
        if argumentos.texto:
            asyncio.run(traducir_y_mostrar(traductor, argumentos.texto))
        else:
            asyncio.run(modo_interactivo(traductor))
    except (KeyboardInterrupt, EOFError):
        pass
    except ErrorTraduccion as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
