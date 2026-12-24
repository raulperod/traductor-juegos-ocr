"""Qué ventana corresponde a cada perfil: guardar, leer y reconocer."""

import pytest

from traductor.asociaciones import (
    Ventana,
    asociar,
    leer_asociaciones,
    perfil_de,
    quitar,
    renombrar,
)
from traductor.configuracion import ErrorConfiguracion

WITCHER = Ventana("The Witcher 3", "W3Class")


def test_asociar_renombrar_y_quitar(tmp_path):
    carpeta = tmp_path / "perfiles"
    assert leer_asociaciones(carpeta) == {}
    asociar(carpeta, "Witcher", WITCHER)
    asociar(carpeta, "Niño", Ventana("Ñu", ""))
    renombrar(carpeta, "witcher", "Geralt")
    assert leer_asociaciones(carpeta) == {"Geralt": WITCHER, "Niño": Ventana("Ñu", "")}
    asociar(carpeta, "GERALT", Ventana("Otra", "C"))  # el mismo perfil: no queda dos veces
    quitar(carpeta, "niño")
    assert leer_asociaciones(carpeta) == {"GERALT": Ventana("Otra", "C")}


@pytest.mark.parametrize("contenido", ["{", "[]", '{"A": "x"}', '{"A": {"titulo": 3, "clase": ""}}'])
def test_un_archivo_danado_no_se_pisa(tmp_path, contenido):
    (tmp_path / "ventanas.json").write_text(contenido, encoding="utf-8")
    with pytest.raises(ErrorConfiguracion, match="ventanas.json"):
        asociar(tmp_path, "A", WITCHER)
    assert (tmp_path / "ventanas.json").read_text(encoding="utf-8") == contenido


@pytest.mark.parametrize(
    ("ventana", "perfil"),
    [
        (Ventana("the witcher 3 v4.04 (DX12)", "W3Class"), "Witcher"),
        (Ventana("The Witcher 3 - Google Chrome", "Chrome_WidgetWin_1"), None),
        (Ventana("The Witcher 3: Blood and Wine", "W3Class"), "Expansión"),  # gana el más preciso
        (Ventana("Bloc de notas", "Notepad"), None),
        (Ventana("Juego sin clase fija", "Afx:123"), "Libre"),
    ],
)
def test_perfil_de(ventana, perfil):
    asociaciones = {
        "Witcher": WITCHER,
        "Expansión": Ventana("The Witcher 3: Blood", "W3Class"),
        "Libre": Ventana("sin clase", ""),
    }
    assert perfil_de(ventana, asociaciones, activo="") == perfil


def test_si_dos_perfiles_son_del_mismo_juego_queda_el_activo():
    dos = {"A": WITCHER, "B": WITCHER}
    assert perfil_de(WITCHER, dos, activo="b") == "B"
    assert perfil_de(WITCHER, dos, activo="C") == "A"
