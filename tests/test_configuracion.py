import hashlib
from pathlib import Path

import pytest

from traductor.configuracion import (
    CLAVES_POR_SECCION,
    RUTA_EJEMPLO,
    RUTA_PREDETERMINADA,
    Atajo,
    ConfigArgos,
    ConfigBucle,
    ConfigCaptura,
    ConfigControl,
    ConfigOCR,
    ConfigOllama,
    ConfigOverlay,
    ConfigPerfil,
    ConfigPreprocesado,
    ConfigServidor,
    ConfigTraduccion,
    ErrorArchivoEnUso,
    ErrorConfiguracion,
    cargar_configuracion,
    cargar_configuracion_desde_texto,
    crear_configuracion_si_falta,
    guardar_region,
    guardar_valores,
    hash_configuracion,
    leer_atajo,
    reemplazar_preprocesado,
)

from tests.ayudantes import CONFIG_VALIDA, escribir_config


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


def test_carga_overlay(tmp_path):
    config = cargar_configuracion(escribir_config(tmp_path, CONFIG_VALIDA))
    assert config.overlay == ConfigOverlay(
        activo=True,
        posicion="sobre_region",
        alto=260,
        izquierda=0,
        arriba=0,
        ancho=1200,
        tamano_letra=34,
        opacidad_fondo=0.8,
        mostrar_original=False,
    )


def test_acepta_posicion_personalizada(tmp_path):
    config = cargar_con_cambio(tmp_path, 'posicion = "sobre_region"', 'posicion = "personalizada"')
    assert config.overlay.posicion == "personalizada"


def test_rechaza_ancho_de_overlay_pequeno(tmp_path):
    with pytest.raises(ErrorConfiguracion, match=r"\[overlay\]\.ancho debe ser mayor o igual a 40"):
        cargar_con_cambio(tmp_path, "ancho = 1200", "ancho = 10")


def test_rechaza_posicion_de_overlay_desconocida(tmp_path):
    with pytest.raises(ErrorConfiguracion, match=r"\[overlay\]\.posicion debe ser uno de"):
        cargar_con_cambio(tmp_path, 'posicion = "sobre_region"', 'posicion = "centro"')


@pytest.mark.parametrize(
    "host, esquema, esperado",
    [
        ("127.0.0.1", "http", "http://127.0.0.1:8765"),
        ("0.0.0.0", "ws", "ws://127.0.0.1:8765"),
        ("::1", "http", "http://[::1]:8765"),
        ("localhost", "ws", "ws://localhost:8765"),
    ],
)
def test_direccion_del_servidor(host, esquema, esperado):
    servidor = ConfigServidor(host=host, puerto=8765, historial=50, abrir_navegador=True)
    assert servidor.direccion(esquema) == esperado


# --- guardar_region ---

REGION_NUEVA = ConfigCaptura(monitor=2, izquierda=100, arriba=1500, ancho=3000, alto=480)


def test_guardar_region_reemplaza_solo_los_valores(tmp_path):
    contenido = CONFIG_VALIDA.replace(
        "[captura]\nmonitor = 1",
        "[captura]\n# comentario de la sección\nmonitor = 1   # el principal",
    )
    ruta = escribir_config(tmp_path, contenido)
    hash_escrito = guardar_region(ruta, REGION_NUEVA)

    assert hash_escrito == hash_configuracion(ruta.read_bytes())
    nuevo = ruta.read_text(encoding="utf-8")
    assert "# comentario de la sección\nmonitor = 2   # el principal\n" in nuevo
    assert cargar_configuracion(ruta).captura == REGION_NUEVA
    # El resto del archivo queda igual.
    assert nuevo.split("[preprocesado]")[1] == contenido.split("[preprocesado]")[1]


def test_guardar_region_no_toca_claves_iguales_de_otras_secciones(tmp_path):
    # [overlay] también tiene "alto"; solo debe cambiar el de [captura].
    ruta = escribir_config(tmp_path, CONFIG_VALIDA)
    guardar_region(ruta, REGION_NUEVA)
    config = cargar_configuracion(ruta)
    assert config.captura.alto == 480
    assert config.overlay.alto == 260


