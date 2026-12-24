"""Pruebas de la pestaña Juego: modo, atajo, barrita y overlay, con Qt real."""

import subprocess
import sys
from dataclasses import replace

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="solo en Windows")

from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent, QKeySequence  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from tests.ayudantes import CONFIG_VALIDA, escribir_config  # noqa: E402
from tests.conftest import esperar_qt, procesar_eventos  # noqa: E402
from traductor.asociaciones import Ventana, leer_asociaciones  # noqa: E402
from traductor.configuracion import cargar_configuracion  # noqa: E402
from traductor.ui.menu.escritor import EscritorConfig  # noqa: E402
from traductor.ui.menu.juego import PestanaJuego, texto_de_secuencia  # noqa: E402
from traductor.ui.menu.ventana_juego import PanelVentanaJuego  # noqa: E402
from traductor.ui.ventanas import ventanas_abiertas  # noqa: E402


@pytest.fixture
def ruta(tmp_path):
    return escribir_config(tmp_path, CONFIG_VALIDA)


@pytest.fixture
def pestana(app, ruta):
    pestana = PestanaJuego(EscritorConfig(ruta, retardo_ms=200))
    pestana.cargar(cargar_configuracion(ruta))
    yield pestana
    pestana.close()


def test_cargar_no_escribe(pestana, ruta):
    antes = ruta.read_text(encoding="utf-8")
    config = cargar_configuracion(ruta)
    pestana.cargar(replace(config, control=replace(config.control, modo="manual")))
    procesar_eventos(400)
    assert pestana.modo.currentData() == "manual"
    assert ruta.read_text(encoding="utf-8") == antes


def test_mostrar_overlay_escribe_overlay_activo(pestana, ruta):
    assert pestana.overlay_activo.isChecked()
    pestana.overlay_activo.setChecked(False)
    procesar_eventos(500)
    assert cargar_configuracion(ruta).overlay.activo is False


def test_la_ayuda_del_modo_sigue_al_modo(pestana):
    assert "cada diálogo nuevo" in pestana.ayuda_modo.text()
    pestana.modo.setCurrentIndex(pestana.modo.findData("manual"))
    assert "Traducir" in pestana.ayuda_modo.text()


def test_el_grupo_modo_escribe_modo_y_barra(pestana, ruta):
    pestana.modo.setCurrentIndex(pestana.modo.findData("manual"))
    pestana.barra.setChecked(False)
    procesar_eventos(500)
    control = cargar_configuracion(ruta).control
    assert (control.modo, control.barra) == ("manual", False)


def test_un_atajo_valido_se_escribe_normalizado(pestana, ruta):
    avisos = []
    pestana.aviso_atajo.connect(avisos.append)
    pestana.atajo.setKeySequence(QKeySequence("Ctrl+Shift+T"))
    pestana.atajo.editingFinished.emit()
    procesar_eventos(500)
    assert cargar_configuracion(ruta).control.atajo == "Ctrl+Shift+T"
    assert avisos == [None]


def test_un_atajo_invalido_avisa_y_no_se_escribe(pestana, ruta):
    avisos = []
    pestana.aviso_atajo.connect(avisos.append)
    pestana.atajo.setKeySequence(QKeySequence("T"))
    pestana.atajo.editingFinished.emit()
    procesar_eventos(500)
    assert "Atajo no válido" in avisos[-1]
    assert cargar_configuracion(ruta).control.atajo == "F9"
    assert texto_de_secuencia(pestana.atajo.keySequence()) == "F9"  # vuelve al vigente


def test_cargar_muestra_el_atajo(pestana, ruta):
    config = cargar_configuracion(ruta)
    pestana.cargar(replace(config, control=replace(config.control, atajo="Win+F12")))
    assert texto_de_secuencia(pestana.atajo.keySequence()) == "Win+F12"


def test_texto_de_secuencia_usa_win():
    assert texto_de_secuencia(QKeySequence("Meta+F12")) == "Win+F12"
    assert texto_de_secuencia(QKeySequence("Alt+Ctrl+F9")) == "Ctrl+Alt+F9"


def test_mostrar_modo_no_escribe(pestana, ruta):
    antes = ruta.read_text(encoding="utf-8")
    pestana.mostrar_modo("manual")
    procesar_eventos(400)
    assert pestana.modo.currentData() == "manual"
    assert ruta.read_text(encoding="utf-8") == antes


def pulsar(campo, tecla, modificadores, virtual: int, texto: str = "") -> None:
    """Una tecla como la manda Windows: el código de Qt y el código virtual (la tecla física)."""
    for tipo in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        QApplication.sendEvent(campo, QKeyEvent(tipo, tecla, modificadores, 0, virtual, 0, texto))


def test_salir_del_campo_sin_cambiar_el_atajo_no_avisa(pestana):
    # Un clic en el campo y afuera no debe borrar un aviso vigente ("ya lo usa otro programa").
    avisos = []
    pestana.aviso_atajo.connect(avisos.append)
    pestana.atajo.editingFinished.emit()
    assert avisos == []


