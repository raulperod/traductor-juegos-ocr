import pytest

from traductor.traduccion.base import LineaContexto
from traductor.canal import CanalDialogos


def vaciar(cola) -> list[dict]:
    mensajes = []
    while not cola.empty():
        mensajes.append(cola.get_nowait())
    return mensajes


@pytest.fixture
def canal():
    return CanalDialogos(limite=3, obtener_hora=lambda: "12:00:00")


def test_al_suscribirse_recibe_estado_e_historial(canal):
    canal.publicar_dialogo("Hello")
    mensajes = vaciar(canal.suscribir())
    assert [mensaje["tipo"] for mensaje in mensajes] == ["estado", "historial"]
    assert mensajes[1]["limite"] == 3
    assert mensajes[1]["entradas"] == [
        {"id": 1, "original": "Hello", "hora": "12:00:00", "traduccion": None, "error": None, "corregida": False, "hablante": ""}
    ]


def test_dialogo_nuevo_llega_a_todos_los_clientes(canal):
    clientes = [canal.suscribir(), canal.suscribir()]
    for cliente in clientes:
        vaciar(cliente)
    canal.publicar_dialogo("Hello")
    for cliente in clientes:
        assert vaciar(cliente) == [
            {
                "tipo": "dialogo",
                "id": 1,
                "original": "Hello",
                "hora": "12:00:00",
                "traduccion": None,
                "error": None,
                "corregida": False,
                "hablante": "",
                "reemplaza": None,
            }
        ]
    assert canal.cantidad_clientes == 2


def test_desuscribir_deja_de_enviar(canal):
    cliente = canal.suscribir()
    canal.desuscribir(cliente)
    vaciar(cliente)
    canal.publicar_dialogo("Hello")
    assert vaciar(cliente) == []
    assert canal.cantidad_clientes == 0


def test_ampliacion_reemplaza_la_ultima_entrada(canal):
    canal.publicar_dialogo("Hello")
    cliente = canal.suscribir()
    vaciar(cliente)
    entrada = canal.publicar_dialogo("Hello there, friend", amplia_anterior=True)
    assert vaciar(cliente)[0]["reemplaza"] == 1
    assert [e.id for e in canal.entradas] == [entrada.id] == [2]


def test_ampliacion_sin_entradas_previas_es_un_dialogo_normal(canal):
    canal.publicar_dialogo("Hello", amplia_anterior=True)
    assert [e.original for e in canal.entradas] == ["Hello"]


def test_limite_descarta_las_entradas_mas_viejas(canal):
    for texto in ["uno", "dos", "tres", "cuatro"]:
        canal.publicar_dialogo(texto)
    assert [e.original for e in canal.entradas] == ["dos", "tres", "cuatro"]


def test_traduccion_completa_la_entrada_y_se_difunde(canal):
    entrada = canal.publicar_dialogo("Hello")
    cliente = canal.suscribir()
    vaciar(cliente)
    assert canal.pendiente(entrada.id) == "Hello"
    canal.publicar_traduccion(entrada.id, "Hola")
    assert vaciar(cliente) == [
        {"tipo": "traduccion", "id": 1, "traduccion": "Hola", "error": None, "corregida": False}
    ]
    assert canal.entradas[0].traduccion == "Hola"
    assert canal.pendiente(entrada.id) is None


def test_error_de_traduccion(canal):
    entrada = canal.publicar_dialogo("Hello")
    canal.publicar_traduccion(entrada.id, None, error="motor caído")
    assert canal.entradas[0].error == "motor caído"
    assert canal.pendiente(entrada.id) is None


def test_traduccion_de_entrada_reemplazada_se_ignora(canal):
    vieja = canal.publicar_dialogo("Hello")
    canal.publicar_dialogo("Hello there, friend", amplia_anterior=True)
    cliente = canal.suscribir()
    vaciar(cliente)
    assert canal.pendiente(vieja.id) is None
    canal.publicar_traduccion(vieja.id, "Hola")
    assert vaciar(cliente) == []


