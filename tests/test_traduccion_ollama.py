"""Pruebas del motor Ollama contra un servidor falso que imita su API.

La prueba con el Ollama real se omite si no está corriendo o le falta el modelo.
"""

import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from traductor.configuracion import cargar_configuracion
from traductor.traduccion import crear_traductor_ollama
from traductor.traduccion.base import ErrorTraduccion, LineaContexto
from traductor.traduccion.ollama import (
    MODELO_HY_MT2,
    MODELOS_HY_MT,
    PEDIDO_HY_MT,
    PLANTILLA_HY_MT,
    PLANTILLA_HY_MT_7B,
    VARIANTE_DE_FABRICA,
    TraductorOllama,
    armar_mensajes,
    armar_mensajes_hy_mt,
    comando_para_instalar,
    instalar_hy_mt,
    limpiar_respuesta,
    modelo_hy_mt_a_instalar,
    quitar_hablante,
    usa_formato_hy_mt,
)


class ServidorOllamaFalso:
    """Imita /api/tags, /api/ps, /api/chat y /api/generate; se configura por atributos."""

    def __init__(self):
        self.peticiones: list[tuple[str, dict | None]] = []
        self.respuesta = "¡Hola, viajero!"
        self.modelos = ["qwen2.5:7b"]  # descargados
        self.cargados = ["qwen2.5:7b"]  # en memoria
        self.codigo = 200
        self.error = "model 'qwen2.5:7b' not found"
        self.demora_s = 0.0
        falso = self

        class Manejador(BaseHTTPRequestHandler):
            def do_GET(self):
                falso.peticiones.append((self.path, None))
                nombres = falso.cargados if self.path == "/api/ps" else falso.modelos
                self._responder({"models": [{"name": nombre} for nombre in nombres]})

            def do_DELETE(self):
                largo = int(self.headers.get("Content-Length", 0))
                falso.peticiones.append((self.path, json.loads(self.rfile.read(largo) or b"{}")))
                # Como el Ollama real: 200 sin cuerpo.
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_POST(self):
                largo = int(self.headers.get("Content-Length", 0))
                cuerpo = json.loads(self.rfile.read(largo) or b"{}")
                falso.peticiones.append((self.path, cuerpo))
                time.sleep(falso.demora_s)
                if falso.codigo != 200:
                    self._responder({"error": falso.error}, falso.codigo)
                elif self.path == "/api/chat":
                    self._responder({"message": {"role": "assistant", "content": falso.respuesta}})
                else:
                    self._responder({"done": True})

            def _responder(self, datos, codigo=200):
                cuerpo = json.dumps(datos).encode("utf-8")
                self.send_response(codigo)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(cuerpo)))
                self.end_headers()
                self.wfile.write(cuerpo)

            def log_message(self, *_):
                pass

        class Servidor(ThreadingHTTPServer):
            daemon_threads = True

            def handle_error(self, *_):
                pass  # el cliente cortó por tiempo de espera: es lo que se prueba

        self._servidor = Servidor(("127.0.0.1", 0), Manejador)
        self.url = f"http://127.0.0.1:{self._servidor.server_address[1]}"
        threading.Thread(target=self._servidor.serve_forever, daemon=True).start()

    def cerrar(self):
        self._servidor.shutdown()
        self._servidor.server_close()


@pytest.fixture
def falso():
    servidor = ServidorOllamaFalso()
    yield servidor
    servidor.cerrar()


def crear(url: str, tiempo_espera_s: float = 5.0) -> TraductorOllama:
    return TraductorOllama(
        url=url,
        modelo="qwen2.5:7b",
        variante="español latinoamericano neutro",
        temperatura=0.2,
        tiempo_espera_s=tiempo_espera_s,
    )


def traducir(traductor, texto, contexto=()):
    return asyncio.run(traductor.traducir(texto, contexto))


# --- Prompt y limpieza de la respuesta ---


def test_mensajes_sin_contexto():
    sistema, usuario = armar_mensajes("Hello there", [], "español latinoamericano neutro")
    assert sistema["role"] == "system"
    assert "español latinoamericano neutro" in sistema["content"]
    assert usuario == {"role": "user", "content": "Translate this line:\nHello there"}


