"""Pruebas del arranque del traductor (scripts/iniciar_servidor.py)."""

import asyncio
import socket
import sys
import time

import uvicorn
from fastapi import FastAPI

from scripts.iniciar_servidor import servir


def puerto_libre() -> int:
    with socket.socket() as prueba:
        prueba.bind(("127.0.0.1", 0))
        return prueba.getsockname()[1]


def test_el_servidor_se_detiene_cuando_el_panel_termina():
    # "Salir" en el ícono ▼ cierra el panel: sin consola, es la única forma de cerrar todo.
    puerto = puerto_libre()
    servidor = uvicorn.Server(
        uvicorn.Config(FastAPI(), host="127.0.0.1", port=puerto, log_level="warning")
    )
    panel = [sys.executable, "-c", "import time; time.sleep(0.5)"]
    inicio = time.monotonic()
    asyncio.run(
        asyncio.wait_for(servir(servidor, f"http://127.0.0.1:{puerto}/", False, panel), timeout=10)
    )
    assert time.monotonic() - inicio < 8  # se detuvo por el panel, no por el límite
