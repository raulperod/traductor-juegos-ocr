"""Pruebas del servidor con fuente de diálogos y traductor falsos (sin pantalla ni OCR)."""

import asyncio
import queue
import threading
import time
from dataclasses import replace

import anyio
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from tests.ayudantes import CONFIG_VALIDA, escribir_config
from traductor.captura import ErrorCaptura
from traductor.canal import CanalDialogos
from traductor.configuracion import cargar_configuracion, guardar_valores, hash_configuracion
from traductor.en_vivo import ReferenciaTraductor
from traductor.estabilizador import Dialogo, FinDialogo, Opciones
from traductor.servidor import (
    ControlCaptura,
    _capturar,
    _cerrar_tareas,
    AVISO_SERVIDOR,
    NOMBRES_LOCALES,
    Recarga,
    crear_app,
    nombres_host_permitidos,
    origen_valido,
)
from traductor.traduccion.base import ErrorTraduccion
from traductor.traduccion.correcciones import Correcciones
from traductor.vigilancia import VigilanteConfiguracion

ESTADO_CONFIG_INICIAL = {"config_aplicada": None, "config_error": None, "config_aviso": None, "ocr_aviso": None, "error_desde": None}


class TraductorFalso:
    def __init__(self, nombre: str = "falso", prefijo: str = "ES"):
        self.nombre = nombre
        self._prefijo = prefijo

    async def traducir(self, texto, contexto=(), hablante=""):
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

    aviso_ocr = None

    async def leer_opciones(self):
        return ()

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
        "modo": "automatico",
        "leyendo": False,
        "atajo": None,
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
        "corregida": False,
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
        {"tipo": "traduccion", "id": 1, "traduccion": None, "error": "motor caído", "corregida": False},
        {"tipo": "traduccion", "id": 2, "traduccion": "ES:Goodbye", "error": None, "corregida": False},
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

        async def traducir(self, texto, contexto=(), hablante=""):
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


