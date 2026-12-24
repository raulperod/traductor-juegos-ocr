"""Pruebas de la captura reconfigurable con capturador y OCR falsos."""

import asyncio
import itertools
import time
from dataclasses import replace

import numpy as np
import pytest

from tests.ayudantes import CONFIG_VALIDA
from traductor.captura import ErrorCaptura
from traductor.configuracion import cargar_configuracion_desde_texto
from traductor.en_vivo import (
    CapturaEnVivo,
    lineas_de_contexto,
    modelo_ollama_a_liberar,
    secciones_cambiadas,
)
from traductor.estabilizador import Dialogo, Opciones
from traductor.ocr import ErrorOCR, MotorOCR, ResultadoOCR


class CapturadorFalso:
    def __init__(self, region):
        self.region = region
        self.cerrado = False

    def capturar(self) -> np.ndarray:
        return np.full((40, 200, 3), 80, np.uint8)

    def cerrar(self) -> None:
        self.cerrado = True


class FabricaCapturadores:
    def __init__(self, fallar_desde: int | None = None):
        self.creados: list[CapturadorFalso] = []
        self._fallar_desde = fallar_desde

    def __call__(self, region):
        if self._fallar_desde is not None and len(self.creados) + 1 >= self._fallar_desde:
            raise ErrorCaptura("La región se sale del monitor")
        capturador = CapturadorFalso(region)
        self.creados.append(capturador)
        return capturador


class MotorFijo(MotorOCR):
    def __init__(self, idioma: str):
        self.idioma = idioma

    async def reconocer(self, imagen) -> ResultadoOCR:
        return ResultadoOCR(lineas=("Hello there",))


class FabricaMotores:
    def __init__(self):
        self.idiomas: list[str] = []

    def __call__(self, config_ocr) -> MotorFijo:
        self.idiomas.append(config_ocr.idioma)
        return MotorFijo(config_ocr.idioma)


@pytest.fixture
def config(tmp_path):
    base = cargar_configuracion_desde_texto(CONFIG_VALIDA, tmp_path)
    # Bucle rápido para que las pruebas no esperen.
    return replace(base, bucle=replace(base.bucle, intervalo_ms=50, tiempo_estable_ms=100))


def con_cambios(config, **secciones):
    return replace(
        config, **{nombre: replace(getattr(config, nombre), **campos) for nombre, campos in secciones.items()}
    )


def correr(corrutina):
    return asyncio.run(asyncio.wait_for(corrutina, timeout=5))


def test_secciones_cambiadas(config):
    nueva = con_cambios(config, overlay={"tamano_letra": 40}, bucle={"intervalo_ms": 500})
    assert secciones_cambiadas(config, nueva) == {"overlay", "bucle"}
    assert secciones_cambiadas(config, config) == set()


def test_eventos_emite_dialogos_del_bucle(config):
    capturadores, motores = FabricaCapturadores(), FabricaMotores()
    captura = CapturaEnVivo(config, capturadores, motores)

    async def primer_evento():
        eventos = captura.eventos()
        evento = await anext(eventos)
        await eventos.aclose()
        return evento

    evento = correr(primer_evento())
    assert isinstance(evento, Dialogo)
    assert evento.texto == "Hello there"
    assert motores.idiomas == ["en-US"]
    assert capturadores.creados[0].cerrado  # se cierra al terminar


def test_aplicar_antes_de_empezar_solo_guarda(config):
    capturadores = FabricaCapturadores()
    captura = CapturaEnVivo(config, capturadores, FabricaMotores())
    nueva = con_cambios(config, captura={"izquierda": 50})
    captura.aplicar(nueva)
    assert capturadores.creados == []
    assert captura.config == nueva

    async def primer_evento():
        eventos = captura.eventos()
        await anext(eventos)
        await eventos.aclose()

    correr(primer_evento())
    assert capturadores.creados[0].region == nueva.captura


async def con_bucle_en_marcha(captura, accion):
    """Arranca los eventos, ejecuta accion() con el bucle vivo y devuelve el siguiente ciclo."""
    eventos = captura.eventos()
    tarea = asyncio.ensure_future(anext(eventos))
    await asyncio.sleep(0.2)  # el primer diálogo ya se emitió; el bucle sigue
    try:
        accion()
    finally:
        tarea.cancel()
        await eventos.aclose()


