"""Pruebas de la barra de perfiles del menú, con Qt real y diálogos falsos."""

import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="solo en Windows")

from traductor.ui.menu.perfiles import SIN_PERFIL, BarraPerfiles  # noqa: E402


class Dialogos:
    """Respuestas preparadas para los diálogos; anota qué se preguntó."""

    def __init__(self, nombres=(), confirmaciones=()):
        self.nombres = list(nombres)
        self.confirmaciones = list(confirmaciones)
        self.preguntas = []

    def pedir_nombre(self, padre, titulo, inicial):
        self.preguntas.append((titulo, inicial))
        return self.nombres.pop(0)

    def confirmar(self, padre, nombre):
        self.preguntas.append(("borrar", nombre))
        return self.confirmaciones.pop(0)


def crear(dialogos: Dialogos) -> BarraPerfiles:
    return BarraPerfiles(pedir_nombre=dialogos.pedir_nombre, confirmar_borrado=dialogos.confirmar)


@pytest.fixture
def barra(app):
    barra = crear(Dialogos())
    yield barra
    barra.close()


def test_mostrar_no_emite_y_deshabilita_sin_perfil(barra):
    pedidos = []
    barra.cambio_pedido.connect(pedidos.append)
    barra.mostrar(["A", "B"], None)
    assert [barra.lista.itemText(i) for i in range(barra.lista.count())] == [SIN_PERFIL, "A", "B"]
    assert barra.lista.currentData() is None
    assert not barra.boton_renombrar.isEnabled() and not barra.boton_borrar.isEnabled()
    barra.mostrar(["A", "B"], "B")
    assert barra.lista.currentData() == "B"
    assert barra.boton_renombrar.isEnabled() and barra.boton_borrar.isEnabled()
    assert pedidos == []


def test_elegir_emite_el_cambio(barra):
    barra.mostrar(["A", "B"], "A")
    pedidos = []
    barra.cambio_pedido.connect(pedidos.append)
    barra.lista.setCurrentIndex(barra.lista.findData("B"))
    barra.lista.setCurrentIndex(0)
    assert pedidos == ["B", None]


def test_nuevo_renombrar_y_borrar_usan_los_dialogos(app):
    dialogos = Dialogos(nombres=["Nuevo", "Otro"], confirmaciones=[True, False])
    barra = crear(dialogos)
    try:
        barra.mostrar(["A"], "A")
        nuevos, renombres, borrados = [], [], []
        barra.nuevo_pedido.connect(nuevos.append)
        barra.renombrar_pedido.connect(lambda viejo, nuevo: renombres.append((viejo, nuevo)))
        barra.borrar_pedido.connect(borrados.append)
        barra.boton_nuevo.click()
        barra.boton_renombrar.click()
        barra.boton_borrar.click()
        barra.boton_borrar.click()  # esta vez no se confirma
        assert nuevos == ["Nuevo"]
        assert renombres == [("A", "Otro")]
        assert borrados == ["A"]
        assert dialogos.preguntas[:2] == [("Nuevo perfil", ""), ("Renombrar perfil", "A")]
    finally:
        barra.close()


def test_cancelar_el_dialogo_no_pide_nada(app):
    barra = crear(Dialogos(nombres=[None, None]))
    try:
        barra.mostrar(["A"], "A")
        pedidos = []
        barra.nuevo_pedido.connect(pedidos.append)
        barra.renombrar_pedido.connect(lambda *args: pedidos.append(args))
        barra.boton_nuevo.click()
        barra.boton_renombrar.click()
        assert pedidos == []
    finally:
        barra.close()


@pytest.mark.parametrize("abrir", ["nombre", "confirmacion"])
def test_los_dialogos_se_excluyen_de_la_captura(app, abrir):
    # Pueden quedar sobre la región: en modo automático el OCR los leería.
    import ctypes
    from ctypes import wintypes

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from traductor.ui.menu.perfiles import confirmar_con_dialogo, pedir_nombre_con_dialogo
    from traductor.ui.overlay import WDA_EXCLUDEFROMCAPTURE

    afinidades = []

    def revisar_y_cerrar():
        dialogo = QApplication.activeModalWidget()
        afinidad = wintypes.DWORD()
        ctypes.windll.user32.GetWindowDisplayAffinity(int(dialogo.winId()), ctypes.byref(afinidad))
        afinidades.append(afinidad.value)
        dialogo.reject()

    QTimer.singleShot(200, revisar_y_cerrar)
    if abrir == "nombre":
        assert pedir_nombre_con_dialogo(None, "Nuevo perfil", "") is None
    else:
        assert confirmar_con_dialogo(None, "A") is False
    assert afinidades == [WDA_EXCLUDEFROMCAPTURE]


def test_la_rueda_no_cambia_de_perfil(barra):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication

    barra.mostrar(["A", "B"], "A")
    barra.show()
    pedidos = []
    barra.cambio_pedido.connect(pedidos.append)
    rueda = QWheelEvent(
        QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, -120), Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False,
    )
    QApplication.sendEvent(barra.lista, rueda)
    assert pedidos == [] and barra.lista.currentData() == "A"


def test_los_dialogos_reales_devuelven_lo_aceptado(app):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox

    from traductor.ui.menu.perfiles import confirmar_con_dialogo, pedir_nombre_con_dialogo

    def escribir_y_aceptar():
        dialogo = QApplication.activeModalWidget()
        dialogo.setTextValue("Hollow Knight")
        dialogo.accept()

    QTimer.singleShot(200, escribir_y_aceptar)
    assert pedir_nombre_con_dialogo(None, "Nuevo perfil", "") == "Hollow Knight"

    def confirmar():
        dialogo = QApplication.activeModalWidget()
        dialogo.button(QMessageBox.StandardButton.Yes).click()

    QTimer.singleShot(200, confirmar)
    assert confirmar_con_dialogo(None, "A") is True