def iniciar_con_recarga(ruta, fuente, fabrica=None, traductor=None, liberar=None):
    canal = CanalDialogos(limite=10)
    recarga = Recarga(
        VigilanteConfiguracion(ruta),
        cargar_configuracion(ruta),
        fabrica or (lambda config: TraductorFalso("nuevo", "nuevo")),
        liberar or (lambda config: None),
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



# --- Modo manual: ráfagas a pedido por el WebSocket ---

PEDIDO = {"tipo": "traducir_ahora"}


class FuenteManual(FuenteControlada):
    """También atiende ráfagas: cada leer_una_vez() entrega el siguiente resultado
    (Dialogo, None o una excepción, que se lanza); con retener, espera a que la prueba
    active liberar. Cuenta los inicios y cierres de la captura continua."""

    def __init__(self, resultados=(), retener=False):
        super().__init__()
        self.resultados = list(resultados)
        self.lecturas = 0
        self.liberar = threading.Event()
        if not retener:
            self.liberar.set()
        self.inicios = 0
        self.cierres = 0
        generador_normal = self._generador

        async def generador():
            self.inicios += 1
            try:
                async for evento in generador_normal():
                    yield evento
            finally:
                self.cierres += 1

        self._generador = generador

    async def leer_una_vez(self):
        self.lecturas += 1
        while not self.liberar.is_set():
            await asyncio.sleep(0.01)
        resultado = self.resultados.pop(0) if self.resultados else None
        if isinstance(resultado, Exception):
            raise resultado
        return resultado


def ruta_manual(tmp_path):
    return escribir_config(tmp_path, CONFIG_VALIDA + '\n[control]\nmodo = "manual"\n')


def test_en_manual_no_se_captura_sin_pedido(tmp_path):
    fuente = FuenteManual()
    canal, cliente = iniciar_con_recarga(ruta_manual(tmp_path), fuente)
    with cliente:
        esperar(lambda: canal.estado["config_aplicada"] is not None)
        time.sleep(0.3)
        assert (fuente.inicios, fuente.lecturas) == (0, 0)
        assert canal.estado["modo"] == "manual" and canal.estado["capturando"] is False


def test_un_pedido_emite_el_dialogo_y_el_mismo_texto_se_vuelve_a_emitir(tmp_path):
    fuente = FuenteManual([dialogo("Hello"), dialogo("Hello")])
    canal, cliente = iniciar_con_recarga(ruta_manual(tmp_path), fuente)
    with cliente, cliente.websocket_connect("/ws") as ws:
        ws.send_json(PEDIDO)
        esperar(lambda: traduccion_de(canal, "Hello") == "viejo:Hello")
        ws.send_json(PEDIDO)
        esperar(lambda: len(canal.entradas) == 2)
        esperar(lambda: canal.estado["leyendo"] is False)


def test_un_pedido_durante_una_rafaga_se_descarta(tmp_path):
    fuente = FuenteManual([dialogo("Hello")], retener=True)
    canal, cliente = iniciar_con_recarga(ruta_manual(tmp_path), fuente)
    with cliente, cliente.websocket_connect("/ws") as ws:
        ws.send_json(PEDIDO)
        esperar(lambda: canal.estado["leyendo"] is True)
        ws.send_json(PEDIDO)
        ws.send_json(PEDIDO)
        time.sleep(0.2)  # que el servidor los reciba durante la ráfaga
        fuente.liberar.set()
        esperar(lambda: canal.estado["leyendo"] is False)
        time.sleep(0.2)
        assert fuente.lecturas == 1


def test_sin_texto_se_publica_el_fin_del_dialogo(tmp_path):
    fuente = FuenteManual([dialogo("Hello"), None])
    canal, cliente = iniciar_con_recarga(ruta_manual(tmp_path), fuente)
    with cliente, cliente.websocket_connect("/ws") as ws:
        ws.send_json(PEDIDO)
        esperar(lambda: traduccion_de(canal, "Hello") is not None)
        assert canal.estado["dialogo_visible"] is True
        ws.send_json(PEDIDO)
        esperar(lambda: canal.estado["dialogo_visible"] is False)
        assert len(canal.entradas) == 1


def test_error_en_una_rafaga_se_informa_y_el_siguiente_pedido_lo_retira(tmp_path):
    fuente = FuenteManual([ErrorCaptura("La región se sale del monitor"), dialogo("Hello")])
    canal, cliente = iniciar_con_recarga(ruta_manual(tmp_path), fuente)
    with cliente, cliente.websocket_connect("/ws") as ws:
        ws.send_json(PEDIDO)
        esperar(lambda: canal.estado["error"] == "No se pudo leer la región: La región se sale del monitor")
        esperar(lambda: canal.estado["leyendo"] is False)
        assert canal.estado["modo"] == "manual"
        ws.send_json(PEDIDO)
        esperar(lambda: traduccion_de(canal, "Hello") is not None)
        assert canal.estado["error"] is None


def test_en_automatico_el_pedido_se_ignora_y_no_queda_guardado(ruta):
    fuente = FuenteManual([dialogo("Hello")])
    canal, cliente = iniciar_con_recarga(ruta, fuente)  # CONFIG_VALIDA: automático
    with cliente, cliente.websocket_connect("/ws") as ws:
        esperar(lambda: fuente.inicios == 1)
        ws.send_json(PEDIDO)
        time.sleep(0.2)
        guardar_valores(ruta, {"control": {"modo": "manual"}})
        esperar(lambda: canal.estado["modo"] == "manual")
        time.sleep(0.3)
        assert fuente.lecturas == 0


def test_cambiar_de_modo_en_vivo_detiene_y_retoma_la_captura(ruta):
    fuente = FuenteManual()
    canal, cliente = iniciar_con_recarga(ruta, fuente)
    with cliente:
        esperar(lambda: fuente.inicios == 1 and canal.estado["capturando"] is True)
        assert canal.estado["modo"] == "automatico"
        guardar_valores(ruta, {"control": {"modo": "manual"}})
        esperar(
            lambda: fuente.cierres == 1
            and canal.estado["modo"] == "manual"
            and canal.estado["capturando"] is False
        )
        guardar_valores(ruta, {"control": {"modo": "automatico"}})
        esperar(lambda: fuente.inicios == 2 and canal.estado["capturando"] is True)


def test_cambios_rapidos_de_modo_dejan_una_sola_captura(ruta):
    fuente = FuenteManual()
    canal, cliente = iniciar_con_recarga(ruta, fuente)
    with cliente:
        esperar(lambda: fuente.inicios == 1)
        for modo in ("manual", "automatico", "manual", "automatico"):
            guardar_valores(ruta, {"control": {"modo": modo}})
            time.sleep(0.05)
        esperar(lambda: canal.estado["modo"] == "automatico" and canal.estado["capturando"] is True)
        time.sleep(0.6)
        assert fuente.inicios - fuente.cierres == 1


def test_mensajes_invalidos_no_cortan_la_conexion(tmp_path):
    fuente = FuenteManual([dialogo("Hello")])
    canal, cliente = iniciar_con_recarga(ruta_manual(tmp_path), fuente)
    with cliente, cliente.websocket_connect("/ws") as ws:
        ws.send_text("no es json")
        ws.send_json({"tipo": "otro"})
        ws.send_json([1, 2])
        ws.send_json(PEDIDO)
        esperar(lambda: traduccion_de(canal, "Hello") is not None)


def test_un_pedido_justo_despues_de_pasar_a_manual_no_se_pierde():
    # Pedido hecho entre el cambio de modo y el arranque de la tarea de pedidos.
    async def escenario():
        canal = CanalDialogos(limite=5)
        control = ControlCaptura("automatico")
        fuente = FuenteManual([dialogo("Hello")])
        tarea = asyncio.create_task(_capturar(fuente, canal, asyncio.Queue(), asyncio.Event(), control))
        await asyncio.sleep(0.05)
        control.cambiar_modo("manual")
        assert control.pedir()
        await asyncio.sleep(0.2)
        tarea.cancel()
        await asyncio.wait({tarea})
        return fuente.lecturas

    assert asyncio.run(escenario()) == 1


def test_varios_cambios_de_modo_seguidos_dejan_una_sola_captura():
    # Sin pasar por la vigilancia (que ve a lo sumo un cambio cada 0.5 s).
    async def escenario():
        canal = CanalDialogos(limite=5)
        control = ControlCaptura("automatico")
        fuente = FuenteManual()
        tarea = asyncio.create_task(_capturar(fuente, canal, asyncio.Queue(), asyncio.Event(), control))
        await asyncio.sleep(0.05)
        for modo in ("manual", "automatico", "manual", "automatico", "manual", "automatico"):
            control.cambiar_modo(modo)
            await asyncio.sleep(0)  # sin dar tiempo a que arranque cada tarea
        await asyncio.sleep(0.2)
        resultado = (fuente.inicios - fuente.cierres, canal.estado["modo"], canal.estado["capturando"])
        tarea.cancel()
        await asyncio.wait({tarea})
        return resultado

    assert asyncio.run(escenario()) == (1, "automatico", True)


# --- Liberar la memoria de video de Ollama ---


def ruta_con_ollama(tmp_path):
    # Un puerto sin nadie: la carga en segundo plano del modelo nuevo falla sin tocar un Ollama real.
    texto = CONFIG_VALIDA.replace('motor = "argos"', 'motor = "ollama"').replace(
        'url = "http://127.0.0.1:11434"', 'url = "http://127.0.0.1:9"'
    )
    return escribir_config(tmp_path, texto)


def test_pasar_a_argos_libera_el_modelo_de_ollama(tmp_path):
    ruta = ruta_con_ollama(tmp_path)
    liberados = []
    canal, cliente = iniciar_con_recarga(ruta, FuenteControlada(), liberar=liberados.append)
    with cliente:
        esperar(lambda: canal.estado["config_aplicada"] is not None)
        guardar_valores(ruta, {"traduccion": {"motor": "argos"}})
        esperar(lambda: liberados)
        assert [config.modelo for config in liberados] == ["qwen2.5:7b"]


def test_cambiar_de_modelo_libera_el_anterior(tmp_path):
    ruta = ruta_con_ollama(tmp_path)
    liberados = []
    canal, cliente = iniciar_con_recarga(ruta, FuenteControlada(), liberar=liberados.append)
    with cliente:
        esperar(lambda: canal.estado["config_aplicada"] is not None)
        guardar_valores(ruta, {"ollama": {"modelo": "hy-mt2:1.8b"}})
        esperar(lambda: liberados)
        assert [config.modelo for config in liberados] == ["qwen2.5:7b"]


def test_otros_cambios_de_ollama_no_liberan_el_modelo(tmp_path):
    ruta = ruta_con_ollama(tmp_path)
    liberados = []
    canal, cliente = iniciar_con_recarga(ruta, FuenteControlada(), liberar=liberados.append)
    with cliente:
        esperar(lambda: canal.estado["config_aplicada"] is not None)
        nuevo_hash = guardar_valores(ruta, {"ollama": {"temperatura": 0.7}})
        esperar(lambda: canal.estado["config_aplicada"] == nuevo_hash)
        assert liberados == []


def test_si_el_traductor_nuevo_falla_no_se_libera_nada(tmp_path):
    ruta = ruta_con_ollama(tmp_path)
    liberados = []

    def fabrica(config):
        raise ErrorTraduccion("No se encontró el modelo de Argos")

    canal, cliente = iniciar_con_recarga(ruta, FuenteControlada(), fabrica, liberar=liberados.append)
    with cliente:
        esperar(lambda: canal.estado["config_aplicada"] is not None)
        guardar_valores(ruta, {"traduccion": {"motor": "argos"}})
        esperar(lambda: canal.estado["config_error"] is not None)
        assert liberados == []  # se sigue traduciendo con Ollama


# --- Reintentar una traducción fallida (lo pide la página) ---


class TraductorQueFallaUnaVez(TraductorFalso):
    def __init__(self):
        super().__init__()
        self.llamadas = 0

    async def traducir(self, texto, contexto=(), hablante=""):
        self.llamadas += 1
        if self.llamadas == 1:
            raise RuntimeError("Ollama no respondió a tiempo")
        return await super().traducir(texto, contexto)


def test_reintentar_por_el_websocket_vuelve_a_traducir():
    canal = CanalDialogos(limite=5)
    traductor = TraductorQueFallaUnaVez()
    app = app_con(canal, fuente_tras_conexion(canal, [dialogo("Hello")]), traductor)
    with TestClient(app) as cliente, cliente.websocket_connect("/ws") as ws:
        esperar(lambda: canal.entradas and canal.entradas[0].error is not None)
        ws.send_json({"tipo": "reintentar", "id": canal.entradas[0].id})
        esperar(lambda: traduccion_de(canal, "Hello") == "ES:Hello")
        assert canal.entradas[0].error is None


def test_un_reintentar_invalido_se_ignora():
    canal = CanalDialogos(limite=5)
    app = app_con(canal, fuente_tras_conexion(canal, [dialogo("Hello")]))
    with TestClient(app) as cliente, cliente.websocket_connect("/ws") as ws:
        esperar(lambda: traduccion_de(canal, "Hello") == "ES:Hello")
        for mensaje in ({"tipo": "reintentar"}, {"tipo": "reintentar", "id": "1"}, {"tipo": "reintentar", "id": 99}):
            ws.send_json(mensaje)
        ws.send_json({"tipo": "reintentar", "id": True})
        time.sleep(0.2)
        assert traduccion_de(canal, "Hello") == "ES:Hello"


def test_el_estado_lleva_el_atajo_solo_mientras_el_panel_lo_tiene(ruta):
    canal, cliente = iniciar_con_recarga(ruta, FuenteControlada())
    with cliente:
        with cliente.websocket_connect("/ws") as panel:
            assert canal.estado["atajo"] is None  # el de config.toml no basta: puede estar ocupado
            panel.send_json({"tipo": "atajo_registrado", "atajo": "Ctrl+F8"})
            esperar(lambda: canal.estado["atajo"] == "Ctrl+F8")
            panel.send_json({"tipo": "atajo_registrado", "atajo": "<b>"})
            esperar(lambda: canal.estado["atajo"] is None)
            panel.send_json({"tipo": "atajo_registrado", "atajo": "F9"})
            esperar(lambda: canal.estado["atajo"] == "F9")
        esperar(lambda: canal.estado["atajo"] is None)  # se cerró el panel


# ---- Corregir y traducir otra vez ----


class TraductorVariable(TraductorFalso):
    def __init__(self):
        super().__init__()
        self.otra = "otra versión"

    async def traducir_de_nuevo(self, texto, contexto=(), hablante=""):
        if isinstance(self.otra, Exception):
            raise self.otra
        return self.otra


@pytest.fixture
def con_correcciones(tmp_path):
    """(canal, traductor, correcciones, app) con un diálogo "Hold on." ya emitido."""
    canal, traductor = CanalDialogos(limite=5), TraductorVariable()
    correcciones = Correcciones(tmp_path / "cache.sqlite")
    fuente = fuente_tras_conexion(canal, [dialogo("Hold on.")])
    app = crear_app(canal, fuente, ReferenciaTraductor(traductor, 0, correcciones), None)
    return canal, traductor, correcciones, app


def test_corregir_por_el_websocket_guarda_y_publica(con_correcciones):
    canal, _, correcciones, app = con_correcciones
    with TestClient(app) as cliente, cliente.websocket_connect("/ws") as ws:
        esperar(lambda: traduccion_de(canal, "Hold on.") == "ES:Hold on.")
        ws.send_json({"tipo": "corregir", "id": 1, "traduccion": "  Espera,\n amigo. "})
        esperar(lambda: traduccion_de(canal, "Hold on.") == "Espera, amigo.")
        assert canal.entradas[0].corregida
        assert correcciones.buscar("Hold on.") == "Espera, amigo."


def test_una_linea_corregida_no_pasa_por_el_motor(con_correcciones):
    canal, _, correcciones, app = con_correcciones
    correcciones.guardar("Hold on.", "Espera.")
    with TestClient(app) as cliente, cliente.websocket_connect("/ws"):
        esperar(lambda: traduccion_de(canal, "Hold on.") == "Espera.")
        assert canal.entradas[0].corregida


@pytest.mark.parametrize(
    "cambio",
    [{"traduccion": "   "}, {"traduccion": 5}, {"traduccion": "x" * 5001}, {"id": 99}, {"id": True}, {"id": "1"}],
)
def test_una_correccion_invalida_se_ignora(con_correcciones, cambio):
    canal, _, correcciones, app = con_correcciones
    with TestClient(app) as cliente, cliente.websocket_connect("/ws") as ws:
        esperar(lambda: traduccion_de(canal, "Hold on.") == "ES:Hold on.")
        ws.send_json({"tipo": "corregir", "id": 1, "traduccion": "Espera."} | cambio)
        ws.send_json({"tipo": "corregir", "id": 1, "traduccion": "Aguarda."})  # la conexión sigue
        esperar(lambda: traduccion_de(canal, "Hold on.") == "Aguarda.")


def test_si_no_se_puede_guardar_la_correccion_se_avisa_y_no_se_aplica(con_correcciones, monkeypatch):
    canal, _, correcciones, app = con_correcciones

    def fallar(*_):
        raise ErrorTraduccion("No se pudo guardar la corrección")

    monkeypatch.setattr(correcciones, "guardar", fallar)
    with TestClient(app) as cliente, cliente.websocket_connect("/ws") as ws:
        esperar(lambda: traduccion_de(canal, "Hold on.") == "ES:Hold on.")
        ws.send_json({"tipo": "corregir", "id": 1, "traduccion": "Espera."})
        while (mensaje := ws.receive_json())["tipo"] != "aviso_linea":
            pass
        assert mensaje == {"tipo": "aviso_linea", "id": 1, "texto": "No se pudo guardar la corrección"}
        assert traduccion_de(canal, "Hold on.") == "ES:Hold on."


def test_traducir_otra_vez_reemplaza_y_quita_la_correccion(con_correcciones):
    canal, _, correcciones, app = con_correcciones
    correcciones.guardar("Hold on.", "Espera.")
    with TestClient(app) as cliente, cliente.websocket_connect("/ws") as ws:
        esperar(lambda: traduccion_de(canal, "Hold on.") == "Espera.")
        ws.send_json({"tipo": "traducir_otra_vez", "id": 1})
        esperar(lambda: traduccion_de(canal, "Hold on.") == "otra versión")
        esperar(lambda: correcciones.buscar("Hold on.") is None)


@pytest.mark.parametrize(
    ("otra", "aviso"),
    [
        (RuntimeError("motor caído"), "No se pudo traducir otra vez: motor caído"),
        ("Espera.", "El modelo volvió a dar la misma traducción"),
    ],
)
def test_otra_version_fallida_o_igual_conserva_la_correccion(con_correcciones, otra, aviso):
    canal, traductor, correcciones, app = con_correcciones
    correcciones.guardar("Hold on.", "Espera.")
    traductor.otra = otra
    with TestClient(app) as cliente, cliente.websocket_connect("/ws") as ws:
        esperar(lambda: traduccion_de(canal, "Hold on.") == "Espera.")
        ws.send_json({"tipo": "traducir_otra_vez", "id": 1})
        while (mensaje := ws.receive_json())["tipo"] != "aviso_linea":
            pass
        assert mensaje["texto"] == aviso
        assert traduccion_de(canal, "Hold on.") == "Espera."
        assert correcciones.buscar("Hold on.") == "Espera."


def test_si_sale_la_misma_se_vuelve_a_pedir(con_correcciones):
    canal, traductor, _, app = con_correcciones
    respuestas = ["ES:Hold on.", "ES:Hold on.", "Aguarda."]

    async def de_nuevo(texto, contexto=(), hablante=""):
        return respuestas.pop(0)

    traductor.traducir_de_nuevo = de_nuevo
    with TestClient(app) as cliente, cliente.websocket_connect("/ws") as ws:
        esperar(lambda: traduccion_de(canal, "Hold on.") == "ES:Hold on.")
        ws.send_json({"tipo": "traducir_otra_vez", "id": 1})
        esperar(lambda: traduccion_de(canal, "Hold on.") == "Aguarda.")


def test_cambiar_la_ruta_de_la_cache_cambia_las_correcciones(ruta):
    canal = CanalDialogos(limite=5)
    config = cargar_configuracion(ruta)
    referencia = ReferenciaTraductor(TraductorFalso(), 0, Correcciones(config.traduccion.ruta_cache))
    recarga = Recarga(VigilanteConfiguracion(ruta), config, lambda _config: TraductorFalso())
    with TestClient(crear_app(canal, FuenteControlada(), referencia, None, recarga)):
        guardar_valores(ruta, {"traduccion": {"ruta_cache": "otra/c.sqlite"}})
        esperar(lambda: referencia.correcciones.ruta.name == "c.sqlite")


def test_cambiar_de_perfil_arma_el_traductor_con_su_glosario(ruta):
    rutas = []

    def fabrica(config):
        rutas.append(config.perfil.ruta_glosario.name)
        return TraductorFalso()

    canal, cliente = iniciar_con_recarga(ruta, FuenteControlada(), fabrica)
    with cliente:
        esperar(lambda: canal.estado["config_aplicada"] is not None)
        guardar_valores(ruta, {"perfil": {"activo": "Skyrim"}})
        esperar(lambda: rutas == ["Skyrim.glosario.json"])


# ---- Quien habla y opciones de respuesta ----


def test_el_hablante_llega_al_traductor_y_a_la_pagina_con_el_glosario(tmp_path):
    from traductor.traduccion.glosario import Glosario, guardar_glosario

    guardar_glosario(tmp_path / "g.json", {"Blacksmith": "Herrero"})
    traductor, vistos = TraductorFalso(), []

    async def traducir(texto, contexto=(), hablante=""):
        vistos.append(hablante)
        return "ES"

    traductor.traducir = traducir
    canal, fuente = CanalDialogos(limite=5), FuenteControlada()
    referencia = ReferenciaTraductor(traductor, 0, glosario=Glosario(tmp_path / "g.json"))
    fuente.poner(replace(dialogo("Hi"), hablante="Blacksmith"))
    with TestClient(crear_app(canal, fuente, referencia, None)):
        esperar(lambda: canal.entradas and canal.entradas[0].traduccion)
    assert canal.entradas[0].hablante == "Herrero" and vistos == ["Herrero"]


def opciones_en(canal):
    return [(opcion["traduccion"], bool(opcion["error"])) for opcion in canal._opciones]


def test_las_opciones_se_traducen_una_por_una_y_una_falla_no_frena_las_demas():
    canal, fuente = CanalDialogos(limite=5), FuenteControlada()
    with TestClient(app_con(canal, fuente)):
        fuente.poner(Opciones(("Yes.", "falla", "Bye.")))
        esperar(lambda: opciones_en(canal) == [("ES:Yes.", False), (None, True), ("ES:Bye.", False)])
        fuente.poner(Opciones(()))
        esperar(lambda: opciones_en(canal) == [])


def test_en_manual_el_pedido_tambien_trae_las_opciones(tmp_path):
    fuente = FuenteManual([dialogo("Hi")])

    async def leer_opciones():
        return ("Yes.",)

    fuente.leer_opciones = leer_opciones
    canal, cliente = iniciar_con_recarga(ruta_manual(tmp_path), fuente)
    with cliente, cliente.websocket_connect("/ws") as ws:
        esperar(lambda: canal.estado["modo"] == "manual" and not canal.estado["capturando"])
        ws.send_json(PEDIDO)
        esperar(lambda: opciones_en(canal) == [("viejo:Yes.", False)])


def test_el_aviso_del_ocr_llega_al_estado():
    canal, fuente = CanalDialogos(limite=5), FuenteControlada()
    fuente.aviso_ocr = "falló RapidOCR"
    with TestClient(app_con(canal, fuente)):
        fuente.poner(dialogo("Hi"))
        esperar(lambda: canal.estado["ocr_aviso"] == "falló RapidOCR")


def test_el_aviso_del_ocr_se_ve_sin_esperar_un_dialogo():
    canal, fuente = CanalDialogos(limite=5), FuenteControlada()
    fuente.aviso_ocr = "falta RapidOCR"
    with TestClient(app_con(canal, fuente)):
        esperar(lambda: canal.estado["ocr_aviso"] == "falta RapidOCR")