def test_guardar_region_conserva_finales_de_linea_crlf(tmp_path):
    ruta = tmp_path / "config.toml"
    ruta.write_bytes(CONFIG_VALIDA.replace("\n", "\r\n").encode("utf-8"))
    guardar_region(ruta, REGION_NUEVA)
    datos = ruta.read_bytes()
    assert b"izquierda = 100\r\n" in datos
    assert datos.count(b"\r\n") == CONFIG_VALIDA.count("\n")


def test_guardar_region_con_clave_faltante_la_agrega(tmp_path):
    ruta = escribir_config(tmp_path, CONFIG_VALIDA.replace("alto = 400\n", ""))
    guardar_region(ruta, REGION_NUEVA)
    assert cargar_configuracion(ruta).captura == REGION_NUEVA


# --- guardar_valores y hash ---


def test_guardar_valores_reemplaza_conservando_comentarios(tmp_path):
    contenido = CONFIG_VALIDA.replace("[overlay]\n", "[overlay]\n# letra del overlay\n")
    ruta = escribir_config(tmp_path, contenido)
    guardar_valores(ruta, {"overlay": {"tamano_letra": 40}, "bucle": {"umbral_cambio": 9.5}})
    esperado = contenido.replace("tamano_letra = 34", "tamano_letra = 40").replace(
        "umbral_cambio = 2.5", "umbral_cambio = 9.5"
    )
    assert ruta.read_text(encoding="utf-8") == esperado


def test_guardar_valores_formatea_cada_tipo(tmp_path):
    ruta = escribir_config(tmp_path, CONFIG_VALIDA)
    variante = 'español "neutro" \\ x'
    guardar_valores(
        ruta,
        {
            "overlay": {"mostrar_original": True, "opacidad_fondo": 0.8},
            "ollama": {"variante": variante},
        },
    )
    texto = ruta.read_text(encoding="utf-8")
    assert "mostrar_original = true\n" in texto
    assert "opacidad_fondo = 0.8\n" in texto
    assert 'variante = "español \\"neutro\\" \\\\ x"\n' in texto
    assert cargar_configuracion(ruta).ollama.variante == variante


@pytest.mark.parametrize(
    "quitar, cambios, fragmento",
    [
        # Sección intermedia: va tras la última línea con contenido, antes de la siguiente.
        (
            "temperatura = 0.2\n",
            {"ollama": {"temperatura": 0.5}},
            "reintento_s = 30\ntemperatura = 0.5\n\n[servidor]",
        ),
        # Última sección del archivo.
        (
            "mostrar_original = false\n",
            {"overlay": {"mostrar_original": True}},
            "opacidad_fondo = 0.8\nmostrar_original = true\n",
        ),
    ],
)
def test_guardar_valores_agrega_clave_faltante_al_final_de_su_seccion(
    tmp_path, quitar, cambios, fragmento
):
    ruta = escribir_config(tmp_path, CONFIG_VALIDA.replace(quitar, ""))
    guardar_valores(ruta, cambios)
    assert fragmento in ruta.read_text(encoding="utf-8")
    cargar_configuracion(ruta)


def test_guardar_valores_ultima_linea_sin_salto_final(tmp_path):
    contenido = CONFIG_VALIDA.replace("mostrar_original = false\n", "").rstrip("\n")
    ruta = escribir_config(tmp_path, contenido)
    guardar_valores(ruta, {"overlay": {"mostrar_original": True}})
    assert ruta.read_text(encoding="utf-8").endswith("opacidad_fondo = 0.8\nmostrar_original = true\n")


def test_guardar_valores_seccion_inexistente_es_error(tmp_path):
    ruta = escribir_config(tmp_path, CONFIG_VALIDA)
    with pytest.raises(ErrorConfiguracion, match=r"\[nada\]"):
        guardar_valores(ruta, {"nada": {"x": 1}})
    assert ruta.read_text(encoding="utf-8") == CONFIG_VALIDA