def test_aplicar_captura_crea_capturador_nuevo_y_cierra_el_anterior(config):
    capturadores = FabricaCapturadores()
    captura = CapturaEnVivo(config, capturadores, FabricaMotores())
    nueva = con_cambios(config, captura={"izquierda": 50})
    correr(con_bucle_en_marcha(captura, lambda: captura.aplicar(nueva)))
    primero, segundo = capturadores.creados
    assert primero.cerrado
    assert segundo.region == nueva.captura
    assert captura.config == nueva


def test_aplicar_region_invalida_no_cambia_nada(config):
    capturadores = FabricaCapturadores(fallar_desde=2)
    captura = CapturaEnVivo(config, capturadores, FabricaMotores())
    nueva = con_cambios(config, captura={"izquierda": 50}, bucle={"min_caracteres": 5})

    def aplicar_y_verificar():
        with pytest.raises(ErrorCaptura):
            captura.aplicar(nueva)
        assert not capturadores.creados[0].cerrado
        assert captura.config == config

    correr(con_bucle_en_marcha(captura, aplicar_y_verificar))


def test_aplicar_preprocesado_no_crea_capturador(config):
    capturadores = FabricaCapturadores()
    captura = CapturaEnVivo(config, capturadores, FabricaMotores())
    nueva = con_cambios(config, preprocesado={"invertir": True})
    correr(con_bucle_en_marcha(captura, lambda: captura.aplicar(nueva)))
    assert len(capturadores.creados) == 1
    assert captura.config == nueva


def test_aplicar_ocr_crea_motor_nuevo(config):
    motores = FabricaMotores()
    captura = CapturaEnVivo(config, FabricaCapturadores(), motores)
    nueva = con_cambios(config, ocr={"idioma": "es-MX"})
    correr(con_bucle_en_marcha(captura, lambda: captura.aplicar(nueva)))
    assert motores.idiomas == ["en-US", "es-MX"]


def test_lineas_de_contexto_solo_con_ollama(config):
    assert lineas_de_contexto(config) == 0  # CONFIG_VALIDA usa argos
    con_ollama = con_cambios(config, traduccion={"motor": "ollama"}, ollama={"contexto": 4})
    assert lineas_de_contexto(con_ollama) == 4


def test_aplicar_escala_que_excede_el_ocr_no_cambia_nada(config):
    # 3840 × 2.75 = 10 560 px: más de lo que acepta el OCR de Windows (10 000 por lado).
    # Aplicarla detendría la captura en el primer ciclo; se rechaza antes.
    grande = con_cambios(config, captura={"ancho": 3840, "alto": 520}, preprocesado={"escala": 1.0})
    capturadores = FabricaCapturadores()
    captura = CapturaEnVivo(grande, capturadores, FabricaMotores())
    nueva = con_cambios(grande, preprocesado={"escala": 2.75})

    def aplicar_y_verificar():
        with pytest.raises(ErrorOCR, match="10560"):
            captura.aplicar(nueva)
        assert captura.config == grande

    correr(con_bucle_en_marcha(captura, aplicar_y_verificar))
    with pytest.raises(ErrorOCR):
        CapturaEnVivo(grande, capturadores, FabricaMotores()).aplicar(nueva)  # también antes de empezar


# ---- Ráfaga del modo manual ----


class MotorVacio(MotorOCR):
    async def reconocer(self, imagen) -> ResultadoOCR:
        return ResultadoOCR(lineas=())


class MotorCambiante(MotorOCR):
    """Cada lectura da un texto distinto: nunca se queda quieto."""

    def __init__(self):
        self.llamadas = 0

    async def reconocer(self, imagen) -> ResultadoOCR:
        self.llamadas += 1
        return ResultadoOCR(lineas=(f"Line number {self.llamadas}",))


class CapturadorCambiante(CapturadorFalso):
    """Cada captura es un gris 10 más claro: el detector de cambios pide OCR en cada ciclo."""

    def __init__(self, region):
        super().__init__(region)
        self._gris = 0

    def capturar(self) -> np.ndarray:
        self._gris = (self._gris + 10) % 250
        return np.full((40, 200, 3), self._gris, np.uint8)


