"""Traducción inglés → español con motores intercambiables y caché."""

from __future__ import annotations

import threading

from traductor.configuracion import Configuracion, ConfigOllama
from traductor.traduccion.base import ErrorTraduccion, LineaContexto, Traductor
from traductor.traduccion.glosario import Glosario
from traductor.traduccion.ollama import TraductorOllama

__all__ = [
    "ErrorTraduccion",
    "LineaContexto",
    "Traductor",
    "crear_traductor",
    "crear_traductor_ollama",
    "liberar_modelo_ollama",
]


def crear_traductor(config: Configuracion) -> Traductor:
    """Crea el motor indicado en [traduccion], cada uno con su caché si está activada.

    Con "ollama", Argos queda como respaldo automático.
    """
    # Importación diferida: cargar CTranslate2 solo cuando se va a traducir.
    from traductor.traduccion.argos import TraductorArgos
    from traductor.traduccion.respaldo import TraductorConRespaldo

    argos = _con_cache(TraductorArgos(config.argos.ruta_modelo, config.argos.hilos), config)
    if config.traduccion.motor == "argos":
        return argos
    ollama = _con_cache(
        crear_traductor_ollama(config.ollama, Glosario(config.perfil.ruta_glosario)), config
    )
    return TraductorConRespaldo(ollama, argos, config.ollama.reintento_s)


def crear_traductor_ollama(config: ConfigOllama, glosario: Glosario | None = None) -> TraductorOllama:
    return TraductorOllama(
        url=config.url,
        modelo=config.modelo,
        variante=config.variante,
        temperatura=config.temperatura,
        tiempo_espera_s=config.tiempo_espera_s,
        glosario=glosario,
    )


def liberar_modelo_ollama(config: ConfigOllama) -> None:
    """Libera en otro hilo la memoria de video del modelo de config (sin esperar)."""
    threading.Thread(target=crear_traductor_ollama(config).liberar, daemon=True).start()


def _con_cache(traductor: Traductor, config: Configuracion) -> Traductor:
    if not config.traduccion.cache:
        return traductor
    from traductor.traduccion.cache import TraductorConCache

    return TraductorConCache(traductor, config.traduccion.ruta_cache)
