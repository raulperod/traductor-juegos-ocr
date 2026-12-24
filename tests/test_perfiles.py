"""Pruebas de los archivos de perfiles (lógica sin Qt)."""

import pytest

from tests.ayudantes import CONFIG_VALIDA
from traductor.configuracion import CLAVES_POR_SECCION, ErrorConfiguracion
from traductor.traduccion.glosario import guardar_glosario, leer_glosario
from traductor.perfiles import (
    borrar_perfil,
    carpeta_de_perfiles,
    existe_perfil,
    guardar_perfil,
    leer_perfil,
    listar_perfiles,
    renombrar_perfil,
    secciones_de_perfil,
    validar_nombre,
)


@pytest.fixture
def carpeta(tmp_path):
    return tmp_path / "perfiles"


def test_carpeta_de_perfiles_junto_a_config(tmp_path):
    assert carpeta_de_perfiles(tmp_path / "config.toml") == tmp_path / "perfiles"


@pytest.mark.parametrize(
    "nombre, normal",
    [
        ("Witcher 3", "Witcher 3"),
        ("  Hollow Knight  ", "Hollow Knight"),
        ("Final Fantasy VII (2020)", "Final Fantasy VII (2020)"),
        ("a" * 40, "a" * 40),
    ],
)
def test_validar_nombre_valido(nombre, normal):
    assert validar_nombre(nombre) == normal


@pytest.mark.parametrize(
    "nombre",
    ["", "   ", "a" * 41, "a/b", "a\\b", 'a"b', "con:dos", "a*", "a?", "a<b", "a|b", "fin.", ".", "..", "tab\tx"],
)
def test_validar_nombre_invalido(nombre):
    with pytest.raises(ErrorConfiguracion, match="perfil"):
        validar_nombre(nombre)


def test_listar_sin_carpeta_es_vacio(carpeta):
    assert listar_perfiles(carpeta) == []


def test_listar_en_orden_alfabetico_sin_mayusculas(carpeta):
    for nombre in ("gamma", "Beta", "alfa"):
        guardar_perfil(carpeta, nombre, {"bucle": {"intervalo_ms": 200}})
    assert listar_perfiles(carpeta) == ["alfa", "Beta", "gamma"]


def test_guardar_y_leer(carpeta):
    valores = secciones_de_perfil(CONFIG_VALIDA)
    assert guardar_perfil(carpeta, "Witcher 3", valores) is True
    assert guardar_perfil(carpeta, "Witcher 3", valores) is False  # sin cambios no escribe
    assert leer_perfil(carpeta, "Witcher 3") == valores
    texto = (carpeta / "Witcher 3.toml").read_text(encoding="utf-8")
    assert texto.startswith('# Perfil "Witcher 3" del traductor.')


def test_secciones_de_perfil_sin_servidor_ni_perfil_y_rutas_relativas():
    texto = CONFIG_VALIDA + '\n[control]\nmodo = "manual"\n\n[perfil]\nactivo = "X"\n'
    valores = secciones_de_perfil(texto)
    assert set(valores) == set(CLAVES_POR_SECCION) - {
        "servidor", "perfil", "zona_nombre", "zona_opciones"  # las zonas no están en ese texto
    }
    assert valores["traduccion"]["ruta_cache"] == "cache/traducciones.sqlite"
    assert valores["overlay"]["tamano_letra"] == 34


def test_leer_filtra_lo_desconocido(carpeta):
    carpeta.mkdir()
    (carpeta / "X.toml").write_text(
        "[bucle]\nintervalo_ms = 300\ninventada = 1\n[servidor]\npuerto = 9000\n[rara]\na = 1\n",
        encoding="utf-8",
    )
    assert leer_perfil(carpeta, "X") == {"bucle": {"intervalo_ms": 300}}


def test_leer_inexistente_o_invalido_es_error(carpeta):
    with pytest.raises(ErrorConfiguracion, match="«No»"):
        leer_perfil(carpeta, "No")
    carpeta.mkdir()
    (carpeta / "Roto.toml").write_text("[bucle\n", encoding="utf-8")
    with pytest.raises(ErrorConfiguracion, match="«Roto»"):
        leer_perfil(carpeta, "Roto")


def test_existe_perfil_sin_distinguir_mayusculas(carpeta):
    guardar_perfil(carpeta, "Witcher 3", {})
    assert existe_perfil(carpeta, "witcher 3") == "Witcher 3"
    assert existe_perfil(carpeta, "otro") is None


def test_renombrar(carpeta):
    guardar_perfil(carpeta, "A", {"bucle": {"intervalo_ms": 300}})
    assert renombrar_perfil(carpeta, "A", " B ") == "B"
    assert listar_perfiles(carpeta) == ["B"]
    assert leer_perfil(carpeta, "B") == {"bucle": {"intervalo_ms": 300}}
    assert (carpeta / "B.toml").read_text(encoding="utf-8").startswith('# Perfil "B"')