def test_leer_una_vez_devuelve_el_dialogo_y_cierra_el_capturador(config):
    capturadores, motores = FabricaCapturadores(), FabricaMotores()
    dialogo = correr(CapturaEnVivo(config, capturadores, motores).leer_una_vez())
    assert dialogo.texto == "Hello there" and dialogo.amplia_anterior is False
    assert motores.idiomas == ["en-US"]
    assert len(capturadores.creados) == 1 and capturadores.creados[0].cerrado


def test_leer_una_vez_repite_el_mismo_texto(config):
    captura = CapturaEnVivo(config, FabricaCapturadores(), FabricaMotores())
    assert correr(captura.leer_una_vez()).texto == "Hello there"
    assert correr(captura.leer_una_vez()).texto == "Hello there"  # sin memoria entre pedidos


def test_leer_una_vez_sin_texto_devuelve_none_sin_esperar_al_tope(config):
    captura = CapturaEnVivo(config, FabricaCapturadores(), lambda idioma: MotorVacio())
    inicio = time.monotonic()
    assert correr(captura.leer_una_vez()) is None
    assert time.monotonic() - inicio < 1.0


def test_leer_una_vez_con_texto_que_no_se_aquieta_entrega_la_ultima_lectura(config):
    motor = MotorCambiante()
    captura = CapturaEnVivo(config, CapturadorCambiante, lambda idioma: motor, tope_rafaga_s=0.3)
    dialogo = correr(captura.leer_una_vez())
    assert dialogo.texto == f"Line number {motor.llamadas}"


def test_leer_una_vez_usa_la_configuracion_aplicada(config):
    capturadores = FabricaCapturadores()
    captura = CapturaEnVivo(config, capturadores, FabricaMotores())
    nueva = con_cambios(config, captura={"izquierda": 50})
    captura.aplicar(nueva)
    correr(captura.leer_una_vez())
    assert capturadores.creados[0].region == nueva.captura


def test_leer_una_vez_propaga_el_error_de_la_region(config):
    captura = CapturaEnVivo(config, FabricaCapturadores(fallar_desde=1), FabricaMotores())
    with pytest.raises(ErrorCaptura):
        correr(captura.leer_una_vez())


def test_el_tope_de_la_rafaga_usa_el_reloj_inyectado(config):
    instantes = itertools.count(0.0, 1.0)  # cada consulta avanza 1 s
    motor = MotorCambiante()
    captura = CapturaEnVivo(
        config, CapturadorCambiante, lambda idioma: motor, reloj=lambda: next(instantes)
    )
    inicio = time.monotonic()
    dialogo = correr(captura.leer_una_vez())  # tope por defecto: 5 s del reloj inyectado
    assert dialogo.texto == f"Line number {motor.llamadas}"
    assert time.monotonic() - inicio < 2.0


# ---- Modelo de Ollama que queda sin uso ----


def test_modelo_ollama_a_liberar(config):
    con_ollama = con_cambios(config, traduccion={"motor": "ollama"})
    # Se deja de usar Ollama, o se cambia de modelo o de servidor: se libera el anterior.
    assert modelo_ollama_a_liberar(con_ollama, config) == con_ollama.ollama
    assert modelo_ollama_a_liberar(con_ollama, con_cambios(con_ollama, ollama={"modelo": "otro:1b"})) == con_ollama.ollama
    assert modelo_ollama_a_liberar(con_ollama, con_cambios(con_ollama, ollama={"url": "http://otra:11434"})) == con_ollama.ollama
    # Sigue en uso (otros ajustes) o no se usaba: nada que liberar.
    assert modelo_ollama_a_liberar(con_ollama, con_cambios(con_ollama, ollama={"temperatura": 0.7})) is None
    assert modelo_ollama_a_liberar(config, con_ollama) is None
    assert modelo_ollama_a_liberar(config, con_cambios(config, ollama={"modelo": "otro:1b"})) is None


# ---- Zonas del nombre y de las opciones ----

ZONA = {"activa": True, "ancho": 200, "alto": 40}


class MotorPorRegion(MotorOCR):
    """Lee el texto que la prueba puso para la última región capturada."""

    def __init__(self, textos, ultima):
        self.textos = textos
        self.ultima = ultima

    async def reconocer(self, imagen):
        return ResultadoOCR(tuple(self.textos[self.ultima[-1]]))


