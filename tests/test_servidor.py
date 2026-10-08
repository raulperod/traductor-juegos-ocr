"""Pruebas del servidor con fuente de diálogos y traductor falsos (sin pantalla ni OCR)."""

import asyncio

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from traductor.canal import CanalDialogos
from traductor.estabilizador import Dialogo, FinDialogo
from traductor.servidor import (
    NOMBRES_LOCALES,
    crear_app,
    nombres_host_permitidos,
    origen_valido,
)


class TraductorFalso:
    nombre = "falso"

    async def traducir(self, texto, contexto=()):
        if "falla" in texto:
            raise RuntimeError("motor caído")
        return f"ES:{texto}"


def dialogo(texto: str, amplia_anterior: bool = False) -> Dialogo:
    return Dialogo(texto=texto, lineas=(texto,), amplia_anterior=amplia_anterior, instante=0.0)


def fuente_tras_conexion(canal: CanalDialogos, dialogos: list[Dialogo | FinDialogo], error=None):
    """Emite los diálogos cuando hay un cliente conectado, para que los reciba en vivo."""

    async def fuente():
        while canal.cantidad_clientes == 0:
            await asyncio.sleep(0.01)
        for item in dialogos:
            yield item
        if error is not None:
            raise error
        await asyncio.Event().wait()  # sin más diálogos

    return fuente


def recibir(websocket, cantidad: int) -> list[dict]:
    return [websocket.receive_json() for _ in range(cantidad)]


def test_sirve_la_pagina():
    canal = CanalDialogos(limite=5)
    app = crear_app(canal, fuente_tras_conexion(canal, []), TraductorFalso())
    with TestClient(app) as cliente:
        respuesta = cliente.get("/")
        assert respuesta.status_code == 200
        assert "<title>Traductor de diálogos</title>" in respuesta.text
        assert cliente.get("/app.js").status_code == 200


def test_flujo_completo_con_ampliacion():
    canal = CanalDialogos(limite=5)
    dialogos = [dialogo("Hello"), dialogo("Hello there, friend.", amplia_anterior=True)]
    app = crear_app(canal, fuente_tras_conexion(canal, dialogos), TraductorFalso(), None)
    with TestClient(app) as cliente, cliente.websocket_connect("/ws") as websocket:
        estado, historial, primero, segundo, traduccion = recibir(websocket, 5)

    assert estado == {
        "tipo": "estado",
        "capturando": True,
        "motor": "falso",
        "error": None,
        "dialogo_visible": False,
    }
    assert historial["entradas"] == []
    assert (primero["tipo"], primero["id"], primero["original"]) == ("dialogo", 1, "Hello")
    assert (segundo["id"], segundo["reemplaza"]) == (2, 1)
    # La entrada 1 fue reemplazada antes de traducirse: solo se traduce la 2.
    assert traduccion == {
        "tipo": "traduccion",
        "id": 2,
        "traduccion": "ES:Hello there, friend.",
        "error": None,
    }


def test_cierre_de_la_caja_llega_como_estado():
    canal = CanalDialogos(limite=5)
    eventos = [dialogo("Hello"), FinDialogo(instante=1.0)]
    app = crear_app(canal, fuente_tras_conexion(canal, eventos), TraductorFalso(), None)
    with TestClient(app) as cliente, cliente.websocket_connect("/ws") as websocket:
        mensajes = recibir(websocket, 5)

    tipos = [m["tipo"] for m in mensajes]
    assert tipos.count("dialogo") == 1
    estados = [m for m in mensajes if m["tipo"] == "estado"]
    assert estados[-1]["dialogo_visible"] is False


def test_error_del_traductor_se_informa_y_sigue_traduciendo():
    canal = CanalDialogos(limite=5)
    dialogos = [dialogo("esto falla"), dialogo("Goodbye")]
    app = crear_app(canal, fuente_tras_conexion(canal, dialogos), TraductorFalso(), None)
    with TestClient(app) as cliente, cliente.websocket_connect("/ws") as websocket:
        mensajes = recibir(websocket, 6)

    traducciones = [m for m in mensajes if m["tipo"] == "traduccion"]
    assert traducciones == [
        {"tipo": "traduccion", "id": 1, "traduccion": None, "error": "motor caído"},
        {"tipo": "traduccion", "id": 2, "traduccion": "ES:Goodbye", "error": None},
    ]