def test_guardar_valores_invalido_no_escribe(tmp_path):
    ruta = escribir_config(tmp_path, CONFIG_VALIDA)
    with pytest.raises(ErrorConfiguracion, match="intervalo_ms"):
        guardar_valores(ruta, {"bucle": {"intervalo_ms": 10}})
    assert ruta.read_text(encoding="utf-8") == CONFIG_VALIDA


def test_guardar_valores_devuelve_el_hash_del_archivo(tmp_path):
    ruta = escribir_config(tmp_path, CONFIG_VALIDA)
    hash_escrito = guardar_valores(ruta, {"overlay": {"tamano_letra": 40}})
    assert hash_escrito == hash_configuracion(ruta.read_bytes())
    assert len(hash_escrito) == 12


def test_hash_configuracion_son_12_hexadecimales_del_sha1():
    assert hash_configuracion(b"abc") == hashlib.sha1(b"abc").hexdigest()[:12]


def test_guardar_valores_archivo_con_bom(tmp_path):
    bom = b"\xef\xbb\xbf"
    ruta = tmp_path / "config.toml"
    ruta.write_bytes(bom + CONFIG_VALIDA.encode("utf-8"))
    guardar_valores(ruta, {"overlay": {"tamano_letra": 40}})
    datos = ruta.read_bytes()
    assert datos.startswith(bom)
    assert not datos.startswith(bom + bom)
    assert cargar_configuracion(ruta).overlay.tamano_letra == 40


def test_guardar_valores_reintenta_si_el_archivo_esta_bloqueado(tmp_path, monkeypatch):
    ruta = escribir_config(tmp_path, CONFIG_VALIDA)
    reemplazar_original = Path.replace
    intentos = []

    def reemplazar_con_fallos(self, destino):
        intentos.append(destino)
        if len(intentos) <= 2:
            raise PermissionError("archivo en uso")
        return reemplazar_original(self, destino)

    monkeypatch.setattr(Path, "replace", reemplazar_con_fallos)
    guardar_valores(ruta, {"overlay": {"tamano_letra": 40}})
    assert len(intentos) == 3
    assert cargar_configuracion(ruta).overlay.tamano_letra == 40


def test_guardar_valores_bloqueo_persistente_es_error_y_no_deja_temporales(tmp_path, monkeypatch):
    ruta = escribir_config(tmp_path, CONFIG_VALIDA)

    def siempre_bloqueado(self, destino):
        raise PermissionError("archivo en uso")

    monkeypatch.setattr(Path, "replace", siempre_bloqueado)
    # ErrorArchivoEnUso es un ErrorConfiguracion: quien reintenta puede distinguirlo.
    with pytest.raises(ErrorArchivoEnUso, match="No se pudo escribir"):
        guardar_valores(ruta, {"overlay": {"tamano_letra": 40}})
    assert ruta.read_text(encoding="utf-8") == CONFIG_VALIDA
    assert [archivo.name for archivo in tmp_path.iterdir()] == ["config.toml"]


def test_cargar_desde_texto_resuelve_rutas_desde_la_carpeta_base(tmp_path):
    config = cargar_configuracion_desde_texto(CONFIG_VALIDA, tmp_path)
    assert config.argos.ruta_modelo == (tmp_path / "modelos/argos-en_es").resolve()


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


def test_la_plantilla_del_proyecto_es_valida():
    cargar_configuracion(RUTA_EJEMPLO)


def test_la_region_de_la_plantilla_cabe_en_un_monitor_de_1080p():
    captura = cargar_configuracion(RUTA_EJEMPLO).captura
    assert captura.izquierda + captura.ancho <= 1920
    assert captura.arriba + captura.alto <= 1080


def test_config_toml_es_la_ruta_predeterminada_y_la_plantilla_esta_al_lado():
    assert RUTA_PREDETERMINADA.name == "config.toml"
    assert RUTA_EJEMPLO == RUTA_PREDETERMINADA.with_name("config.ejemplo.toml")


