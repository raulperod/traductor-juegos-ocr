"""Motor de traducción con un modelo local de Ollama (API /api/chat).

Cada diálogo se envía junto con los anteriores ya traducidos, para que el
modelo mantenga el tono, el trato (tú/usted) y los nombres. Las peticiones
usan urllib en otro hilo para no agregar dependencias.

Si el modelo no está en memoria, la carga se hace aparte (ver traducir) y la
línea falla enseguida para que la traduzca el motor de respaldo.

Los modelos Hy-MT (Tencent) usan su propio formato (armar_mensajes_hy_mt) y se
instalan con instalar_hy_mt(), que les pone la plantilla correcta (MODELOS_HY_MT).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
import urllib.error
import urllib.request
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from traductor.traduccion.base import ErrorTraduccion, LineaContexto
from traductor.traduccion.glosario import Glosario

registro = logging.getLogger(__name__)

# Tiempo que Ollama mantiene el modelo en memoria sin uso (formato de Ollama).
MANTENER_CARGADO = "30m"
MAXIMO_TOKENS_RESPUESTA = 400
TEMPERATURA_DE_NUEVO = 0.7
"""Al pedir otra versión: con la temperatura en 0 el modelo repetiría la misma, y con 1
o más qwen3.5 inventa palabras ("muiras")."""
TOP_P_DE_NUEVO = 0.95
"""El de Hy-MT (0.6) descarta las alternativas a cualquier temperatura."""
VARIANTE_DE_FABRICA = "español latinoamericano neutro"
ESPERA_VERIFICACION_S = 3
ESPERA_PRECARGA_S = 180

# El prompt está en inglés a propósito (excepción a la regla de "todo en
# español"): no es código ni interfaz, es un dato para el modelo. Medido con
# qwen2.5:7b sobre los mismos diálogos, con instrucciones en español cometía
# errores de concordancia ("las mapas"), de sentido ("Why not?" → "¿Y qué mal
# puede haber?") y omitía los "¡"; con instrucciones en inglés no.
INSTRUCCIONES = (
    "You are a professional video game localizer. Translate the given English dialogue "
    "line into {variante} (Spanish).\n"
    "Rules:\n"
    "- Reply with the Spanish translation only: no quotes, notes, explanations or the "
    "original text.\n"
    "- Keep the character's tone, proper names and expressive punctuation.\n"
    "- If the line starts with a speaker label such as 'Name:', keep it at the start "
    "(translate titles like Captain, keep names).\n"
    "- Use Spanish punctuation: open exclamations with ¡ and questions with ¿.\n"
    "- Use correct Spanish grammar, including noun gender agreement.\n"
    "- Previous lines are context only (who is speaking, tú/usted, terms and names); "
    "do not translate them again.\n"
    "- The text comes from OCR: if it has an obvious recognition error, translate the "
    "intended meaning."
)
ENCABEZADO_CONTEXTO = "Previous lines (context only):"
ENCABEZADO_GLOSARIO = "Glossary (always use these translations, adapting gender and number):"
ENCABEZADO_LINEA = "Translate this line:"
HABLANTE = "Speaker of the line (do not translate or include): {hablante}"

# Hy-MT2 (Tencent): modelo de traducción liviano. Medido en una RTX 4070 (12 GB) frente a gemma2:9b:
# un tercio de la memoria de video (~2.3 GB), la mitad del tiempo por línea y algo menos
# de calidad. La plantilla que Ollama saca de su GGUF está rota (no inserta el texto:
# respondía "onse"), así que instalar_hy_mt() crea el modelo con la oficial y borra el
# original. El pedido es el oficial de Tencent, en inglés como el de arriba.
MODELO_HY_MT2 = "hy-mt2:1.8b"
PEDIDO_HY_MT = (
    "Translate the following text into {variante} (Spanish). Note that you should only "
    "output the translated result without any additional explanation:\n\n{texto}"
)
# El formato oficial de Tencent para los términos.
TERMINOS_HY_MT = "Refer to the translation below:\n{terminos}\n\n"
# chat_template.jinja de tencent/Hy-MT2-1.8B, en el formato de plantillas de Ollama.
PLANTILLA_HY_MT = (
    "<｜hy_begin▁of▁sentence｜>"
    "{{- range .Messages }}"
    '{{- if eq .Role "system" }}{{ .Content }}<｜hy_place▁holder▁no▁3｜>'
    '{{- else if eq .Role "user" }}<｜hy_User｜>{{ .Content }}'
    '{{- else if eq .Role "assistant" }}<｜hy_Assistant｜>{{ .Content }}<｜hy_place▁holder▁no▁2｜>'
    "{{- end }}{{- end }}"
    "<｜hy_Assistant｜>"
)
# Los recomendados por Tencent para 1.8B; el traductor manda su propia temperatura.
PARAMETROS_HY_MT = {
    "stop": ["<｜hy_place▁holder▁no▁2｜>", "<｜hy_place▁holder▁no▁8｜>"],
    "temperature": 0.7,
    "top_p": 0.6,
    "top_k": 20,
    "repeat_penalty": 1.05,
}
# chat_template.jinja de tencent/Hy-MT3-7B (otra familia de tokens que el 1.8B). La que
# Ollama saca de su GGUF solo arma un turno y perdería el contexto.
PLANTILLA_HY_MT_7B = (
    "{{- range .Messages }}"
    '{{- if eq .Role "user" }}<|startoftext|>{{ .Content }}<|extra_0|>'
    '{{- else if eq .Role "assistant" }}{{ .Content }}<|eos|>'
    "{{- end }}{{- end }}"
)
PARAMETROS_HY_MT_7B = {
    "stop": ["<|eos|>", "<|startoftext|>", "<|extra_0|>"],
    "temperature": 0.7,
    "top_p": 0.6,
    "top_k": 20,
    "repeat_penalty": 1.05,
}


@dataclass(frozen=True)
class ModeloHyMT:
    """Un modelo Hy-MT que instalar_hy_mt sabe crear en Ollama."""

    origen: str  # GGUF oficial en Hugging Face
    plantilla: str
    parametros: dict[str, Any]


# Medidos en una RTX 4070 con 20 líneas (memoria de video, ms por línea con contexto):
# hy-mt2:1.8b ~2.3 GB y ~300 ms; hy-mt3:1.8b igual y misma calidad; hy-mt3:7b ~5.7 GB,
# ~290 ms y menos errores (el mejor de los medianos).
MODELOS_HY_MT = {
    MODELO_HY_MT2: ModeloHyMT("hf.co/tencent/Hy-MT2-1.8B-GGUF:Q8_0", PLANTILLA_HY_MT, PARAMETROS_HY_MT),
    "hy-mt3:1.8b": ModeloHyMT("hf.co/tencent/Hy-MT3-1.8B-GGUF:Q8_0", PLANTILLA_HY_MT, PARAMETROS_HY_MT),
    "hy-mt3:7b": ModeloHyMT("hf.co/tencent/Hy-MT3-7B-GGUF:Q4_K_M", PLANTILLA_HY_MT_7B, PARAMETROS_HY_MT_7B),
}
INSTALADOR_HY_MT = "python scripts\\instalar_hy_mt.py"
ESPERA_INSTALACION_S = 3600  # descargas de 1.9 a 4.9 GB

_BLOQUE_RAZONAMIENTO = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_ETIQUETA_INICIAL = re.compile(r"^(traducci[oó]n|translation|español|spanish|es)\s*:\s*", re.IGNORECASE)
_COMILLAS = {'"': '"', "“": "”", "«": "»", "'": "'"}


class TraductorOllama:
    def __init__(
        self,
        url: str,
        modelo: str,
        variante: str,
        temperatura: float,
        tiempo_espera_s: float,
        glosario: Glosario | None = None,
    ) -> None:
        self.nombre = f"ollama/{modelo}"
        self.modelo = modelo
        self._url = url.rstrip("/")
        self._variante = variante
        self._temperatura = temperatura
        self._tiempo_espera_s = tiempo_espera_s
        self._glosario = glosario
        # Sin proxies: Ollama es local y un proxy del sistema no debe interceptarlo.
        self._abridor = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self._armar_mensajes = armar_mensajes_hy_mt if usa_formato_hy_mt(modelo) else armar_mensajes
        self._cerrojo = threading.Lock()
        self._carga: threading.Thread | None = None

    def clave_cache(self, texto: str, hablante: str = "") -> str:
        """Lo que decide la traducción de esta línea además del texto: modelo, variante,
        quien la dice y los términos del glosario que lleva. Lo guardado antes de distinguir la variante
        queda como de la de fábrica."""
        clave = self.nombre
        if self._variante != VARIANTE_DE_FABRICA:
            clave += f"|{self._variante}"
        if hablante:
            clave += f"|dice:{hablante}"
        terminos = self._terminos(texto)
        if terminos:
            clave += f"|glosario:{json.dumps(terminos, ensure_ascii=False)}"
        return clave

    def _terminos(self, texto: str) -> dict[str, str]:
        return self._glosario.en(texto) if self._glosario is not None else {}

    async def traducir(
        self, texto: str, contexto: Sequence[LineaContexto] = (), hablante: str = ""
    ) -> str:
        return await self._traducir(
            texto, contexto, hablante, {"temperature": self._temperatura}
        )

    async def traducir_de_nuevo(
        self, texto: str, contexto: Sequence[LineaContexto] = (), hablante: str = ""
    ) -> str:
        """Otra versión de una línea ya traducida, con más variación."""
        return await self._traducir(
            texto,
            contexto,
            hablante,
            {"temperature": max(self._temperatura, TEMPERATURA_DE_NUEVO), "top_p": TOP_P_DE_NUEVO},
        )

    async def _traducir(
        self,
        texto: str,
        contexto: Sequence[LineaContexto],
        hablante: str,
        muestreo: dict[str, float],
    ) -> str:
        if not texto.strip():
            return ""
        # Cargar el modelo en la GPU puede tardar más que el tiempo de espera, y
        # Ollama aborta la carga si el cliente se desconecta. Por eso, si no está
        # en memoria, se carga aparte sin límite corto y esta línea falla enseguida
        # para que la traduzca el respaldo.
        if not await asyncio.to_thread(self.modelo_cargado):
            self.cargar_en_segundo_plano()
            raise ErrorTraduccion(f"Ollama está cargando {self.modelo} en memoria")
        cuerpo = {
            "model": self.modelo,
            "messages": self._armar_mensajes(
                texto, contexto, self._variante, self._terminos(texto), hablante
            ),
            "stream": False,
            # Los modelos que razonan (qwen3.5) gastaban MAXIMO_TOKENS_RESPUESTA en el
            # razonamiento y devolvían la traducción vacía. Los demás lo ignoran.
            "think": False,
            "keep_alive": MANTENER_CARGADO,
            "options": {**muestreo, "num_predict": MAXIMO_TOKENS_RESPUESTA},
        }
        respuesta = await asyncio.to_thread(
            self._pedir, "/api/chat", cuerpo, self._tiempo_espera_s
        )
        traduccion = limpiar_respuesta(str(respuesta.get("message", {}).get("content", "")))
        if hablante and usa_formato_hy_mt(self.modelo):
            traduccion = quitar_hablante(traduccion, texto)
        if not traduccion:
            raise ErrorTraduccion("Ollama devolvió una respuesta vacía")
        return traduccion

    def verificar(self) -> str | None:
        """None si Ollama responde y tiene el modelo; si no, qué hacer para solucionarlo."""
        try:
            instalados = self.listar_modelos()
        except ErrorTraduccion as error:
            return (
                f"{error}. Abre Ollama (o ejecuta 'ollama serve'). Si no está instalado, "
                "instálalo con winget install Ollama.Ollama"
            )
        if not self.modelo_instalado(instalados):
            return f"Ollama no tiene el modelo {self.modelo}. Instálalo con: {comando_para_instalar(self.modelo)}"
        return None

    def listar_modelos(self) -> list[str]:
        """Modelos descargados en Ollama (/api/tags); ErrorTraduccion si no responde."""
        respuesta = self._pedir("/api/tags", None, ESPERA_VERIFICACION_S)
        return [str(modelo.get("name", "")) for modelo in respuesta.get("models", [])]

    def modelo_instalado(self, instalados: Sequence[str]) -> bool:
        """Indica si el modelo está entre los nombres dados ("qwen2.5" = "qwen2.5:latest")."""
        return _con_etiqueta(self.modelo) in {_con_etiqueta(nombre) for nombre in instalados}

    def modelo_cargado(self) -> bool:
        """Indica si el modelo está en memoria (listo para responder rápido)."""
        respuesta = self._pedir("/api/ps", None, ESPERA_VERIFICACION_S)
        cargados = {
            _con_etiqueta(modelo.get("name") or modelo.get("model", ""))
            for modelo in respuesta.get("models", [])
        }
        return _con_etiqueta(self.modelo) in cargados

    def precargar(self) -> None:
        """Carga el modelo en memoria y espera a que termine."""
        self._pedir(
            "/api/generate",
            {"model": self.modelo, "keep_alive": MANTENER_CARGADO},
            ESPERA_PRECARGA_S,
        )

    def liberar(self) -> None:
        """Pide a Ollama que suelte el modelo de la memoria de video ya (no espera los
        MANTENER_CARGADO). Si había una traducción en curso, Ollama la termina antes. Con
        Ollama apagado no hay nada que liberar: el error se ignora."""
        try:
            self._pedir("/api/generate", {"model": self.modelo, "keep_alive": 0}, ESPERA_VERIFICACION_S)
        except ErrorTraduccion as error:
            registro.info("No se pudo liberar %s en Ollama: %s", self.modelo, error)

    def cargar_en_segundo_plano(self) -> None:
        """Lanza precargar() en otro hilo, salvo que ya haya una carga en curso."""
        with self._cerrojo:
            if self._carga is not None and self._carga.is_alive():
                return
            self._carga = threading.Thread(target=self._precargar_sin_errores, daemon=True)
            self._carga.start()

    def _precargar_sin_errores(self) -> None:
        try:
            self.precargar()
        except ErrorTraduccion as error:
            registro.warning("No se pudo cargar %s en Ollama: %s", self.modelo, error)

    def _pedir(
        self, ruta: str, cuerpo: dict[str, Any] | None, espera_s: float, metodo: str | None = None
    ) -> dict[str, Any]:
        datos = None if cuerpo is None else json.dumps(cuerpo).encode("utf-8")
        peticion = urllib.request.Request(
            self._url + ruta, data=datos, headers={"Content-Type": "application/json"}, method=metodo
        )
        try:
            with self._abridor.open(peticion, timeout=espera_s) as respuesta:
                contenido = respuesta.read()
                return json.loads(contenido) if contenido.strip() else {}  # borrar responde vacío
        except urllib.error.HTTPError as error:
            raise ErrorTraduccion(f"Ollama respondió {error.code}: {_detalle_error(error)}") from None
        except (urllib.error.URLError, OSError) as error:
            motivo = getattr(error, "reason", error)
            raise ErrorTraduccion(f"Ollama no responde en {self._url} ({motivo})") from None
        except ValueError:
            raise ErrorTraduccion("Ollama devolvió una respuesta que no es JSON") from None


def armar_mensajes(
    texto: str,
    contexto: Sequence[LineaContexto],
    variante: str,
    terminos: Mapping[str, str] = MappingProxyType({}),
    hablante: str = "",
) -> list[dict[str, str]]:
    partes = []
    if contexto:
        partes.append(ENCABEZADO_CONTEXTO)
        partes.extend(f"EN: {linea.original}\nES: {linea.traduccion}" for linea in contexto)
        partes.append("")
    if terminos:
        partes.append(ENCABEZADO_GLOSARIO)
        partes.extend(f"{termino} = {valor}" for termino, valor in terminos.items())
        partes.append("")
    if hablante:
        partes.append(HABLANTE.format(hablante=hablante))
        partes.append("")
    partes.append(ENCABEZADO_LINEA)
    partes.append(texto)
    return [
        {"role": "system", "content": INSTRUCCIONES.format(variante=variante)},
        {"role": "user", "content": "\n".join(partes)},
    ]


def usa_formato_hy_mt(modelo: str) -> bool:
    """Los modelos Hy-MT (por su nombre) llevan su propio formato de mensajes."""
    return "hy-mt" in modelo.lower()


def armar_mensajes_hy_mt(
    texto: str,
    contexto: Sequence[LineaContexto],
    variante: str,
    terminos: Mapping[str, str] = MappingProxyType({}),
    hablante: str = "",
) -> list[dict[str, str]]:
    """Cada línea con el pedido oficial de Tencent y el contexto como turnos anteriores.

    El contexto como "información de fondo" (el formato oficial) no sirve con el modelo de
    1.8B: traducía la consigna entera, con el contexto, en lugar de la línea. Los
    términos del glosario van dos veces, como turnos justo antes de la línea y en el pedido:
    así usa 72 de 74; solo como turnos, 67, y solo en el pedido ignoraba más de la mitad.

    Quien habla va como en un guion ("Triss: I'm tired."), y después se quita. Con 16 líneas
    en primera persona, hy-mt2 acertó el género de las mujeres en 4 de 5 (0 sin el nombre,
    1 dicho aparte), y hy-mt3:7b, en 6 de 6 (0 y 3).
    """
    mensajes = []
    turnos = [*contexto, *(LineaContexto(termino, valor) for termino, valor in terminos.items())]
    for linea in turnos:
        mensajes.append({"role": "user", "content": PEDIDO_HY_MT.format(variante=variante, texto=linea.original)})
        mensajes.append({"role": "assistant", "content": linea.traduccion})
    dicho = f"{hablante}: {texto}" if hablante else texto
    pedido = PEDIDO_HY_MT.format(variante=variante, texto=dicho)
    if terminos:
        lista = "\n".join(f"{termino} translates to {valor}" for termino, valor in terminos.items())
        pedido = TERMINOS_HY_MT.format(terminos=lista) + pedido
    mensajes.append({"role": "user", "content": pedido})
    return mensajes


def quitar_hablante(traduccion: str, original: str) -> str:
    """Quita el "Nombre: " del principio, que el modelo puede haber traducido ("Tía Beth: ").
    Si no hay más dos puntos que en el original, no lo puso y no se quita nada."""
    if traduccion.count(":") <= original.count(":"):
        return traduccion
    return traduccion.split(":", 1)[1].strip() or traduccion


def comando_para_instalar(modelo: str) -> str:
    """Qué ejecutar para tener el modelo ("ollama pull" bajaría Hy-MT con la plantilla rota)."""
    if usa_formato_hy_mt(modelo):
        return f"{INSTALADOR_HY_MT} --modelo {modelo}"
    return f"ollama pull {modelo}"


def modelo_hy_mt_a_instalar(modelo_config: str) -> str:
    """El de la configuración si está en MODELOS_HY_MT; si no, el modelo por defecto."""
    return modelo_config if modelo_config in MODELOS_HY_MT else MODELO_HY_MT2


def instalar_hy_mt(url: str, modelo: str, forzar: bool = False) -> bool:
    """Descarga un modelo de MODELOS_HY_MT y lo crea en Ollama con su plantilla oficial.

    Borra el original (con la plantilla que no sirve) para que el menú no lo ofrezca.
    Devuelve False si ya estaba instalado. Los errores salen como ErrorTraduccion.
    """
    datos = MODELOS_HY_MT.get(modelo)
    if datos is None:
        conocidos = ", ".join(MODELOS_HY_MT)
        raise ErrorTraduccion(f"No sé instalar {modelo}. Los modelos Hy-MT que conozco: {conocidos}")
    ollama = TraductorOllama(url, modelo, "", 0.0, ESPERA_INSTALACION_S)
    if not forzar and ollama.modelo_instalado(ollama.listar_modelos()):
        return False
    ollama._pedir("/api/pull", {"model": datos.origen, "stream": False}, ESPERA_INSTALACION_S)
    ollama._pedir(
        "/api/create",
        {
            "model": modelo,
            "from": datos.origen,
            "template": datos.plantilla,
            "parameters": datos.parametros,
            "stream": False,
        },
        ESPERA_PRECARGA_S,
    )
    ollama._pedir("/api/delete", {"model": datos.origen}, ESPERA_VERIFICACION_S, metodo="DELETE")
    return True


def limpiar_respuesta(contenido: str) -> str:
    """Quita lo que algunos modelos agregan alrededor de la traducción."""
    texto = _BLOQUE_RAZONAMIENTO.sub("", contenido).strip()
    # Si el modelo agrega notas después de una línea en blanco, se quedan afuera.
    texto = texto.split("\n\n", 1)[0]
    texto = _ETIQUETA_INICIAL.sub("", texto.strip())
    texto = " ".join(texto.split())
    if len(texto) >= 2 and _COMILLAS.get(texto[0]) == texto[-1]:
        texto = texto[1:-1].strip()
    return texto


def _con_etiqueta(modelo: str) -> str:
    # Ollama nombra "qwen2.5" como "qwen2.5:latest".
    return modelo if ":" in modelo else f"{modelo}:latest"


def _detalle_error(error: urllib.error.HTTPError) -> str:
    try:
        return str(json.load(error).get("error", error.reason))
    except (ValueError, AttributeError, OSError):
        return str(error.reason)
