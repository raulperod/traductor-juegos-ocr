"""Pruebas de la pestaña Traducción, con Qt real, un Ollama falso y traductores falsos."""

import sys
import time
from dataclasses import replace

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="solo en Windows")

from PySide6.QtWidgets import QAbstractSpinBox  # noqa: E402

from tests.ayudantes import CONFIG_VALIDA, escribir_config  # noqa: E402
from tests.conftest import esperar_qt, procesar_eventos  # noqa: E402
from tests.test_traduccion_ollama import ServidorOllamaFalso  # noqa: E402
from traductor.configuracion import LIMITES_OLLAMA, cargar_configuracion, guardar_valores  # noqa: E402
from traductor.traduccion import ErrorTraduccion  # noqa: E402
from traductor.ui.menu.escritor import EscritorConfig  # noqa: E402
from traductor.traduccion.glosario import leer_glosario  # noqa: E402
from traductor.ui.menu.traduccion import PestanaTraduccion, TrabajadorPrueba  # noqa: E402


class TraductorFalso:
    nombre = "falso"

    async def traducir(self, texto, contexto=(), hablante=""):
        return f"«{texto}» traducido"


class FabricaFalsa:
    """Anota la configuración con la que se crea cada traductor."""

    def __init__(self, error=None):
        self.configs = []
        self.error = error

    def __call__(self, config):
        self.configs.append(config)
        if self.error:
            raise ErrorTraduccion(self.error)
        return TraductorFalso()


@pytest.fixture
def falso():
    servidor = ServidorOllamaFalso()
    yield servidor
    servidor.cerrar()


@pytest.fixture
def ruta(tmp_path, falso):
    ruta = escribir_config(tmp_path, CONFIG_VALIDA)  # motor = "argos", modelo = "qwen2.5:7b"
    guardar_valores(ruta, {"ollama": {"url": falso.url}})
    return ruta


def crear_pestana(ruta, fabrica=None):
    escritor = EscritorConfig(ruta, retardo_ms=200)
    escritor.veces_guardando = []
    escritor.guardando.connect(lambda: escritor.veces_guardando.append(1))
    pestana = PestanaTraduccion(escritor, TrabajadorPrueba(fabrica or FabricaFalsa()))
    pestana.cargar(cargar_configuracion(ruta))
    return pestana


@pytest.fixture
def pestana(app, ruta):
    pestana = crear_pestana(ruta)
    yield pestana
    pestana.close()


def modelos_del_combo(pestana):
    return [pestana.modelo.itemData(i) for i in range(pestana.modelo.count())]


# ---- Trabajador (síncrono) ----


def test_prueba_rapida_sin_cache(ruta):
    fabrica = FabricaFalsa()
    config = cargar_configuracion(ruta)
    assert config.traduccion.cache is True

    traduccion, ms, motor = TrabajadorPrueba(fabrica).traducir(config, "Hello")

    assert (traduccion, motor) == ("«Hello» traducido", "falso")
    assert ms >= 0
    assert fabrica.configs[0].traduccion.cache is False
    assert fabrica.configs[0].ollama == config.ollama


def test_prueba_con_respaldo_agrega_el_motivo_una_vez(ruta):
    class ConRespaldo(TraductorFalso):
        nombre = "argos (respaldo: ollama/gemma2:9b no disponible)"
        motivo = "Ollama está cargando gemma2:9b en memoria"

    _, _, motor = TrabajadorPrueba(lambda config: ConRespaldo()).traducir(cargar_configuracion(ruta), "Hi")

    assert motor == "Argos (respaldo) · Ollama está cargando gemma2:9b en memoria"


# ---- Estado de Ollama ----


def test_estado_modelo_cargado(pestana, falso):
    falso.modelos = ["qwen2.5:7b", "gemma2:9b"]
    falso.cargados = ["qwen2.5:7b"]
    pestana.actualizar_estado()
    esperar_qt(lambda: pestana.estado_ollama.text() == "Listo, con el modelo cargado")
    assert modelos_del_combo(pestana) == ["gemma2:9b", "qwen2.5:7b"]
    assert pestana.modelo.currentData() == "qwen2.5:7b"


def test_estado_modelo_sin_cargar(pestana, falso):
    falso.cargados = []
    pestana.actualizar_estado()
    esperar_qt(lambda: pestana.estado_ollama.text() == "Listo. El modelo se carga con la primera línea")


def test_estado_modelo_no_descargado(pestana, falso):
    falso.modelos = ["gemma2:9b"]
    pestana.actualizar_estado()
    esperar_qt(lambda: "ollama pull qwen2.5:7b" in pestana.estado_ollama.text())
    assert pestana.estado_ollama.text().startswith("Falta el modelo. Instálalo con:")


