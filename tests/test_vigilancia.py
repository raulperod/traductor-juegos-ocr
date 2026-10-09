from pathlib import Path

import pytest

from tests.ayudantes import CONFIG_VALIDA, escribir_config
from traductor.configuracion import Configuracion, ErrorConfiguracion, hash_configuracion
from traductor.vigilancia import VigilanteConfiguracion


@pytest.fixture
def ruta(tmp_path):
    return escribir_config(tmp_path, CONFIG_VALIDA)


def test_primera_revision_devuelve_la_configuracion(ruta):
    vigilante = VigilanteConfiguracion(ruta)
    assert isinstance(vigilante.revisar(), Configuracion)
    assert vigilante.hash_actual == hash_configuracion(ruta.read_bytes())


def test_sin_cambios_devuelve_none(ruta):
    vigilante = VigilanteConfiguracion(ruta)
    vigilante.revisar()
    assert vigilante.revisar() is None


def test_reescritura_identica_no_cuenta_como_cambio(ruta):
    vigilante = VigilanteConfiguracion(ruta)
    vigilante.revisar()
    ruta.write_bytes(ruta.read_bytes())
    assert vigilante.revisar() is None


def test_cambio_devuelve_configuracion_nueva(ruta):
    vigilante = VigilanteConfiguracion(ruta)
    vigilante.revisar()
    escribir_config(ruta.parent, CONFIG_VALIDA.replace("tamano_letra = 34", "tamano_letra = 40"))
    nueva = vigilante.revisar()
    assert isinstance(nueva, Configuracion)
    assert nueva.overlay.tamano_letra == 40


def test_archivo_invalido_devuelve_error_una_sola_vez(ruta):
    vigilante = VigilanteConfiguracion(ruta)
    vigilante.revisar()
    escribir_config(ruta.parent, CONFIG_VALIDA.replace("intervalo_ms = 200", "intervalo_ms = 10"))
    error = vigilante.revisar()
    assert isinstance(error, ErrorConfiguracion)
    assert "intervalo_ms" in str(error)
    assert vigilante.hash_actual == hash_configuracion(ruta.read_bytes())
    assert vigilante.revisar() is None


def test_archivo_inexistente_es_error_y_luego_se_recupera(ruta):
    vigilante = VigilanteConfiguracion(ruta)
    vigilante.revisar()
    contenido = ruta.read_bytes()
    ruta.unlink()
    error = vigilante.revisar()
    assert isinstance(error, ErrorConfiguracion)
    assert "No se encontró" in str(error)
    assert vigilante.revisar() is None
    ruta.write_bytes(contenido)
    assert isinstance(vigilante.revisar(), Configuracion)


def test_archivo_inexistente_desde_el_principio_es_error(tmp_path):
    vigilante = VigilanteConfiguracion(tmp_path / "config.toml")
    assert isinstance(vigilante.revisar(), ErrorConfiguracion)


def test_archivo_bloqueado_es_error_y_luego_se_recupera(ruta, monkeypatch):
    vigilante = VigilanteConfiguracion(ruta)
    vigilante.revisar()
    escribir_config(ruta.parent, CONFIG_VALIDA.replace("tamano_letra = 34", "tamano_letra = 40"))
    leer_original = Path.read_bytes
    llamadas = []

    def leer_bloqueado_una_vez(self):
        llamadas.append(self)
        if len(llamadas) == 1:
            raise PermissionError("archivo en uso")
        return leer_original(self)

    monkeypatch.setattr(Path, "read_bytes", leer_bloqueado_una_vez)
    error = vigilante.revisar()
    assert isinstance(error, ErrorConfiguracion)
    assert "archivo en uso" in str(error)
    nueva = vigilante.revisar()
    assert isinstance(nueva, Configuracion)
    assert nueva.overlay.tamano_letra == 40


def test_bloqueo_breve_sin_cambios_devuelve_la_configuracion_al_recuperarse(ruta, monkeypatch):
    # Tras el error hay que avisar que se recuperó, aunque el contenido sea el mismo:
    # si no, el error queda publicado hasta la próxima edición.
    vigilante = VigilanteConfiguracion(ruta)
    vigilante.revisar()
    leer_original = Path.read_bytes
    llamadas = []

    def leer_bloqueado_una_vez(self):
        llamadas.append(self)
        if len(llamadas) == 1:
            raise PermissionError("archivo en uso")
        return leer_original(self)

    monkeypatch.setattr(Path, "read_bytes", leer_bloqueado_una_vez)
    assert isinstance(vigilante.revisar(), ErrorConfiguracion)
    assert isinstance(vigilante.revisar(), Configuracion)
    assert vigilante.hash_actual == hash_configuracion(ruta.read_bytes())
    assert vigilante.revisar() is None


def test_texto_actual_es_el_ultimo_texto_leido(ruta, monkeypatch):
    vigilante = VigilanteConfiguracion(ruta)
    assert vigilante.texto_actual is None
    vigilante.revisar()
    assert vigilante.texto_actual == ruta.read_bytes().decode("utf-8")
    escribir_config(ruta.parent, CONFIG_VALIDA.replace("intervalo_ms = 200", "intervalo_ms = 1"))  # inválido
    assert isinstance(vigilante.revisar(), ErrorConfiguracion)
    assert vigilante.texto_actual == ruta.read_bytes().decode("utf-8")

    def leer_bloqueado(self):
        raise PermissionError("archivo en uso")

    monkeypatch.setattr(Path, "read_bytes", leer_bloqueado)
    vigilante.revisar()
    assert vigilante.texto_actual is None
