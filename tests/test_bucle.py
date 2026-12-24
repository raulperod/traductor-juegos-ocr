"""Pruebas del bucle con capturador, OCR y reloj falsos."""

import asyncio
from dataclasses import replace

import numpy as np

from traductor.bucle import BucleCaptura
from traductor.configuracion import ConfigBucle, ConfigPreprocesado
from traductor.ocr import MotorOCR, ResultadoOCR

PREPROCESADO_NEUTRO = ConfigPreprocesado(
    escala=1.0,
    escala_grises=False,
    contraste=1.0,
    binarizacion="ninguna",
    umbral=128,
    invertir=False,
)
CONFIG_BUCLE = ConfigBucle(
    intervalo_ms=200,
    umbral_cambio=2.0,
    tiempo_estable_ms=500,
    min_caracteres=3,
    similitud_repetida=0.9,
)


def pantalla(valor: int) -> np.ndarray:
    """Captura de color uniforme; el valor identifica qué "texto" contiene."""
    return np.full((50, 400, 3), valor, np.uint8)


class CapturadorFalso:
    def __init__(self, valores: list[int]):
        self._valores = list(valores)

    def capturar(self) -> np.ndarray:
        valor = self._valores.pop(0) if len(self._valores) > 1 else self._valores[0]
        return pantalla(valor)


class MotorFalso(MotorOCR):
    """Devuelve el texto asociado al valor de gris de la imagen."""

    def __init__(self, textos: dict[int, str]):
        self._textos = textos
        self.llamadas = 0

    async def reconocer(self, imagen: np.ndarray) -> ResultadoOCR:
        self.llamadas += 1
        texto = self._textos[int(imagen.mean())]
        return ResultadoOCR(lineas=tuple(texto.split("\n")) if texto else ())


class RelojFalso:
    def __init__(self):
        self.instante = 0.0

    def __call__(self) -> float:
        return self.instante


def ejecutar_ciclos(bucle: BucleCaptura, reloj: RelojFalso, cantidad: int):
    async def correr():
        resultados = []
        for _ in range(cantidad):
            resultados.append(await bucle.ciclo())
            reloj.instante += CONFIG_BUCLE.intervalo_ms / 1000
        return resultados

    return asyncio.run(correr())


def crear_bucle(valores: list[int], textos: dict[int, str]):
    reloj = RelojFalso()
    motor = MotorFalso(textos)
    bucle = BucleCaptura(
        CapturadorFalso(valores), motor, PREPROCESADO_NEUTRO, CONFIG_BUCLE, reloj=reloj
    )
    return bucle, motor, reloj


def test_no_ejecuta_ocr_si_la_imagen_no_cambia():
    bucle, motor, reloj = crear_bucle([10], {10: "Hello there"})
    resultados = ejecutar_ciclos(bucle, reloj, 5)
    assert motor.llamadas == 1
    assert resultados[0].ocr_ms is not None
    assert all(resultado.ocr_ms is None for resultado in resultados[1:])
    assert all(resultado.texto == "Hello there" for resultado in resultados)


def test_dialogo_letra_por_letra_se_emite_una_vez_completo():
    textos = {10: "Welc", 20: "Welcome, trav", 30: "Welcome, traveler!"}
    bucle, motor, reloj = crear_bucle([10, 20, 30, 30, 30, 30, 30, 30, 30, 30], textos)
    resultados = ejecutar_ciclos(bucle, reloj, 10)

    dialogos = [resultado.dialogo for resultado in resultados if resultado.dialogo]
    assert [dialogo.texto for dialogo in dialogos] == ["Welcome, traveler!"]
    assert motor.llamadas == 3
    # Texto completo en el ciclo 2 (t=0.4 s); 500 ms después, en el ciclo 5 (t=1.0 s).
    assert resultados[5].dialogo is not None


def test_cambio_por_debajo_del_umbral_no_ejecuta_ocr():
    bucle, motor, reloj = crear_bucle([10, 11, 12, 11], {10: "Hello there"})
    ejecutar_ciclos(bucle, reloj, 4)
    assert motor.llamadas == 1


def test_cambio_lento_acumulado_vuelve_a_ejecutar_ocr():
    textos = {100: "Hello", 103: "Hello there"}
    bucle, motor, reloj = crear_bucle([100, 101, 102, 103], textos)
    resultados = ejecutar_ciclos(bucle, reloj, 4)
    assert motor.llamadas == 2
    assert resultados[3].texto == "Hello there"


def dialogos_emitidos(resultados) -> list[str]:
    return [resultado.dialogo.texto for resultado in resultados if resultado.dialogo]


def test_reconfigurar_no_reemite_el_dialogo_en_pantalla():
    bucle, _, reloj = crear_bucle([10], {10: "Hello there"})
    antes = ejecutar_ciclos(bucle, reloj, 5)
    bucle.reconfigurar(
        replace(PREPROCESADO_NEUTRO, escala_grises=True), replace(CONFIG_BUCLE, umbral_cambio=50.0)
    )
    despues = ejecutar_ciclos(bucle, reloj, 10)
    assert dialogos_emitidos(antes + despues) == ["Hello there"]


