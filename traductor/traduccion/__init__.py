"""Traducción inglés → español con motores intercambiables y caché."""

from __future__ import annotations

from traductor.configuracion import Configuracion
from traductor.traduccion.base import ErrorTraduccion, Traductor

__all__ = ["ErrorTraduccion", "Traductor", "crear_traductor"]


def crear_traductor(config: Configuracion) -> Traductor:
    """Crea el motor indicado en [traduccion], envuelto en la caché si está activada."""
    # Importación diferida: cargar CTranslate2 solo cuando se va a traducir.
    from traductor.traduccion.argos import TraductorArgos
    from traductor.traduccion.cache import TraductorConCache

    traductor: Traductor = TraductorArgos(config.argos.ruta_modelo, config.argos.hilos)
    if config.traduccion.cache:
        traductor = TraductorConCache(traductor, config.traduccion.ruta_cache)
    return traductor