def captura_con_zonas(config, textos, **zonas):
    """La región de diálogo es la 1; la del nombre, la 2, y la de las opciones, la 3."""
    creados, ultima = [], []

    class Capturador(CapturadorFalso):
        def capturar(self):
            ultima.append(self.region.izquierda // 100)
            return super().capturar()

    def crear(region):
        creados.append(Capturador(region))
        return creados[-1]

    base = con_cambios(config, captura={"izquierda": 100}, **zonas)
    return CapturaEnVivo(base, crear, lambda _idioma: MotorPorRegion(textos, ultima)), creados


async def juntar(captura, cantidad):
    eventos, juntados = captura.eventos(), []
    async for evento in eventos:
        juntados.append(evento)
        if len(juntados) == cantidad:
            break
    await eventos.aclose()
    return juntados


def test_el_dialogo_lleva_quien_habla_y_las_opciones_van_aparte(config):
    textos = {1: ["Hello there"], 2: ["Triss:"], 3: ["Yes.", "No."]}
    captura, creados = captura_con_zonas(
        config, textos, zona_nombre={**ZONA, "izquierda": 200}, zona_opciones={**ZONA, "izquierda": 300}
    )
    dialogo, opciones = correr(juntar(captura, 2))
    assert (dialogo.texto, dialogo.hablante) == ("Hello there", "Triss")
    assert opciones == Opciones(("Yes.", "No."))
    assert len(creados) == 3 and all(capturador.cerrado for capturador in creados)


def test_en_manual_se_leen_con_el_pedido(config):
    textos = {1: ["Hello there"], 2: ["Triss"], 3: ["Yes.", "No."]}
    captura, creados = captura_con_zonas(
        config, textos, zona_nombre={**ZONA, "izquierda": 200}, zona_opciones={**ZONA, "izquierda": 300}
    )
    assert correr(captura.leer_una_vez()).hablante == "Triss"
    assert correr(captura.leer_opciones()) == ("Yes.", "No.")
    assert all(capturador.cerrado for capturador in creados)
    apagadas, _ = captura_con_zonas(config, textos)
    assert correr(apagadas.leer_opciones()) == ()


def test_encender_y_apagar_la_zona_de_opciones_en_vivo(config):
    textos = {1: ["Hello there"], 3: ["Yes.", "No."]}
    captura, creados = captura_con_zonas(config, textos)

    async def probar():
        eventos = captura.eventos()
        await anext(eventos)
        apagada = captura.config
        captura.aplicar(con_cambios(apagada, zona_opciones={**ZONA, "izquierda": 300}))
        assert await anext(eventos) == Opciones(("Yes.", "No."))
        captura.aplicar(apagada)
        assert await anext(eventos) == Opciones(())
        await eventos.aclose()

    correr(probar())
    assert all(capturador.cerrado for capturador in creados)


def test_una_zona_fuera_del_monitor_no_cambia_nada(config):
    def crear(region):
        if region.izquierda == 900:
            raise ErrorCaptura("se sale")
        return CapturadorFalso(region)

    captura = CapturaEnVivo(config, crear, FabricaMotores())

    async def probar():
        eventos = captura.eventos()
        await anext(eventos)
        with pytest.raises(ErrorCaptura, match="zona del nombre"):
            captura.aplicar(con_cambios(config, zona_nombre={**ZONA, "izquierda": 900}))
        assert captura.config == config
        await eventos.aclose()

    correr(probar())


def test_avisa_que_falta_rapidocr_desde_antes_de_leer(config, monkeypatch):
    monkeypatch.setattr("traductor.en_vivo.instalado", lambda: False)
    captura = CapturaEnVivo(config, FabricaCapturadores(), FabricaMotores())
    assert captura.aviso_ocr is None
    captura.aplicar(con_cambios(config, ocr={"motor": "rapidocr"}))
    assert "instalar_rapidocr.py" in captura.aviso_ocr


def test_el_motor_se_reutiliza_mientras_no_cambie_su_configuracion(config):
    motores = FabricaMotores()
    captura = CapturaEnVivo(config, FabricaCapturadores(), motores)
    correr(captura.leer_una_vez())
    correr(captura.leer_una_vez())
    assert len(motores.idiomas) == 1
    captura.aplicar(con_cambios(config, ocr={"motor": "rapidocr"}))
    correr(captura.leer_una_vez())
    assert len(motores.idiomas) == 2
