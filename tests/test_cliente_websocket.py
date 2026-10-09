"""Pruebas del cliente WebSocket del panel contra un servidor WebSocket real y local."""

import json
import queue
import sys
import threading

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="solo en Windows")

from websockets.sync.server import serve  # noqa: E402

from tests.conftest import esperar_qt, procesar_eventos  # noqa: E402
from traductor.ui.overlay import ClienteWebSocket  # noqa: E402


def test_enviar_llega_al_servidor_y_lo_de_antes_de_conectar_se_descarta(app):
    recibidos: queue.Queue = queue.Queue()

    def atender(conexion):
        for texto in conexion:
            recibidos.put(json.loads(texto))

    with serve(atender, "127.0.0.1", 0) as servidor:
        threading.Thread(target=servidor.serve_forever, daemon=True).start()
        puerto = servidor.socket.getsockname()[1]
        cliente = ClienteWebSocket(f"ws://127.0.0.1:{puerto}/ws")
        conectado = []
        cliente.conexion.connect(conectado.append)
        try:
            cliente.enviar({"tipo": "antes"})  # sin conexión: se descarta
            cliente.start()
            esperar_qt(lambda: conectado and conectado[-1])
            cliente.enviar({"tipo": "traducir_ahora"})
            assert recibidos.get(timeout=2) == {"tipo": "traducir_ahora"}
            procesar_eventos(200)
            assert recibidos.empty()
        finally:
            cliente.detener()
            servidor.shutdown()