def test_crea_config_desde_la_plantilla_si_falta(tmp_path):
    plantilla = tmp_path / "config.ejemplo.toml"
    plantilla.write_bytes(CONFIG_VALIDA.encode("utf-8"))
    ruta = tmp_path / "config.toml"
    assert crear_configuracion_si_falta(ruta, plantilla) is True
    assert ruta.read_bytes() == plantilla.read_bytes()


def test_no_pisa_un_config_que_ya_existe(tmp_path):
    plantilla = tmp_path / "config.ejemplo.toml"
    plantilla.write_text(CONFIG_VALIDA, encoding="utf-8")
    ruta = escribir_config(tmp_path, "# mío\n" + CONFIG_VALIDA)
    assert crear_configuracion_si_falta(ruta, plantilla) is False
    assert ruta.read_text(encoding="utf-8").startswith("# mío")


def test_sin_plantilla_ni_config_el_error_lo_dice(tmp_path):
    with pytest.raises(ErrorConfiguracion, match="config.ejemplo.toml"):
        crear_configuracion_si_falta(tmp_path / "config.toml", tmp_path / "config.ejemplo.toml")


def test_archivo_inexistente(tmp_path):
    with pytest.raises(ErrorConfiguracion, match="No se encontró"):
        cargar_configuracion(tmp_path / "no_existe.toml")


def test_sintaxis_invalida(tmp_path):
    with pytest.raises(ErrorConfiguracion, match="Error de sintaxis"):
        cargar_configuracion(escribir_config(tmp_path, "[captura\nmonitor = 1"))


