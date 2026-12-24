"""Glosario del juego: nombres y términos que siempre se traducen igual.

Es un JSON {"término en inglés": "en español"} por perfil (ConfigPerfil.ruta_glosario).
Lo escribe el menú y el traductor lo relee cuando cambia, sin reiniciar.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from traductor.configuracion import ErrorConfiguracion, escribir_atomico

registro = logging.getLogger(__name__)

_ARTICULO = re.compile(r"(the|an?)\s+", re.IGNORECASE)


def leer_glosario(ruta: Path) -> dict[str, str]:
    """Los términos guardados; vacío si todavía no hay archivo."""
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise ErrorConfiguracion(f"No se pudo leer el glosario {ruta}: {error}") from None
    if not isinstance(datos, dict) or not all(isinstance(valor, str) for valor in datos.values()):
        raise ErrorConfiguracion(f"No se pudo leer el glosario {ruta}: no es una lista de términos")
    return {termino: valor for termino, valor in datos.items() if termino.strip() and valor.strip()}


def guardar_glosario(ruta: Path, terminos: dict[str, str]) -> None:
    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise ErrorConfiguracion(f"No se pudo crear la carpeta {ruta.parent}: {error}") from None
    escribir_atomico(ruta, json.dumps(terminos, ensure_ascii=False, indent=2).encode("utf-8"))


class Glosario:
    def __init__(self, ruta: Path) -> None:
        self._ruta = ruta
        self._version: tuple[int, int] | None = None
        self._terminos: dict[str, str] = {}
        self._patron: re.Pattern[str] | None = None

    def en(self, texto: str) -> dict[str, str]:
        """Los términos que aparecen en el texto, en ese orden."""
        self._releer_si_cambio()
        if self._patron is None:
            return {}
        nombres = list(self._terminos)
        hallados = (nombres[int(hallado.lastgroup[1:])] for hallado in self._patron.finditer(texto))
        return {termino: self._terminos[termino] for termino in hallados}

    def aplicar(self, texto: str) -> str:
        """El texto con sus términos ya cambiados (para un nombre suelto, sin traductor)."""
        for termino, valor in self.en(texto).items():
            texto = re.sub(re.escape(termino), lambda _: valor, texto, flags=re.IGNORECASE)
        return texto

    def _releer_si_cambio(self) -> None:
        try:
            datos = self._ruta.stat()
            version = (datos.st_mtime_ns, datos.st_size)
        except OSError:
            version = None
        if version == self._version:
            return
        self._version = version
        try:
            self._terminos = leer_glosario(self._ruta)
        except ErrorConfiguracion as error:
            registro.warning("%s", error)
            self._terminos = {}
        self._patron = _patron(list(self._terminos))


def _patron(terminos: list[str]) -> re.Pattern[str] | None:
    if not terminos:
        return None
    # Los más largos primero: "Ash Lord" antes que "Ash".
    orden = sorted(range(len(terminos)), key=lambda indice: -len(terminos[indice]))
    opciones = "|".join(f"(?P<t{indice}>{_opcion(terminos[indice])})" for indice in orden)
    return re.compile(rf"(?<!\w)(?:{opciones})(?!\w)")


def _opcion(termino: str) -> str:
    """El término y su plural. Con mayúsculas es un nombre: "Ash" no es "ash", pero sí
    "ASH" (hay juegos que escriben todo en mayúsculas) y "The Watch" es "the Watch"."""
    if termino == termino.lower():
        return rf"(?i:{re.escape(termino)}(?:e?s)?)"
    articulo = _ARTICULO.match(termino)
    inicio = articulo.end() if articulo else 0
    nombre = rf"(?i:{re.escape(termino[:inicio])}){re.escape(termino[inicio:])}(?:e?s)?"
    return rf"{nombre}|{re.escape(termino.upper())}(?:E?S)?"
