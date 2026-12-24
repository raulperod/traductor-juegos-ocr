"""Historial guardado: los diálogos traducidos de cada juego, en un archivo SQLite propio.

Se enciende con [traduccion].guardar_historial. Escribe el servidor; la página lo consulta,
lo exporta y lo borra. Es el único lugar, aparte de la caché, donde queda el texto de los
diálogos: nunca va al registro, que la gente comparte al reportar fallas.
"""

from __future__ import annotations

import csv
import io
import sqlite3
import unicodedata
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

LINEAS_POR_PAGINA = 100

# AUTOINCREMENT: el id de una línea borrada no se repite, así un cambio tardío no cae en otra.
_ESQUEMA = """
CREATE TABLE IF NOT EXISTS lineas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha TEXT NOT NULL,
    perfil TEXT NOT NULL,
    original TEXT NOT NULL,
    traduccion TEXT NOT NULL,
    hablante TEXT NOT NULL DEFAULT ''
)
"""


class ErrorHistorial(Exception):
    """No se pudo leer o escribir el historial."""


@dataclass(frozen=True)
class LineaGuardada:
    id: int
    fecha: str
    """Hora local, "AAAA-MM-DD HH:MM:SS"."""
    perfil: str
    """Perfil activo al guardarla; vacío = sin perfil."""
    original: str
    traduccion: str
    hablante: str = ""


class Historial:
    """Abre y cierra el archivo en cada uso, así sirve desde cualquier hilo y proceso."""

    def __init__(self, ruta: Path) -> None:
        self.ruta = ruta

    def guardar(self, perfil: str, original: str, traduccion: str, hablante: str = "") -> int:
        fecha = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._abrir() as conexion:
            return conexion.execute(
                "INSERT INTO lineas (fecha, perfil, original, traduccion, hablante) "
                "VALUES (?, ?, ?, ?, ?)",
                (fecha, perfil, original, traduccion, hablante),
            ).lastrowid

    def cambiar(self, id_linea: int, original: str, traduccion: str, hablante: str = "") -> None:
        """Una ampliación, una corrección u otra versión. Si ya se borró, no vuelve."""
        with self._abrir() as conexion:
            conexion.execute(
                "UPDATE lineas SET original = ?, traduccion = ?, hablante = ? WHERE id = ?",
                (original, traduccion, hablante, id_linea),
            )

    def buscar(
        self,
        texto: str = "",
        perfil: str | None = None,
        antes: int | None = None,
        limite: int | None = LINEAS_POR_PAGINA,
    ) -> list[LineaGuardada]:
        """De la más nueva a la más vieja. perfil None = todos; antes = solo ids menores."""
        if not self.ruta.exists():
            return []
        condiciones, valores = ["1"], []
        if texto.strip():
            campos = ("original", "traduccion", "hablante")
            condiciones.append(f"({' OR '.join(f'instr(normal({campo}), ?)' for campo in campos)})")
            valores += [_normal(texto.strip())] * len(campos)
        if perfil is not None:
            condiciones.append("perfil = ?")
            valores.append(perfil)
        if antes is not None:
            condiciones.append("id < ?")
            valores.append(antes)
        with self._abrir() as conexion:
            filas = conexion.execute(
                "SELECT id, fecha, perfil, original, traduccion, hablante FROM lineas "
                f"WHERE {' AND '.join(condiciones)} ORDER BY id DESC LIMIT ?",
                (*valores, -1 if limite is None else limite),
            ).fetchall()
        return [LineaGuardada(*fila) for fila in filas]

    def perfiles(self) -> dict[str, int]:
        """Cuántas líneas tiene cada juego, por nombre."""
        if not self.ruta.exists():
            return {}
        with self._abrir() as conexion:
            return dict(
                conexion.execute("SELECT perfil, COUNT(*) FROM lineas GROUP BY perfil ORDER BY perfil")
            )

    def renombrar(self, viejo: str, nuevo: str) -> None:
        if self.ruta.exists():
            with self._abrir() as conexion:
                conexion.execute("UPDATE lineas SET perfil = ? WHERE perfil = ?", (nuevo, viejo))

    def borrar(self, perfil: str | None = None) -> int:
        """Borra las líneas de un juego (None = todas) y devuelve cuántas eran."""
        if not self.ruta.exists():
            return 0
        with self._abrir() as conexion:
            borradas = conexion.execute(
                "DELETE FROM lineas WHERE ? IS NULL OR perfil = ?", (perfil, perfil)
            ).rowcount
            # Sin esto, el texto borrado sigue en el archivo.
            conexion.execute("VACUUM")
        return borradas

    @contextmanager
    def _abrir(self) -> Iterator[sqlite3.Connection]:
        conexion = None
        try:
            self.ruta.parent.mkdir(parents=True, exist_ok=True)
            # Sin transacciones: cada operación es una sola orden, y VACUUM no las admite.
            conexion = sqlite3.connect(self.ruta, isolation_level=None)
            conexion.create_function("normal", 1, _normal, deterministic=True)
            conexion.execute(_ESQUEMA)
            if "hablante" not in [columna[1] for columna in conexion.execute("PRAGMA table_info(lineas)")]:
                conexion.execute("ALTER TABLE lineas ADD COLUMN hablante TEXT NOT NULL DEFAULT ''")
            yield conexion
        except (sqlite3.Error, OSError) as error:
            raise ErrorHistorial(f"No se pudo usar el historial en {self.ruta}: {error}") from None
        finally:
            if conexion is not None:
                conexion.close()


def _normal(texto: str) -> str:
    """Sin mayúsculas ni acentos, para buscar."""
    partes = unicodedata.normalize("NFD", texto.casefold())
    return "".join(letra for letra in partes if not unicodedata.combining(letra))


def a_texto(lineas: Iterable[LineaGuardada]) -> str:
    return "\n".join(
        "  ".join(filter(None, (linea.fecha, linea.perfil, linea.hablante)))
        + f"\n{linea.original}\n{linea.traduccion}\n"
        for linea in lineas
    )


def a_csv(lineas: Iterable[LineaGuardada]) -> str:
    salida = io.StringIO()
    escritor = csv.writer(salida)
    escritor.writerow(["Fecha", "Juego", "Personaje", "Original", "Traducción"])
    for linea in lineas:
        textos = (linea.perfil, linea.hablante, linea.original, linea.traduccion)
        escritor.writerow([linea.fecha, *map(_sin_formula, textos)])
    return salida.getvalue()


def _sin_formula(texto: str) -> str:
    # Excel calcularía "=…", y un diálogo que empieza con "-" saldría como error.
    return f"'{texto}" if texto.startswith(("=", "+", "-", "@")) else texto
