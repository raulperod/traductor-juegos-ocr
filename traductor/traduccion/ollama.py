"""Motor de traducción con un modelo local de Ollama (API /api/chat).

Cada diálogo se envía junto con los anteriores ya traducidos, para que el
modelo mantenga el tono, el trato (tú/usted) y los nombres. Las peticiones
usan urllib en otro hilo para no agregar dependencias.

Si el modelo no está en memoria, la carga se hace aparte (ver traducir) y la
línea falla enseguida para que la traduzca el motor de respaldo.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
import urllib.error
import urllib.request
from collections.abc import Sequence
from typing import Any

from traductor.traduccion.base import ErrorTraduccion, LineaContexto

registro = logging.getLogger(__name__)

# Tiempo que Ollama mantiene el modelo en memoria sin uso (formato de Ollama).
MANTENER_CARGADO = "30m"
MAXIMO_TOKENS_RESPUESTA = 400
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
ENCABEZADO_LINEA = "Translate this line:"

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
    ) -> None:
        self.nombre = f"ollama/{modelo}"
        self.modelo = modelo
        self._url = url.rstrip("/")
        self._variante = variante
        self._temperatura = temperatura
        self._tiempo_espera_s = tiempo_espera_s
        # Sin proxies: Ollama es local y un proxy del sistema no debe interceptarlo.
        self._abridor = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self._cerrojo = threading.Lock()
        self._carga: threading.Thread | None = None

    async def traducir(self, texto: str, contexto: Sequence[LineaContexto] = ()) -> str:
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
            "messages": armar_mensajes(texto, contexto, self._variante),
            "stream": False,
            "keep_alive": MANTENER_CARGADO,
            "options": {
                "temperature": self._temperatura,
                "num_predict": MAXIMO_TOKENS_RESPUESTA,
            },
        }
        respuesta = await asyncio.to_thread(
            self._pedir, "/api/chat", cuerpo, self._tiempo_espera_s
        )
        traduccion = limpiar_respuesta(str(respuesta.get("message", {}).get("content", "")))
        if not traduccion:
            raise ErrorTraduccion("Ollama devolvió una respuesta vacía")
        return traduccion

    def verificar(self) -> str | None:
        """None si Ollama responde y tiene el modelo; si no, qué hacer para solucionarlo."""
        try:
            instalados = self.listar_modelos()
        except ErrorTraduccion as error:
            return (
                f"{error}. Abre Ollama (o ejecuta 'ollama serve'); si no está instalado: "
                "winget install Ollama.Ollama"
            )
        if not self.modelo_instalado(instalados):
            return f"Ollama no tiene el modelo {self.modelo}. Descárgalo con: ollama pull {self.modelo}"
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

    def _pedir(self, ruta: str, cuerpo: dict[str, Any] | None, espera_s: float) -> dict[str, Any]:
        datos = None if cuerpo is None else json.dumps(cuerpo).encode("utf-8")
        peticion = urllib.request.Request(
            self._url + ruta, data=datos, headers={"Content-Type": "application/json"}
        )
        try:
            with self._abridor.open(peticion, timeout=espera_s) as respuesta:
                return json.load(respuesta)
        except urllib.error.HTTPError as error:
            raise ErrorTraduccion(f"Ollama respondió {error.code}: {_detalle_error(error)}") from None
        except (urllib.error.URLError, OSError) as error:
            motivo = getattr(error, "reason", error)
            raise ErrorTraduccion(f"Ollama no responde en {self._url} ({motivo})") from None
        except ValueError:
            raise ErrorTraduccion("Ollama devolvió una respuesta que no es JSON") from None


def armar_mensajes(
    texto: str, contexto: Sequence[LineaContexto], variante: str
) -> list[dict[str, str]]:
    partes = []
    if contexto:
        partes.append(ENCABEZADO_CONTEXTO)
        partes.extend(f"EN: {linea.original}\nES: {linea.traduccion}" for linea in contexto)
        partes.append("")
    partes.append(ENCABEZADO_LINEA)
    partes.append(texto)
    return [
        {"role": "system", "content": INSTRUCCIONES.format(variante=variante)},
        {"role": "user", "content": "\n".join(partes)},
    ]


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
