"""Pruebas del motor Argos.

Las de traducción real se omiten si el modelo no está instalado
(python scripts/instalar_modelo_argos.py).
"""

import asyncio
import json
import zipfile

import pytest

from traductor.configuracion import cargar_configuracion
from traductor.traduccion.argos import (
    TraductorArgos,
    dividir_oraciones,
    instalar_modelo,
    verificar_modelo,
)
from traductor.traduccion.base import ErrorTraduccion

# --- División en oraciones ---


@pytest.mark.parametrize(
    "texto, esperado",
    [
        ("Hello there", ["Hello there"]),
        ("Hello. How are you?", ["Hello.", "How are you?"]),
        ("Wait... What?! Run!", ["Wait...", "What?!", "Run!"]),
        ('He said "Go." Then he left.', ['He said "Go."', "Then he left."]),
        ("Ask Mr. Smith. He knows.", ["Ask Mr. Smith.", "He knows."]),
        ("Version 2.5 is out.", ["Version 2.5 is out."]),
        ("  ", []),
    ],
)
def test_dividir_oraciones(texto, esperado):
    assert dividir_oraciones(texto) == esperado


# --- Instalación y verificación del modelo ---


def crear_paquete(ruta, metadatos=None, raiz="en_es"):
    metadatos = metadatos or {"from_code": "en", "to_code": "es"}
    with zipfile.ZipFile(ruta, "w") as paquete:
        paquete.writestr(f"{raiz}/model/model.bin", b"modelo")
        paquete.writestr(f"{raiz}/sentencepiece.model", b"tokenizador")
        paquete.writestr(f"{raiz}/metadata.json", json.dumps(metadatos))
    return ruta


def test_instalar_modelo(tmp_path):
    destino = tmp_path / "modelos" / "argos-en_es"
    instalar_modelo(crear_paquete(tmp_path / "en_es.argosmodel"), destino)
    verificar_modelo(destino)
    assert (destino / "model" / "model.bin").read_bytes() == b"modelo"
    assert not (tmp_path / "modelos" / "argos-en_es.instalando").exists()


def test_instalar_reemplaza_la_instalacion_anterior(tmp_path):
    destino = tmp_path / "argos-en_es"
    destino.mkdir()
    (destino / "viejo.txt").write_text("viejo")
    instalar_modelo(crear_paquete(tmp_path / "en_es.argosmodel"), destino)
    assert not (destino / "viejo.txt").exists()


def test_paquete_de_otro_idioma_no_reemplaza_el_existente(tmp_path):
    destino = tmp_path / "argos-en_es"
    instalar_modelo(crear_paquete(tmp_path / "bueno.argosmodel"), destino)
    malo = crear_paquete(tmp_path / "malo.argosmodel", {"from_code": "en", "to_code": "fr"})
    with pytest.raises(ErrorTraduccion, match="se esperaba en→es"):
        instalar_modelo(malo, destino)
    verificar_modelo(destino)


def test_archivo_que_no_es_zip(tmp_path):
    archivo = tmp_path / "roto.argosmodel"
    archivo.write_bytes(b"no es un zip")
    with pytest.raises(ErrorTraduccion, match="no es un paquete .argosmodel válido"):
        instalar_modelo(archivo, tmp_path / "destino")


def test_modelo_faltante_indica_como_instalarlo(tmp_path):
    with pytest.raises(ErrorTraduccion, match="instalar_modelo_argos.py"):
        verificar_modelo(tmp_path / "no_existe")


# --- Traducción real ---


@pytest.fixture(scope="module")
def traductor():
    ruta = cargar_configuracion().argos.ruta_modelo
    try:
        verificar_modelo(ruta)
    except ErrorTraduccion:
        pytest.skip("El modelo de Argos en→es no está instalado")
    return TraductorArgos(ruta)


def test_traduce_al_espanol(traductor):
    assert "amigo" in asyncio.run(traductor.traducir("Hello, my friend.")).lower()


def test_traduce_cada_oracion(traductor):
    traduccion = traductor.traducir_sincrono("I am hungry. Where is the inn?")
    assert "hambre" in traduccion.lower()
    assert "¿" in traduccion


def test_texto_vacio(traductor):
    assert traductor.traducir_sincrono("   ") == ""