def test_mensajes_con_contexto():
    contexto = [LineaContexto("Hi, Mara.", "Hola, Mara."), LineaContexto("Ready?", "¿Lista?")]
    _, usuario = armar_mensajes("Let's go.", contexto, "español")
    assert usuario["content"] == (
        "Previous lines (context only):\n"
        "EN: Hi, Mara.\nES: Hola, Mara.\n"
        "EN: Ready?\nES: ¿Lista?\n"
        "\n"
        "Translate this line:\nLet's go."
    )


@pytest.mark.parametrize(
    "respuesta, esperado",
    [
        ("¡Hola, viajero!", "¡Hola, viajero!"),
        ('  "¡Hola, viajero!"  ', "¡Hola, viajero!"),
        ("«Vamos.»", "Vamos."),
        ("Traducción: Vamos ya.", "Vamos ya."),
        ("<think>El usuario quiere...</think>\n¿Listo?", "¿Listo?"),
        ("Tengo pociones.\n\nNota: 'wares' se tradujo como mercancías.", "Tengo pociones."),
        ("Línea uno\ny dos", "Línea uno y dos"),
        ("", ""),
    ],
)
def test_limpiar_respuesta(respuesta, esperado):
    assert limpiar_respuesta(respuesta) == esperado


# --- Comunicación con la API ---


def test_traduce_y_envia_la_peticion_esperada(falso):
    contexto = [LineaContexto("Hi.", "Hola.")]
    assert traducir(crear(falso.url), "Hello, traveler!", contexto) == "¡Hola, viajero!"
    ruta, cuerpo = falso.peticiones[-1]
    assert ruta == "/api/chat"
    assert cuerpo["model"] == "qwen2.5:7b"
    assert cuerpo["stream"] is False
    assert cuerpo["options"]["temperature"] == 0.2
    assert "EN: Hi.\nES: Hola." in cuerpo["messages"][1]["content"]


def test_pide_traducir_sin_razonar(falso):
    # Qwen 3.5 razona si no se le apaga: gastaba los MAXIMO_TOKENS_RESPUESTA en el
    # razonamiento y la traducción llegaba vacía (todas las líneas iban al respaldo).
    traducir(crear(falso.url), "Hello, traveler!")
    _, cuerpo = falso.peticiones[-1]
    assert cuerpo["think"] is False


def test_nombre_incluye_el_modelo(falso):
    assert crear(falso.url).nombre == "ollama/qwen2.5:7b"


def test_texto_vacio_no_llama_a_ollama(falso):
    assert traducir(crear(falso.url), "   ") == ""
    assert falso.peticiones == []


def test_error_http_incluye_el_detalle(falso):
    falso.codigo = 404
    with pytest.raises(ErrorTraduccion, match="404: model 'qwen2.5:7b' not found"):
        traducir(crear(falso.url), "Hello")


def test_respuesta_vacia_es_un_error(falso):
    falso.respuesta = "  "
    with pytest.raises(ErrorTraduccion, match="respuesta vacía"):
        traducir(crear(falso.url), "Hello")


def test_tiempo_de_espera(falso):
    falso.demora_s = 1.0
    inicio = time.monotonic()
    with pytest.raises(ErrorTraduccion, match="no responde"):
        traducir(crear(falso.url, tiempo_espera_s=0.3), "Hello")
    assert time.monotonic() - inicio < 0.9


def test_servidor_apagado():
    servidor = ServidorOllamaFalso()
    url = servidor.url
    servidor.cerrar()
    with pytest.raises(ErrorTraduccion, match="no responde"):
        traducir(crear(url), "Hello")


def test_verificar_con_modelo_instalado(falso):
    assert crear(falso.url).verificar() is None


def test_verificar_modelo_sin_etiqueta(falso):
    falso.modelos = ["qwen2.5:latest"]
    traductor = TraductorOllama(falso.url, "qwen2.5", "español", 0.2, 5.0)
    assert traductor.verificar() is None


def test_verificar_sin_el_modelo(falso):
    falso.modelos = ["llama3.1:8b"]
    assert "ollama pull qwen2.5:7b" in crear(falso.url).verificar()


def test_verificar_sin_ollama():
    servidor = ServidorOllamaFalso()
    url = servidor.url
    servidor.cerrar()
    assert "winget install Ollama.Ollama" in crear(url).verificar()


def test_precargar_pide_cargar_el_modelo(falso):
    crear(falso.url).precargar()
    ruta, cuerpo = falso.peticiones[-1]
    assert ruta == "/api/generate"
    assert cuerpo["model"] == "qwen2.5:7b"


