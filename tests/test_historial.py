"""Historial guardado: la base, lo que el servidor guarda en ella y su API."""

import csv
import io
import sqlite3

import pytest
from fastapi.testclient import TestClient

from tests.ayudantes import CONFIG_VALIDA, escribir_config
from tests.test_servidor import FuenteControlada, TraductorFalso, dialogo, esperar
from traductor.canal import CanalDialogos
from traductor.configuracion import cargar_configuracion, guardar_valores
from traductor.en_vivo import ReferenciaTraductor
from traductor.historial import ErrorHistorial, Historial, a_csv, a_texto
from traductor.servidor import NOMBRES_LOCALES, Recarga, crear_app
from traductor.vigilancia import VigilanteConfiguracion


@pytest.fixture
def historial(tmp_path):
    return Historial(tmp_path / "cache" / "historial.sqlite")


def originales(lineas):
    return [linea.original for linea in lineas]


# ---- La base ----


def test_leer_sin_archivo_no_lo_crea(historial):
    assert historial.buscar() == [] and historial.perfiles() == {}
    assert historial.borrar() == 0
    assert not historial.ruta.exists()


def test_busca_en_los_dos_idiomas_sin_mayusculas_ni_acentos(historial):
    historial.guardar("A", "The King is dead.", "El rey murió.")
    historial.guardar("A", "100% sure", "Segurísimo")
    assert originales(historial.buscar("king")) == ["The King is dead."]
    assert originales(historial.buscar("MURIO")) == ["The King is dead."]
    assert originales(historial.buscar("%")) == ["100% sure"]
    assert historial.buscar("dead. el") == []  # no junta un idioma con el otro


def test_filtra_por_juego_y_pagina_de_lo_mas_nuevo_a_lo_mas_viejo(historial):
    for numero in range(5):
        historial.guardar("A" if numero % 2 else "", f"L{numero}", "x")
    assert originales(historial.buscar(limite=2)) == ["L4", "L3"]
    ultima = historial.buscar(limite=2)[-1]
    assert originales(historial.buscar(antes=ultima.id, limite=2)) == ["L2", "L1"]
    assert originales(historial.buscar(perfil="")) == ["L4", "L2", "L0"]
    assert historial.perfiles() == {"": 3, "A": 2}


def test_borrar_un_juego_no_toca_los_otros_ni_deja_el_texto_en_el_archivo(historial):
    historial.guardar("A", "secreto-uno", "x")
    historial.guardar("B", "queda-dos", "x")
    assert historial.borrar("A") == 1
    assert originales(historial.buscar()) == ["queda-dos"]
    assert b"secreto-uno" not in historial.ruta.read_bytes()
    assert historial.borrar() == 1


def test_una_linea_borrada_no_vuelve_al_cambiarla(historial):
    fila = historial.guardar("A", "Hi", "Hola")
    historial.borrar()
    nueva = historial.guardar("A", "Bye", "Adiós")
    historial.cambiar(fila, "Hi", "Buenas")
    assert nueva != fila and originales(historial.buscar()) == ["Bye"]


def test_un_archivo_danado_da_un_error_claro(historial):
    historial.ruta.parent.mkdir()
    historial.ruta.write_bytes(b"esto no es sqlite" * 100)
    with pytest.raises(ErrorHistorial, match="historial"):
        historial.buscar()


def test_exportar(historial):
    historial.guardar("Juego", "- Who?", "-¿Quién?", "Triss")
    historial.guardar("", 'Say "hi", now', "=Hola")
    lineas = historial.buscar(limite=None)[::-1]
    filas = list(csv.reader(io.StringIO(a_csv(lineas))))
    assert filas[0] == ["Fecha", "Juego", "Personaje", "Original", "Traducción"]
    # Excel tomaría como fórmula lo que empieza con -, =, + o @.
    assert filas[1][1:] == ["Juego", "Triss", "'- Who?", "'-¿Quién?"]
    assert filas[2][3:] == ['Say "hi", now', "'=Hola"]
    assert "- Who?\n-¿Quién?\n" in a_texto(lineas)


