"""Traduce texto suelto con el motor configurado, para probar la traducción y la caché.

En modo interactivo, cada línea se traduce con las anteriores como contexto
(útil para probar Ollama). Una traducción de ~0 ms salió de la caché.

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
from collections import deque
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))  # permite ejecutar el script sin instalar el paquete

from traductor.configuracion import (  # noqa: E402
    RUTA_PREDETERMINADA,
    ErrorConfiguracion,
    cargar_configuracion,
)
from traductor.traduccion import (  # noqa: E402
    ErrorTraduccion,
    LineaContexto,
    Traductor,
    crear_traductor,
    crear_traductor_ollama,
)


def leer_argumentos() -> argparse.Namespace:
    analizador = argparse.ArgumentParser(description="Traduce texto del inglés al español.")
    analizador.add_argument("texto", nargs="?", help="texto a traducir; sin él, modo interactivo")
    analizador.add_argument(
        "--config", type=Path, default=RUTA_PREDETERMINADA, help="ruta al archivo config.toml"
    )
    analizador.add_argument("--sin-cache", action="store_true", help="no usa la caché")
    return analizador.parse_args()


async def traducir_y_mostrar(
    traductor: Traductor, texto: str, contexto: Sequence[LineaContexto] = ()
) -> str:
    inicio = time.perf_counter()
    traduccion = await traductor.traducir(texto, contexto)
    milisegundos = (time.perf_counter() - inicio) * 1000
    print(f"{traduccion}\n    ({traductor.nombre}, {milisegundos:.0f} ms)")
    return traduccion


async def modo_interactivo(traductor: Traductor, lineas_contexto: int) -> None:
    print("Escribe un texto en inglés y presiona Enter. Línea vacía o Ctrl+C para salir.")
    contexto: deque[LineaContexto] = deque(maxlen=lineas_contexto)
    while texto := (await asyncio.to_thread(input, "> ")).strip():
        traduccion = await traducir_y_mostrar(traductor, texto, tuple(contexto))
        if lineas_contexto:
            contexto.append(LineaContexto(texto, traduccion))


def main() -> int:
    argumentos = leer_argumentos()
    try:
        config = cargar_configuracion(argumentos.config)
        if argumentos.sin_cache:
            config = replace(config, traduccion=replace(config.traduccion, cache=False))
        if config.traduccion.motor == "ollama":
            aviso = crear_traductor_ollama(config.ollama).verificar()
            if aviso is not None:
                print(f"Aviso: {aviso}\n       Se traducirá con Argos.")
        inicio = time.perf_counter()
        traductor = crear_traductor(config)
        print(f"Motor {traductor.nombre} listo en {(time.perf_counter() - inicio) * 1000:.0f} ms")
    except (ErrorConfiguracion, ErrorTraduccion) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    lineas_contexto = config.ollama.contexto if config.traduccion.motor == "ollama" else 0
    try:
        if argumentos.texto:
            asyncio.run(traducir_y_mostrar(traductor, argumentos.texto))
        else:
            asyncio.run(modo_interactivo(traductor, lineas_contexto))
    except (KeyboardInterrupt, EOFError):
        pass
    except ErrorTraduccion as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
