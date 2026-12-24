import asyncio
import threading

import pytest

from traductor.traduccion.base import ErrorTraduccion
from traductor.traduccion.cache import TraductorConCache


class TraductorFalso:
    def __init__(self, nombre: str = "falso"):
        self.nombre = nombre
        self.llamadas: list[str] = []

    async def traducir(self, texto, contexto=(), hablante=""):
        self.llamadas.append(texto)
        return f"{self.nombre}:{texto}"


def traducir(traductor, texto: str) -> str:
    return asyncio.run(traductor.traducir(texto))


@pytest.fixture
def ruta(tmp_path):
    return tmp_path / "cache" / "traducciones.sqlite"


def test_traduce_y_guarda(ruta):
    interno = TraductorFalso()
    cache = TraductorConCache(interno, ruta)
    assert cache.buscar("Hello") is None
    assert traducir(cache, "Hello") == "falso:Hello"
    assert cache.buscar("Hello") == "falso:Hello"
    assert cache.nombre == "falso"


def test_segunda_vez_no_llama_al_motor(ruta):
    interno = TraductorFalso()
    cache = TraductorConCache(interno, ruta)
    traducir(cache, "Hello")
    traducir(cache, "Hello")
    traducir(cache, "Goodbye")
    assert interno.llamadas == ["Hello", "Goodbye"]


def test_persiste_entre_sesiones(ruta):
    primera = TraductorConCache(TraductorFalso(), ruta)
    traducir(primera, "Hello")
    primera.cerrar()

    interno = TraductorFalso()
    segunda = TraductorConCache(interno, ruta)
    assert traducir(segunda, "Hello") == "falso:Hello"
    assert interno.llamadas == []


def test_motores_distintos_no_se_mezclan(ruta):
    traducir(TraductorConCache(TraductorFalso("argos"), ruta), "Hello")
    otro = TraductorFalso("ollama")
    assert traducir(TraductorConCache(otro, ruta), "Hello") == "ollama:Hello"
    assert otro.llamadas == ["Hello"]


def test_no_guarda_traducciones_vacias(ruta):
    class TraductorVacio(TraductorFalso):
        async def traducir(self, texto, contexto=(), hablante=""):
            self.llamadas.append(texto)
            return ""

    cache = TraductorConCache(TraductorVacio(), ruta)
    traducir(cache, "Hello")
    assert cache.buscar("Hello") is None


def test_cache_creada_en_un_hilo_se_usa_en_otro(ruta):
    # El servidor arma el traductor nuevo en otro hilo y lo usa desde el bucle de eventos.
    creada = []
    hilo = threading.Thread(target=lambda: creada.append(TraductorConCache(TraductorFalso(), ruta)))
    hilo.start()
    hilo.join()
    assert traducir(creada[0], "Hello") == "falso:Hello"
    assert creada[0].buscar("Hello") == "falso:Hello"


def test_archivo_danado(ruta):
    ruta.parent.mkdir(parents=True)
    ruta.write_bytes(b"esto no es una base de datos SQLite" * 100)
    with pytest.raises(ErrorTraduccion, match="bórralo"):
        TraductorConCache(TraductorFalso(), ruta)


def test_traducir_de_nuevo_ignora_lo_guardado_y_lo_reemplaza(ruta):
    class TraductorVariable(TraductorFalso):
        async def traducir_de_nuevo(self, texto, contexto=(), hablante=""):
            return "otra versión"

    cache = TraductorConCache(TraductorVariable(), ruta)
    traducir(cache, "Hello")
    assert asyncio.run(cache.traducir_de_nuevo("Hello")) == "otra versión"
    assert cache.buscar("Hello") == "otra versión"


def test_un_motor_sin_variaciones_traduce_de_nuevo_como_siempre(ruta):
    interno = TraductorFalso()
    cache = TraductorConCache(interno, ruta)
    traducir(cache, "Hello")
    assert asyncio.run(cache.traducir_de_nuevo("Hello")) == "falso:Hello"
    assert interno.llamadas == ["Hello", "Hello"]


def test_la_clave_de_cache_del_motor_separa_lo_guardado(ruta):
    traducir(TraductorConCache(TraductorFalso(), ruta), "Hello")
    otro = TraductorFalso()
    otro.clave_cache = lambda texto, hablante: "falso|español de México"
    cache = TraductorConCache(otro, ruta)
    assert cache.buscar("Hello") is None
    traducir(cache, "Hello")
    assert cache.buscar("Hello") == "falso:Hello"
    assert cache.nombre == "falso"