# ---- El servidor ----


@pytest.fixture
def ruta(tmp_path):
    return escribir_config(tmp_path, CONFIG_VALIDA)


class Servidor:
    def __init__(self, ruta, nombres_host=None):
        config = cargar_configuracion(ruta)
        self.historial = Historial(config.traduccion.ruta_historial)
        self.canal, self.fuente = CanalDialogos(limite=10), FuenteControlada()
        self.recarga = Recarga(
            VigilanteConfiguracion(ruta), config, lambda _config: TraductorFalso(), lambda _config: None
        )
        referencia = ReferenciaTraductor(TraductorFalso(), 0)
        self.app = crear_app(self.canal, self.fuente, referencia, nombres_host, self.recarga)

    def lineas(self):
        return [(linea.perfil, linea.original, linea.traduccion) for linea in self.historial.buscar()]


def encender(ruta, perfil="Juego"):
    guardar_valores(ruta, {"traduccion": {"guardar_historial": True}, "perfil": {"activo": perfil}})


def test_apagado_de_fabrica_no_guarda(ruta):
    servidor = Servidor(ruta)
    with TestClient(servidor.app):
        servidor.fuente.poner(dialogo("Hello"))
        esperar(lambda: servidor.canal.entradas and servidor.canal.entradas[0].traduccion)
    assert not servidor.historial.ruta.exists()


def test_guarda_lo_traducido_con_su_juego(ruta):
    encender(ruta)
    servidor = Servidor(ruta)
    with TestClient(servidor.app):
        servidor.fuente.poner(dialogo("falla"))
        servidor.fuente.poner(dialogo("Hello"))
        esperar(lambda: servidor.lineas() == [("Juego", "Hello", "ES:Hello")])


def test_una_ampliacion_y_una_correccion_cambian_la_misma_linea(ruta):
    encender(ruta)
    servidor = Servidor(ruta)
    with TestClient(servidor.app):
        servidor.fuente.poner(dialogo("Hello"))
        esperar(lambda: servidor.lineas())
        servidor.fuente.poner(dialogo("Hello there", amplia_anterior=True))
        esperar(lambda: servidor.lineas() == [("Juego", "Hello there", "ES:Hello there")])
        servidor.canal.corregir(servidor.canal.entradas[-1].id, "Qué tal")
        esperar(lambda: servidor.lineas() == [("Juego", "Hello there", "Qué tal")])


def test_se_enciende_sin_reiniciar(ruta):
    servidor = Servidor(ruta)
    with TestClient(servidor.app):
        encender(ruta, "Otro")
        esperar(lambda: servidor.recarga.config.traduccion.guardar_historial)
        servidor.fuente.poner(dialogo("Hello"))
        esperar(lambda: servidor.lineas() == [("Otro", "Hello", "ES:Hello")])


def test_una_falla_al_guardar_no_detiene_nada_ni_escribe_el_dialogo_en_el_registro(ruta, caplog):
    encender(ruta)
    servidor = Servidor(ruta)
    servidor.historial.ruta.mkdir(parents=True)  # no se puede abrir como archivo
    with TestClient(servidor.app):
        servidor.fuente.poner(dialogo("palabra-privada"))
        esperar(lambda: "historial" in caplog.text)
        servidor.fuente.poner(dialogo("Bye"))
        esperar(lambda: servidor.canal.entradas[-1].traduccion == "ES:Bye")
    assert "palabra-privada" not in caplog.text


