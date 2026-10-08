import asyncio
import threading

import pytest

from traductor.traduccion.base import ErrorTraduccion
from traductor.traduccion.cache import TraductorConCache


class TraductorFalso:
    def __init__(self, nombre: str = "falso"):
        self.nombre = nombre
        self.llamadas: list[str] = []

    async def traducir(self, texto, contexto=()):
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
        async def traducir(self, texto, contexto=()):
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
