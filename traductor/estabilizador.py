"""Estabilización del texto reconocido.

Los juegos suelen mostrar el diálogo letra por letra. El estabilizador recibe
el texto leído en cada ciclo y solo emite un Dialogo cuando ese texto lleva
un tiempo sin cambiar, sin repetir el último diálogo emitido. Si el OCR no
se pone de acuerdo (fondo en movimiento), emite la lectura más repetida. Cuando
la región se queda sin texto, emite un FinDialogo (la caja del juego se cerró).
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher

TOPE_INESTABLE_S = 1.5
"""Cuánto se espera a que se aquiete un texto que ya no crece antes de emitir la lectura
más repetida."""
SIMILITUD_MISMO_TEXTO = 0.8
"""Desde aquí, dos lecturas seguidas distintas son el mismo texto mal leído."""
PALABRAS_CORTAS = frozenset("no ok go hi oh ah uh um eh ow yo me us so".split())
"""Respuestas reales con menos letras que min_caracteres; el resto se descarta como ruido."""
_FRASE_TERMINADA = re.compile(r"[.!?…][\"'”’)\]]*$")
# Letras que el OCR confunde entre sí (en minúsculas): l, I, 1 y |; 0 y O; 5 y S.
_CONFUSIONES = str.maketrans({"i": "l", "1": "l", "|": "l", "0": "o", "5": "s"})


@dataclass(frozen=True)
class Dialogo:
    texto: str
    """Líneas unidas con espacios normalizados; es lo que se compara y se traduce."""
    lineas: tuple[str, ...]
    """Líneas tal como las devolvió el OCR."""
    amplia_anterior: bool
    """True si reemplaza al diálogo anterior: lo completa (el juego hizo una pausa a mitad
    de frase) o es casi igual pero con otra palabra."""
    instante: float
    """Momento de la emisión, según el reloj del estabilizador."""
    hablante: str = ""
    """Quién lo dice, si hay una zona para el nombre y se pudo leer."""


@dataclass(frozen=True)
class FinDialogo:
    """La región lleva tiempo_estable_s sin texto: el diálogo mostrado se cerró."""

    instante: float


@dataclass(frozen=True)
class Opciones:
    """Las opciones de respuesta en pantalla cambiaron; vacío = ya no hay."""

    textos: tuple[str, ...]


def normalizar(lineas: Sequence[str]) -> str:
    """Une las líneas en un solo texto con un espacio entre palabras."""
    return " ".join(" ".join(lineas).split())


def contar_alfanumericos(texto: str) -> int:
    return sum(caracter.isalnum() for caracter in texto)


def similitud(texto_a: str, texto_b: str) -> float:
    """Entre 0 (nada en común) y 1 (iguales)."""
    return SequenceMatcher(None, texto_a, texto_b).ratio()


def es_ruido(texto: str, min_caracteres: int) -> bool:
    """Tiene menos letras o números que el mínimo y no es una respuesta corta real ("No.")."""
    if contar_alfanumericos(texto) >= min_caracteres:
        return False
    return "".join(filter(str.isalnum, texto)).lower() not in PALABRAS_CORTAS


def misma_lectura(texto_a: str, texto_b: str) -> bool:
    """Los textos solo difieren en lo que el OCR suele confundir: signos, espacios,
    mayúsculas y letras parecidas."""
    return _clave_ocr(texto_a) == _clave_ocr(texto_b)


def _clave_ocr(texto: str) -> str:
    minusculas = texto.lower().translate(_CONFUSIONES).replace("rn", "m")
    return "".join(filter(str.isalnum, minusculas))


class EstabilizadorTexto:
    """Decide cuándo un texto está completo y si es un diálogo nuevo.

    Un texto se emite cuando se mantiene igual durante tiempo_estable_s; hacen
    falta al menos dos lecturas iguales. No se emite si:
      - es ruido (ver es_ruido),
      - es el último emitido con confusiones típicas del OCR (ver misma_lectura),
      - es un fragmento inicial del último emitido sin terminar la frase.
    Reemplaza al último emitido (amplia_anterior) si empieza con él y agrega al
    menos min_caracteres letras o números, o si se le parece (similitud >=
    similitud_repetida) pero cambió una palabra.

    Si las lecturas se parecen pero no se quedan iguales, el texto ya no crece
    y pasó el tope (TOPE_INESTABLE_S), se emite la más repetida. Desde ahí, otra
    lectura parecida solo cuenta si la emitida dejó de aparecer durante un tope
    entero: con un fondo en movimiento, una racha de malas lecturas no es un cambio.
    Lo mismo si el texto emitido (o el que este reemplazó) reaparece tras otra
    lectura parecida: un juego no vuelve atrás, el OCR sí.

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
        # El OCR no se pone de acuerdo con el diálogo actual (ver la clase).
        self._inestable = False
        self._reemplazado: str | None = None  # el que reemplazó el último, si se parecían
        # Lecturas parecidas entre sí desde _ventana_desde, para elegir la más repetida.
        self._ventana: Counter[tuple[str, ...]] = Counter()
        self._ventana_desde = 0.0
        self._ultima_leida = ""
        self._mayor_largo = 0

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
        mas_repetida = self._observar(texto, tuple(lineas), instante)
        if texto != self._candidato:
            self._candidato = texto
            self._lineas_candidato = tuple(lineas)
            self._candidato_desde = instante
            self._resuelto = False
        elif not self._resuelto and instante - self._candidato_desde >= self.tiempo_estable_s:
            self._resuelto = True
            if es_ruido(texto, self.min_caracteres):
                return self._cerrar_dialogo(instante)
            if not (self._inestable and self._se_parece_al_ultimo(texto)):
                vuelve_atras = texto == self._reemplazado
                dialogo = self._evaluar(self._lineas_candidato, instante)
                if dialogo is not None:
                    self._inestable = vuelve_atras
                    return dialogo
        if mas_repetida is None:
            return None
        dialogo = self._evaluar(mas_repetida, instante)
        if dialogo is not None:
            self._inestable = True
        return dialogo

    def _observar(
        self, texto: str, lineas: tuple[str, ...], instante: float
    ) -> tuple[str, ...] | None:
        """Junta las lecturas parecidas y, cada tope, devuelve la más repetida; None si
        todavía no toca o si no indica un texto nuevo."""
        if es_ruido(texto, self.min_caracteres):
            return None  # un parpadeo de la caja no corta la serie
        largo = contar_alfanumericos(texto)
        mismo_texto = texto == self._ultima_leida or (
            similitud(texto, self._ultima_leida) >= SIMILITUD_MISMO_TEXTO
        )
        if texto == self._ultimo_emitido and texto != self._ultima_leida and mismo_texto:
            self._inestable = True
        self._ultima_leida = texto
        if not mismo_texto or largo > self._mayor_largo:  # otro texto, o se sigue escribiendo
            self._mayor_largo = largo
            self._reiniciar_ventana(instante)
        self._ventana[lineas] += 1
        if instante - self._ventana_desde < max(TOPE_INESTABLE_S, 2 * self.tiempo_estable_s):
            return None
        ventana = self._ventana
        self._reiniciar_ventana(instante)
        veces = max(ventana.values())
        elegida = next(leida for leida in reversed(ventana) if ventana[leida] == veces)
        if self._ultimo_emitido in map(normalizar, ventana):
            return None  # el diálogo emitido sigue en pantalla
        if veces < 2 and self._se_parece_al_ultimo(normalizar(elegida)):
            return None
        return elegida

    def _reiniciar_ventana(self, instante: float) -> None:
        self._ventana = Counter()
        self._ventana_desde = instante

    def _evaluar(self, lineas: tuple[str, ...], instante: float) -> Dialogo | None:
        """El diálogo a emitir, o None si el texto repite el último."""
        texto = normalizar(lineas)
        amplia_anterior = self._amplia_ultimo(texto)
        if not amplia_anterior:
            if self._repite_ultimo(texto):
                return None
            amplia_anterior = self._cambia_una_palabra(texto)
        self._reemplazado = self._ultimo_emitido if amplia_anterior else None
        self._ultimo_emitido = texto
        self._dialogo_visible = True
        return Dialogo(
            texto=texto, lineas=lineas, amplia_anterior=amplia_anterior, instante=instante
        )

    def _cerrar_dialogo(self, instante: float) -> FinDialogo | None:
        self._ultima_leida = ""
        self._mayor_largo = 0
        self._inestable = False
        self._reiniciar_ventana(instante)
        if not self._dialogo_visible:
            return None
        self._dialogo_visible = False
        self._ultimo_emitido = None
        self._reemplazado = None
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
        if misma_lectura(texto, ultimo):
            return True
        return ultimo.startswith(texto) and not _FRASE_TERMINADA.search(texto)

    def _cambia_una_palabra(self, texto: str) -> bool:
        """Casi igual al último: lo reemplaza. Una frase corta que era su principio, no."""
        return self._se_parece_al_ultimo(texto) and not self._ultimo_emitido.startswith(texto)

    def _se_parece_al_ultimo(self, texto: str) -> bool:
        ultimo = self._ultimo_emitido
        return ultimo is not None and similitud(texto, ultimo) >= self.similitud_repetida


class EstabilizadorOpciones(EstabilizadorTexto):
    """Para la lista de opciones: si el juego quita la última, lo que queda es el principio
    de lo anterior, pero no un fragmento a medio leer."""

    def _repite_ultimo(self, texto: str) -> bool:
        return self._ultimo_emitido is not None and misma_lectura(texto, self._ultimo_emitido)
