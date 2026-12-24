import asyncio

import pytest

from traductor.traduccion.base import ErrorTraduccion, LineaContexto
from traductor.traduccion.respaldo import TraductorConRespaldo, nombre_legible


class TraductorFalso:
    def __init__(self, nombre: str):
        self.nombre = nombre
        self.funciona = True
        self.llamadas: list[tuple[str, tuple]] = []

    async def traducir(self, texto, contexto=(), hablante=""):
        self.llamadas.append((texto, tuple(contexto)))
        if not self.funciona:
            raise ErrorTraduccion(f"{self.nombre} no responde")
        return f"{self.nombre}:{texto}"


class RelojFalso:
    def __init__(self):
        self.instante = 100.0

    def __call__(self):
        return self.instante


@pytest.fixture
def motores():
    principal = TraductorFalso("ollama")
    respaldo = TraductorFalso("argos")
    reloj = RelojFalso()
    combinado = TraductorConRespaldo(principal, respaldo, reintento_s=30, reloj=reloj)
    return principal, respaldo, reloj, combinado


def traducir(traductor, texto, contexto=()):
    return asyncio.run(traductor.traducir(texto, contexto))


def test_usa_el_principal_si_funciona(motores):
    principal, respaldo, _, combinado = motores
    contexto = (LineaContexto("Hi.", "Hola."),)
    assert traducir(combinado, "Hello", contexto) == "ollama:Hello"
    assert principal.llamadas == [("Hello", contexto)]
    assert respaldo.llamadas == []
    assert combinado.nombre == "ollama"
    assert combinado.motivo is None


def test_si_el_principal_falla_usa_el_respaldo(motores):
    principal, respaldo, _, combinado = motores
    principal.funciona = False
    contexto = (LineaContexto("Hi.", "Hola."),)
    assert traducir(combinado, "Hello", contexto) == "argos:Hello"
    assert respaldo.llamadas == [("Hello", contexto)]
    assert combinado.nombre == "argos (respaldo: ollama no disponible)"
    assert combinado.motivo == "ollama no responde"


def test_tras_un_fallo_no_reintenta_hasta_que_pasa_el_tiempo(motores):
    principal, _, reloj, combinado = motores
    principal.funciona = False
    traducir(combinado, "uno")
    principal.funciona = True  # ya volvió, pero todavía no toca reintentar
    reloj.instante += 29
    assert traducir(combinado, "dos") == "argos:dos"
    assert [texto for texto, _ in principal.llamadas] == ["uno"]

    reloj.instante += 1
    assert traducir(combinado, "tres") == "ollama:tres"
    assert combinado.nombre == "ollama"
    assert combinado.motivo is None


def test_si_sigue_fallando_vuelve_a_esperar(motores):
    principal, _, reloj, combinado = motores
    principal.funciona = False
    traducir(combinado, "uno")
    reloj.instante += 30
    traducir(combinado, "dos")  # reintenta y falla otra vez
    reloj.instante += 10
    traducir(combinado, "tres")
    assert [texto for texto, _ in principal.llamadas] == ["uno", "dos"]


def test_si_tambien_falla_el_respaldo_se_propaga_el_error(motores):
    principal, respaldo, _, combinado = motores
    principal.funciona = False
    respaldo.funciona = False
    with pytest.raises(ErrorTraduccion, match="argos no responde"):
        traducir(combinado, "Hello")


@pytest.mark.parametrize(
    ("nombre", "legible"),
    [
        ("ollama/hy-mt2:1.8b", "Ollama (hy-mt2:1.8b)"),
        ("ollama", "Ollama"),
        ("argos", "Argos"),
        ("argos (respaldo: ollama/hy-mt2:1.8b no disponible)", "Argos (respaldo)"),
        ("otro", "otro"),
    ],
)
def test_nombre_legible_del_motor(nombre, legible):
    assert nombre_legible(nombre) == legible


def test_el_nombre_del_respaldo_se_reconoce(motores):
    principal, _, _, combinado = motores
    principal.funciona = False
    traducir(combinado, "Hello")
    assert nombre_legible(combinado.nombre) == "Argos (respaldo)"


def test_traducir_de_nuevo_pasa_por_el_principal_y_cae_al_respaldo(motores):
    principal, _, reloj, combinado = motores

    async def de_nuevo(texto, contexto=(), hablante=""):
        if not principal.funciona:
            raise ErrorTraduccion("no responde")
        return "otra versión"

    principal.traducir_de_nuevo = de_nuevo
    assert asyncio.run(combinado.traducir_de_nuevo("Hello")) == "otra versión"
    principal.funciona = False
    assert asyncio.run(combinado.traducir_de_nuevo("Hello")) == "argos:Hello"
    assert combinado.motivo == "no responde"
