"""Estabilización del texto reconocido.

Los juegos suelen mostrar el diálogo letra por letra. El estabilizador recibe
el texto leído en cada ciclo y solo emite un Dialogo cuando ese texto lleva
un tiempo sin cambiar, sin repetir el último diálogo emitido. Cuando la
región se queda sin texto, emite un FinDialogo (la caja del juego se cerró).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher


@dataclass(frozen=True)
class Dialogo:
    texto: str
    """Líneas unidas con espacios normalizados; es lo que se compara y se traduce."""
    lineas: tuple[str, ...]
    """Líneas tal como las devolvió el OCR."""
    amplia_anterior: bool
    """True si completa el diálogo anterior (el juego hizo una pausa a mitad de frase)."""
    instante: float
    """Momento de la emisión, según el reloj del estabilizador."""


@dataclass(frozen=True)
class FinDialogo:
    """La región lleva tiempo_estable_s sin texto: el diálogo mostrado se cerró."""

    instante: float


def normalizar(lineas: Sequence[str]) -> str:
    """Une las líneas en un solo texto con un espacio entre palabras."""
    return " ".join(" ".join(lineas).split())


def contar_alfanumericos(texto: str) -> int:
    return sum(caracter.isalnum() for caracter in texto)


def similitud(texto_a: str, texto_b: str) -> float:
    """Entre 0 (nada en común) y 1 (iguales)."""
    return SequenceMatcher(None, texto_a, texto_b).ratio()


class EstabilizadorTexto:
    """Decide cuándo un texto está completo y si es un diálogo nuevo.

    Un texto se emite cuando se mantiene igual durante tiempo_estable_s; hacen
    falta al menos dos lecturas iguales. No se emite si:
      - tiene menos de min_caracteres letras o números (ruido),
      - se parece al último emitido (similitud >= similitud_repetida),
      - es solo un fragmento inicial del último emitido.
    Si empieza con el último emitido y agrega al menos min_caracteres letras o
    números, se emite marcado como ampliación de ese diálogo.

    Si con un diálogo en pantalla la región se queda sin texto (o solo ruido)
    durante tiempo_estable_s, se emite un FinDialogo. Un parpadeo más corto no
    cuenta. Después de un cierre, un diálogo igual al anterior es una nueva
    aparición y se vuelve a emitir.
    """

    def __init__(
        self, tiempo_estable_s: float, min_caracteres: int, similitud_repetida: float
    ) -> None:
        self.tiempo_estable_s = tiempo_estable_s
        self.min_caracteres = min_caracteres
        self.similitud_repetida = similitud_repetida
        self._candidato = ""
        self._lineas_candidato: tuple[str, ...] = ()
        self._candidato_desde = 0.0
        # El candidato ya se emitió o se descartó; no hay que volver a evaluarlo.
        self._resuelto = True
        self._ultimo_emitido: str | None = None
        self._dialogo_visible = False

    def reconfigurar(
        self, tiempo_estable_s: float, min_caracteres: int, similitud_repetida: float
    ) -> None:
        """Cambia los criterios conservando la memoria (último emitido, candidato, visibilidad)."""
        self.tiempo_estable_s = tiempo_estable_s
        self.min_caracteres = min_caracteres
        self.similitud_repetida = similitud_repetida

    def procesar(self, lineas: Sequence[str], instante: float) -> Dialogo | FinDialogo | None:
        """Recibe las líneas leídas en un ciclo y devuelve el evento a emitir, si hay alguno."""
        texto = normalizar(lineas)
        if texto != self._candidato:
            self._candidato = texto
            self._lineas_candidato = tuple(lineas)
            self._candidato_desde = instante
            self._resuelto = False
            return None
        if self._resuelto or instante - self._candidato_desde < self.tiempo_estable_s:
            return None

        self._resuelto = True
        if contar_alfanumericos(texto) < self.min_caracteres:
            return self._cerrar_dialogo(instante)
        amplia_anterior = self._amplia_ultimo(texto)
        if not amplia_anterior and self._repite_ultimo(texto):
            return None
        self._ultimo_emitido = texto
        self._dialogo_visible = True
        return Dialogo(
            texto=texto,
            lineas=self._lineas_candidato,
            amplia_anterior=amplia_anterior,
            instante=instante,
        )

    def _cerrar_dialogo(self, instante: float) -> FinDialogo | None:
        if not self._dialogo_visible:
            return None
        self._dialogo_visible = False
        self._ultimo_emitido = None
        return FinDialogo(instante)

    def _amplia_ultimo(self, texto: str) -> bool:
        ultimo = self._ultimo_emitido
        if ultimo is None or not texto.startswith(ultimo):
            return False
        return contar_alfanumericos(texto[len(ultimo):]) >= self.min_caracteres

    def _repite_ultimo(self, texto: str) -> bool:
        ultimo = self._ultimo_emitido
        if ultimo is None:
            return False
        return ultimo.startswith(texto) or similitud(texto, ultimo) >= self.similitud_repetida