def esperar_peticion(falso, ruta: str, segundos: float = 2.0) -> bool:
    limite = time.monotonic() + segundos
    while time.monotonic() < limite:
        if any(peticion[0] == ruta for peticion in falso.peticiones):
            return True
        time.sleep(0.02)
    return False


def test_modelo_sin_cargar_falla_rapido_y_lo_carga_aparte(falso):
    # Si se esperara la carga dentro del tiempo de espera, Ollama la abortaría al cortar.
    falso.cargados = []
    with pytest.raises(ErrorTraduccion, match="cargando qwen2.5:7b"):
        traducir(crear(falso.url, tiempo_espera_s=0.5), "Hello")
    assert esperar_peticion(falso, "/api/generate")
    assert not any(ruta == "/api/chat" for ruta, _ in falso.peticiones)


def test_no_lanza_dos_cargas_a_la_vez(falso):
    falso.cargados = []
    falso.demora_s = 0.5  # la carga tarda
    traductor = crear(falso.url)
    traductor.cargar_en_segundo_plano()
    traductor.cargar_en_segundo_plano()
    assert esperar_peticion(falso, "/api/generate")
    time.sleep(0.6)
    assert [ruta for ruta, _ in falso.peticiones].count("/api/generate") == 1


# --- Ollama real ---


@pytest.fixture(scope="module")
def ollama_real():
    traductor = crear_traductor_ollama(cargar_configuracion().ollama)
    aviso = traductor.verificar()
    if aviso is not None:
        pytest.skip(f"Ollama real no disponible: {aviso}")
    traductor.precargar()  # la primera carga en la GPU puede tardar decenas de segundos
    return traductor


def test_traduccion_real(ollama_real):
    traduccion = traducir(ollama_real, "Welcome, traveler! Would you like to see my wares?")
    assert "viajer" in traduccion.lower()
    assert "Welcome" not in traduccion


def test_listar_modelos(falso):
    assert crear(falso.url).listar_modelos() == ["qwen2.5:7b"]


def test_listar_modelos_sin_ollama():
    servidor = ServidorOllamaFalso()
    url = servidor.url
    servidor.cerrar()
    with pytest.raises(ErrorTraduccion, match="no responde"):
        crear(url).listar_modelos()


def test_modelo_instalado_tolera_la_etiqueta_latest(falso):
    traductor = TraductorOllama(falso.url, "qwen2.5", "español", 0.2, 5.0)
    assert traductor.modelo_instalado(["qwen2.5:latest", "gemma2:9b"])
    assert not traductor.modelo_instalado(["gemma2:9b"])


# --- Hy-MT2 ---


def test_mensajes_hy_mt_sin_contexto():
    assert armar_mensajes_hy_mt("Run!", [], "español latinoamericano neutro") == [
        {
            "role": "user",
            "content": "Translate the following text into español latinoamericano neutro (Spanish). "
            "Note that you should only output the translated result without any additional "
            "explanation:\n\nRun!",
        }
    ]


def test_mensajes_hy_mt_con_el_contexto_como_turnos_anteriores():
    # Con el contexto como "información de fondo" (el formato oficial), el modelo de 1.8B
    # traducía la consigna entera en lugar de la línea; como conversación previa, no.
    contexto = [LineaContexto("Hi, Mara.", "Hola, Mara."), LineaContexto("Ready?", "¿Lista?")]
    mensajes = armar_mensajes_hy_mt("Let's go.", contexto, "español")
    assert [m["role"] for m in mensajes] == ["user", "assistant", "user", "assistant", "user"]
    assert [m["content"] for m in mensajes[0::2]] == [
        PEDIDO_HY_MT.format(variante="español", texto=texto) for texto in ("Hi, Mara.", "Ready?", "Let's go.")
    ]
    assert [m["content"] for m in mensajes[1::2]] == ["Hola, Mara.", "¿Lista?"]


@pytest.mark.parametrize(
    "modelo, esperado",
    [
        ("hy-mt2:1.8b", True),
        ("HY-MT2-7B", True),
        ("hf.co/tencent/Hy-MT2-1.8B-GGUF:Q8_0", True),
        ("gemma2:9b", False),
        ("qwen2.5:7b", False),
    ],
)
def test_el_formato_se_elige_por_el_nombre_del_modelo(modelo, esperado):
    assert usa_formato_hy_mt(modelo) is esperado