def test_renombrar_solo_mayusculas(carpeta):
    guardar_perfil(carpeta, "witcher 3", {})
    renombrar_perfil(carpeta, "witcher 3", "Witcher 3")
    assert listar_perfiles(carpeta) == ["Witcher 3"]


def test_renombrar_a_uno_existente_es_error(carpeta):
    guardar_perfil(carpeta, "A", {})
    guardar_perfil(carpeta, "B", {})
    with pytest.raises(ErrorConfiguracion, match="Ya hay un perfil «B»"):
        renombrar_perfil(carpeta, "A", "b")
    assert listar_perfiles(carpeta) == ["A", "B"]


def test_borrar(carpeta):
    guardar_perfil(carpeta, "A", {})
    borrar_perfil(carpeta, "A")
    assert listar_perfiles(carpeta) == []
    borrar_perfil(carpeta, "A")  # ya no estaba: no falla


def test_leer_un_valor_que_no_es_escalar_es_error(carpeta):
    carpeta.mkdir()
    (carpeta / "Raro.toml").write_text("[overlay]\ntamano_letra = [60]\n", encoding="utf-8")
    with pytest.raises(ErrorConfiguracion, match="«Raro».*tamano_letra"):
        leer_perfil(carpeta, "Raro")


@pytest.mark.parametrize("nombre", ["borrar\x7f", "(sin perfil)", "(SIN PERFIL)", "CON", "nul", "COM1", "lpt9", "Aux"])
def test_validar_nombre_rechaza_control_sin_perfil_y_reservados(nombre):
    with pytest.raises(ErrorConfiguracion, match="perfil"):
        validar_nombre(nombre)


def test_validar_nombre_acepta_los_que_solo_se_parecen_a_reservados():
    assert validar_nombre("Console") == "Console"
    assert validar_nombre("COM10") == "COM10"


@pytest.mark.parametrize("nombre", ["../config", "..\\config", "sub/perfil", "."])
def test_un_nombre_con_ruta_no_sale_de_la_carpeta(tmp_path, nombre):
    carpeta = tmp_path / "perfiles"
    carpeta.mkdir()
    config = tmp_path / "config.toml"
    config.write_text("[bucle]\nintervalo_ms = 200\n", encoding="utf-8")
    with pytest.raises(ErrorConfiguracion):
        leer_perfil(carpeta, nombre)
    with pytest.raises(ErrorConfiguracion):
        borrar_perfil(carpeta, nombre)
    assert config.exists()


def test_renombrar_no_falla_si_no_se_puede_reescribir_el_encabezado(carpeta, monkeypatch):
    # El archivo ya cambió de nombre: un encabezado viejo es solo cosmético.
    from traductor import perfiles

    guardar_perfil(carpeta, "A", {"bucle": {"intervalo_ms": 300}})

    def en_uso(ruta, datos):
        raise ErrorConfiguracion("en uso")

    monkeypatch.setattr(perfiles, "escribir_atomico", en_uso)
    assert renombrar_perfil(carpeta, "A", "B") == "B"
    assert listar_perfiles(carpeta) == ["B"]


# ---- El glosario acompaña al perfil ----


def test_renombrar_y_borrar_llevan_el_glosario(carpeta):
    guardar_perfil(carpeta, "A", {"bucle": {"intervalo_ms": 200}})
    guardar_glosario(carpeta / "A.glosario.json", {"Ash": "Ash"})
    assert listar_perfiles(carpeta) == ["A"]
    renombrar_perfil(carpeta, "A", "B")
    assert leer_glosario(carpeta / "B.glosario.json") == {"Ash": "Ash"}
    assert not (carpeta / "A.glosario.json").exists()
    borrar_perfil(carpeta, "B")
    assert list(carpeta.iterdir()) == []


def test_si_el_glosario_no_se_puede_mover_el_perfil_conserva_su_nombre(carpeta, monkeypatch):
    guardar_perfil(carpeta, "A", {"bucle": {"intervalo_ms": 200}})
    guardar_glosario(carpeta / "A.glosario.json", {"Ash": "Ash"})
    original = type(carpeta).replace

    def replace(self, destino):
        if self.name == "A.glosario.json":
            raise PermissionError("en uso")
        return original(self, destino)

    monkeypatch.setattr(type(carpeta), "replace", replace)
    with pytest.raises(ErrorConfiguracion, match="renombrar"):
        renombrar_perfil(carpeta, "A", "B")
    assert listar_perfiles(carpeta) == ["A"]
