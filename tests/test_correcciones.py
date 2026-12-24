"""Correcciones del usuario guardadas junto a la caché."""

import pytest

from traductor.traduccion.base import ErrorTraduccion
from traductor.traduccion.correcciones import Correcciones


@pytest.fixture
def ruta(tmp_path):
    return tmp_path / "cache" / "traducciones.sqlite"


def test_buscar_sin_archivo_no_lo_crea(ruta):
    assert Correcciones(ruta).buscar("Hello") is None
    assert not ruta.parent.exists()


def test_guardar_buscar_y_reemplazar(ruta):
    correcciones = Correcciones(ruta)
    correcciones.guardar("Hold on.", "Agárrate.")
    correcciones.guardar("Hold on.", "Espera.")
    assert Correcciones(ruta).buscar("Hold on.") == "Espera."
    assert correcciones.buscar("Hold on!") is None


def test_borrar(ruta):
    correcciones = Correcciones(ruta)
    correcciones.borrar("Hello")  # sin archivo: nada que borrar
    correcciones.guardar("Hello", "Hola")
    correcciones.borrar("Hello")
    assert correcciones.buscar("Hello") is None


def test_convive_con_la_cache(ruta):
    from traductor.traduccion.cache import TraductorConCache

    class Motor:
        nombre = "falso"

    cache = TraductorConCache(Motor(), ruta)
    Correcciones(ruta).guardar("Hello", "Hola")
    assert cache.buscar("Hello") is None
    assert Correcciones(ruta).buscar("Hello") == "Hola"


def test_archivo_danado_no_impide_traducir_pero_avisa_al_guardar(ruta):
    ruta.parent.mkdir(parents=True)
    ruta.write_bytes(b"esto no es una base de datos SQLite" * 100)
    correcciones = Correcciones(ruta)
    assert correcciones.buscar("Hello") is None
    with pytest.raises(ErrorTraduccion, match="No se pudo guardar"):
        correcciones.guardar("Hello", "Hola")