def test_reconfigurar_preprocesado_vuelve_a_ejecutar_el_ocr():
    # Para que el ajuste se note enseguida, sin esperar a que cambie la pantalla.
    bucle, motor, reloj = crear_bucle([10], {10: "Hello there"})
    ejecutar_ciclos(bucle, reloj, 3)
    bucle.reconfigurar(replace(PREPROCESADO_NEUTRO, escala_grises=True), CONFIG_BUCLE)
    assert ejecutar_ciclos(bucle, reloj, 1)[0].ocr_ms is not None
    assert motor.llamadas == 2


def test_reconfigurar_solo_el_bucle_no_vuelve_a_ejecutar_el_ocr():
    bucle, motor, reloj = crear_bucle([10], {10: "Hello there"})
    ejecutar_ciclos(bucle, reloj, 3)
    bucle.reconfigurar(PREPROCESADO_NEUTRO, replace(CONFIG_BUCLE, tiempo_estable_ms=900))
    ejecutar_ciclos(bucle, reloj, 3)
    assert motor.llamadas == 1


def test_reconfigurar_cambia_el_intervalo():
    bucle, _, _ = crear_bucle([10], {10: "Hello there"})
    bucle.reconfigurar(PREPROCESADO_NEUTRO, replace(CONFIG_BUCLE, intervalo_ms=500))
    assert bucle._config.intervalo_ms == 500


def test_cambiar_capturador_usa_el_nuevo_y_reinicia_el_detector():
    bucle, _, reloj = crear_bucle([10], {10: "Hello there", 20: "Hello there"})
    antes = ejecutar_ciclos(bucle, reloj, 5)
    bucle.cambiar_capturador(CapturadorFalso([20]))
    despues = ejecutar_ciclos(bucle, reloj, 5)
    assert despues[0].ocr_ms is not None
    assert despues[0].texto == "Hello there"
    assert dialogos_emitidos(antes + despues) == ["Hello there"]


def test_cambiar_motor_vuelve_a_ejecutar_el_ocr_con_el_nuevo():
    bucle, _, reloj = crear_bucle([10], {10: "Hello there"})
    ejecutar_ciclos(bucle, reloj, 3)
    nuevo = MotorFalso({10: "Hola"})
    bucle.cambiar_motor(nuevo)
    assert ejecutar_ciclos(bucle, reloj, 1)[0].texto == "Hola"
    assert nuevo.llamadas == 1


def test_avisa_cuando_la_caja_se_cierra():
    textos = {10: "Hello there", 20: ""}
    bucle, _, reloj = crear_bucle([10] * 5 + [20] * 5, textos)
    resultados = ejecutar_ciclos(bucle, reloj, 10)
    cierres = [indice for indice, resultado in enumerate(resultados) if resultado.fin_dialogo]
    assert len(cierres) == 1
    assert cierres[0] > 5  # después del diálogo, cuando la región lleva 500 ms vacía


def test_dialogos_consecutivos():
    textos = {10: "Hello there", 20: "", 30: "Goodbye now"}
    valores = [10] * 5 + [20] * 5 + [30] * 5
    bucle, _, reloj = crear_bucle(valores, textos)
    resultados = ejecutar_ciclos(bucle, reloj, 15)
    emitidos = [resultado.dialogo.texto for resultado in resultados if resultado.dialogo]
    assert emitidos == ["Hello there", "Goodbye now"]


def test_un_motor_caro_descansa_con_el_texto_quieto_pero_no_mientras_cambia():
    class Movil:
        n = 0

        def capturar(self):
            self.n = (self.n + 90) % 250
            return np.full((40, 200, 3), self.n, np.uint8)

    class Caro(MotorOCR):
        imagen_cruda, descanso_s = True, 1.0
        texto, lecturas = "Hello there", 0

        async def reconocer(self, _imagen):
            self.lecturas += 1
            return ResultadoOCR((self.texto,))

    ahora, motor = [0.0], Caro()
    bucle = BucleCaptura(Movil(), motor, PREPROCESADO_NEUTRO, CONFIG_BUCLE, reloj=lambda: ahora[0])

    def avanzar(ciclos):
        dialogos = []
        for _ in range(ciclos):
            resultado = asyncio.run(bucle.ciclo())
            dialogos += [resultado.dialogo.texto] if resultado.dialogo else []
            ahora[0] += 0.25
        return dialogos

    assert avanzar(3) == ["Hello there"]
    assert motor.lecturas == 3  # hasta quedar quieto lee en cada ciclo
    assert avanzar(8) == [] and motor.lecturas == 5  # después, una vez por segundo
    motor.texto = "Another line here"
    assert avanzar(6) == ["Another line here"]
