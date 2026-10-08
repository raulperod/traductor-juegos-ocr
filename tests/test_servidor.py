"""Pruebas del servidor con fuente de diálogos y traductor falsos (sin pantalla ni OCR)."""

import asyncio
import queue
import time

import anyio
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from tests.ayudantes import CONFIG_VALIDA, escribir_config
from traductor.captura import ErrorCaptura
from traductor.canal import CanalDialogos
from traductor.configuracion import cargar_configuracion, guardar_valores, hash_configuracion
from traductor.en_vivo import ReferenciaTraductor
from traductor.estabilizador import Dialogo, FinDialogo
from traductor.servidor import (
    _cerrar_tareas,
    AVISO_SERVIDOR,
    NOMBRES_LOCALES,
    Recarga,
    crear_app,
    nombres_host_permitidos,
    origen_valido,
)
from traductor.traduccion.base import ErrorTraduccion
from traductor.vigilancia import VigilanteConfiguracion

ESTADO_CONFIG_INICIAL = {"config_aplicada": None, "config_error": None, "config_aviso": None}


class TraductorFalso:
    def __init__(self, nombre: str = "falso", prefijo: str = "ES"):
        self.nombre = nombre
        self._prefijo = prefijo

    async def traducir(self, texto, contexto=()):
        if "falla" in texto:
            raise RuntimeError("motor caído")
        return f"{self._prefijo}:{texto}"


class FuenteFija:
    """FuenteReconfigurable de prueba: los eventos salen del generador dado."""

    def __init__(self, generador, error_al_aplicar: Exception | None = None):
        self._generador = generador
        self._error_al_aplicar = error_al_aplicar
        self.aplicadas = []

    def eventos(self):
        return self._generador()

    def aplicar(self, config):
        if self._error_al_aplicar is not None:
            raise self._error_al_aplicar
        self.aplicadas.append(config)


class FuenteControlada(FuenteFija):
    """Emite los eventos que la prueba le pasa con poner(), en cualquier momento."""

    def __init__(self, error_al_aplicar: Exception | None = None):
        self._pendientes: queue.Queue = queue.Queue()

        async def generador():
            while True:
                try:
                    yield self._pendientes.get_nowait()
                except queue.Empty:
                    await asyncio.sleep(0.01)

        super().__init__(generador, error_al_aplicar)

    def poner(self, evento) -> None:
        self._pendientes.put(evento)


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

    return FuenteFija(fuente)


def app_con(canal, fuente, traductor=None, lineas_contexto=0, nombres_host=None, recarga=None):
    referencia = ReferenciaTraductor(traductor or TraductorFalso(), lineas_contexto)
    return crear_app(canal, fuente, referencia, nombres_host, recarga)


def recibir(websocket, cantidad: int) -> list[dict]:
    return [websocket.receive_json() for _ in range(cantidad)]


def esperar(condicion, segundos: float = 3.0) -> None:
    limite = time.monotonic() + segundos
    while time.monotonic() < limite:
        if condicion():
            return
        time.sleep(0.02)
    raise AssertionError("la condición no se cumplió a tiempo")


def traduccion_de(canal: CanalDialogos, original: str) -> str | None:
    return next((e.traduccion for e in canal.entradas if e.original == original), None)


def test_sirve_la_pagina():
    canal = CanalDialogos(limite=5)
    app = app_con(canal, fuente_tras_conexion(canal, []), nombres_host=NOMBRES_LOCALES)
    with TestClient(app) as cliente:
        respuesta = cliente.get("/")
        assert respuesta.status_code == 200
        assert "<title>Traductor de diálogos</title>" in respuesta.text
        assert cliente.get("/app.js").status_code == 200