def test_lista_de_modelos_incluye_el_actual_aunque_ollama_no_responda(pestana, falso):
    falso.cerrar()
    pestana.actualizar_estado()
    esperar_qt(lambda: pestana.estado_ollama.text().startswith("Ollama no responde"), milisegundos=5000)
    assert modelos_del_combo(pestana) == ["qwen2.5:7b"]


def test_estado_se_consulta_al_mostrar_la_pestana(pestana):
    pestana.show()
    esperar_qt(lambda: pestana.estado_ollama.text() == "Listo, con el modelo cargado")


def test_llenar_la_lista_no_escribe(pestana, falso, ruta):
    antes = ruta.read_text(encoding="utf-8")
    falso.modelos = ["gemma2:9b", "qwen2.5:7b"]
    pestana.actualizar_estado()
    esperar_qt(lambda: pestana.modelo.count() == 2)
    procesar_eventos(400)
    assert ruta.read_text(encoding="utf-8") == antes


# ---- Controles ----


def test_cargar_no_escribe(pestana, ruta):
    antes = ruta.read_text(encoding="utf-8")
    config = cargar_configuracion(ruta)
    pestana.cargar(replace(config, ollama=replace(config.ollama, contexto=12, variante="español de España")))
    procesar_eventos(400)
    assert pestana.contexto.value() == 12
    assert pestana.variante.text() == "español de España"
    assert pestana._escritor.veces_guardando == []
    assert ruta.read_text(encoding="utf-8") == antes


def test_cambiar_motor_escribe_y_pliega_ollama(pestana, ruta):
    # Con Argos, los ajustes de Ollama no se muestran (en gris no se leían).
    assert pestana.grupo_ollama.isHidden()  # CONFIG_VALIDA: "argos"
    pestana.motor.setCurrentIndex(pestana.motor.findData("ollama"))
    assert not pestana.grupo_ollama.isHidden()
    procesar_eventos(500)
    assert cargar_configuracion(ruta).traduccion.motor == "ollama"

    pestana.motor.setCurrentIndex(pestana.motor.findData("argos"))
    assert pestana.grupo_ollama.isHidden()


def test_cambiar_controles_de_ollama_escribe(pestana, ruta):
    pestana.temperatura.setValue(0.7)
    pestana.cache.setChecked(False)
    pestana.guardar_historial.setChecked(True)
    pestana.variante.setText("  español rioplatense ")
    pestana.variante.editingFinished.emit()
    procesar_eventos(500)
    config = cargar_configuracion(ruta)
    assert config.ollama.temperatura == 0.7
    assert config.traduccion.cache is False
    assert config.traduccion.guardar_historial is True
    assert config.ollama.variante == "español rioplatense"


def test_variante_vacia_no_se_escribe(pestana, ruta):
    pestana.variante.setText("   ")
    pestana.variante.editingFinished.emit()
    procesar_eventos(400)
    assert cargar_configuracion(ruta).ollama.variante == "español latinoamericano neutro"
    assert pestana.variante.text() == "español latinoamericano neutro"


def test_limites_de_los_controles_son_los_de_la_configuracion(pestana):
    for clave, (minimo, maximo) in LIMITES_OLLAMA.items():
        control = getattr(pestana, clave)
        assert (control.minimum(), control.maximum()) == (minimo, maximo), clave


def test_spinbox_no_escribe_mientras_se_teclea(pestana):
    spinboxes = pestana.findChildren(QAbstractSpinBox)
    assert len(spinboxes) == 4
    assert all(spinbox.keyboardTracking() is False for spinbox in spinboxes)


# ---- Prueba rápida ----


def test_prueba_rapida_muestra_traduccion_motor_y_tiempo(app, ruta):
    pestana = crear_pestana(ruta)
    try:
        pestana.texto_prueba.setText("Welcome!")
        pestana.boton_probar.click()
        assert not pestana.boton_probar.isEnabled()  # una prueba a la vez
        esperar_qt(lambda: pestana.resultado_prueba.text() == "«Welcome!» traducido")
        assert pestana.detalle_prueba.text().startswith("falso · ")
        assert pestana.detalle_prueba.text().endswith(" ms")
        assert pestana.boton_probar.isEnabled()
    finally:
        pestana.close()


def test_prueba_rapida_error_se_muestra(app, ruta):
    pestana = crear_pestana(ruta, FabricaFalsa(error="Falta el modelo de Argos"))
    try:
        pestana.texto_prueba.setText("Welcome!")
        pestana.boton_probar.click()
        esperar_qt(lambda: pestana.resultado_prueba.text() == "Falta el modelo de Argos")
        assert pestana.resultado_prueba.property("tono") == "error"
        assert pestana.boton_probar.isEnabled()
    finally:
        pestana.close()


