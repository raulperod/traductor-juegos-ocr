"""Canal de diálogos: historial, traducciones y difusión a los clientes conectados.

No sabe nada de red: el servidor solo traslada a cada WebSocket los mensajes
que el canal deja en la cola de ese cliente. Mensajes (diccionarios JSON):

    {"tipo": "historial", "entradas": [...], "limite": N}    al suscribirse
    {"tipo": "estado", "capturando": bool, "motor": str|None, "error": str|None,
     "dialogo_visible": bool, "config_aplicada": str|None, "config_error": str|None,
     "config_aviso": str|None, "modo": "automatico"|"manual", "leyendo": bool,
     "atajo": str|None}
    {"tipo": "dialogo", "id", "original", "traduccion", "error", "hora", "reemplaza": id|None}
    {"tipo": "traduccion", "id", "traduccion", "error"}

dialogo_visible indica si el último diálogo sigue en pantalla: un "dialogo" lo
pone en true y, cuando la caja del juego se cierra, llega un "estado" con false.
config_aplicada es el hash de la versión de config.toml que el servidor aplicó;
config_error, por qué la última versión no se pudo aplicar; config_aviso, un
cambio que requiere reiniciar. modo es el de [control]: en "manual" no se
captura (capturando es false) salvo en una ráfaga a pedido, mientras la cual
leyendo es true. atajo es el de [control] (la página lo menciona en modo manual).

Del cliente al servidor:

    {"tipo": "traducir_ahora"}    (el panel) pide una ráfaga; se ignora en modo
                                  automático o si ya hay una en curso
    {"tipo": "reintentar", "id"}  (la página) vuelve a traducir una línea que
                                  falló; llega un "traduccion" con todo en null
                                  (pendiente) y después el resultado

Todo otro mensaje del cliente se ignora.
"""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from traductor.traduccion.base import LineaContexto

Mensaje = dict[str, Any]
TIPO_TRADUCIR_AHORA = "traducir_ahora"
TIPO_REINTENTAR = "reintentar"


def hora_actual() -> str:
    return datetime.now().strftime("%H:%M:%S")


@dataclass
class Entrada:
    id: int
    original: str
    hora: str
    traduccion: str | None = None
    error: str | None = None
    """Motivo por el que no se pudo traducir, si falló."""


class CanalDialogos:
    def __init__(self, limite: int, obtener_hora: Callable[[], str] = hora_actual) -> None:
        self.limite = limite
        self._obtener_hora = obtener_hora
        self._entradas: deque[Entrada] = deque(maxlen=limite)
        self._siguiente_id = 1
        self._clientes: set[asyncio.Queue[Mensaje]] = set()
        self._estado: Mensaje = {
            "tipo": "estado",
            "capturando": False,
            "motor": None,
            "error": None,
            "dialogo_visible": False,
            "config_aplicada": None,
            "config_error": None,
            "config_aviso": None,
            "modo": "automatico",
            "leyendo": False,
            "atajo": None,
        }

    @property
    def estado(self) -> Mensaje:
        """Copia del último estado difundido."""
        return dict(self._estado)

    @property
    def entradas(self) -> list[Entrada]:
        return list(self._entradas)

    @property
    def cantidad_clientes(self) -> int:
        return len(self._clientes)

    def suscribir(self) -> asyncio.Queue[Mensaje]:
        """Registra un cliente; su cola empieza con el estado y el historial actuales."""
        cola: asyncio.Queue[Mensaje] = asyncio.Queue()
        cola.put_nowait(dict(self._estado))
        cola.put_nowait(
            {
                "tipo": "historial",
                "entradas": [asdict(entrada) for entrada in self._entradas],
                "limite": self.limite,
            }
        )
        self._clientes.add(cola)
        return cola

    def desuscribir(self, cola: asyncio.Queue[Mensaje]) -> None:
        self._clientes.discard(cola)

    def publicar_dialogo(self, original: str, amplia_anterior: bool = False) -> Entrada:
        """Agrega un diálogo sin traducir. Si amplía al anterior, lo reemplaza."""
        reemplaza = None
        if amplia_anterior and self._entradas:
            reemplaza = self._entradas.pop().id
        entrada = Entrada(id=self._siguiente_id, original=original, hora=self._obtener_hora())
        self._siguiente_id += 1
        self._entradas.append(entrada)
        # El mensaje "dialogo" ya implica que está visible; no hace falta difundir el estado.
        self._estado["dialogo_visible"] = True
        self._difundir({"tipo": "dialogo", **asdict(entrada), "reemplaza": reemplaza})
        return entrada

    def publicar_fin_dialogo(self) -> None:
        """La caja de diálogo del juego se cerró."""
        self.actualizar_estado(dialogo_visible=False)

    def pendiente(self, id_entrada: int) -> str | None:
        """Texto original a traducir, o None si la entrada ya no está o ya se tradujo."""
        entrada = self._buscar(id_entrada)
        if entrada is None or entrada.traduccion is not None or entrada.error is not None:
            return None
        return entrada.original

    def contexto_para(self, id_entrada: int, cantidad: int) -> list[LineaContexto]:
        """Las últimas `cantidad` entradas traducidas anteriores a id_entrada, en orden."""
        if cantidad <= 0:
            return []
        traducidas = [
            LineaContexto(entrada.original, entrada.traduccion)
            for entrada in self._entradas
            if entrada.id < id_entrada and entrada.traduccion
        ]
        return traducidas[-cantidad:]

    def publicar_traduccion(
        self, id_entrada: int, traduccion: str | None, error: str | None = None
    ) -> None:
        """Completa una entrada; se ignora si mientras tanto fue reemplazada o descartada."""
        entrada = self._buscar(id_entrada)
        if entrada is None:
            return
        entrada.traduccion = traduccion
        entrada.error = error
        self._difundir(
            {"tipo": "traduccion", "id": id_entrada, "traduccion": traduccion, "error": error}
        )

    def reintentar(self, id_entrada: int) -> bool:
        """Deja una línea que falló pendiente otra vez; True si había que reintentarla."""
        entrada = self._buscar(id_entrada)
        if entrada is None or entrada.error is None:
            return False
        entrada.traduccion = None
        entrada.error = None
        self._difundir({"tipo": "traduccion", "id": id_entrada, "traduccion": None, "error": None})
        return True

    def actualizar_estado(self, **cambios: Any) -> None:
        """Cambia capturando, motor o error y avisa a los clientes si algo cambió."""
        nuevo = self._estado | cambios
        if nuevo == self._estado:
            return
        self._estado = nuevo
        self._difundir(dict(self._estado))

    def _buscar(self, id_entrada: int) -> Entrada | None:
        return next((entrada for entrada in self._entradas if entrada.id == id_entrada), None)

    def _difundir(self, mensaje: Mensaje) -> None:
        for cola in self._clientes:
            cola.put_nowait(mensaje)
