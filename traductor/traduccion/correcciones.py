"""Traducciones que el usuario corrigió a mano: le ganan a cualquier motor y a la caché."""

from __future__ import annotations

import logging
import sqlite3
from contextlib import closing
from pathlib import Path

from traductor.traduccion.base import ErrorTraduccion

registro = logging.getLogger(__name__)

_ESQUEMA = """
CREATE TABLE IF NOT EXISTS correcciones (
    original TEXT PRIMARY KEY,
    traduccion TEXT NOT NULL,
    creada TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
)
"""


class Correcciones:
    """Tabla propia en el archivo de la caché (funciona aunque la caché esté apagada).

    Abre y cierra el archivo en cada uso, así sirve desde cualquier hilo. Una falla al
    leer no impide traducir: queda en el registro. Al guardar o borrar sale como
    ErrorTraduccion.
    """

    def __init__(self, ruta: Path) -> None:
        self.ruta = ruta

    def buscar(self, original: str) -> str | None:
        if not self.ruta.exists():
            return None
        try:
            with closing(self._abrir()) as conexion:
                fila = conexion.execute(
                    "SELECT traduccion FROM correcciones WHERE original = ?", (original,)
                ).fetchone()
        except sqlite3.Error as error:
            registro.warning("No se pudieron leer las correcciones: %s", error)
            return None
        return fila[0] if fila else None

    def guardar(self, original: str, traduccion: str) -> None:
        self._escribir(
            "INSERT OR REPLACE INTO correcciones (original, traduccion) VALUES (?, ?)",
            (original, traduccion),
        )

    def borrar(self, original: str) -> None:
        if self.ruta.exists():
            self._escribir("DELETE FROM correcciones WHERE original = ?", (original,))

    def _escribir(self, orden: str, valores: tuple[str, ...]) -> None:
        try:
            self.ruta.parent.mkdir(parents=True, exist_ok=True)
            with closing(self._abrir()) as conexion, conexion:
                conexion.execute(orden, valores)
        except (sqlite3.Error, OSError) as error:
            raise ErrorTraduccion(f"No se pudo guardar la corrección en {self.ruta}: {error}") from None

    def _abrir(self) -> sqlite3.Connection:
        conexion = sqlite3.connect(self.ruta)
        try:
            conexion.execute(_ESQUEMA)
        except sqlite3.Error:
            conexion.close()
            raise
        return conexion
