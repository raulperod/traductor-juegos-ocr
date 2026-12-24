"""Servidor web: página local y WebSocket con los diálogos y sus traducciones.

Al arrancar lanza, en el mismo bucle de eventos:
  - captura: según [control].modo, recorre sin parar la fuente de diálogos
    (automático) o espera pedidos "traducir_ahora" por el WebSocket y hace una
    ráfaga corta con cada uno (manual); publica los diálogos en el canal;
  - traducción: traduce de a uno y en orden los diálogos pendientes, así la
    captura no se detiene mientras un motor lento traduce;
  - vigilancia (si se da una Recarga): cada INTERVALO_VIGILANCIA_S revisa
    config.toml y aplica en vivo las secciones que cambiaron.
  - historial (también con una Recarga): si está encendido, guarda en disco cada
    línea traducida. La página lo consulta en /api/historial.
Si algo falla, el servidor sigue en pie y la página muestra el motivo.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import aclosing, asynccontextmanager
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Literal, Protocol

from fastapi import FastAPI, HTTPException, Request, Response, WebSocket, status
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from traductor.canal import (
    TIPO_ATAJO,
    TIPO_CORREGIR,
    TIPO_OTRA_VEZ,
    TIPO_REINTENTAR,
    TIPO_TRADUCIR_AHORA,
    CanalDialogos,
    Mensaje,
)
from traductor.configuracion import ConfigOllama, Configuracion, ErrorConfiguracion, leer_atajo
from traductor.en_vivo import (
    ReferenciaTraductor,
    lineas_de_contexto,
    modelo_ollama_a_liberar,
    secciones_cambiadas,
)
from traductor.estabilizador import Dialogo, FinDialogo, Opciones
from traductor.historial import LINEAS_POR_PAGINA, ErrorHistorial, Historial, a_csv, a_texto
from traductor.traduccion import crear_traductor, crear_traductor_ollama, liberar_modelo_ollama
from traductor.traduccion.base import ErrorTraduccion, LineaContexto, Traductor, traducir_de_nuevo
from traductor.traduccion.correcciones import Correcciones
from traductor.traduccion.glosario import Glosario
from traductor.vigilancia import VigilanteConfiguracion

CARPETA_WEB = Path(__file__).resolve().parent / "web"
NOMBRES_LOCALES = frozenset({"127.0.0.1", "localhost", "[::1]"})
INTERVALO_VIGILANCIA_S = 0.5
LARGO_MAXIMO_CORRECCION = 5000
INTENTOS_OTRA_VEZ = 3
"""Aun con más variación, un modelo puede repetir la traducción que ya había dado."""
AVISO_SERVIDOR = "Los cambios de [servidor] se aplican al reiniciar"
SECCIONES_CAPTURA = frozenset({"captura", "zona_nombre", "zona_opciones", "preprocesado", "bucle", "ocr"})
SECCIONES_TRADUCCION = frozenset({"traduccion", "ollama", "argos", "perfil"})  # perfil: su glosario

Pendientes = asyncio.Queue[int | None]
"""Ids de diálogos por traducir; None = hay opciones de respuesta por traducir."""

registro = logging.getLogger(__name__)


class FuenteReconfigurable(Protocol):
    """De dónde salen los diálogos (en producción, CapturaEnVivo)."""

    def eventos(self) -> AsyncIterator[Dialogo | FinDialogo | Opciones]: ...

    @property
    def aviso_ocr(self) -> str | None: ...

    async def leer_una_vez(self) -> Dialogo | None: ...

    async def leer_opciones(self) -> tuple[str, ...]: ...

    def aplicar(self, config: Configuracion) -> None: ...


@dataclass
class ControlCaptura:
    """Modo vigente y pedido de traducción manual; lo comparten la captura, la
    vigilancia (cambia el modo) y cada conexión /ws (pide)."""

    modo: str
    leyendo: bool = False
    """Hay una ráfaga en curso."""
    cambio: asyncio.Event = field(default_factory=asyncio.Event)
    pedido: asyncio.Event = field(default_factory=asyncio.Event)
    panel: WebSocket | None = None
    """La conexión que informó el atajo; al cerrarse, la tecla ya no traduce."""

    def cambiar_modo(self, modo: str) -> None:
        if modo != self.modo:
            self.modo = modo
            self.pedido.clear()  # un pedido del modo anterior no cuenta
            self.cambio.set()

    def pedir(self) -> bool:
        """Pide una ráfaga; solo en manual y si no hay una en curso (esa ya responde)."""
        if self.modo != "manual" or self.leyendo:
            return False
        self.pedido.set()
        return True


@dataclass
class Recarga:
    """Lo necesario para aplicar config.toml en vivo."""

    vigilante: VigilanteConfiguracion
    config: Configuracion
    """Configuración vigente; se actualiza cada vez que se aplica una nueva."""
    fabrica_traductor: Callable[[Configuracion], Traductor] = crear_traductor
    liberar_ollama: Callable[[ConfigOllama], None] = liberar_modelo_ollama
    """Suelta un modelo de Ollama que quedó sin uso (sin esperar)."""


def crear_app(
    canal: CanalDialogos,
    captura: FuenteReconfigurable,
    referencia: ReferenciaTraductor,
    nombres_host: frozenset[str] | None = NOMBRES_LOCALES,
    recarga: Recarga | None = None,
) -> FastAPI:
    """Crea la aplicación.

    nombres_host son los nombres con los que se acepta que el navegador llegue
    al servidor (protege contra DNS rebinding); None acepta cualquiera.
    Sin recarga, config.toml no se vigila.
    """

    control = ControlCaptura(recarga.config.control.modo if recarga is not None else "automatico")
    # Lo que falta traducir (ver Pendientes): lo ponen la captura y lo que pide la página.
    pendientes: Pendientes = asyncio.Queue()

    @asynccontextmanager
    async def ciclo_de_vida(_app: FastAPI) -> AsyncIterator[None]:
        # La vigilancia lo activa al aplicar [captura]/[preprocesado]/[bucle]/[ocr]:
        # si la captura se había detenido, vuelve a intentarlo con la configuración nueva.
        reinicio = asyncio.Event()
        canal.actualizar_estado(motor=referencia.traductor.nombre, modo=control.modo)
        tareas = [
            asyncio.create_task(_capturar(captura, canal, pendientes, reinicio, control, referencia.nombrar)),
            asyncio.create_task(_traducir(referencia, canal, pendientes)),
        ]
        if recarga is not None:
            tareas.append(
                asyncio.create_task(
                    _vigilar(recarga, captura, referencia, canal, recarga.config, reinicio, control)
                )
            )
            tareas.append(asyncio.create_task(_guardar_historial(recarga, canal)))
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
        recepcion = asyncio.create_task(
            _recibir_mensajes(websocket, control, canal, pendientes, referencia)
        )
        try:
            await asyncio.wait({envio, recepcion}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            canal.desuscribir(cola)
            if control.panel is websocket:
                control.panel = None
                canal.actualizar_estado(atajo=None)
            await _cerrar_tareas(envio, recepcion)

    if recarga is not None:
        _agregar_api_historial(app, recarga, nombres_host)

    # Se monta al final para que lo anterior tenga prioridad.
    app.mount("/", StaticFiles(directory=CARPETA_WEB, html=True), name="web")
    return app


def _agregar_api_historial(
    app: FastAPI, recarga: Recarga, nombres_host: frozenset[str] | None
) -> None:
    """Consultar, exportar y borrar el historial guardado. perfil ausente = todos los juegos;
    vacío = sin perfil. Son funciones comunes: FastAPI las corre en otro hilo."""

    def abrir(pedido: Request) -> Historial:
        origen, host = pedido.headers.get("origin"), pedido.headers.get("host")
        # Un GET de la propia página no trae Origin: ahí solo protege el Host.
        if not host_valido(host, nombres_host) or not origen_valido(origen, host, nombres_host):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Pedido de otro sitio")
        return Historial(recarga.config.traduccion.ruta_historial)

    @app.exception_handler(ErrorHistorial)
    def informar(_pedido: Request, error: ErrorHistorial) -> Response:
        return JSONResponse({"detail": str(error)}, status_code=500)

    @app.get("/api/historial")
    def consultar(
        pedido: Request, texto: str = "", perfil: str | None = None, antes: int | None = None
    ) -> dict:
        historial = abrir(pedido)
        lineas = historial.buscar(texto, perfil, antes, LINEAS_POR_PAGINA + 1)
        return {
            "activo": recarga.config.traduccion.guardar_historial,
            "perfiles": [
                {"nombre": nombre, "lineas": cantidad}
                for nombre, cantidad in historial.perfiles().items()
            ],
            "lineas": [asdict(linea) for linea in lineas[:LINEAS_POR_PAGINA]],
            "hay_mas": len(lineas) > LINEAS_POR_PAGINA,
        }

    @app.get("/api/historial/exportar")
    def exportar(
        pedido: Request, formato: Literal["txt", "csv"], texto: str = "", perfil: str | None = None
    ) -> Response:
        lineas = abrir(pedido).buscar(texto, perfil, limite=None)[::-1]  # como se jugó
        contenido = a_csv(lineas) if formato == "csv" else a_texto(lineas)
        return Response(
            contenido.encode("utf-8-sig"),  # con BOM, Excel reconoce los acentos
            media_type=f"text/{'csv' if formato == 'csv' else 'plain'}; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="historial-{date.today()}.{formato}"'
            },
        )

    @app.delete("/api/historial")
    def borrar(pedido: Request, perfil: str | None = None) -> dict:
        return {"borradas": abrir(pedido).borrar(perfil)}


async def _guardar_historial(recarga: Recarga, canal: CanalDialogos) -> None:
    """Escucha el canal como un cliente más y guarda cada línea al terminar su traducción.
    La que la amplía, una corrección u otra versión cambian la misma línea guardada."""
    cola = canal.suscribir()
    guardadas: dict[int, int] = {}  # id en el canal → id en el historial
    try:
        while True:
            mensaje = await cola.get()
            if mensaje["tipo"] == "dialogo" and mensaje["reemplaza"] in guardadas:
                guardadas[mensaje["id"]] = guardadas.pop(mensaje["reemplaza"])
            config = recarga.config
            if mensaje["tipo"] != "traduccion" or not config.traduccion.guardar_historial:
                continue
            id_entrada, traduccion = mensaje["id"], mensaje["traduccion"]
            original = canal.original_de(id_entrada)
            if not traduccion or original is None:  # pendiente, con error o ya reemplazada
                continue
            historial = Historial(config.traduccion.ruta_historial)
            hablante = canal.hablante_de(id_entrada)
            try:
                if id_entrada in guardadas:
                    await asyncio.to_thread(
                        historial.cambiar, guardadas[id_entrada], original, traduccion, hablante
                    )
                else:
                    guardadas[id_entrada] = await asyncio.to_thread(
                        historial.guardar, config.perfil.activo, original, traduccion, hablante
                    )
            except ErrorHistorial as error:
                registro.warning("%s", error)
    finally:
        canal.desuscribir(cola)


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
    return host_valido(host, nombres_host)


def host_valido(host: str | None, nombres_host: frozenset[str] | None) -> bool:
    """El nombre con el que se llegó al servidor es de los permitidos (None = cualquiera)."""
    if nombres_host is None:
        return True
    if host is None:
        return False
    nombre = host.rsplit(":", 1)[0] if not host.endswith("]") else host
    return nombre in nombres_host


async def _capturar(
    captura: FuenteReconfigurable,
    canal: CanalDialogos,
    pendientes: Pendientes,
    reinicio: asyncio.Event,
    control: ControlCaptura,
    nombrar: Callable[[str], str] = str,
) -> None:
    """Captura continua o por pedidos, según el modo. Cambiar de modo cancela lo que
    estaba en marcha (al cancelar la continua se cierra su capturador). nombrar da el nombre de
    quien habla como se muestra."""
    while True:
        canal.publicar_opciones(())
        control.cambio.clear()
        canal.actualizar_estado(modo=control.modo)
        if control.modo == "automatico":
            trabajo = _capturar_continuo(captura, canal, pendientes, reinicio, nombrar)
        else:
            trabajo = _atender_pedidos(captura, canal, pendientes, control, nombrar)
        tarea = asyncio.create_task(trabajo)
        cambio = asyncio.create_task(control.cambio.wait())
        try:
            await asyncio.wait({tarea, cambio}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            await _cerrar_tareas(tarea, cambio)
        if not control.cambio.is_set():
            return  # la fuente terminó (solo pasa con las fuentes finitas de las pruebas)


async def _capturar_continuo(
    captura: FuenteReconfigurable,
    canal: CanalDialogos,
    pendientes: Pendientes,
    reinicio: asyncio.Event,
    nombrar: Callable[[str], str],
) -> None:
    while True:
        canal.actualizar_estado(capturando=True, error=None, ocr_aviso=captura.aviso_ocr)
        try:
            async with aclosing(captura.eventos()) as eventos:
                async for evento in eventos:
                    canal.actualizar_estado(ocr_aviso=captura.aviso_ocr)
                    if isinstance(evento, FinDialogo):
                        canal.publicar_fin_dialogo()
                        continue
                    if isinstance(evento, Opciones):
                        _publicar_opciones(evento.textos, canal, pendientes)
                        continue
                    entrada = canal.publicar_dialogo(
                        evento.texto, evento.amplia_anterior, nombrar(evento.hablante)
                    )
                    pendientes.put_nowait(entrada.id)
        except Exception as error:  # el servidor sigue en pie; la página muestra el motivo
            registro.exception("La captura se detuvo")
            canal.actualizar_estado(capturando=False, error=f"La captura se detuvo: {error}")
        else:
            canal.actualizar_estado(capturando=False)
            return
        # Se reintenta cuando se aplica una configuración de captura nueva (quizá la corrige).
        reinicio.clear()
        await reinicio.wait()


async def _atender_pedidos(
    captura: FuenteReconfigurable,
    canal: CanalDialogos,
    pendientes: Pendientes,
    control: ControlCaptura,
    nombrar: Callable[[str], str],
) -> None:
    """Modo manual: sin capturar nada, espera pedidos y hace una ráfaga con cada uno."""
    # Un pedido hecho entre el cambio de modo y este punto se atiende (cambiar_modo
    # ya descartó los del modo anterior).
    canal.actualizar_estado(
        capturando=False, error=None, leyendo=False, ocr_aviso=captura.aviso_ocr
    )
    while True:
        await control.pedido.wait()
        control.pedido.clear()
        control.leyendo = True
        canal.actualizar_estado(leyendo=True)
        try:
            dialogo = await captura.leer_una_vez()
            opciones = await captura.leer_opciones()
        except Exception as error:  # el siguiente pedido lo vuelve a intentar
            registro.exception("No se pudo leer la región")
            canal.actualizar_estado(error=f"No se pudo leer la región: {error}")
        else:
            canal.actualizar_estado(error=None)
            if dialogo is None:
                canal.publicar_fin_dialogo()  # región sin texto: el overlay se vacía
            else:
                entrada = canal.publicar_dialogo(dialogo.texto, hablante=nombrar(dialogo.hablante))
                pendientes.put_nowait(entrada.id)
            _publicar_opciones(opciones, canal, pendientes)
        finally:
            control.leyendo = False
            canal.actualizar_estado(leyendo=False, ocr_aviso=captura.aviso_ocr)


def _publicar_opciones(textos: Sequence[str], canal: CanalDialogos, pendientes: Pendientes) -> None:
    canal.publicar_opciones(textos)
    if canal.opcion_pendiente() is not None:
        pendientes.put_nowait(None)


async def _traducir_opcion(referencia: ReferenciaTraductor, canal: CanalDialogos) -> None:
    """Traduce la primera opción pendiente, con los diálogos anteriores de contexto."""
    original = canal.opcion_pendiente()
    if original is None:
        return
    try:
        traduccion = None
        if referencia.correcciones is not None:
            traduccion = await asyncio.to_thread(referencia.correcciones.buscar, original)
        if traduccion is None:
            contexto = canal.contexto_para(sys.maxsize, referencia.lineas_contexto)
            traduccion = await referencia.traductor.traducir(original, contexto)
    except Exception as error:  # se ve el original; las demás siguen
        registro.exception("No se pudo traducir una opción")
        canal.traducir_opcion(original, None, str(error) or type(error).__name__)
    else:
        canal.traducir_opcion(original, traduccion)


async def _traducir(
    referencia: ReferenciaTraductor, canal: CanalDialogos, pendientes: Pendientes
) -> None:
    while True:
        id_entrada = await pendientes.get()
        if id_entrada is None:
            await _traducir_opcion(referencia, canal)
            if canal.opcion_pendiente() is not None:
                pendientes.put_nowait(None)  # al final: un diálogo que llegó pasa antes
            continue
        original = canal.pendiente(id_entrada)
        if original is None:  # fue reemplazada por una ampliación
            continue
        # Se lee en cada vuelta: la vigilancia puede haber cambiado el traductor.
        traductor = referencia.traductor
        contexto = canal.contexto_para(id_entrada, referencia.lineas_contexto)
        if canal.es_otra_vez(id_entrada):
            await _traducir_otra_vez(traductor, referencia.correcciones, canal, id_entrada, original, contexto)
            canal.actualizar_estado(motor=referencia.traductor.nombre)
            continue
        if referencia.correcciones is not None:
            corregida = await asyncio.to_thread(referencia.correcciones.buscar, original)
            if corregida is not None:
                canal.publicar_traduccion(id_entrada, corregida, corregida=True)
                continue
        try:
            traduccion = await traductor.traducir(original, contexto, canal.hablante_de(id_entrada))
        except Exception as error:  # un fallo del motor no debe detener las traducciones siguientes
            registro.exception("No se pudo traducir el diálogo %s", id_entrada)
            canal.publicar_traduccion(id_entrada, None, error=str(error) or type(error).__name__)
        else:
            canal.publicar_traduccion(id_entrada, traduccion)
        # Un motor con respaldo cambia de nombre cuando usa el respaldo.
        canal.actualizar_estado(motor=referencia.traductor.nombre)


async def _traducir_otra_vez(
    traductor: Traductor,
    correcciones: Correcciones | None,
    canal: CanalDialogos,
    id_entrada: int,
    original: str,
    contexto: list[LineaContexto],
) -> None:
    """Otra versión de una línea ya traducida. Si sale, reemplaza también la corrección
    del usuario; si no, la línea queda como estaba."""
    anterior = canal.traduccion_anterior(id_entrada)
    try:
        for _ in range(INTENTOS_OTRA_VEZ):
            traduccion = await traducir_de_nuevo(
                traductor, original, contexto, canal.hablante_de(id_entrada)
            )
            if traduccion != anterior:
                break
    except Exception as error:
        registro.exception("No se pudo traducir otra vez el diálogo %s", id_entrada)
        canal.devolver_anterior(id_entrada, f"No se pudo traducir otra vez: {error}")
        return
    if traduccion == anterior:
        canal.devolver_anterior(id_entrada, "El modelo volvió a dar la misma traducción")
    elif canal.publicar_traduccion(id_entrada, traduccion) and correcciones is not None:
        try:
            await asyncio.to_thread(correcciones.borrar, original)
        except ErrorTraduccion as error:
            canal.avisar_linea(id_entrada, str(error))


async def _corregir(
    mensaje: Mensaje, canal: CanalDialogos, correcciones: Correcciones | None
) -> None:
    traduccion = mensaje.get("traduccion")
    if not isinstance(traduccion, str) or len(traduccion) > LARGO_MAXIMO_CORRECCION:
        return
    traduccion = " ".join(traduccion.split())
    id_entrada = mensaje["id"]
    original = canal.original_de(id_entrada)
    if not traduccion or original is None or correcciones is None:
        return
    try:
        await asyncio.to_thread(correcciones.guardar, original, traduccion)
    except ErrorTraduccion as error:
        registro.warning("%s", error)
        canal.avisar_linea(id_entrada, str(error))
    else:
        canal.corregir(id_entrada, traduccion)


async def _vigilar(
    recarga: Recarga,
    captura: FuenteReconfigurable,
    referencia: ReferenciaTraductor,
    canal: CanalDialogos,
    config_arranque: Configuracion,
    reinicio: asyncio.Event,
    control: ControlCaptura,
) -> None:
    while True:
        resultado = recarga.vigilante.revisar()
        if isinstance(resultado, ErrorConfiguracion):
            canal.actualizar_estado(config_error=str(resultado))
        elif resultado is not None:
            await _aplicar_configuracion(
                resultado, recarga, captura, referencia, canal, config_arranque, reinicio, control
            )
        await asyncio.sleep(INTERVALO_VIGILANCIA_S)


async def _aplicar_configuracion(
    nueva: Configuracion,
    recarga: Recarga,
    captura: FuenteReconfigurable,
    referencia: ReferenciaTraductor,
    canal: CanalDialogos,
    config_arranque: Configuracion,
    reinicio: asyncio.Event,
    control: ControlCaptura,
) -> None:
    cambios = secciones_cambiadas(recarga.config, nueva)
    nuevo_traductor = None
    try:
        # Primero lo que puede fallar, sin efectos si falla: armar el traductor
        # nuevo (en otro hilo, cargar un modelo tarda) y aplicar la captura.
        if cambios & SECCIONES_TRADUCCION:
            nuevo_traductor = await asyncio.to_thread(recarga.fabrica_traductor, nueva)
        if cambios & SECCIONES_CAPTURA:
            captura.aplicar(nueva)
    except Exception as error:  # la configuración anterior sigue funcionando; la página lo muestra
        registro.warning("No se pudo aplicar la configuración nueva: %s", error)
        canal.actualizar_estado(config_error=f"No se pudo aplicar la configuración: {error}")
        return

    if nuevo_traductor is not None:
        # El anterior no se cierra: puede estar terminando una traducción.
        referencia.traductor = nuevo_traductor
        if nueva.traduccion.motor == "ollama":
            crear_traductor_ollama(nueva.ollama).cargar_en_segundo_plano()
        # Un modelo que nadie va a usar le devuelve la memoria de video al juego.
        sin_uso = modelo_ollama_a_liberar(recarga.config, nueva)
        if sin_uso is not None:
            recarga.liberar_ollama(sin_uso)
    referencia.lineas_contexto = lineas_de_contexto(nueva)
    referencia.glosario = Glosario(nueva.perfil.ruta_glosario)
    if referencia.correcciones is not None:
        referencia.correcciones = Correcciones(nueva.traduccion.ruta_cache)
    recarga.config = nueva
    if cambios & SECCIONES_CAPTURA:
        reinicio.set()
    if "control" in cambios:
        control.cambiar_modo(nueva.control.modo)
    canal.actualizar_estado(
        motor=referencia.traductor.nombre,
        config_aplicada=recarga.vigilante.hash_actual,
        config_error=None,
        ocr_aviso=captura.aviso_ocr,
        config_aviso=AVISO_SERVIDOR if nueva.servidor != config_arranque.servidor else None,
    )


async def _cerrar_tareas(*tareas: asyncio.Task) -> None:
    """Cancela las tareas de una conexión y espera a que terminen.

    Con asyncio.wait y no gather: si mientras se espera llega una cancelación de
    afuera (anyio, al cerrarse la conexión), gather la vuelve a crear a partir de la
    última tarea, que puede haber terminado sin cancelarse, y se pierde el mensaje
    con que anyio la reconoce como suya; entonces anyio la deja escapar.
    """
    for tarea in tareas:
        tarea.cancel()
        tarea.add_done_callback(_consultar_excepcion)
    await asyncio.wait(tareas)


def _consultar_excepcion(tarea: asyncio.Task) -> None:
    # Consultada, asyncio no informa la excepción como "nunca recuperada" (gather lo hacía).
    if not tarea.cancelled():
        tarea.exception()


async def _enviar_mensajes(websocket: WebSocket, cola: asyncio.Queue[Mensaje]) -> None:
    while True:
        mensaje = await cola.get()
        await websocket.send_text(json.dumps(mensaje, ensure_ascii=False))


def _atajo_valido(texto: object) -> str | None:
    try:
        return str(leer_atajo(texto)) if isinstance(texto, str) else None
    except ErrorConfiguracion:
        return None


async def _recibir_mensajes(
    websocket: WebSocket,
    control: ControlCaptura,
    canal: CanalDialogos,
    pendientes: Pendientes,
    referencia: ReferenciaTraductor,
) -> None:
    """Pedidos del panel (traducir ahora) y de la página (sobre una línea: reintentar,
    traducir otra vez o corregir); recibir también avisa del cierre. Lo que no se
    reconoce se ignora."""
    while True:
        texto = await websocket.receive_text()
        try:
            mensaje = json.loads(texto)
        except ValueError:
            continue
        if not isinstance(mensaje, dict):
            continue
        if mensaje.get("tipo") == TIPO_TRADUCIR_AHORA:
            control.pedir()
            continue
        if mensaje.get("tipo") == TIPO_ATAJO:
            control.panel = websocket
            canal.actualizar_estado(atajo=_atajo_valido(mensaje.get("atajo")))
            continue
        id_entrada = mensaje.get("id")
        # bool es un int en Python: true no es un id.
        if not isinstance(id_entrada, int) or isinstance(id_entrada, bool):
            continue
        if mensaje.get("tipo") == TIPO_REINTENTAR:
            if canal.reintentar(id_entrada):
                pendientes.put_nowait(id_entrada)
        elif mensaje.get("tipo") == TIPO_OTRA_VEZ:
            if canal.pedir_otra_vez(id_entrada):
                pendientes.put_nowait(id_entrada)
        elif mensaje.get("tipo") == TIPO_CORREGIR:
            await _corregir(mensaje, canal, referencia.correcciones)