def test_fallo_de_la_captura_se_muestra_en_el_estado():
    canal = CanalDialogos(limite=5)
    fuente = fuente_tras_conexion(canal, [], error=RuntimeError("monitor desconectado"))
    app = crear_app(canal, fuente, TraductorFalso(), None)
    with TestClient(app) as cliente, cliente.websocket_connect("/ws") as websocket:
        _, _, estado = recibir(websocket, 3)
        assert cliente.get("/").status_code == 200  # el servidor sigue en pie

    assert estado["capturando"] is False
    assert estado["error"] == "La captura se detuvo: monitor desconectado"


def test_pasa_el_contexto_y_actualiza_el_motor_activo():
    class TraductorCambiante:
        """Imita un motor con respaldo: cambia de nombre al traducir la segunda línea."""

        nombre = "ollama"

        def __init__(self):
            self.contextos = []

        async def traducir(self, texto, contexto=()):
            self.contextos.append(list(contexto))
            if texto == "Goodbye":
                self.nombre = "argos (respaldo)"
            return f"ES:{texto}"

    canal = CanalDialogos(limite=5)
    traductor = TraductorCambiante()
    dialogos = [dialogo("Hello"), dialogo("Goodbye")]
    app = crear_app(canal, fuente_tras_conexion(canal, dialogos), traductor, None, lineas_contexto=3)
    with TestClient(app) as cliente, cliente.websocket_connect("/ws") as websocket:
        mensajes = recibir(websocket, 7)

    assert [(c.original, c.traduccion) for c in traductor.contextos[1]] == [("Hello", "ES:Hello")]
    assert traductor.contextos[0] == []
    estados = [m["motor"] for m in mensajes if m["tipo"] == "estado"]
    assert estados == ["ollama", "argos (respaldo)"]


def test_rechaza_websocket_de_otro_origen():
    canal = CanalDialogos(limite=5)
    app = crear_app(canal, fuente_tras_conexion(canal, []), TraductorFalso(), None)
    with TestClient(app) as cliente:
        with pytest.raises(WebSocketDisconnect):
            with cliente.websocket_connect("/ws", headers={"origin": "http://sitio-malo.com"}):
                pass
        with cliente.websocket_connect("/ws", headers={"origin": "http://testserver"}) as ws:
            assert ws.receive_json()["tipo"] == "estado"


@pytest.mark.parametrize(
    "origen, host, nombres, esperado",
    [
        (None, "127.0.0.1:8765", NOMBRES_LOCALES, True),  # cliente que no es navegador
        ("http://127.0.0.1:8765", "127.0.0.1:8765", NOMBRES_LOCALES, True),
        ("http://localhost:8765", "localhost:8765", NOMBRES_LOCALES, True),
        ("http://[::1]:8765", "[::1]:8765", NOMBRES_LOCALES, True),
        ("http://sitio-malo.com", "127.0.0.1:8765", NOMBRES_LOCALES, False),
        # DNS rebinding: el dominio externo apunta a 127.0.0.1.
        ("http://sitio-malo.com:8765", "sitio-malo.com:8765", NOMBRES_LOCALES, False),
        ("http://192.168.1.5:8765", "192.168.1.5:8765", None, True),  # escuchando en la red
        ("http://127.0.0.1:8765", None, NOMBRES_LOCALES, False),
    ],
)
def test_origen_valido(origen, host, nombres, esperado):
    assert origen_valido(origen, host, nombres) is esperado


def test_nombres_host_permitidos():
    assert nombres_host_permitidos("127.0.0.1") == NOMBRES_LOCALES
    assert nombres_host_permitidos("localhost") == NOMBRES_LOCALES
    assert nombres_host_permitidos("0.0.0.0") is None
