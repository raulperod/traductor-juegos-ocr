"""Servidor web: página local y WebSocket con los diálogos y sus traducciones.

Al arrancar lanza dos tareas en el mismo bucle de eventos:
  - captura: recorre la fuente de diálogos y los publica en el canal;
  - traducción: traduce de a uno y en orden los diálogos pendientes, así la
    captura no se detiene mientras un motor lento traduce.
Si la captura falla, el servidor sigue en pie y la página muestra el error.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Callable
from contextlib import aclosing, asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, WebSocket, status
from fastapi.staticfiles import StaticFiles

from traductor.bucle import BucleCaptura
from traductor.canal import CanalDialogos, Mensaje
from traductor.captura import CapturadorRegion
from traductor.configuracion import Configuracion
from traductor.estabilizador import Dialogo, FinDialogo
from traductor.ocr import MotorOCR
from traductor.traduccion.base import Traductor

CARPETA_WEB = Path(__file__).resolve().parent / "web"
NOMBRES_LOCALES = frozenset({"127.0.0.1", "localhost", "[::1]"})

registro = logging.getLogger(__name__)

FuenteDialogos = Callable[[], AsyncIterator[Dialogo | FinDialogo]]


def crear_app(
    canal: CanalDialogos,
    fuente: FuenteDialogos,
    traductor: Traductor,
    nombres_host: frozenset[str] | None = NOMBRES_LOCALES,
    lineas_contexto: int = 0,
) -> FastAPI:
    """Crea la aplicación.

    nombres_host son los nombres con los que se acepta que el navegador llegue
    al servidor (protege contra DNS rebinding); None acepta cualquiera.
    lineas_contexto es cuántos diálogos anteriores recibe el traductor.
    """

    @asynccontextmanager
    async def ciclo_de_vida(_app: FastAPI) -> AsyncIterator[None]:
        pendientes: asyncio.Queue[int] = asyncio.Queue()
        canal.actualizar_estado(motor=traductor.nombre)
        tareas = [
            asyncio.create_task(_capturar(fuente, canal, pendientes)),
            asyncio.create_task(_traducir(traductor, canal, pendientes, lineas_contexto)),
        ]
        try:
            yield
        finally:
            for tarea in tareas:
                tarea.cancel()
            await asyncio.gather(*tareas, return_exceptions=True)

    app = FastAPI(lifespan=ciclo_de_vida, docs_url=None, redoc_url=None, openapi_url=None)

    @app.websocket("/ws")
    async def conexion(websocket: WebSocket) -> None:
        if not origen_valido(
            websocket.headers.get("origin"), websocket.headers.get("host"), nombres_host
        ):
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
            return
        await websocket.accept()
        cola = canal.suscribir()
        envio = asyncio.create_task(_enviar_mensajes(websocket, cola))
        recepcion = asyncio.create_task(_esperar_desconexion(websocket))
        try:
            await asyncio.wait({envio, recepcion}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            canal.desuscribir(cola)
            for tarea in (envio, recepcion):
                tarea.cancel()
            await asyncio.gather(envio, recepcion, return_exceptions=True)

    # Se monta al final para que /ws tenga prioridad.
    app.mount("/", StaticFiles(directory=CARPETA_WEB, html=True), name="web")
    return app


def fuente_de_captura(config: Configuracion, motor_ocr: MotorOCR) -> FuenteDialogos:
    """Fuente real: captura de pantalla → OCR → estabilizador."""

    async def dialogos() -> AsyncIterator[Dialogo | FinDialogo]:
        with CapturadorRegion(config.captura) as capturador:
            bucle = BucleCaptura(capturador, motor_ocr, config.preprocesado, config.bucle)
            async for resultado in bucle.ejecutar():
                if resultado.dialogo is not None:
                    yield resultado.dialogo
                elif resultado.fin_dialogo:
                    yield FinDialogo(instante=time.monotonic())

    return dialogos


def nombres_host_permitidos(host: str) -> frozenset[str] | None:
    """Si el servidor escucha solo en esta PC, el navegador debe llegar por un nombre local."""
    if host in NOMBRES_LOCALES or host == "::1":
        return NOMBRES_LOCALES
    return None


def origen_valido(
    origen: str | None, host: str | None, nombres_host: frozenset[str] | None
) -> bool:
    """Acepta el WebSocket solo si viene de la propia página.

    Los navegadores siempre envían Origin; sin él, es un cliente local que no
    es un navegador. El Origin debe coincidir con el Host (misma página) y el
    Host debe ser un nombre permitido, para que un sitio externo no pueda
    conectarse ni siquiera haciendo que su dominio apunte a 127.0.0.1.
    """
    if origen is None:
        return True
    if host is None or origen != f"http://{host}":
        return False
    if nombres_host is None:
        return True
    nombre = host.rsplit(":", 1)[0] if not host.endswith("]") else host
    return nombre in nombres_host


async def _capturar(
    fuente: FuenteDialogos, canal: CanalDialogos, pendientes: asyncio.Queue[int]
) -> None:
    canal.actualizar_estado(capturando=True, error=None)
    try:
        async with aclosing(fuente()) as eventos:
            async for evento in eventos:
                if isinstance(evento, FinDialogo):
                    canal.publicar_fin_dialogo()
                    continue
                entrada = canal.publicar_dialogo(evento.texto, evento.amplia_anterior)
                pendientes.put_nowait(entrada.id)
    except Exception as error:  # el servidor sigue en pie; la página muestra el motivo
        registro.exception("La captura se detuvo")
        canal.actualizar_estado(capturando=False, error=f"La captura se detuvo: {error}")
        return
    canal.actualizar_estado(capturando=False)


async def _traducir(
    traductor: Traductor,
    canal: CanalDialogos,
    pendientes: asyncio.Queue[int],
    lineas_contexto: int,
) -> None:
    while True:
        id_entrada = await pendientes.get()
        original = canal.pendiente(id_entrada)
        if original is None:  # fue reemplazada por una ampliación
            continue
        contexto = canal.contexto_para(id_entrada, lineas_contexto)
        try:
            traduccion = await traductor.traducir(original, contexto)
        except Exception as error:  # un fallo del motor no debe detener las traducciones siguientes
            registro.exception("No se pudo traducir el diálogo %s", id_entrada)
            canal.publicar_traduccion(id_entrada, None, error=str(error) or type(error).__name__)
        else:
            canal.publicar_traduccion(id_entrada, traduccion)
        # Un motor con respaldo cambia de nombre cuando usa el respaldo.
        canal.actualizar_estado(motor=traductor.nombre)


async def _enviar_mensajes(websocket: WebSocket, cola: asyncio.Queue[Mensaje]) -> None:
    while True:
        mensaje = await cola.get()
        await websocket.send_text(json.dumps(mensaje, ensure_ascii=False))


async def _esperar_desconexion(websocket: WebSocket) -> None:
    # La página no envía nada; recibir sirve para enterarse del cierre.
    while True:
        await websocket.receive_text()
