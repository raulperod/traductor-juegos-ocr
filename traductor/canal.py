"""Canal de diálogos: historial, traducciones y difusión a los clientes conectados.

No sabe nada de red: el servidor solo traslada a cada WebSocket los mensajes
que el canal deja en la cola de ese cliente. Mensajes (diccionarios JSON):

    {"tipo": "historial", "entradas": [...], "limite": N}    al suscribirse
    {"tipo": "estado", "capturando": bool, "motor": str|None, "error": str|None,
     "dialogo_visible": bool, "config_aplicada": str|None, "config_error": str|None,
     "config_aviso": str|None, "ocr_aviso": str|None, "modo": "automatico"|"manual", "leyendo": bool,
     "atajo": str|None, "error_desde": str|None}
    {"tipo": "dialogo", "id", "original", "traduccion", "error", "hora", "corregida": bool,
     "hablante", "reemplaza": id|None}
    {"tipo": "traduccion", "id", "traduccion", "error", "corregida": bool}
    {"tipo": "opciones", "opciones": [{"original", "traduccion", "error"}]}    las opciones de
                                              respuesta en pantalla; vacío = ya no hay. Al
                                              suscribirse llega solo si hay
    {"tipo": "aviso_linea", "id", "texto"}    un pedido sobre esa línea no se pudo cumplir;
                                              la línea sigue como estaba

dialogo_visible indica si el último diálogo sigue en pantalla: un "dialogo" lo
pone en true y, cuando la caja del juego se cierra, llega un "estado" con false.
config_aplicada es el hash de la versión de config.toml que el servidor aplicó;
config_error, por qué la última versión no se pudo aplicar; config_aviso, un
cambio que requiere reiniciar. modo es el de [control]: en "manual" no se
captura (capturando es false) salvo en una ráfaga a pedido, mientras la cual
leyendo es true. atajo es la tecla que el panel tiene registrada para traducir (la página la
menciona en modo manual); null si no hay panel o la tecla está ocupada. error_desde es la hora
(HH:MM:SS) en que empezó el error.
corregida: la traducción la escribió el usuario. hablante: quién lo dice, o vacío.

Del cliente al servidor:

    {"tipo": "traducir_ahora"}    (el panel) pide una ráfaga; se ignora en modo
                                  automático o si ya hay una en curso
    {"tipo": "atajo_registrado", "atajo": str|None}  (el panel) qué tecla traduce de
                                  verdad; al cerrarse su conexión pasa a null
    {"tipo": "reintentar", "id"}  (la página) vuelve a traducir una línea que
                                  falló; llega un "traduccion" con todo en null
                                  (pendiente) y después el resultado
    {"tipo": "traducir_otra_vez", "id"}  (la página) pide otra versión de una línea
                                  ya traducida; si sale, reemplaza la corrección
    {"tipo": "corregir", "id", "traduccion"}  (la página) guarda la traducción que
                                  escribió el usuario; llega un "traduccion"

Todo otro mensaje del cliente se ignora.
"""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from traductor.traduccion.base import LineaContexto

Mensaje = dict[str, Any]
TIPO_TRADUCIR_AHORA = "traducir_ahora"
TIPO_ATAJO = "atajo_registrado"
TIPO_REINTENTAR = "reintentar"
TIPO_OTRA_VEZ = "traducir_otra_vez"
TIPO_CORREGIR = "corregir"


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
    corregida: bool = False
    """La traducción la escribió el usuario."""
    hablante: str = ""


