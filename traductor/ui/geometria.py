"""Cuentas para mover y redimensionar marcos sobre la pantalla (sin Qt).

Todo en píxeles físicos, relativos al monitor.
"""

from __future__ import annotations

from typing import Literal

from traductor.ui.modelo_overlay import (
    ALTO_MINIMO_SELECCION,
    ANCHO_MINIMO_SELECCION,
    Rectangulo,
)

Manija = Literal["mover", "n", "s", "e", "o", "ne", "no", "se", "so"]
Direccion = Literal["izquierda", "derecha", "arriba", "abajo"]

PASO_FLECHA = 1
PASO_FLECHA_GRANDE = 10


def manija_en(x: int, y: int, rect: Rectangulo, margen: int) -> Manija | None:
    """Qué parte del marco hay bajo el punto: una esquina, un borde, el centro o nada.

    Los bordes se pueden tomar hasta margen píxeles por dentro o por fuera;
    las esquinas tienen prioridad sobre los bordes.
    """
    derecha = rect.izquierda + rect.ancho
    abajo = rect.arriba + rect.alto
    if not (rect.izquierda - margen <= x <= derecha + margen):
        return None
    if not (rect.arriba - margen <= y <= abajo + margen):
        return None
    vertical = "n" if abs(y - rect.arriba) <= margen else "s" if abs(y - abajo) <= margen else ""
    horizontal = "o" if abs(x - rect.izquierda) <= margen else "e" if abs(x - derecha) <= margen else ""
    manija = vertical + horizontal
    return manija or "mover"  # type: ignore[return-value]


def arrastrar(
    rect: Rectangulo,
    manija: Manija,
    dx: int,
    dy: int,
    ancho_monitor: int,
    alto_monitor: int,
    *,
    ancho_minimo: int = ANCHO_MINIMO_SELECCION,
    alto_minimo: int = ALTO_MINIMO_SELECCION,
) -> Rectangulo:
    """Aplica un arrastre: mover todo, o mover los bordes de la manija dejando fijos los opuestos.

    Respeta el tamaño mínimo y nunca se sale del monitor.
    """
    if manija == "mover":
        return Rectangulo(
            _limitar(rect.izquierda + dx, 0, ancho_monitor - rect.ancho),
            _limitar(rect.arriba + dy, 0, alto_monitor - rect.alto),
            rect.ancho,
            rect.alto,
        )

    izquierda, arriba = rect.izquierda, rect.arriba
    derecha, abajo = rect.izquierda + rect.ancho, rect.arriba + rect.alto
    if "o" in manija:
        izquierda = _limitar(izquierda + dx, 0, derecha - ancho_minimo)
    if "e" in manija:
        derecha = _limitar(derecha + dx, izquierda + ancho_minimo, ancho_monitor)
    if "n" in manija:
        arriba = _limitar(arriba + dy, 0, abajo - alto_minimo)
    if "s" in manija:
        abajo = _limitar(abajo + dy, arriba + alto_minimo, alto_monitor)
    return Rectangulo(izquierda, arriba, derecha - izquierda, abajo - arriba)


def desplazar(
    rect: Rectangulo, direccion: Direccion, grande: bool, ancho_monitor: int, alto_monitor: int
) -> Rectangulo:
    """Mueve el marco con las flechas: 1 píxel, o 10 si grande (Shift)."""
    paso = PASO_FLECHA_GRANDE if grande else PASO_FLECHA
    dx = {"izquierda": -paso, "derecha": paso}.get(direccion, 0)
    dy = {"arriba": -paso, "abajo": paso}.get(direccion, 0)
    return arrastrar(rect, "mover", dx, dy, ancho_monitor, alto_monitor)


def _limitar(valor: int, minimo: int, maximo: int) -> int:
    return max(minimo, min(valor, maximo))