def test_con_hy_mt2_el_traductor_envia_su_formato(falso):
    falso.modelos = falso.cargados = [MODELO_HY_MT2]
    traductor = TraductorOllama(falso.url, MODELO_HY_MT2, "español latinoamericano neutro", 0.0, 5.0)
    contexto = [LineaContexto("Hi.", "Hola.")]
    traducir(traductor, "Run!", contexto)
    _, cuerpo = next(peticion for peticion in falso.peticiones if peticion[0] == "/api/chat")
    assert cuerpo["messages"] == armar_mensajes_hy_mt("Run!", contexto, "español latinoamericano neutro")


def test_los_demas_modelos_siguen_con_las_instrucciones_de_siempre(falso):
    traducir(crear(falso.url), "Run!")
    _, cuerpo = next(peticion for peticion in falso.peticiones if peticion[0] == "/api/chat")
    assert cuerpo["messages"] == armar_mensajes("Run!", [], "español latinoamericano neutro")


def test_el_catalogo_tiene_los_modelos_medidos():
    assert {modelo: datos.origen for modelo, datos in MODELOS_HY_MT.items()} == {
        "hy-mt2:1.8b": "hf.co/tencent/Hy-MT2-1.8B-GGUF:Q8_0",
        "hy-mt3:1.8b": "hf.co/tencent/Hy-MT3-1.8B-GGUF:Q8_0",
        "hy-mt3:7b": "hf.co/tencent/Hy-MT3-7B-GGUF:Q4_K_M",
    }
    assert MODELO_HY_MT2 in MODELOS_HY_MT


@pytest.mark.parametrize("modelo", list(MODELOS_HY_MT))
def test_instalar_hy_mt_descarga_crea_con_su_plantilla_y_borra_el_original(falso, modelo):
    # La plantilla que Ollama saca del GGUF no sirve (Hy-MT2 respondía "onse"; la del
    # 7B solo arma un turno y perdería el contexto).
    datos = MODELOS_HY_MT[modelo]
    assert instalar_hy_mt(falso.url, modelo) is True
    assert [ruta for ruta, _ in falso.peticiones] == ["/api/tags", "/api/pull", "/api/create", "/api/delete"]
    _, descarga = falso.peticiones[1]
    _, creacion = falso.peticiones[2]
    _, borrado = falso.peticiones[3]
    assert descarga["model"] == datos.origen
    assert creacion["model"] == modelo
    assert creacion["from"] == datos.origen
    assert creacion["template"] == datos.plantilla
    assert creacion["parameters"] == datos.parametros
    assert borrado["model"] == datos.origen


def test_cada_modelo_lleva_la_plantilla_de_su_familia():
    assert MODELOS_HY_MT["hy-mt2:1.8b"].plantilla == PLANTILLA_HY_MT
    assert MODELOS_HY_MT["hy-mt3:1.8b"].plantilla == PLANTILLA_HY_MT
    assert MODELOS_HY_MT["hy-mt3:7b"].plantilla == PLANTILLA_HY_MT_7B
    assert MODELOS_HY_MT["hy-mt2:1.8b"].parametros["stop"] == [
        "<｜hy_place▁holder▁no▁2｜>", "<｜hy_place▁holder▁no▁8｜>"
    ]
    assert "<|eos|>" in MODELOS_HY_MT["hy-mt3:7b"].parametros["stop"]


def test_instalar_hy_mt_ya_instalado_no_descarga(falso):
    falso.modelos = ["hy-mt3:7b"]
    assert instalar_hy_mt(falso.url, "hy-mt3:7b") is False
    assert [ruta for ruta, _ in falso.peticiones] == ["/api/tags"]


def test_instalar_un_modelo_fuera_del_catalogo_es_un_error(falso):
    with pytest.raises(ErrorTraduccion, match="hy-mt3:30b"):
        instalar_hy_mt(falso.url, "hy-mt3:30b")
    assert falso.peticiones == []


def test_la_plantilla_es_la_oficial():
    # chat_template.jinja de tencent/Hy-MT2-1.8B, en el formato de plantillas de Ollama.
    assert PLANTILLA_HY_MT.startswith("<｜hy_begin▁of▁sentence｜>")
    assert '{{ .Content }}<｜hy_place▁holder▁no▁3｜>' in PLANTILLA_HY_MT  # sistema
    assert "<｜hy_User｜>{{ .Content }}" in PLANTILLA_HY_MT
    assert "<｜hy_Assistant｜>{{ .Content }}<｜hy_place▁holder▁no▁2｜>" in PLANTILLA_HY_MT
    assert PLANTILLA_HY_MT.endswith("<｜hy_Assistant｜>")  # turno para la respuesta


