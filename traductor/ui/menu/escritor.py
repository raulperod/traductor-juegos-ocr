"""Escritura de config.toml desde el menú, con retardo.

Los controles llaman a cambiar() en cada movimiento; los cambios se juntan y
se escriben de una vez cuando pasan retardo_ms sin cambios nuevos, para no
reescribir el archivo (ni recargar el servidor) a cada paso de un control.
"""

from __future__ import annotations

from collections import deque
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

from traductor.configuracion import (
    ErrorArchivoEnUso,
    ErrorConfiguracion,
    Valor,
    guardar_valores,
)

# Hashes escritos que se recuerdan para reconocer los propios al volver por la vigilancia.
HASHES_RECORDADOS = 20


class EscritorConfig(QObject):
    guardando = Signal()
    guardado = Signal(str)
    """Hash del contenido escrito."""
    fallo = Signal(str)
    """Motivo; si el archivo estaba en uso, los cambios se conservan y se reintenta."""

    def __init__(self, ruta: Path, retardo_ms: int = 500) -> None:
        super().__init__()
        self.ruta = Path(ruta)
        self._pendientes: dict[str, dict[str, Valor]] = {}
        self._propios: deque[str] = deque(maxlen=HASHES_RECORDADOS)
        self._temporizador = QTimer(self)
        self._temporizador.setSingleShot(True)
        self._temporizador.setInterval(retardo_ms)
        self._temporizador.timeout.connect(self.escribir_ya)

    @property
    def hay_pendientes(self) -> bool:
        return bool(self._pendientes)

    def cambiar(self, seccion: str, clave: str, valor: Valor) -> None:
        """Anota un cambio; se escribe cuando pasa el retardo sin cambios nuevos."""
        self._pendientes.setdefault(seccion, {})[clave] = valor
        self._temporizador.start()

    def descartar_pendientes(self) -> None:
        self._temporizador.stop()
        self._pendientes.clear()

    def escribir_ya(self) -> bool:
        """Escribe los cambios pendientes. False si no se pudo: con el archivo en uso los
        conserva y reintenta (hay_pendientes sigue en True); con un valor inválido los descarta."""
        self._temporizador.stop()
        if not self._pendientes:
            return True
        self.guardando.emit()
        try:
            hash_escrito = guardar_valores(self.ruta, self._pendientes)
        except ErrorArchivoEnUso as error:
            # Otro programa lo tiene abierto: se conservan los cambios y se reintenta.
            self.fallo.emit(str(error))
            self._temporizador.start()
            return False
        except ErrorConfiguracion as error:
            # Un valor inválido no se puede escribir; se descarta para no bloquear los siguientes.
            self._pendientes.clear()
            self.fallo.emit(str(error))
            return False
        self._pendientes.clear()
        self._propios.append(hash_escrito)
        self.guardado.emit(hash_escrito)
        return True

    def registrar_propio(self, hash_: str) -> None:
        """Una escritura hecha por otro camino (p. ej., un cambio de perfil) cuenta como
        propia: la barra de estado la sigue ("esperando al servidor", "aplicado")."""
        self._propios.append(hash_)
        self.guardado.emit(hash_)

    def es_propio(self, hash_: str | None) -> bool:
        """Si ese hash lo escribió este escritor (para no recargar los controles con su propio cambio).

        Cada versión propia se reconoce una sola vez, junto con las anteriores que la
        vigilancia no llegó a ver: si después alguien deja el archivo a mano igual a
        una de ellas, es un cambio externo.
        """
        if hash_ not in self._propios:
            return False
        while self._propios.popleft() != hash_:
            pass
        return True