class CanalDialogos:
    def __init__(self, limite: int, obtener_hora: Callable[[], str] = hora_actual) -> None:
        self.limite = limite
        self._obtener_hora = obtener_hora
        self._entradas: deque[Entrada] = deque(maxlen=limite)
        self._siguiente_id = 1
        self._opciones: list[Mensaje] = []
        # Traducción y corregida de las líneas a las que se les pidió otra versión.
        self._anteriores: dict[int, tuple[str | None, bool]] = {}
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
            "ocr_aviso": None,
            "error_desde": None,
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
        if self._opciones:
            cola.put_nowait(self._mensaje_opciones())
        self._clientes.add(cola)
        return cola

    def desuscribir(self, cola: asyncio.Queue[Mensaje]) -> None:
        self._clientes.discard(cola)

    def publicar_dialogo(
        self, original: str, amplia_anterior: bool = False, hablante: str = ""
    ) -> Entrada:
        """Agrega un diálogo sin traducir. Si amplía al anterior, lo reemplaza."""
        reemplaza = None
        if amplia_anterior and self._entradas:
            reemplaza = self._entradas.pop().id
        entrada = Entrada(
            id=self._siguiente_id, original=original, hora=self._obtener_hora(), hablante=hablante
        )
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
        self,
        id_entrada: int,
        traduccion: str | None,
        error: str | None = None,
        corregida: bool = False,
    ) -> bool:
        """Completa una entrada. Se ignora (False) si mientras tanto fue reemplazada o
        descartada, o si el usuario la corrigió."""
        self._anteriores.pop(id_entrada, None)
        entrada = self._buscar(id_entrada)
        if entrada is None or entrada.corregida:
            return False
        self._cambiar(entrada, traduccion, error, corregida)
        return True

    def publicar_opciones(self, textos: Sequence[str]) -> None:
        """Las opciones que hay ahora en pantalla; las que ya estaban conservan su traducción."""
        if list(textos) == [opcion["original"] for opcion in self._opciones]:
            return
        conocidas = {opcion["original"]: opcion for opcion in self._opciones}
        self._opciones = [
            dict(conocidas.get(texto, {"original": texto, "traduccion": None, "error": None}))
            for texto in textos
        ]
        self._difundir(self._mensaje_opciones())

    def opcion_pendiente(self) -> str | None:
        """La primera opción sin traducir."""
        return next(
            (o["original"] for o in self._opciones if o["traduccion"] is None and o["error"] is None), None
        )

    def traducir_opcion(self, original: str, traduccion: str | None, error: str | None = None) -> None:
        """Se ignora si esa opción ya no está."""
        cambiadas = [opcion for opcion in self._opciones if opcion["original"] == original]
        for opcion in cambiadas:
            opcion.update(traduccion=traduccion, error=error)
        if cambiadas:
            self._difundir(self._mensaje_opciones())

    def _mensaje_opciones(self) -> Mensaje:
        return {"tipo": "opciones", "opciones": [dict(opcion) for opcion in self._opciones]}

    def hablante_de(self, id_entrada: int) -> str:
        entrada = self._buscar(id_entrada)
        return "" if entrada is None else entrada.hablante

    def original_de(self, id_entrada: int) -> str | None:
        entrada = self._buscar(id_entrada)
        return None if entrada is None else entrada.original

    def corregir(self, id_entrada: int, traduccion: str) -> None:
        """Pone la traducción que escribió el usuario, aunque la línea esté pendiente."""
        self._anteriores.pop(id_entrada, None)
        entrada = self._buscar(id_entrada)
        if entrada is not None:
            self._cambiar(entrada, traduccion, None, corregida=True)

    def pedir_otra_vez(self, id_entrada: int) -> bool:
        """Deja pendiente una línea ya traducida para pedir otra versión; True si se pudo."""
        entrada = self._buscar(id_entrada)
        if entrada is None or entrada.traduccion is None:
            return False
        self._anteriores[id_entrada] = (entrada.traduccion, entrada.corregida)
        self._cambiar(entrada, None, None, corregida=False)
        return True

    def es_otra_vez(self, id_entrada: int) -> bool:
        return id_entrada in self._anteriores

    def traduccion_anterior(self, id_entrada: int) -> str | None:
        """La que tenía una línea antes de pedir otra versión."""
        return self._anteriores.get(id_entrada, (None, False))[0]

    def devolver_anterior(self, id_entrada: int, aviso: str) -> None:
        """No salió otra versión: vuelve la que había, con un aviso. Se ignora si el usuario
        la corrigió mientras tanto."""
        entrada = self._buscar(id_entrada)
        anterior = self._anteriores.pop(id_entrada, None)
        if entrada is None or anterior is None:
            return
        self._cambiar(entrada, anterior[0], None, corregida=anterior[1])
        self.avisar_linea(id_entrada, aviso)

    def avisar_linea(self, id_entrada: int, texto: str) -> None:
        self._difundir({"tipo": "aviso_linea", "id": id_entrada, "texto": texto})

    def reintentar(self, id_entrada: int) -> bool:
        """Deja una línea que falló pendiente otra vez; True si había que reintentarla."""
        entrada = self._buscar(id_entrada)
        if entrada is None or entrada.error is None:
            return False
        self._cambiar(entrada, None, None, corregida=False)
        return True

    def _cambiar(
        self, entrada: Entrada, traduccion: str | None, error: str | None, corregida: bool
    ) -> None:
        entrada.traduccion = traduccion
        entrada.error = error
        entrada.corregida = corregida
        self._difundir(
            {
                "tipo": "traduccion",
                "id": entrada.id,
                "traduccion": traduccion,
                "error": error,
                "corregida": corregida,
            }
        )

    def actualizar_estado(self, **cambios: Any) -> None:
        """Cambia capturando, motor o error y avisa a los clientes si algo cambió."""
        nuevo = self._estado | cambios
        if not nuevo["error"]:
            nuevo["error_desde"] = None
        elif not self._estado["error"]:
            nuevo["error_desde"] = self._obtener_hora()
        if nuevo == self._estado:
            return
        self._estado = nuevo
        self._difundir(dict(self._estado))

    def _buscar(self, id_entrada: int) -> Entrada | None:
        return next((entrada for entrada in self._entradas if entrada.id == id_entrada), None)

    def _difundir(self, mensaje: Mensaje) -> None:
        for cola in self._clientes:
            cola.put_nowait(mensaje)