@pytest.mark.parametrize(
    "seccion",
    [
        "captura",
        "preprocesado",
        "ocr",
        "bucle",
        "traduccion",
        "argos",
        "ollama",
        "servidor",
        "overlay",
    ],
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


def test_guardar_valores_no_edita_dentro_de_una_cadena_de_varias_lineas(tmp_path):
    # "contexto = 1" está dentro de la cadena: editarlo cambiaría el texto, no la clave.
    texto = CONFIG_VALIDA.replace(
        'variante = "español latinoamericano neutro"',
        'variante = """español\ncontexto = 1\nneutro"""',
    )
    ruta = escribir_config(tmp_path, texto)
    antes = ruta.read_bytes()
    with pytest.raises(ErrorConfiguracion, match="varias líneas"):
        guardar_valores(ruta, {"ollama": {"contexto": 12}})
    assert ruta.read_bytes() == antes


def test_guardar_valores_con_numeral_dentro_de_una_cadena(tmp_path):
    texto = CONFIG_VALIDA.replace(
        'variante = "español latinoamericano neutro"',
        'variante = "español # neutro"  # comentario',
    ).replace('modelo = "qwen2.5:7b"', "modelo = 'qwen # 7b'  # literal")
    ruta = escribir_config(tmp_path, texto)
    guardar_valores(ruta, {"ollama": {"variante": "otra", "modelo": "gemma2:9b"}})
    escrito = ruta.read_text(encoding="utf-8")
    assert 'variante = "otra"  # comentario\n' in escrito
    assert 'modelo = "gemma2:9b"  # literal\n' in escrito


def test_overlay_sin_las_claves_nuevas_usa_valores_por_defecto(tmp_path):
    # Un config.toml anterior al menú de control no tiene activo, izquierda, arriba ni ancho.
    texto = CONFIG_VALIDA
    for linea in ("activo = true\n", "izquierda = 0\n", "arriba = 0\n", "ancho = 1200\n"):
        assert texto.count(linea) == 1
        texto = texto.replace(linea, "")
    overlay = cargar_configuracion(escribir_config(tmp_path, texto)).overlay
    assert (overlay.activo, overlay.izquierda, overlay.arriba, overlay.ancho) == (True, 0, 0, 1200)



# ---- [control]: modo, atajo y barrita ----

CONTROL_MANUAL = (
    '\n[control]\nmodo = "manual"\natajo = "shift+ctrl+t"\nbarra = false\n'
    "barra_izquierda = 100\nbarra_arriba = 200\n"
)


def test_control_por_defecto_si_falta_la_seccion(tmp_path):
    config = cargar_configuracion_desde_texto(CONFIG_VALIDA, tmp_path)
    assert config.control == ConfigControl("automatico", "F9", "F10", True, 40, 40)


def test_control_lee_y_normaliza_los_valores(tmp_path):
    config = cargar_configuracion_desde_texto(CONFIG_VALIDA + CONTROL_MANUAL, tmp_path)
    assert config.control == ConfigControl("manual", "Ctrl+Shift+T", "F10", False, 100, 200)


def test_control_con_claves_faltantes_usa_las_de_por_defecto(tmp_path):
    config = cargar_configuracion_desde_texto(CONFIG_VALIDA + '\n[control]\nmodo = "manual"\n', tmp_path)
    assert config.control == ConfigControl("manual", "F9", "F10", True, 40, 40)


@pytest.mark.parametrize(
    "linea, mensaje",
    [
        ('modo = "a veces"', r"\[control\]\.modo"),
        ('atajo = "T"', r"\[control\]\.atajo.*Atajo no válido"),
        ("barra_izquierda = -1", r"\[control\]\.barra_izquierda"),
        ('barra = "si"', r"\[control\]\.barra"),
    ],
)
def test_control_invalido(tmp_path, linea, mensaje):
    with pytest.raises(ErrorConfiguracion, match=mensaje):
        cargar_configuracion_desde_texto(CONFIG_VALIDA + f"\n[control]\n{linea}\n", tmp_path)


@pytest.mark.parametrize(
    "texto, normal",
    [
        ("F9", "F9"),
        ("ctrl+shift+t", "Ctrl+Shift+T"),
        ("shift+alt+5", "Alt+Shift+5"),
        ("Win+F12", "Win+F12"),
        (" F24 ", "F24"),
        ("Ctrl + F1", "Ctrl+F1"),
        ("meta+f2", "Win+F2"),
    ],
)
def test_leer_atajo_valido(texto, normal):
    assert str(leer_atajo(texto)) == normal


@pytest.mark.parametrize(
    "texto",
    ["", "T", "5", "Ctrl+", "Ctrl+Shift", "Ctrl+Ctrl+T", "F25", "F0", "Ctrl+Ñ", "Hyper+T",
     "Ctrl+T+U", "Ctrl+F9+Alt"],
)
def test_leer_atajo_invalido(texto):
    with pytest.raises(ErrorConfiguracion, match="Atajo no válido"):
        leer_atajo(texto)


def test_atajo_separa_modificadores_y_tecla():
    assert leer_atajo("alt+ctrl+f9") == Atajo(("Ctrl", "Alt"), "F9")


def test_guardar_valores_agrega_una_seccion_que_falta(tmp_path):
    ruta = escribir_config(tmp_path, CONFIG_VALIDA)
    guardar_valores(ruta, {"control": {"modo": "manual", "barra_arriba": 300}})
    texto = ruta.read_text(encoding="utf-8")
    assert texto == CONFIG_VALIDA + '\n[control]\nmodo = "manual"\nbarra_arriba = 300\n'
    assert cargar_configuracion(ruta).control.modo == "manual"


def test_guardar_valores_agrega_la_seccion_con_finales_crlf(tmp_path):
    ruta = tmp_path / "config.toml"
    ruta.write_bytes(CONFIG_VALIDA.replace("\n", "\r\n").encode("utf-8"))
    guardar_valores(ruta, {"control": {"modo": "manual"}})
    assert ruta.read_bytes().endswith(b'false\r\n\r\n[control]\r\nmodo = "manual"\r\n')


@pytest.mark.parametrize(
    "texto",
    ["control = 5\n" + CONFIG_VALIDA, CONFIG_VALIDA + '\n[[control]]\nmodo = "manual"\n'],
    ids=["clave_suelta", "lista_de_tablas"],
)
def test_control_que_no_es_una_seccion_es_error(tmp_path, texto):
    with pytest.raises(ErrorConfiguracion, match=r"\[control\]"):
        cargar_configuracion_desde_texto(texto, tmp_path)


# ---- [perfil]: el perfil activo ----


def test_perfil_por_defecto_si_falta_la_seccion(tmp_path):
    assert cargar_configuracion_desde_texto(CONFIG_VALIDA, tmp_path).perfil == ConfigPerfil("")


def test_perfil_activo_se_lee(tmp_path):
    texto = CONFIG_VALIDA + '\n[perfil]\nactivo = "Witcher 3"\n'
    assert cargar_configuracion_desde_texto(texto, tmp_path).perfil == ConfigPerfil("Witcher 3")


@pytest.mark.parametrize("valor", ['"a/b"', "5"])
def test_perfil_activo_invalido(tmp_path, valor):
    with pytest.raises(ErrorConfiguracion, match=r"\[perfil\]\.activo"):
        cargar_configuracion_desde_texto(CONFIG_VALIDA + f"\n[perfil]\nactivo = {valor}\n", tmp_path)


def test_claves_por_seccion():
    assert CLAVES_POR_SECCION["control"] == ("modo", "atajo", "atajo_zona", "barra", "barra_izquierda", "barra_arriba")
    assert CLAVES_POR_SECCION["perfil"] == ("activo",)
    assert "servidor" in CLAVES_POR_SECCION


def test_los_valores_por_defecto_del_bucle_son_los_de_la_plantilla():
    from dataclasses import asdict

    from traductor.configuracion import BUCLE_POR_DEFECTO

    assert asdict(cargar_configuracion(RUTA_EJEMPLO).bucle) == BUCLE_POR_DEFECTO


def test_cada_perfil_tiene_su_glosario(tmp_path):
    def glosario(texto):
        return cargar_configuracion_desde_texto(texto, tmp_path).perfil.ruta_glosario

    assert glosario(CONFIG_VALIDA) == tmp_path / "glosario.json"
    con_perfil = CONFIG_VALIDA + '\n[perfil]\nactivo = "Witcher 3"\n'
    assert glosario(con_perfil) == tmp_path / "perfiles" / "Witcher 3.glosario.json"


@pytest.mark.parametrize(
    ("linea", "zona"),
    [
        ("", "F10"),
        ('atajo_zona = "ctrl+f8"', "Ctrl+F8"),
        ('atajo_zona = ""', ""),
        ('atajo = "F10"', ""),  # un config.toml anterior que ya usaba F10 para traducir
    ],
)
def test_atajo_de_zona(tmp_path, linea, zona):
    config = cargar_configuracion_desde_texto(CONFIG_VALIDA + f"\n[control]\n{linea}\n", tmp_path)
    assert config.control.atajo_zona == zona


def test_atajo_de_zona_invalido(tmp_path):
    with pytest.raises(ErrorConfiguracion, match=r"\[control\]\.atajo_zona.*Atajo no válido"):
        cargar_configuracion_desde_texto(CONFIG_VALIDA + '\n[control]\natajo_zona = "T"\n', tmp_path)


def test_guardar_historial_apagado_de_fabrica(tmp_path):
    config = cargar_configuracion_desde_texto(CONFIG_VALIDA, tmp_path)
    assert config.traduccion.guardar_historial is False
    assert config.traduccion.ruta_historial == config.traduccion.ruta_cache.parent / "historial.sqlite"


def test_motor_de_ocr(tmp_path):
    assert cargar_configuracion_desde_texto(CONFIG_VALIDA, tmp_path).ocr.motor == "windows"
    con_motor = CONFIG_VALIDA.replace("[ocr]", '[ocr]\nmotor = "otro"')
    with pytest.raises(ErrorConfiguracion, match="motor"):
        cargar_configuracion_desde_texto(con_motor, tmp_path)