def test_flujo_completo_con_ampliacion():
    canal = CanalDialogos(limite=5)
    dialogos = [dialogo("Hello"), dialogo("Hello there, friend.", amplia_anterior=True)]
    app = app_con(canal, fuente_tras_conexion(canal, dialogos))
    with TestClient(app) as cliente, cliente.websocket_connect("/ws") as websocket:
        estado, historial, primero, segundo, traduccion = recibir(websocket, 5)

    assert estado == {
        "tipo": "estado",
        "capturando": True,
        "motor": "falso",
        "error": None,
        "dialogo_visible": False,
        **ESTADO_CONFIG_INICIAL,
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
    app = app_con(canal, fuente_tras_conexion(canal, eventos))
    with TestClient(app) as cliente, cliente.websocket_connect("/ws") as websocket:
        mensajes = recibir(websocket, 5)

    tipos = [m["tipo"] for m in mensajes]
    assert tipos.count("dialogo") == 1
    estados = [m for m in mensajes if m["tipo"] == "estado"]
    assert estados[-1]["dialogo_visible"] is False


def test_error_del_traductor_se_informa_y_sigue_traduciendo():
    canal = CanalDialogos(limite=5)
    dialogos = [dialogo("esto falla"), dialogo("Goodbye")]
    app = app_con(canal, fuente_tras_conexion(canal, dialogos))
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
    app = app_con(canal, fuente)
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
    app = app_con(canal, fuente_tras_conexion(canal, dialogos), traductor, lineas_contexto=3)
    with TestClient(app) as cliente, cliente.websocket_connect("/ws") as websocket:
        mensajes = recibir(websocket, 7)

    assert [(c.original, c.traduccion) for c in traductor.contextos[1]] == [("Hello", "ES:Hello")]
    assert traductor.contextos[0] == []
    estados = [m["motor"] for m in mensajes if m["tipo"] == "estado"]
    assert estados == ["ollama", "argos (respaldo)"]


def test_rechaza_websocket_de_otro_origen():
    canal = CanalDialogos(limite=5)
    app = app_con(canal, fuente_tras_conexion(canal, []))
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


# --- Recarga en vivo de config.toml ---


@pytest.fixture
def ruta(tmp_path):
    return escribir_config(tmp_path, CONFIG_VALIDA)


def iniciar_con_recarga(ruta, fuente, fabrica=None, traductor=None):
    canal = CanalDialogos(limite=10)
    recarga = Recarga(
        VigilanteConfiguracion(ruta),
        cargar_configuracion(ruta),
        fabrica or (lambda config: TraductorFalso("nuevo", "nuevo")),
    )
    app = app_con(canal, fuente, traductor or TraductorFalso("viejo", "viejo"), recarga=recarga)
    return canal, TestClient(app)


def test_recarga_publica_config_aplicada_con_el_hash_del_archivo(ruta):
    canal, cliente = iniciar_con_recarga(ruta, FuenteControlada())
    with cliente:
        esperar(lambda: canal.estado["config_aplicada"] == hash_configuracion(ruta.read_bytes()))
        nuevo_hash = guardar_valores(ruta, {"overlay": {"tamano_letra": 40}})
        esperar(lambda: canal.estado["config_aplicada"] == nuevo_hash)


def test_recarga_aplica_preprocesado_a_la_captura(ruta):
    fuente = FuenteControlada()
    canal, cliente = iniciar_con_recarga(ruta, fuente)
    with cliente:
        esperar(lambda: canal.estado["config_aplicada"] is not None)
        assert fuente.aplicadas == []  # la primera revisión no trae cambios
        guardar_valores(ruta, {"preprocesado": {"invertir": True}})
        esperar(lambda: fuente.aplicadas and fuente.aplicadas[-1].preprocesado.invertir)


def test_recarga_sin_cambios_de_captura_no_llama_a_aplicar(ruta):
    fuente = FuenteControlada()
    canal, cliente = iniciar_con_recarga(ruta, fuente)
    with cliente:
        nuevo_hash = guardar_valores(ruta, {"overlay": {"tamano_letra": 40}})
        esperar(lambda: canal.estado["config_aplicada"] == nuevo_hash)
        assert fuente.aplicadas == []


def test_recarga_intercambia_el_traductor(ruta):
    fuente = FuenteControlada()
    canal, cliente = iniciar_con_recarga(ruta, fuente)
    with cliente:
        esperar(lambda: canal.estado["motor"] == "viejo")
        guardar_valores(ruta, {"argos": {"hilos": 2}})
        esperar(lambda: canal.estado["motor"] == "nuevo")
        fuente.poner(dialogo("Hello"))
        esperar(lambda: traduccion_de(canal, "Hello") == "nuevo:Hello")


def test_recarga_invalida_publica_config_error_y_conserva_todo(ruta):
    fuente = FuenteControlada()
    canal, cliente = iniciar_con_recarga(ruta, fuente)
    with cliente:
        hash_inicial = hash_configuracion(ruta.read_bytes())
        esperar(lambda: canal.estado["config_aplicada"] == hash_inicial)
        # A mano, sin pasar por la validación de guardar_valores.
        escribir_config(ruta.parent, CONFIG_VALIDA.replace("intervalo_ms = 200", "intervalo_ms = 10"))
        esperar(lambda: "intervalo_ms" in (canal.estado["config_error"] or ""))
        assert canal.estado["config_aplicada"] == hash_inicial
        assert fuente.aplicadas == []
        # Al corregirlo, el error desaparece.
        escribir_config(ruta.parent, CONFIG_VALIDA)
        esperar(lambda: canal.estado["config_error"] is None)


def test_recarga_error_al_aplicar_publica_config_error(ruta):
    fuente = FuenteControlada(error_al_aplicar=ErrorCaptura("La región se sale del monitor"))
    canal, cliente = iniciar_con_recarga(ruta, fuente)
    with cliente:
        hash_inicial = hash_configuracion(ruta.read_bytes())
        esperar(lambda: canal.estado["config_aplicada"] == hash_inicial)
        guardar_valores(ruta, {"captura": {"izquierda": 50}})
        esperar(lambda: "se sale del monitor" in (canal.estado["config_error"] or ""))
        assert canal.estado["config_aplicada"] == hash_inicial


def test_recarga_falla_del_traductor_conserva_el_anterior(ruta):
    def fabrica_rota(config):
        raise ErrorTraduccion("falta el modelo")

    fuente = FuenteControlada()
    canal, cliente = iniciar_con_recarga(ruta, fuente, fabrica=fabrica_rota)
    with cliente:
        esperar(lambda: canal.estado["config_aplicada"] is not None)
        guardar_valores(ruta, {"argos": {"hilos": 2}})
        esperar(lambda: "falta el modelo" in (canal.estado["config_error"] or ""))
        fuente.poner(dialogo("Hello"))
        esperar(lambda: traduccion_de(canal, "Hello") == "viejo:Hello")


def test_cambio_en_servidor_publica_aviso(ruta):
    canal, cliente = iniciar_con_recarga(ruta, FuenteControlada())
    with cliente:
        esperar(lambda: canal.estado["config_aplicada"] is not None)
        guardar_valores(ruta, {"servidor": {"historial": 10}})
        esperar(lambda: canal.estado["config_aviso"] == AVISO_SERVIDOR)
        assert AVISO_SERVIDOR == "Los cambios de [servidor] se aplican al reiniciar"
        guardar_valores(ruta, {"servidor": {"historial": 50}})
        esperar(lambda: canal.estado["config_aviso"] is None)


class FuenteQueFallaUnaVez(FuenteControlada):
    """La primera vez que se piden los eventos falla, como un OCR que rechaza la imagen."""

    def __init__(self):
        super().__init__()
        self.inicios = 0
        generador_normal = self._generador

        async def generador():
            self.inicios += 1
            if self.inicios == 1:
                raise RuntimeError("La imagen mide 10560x1430")
            async for evento in generador_normal():
                yield evento

        self._generador = generador


def test_captura_detenida_se_reanuda_al_aplicar_una_configuracion_nueva(ruta):
    fuente = FuenteQueFallaUnaVez()
    canal, cliente = iniciar_con_recarga(ruta, fuente)
    with cliente:
        esperar(lambda: "La imagen mide" in (canal.estado["error"] or ""))
        assert canal.estado["capturando"] is False

        guardar_valores(ruta, {"preprocesado": {"escala": 1.0}})
        esperar(lambda: canal.estado["capturando"] is True and canal.estado["error"] is None)
        fuente.poner(dialogo("Hello"))
        esperar(lambda: traduccion_de(canal, "Hello") is not None)
        assert fuente.inicios == 2


def test_captura_detenida_no_se_reanuda_por_cambios_ajenos_a_la_captura(ruta):
    fuente = FuenteQueFallaUnaVez()
    canal, cliente = iniciar_con_recarga(ruta, fuente)
    with cliente:
        esperar(lambda: canal.estado["error"] is not None)
        nuevo_hash = guardar_valores(ruta, {"overlay": {"tamano_letra": 40}})
        esperar(lambda: canal.estado["config_aplicada"] == nuevo_hash)
        assert fuente.inicios == 1
        assert canal.estado["capturando"] is False


def test_cerrar_tareas_no_esconde_la_cancelacion_de_anyio():
    # Al desconectarse un cliente, /ws cancela el envío y espera a que termine. Si en
    # ese momento llega la cancelación de anyio (TestClient cierra la sesión enseguida)
    # y la recepción ya había terminado, la espera no debe convertirla en otra
    # CancelledError: anyio no la reconocería como suya y la dejaría escapar
    # (fallaba de vez en cuando test_error_del_traductor_se_informa_y_sigue_traduciendo).
    async def envio():
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            await asyncio.sleep(0.05)  # tarda un poco en terminar tras cancelarla
            raise

    async def recepcion():
        return None  # llegó la desconexión

    async def escenario():
        with anyio.CancelScope() as alcance:
            tareas = [asyncio.create_task(envio()), asyncio.create_task(recepcion())]
            await asyncio.wait(tareas, return_when=asyncio.FIRST_COMPLETED)
            asyncio.get_running_loop().call_later(0.01, alcance.cancel)
            await _cerrar_tareas(*tareas)
        return alcance.cancelled_caught

    assert asyncio.run(escenario()) is True