def test_contexto_para_devuelve_las_ultimas_traducidas_anteriores():
    canal = CanalDialogos(limite=10)
    for numero in range(1, 6):
        entrada = canal.publicar_dialogo(f"line {numero}")
        if numero != 3:  # la 3 quedó sin traducir
            canal.publicar_traduccion(entrada.id, f"línea {numero}")
    contexto = canal.contexto_para(5, cantidad=2)
    assert [(linea.original, linea.traduccion) for linea in contexto] == [
        ("line 2", "línea 2"),
        ("line 4", "línea 4"),
    ]
    assert canal.contexto_para(5, cantidad=0) == []
    assert canal.contexto_para(1, cantidad=5) == []


def test_actualizar_estado_sin_cambios_no_difunde(canal):
    canal.actualizar_estado(motor="argos")
    cliente = canal.suscribir()
    vaciar(cliente)
    canal.actualizar_estado(motor="argos")
    assert vaciar(cliente) == []


def test_actualizar_estado_combina_y_difunde(canal):
    cliente = canal.suscribir()
    vaciar(cliente)
    canal.actualizar_estado(motor="argos")
    canal.actualizar_estado(capturando=True)
    ultimo = vaciar(cliente)[-1]
    assert ultimo == {
        "tipo": "estado",
        "capturando": True,
        "motor": "argos",
        "error": None,
        "dialogo_visible": False,
        "config_aplicada": None,
        "config_error": None,
        "config_aviso": None,
        "ocr_aviso": None,
        "error_desde": None,
        "modo": "automatico",
        "leyendo": False,
        "atajo": None,
    }
    assert vaciar(canal.suscribir())[0] == ultimo


def test_visibilidad_del_dialogo(canal):
    cliente = canal.suscribir()
    assert vaciar(cliente)[0]["dialogo_visible"] is False
    canal.publicar_dialogo("Hello")
    assert [m["tipo"] for m in vaciar(cliente)] == ["dialogo"]  # ya implica visible
    assert vaciar(canal.suscribir())[0]["dialogo_visible"] is True

    canal.publicar_fin_dialogo()
    assert vaciar(cliente) == [
        {
            "tipo": "estado",
            "capturando": False,
            "motor": None,
            "error": None,
            "dialogo_visible": False,
            "config_aplicada": None,
            "config_error": None,
            "config_aviso": None,
            "ocr_aviso": None,
            "error_desde": None,
            "modo": "automatico",
            "leyendo": False,
            "atajo": None,
        }
    ]
    canal.publicar_fin_dialogo()  # sin cambios: no se repite
    assert vaciar(cliente) == []


def test_estado_devuelve_una_copia(canal):
    canal.actualizar_estado(motor="argos")
    estado = canal.estado
    estado["motor"] = "otro"
    assert canal.estado["motor"] == "argos"
    assert canal.estado["config_error"] is None


def test_reintentar_una_linea_fallida(canal):
    cliente = canal.suscribir()
    entrada = canal.publicar_dialogo("Hello")
    canal.publicar_traduccion(entrada.id, None, error="Ollama no respondió")
    vaciar(cliente)
    assert canal.reintentar(entrada.id) is True
    assert canal.pendiente(entrada.id) == "Hello"
    assert vaciar(cliente) == [{"tipo": "traduccion", "id": entrada.id, "traduccion": None, "error": None, "corregida": False}]


def test_solo_se_reintenta_una_linea_fallida_que_existe(canal):
    entrada = canal.publicar_dialogo("Hello")
    assert canal.reintentar(entrada.id) is False  # todavía sin traducir
    canal.publicar_traduccion(entrada.id, "Hola")
    assert canal.reintentar(entrada.id) is False  # traducida bien
    assert canal.reintentar(999) is False


# ---- Corregir y traducir otra vez ----


def test_corregir_una_linea(canal):
    cliente = canal.suscribir()
    entrada = canal.publicar_dialogo("Hold on.")
    canal.publicar_traduccion(entrada.id, "Agárrate.")
    vaciar(cliente)
    assert canal.original_de(entrada.id) == "Hold on."
    assert canal.original_de(999) is None
    canal.corregir(entrada.id, "Espera.")
    assert vaciar(cliente) == [
        {"tipo": "traduccion", "id": entrada.id, "traduccion": "Espera.", "error": None, "corregida": True}
    ]
    assert canal.contexto_para(entrada.id + 1, 3) == [LineaContexto("Hold on.", "Espera.")]


