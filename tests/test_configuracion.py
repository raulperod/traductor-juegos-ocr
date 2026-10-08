from pathlib import Path

import pytest

from traductor.configuracion import (
    RUTA_PREDETERMINADA,
    ConfigArgos,
    ConfigBucle,
    ConfigCaptura,
    ConfigOCR,
    ConfigOllama,
    ConfigPreprocesado,
    ConfigServidor,
    ConfigTraduccion,
    ErrorConfiguracion,
    cargar_configuracion,
    reemplazar_preprocesado,
)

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
"""


def escribir_config(carpeta: Path, contenido: str) -> Path:
    ruta = carpeta / "config.toml"
    ruta.write_text(contenido, encoding="utf-8")
    return ruta


def cargar_con_cambio(carpeta: Path, original: str, nuevo: str):
    assert original in CONFIG_VALIDA
    return cargar_configuracion(escribir_config(carpeta, CONFIG_VALIDA.replace(original, nuevo)))


def test_carga_todas_las_secciones(tmp_path):
    config = cargar_configuracion(escribir_config(tmp_path, CONFIG_VALIDA))
    assert config.captura == ConfigCaptura(monitor=1, izquierda=10, arriba=20, ancho=300, alto=400)
    assert config.preprocesado == ConfigPreprocesado(
        escala=2.0,
        escala_grises=True,
        contraste=1.5,
        binarizacion="otsu",
        umbral=128,
        invertir=False,
    )
    assert config.ocr == ConfigOCR(idioma="en-US")
    assert config.bucle == ConfigBucle(
        intervalo_ms=200,
        umbral_cambio=2.5,
        tiempo_estable_ms=500,
        min_caracteres=3,
        similitud_repetida=0.9,
    )
    assert config.traduccion == ConfigTraduccion(
        motor="argos", cache=True, ruta_cache=(tmp_path / "cache/traducciones.sqlite").resolve()
    )
    assert config.argos == ConfigArgos(
        ruta_modelo=(tmp_path / "modelos/argos-en_es").resolve(), hilos=0
    )
    assert config.servidor == ConfigServidor(
        host="127.0.0.1", puerto=8765, historial=50, abrir_navegador=True
    )
    assert config.ollama == ConfigOllama(
        url="http://127.0.0.1:11434",
        modelo="qwen2.5:7b",
        variante="español latinoamericano neutro",
        contexto=6,
        tiempo_espera_s=20.0,
        reintento_s=30.0,
        temperatura=0.2,
    )


def test_acepta_motor_ollama(tmp_path):
    config = cargar_con_cambio(tmp_path, 'motor = "argos"', 'motor = "ollama"')
    assert config.traduccion.motor == "ollama"


def test_rutas_relativas_se_toman_desde_la_carpeta_del_config(tmp_path, monkeypatch):
    subcarpeta = tmp_path / "otra"
    subcarpeta.mkdir()
    monkeypatch.chdir(tmp_path)  # el directorio actual no debe influir
    config = cargar_configuracion(escribir_config(subcarpeta, CONFIG_VALIDA))
    assert config.argos.ruta_modelo == (subcarpeta / "modelos/argos-en_es").resolve()


def test_ruta_absoluta_se_respeta(tmp_path):
    absoluta = (tmp_path / "en otro lado" / "modelo").resolve()
    config = cargar_con_cambio(
        tmp_path, 'ruta_modelo = "modelos/argos-en_es"', f"ruta_modelo = '{absoluta}'"
    )
    assert config.argos.ruta_modelo == absoluta


def test_rechaza_motor_desconocido(tmp_path):
    with pytest.raises(ErrorConfiguracion, match=r"\[traduccion\]\.motor debe ser uno de"):
        cargar_con_cambio(tmp_path, 'motor = "argos"', 'motor = "google"')


def test_escala_entera_se_convierte_a_decimal(tmp_path):
    escala = cargar_configuracion(escribir_config(tmp_path, CONFIG_VALIDA)).preprocesado.escala
    assert isinstance(escala, float)


def test_acepta_archivo_con_bom(tmp_path):
    ruta = tmp_path / "config.toml"
    ruta.write_text(CONFIG_VALIDA, encoding="utf-8-sig")
    assert cargar_configuracion(ruta).captura.monitor == 1


def test_config_del_proyecto_es_valida():
    cargar_configuracion(RUTA_PREDETERMINADA)


def test_archivo_inexistente(tmp_path):
    with pytest.raises(ErrorConfiguracion, match="No se encontró"):
        cargar_configuracion(tmp_path / "no_existe.toml")


def test_sintaxis_invalida(tmp_path):
    with pytest.raises(ErrorConfiguracion, match="Error de sintaxis"):
        cargar_configuracion(escribir_config(tmp_path, "[captura\nmonitor = 1"))


@pytest.mark.parametrize(
    "seccion",
    ["captura", "preprocesado", "ocr", "bucle", "traduccion", "argos", "ollama", "servidor"],
)
def test_falta_seccion(tmp_path, seccion):
    with pytest.raises(ErrorConfiguracion, match=rf"Falta la sección \[{seccion}\]"):
        cargar_con_cambio(tmp_path, f"[{seccion}]", "[otra]")


def test_falta_valor(tmp_path):
    with pytest.raises(ErrorConfiguracion, match="Falta el valor 'alto'"):
        cargar_con_cambio(tmp_path, "alto = 400\n", "")


@pytest.mark.parametrize("valor", ['"100"', "100.5", "true"])
def test_rechaza_valores_no_enteros(tmp_path, valor):
    with pytest.raises(ErrorConfiguracion, match=r"\[captura\]\.ancho debe ser un número entero"):
        cargar_con_cambio(tmp_path, "ancho = 300", f"ancho = {valor}")


@pytest.mark.parametrize(
    "original, invalido",
    [
        ("monitor = 1", "monitor = 0"),
        ("izquierda = 10", "izquierda = -1"),
        ("arriba = 20", "arriba = -5"),
        ("ancho = 300", "ancho = 0"),
        ("alto = 400", "alto = 0"),
        ("escala = 2", "escala = 0.1"),
        ("contraste = 1.5", "contraste = 0"),
        ("umbral = 128", "umbral = -1"),
        ("intervalo_ms = 200", "intervalo_ms = 10"),
        ("umbral_cambio = 2.5", "umbral_cambio = -1"),
        ("tiempo_estable_ms = 500", "tiempo_estable_ms = -1"),
        ("min_caracteres = 3", "min_caracteres = 0"),
        ("similitud_repetida = 0.9", "similitud_repetida = 0.3"),
        ("puerto = 8765", "puerto = 80"),
        ("historial = 50", "historial = 0"),
        ("tiempo_espera_s = 20", "tiempo_espera_s = 0"),
        ("temperatura = 0.2", "temperatura = -1"),
    ],
)
def test_rechaza_valores_bajo_el_minimo(tmp_path, original, invalido):
    with pytest.raises(ErrorConfiguracion, match="debe ser mayor o igual"):
        cargar_con_cambio(tmp_path, original, invalido)


@pytest.mark.parametrize(
    "original, invalido",
    [
        ("escala = 2", "escala = 5"),
        ("contraste = 1.5", "contraste = 6"),
        ("umbral = 128", "umbral = 256"),
        ("intervalo_ms = 200", "intervalo_ms = 6000"),
        ("similitud_repetida = 0.9", "similitud_repetida = 1.5"),
    ],
)
def test_rechaza_valores_sobre_el_maximo(tmp_path, original, invalido):
    with pytest.raises(ErrorConfiguracion, match="debe ser menor o igual"):
        cargar_con_cambio(tmp_path, original, invalido)


@pytest.mark.parametrize("valor", ['"2"', "true"])
def test_rechaza_decimal_no_numerico(tmp_path, valor):
    with pytest.raises(ErrorConfiguracion, match=r"\[preprocesado\]\.escala debe ser un número"):
        cargar_con_cambio(tmp_path, "escala = 2", f"escala = {valor}")


@pytest.mark.parametrize("valor", ['"true"', "1"])
def test_rechaza_booleano_invalido(tmp_path, valor):
    with pytest.raises(ErrorConfiguracion, match="debe ser true o false"):
        cargar_con_cambio(tmp_path, "invertir = false", f"invertir = {valor}")


def test_rechaza_binarizacion_desconocida(tmp_path):
    with pytest.raises(ErrorConfiguracion, match='debe ser uno de: "ninguna", "otsu", "umbral"'):
        cargar_con_cambio(tmp_path, 'binarizacion = "otsu"', 'binarizacion = "adaptativa"')


@pytest.mark.parametrize("valor", ['""', '"   "', "1"])
def test_rechaza_idioma_vacio_o_no_texto(tmp_path, valor):
    with pytest.raises(ErrorConfiguracion, match="debe ser un texto no vacío"):
        cargar_con_cambio(tmp_path, 'idioma = "en-US"', f"idioma = {valor}")


def test_reemplazar_preprocesado_aplica_cambios(tmp_path):
    base = cargar_configuracion(escribir_config(tmp_path, CONFIG_VALIDA)).preprocesado
    nuevo = reemplazar_preprocesado(base, escala=3, invertir=True)
    assert nuevo.escala == 3.0
    assert nuevo.invertir is True
    assert nuevo.binarizacion == base.binarizacion


def test_reemplazar_preprocesado_valida_cambios(tmp_path):
    base = cargar_configuracion(escribir_config(tmp_path, CONFIG_VALIDA)).preprocesado
    with pytest.raises(ErrorConfiguracion, match="debe ser uno de"):
        reemplazar_preprocesado(base, binarizacion="adaptativa")
