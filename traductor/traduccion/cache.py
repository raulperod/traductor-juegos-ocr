"""Caché persistente de traducciones en SQLite."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Sequence
from pathlib import Path

from traductor.traduccion.base import (
    ErrorTraduccion,
    LineaContexto,
    Traductor,
    traducir_de_nuevo,
)

_ESQUEMA = """
CREATE TABLE IF NOT EXISTS traducciones (
    motor TEXT NOT NULL,
    original TEXT NOT NULL,
    traduccion TEXT NOT NULL,
    creada TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (motor, original)
)
"""


class TraductorConCache:
    """Envuelve un Traductor y guarda cada traducción en SQLite.

    La clave es la del motor (su clave_cache o, si no tiene, su nombre) más el
    texto original (con Ollama, también quien habla), así que las traducciones de motores
    distintos no se mezclan. El contexto no forma
    parte de la clave: una línea repetida reutiliza su primera traducción.
    Se usa desde un hilo a la vez (el servidor la crea en otro hilo al
    recargar la configuración y después la usa desde el bucle de eventos).
    """

    def __init__(self, traductor: Traductor, ruta: Path) -> None:
        self._traductor = traductor
        self.nombre = traductor.nombre
        self._clave: Callable[[str, str], str] = getattr(
            traductor, "clave_cache", lambda _texto, _hablante: traductor.nombre
        )
        try:
            ruta.parent.mkdir(parents=True, exist_ok=True)
            # check_same_thread=False: se crea en un hilo y se usa en otro, nunca a la vez.
            self._conexion = sqlite3.connect(ruta, check_same_thread=False)
            self._conexion.execute(_ESQUEMA)
        except (sqlite3.Error, OSError) as error:
            raise ErrorTraduccion(
                f"No se pudo abrir la caché de traducciones {ruta}: {error}. "
                "Si el archivo está dañado, bórralo y se creará de nuevo."
            ) from None

    async def traducir(
        self, texto: str, contexto: Sequence[LineaContexto] = (), hablante: str = ""
    ) -> str:
        guardada = self.buscar(texto, hablante)
        if guardada is not None:
            return guardada
        traduccion = await self._traductor.traducir(texto, contexto, hablante)
        if traduccion:
            self._guardar(texto, traduccion, hablante)
        return traduccion

    async def traducir_de_nuevo(
        self, texto: str, contexto: Sequence[LineaContexto] = (), hablante: str = ""
    ) -> str:
        """Sin mirar lo guardado; la versión nueva lo reemplaza."""
        traduccion = await traducir_de_nuevo(self._traductor, texto, contexto, hablante)
        if traduccion:
            self._guardar(texto, traduccion, hablante)
        return traduccion

    def buscar(self, texto: str, hablante: str = "") -> str | None:
        """Devuelve la traducción guardada, o None si no está en la caché."""
        fila = self._conexion.execute(
            "SELECT traduccion FROM traducciones WHERE motor = ? AND original = ?",
            (self._clave(texto, hablante), texto),
        ).fetchone()
        return fila[0] if fila else None

    def cerrar(self) -> None:
        self._conexion.close()

    def _guardar(self, texto: str, traduccion: str, hablante: str) -> None:
        with self._conexion:
            self._conexion.execute(
                "INSERT OR REPLACE INTO traducciones (motor, original, traduccion) VALUES (?, ?, ?)",
                (self._clave(texto, hablante), texto, traduccion),
            )