def test_la_plantilla_del_7b_es_la_oficial():
    # chat_template.jinja de tencent/Hy-MT3-7B: cada pedido entre <|startoftext|> y
    # <|extra_0|> (que abre la respuesta) y cada respuesta cerrada con <|eos|>.
    assert '{{- if eq .Role "user" }}<|startoftext|>{{ .Content }}<|extra_0|>' in PLANTILLA_HY_MT_7B
    assert '{{- else if eq .Role "assistant" }}{{ .Content }}<|eos|>' in PLANTILLA_HY_MT_7B
    assert "{{- range .Messages }}" in PLANTILLA_HY_MT_7B  # varios turnos: el contexto


@pytest.mark.parametrize(
    ("modelo", "comando"),
    [
        ("hy-mt2:1.8b", "python scripts\\instalar_hy_mt.py --modelo hy-mt2:1.8b"),
        ("hy-mt3:7b", "python scripts\\instalar_hy_mt.py --modelo hy-mt3:7b"),
        ("gemma2:9b", "ollama pull gemma2:9b"),
    ],
)
def test_comando_para_instalar(modelo, comando):
    assert comando_para_instalar(modelo) == comando


@pytest.mark.parametrize(
    ("modelo_config", "esperado"),
    [("hy-mt3:7b", "hy-mt3:7b"), ("hy-mt2:1.8b", "hy-mt2:1.8b"), ("gemma2:9b", "hy-mt2:1.8b")],
)
def test_sin_argumento_se_instala_el_de_la_configuracion_si_es_hy_mt(modelo_config, esperado):
    assert modelo_hy_mt_a_instalar(modelo_config) == esperado


@pytest.fixture(scope="module")
def hy_mt2_real():
    traductor = TraductorOllama(
        cargar_configuracion().ollama.url, MODELO_HY_MT2, "español latinoamericano neutro", 0.0, 60.0
    )
    aviso = traductor.verificar()
    if aviso is not None:
        pytest.skip(f"Hy-MT2 real no disponible: {aviso}")
    traductor.precargar()
    return traductor


def test_hy_mt2_real_traduce_con_contexto_sin_repetirlo(hy_mt2_real):
    contexto = [
        LineaContexto(
            "KING ALDRIC: So, you are the one they call the Wanderer.",
            "Rey Aldric: Entonces, tú eres aquel a quien llaman el Viajero.",
        )
    ]
    traduccion = traducir(hy_mt2_real, "Yes, Your Majesty. I came as soon as I heard.", contexto)
    assert "Majestad" in traduccion
    assert "Aldric" not in traduccion and "Viajero" not in traduccion  # no repite el contexto



def test_sin_hy_mt2_el_aviso_indica_el_instalador(falso):
    # "ollama pull" bajaría el modelo con la plantilla rota.
    traductor = TraductorOllama(falso.url, MODELO_HY_MT2, "español", 0.0, 5.0)
    aviso = traductor.verificar()
    assert "instalar_hy_mt.py --modelo hy-mt2:1.8b" in aviso
    assert "ollama pull" not in aviso


def test_liberar_pide_soltar_el_modelo_de_la_memoria(falso):
    crear(falso.url).liberar()
    ruta, cuerpo = falso.peticiones[-1]
    assert ruta == "/api/generate"
    assert cuerpo == {"model": "qwen2.5:7b", "keep_alive": 0}


def test_liberar_con_ollama_apagado_no_falla():
    servidor = ServidorOllamaFalso()
    url = servidor.url
    servidor.cerrar()
    crear(url).liberar()  # no hay memoria que liberar


# ---- Traducir otra vez y clave de la caché ----


def ultimo_chat(falso) -> dict:
    return [cuerpo for ruta, cuerpo in falso.peticiones if ruta == "/api/chat"][-1]