def test_el_atajo_se_graba_con_la_tecla_fisica(pestana, ruta):
    # Ctrl+Shift+5 en un teclado español: Qt lo llama "Ctrl+Shift+%".
    ctrl_shift = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
    pulsar(pestana.atajo, Qt.Key.Key_Percent, ctrl_shift, 0x35)
    procesar_eventos(500)
    assert cargar_configuracion(ruta).control.atajo == "Ctrl+Shift+5"
    assert texto_de_secuencia(pestana.atajo.keySequence()) == "Ctrl+Shift+5"


def test_el_atajo_con_win_y_una_f(pestana, ruta):
    pulsar(pestana.atajo, Qt.Key.Key_F12, Qt.KeyboardModifier.MetaModifier, 0x7B)
    procesar_eventos(500)
    assert cargar_configuracion(ruta).control.atajo == "Win+F12"


def test_el_atajo_de_zona_se_cambia_y_se_quita(pestana, ruta):
    assert texto_de_secuencia(pestana.atajo_zona.keySequence()) == "F10"
    pestana.atajo_zona.setKeySequence(QKeySequence("Ctrl+Shift+Z"))
    pestana.atajo_zona.editingFinished.emit()
    procesar_eventos(400)
    control = cargar_configuracion(ruta).control
    assert (control.atajo, control.atajo_zona) == ("F9", "Ctrl+Shift+Z")
    pestana.boton_quitar_zona.click()
    procesar_eventos(400)
    assert cargar_configuracion(ruta).control.atajo_zona == ""
    assert pestana.atajo_zona.keySequence().isEmpty()


def test_salir_del_campo_de_zona_vacio_no_avisa(pestana):
    pestana.boton_quitar_zona.click()
    avisos = []
    pestana.aviso_atajo.connect(avisos.append)
    pestana.atajo_zona.editingFinished.emit()
    assert avisos == []


# ---- Asociar el perfil a la ventana del juego ----


def test_asociar_editar_y_quitar_la_ventana(app, tmp_path):
    juego = Ventana("Hades v1.2", "SDL_app")
    grupo = PanelVentanaJuego(elegir=lambda _padre, ventanas: ventanas[0], listar=lambda: [juego])
    try:
        grupo.mostrar(tmp_path, None)
        assert not grupo.boton_asociar.isEnabled()
        grupo.mostrar(tmp_path, "Hades")
        grupo.boton_asociar.click()
        assert leer_asociaciones(tmp_path) == {"Hades": juego}
        grupo.titulo.setText(" Hades ")
        grupo.titulo.editingFinished.emit()
        assert leer_asociaciones(tmp_path) == {"Hades": Ventana("Hades", "SDL_app")}
        grupo.titulo.setText("  ")
        grupo.titulo.editingFinished.emit()
        assert grupo.titulo.text() == "Hades"
        grupo.boton_quitar.click()
        assert leer_asociaciones(tmp_path) == {} and grupo.titulo.isHidden()
    finally:
        grupo.close()


def test_una_clase_que_cambia_en_cada_arranque_no_se_guarda(app, tmp_path):
    grupo = PanelVentanaJuego(lambda _p, ventanas: ventanas[0], lambda: [Ventana("Juego", "Afx:0040:3")])
    try:
        grupo.mostrar(tmp_path, "A")
        grupo.boton_asociar.click()
        assert leer_asociaciones(tmp_path) == {"A": Ventana("Juego", "")}
    finally:
        grupo.close()


def test_lee_la_ventana_de_otro_proceso_y_no_las_propias(app):
    propia = QLabel("x")
    propia.setWindowTitle("ventana-propia-de-prueba")
    codigo = (
        "import sys; from PySide6.QtWidgets import QApplication, QWidget; from PySide6.QtCore import QTimer;"
        "a = QApplication([]); v = QWidget(); v.setWindowTitle('ventana-ajena-ñ'); v.show();"
        "QTimer.singleShot(15000, a.quit); a.exec()"
    )
    ajeno = subprocess.Popen([sys.executable, "-c", codigo])
    try:
        propia.show()
        esperar_qt(
            lambda: "ventana-ajena-ñ" in [v.titulo for v in ventanas_abiertas()], milisegundos=10_000
        )
        titulos = [ventana.titulo for ventana in ventanas_abiertas()]
        assert "ventana-ajena-ñ" in titulos and "ventana-propia-de-prueba" not in titulos
    finally:
        ajeno.terminate()
        ajeno.wait()
        propia.close()


def test_esc_en_el_campo_del_atajo_no_graba_nada(pestana, ruta):
    from traductor.ui.menu.juego import CampoAtajo

    assert isinstance(pestana.atajo, CampoAtajo)
    avisos = []
    pestana.aviso_atajo.connect(avisos.append)
    pestana.show()
    pestana.atajo.setFocus()
    pulsar(pestana.atajo, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier, 0x1B)
    procesar_eventos(400)
    assert texto_de_secuencia(pestana.atajo.keySequence()) == "F9"
    assert avisos == [] and not pestana.atajo.hasFocus()
