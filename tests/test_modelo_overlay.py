import pytest

from traductor.captura import Monitor
from traductor.configuracion import ConfigCaptura, ConfigOverlay, ConfigServidor
from traductor.ui.modelo_overlay import (
    EstadoOverlay,
    Rectangulo,
    Vista,
    a_coordenadas_de_imagen,
    calcular_rectangulo,
    elegir_pantalla,
    seleccion_valida,
    ubicar_barra,
    url_websocket,
)

MONITOR = Monitor(numero=1, izquierda=0, arriba=0, ancho=3840, alto=2160)
REGION = ConfigCaptura(monitor=1, izquierda=200, arriba=1600, ancho=3400, alto=480)


def overlay(
    posicion: str, alto: int = 260, izquierda: int = 100, arriba: int = 200, ancho: int = 1200
) -> ConfigOverlay:
    return ConfigOverlay(
        activo=True,
        posicion=posicion,
        alto=alto,
        izquierda=izquierda,
        arriba=arriba,
        ancho=ancho,
        tamano_letra=34,
        opacidad_fondo=0.8,
        mostrar_original=False,
    )


# --- Geometría ---


def test_sobre_la_region():
    assert calcular_rectangulo(REGION, MONITOR, overlay("sobre_region")) == Rectangulo(
        200, 1600, 3400, 480
    )


def test_encima_de_la_region():
    assert calcular_rectangulo(REGION, MONITOR, overlay("encima_de_region")) == Rectangulo(
        200, 1340, 3400, 260
    )


def test_debajo_de_la_region_sin_salirse_del_monitor():
    # Debajo de la región (que termina en 2080) solo quedan 80 px: se sube hasta entrar.
    assert calcular_rectangulo(REGION, MONITOR, overlay("debajo_de_region")) == Rectangulo(
        200, 1900, 3400, 260
    )


def test_encima_sin_salirse_por_arriba():
    region_alta = ConfigCaptura(monitor=1, izquierda=0, arriba=100, ancho=800, alto=200)
    rectangulo = calcular_rectangulo(region_alta, MONITOR, overlay("encima_de_region"))
    assert rectangulo.arriba == 0


def test_overlay_personalizado():
    assert calcular_rectangulo(REGION, MONITOR, overlay("personalizada")) == Rectangulo(
        100, 200, 1200, 260
    )


def test_overlay_personalizado_se_recorta_al_monitor():
    rectangulo = calcular_rectangulo(
        REGION, MONITOR, overlay("personalizada", izquierda=3000, arriba=2100, ancho=1200)
    )
    assert (rectangulo.izquierda, rectangulo.arriba) == (2640, 1900)
    assert (rectangulo.ancho, rectangulo.alto) == (1200, 260)


def test_url_websocket():
    servidor = ConfigServidor(host="0.0.0.0", puerto=8765, historial=50, abrir_navegador=True)
    assert url_websocket(servidor) == "ws://127.0.0.1:8765/ws"


# --- Pantallas y selector ---


def test_elegir_pantalla_por_tamano_fisico():
    pantallas = [
        (0, 0, 1920, 1080, 1.0),  # monitor 1080p sin escalado
        (1920, 0, 2560, 1440, 1.5),  # 4K al 150 %
    ]
    assert elegir_pantalla(MONITOR, pantallas) == 1


def test_elegir_pantalla_entre_iguales_usa_la_posicion():
    derecho = Monitor(numero=2, izquierda=1920, arriba=0, ancho=1920, alto=1080)
    pantallas = [(0, 0, 1920, 1080, 1.0), (1920, 0, 1920, 1080, 1.0)]
    assert elegir_pantalla(derecho, pantallas) == 1


def test_elegir_pantalla_sin_coincidencia_usa_la_principal():
    assert elegir_pantalla(MONITOR, [(0, 0, 1280, 720, 1.0)]) == 0


@pytest.mark.parametrize(
    "punto, esperado",
    [
        ((100, 50), (200, 100)),  # ventana a la mitad de resolución que la captura
        ((-10, 5000), (0, 2160)),  # fuera de la imagen: se recorta al borde
    ],
)
def test_coordenadas_de_imagen(punto, esperado):
    assert a_coordenadas_de_imagen(*punto, (1920, 1080), (3840, 2160)) == esperado


def test_seleccion_valida():
    assert seleccion_valida(400, 100)
    assert not seleccion_valida(10, 100)
    assert not seleccion_valida(400, 5)


