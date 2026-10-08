"""Pruebas del escritor de config.toml del menú (escritura con retardo)."""

import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="solo en Windows")

from tests.ayudantes import CONFIG_VALIDA, escribir_config  # noqa: E402
from tests.conftest import esperar_qt, procesar_eventos  # noqa: E402
from traductor.configuracion import cargar_configuracion, hash_configuracion  # noqa: E402
from traductor.ui.menu.escritor import EscritorConfig  # noqa: E402


@pytest.fixture
def ruta(tmp_path):
    return escribir_config(tmp_path, CONFIG_VALIDA)


@pytest.fixture
def escritor(app, ruta):
    escritor = EscritorConfig(ruta, retardo_ms=200)
    escritor.registro = {"guardando": 0, "guardado": [], "fallo": []}
    escritor.guardando.connect(lambda: escritor.registro.__setitem__("guardando", escritor.registro["guardando"] + 1))
    escritor.guardado.connect(escritor.registro["guardado"].append)
    escritor.fallo.connect(escritor.registro["fallo"].append)
    return escritor


def test_cambios_seguidos_se_escriben_una_vez(escritor, ruta):
    escritor.cambiar("overlay", "tamano_letra", 40)
    escritor.cambiar("overlay", "opacidad_fondo", 0.5)
    escritor.cambiar("overlay", "tamano_letra", 42)  # el último valor gana
    procesar_eventos(100)
    assert escritor.registro["guardado"] == []  # todavía dentro del retardo
    assert escritor.hay_pendientes
    procesar_eventos(400)
    assert len(escritor.registro["guardado"]) == 1
    assert escritor.registro["guardando"] == 1
    config = cargar_configuracion(ruta)
    assert (config.overlay.tamano_letra, config.overlay.opacidad_fondo) == (42, 0.5)
    assert not escritor.hay_pendientes


def test_escribir_ya_no_espera(escritor, ruta):
    escritor.cambiar("bucle", "intervalo_ms", 300)
    escritor.escribir_ya()
    assert cargar_configuracion(ruta).bucle.intervalo_ms == 300
    assert len(escritor.registro["guardado"]) == 1


def test_escribir_ya_sin_cambios_no_hace_nada(escritor):
    escritor.escribir_ya()
    assert escritor.registro == {"guardando": 0, "guardado": [], "fallo": []}


def test_es_propio_reconoce_su_hash(escritor, ruta):
    escritor.cambiar("overlay", "tamano_letra", 40)
    escritor.escribir_ya()
    propio = escritor.registro["guardado"][0]
    assert propio == hash_configuracion(ruta.read_bytes())
    assert escritor.es_propio(propio)
    assert not escritor.es_propio("000000000000")


def test_valor_invalido_emite_fallo_y_no_escribe(escritor, ruta):
    escritor.cambiar("bucle", "intervalo_ms", 10)
    escritor.escribir_ya()
    assert "intervalo_ms" in escritor.registro["fallo"][0]
    assert ruta.read_text(encoding="utf-8") == CONFIG_VALIDA
    assert not escritor.hay_pendientes  # un valor inválido se descarta


def test_tras_un_fallo_los_cambios_validos_siguientes_se_escriben(escritor, ruta):
    escritor.cambiar("bucle", "intervalo_ms", 10)
    escritor.escribir_ya()
    escritor.cambiar("overlay", "tamano_letra", 40)
    esperar_qt(lambda: escritor.registro["guardado"], milisegundos=1000)
    assert cargar_configuracion(ruta).overlay.tamano_letra == 40


def test_archivo_en_uso_conserva_los_cambios_y_reintenta(escritor, ruta, monkeypatch):
    reemplazar_original = Path.replace
    bloqueado = {"activo": True}

    def reemplazar(self, destino):
        if bloqueado["activo"]:
            raise PermissionError("archivo en uso")
        return reemplazar_original(self, destino)

    monkeypatch.setattr(Path, "replace", reemplazar)
    escritor.cambiar("overlay", "tamano_letra", 40)
    escritor.escribir_ya()
    assert "en uso" in escritor.registro["fallo"][0]
    assert escritor.hay_pendientes
    bloqueado["activo"] = False
    esperar_qt(lambda: escritor.registro["guardado"], milisegundos=1500)
    assert cargar_configuracion(ruta).overlay.tamano_letra == 40


def test_archivo_bloqueado_al_leer_conserva_los_cambios_y_reintenta(escritor, ruta, monkeypatch):
    # Un antivirus o el servidor pueden tener el archivo abierto justo al leerlo.
    leer_original = Path.read_bytes
    bloqueado = {"activo": True}

    def leer(self):
        if bloqueado["activo"] and self == ruta:
            raise PermissionError("archivo en uso")
        return leer_original(self)

    monkeypatch.setattr(Path, "read_bytes", leer)
    escritor.cambiar("overlay", "tamano_letra", 40)
    escritor.escribir_ya()  # no debe lanzar
    assert "en uso" in escritor.registro["fallo"][0]
    assert escritor.hay_pendientes
    bloqueado["activo"] = False
    esperar_qt(lambda: escritor.registro["guardado"], milisegundos=1500)
    assert cargar_configuracion(ruta).overlay.tamano_letra == 40


def test_archivo_sin_utf8_o_inexistente_emite_fallo_sin_lanzar(escritor, ruta):
    ruta.write_bytes(CONFIG_VALIDA.replace("neutro", "neutro ñ").encode("cp1252"))
    escritor.cambiar("overlay", "tamano_letra", 40)
    escritor.escribir_ya()
    assert "UTF-8" in escritor.registro["fallo"][-1]

    ruta.unlink()
    escritor.cambiar("overlay", "tamano_letra", 41)
    escritor.escribir_ya()
    assert "No se encontró" in escritor.registro["fallo"][-1]
    assert not ruta.exists()  # no crea un config.toml a medias



def test_una_version_propia_se_reconoce_una_sola_vez(escritor, ruta):
    escritor.cambiar("overlay", "tamano_letra", 40)
    escritor.escribir_ya()
    hash_40 = escritor.registro["guardado"][-1]
    escritor.cambiar("overlay", "tamano_letra", 50)
    escritor.escribir_ya()
    hash_50 = escritor.registro["guardado"][-1]
    # La vigilancia vio solo la última versión; la de 40 quedó en el medio.
    assert escritor.es_propio(hash_50)
    # Dejar el archivo a mano igual a la versión de 40 es un cambio externo:
    # los controles (que muestran 50) deben recargarse.
    assert not escritor.es_propio(hash_40)