def test_api_busca_pagina_y_borra(ruta):
    servidor = Servidor(ruta)
    for numero in range(120):
        servidor.historial.guardar("A" if numero < 5 else "B", f"Line {numero}", "x")
    with TestClient(servidor.app) as cliente:
        datos = cliente.get("/api/historial").json()
        assert (datos["activo"], len(datos["lineas"]), datos["hay_mas"]) == (False, 100, True)
        assert datos["perfiles"] == [{"nombre": "A", "lineas": 5}, {"nombre": "B", "lineas": 115}]
        resto = cliente.get("/api/historial", params={"antes": datos["lineas"][-1]["id"]}).json()
        assert (len(resto["lineas"]), resto["hay_mas"]) == (20, False)
        de_a = cliente.get("/api/historial", params={"perfil": "A", "texto": "line 3"}).json()
        assert [linea["original"] for linea in de_a["lineas"]] == ["Line 3"]
        assert cliente.delete("/api/historial", params={"perfil": "A"}).json() == {"borradas": 5}
        assert cliente.delete("/api/historial").json() == {"borradas": 115}


def test_api_exporta_en_orden_con_el_filtro(ruta):
    servidor = Servidor(ruta)
    for texto in ("One", "Two", "Other"):
        servidor.historial.guardar("A", texto, "ñ")
    with TestClient(servidor.app) as cliente:
        respuesta = cliente.get("/api/historial/exportar", params={"formato": "csv", "texto": "o"})
        assert respuesta.content.startswith(b"\xef\xbb\xbf")  # sin BOM, Excel rompe los acentos
        assert ".csv" in respuesta.headers["content-disposition"]
        assert respuesta.text.index("One") < respuesta.text.index("Two") < respuesta.text.index("Other")
        assert "attachment" in respuesta.headers["content-disposition"]
        assert cliente.get("/api/historial/exportar", params={"formato": "exe"}).status_code == 422


def test_api_rechaza_a_otros_sitios(ruta):
    servidor = Servidor(ruta, NOMBRES_LOCALES)
    servidor.historial.guardar("A", "Hi", "Hola")
    with TestClient(servidor.app, base_url="http://127.0.0.1:8765") as cliente:
        assert cliente.get("/api/historial").status_code == 200
        # DNS rebinding: un GET de la misma página no trae Origin, así que cuenta el Host.
        ajeno = {"host": "malo.example:8765"}
        assert cliente.get("/api/historial", headers=ajeno).status_code == 403
        assert cliente.get("/api/historial/exportar?formato=txt", headers=ajeno).status_code == 403
        otro_origen = {"origin": "http://malo.example"}
        assert cliente.delete("/api/historial", headers=otro_origen).status_code == 403
        propio = {"origin": "http://127.0.0.1:8765"}
        assert cliente.delete("/api/historial", headers=propio).status_code == 200


def test_api_informa_un_archivo_danado(ruta):
    servidor = Servidor(ruta)
    servidor.historial.ruta.parent.mkdir(parents=True, exist_ok=True)
    servidor.historial.ruta.write_bytes(b"roto" * 500)
    with TestClient(servidor.app) as cliente:
        respuesta = cliente.get("/api/historial")
        assert respuesta.status_code == 500 and "historial" in respuesta.json()["detail"]


def test_sirve_la_pagina_del_historial(ruta):
    with TestClient(Servidor(ruta).app) as cliente:
        assert "historial.js" in cliente.get("/historial.html").text
        assert cliente.get("/historial.js").status_code == 200


def test_un_historial_anterior_gana_la_columna_del_personaje(historial):
    historial.ruta.parent.mkdir()
    with sqlite3.connect(historial.ruta) as conexion:
        conexion.execute(
            "CREATE TABLE lineas (id INTEGER PRIMARY KEY AUTOINCREMENT, fecha TEXT NOT NULL, "
            "perfil TEXT NOT NULL, original TEXT NOT NULL, traduccion TEXT NOT NULL)"
        )
        conexion.execute("INSERT INTO lineas VALUES (1, '2026-12-23 10:00:00', 'A', 'Hi', 'Hola')")
    conexion.close()
    historial.guardar("A", "Bye", "Adiós", "Triss")
    assert [linea.hablante for linea in historial.buscar()] == ["Triss", ""]
    assert originales(historial.buscar("triss")) == ["Bye"]