# --- Estado según los mensajes del WebSocket ---


def mensaje_dialogo(id_entrada: int, original: str, reemplaza=None) -> dict:
    return {
        "tipo": "dialogo",
        "id": id_entrada,
        "original": original,
        "traduccion": None,
        "error": None,
        "hora": "12:00:00",
        "reemplaza": reemplaza,
    }


@pytest.fixture
def estado():
    estado = EstadoOverlay()
    estado.cambiar_conexion(True)
    estado.procesar({"tipo": "estado", "dialogo_visible": False})
    estado.procesar({"tipo": "historial", "entradas": [], "limite": 50})
    return estado


def test_sin_dialogo_no_muestra_nada(estado):
    assert estado.vista is None


def test_dialogo_pendiente_y_luego_traducido(estado):
    estado.procesar(mensaje_dialogo(1, "Hello"))
    assert estado.vista == Vista(traduccion="", original="Hello", pendiente=True)
    estado.procesar({"tipo": "traduccion", "id": 1, "traduccion": "Hola", "error": None})
    assert estado.vista == Vista(traduccion="Hola", original="Hello", pendiente=False)


def test_traduccion_de_otra_entrada_se_ignora(estado):
    estado.procesar(mensaje_dialogo(2, "Goodbye"))
    estado.procesar({"tipo": "traduccion", "id": 1, "traduccion": "Hola", "error": None})
    assert estado.vista.pendiente is True


def test_error_de_traduccion_muestra_el_original(estado):
    estado.procesar(mensaje_dialogo(1, "Hello"))
    estado.procesar({"tipo": "traduccion", "id": 1, "traduccion": None, "error": "caído"})
    assert estado.vista == Vista(traduccion="Hello", original="Hello", pendiente=False)


def test_cierre_de_la_caja_oculta_el_overlay(estado):
    estado.procesar(mensaje_dialogo(1, "Hello"))
    estado.procesar({"tipo": "estado", "dialogo_visible": False})
    assert estado.vista is None
    estado.procesar(mensaje_dialogo(2, "Goodbye"))
    assert estado.vista.original == "Goodbye"


def test_sin_conexion_no_muestra_nada(estado):
    estado.procesar(mensaje_dialogo(1, "Hello"))
    estado.cambiar_conexion(False)
    assert estado.vista is None


def test_al_conectarse_muestra_el_ultimo_del_historial_si_sigue_visible():
    estado = EstadoOverlay()
    estado.cambiar_conexion(True)
    estado.procesar({"tipo": "estado", "dialogo_visible": True})
    estado.procesar(
        {
            "tipo": "historial",
            "entradas": [
                {"id": 1, "original": "Hi", "traduccion": "Hola", "error": None, "hora": ""},
                {"id": 2, "original": "Bye", "traduccion": "Adiós", "error": None, "hora": ""},
            ],
            "limite": 50,
        }
    )
    assert estado.vista == Vista(traduccion="Adiós", original="Bye", pendiente=False)


@pytest.mark.parametrize(
    "izquierda, arriba, esperado",
    [(40, 40, (40, 40)), (2500, 40, (2260, 40)), (40, 1070, (40, 1030)), (9000, 9000, (2260, 1030))],
)
def test_ubicar_barra_la_deja_dentro_del_monitor(izquierda, arriba, esperado):
    assert ubicar_barra(izquierda, arriba, 300, 50, 2560, 1080) == esperado


def test_ubicar_barra_mas_grande_que_el_monitor():
    assert ubicar_barra(10, 10, 3000, 50, 2560, 1080) == (0, 10)


def test_hablante_y_opciones():
    estado = EstadoOverlay()
    estado.cambiar_conexion(True)
    estado.procesar({"tipo": "dialogo", "id": 1, "original": "Hi", "traduccion": "Hola", "hablante": "Triss"})
    assert estado.vista.hablante == "Triss"
    assert estado.opciones is None
    opciones = [
        {"original": "Yes.", "traduccion": "Sí.", "error": None},
        {"original": "No.", "traduccion": None, "error": "falla"},
        {"original": "Bye.", "traduccion": None, "error": None},
    ]
    estado.procesar({"tipo": "opciones", "opciones": opciones})
    assert estado.opciones.traduccion == "1. Sí.\n2. No.\n3. …"
    estado.cambiar_conexion(False)
    assert estado.opciones is None
