"""Captura de una región fija de la pantalla con mss.

mss usa captura de pantalla estándar de Windows (GDI) y activa la conciencia
de DPI, por lo que todas las coordenadas están en píxeles físicos.
"""

from __future__ import annotations

from dataclasses import dataclass

import mss
import numpy as np

from traductor.configuracion import ConfigCaptura


class ErrorCaptura(Exception):
    """La región configurada no se puede capturar (monitor inexistente o región fuera de límites)."""


@dataclass(frozen=True)
class Monitor:
    """Monitor físico; izquierda/arriba son su posición en el escritorio virtual."""

    numero: int
    izquierda: int
    arriba: int
    ancho: int
    alto: int


def listar_monitores() -> list[Monitor]:
    """Devuelve los monitores conectados, numerados desde 1 como en config.toml."""
    with mss.MSS() as sesion:
        return _monitores_de_sesion(sesion)


def buscar_monitor(numero: int, monitores: list[Monitor] | None = None) -> Monitor:
    """El monitor indicado (numerado desde 1); lanza ErrorCaptura si no existe.

    Busca en monitores si se da (evita abrir una sesión de mss); si no, los lista.
    """
    return _buscar_monitor(listar_monitores() if monitores is None else monitores, numero)


def capturar_monitor(numero: int) -> tuple[Monitor, np.ndarray]:
    """Captura el monitor completo como BGR, sin depender de la región configurada."""
    with mss.MSS() as sesion:
        monitor = _buscar_monitor(_monitores_de_sesion(sesion), numero)
        return monitor, _a_bgr(sesion.grab(_rectangulo_del_monitor(monitor)))


def calcular_region(config: ConfigCaptura, monitor: Monitor) -> dict[str, int]:
    """Convierte la región relativa al monitor en coordenadas absolutas para mss.

    Lanza ErrorCaptura si la región se sale de los límites del monitor.
    """
    derecha = config.izquierda + config.ancho
    abajo = config.arriba + config.alto
    if derecha > monitor.ancho or abajo > monitor.alto:
        raise ErrorCaptura(
            f"La región ({config.izquierda}, {config.arriba}) de {config.ancho}x{config.alto} "
            f"termina en ({derecha}, {abajo}) y se sale del monitor {monitor.numero}, "
            f"que mide {monitor.ancho}x{monitor.alto}"
        )
    return {
        "left": monitor.izquierda + config.izquierda,
        "top": monitor.arriba + config.arriba,
        "width": config.ancho,
        "height": config.alto,
    }


class CapturadorRegion:
    """Captura repetidamente la misma región manteniendo abierta la sesión de mss.

    Uso:
        with CapturadorRegion(config.captura) as capturador:
            imagen = capturador.capturar()
    """

    def __init__(self, config: ConfigCaptura) -> None:
        self._sesion = mss.MSS()
        try:
            self.monitor = _buscar_monitor(_monitores_de_sesion(self._sesion), config.monitor)
            self.region = calcular_region(config, self.monitor)
        except Exception:
            self._sesion.close()
            raise

    def capturar(self) -> np.ndarray:
        """Devuelve la región como arreglo BGR uint8 de forma (alto, ancho, 3)."""
        return self._capturar_rectangulo(self.region)

    def capturar_monitor(self) -> np.ndarray:
        """Devuelve el monitor completo como arreglo BGR (útil para diagnóstico)."""
        return self._capturar_rectangulo(_rectangulo_del_monitor(self.monitor))

    def cerrar(self) -> None:
        self._sesion.close()

    def __enter__(self) -> CapturadorRegion:
        return self

    def __exit__(self, *_: object) -> None:
        self.cerrar()

    def _capturar_rectangulo(self, rectangulo: dict[str, int]) -> np.ndarray:
        return _a_bgr(self._sesion.grab(rectangulo))


def _a_bgr(captura: object) -> np.ndarray:
    # mss entrega BGRA; se descarta el canal alfa y se copia a memoria
    # contigua porque OpenCV lo requiere.
    return np.ascontiguousarray(np.asarray(captura)[:, :, :3])


def _rectangulo_del_monitor(monitor: Monitor) -> dict[str, int]:
    return {
        "left": monitor.izquierda,
        "top": monitor.arriba,
        "width": monitor.ancho,
        "height": monitor.alto,
    }


def _monitores_de_sesion(sesion: mss.MSS) -> list[Monitor]:
    # monitors[0] es el escritorio virtual completo; los monitores reales empiezan en 1.
    return [
        Monitor(
            numero=numero,
            izquierda=datos["left"],
            arriba=datos["top"],
            ancho=datos["width"],
            alto=datos["height"],
        )
        for numero, datos in enumerate(sesion.monitors)
        if numero > 0
    ]


def _buscar_monitor(monitores: list[Monitor], numero: int) -> Monitor:
    for monitor in monitores:
        if monitor.numero == numero:
            return monitor
    disponibles = ", ".join(str(m.numero) for m in monitores) or "ninguno"
    raise ErrorCaptura(f"No existe el monitor {numero}. Monitores disponibles: {disponibles}")
