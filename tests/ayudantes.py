"""Datos y funciones compartidos por varias pruebas."""

from pathlib import Path

# config.toml mínimo y válido, con todas las secciones.
CONFIG_VALIDA = """
[captura]
monitor = 1
izquierda = 10
arriba = 20
ancho = 300
alto = 400

[preprocesado]
escala = 2
escala_grises = true
contraste = 1.5
binarizacion = "otsu"
umbral = 128
invertir = false

[ocr]
idioma = "en-US"

[bucle]
intervalo_ms = 200
umbral_cambio = 2.5
tiempo_estable_ms = 500
min_caracteres = 3
similitud_repetida = 0.9

[traduccion]
motor = "argos"
cache = true
ruta_cache = "cache/traducciones.sqlite"

[argos]
ruta_modelo = "modelos/argos-en_es"
hilos = 0

[ollama]
url = "http://127.0.0.1:11434"
modelo = "qwen2.5:7b"
variante = "español latinoamericano neutro"
contexto = 6
tiempo_espera_s = 20
reintento_s = 30
temperatura = 0.2

[servidor]
host = "127.0.0.1"
puerto = 8765
historial = 50
abrir_navegador = true

[overlay]
activo = true
posicion = "sobre_region"
alto = 260
izquierda = 0
arriba = 0
ancho = 1200
tamano_letra = 34
opacidad_fondo = 0.8
mostrar_original = false
"""


def escribir_config(carpeta: Path, contenido: str) -> Path:
    ruta = carpeta / "config.toml"
    ruta.write_text(contenido, encoding="utf-8")
    return ruta