def test_prueba_rapida_usa_los_cambios_aun_sin_escribir(app, ruta):
    fabrica = FabricaFalsa()
    pestana = crear_pestana(ruta, fabrica)
    try:
        pestana.motor.setCurrentIndex(pestana.motor.findData("ollama"))
        pestana.texto_prueba.setText("Hi")
        pestana.boton_probar.click()  # antes de los 200 ms del escritor
        esperar_qt(lambda: fabrica.configs)
        assert fabrica.configs[0].traduccion.motor == "ollama"
    finally:
        pestana.close()


def test_prueba_rapida_texto_vacio_no_traduce(app, ruta):
    fabrica = FabricaFalsa()
    pestana = crear_pestana(ruta, fabrica)
    try:
        pestana.texto_prueba.setText("   ")
        pestana.boton_probar.click()
        procesar_eventos(200)
        assert fabrica.configs == []
    finally:
        pestana.close()


def test_consultas_pedidas_durante_otra_se_juntan_en_una(app, ruta):
    pedidos = []

    class OllamaLento:
        def __init__(self, config):
            self.modelo = config.modelo
            pedidos.append(config.modelo)

        def listar_modelos(self):
            time.sleep(0.3)
            return [self.modelo]

        def modelo_instalado(self, modelos):
            return True

        def modelo_cargado(self):
            return True

    escritor = EscritorConfig(ruta)
    pestana = PestanaTraduccion(escritor, TrabajadorPrueba(FabricaFalsa()), crear_ollama=OllamaLento)
    pestana.cargar(cargar_configuracion(ruta))
    try:
        for _ in range(4):
            pestana.actualizar_estado()  # p. ej., "Actualizar" varias veces
        esperar_qt(lambda: len(pedidos) == 2)
        esperar_qt(lambda: pestana.estado_ollama.text() == "Listo, con el modelo cargado")
        procesar_eventos(500)
        # Una en curso y una más al terminar; nunca una cola de consultas.
        assert len(pedidos) == 2
    finally:
        pestana.close()


def etiquetas(widget):
    from PySide6.QtWidgets import QLabel

    return {etiqueta.text() for etiqueta in widget.findChildren(QLabel)}


def test_los_textos_hablan_como_el_jugador(pestana):
    assert pestana.boton_probar.text() == "Probar"  # "Traducir" es el botón de la barrita
    textos = etiquetas(pestana)
    assert {"Creatividad", "Pasar a Argos tras", "Volver a Ollama tras"} <= textos
    assert not {"Temperatura", "Espera máx.", "Reintento"} & textos


# ---- Glosario ----


def test_el_glosario_se_guarda_al_completar_la_fila(pestana, ruta):
    archivo = ruta.parent / "glosario.json"
    glosario = pestana.glosario
    glosario.boton_agregar.click()
    glosario.tabla.item(0, 0).setText("  Whiterun ")
    assert not archivo.exists()
    assert "Falta" in glosario.aviso.text()
    glosario.tabla.item(0, 1).setText("Carrera Blanca")
    assert leer_glosario(archivo) == {"Whiterun": "Carrera Blanca"}
    assert "Falta" not in glosario.aviso.text()

    glosario.tabla.selectRow(0)
    glosario.boton_quitar.click()
    assert leer_glosario(archivo) == {}


def test_un_termino_repetido_se_avisa_y_vale_el_ultimo(pestana, ruta):
    pestana.glosario.agregar("Ash", "Ceniza")
    pestana.glosario.agregar("Ash", "Ash")
    assert "repetido" in pestana.glosario.aviso.text()
    assert leer_glosario(ruta.parent / "glosario.json") == {"Ash": "Ash"}


def test_un_glosario_danado_no_se_pisa(ruta, app):
    archivo = ruta.parent / "glosario.json"
    archivo.write_text("{", encoding="utf-8")
    pestana = crear_pestana(ruta)
    assert not pestana.glosario.tabla.isEnabled() and not pestana.glosario.boton_agregar.isEnabled()
    assert "glosario" in pestana.glosario.aviso.text()
    assert archivo.read_text(encoding="utf-8") == "{"
    pestana.close()


def test_el_glosario_solo_se_ve_con_ollama(pestana):
    assert pestana.glosario.isHidden()  # CONFIG_VALIDA: argos
    pestana.motor.setCurrentIndex(pestana.motor.findData("ollama"))
    assert not pestana.glosario.isHidden()


def test_recargar_no_borra_una_fila_a_medio_escribir(pestana, ruta):
    pestana.glosario.boton_agregar.click()
    pestana.glosario.tabla.item(0, 0).setText("Whiterun")
    pestana.cargar(cargar_configuracion(ruta))
    assert pestana.glosario.tabla.item(0, 0).text() == "Whiterun"