@pytest.mark.parametrize(("configurada", "usada"), [(0.0, 0.7), (1.2, 1.2)])
def test_traducir_de_nuevo_pide_mas_variacion(falso, configurada, usada):
    traductor = TraductorOllama(falso.url, "qwen2.5:7b", "español", configurada, 5.0)
    asyncio.run(traductor.traducir_de_nuevo("Hello"))
    assert ultimo_chat(falso)["options"]["temperature"] == usada
    asyncio.run(traductor.traducir("Hello"))  # la siguiente vuelve a la configurada
    assert ultimo_chat(falso)["options"]["temperature"] == configurada
    assert "top_p" not in ultimo_chat(falso)["options"]


def test_traducir_de_nuevo_abre_el_top_p(falso):
    # El de Hy-MT (0.6) descarta las alternativas a cualquier temperatura.
    asyncio.run(crear(falso.url).traducir_de_nuevo("Hello"))
    assert ultimo_chat(falso)["options"]["top_p"] == 0.95


def test_la_clave_de_cache_distingue_la_variante():
    # Lo guardado antes de distinguirla queda como de la variante de fábrica.
    def clave(variante):
        return TraductorOllama("http://x", "gemma2:9b", variante, 0.0, 5.0).clave_cache("Hello")

    assert clave(VARIANTE_DE_FABRICA) == "ollama/gemma2:9b"
    assert clave("español de México") == "ollama/gemma2:9b|español de México"


def test_la_variante_de_fabrica_es_la_de_la_plantilla():
    from traductor.configuracion import RUTA_EJEMPLO, cargar_configuracion

    assert cargar_configuracion(RUTA_EJEMPLO).ollama.variante == VARIANTE_DE_FABRICA


# ---- Glosario ----


class GlosarioFalso:
    def en(self, texto):
        return {"Whiterun": "Carrera Blanca"} if "Whiterun" in texto else {}


def mensajes_con_glosario(falso, modelo, texto):
    falso.cargados = [modelo]
    traductor = TraductorOllama(falso.url, modelo, "español", 0.0, 5.0, GlosarioFalso())
    asyncio.run(traductor.traducir(texto, [LineaContexto("Hi.", "Hola.")]))
    return ultimo_chat(falso)["messages"]


def test_el_glosario_va_antes_de_la_linea(falso):
    pedido = mensajes_con_glosario(falso, "qwen2.5:7b", "Whiterun burns")[-1]["content"]
    assert pedido.index("ES: Hola.") < pedido.index("Whiterun = Carrera Blanca") < pedido.index("Whiterun burns")
    assert "Glossary" not in mensajes_con_glosario(falso, "qwen2.5:7b", "Hello")[-1]["content"]


def test_con_hy_mt_los_terminos_van_como_turnos_y_en_el_pedido(falso):
    mensajes = mensajes_con_glosario(falso, "hy-mt2:1.8b", "Whiterun burns")
    assert [m["role"] for m in mensajes] == ["user", "assistant"] * 2 + ["user"]
    assert mensajes[2]["content"].endswith("\n\nWhiterun")
    assert mensajes[3]["content"] == "Carrera Blanca"
    assert mensajes[4]["content"].startswith("Refer to the translation below:\nWhiterun translates to Carrera Blanca\n\n")
    assert mensajes[4]["content"].endswith("Whiterun burns")
    assert "Refer to" not in mensajes_con_glosario(falso, "hy-mt2:1.8b", "Hello")[-1]["content"]


@pytest.mark.parametrize(
    ("traduccion", "original", "esperada"),
    [
        ("Triss: Estoy cansada.", "I'm tired.", "Estoy cansada."),
        ("Tía Beth: Mira: ahí.", "Look: there.", "Mira: ahí."),
        ("Mira: ahí.", "Look: there.", "Mira: ahí."),  # no puso el nombre
        ("Estoy cansada.", "I'm tired.", "Estoy cansada."),
    ],
)
def test_quitar_hablante(traduccion, original, esperada):
    assert quitar_hablante(traduccion, original) == esperada


def test_quien_habla_va_en_el_pedido_y_en_la_clave():
    assert armar_mensajes_hy_mt("Hi.", (), "x", hablante="Triss")[-1]["content"].endswith("Triss: Hi.")
    assert "Triss" in armar_mensajes("Hi.", (), "x", hablante="Triss")[-1]["content"]
    traductor = TraductorOllama("http://x", "gemma2:9b", "x", 0.0, 5.0)
    assert traductor.clave_cache("Hi.", "Triss") != traductor.clave_cache("Hi.")
