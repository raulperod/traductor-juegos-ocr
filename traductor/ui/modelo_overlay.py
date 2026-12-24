"""Lógica del overlay y del selector que no depende de Qt: qué mostrar y dónde."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from traductor.captura import Monitor
from traductor.configuracion import ConfigCaptura, ConfigOverlay, ConfigServidor

# Selección mínima aceptada por el selector de región, en píxeles físicos.
ANCHO_MINIMO_SELECCION = 40
ALTO_MINIMO_SELECCION = 20


@dataclass(frozen=True)
class Rectangulo:
    """En píxeles físicos, relativo al monitor."""

    izquierda: int
    arriba: int
    ancho: int
    alto: int


@dataclass(frozen=True)
class Vista:
    """Lo que el overlay tiene que dibujar."""

    traduccion: str
    original: str
    pendiente: bool
    """La traducción todavía no llegó."""
    hablante: str = ""


def calcular_rectangulo(
    region: ConfigCaptura, monitor: Monitor, config: ConfigOverlay
) -> Rectangulo:
    """Dónde va el overlay según [overlay].posicion, sin salirse del monitor."""
    if config.posicion == "sobre_region":
        return Rectangulo(region.izquierda, region.arriba, region.ancho, region.alto)
    alto = min(config.alto, monitor.alto)
    if config.posicion == "personalizada":
        ancho = min(config.ancho, monitor.ancho)
        return Rectangulo(
            min(config.izquierda, monitor.ancho - ancho),
            min(config.arriba, monitor.alto - alto),
            ancho,
            alto,
        )
    if config.posicion == "encima_de_region":
        arriba = max(0, region.arriba - alto)
    else:
        arriba = min(region.arriba + region.alto, monitor.alto - alto)
    return Rectangulo(region.izquierda, arriba, region.ancho, alto)


def url_websocket(config: ConfigServidor) -> str:
    return config.direccion("ws") + "/ws"


def elegir_pantalla(monitor: Monitor, pantallas: Sequence[tuple[int, int, int, int, float]]) -> int:
    """Índice de la pantalla de Qt que corresponde al monitor de mss.

    Cada pantalla es (x, y, ancho, alto, escala): geometría lógica de Qt y su
    factor de escala. Se compara el tamaño físico y, si hay varias iguales, la
    posición. Si ninguna coincide, devuelve 0 (la principal).
    """

    def fisico(pantalla: tuple[int, int, int, int, float]) -> tuple[int, int, int, int]:
        x, y, ancho, alto, escala = pantalla
        return round(x * escala), round(y * escala), round(ancho * escala), round(alto * escala)

    candidatas = [
        indice
        for indice, pantalla in enumerate(pantallas)
        if fisico(pantalla)[2:] == (monitor.ancho, monitor.alto)
    ]
    if not candidatas:
        return 0
    return min(
        candidatas,
        key=lambda indice: abs(fisico(pantallas[indice])[0] - monitor.izquierda)
        + abs(fisico(pantallas[indice])[1] - monitor.arriba),
    )


def a_coordenadas_de_imagen(
    x: float, y: float, tamano_ventana: tuple[int, int], tamano_imagen: tuple[int, int]
) -> tuple[int, int]:
    """Convierte un punto de la ventana del selector a píxeles de la captura (físicos)."""
    ancho_ventana, alto_ventana = tamano_ventana
    ancho_imagen, alto_imagen = tamano_imagen
    columna = round(x * ancho_imagen / ancho_ventana)
    fila = round(y * alto_imagen / alto_ventana)
    return min(max(columna, 0), ancho_imagen), min(max(fila, 0), alto_imagen)


def seleccion_valida(ancho: int, alto: int) -> bool:
    return ancho >= ANCHO_MINIMO_SELECCION and alto >= ALTO_MINIMO_SELECCION


def ubicar_barra(
    izquierda: int, arriba: int, ancho: int, alto: int, ancho_monitor: int, alto_monitor: int
) -> tuple[int, int]:
    """Posición de la barrita (píxeles físicos) que la deja entera dentro del monitor:
    si quedó afuera (otro monitor, otra resolución), vuelve al borde."""
    return (
        max(0, min(izquierda, ancho_monitor - ancho)),
        max(0, min(arriba, alto_monitor - alto)),
    )


class EstadoOverlay:
    """Sigue los mensajes del WebSocket (ver traductor/canal.py) y decide qué mostrar."""

    def __init__(self) -> None:
        self.conectado = False
        self._dialogo_visible = False
        self._actual: dict[str, Any] | None = None
        self._opciones: list[dict[str, Any]] = []

    def procesar(self, mensaje: dict[str, Any]) -> None:
        tipo = mensaje.get("tipo")
        if tipo == "estado":
            self._dialogo_visible = bool(mensaje.get("dialogo_visible"))
        elif tipo == "historial":
            entradas = mensaje.get("entradas") or []
            self._actual = dict(entradas[-1]) if entradas else None
            self._opciones = []  # si hay, llegan enseguida
        elif tipo == "opciones":
            self._opciones = list(mensaje.get("opciones") or [])
        elif tipo == "dialogo":
            self._actual = dict(mensaje)
            self._dialogo_visible = True
        elif tipo == "traduccion" and self._actual and mensaje.get("id") == self._actual["id"]:
            self._actual["traduccion"] = mensaje.get("traduccion")
            self._actual["error"] = mensaje.get("error")

    def cambiar_conexion(self, conectado: bool) -> None:
        self.conectado = conectado

    @property
    def opciones(self) -> Vista | None:
        """Las opciones de respuesta como una lista numerada; None si no hay. La que no se
        pudo traducir queda en inglés."""
        if not (self.conectado and self._opciones):
            return None
        textos = [
            opcion.get("traduccion") or (opcion.get("original", "") if opcion.get("error") else "…")
            for opcion in self._opciones
        ]
        lista = "\n".join(f"{numero}. {texto}" for numero, texto in enumerate(textos, 1))
        return Vista(traduccion=lista, original="", pendiente=False)

    @property
    def vista(self) -> Vista | None:
        """None si no hay que mostrar nada (sin conexión o sin diálogo en pantalla)."""
        if not (self.conectado and self._dialogo_visible and self._actual):
            return None
        original = self._actual.get("original", "")
        hablante = self._actual.get("hablante") or ""  # un servidor anterior no lo manda
        traduccion = self._actual.get("traduccion")
        if self._actual.get("error"):
            # Si no se pudo traducir, mejor el original que un mensaje de error encima del juego.
            return Vista(traduccion=original, original=original, pendiente=False, hablante=hablante)
        if traduccion is None:
            return Vista(traduccion="", original=original, pendiente=True, hablante=hablante)
        return Vista(traduccion=traduccion, original=original, pendiente=False, hablante=hablante)
