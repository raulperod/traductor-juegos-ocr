"""Pruebas del cliente WebSocket del panel contra un servidor WebSocket real y local."""

import json
import queue
import sys
import threading
from contextlib import contextmanager

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="solo en Windows")

from websockets.sync.server import serve  # noqa: E402

from tests.conftest import esperar_qt, procesar_eventos  # noqa: E402
from traductor.ui.overlay import ClienteWebSocket  # noqa: E402


@contextmanager
def servidor_local():
    """Un servidor WebSocket en un puerto libre; da la URL y la cola de lo recibido."""
    recibidos: queue.Queue = queue.Queue()

    def atender(conexion):
        for texto in conexion:
            recibidos.put(json.loads(texto))

    with serve(atender, "127.0.0.1", 0) as servidor:
        threading.Thread(target=servidor.serve_forever, daemon=True).start()
        try:
            yield f"ws://127.0.0.1:{servidor.socket.getsockname()[1]}/ws", recibidos
        finally:
            servidor.shutdown()


def conectar(cliente: ClienteWebSocket) -> None:
    conectado = []
    cliente.conexion.connect(conectado.append)
    cliente.start()
    esperar_qt(lambda: conectado and conectado[-1])


def test_enviar_llega_al_servidor_y_lo_de_antes_de_conectar_se_descarta(app):
    with servidor_local() as (url, recibidos):
        cliente = ClienteWebSocket(url)
        try:
            cliente.enviar({"tipo": "antes"})  # sin conexión: se descarta
            conectar(cliente)
            cliente.enviar({"tipo": "traducir_ahora"})
            assert recibidos.get(timeout=2) == {"tipo": "traducir_ahora"}
            procesar_eventos(200)
            assert recibidos.empty()
        finally:
            cliente.detener()


def test_un_pedido_que_quedo_en_la_cola_al_cortarse_no_sale_al_reconectar(app):
    with servidor_local() as (url, recibidos):
        cliente = ClienteWebSocket(url)
        try:
            # enviar() vio la conexión viva y encoló justo cuando se cortaba.
            cliente._salientes.put({"tipo": "viejo"})
            conectar(cliente)
            cliente.enviar({"tipo": "traducir_ahora"})
            assert recibidos.get(timeout=2) == {"tipo": "traducir_ahora"}
            procesar_eventos(200)
            assert recibidos.empty()
        finally:
            cliente.detener()