def test_una_traduccion_que_llega_tarde_no_pisa_la_correccion(canal):
    entrada = canal.publicar_dialogo("Hold on.")
    canal.corregir(entrada.id, "Espera.")
    assert canal.publicar_traduccion(entrada.id, "Agárrate.") is False
    assert canal.entradas[0].traduccion == "Espera." and canal.entradas[0].corregida


def test_traducir_otra_vez_deja_la_linea_pendiente(canal):
    entrada = canal.publicar_dialogo("Hold on.")
    canal.corregir(entrada.id, "Espera.")
    assert canal.pedir_otra_vez(entrada.id) is True
    assert canal.pendiente(entrada.id) == "Hold on."
    assert canal.es_otra_vez(entrada.id)
    assert canal.publicar_traduccion(entrada.id, "Aguarda.") is True
    assert not canal.es_otra_vez(entrada.id)
    assert canal.entradas[0].corregida is False


def test_solo_se_traduce_otra_vez_una_linea_ya_traducida(canal):
    entrada = canal.publicar_dialogo("Hello")
    assert canal.pedir_otra_vez(entrada.id) is False  # se está traduciendo
    canal.publicar_traduccion(entrada.id, None, error="Ollama no respondió")
    assert canal.pedir_otra_vez(entrada.id) is False  # para eso está reintentar
    assert canal.pedir_otra_vez(999) is False


def test_si_la_otra_version_falla_vuelve_la_anterior_con_un_aviso(canal):
    cliente = canal.suscribir()
    entrada = canal.publicar_dialogo("Hold on.")
    canal.corregir(entrada.id, "Espera.")
    canal.pedir_otra_vez(entrada.id)
    vaciar(cliente)
    canal.devolver_anterior(entrada.id, "No se pudo")
    assert vaciar(cliente) == [
        {"tipo": "traduccion", "id": entrada.id, "traduccion": "Espera.", "error": None, "corregida": True},
        {"tipo": "aviso_linea", "id": entrada.id, "texto": "No se pudo"},
    ]


def test_corregir_mientras_se_traduce_otra_vez_gana_la_correccion(canal):
    entrada = canal.publicar_dialogo("Hold on.")
    canal.publicar_traduccion(entrada.id, "Agárrate.")
    canal.pedir_otra_vez(entrada.id)
    canal.corregir(entrada.id, "Espera.")
    canal.devolver_anterior(entrada.id, "No se pudo")
    assert canal.publicar_traduccion(entrada.id, "Aguarda.") is False
    assert canal.entradas[0].traduccion == "Espera."


def test_opciones_conservan_su_traduccion_y_se_mandan_al_conectar():
    canal = CanalDialogos(limite=5)
    canal.publicar_opciones(("Yes.", "Goodbye."))
    canal.traducir_opcion("Yes.", "Sí.")
    canal.traducir_opcion("No está", "x")
    canal.publicar_opciones(("Yes.", "Wait."))
    assert canal.opcion_pendiente() == "Wait."
    cliente = canal.suscribir()
    assert vaciar(cliente)[-1] == {
        "tipo": "opciones",
        "opciones": [
            {"original": "Yes.", "traduccion": "Sí.", "error": None},
            {"original": "Wait.", "traduccion": None, "error": None},
        ],
    }
    canal.publicar_opciones(("Yes.", "Wait."))
    assert vaciar(cliente) == []  # sin cambios no se difunde
    canal.publicar_opciones(())
    assert vaciar(cliente) == [{"tipo": "opciones", "opciones": []}]


def test_el_estado_dice_desde_cuando_hay_un_error():
    horas = iter(("21:30:00", "21:45:00", "22:00:00"))
    canal = CanalDialogos(limite=5, obtener_hora=lambda: next(horas))
    canal.actualizar_estado(error="falla")
    canal.actualizar_estado(error="falla otra cosa", capturando=False)
    assert canal.estado["error_desde"] == "21:30:00"  # sigue siendo la misma interrupción
    canal.actualizar_estado(error=None)
    assert canal.estado["error_desde"] is None
    canal.actualizar_estado(error="falla")
    assert canal.estado["error_desde"] == "21:45:00"
