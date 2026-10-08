"""Inicia el traductor: captura, OCR, traducción y página web local.

Antes de arrancar comprueba el OCR, el modelo de traducción, la región de
captura y que el puerto esté libre, para avisar de cualquier problema con un
mensaje claro.

Uso:
    python scripts/iniciar_servidor.py
    python scripts/iniciar_servidor.py --no-abrir      no abre el navegador
Detener con Ctrl+C.
"""

from __future__ import annotations

import argparse
import asyncio
import socket
import sys
import webbrowser
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))  # permite ejecutar el script sin instalar el paquete

import uvicorn  # noqa: E402

from traductor.canal import CanalDialogos  # noqa: E402
from traductor.captura import CapturadorRegion, ErrorCaptura  # noqa: E402
from traductor.configuracion import (  # noqa: E402
    RUTA_PREDETERMINADA,
    ConfigServidor,
    ErrorConfiguracion,
    cargar_configuracion,
)
from traductor.ocr import ErrorOCR, OCRWindows  # noqa: E402
from traductor.servidor import (  # noqa: E402
    crear_app,
    fuente_de_captura,
    nombres_host_permitidos,
)
from traductor.traduccion import ErrorTraduccion, crear_traductor  # noqa: E402

# Segundos que se espera a que las conexiones abiertas se cierren al detener.
ESPERA_CIERRE_S = 3


class ErrorServidor(Exception):
    pass


def leer_argumentos() -> argparse.Namespace:
    analizador = argparse.ArgumentParser(description="Inicia el traductor y su página local.")
    analizador.add_argument(
        "--config", type=Path, default=RUTA_PREDETERMINADA, help="ruta al archivo config.toml"
    )
    analizador.add_argument(
        "--no-abrir", action="store_true", help="no abre la página en el navegador"
    )
    return analizador.parse_args()


def verificar_puerto_libre(config: ConfigServidor) -> None:
    familia = socket.AF_INET6 if ":" in config.host else socket.AF_INET
    with socket.socket(familia, socket.SOCK_STREAM) as prueba:
        try:
            prueba.bind((config.host, config.puerto))
        except OSError as error:
            raise ErrorServidor(
                f"No se puede usar {config.host}:{config.puerto} ({error.strerror}). "
                "¿Ya hay otro traductor abierto? Ciérralo o cambia [servidor].puerto."
            ) from None


def direccion_pagina(config: ConfigServidor) -> str:
    # 0.0.0.0 y :: significan "todas las interfaces"; desde esta PC se entra por 127.0.0.1.
    host = "127.0.0.1" if config.host in ("0.0.0.0", "::") else config.host
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"http://{host}:{config.puerto}/"


async def servir(servidor: uvicorn.Server, direccion: str, abrir_navegador: bool) -> None:
    tarea = asyncio.create_task(servidor.serve())
    while not servidor.started and not tarea.done():
        await asyncio.sleep(0.05)
    if servidor.started:
        print(f"Traductor en marcha: {direccion}   (Ctrl+C para detener)")
        if abrir_navegador:
            await asyncio.to_thread(webbrowser.open, direccion)
    await tarea


def main() -> int:
    argumentos = leer_argumentos()
    try:
        config = cargar_configuracion(argumentos.config)
        motor_ocr = OCRWindows(config.ocr.idioma)
        traductor = crear_traductor(config)
        # Valida el monitor y la región ahora; la captura real empieza con el servidor.
        CapturadorRegion(config.captura).cerrar()
        verificar_puerto_libre(config.servidor)
    except (ErrorConfiguracion, ErrorOCR, ErrorTraduccion, ErrorCaptura, ErrorServidor) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    nombres_host = nombres_host_permitidos(config.servidor.host)
    if nombres_host is None:
        print(
            f"Advertencia: el servidor escucha en {config.servidor.host}; otros equipos de la "
            "red podrán ver los diálogos."
        )

    canal = CanalDialogos(config.servidor.historial)
    app = crear_app(canal, fuente_de_captura(config, motor_ocr), traductor, nombres_host)
    servidor = uvicorn.Server(
        uvicorn.Config(
            app,
            host=config.servidor.host,
            port=config.servidor.puerto,
            log_level="warning",
            timeout_graceful_shutdown=ESPERA_CIERRE_S,
        )
    )
    abrir = config.servidor.abrir_navegador and not argumentos.no_abrir
    try:
        asyncio.run(servir(servidor, direccion_pagina(config.servidor), abrir))
    except KeyboardInterrupt:
        pass
    print("Traductor detenido.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
