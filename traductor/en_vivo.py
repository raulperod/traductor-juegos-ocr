"""Piezas del servidor que se reconfiguran en vivo cuando cambia config.toml."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Callable
from contextlib import aclosing
from dataclasses import dataclass, fields, replace

from traductor.bucle import BucleCaptura
from traductor.captura import CapturadorRegion, ErrorCaptura
from traductor.configuracion import ConfigCaptura, ConfigOCR, ConfigOllama, Configuracion
from traductor.estabilizador import Dialogo, EstabilizadorOpciones, FinDialogo, Opciones, es_ruido, normalizar
from traductor.ocr import FALTA_RAPIDOCR, MotorOCR, crear_motor_ocr, leer_imagen_capturada, validar_tamano
from traductor.ocr_rapido import instalado
from traductor.traduccion.base import Traductor
from traductor.traduccion.correcciones import Correcciones
from traductor.traduccion.glosario import Glosario
from traductor.zona import leer_nombre, separar_opciones

TOPE_RAFAGA_S = 5.0
"""Duración máxima de una lectura a pedido (modo manual)."""
NOMBRES_DE_ZONA = {"zona_nombre": "del nombre", "zona_opciones": "de las opciones"}


def secciones_cambiadas(anterior: Configuracion, nueva: Configuracion) -> set[str]:
    """Nombres de las secciones (campos de Configuracion) cuyo valor difiere."""
    return {
        campo.name
        for campo in fields(Configuracion)
        if getattr(anterior, campo.name) != getattr(nueva, campo.name)
    }


def lineas_de_contexto(config: Configuracion) -> int:
    """Diálogos anteriores que recibe el traductor; solo Ollama aprovecha el contexto."""
    return config.ollama.contexto if config.traduccion.motor == "ollama" else 0


def modelo_ollama_a_liberar(anterior: Configuracion, nueva: Configuracion) -> ConfigOllama | None:
    """El modelo de Ollama que queda sin uso al pasar de anterior a nueva: si se dejó de
    usar Ollama o se cambió de modelo (o de servidor). Ollama lo mantendría en la memoria
    de video MANTENER_CARGADO sin que nadie lo use, quitándosela al juego."""
    if anterior.traduccion.motor != "ollama":
        return None
    sigue = (nueva.ollama.url, nueva.ollama.modelo) == (anterior.ollama.url, anterior.ollama.modelo)
    if nueva.traduccion.motor == "ollama" and sigue:
        return None
    return anterior.ollama


@dataclass
class ReferenciaTraductor:
    """Traductor vigente; la tarea de traducción lo lee en cada vuelta, así se
    puede intercambiar entre dos traducciones."""

    traductor: Traductor
    lineas_contexto: int
    correcciones: Correcciones | None = None
    """Lo que el usuario corrigió a mano; le gana al traductor."""
    glosario: Glosario | None = None
    """Para mostrar el nombre de quien habla como lo pidió el usuario."""

    def nombrar(self, hablante: str) -> str:
        return self.glosario.aplicar(hablante) if self.glosario is not None else hablante


class CapturaEnVivo:
    """Captura → OCR → estabilizador, reconfigurable sin cortar (ver aplicar).

    Dos formas de leer: eventos() captura sin parar (modo automático) y
    leer_una_vez() hace una ráfaga corta a pedido (modo manual).
    """

    def __init__(
        self,
        config: Configuracion,
        crear_capturador: Callable[[ConfigCaptura], CapturadorRegion] = CapturadorRegion,
        crear_motor_ocr: Callable[[ConfigOCR], MotorOCR] = crear_motor_ocr,
        tope_rafaga_s: float = TOPE_RAFAGA_S,
        reloj: Callable[[], float] = time.monotonic,
    ) -> None:
        self._config = config
        self._crear_capturador = crear_capturador
        self._crear_motor_ocr = crear_motor_ocr
        self._tope_rafaga_s = tope_rafaga_s
        self._reloj = reloj
        self._capturador: CapturadorRegion | None = None
        self._bucle: BucleCaptura | None = None
        self._motor: MotorOCR | None = None
        self._config_motor: ConfigOCR | None = None
        self._zonas: dict[str, CapturadorRegion] = {}
        self._bucle_opciones: BucleCaptura | None = None

    @property
    def config(self) -> Configuracion:
        return self._config

    @property
    def aviso_ocr(self) -> str | None:
        if self._motor is not None and self._config_motor == self._config.ocr:
            return self._motor.aviso
        # Todavía no se creó: lo que ya se sabe es si falta instalarlo.
        falta = self._config.ocr.motor == "rapidocr" and not instalado()
        return FALTA_RAPIDOCR if falta else None

    def _motor_para(self, config: Configuracion) -> MotorOCR:
        """El mismo motor mientras no cambie [ocr]: RapidOCR tarda en cargar, y si falló no
        se vuelve a intentar en cada lectura."""
        if self._motor is None or self._config_motor != config.ocr:
            self._motor, self._config_motor = self._crear_motor_ocr(config.ocr), config.ocr
        return self._motor

    async def eventos(self) -> AsyncIterator[Dialogo | FinDialogo | Opciones]:
        """Diálogos, cierres de diálogo y cambios en las opciones de respuesta; abre el capturador al empezar y lo cierra al terminar."""
        self._motor = self._motor_para(self._config)
        self._capturador = self._crear_capturador(self._config.captura)
        hay_opciones = False
        try:
            self._zonas = self._abrir_zonas(self._config)
            self._bucle = BucleCaptura(
                self._capturador, self._motor, self._config.preprocesado, self._config.bucle, self._reloj
            )
            self._preparar_opciones()
            async for resultado in self._bucle.ejecutar():
                if resultado.dialogo is not None:
                    yield await self._con_hablante(
                        resultado.dialogo, self._zonas.get("zona_nombre"), self._motor
                    )
                elif resultado.fin_dialogo:
                    yield FinDialogo(instante=time.monotonic())
                opciones = await self._leer_cambio_de_opciones(hay_opciones)
                if opciones is not None:
                    hay_opciones = bool(opciones.textos)
                    yield opciones
        finally:
            self._capturador.cerrar()
            _cerrar(self._zonas)
            self._capturador = self._bucle = self._bucle_opciones = None
            self._zonas = {}

    async def _leer_cambio_de_opciones(self, hay_opciones: bool) -> Opciones | None:
        if self._bucle_opciones is None:  # la zona se quitó con opciones a la vista
            return Opciones(()) if hay_opciones else None
        ciclo = await self._bucle_opciones.ciclo()
        if ciclo.dialogo is not None:
            return Opciones(separar_opciones(ciclo.dialogo.lineas))
        return Opciones(()) if ciclo.fin_dialogo else None

    def _preparar_opciones(self) -> None:
        """Deja el bucle de las opciones de acuerdo con las zonas abiertas."""
        capturador = self._zonas.get("zona_opciones")
        if capturador is None:
            self._bucle_opciones = None
        elif self._bucle_opciones is None:
            self._bucle_opciones = BucleCaptura(
                capturador,
                self._motor,
                self._config.preprocesado,
                self._config.bucle,
                self._reloj,
                EstabilizadorOpciones,
            )
        else:
            self._bucle_opciones.cambiar_capturador(capturador)

    def _abrir_zonas(self, config: Configuracion) -> dict[str, CapturadorRegion]:
        zonas: dict[str, CapturadorRegion] = {}
        try:
            for nombre in NOMBRES_DE_ZONA:
                capturador = self._abrir_zona(config, nombre)
                if capturador is not None:
                    zonas[nombre] = capturador
        except Exception:
            _cerrar(zonas)
            raise
        return zonas

    def _abrir_zona(self, config: Configuracion, nombre: str) -> CapturadorRegion | None:
        zona = getattr(config, nombre)
        if not zona.activa:
            return None
        try:
            return self._crear_capturador(zona.region(config.captura.monitor))
        except ErrorCaptura as error:
            raise ErrorCaptura(f"La zona {NOMBRES_DE_ZONA[nombre]} no se puede leer: {error}") from None

    async def _con_hablante(
        self, dialogo: Dialogo, capturador: CapturadorRegion | None, motor: MotorOCR
    ) -> Dialogo:
        if capturador is None:
            return dialogo
        nombre = await leer_nombre(capturador.capturar(), motor, self._config.preprocesado)
        return replace(dialogo, hablante=nombre)

    async def leer_opciones(self) -> tuple[str, ...]:
        """Modo manual: una sola lectura de la zona de opciones (vacío si no hay)."""
        config = self._config
        capturador = self._abrir_zona(config, "zona_opciones")
        if capturador is None:
            return ()
        try:
            motor = self._motor_para(config)
            resultado = await leer_imagen_capturada(capturador.capturar(), motor, config.preprocesado)
        finally:
            capturador.cerrar()
        if es_ruido(normalizar(resultado.lineas), config.bucle.min_caracteres):
            return ()
        return separar_opciones(resultado.lineas)

    async def leer_una_vez(self) -> Dialogo | None:
        """Lo que haya ahora en la región (ver _rafaga), con quien lo dice."""
        config = self._config
        capturador = self._abrir_zona(config, "zona_nombre")
        try:
            dialogo = await self._rafaga()
            if dialogo is None or capturador is None:
                return dialogo
            return await self._con_hablante(
                dialogo, capturador, self._motor_para(config)
            )
        finally:
            if capturador is not None:
                capturador.cerrar()

    async def _rafaga(self) -> Dialogo | None:
        """Ráfaga del modo manual: captura hasta que el texto se queda quieto
        tiempo_estable_ms y lo devuelve (None si no hay texto). Abre su propio
        capturador y lo cierra al terminar.

        El estabilizador empieza sin memoria: el pedido siempre emite, aunque sea el
        mismo texto que el anterior. Si el texto no se aquieta en tope_rafaga_s, se
        devuelve la última lectura. No toca la captura continua: aplicar() durante una
        ráfaga solo guarda la configuración para la próxima.
        """
        config = self._config
        motor = self._motor_para(config)
        capturador = self._crear_capturador(config.captura)
        try:
            bucle = BucleCaptura(capturador, motor, config.preprocesado, config.bucle, self._reloj)
            estable_s = config.bucle.tiempo_estable_ms / 1000
            minimo = config.bucle.min_caracteres
            inicio = self._reloj()
            texto, desde = None, inicio
            async with aclosing(bucle.ejecutar()) as ciclos:
                async for resultado in ciclos:
                    if resultado.dialogo is not None:
                        return resultado.dialogo
                    ahora = self._reloj()
                    if resultado.texto != texto:
                        texto, desde = resultado.texto, ahora
                    elif ahora - desde >= estable_s and es_ruido(texto, minimo):
                        return None  # quieto y sin texto (o solo ruido)
                    if ahora - inicio >= self._tope_rafaga_s:
                        if not es_ruido(texto, minimo):
                            return Dialogo(texto, (texto,), amplia_anterior=False, instante=ahora)
                        return None
        finally:
            capturador.cerrar()
        return None  # no se llega: ejecutar() no termina nunca

    def aplicar(self, config: Configuracion) -> None:
        """Aplica [captura], las zonas, [preprocesado], [bucle] y [ocr] sin cortar la captura.

        Si no se puede (región fuera del monitor, idioma de OCR no instalado,
        región × escala más grande de lo que acepta el OCR), lanza ErrorCaptura u
        ErrorOCR y no cambia nada.
        """
        # Sin esto, el primer ciclo con la imagen grande detendría la captura.
        escala = config.preprocesado.escala if config.ocr.motor == "windows" else 1.0
        for region in (config.captura, *(z for z in [config.zona_opciones] if z.activa)):
            validar_tamano(round(region.ancho * escala), round(region.alto * escala))
        if self._bucle is None or self._capturador is None:
            self._config = config  # eventos() todavía no empezó: la usará al empezar
            return

        cambios = secciones_cambiadas(self._config, config)
        # Primero se crean las piezas nuevas; si alguna falla, no se toca nada.
        capturador = self._crear_capturador(config.captura) if "captura" in cambios else None
        zonas: dict[str, CapturadorRegion] | None = None
        try:
            if cambios & {"captura", *NOMBRES_DE_ZONA}:
                zonas = self._abrir_zonas(config)
            motor = self._crear_motor_ocr(config.ocr) if "ocr" in cambios else None
        except Exception:
            if capturador is not None:
                capturador.cerrar()
            _cerrar(zonas or {})
            raise

        self._config = config
        if capturador is not None:
            self._bucle.cambiar_capturador(capturador)
            self._capturador.cerrar()
            self._capturador = capturador
        if motor is not None:
            self._motor, self._config_motor = motor, config.ocr
            self._bucle.cambiar_motor(motor)
            if self._bucle_opciones is not None:
                self._bucle_opciones.cambiar_motor(motor)
        if zonas is not None:
            anteriores, self._zonas = self._zonas, zonas
            self._preparar_opciones()
            _cerrar(anteriores)
        if cambios & {"preprocesado", "bucle"}:
            self._bucle.reconfigurar(config.preprocesado, config.bucle)
            if self._bucle_opciones is not None:
                self._bucle_opciones.reconfigurar(config.preprocesado, config.bucle)


def _cerrar(zonas: dict[str, CapturadorRegion]) -> None:
    for capturador in zonas.values():
        capturador.cerrar()
