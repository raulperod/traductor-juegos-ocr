import pytest

from traductor.estabilizador import Dialogo, EstabilizadorTexto, FinDialogo, normalizar

TIEMPO_ESTABLE = 0.5
PASO = 0.2


class Simulacion:
    """Alimenta al estabilizador con una lectura cada PASO segundos."""

    def __init__(self, **opciones):
        valores = dict(
            tiempo_estable_s=TIEMPO_ESTABLE, min_caracteres=3, similitud_repetida=0.9
        )
        self.estabilizador = EstabilizadorTexto(**(valores | opciones))
        self.instante = 0.0
        self.emitidos: list[Dialogo] = []
        self.cierres = 0

    def leer(self, texto: str, veces: int = 1):
        for _ in range(veces):
            lineas = texto.split("\n") if texto else []
            evento = self.estabilizador.procesar(lineas, self.instante)
            if isinstance(evento, Dialogo):
                self.emitidos.append(evento)
            elif isinstance(evento, FinDialogo):
                self.cierres += 1
            self.instante += PASO
        return self

    def mantener(self, texto: str):
        """Lee el texto el tiempo suficiente para que se estabilice."""
        return self.leer(texto, veces=5)

    @property
    def textos(self):
        return [dialogo.texto for dialogo in self.emitidos]


def test_normalizar_une_lineas_y_espacios():
    assert normalizar(["  Hola   mundo ", "", "otra  línea"]) == "Hola mundo otra línea"


def test_emite_solo_cuando_el_texto_deja_de_cambiar():
    simulacion = Simulacion()
    for parcial in ["Welc", "Welcome, tr", "Welcome, traveler!"]:
        simulacion.leer(parcial)
    assert simulacion.textos == []
    simulacion.leer("Welcome, traveler!", veces=2)  # 0.4 s estable: aún no
    assert simulacion.textos == []
    simulacion.leer("Welcome, traveler!")  # 0.6 s estable
    assert simulacion.textos == ["Welcome, traveler!"]


def test_conserva_las_lineas_originales():
    simulacion = Simulacion().mantener("Merchant\nWelcome,   traveler!")
    dialogo = simulacion.emitidos[0]
    assert dialogo.lineas == ("Merchant", "Welcome,   traveler!")
    assert dialogo.texto == "Merchant Welcome, traveler!"
    assert dialogo.amplia_anterior is False


def test_no_repite_mientras_el_texto_sigue_en_pantalla():
    simulacion = Simulacion().mantener("Welcome, traveler!").leer("Welcome, traveler!", veces=20)
    assert simulacion.textos == ["Welcome, traveler!"]


def test_texto_que_nunca_se_estabiliza_no_se_emite():
    simulacion = Simulacion()
    for indice in range(20):
        simulacion.leer(f"Texto que cambia {indice}")
    assert simulacion.textos == []


def test_descarta_ruido_con_pocos_caracteres():
    simulacion = Simulacion().mantener("| -").mantener("Ok")
    assert simulacion.textos == []


def test_parpadeo_no_repite_el_dialogo():
    # La caja desaparece 0.4 s, menos que tiempo_estable: no cuenta como cierre.
    simulacion = Simulacion().mantener("Hello there").leer("", veces=2).mantener("Hello there")
    assert simulacion.textos == ["Hello there"]
    assert simulacion.cierres == 0


def test_cierre_de_la_caja_emite_fin_dialogo():
    simulacion = Simulacion().mantener("Hello there").mantener("")
    assert simulacion.textos == ["Hello there"]
    assert simulacion.cierres == 1


def test_sin_dialogo_previo_no_hay_cierre():
    assert Simulacion().mantener("").mantener("| -").cierres == 0


def test_ruido_estable_tambien_cierra_el_dialogo():
    assert Simulacion().mantener("Hello there").mantener("| -").cierres == 1


def test_el_cierre_se_emite_una_sola_vez():
    simulacion = Simulacion().mantener("Hello there").mantener("").mantener("| -").mantener("")
    assert simulacion.cierres == 1


def test_dialogo_que_reaparece_tras_cerrarse_se_emite_otra_vez():
    simulacion = Simulacion().mantener("Hello there").mantener("").mantener("Hello there")
    assert simulacion.textos == ["Hello there", "Hello there"]
    assert simulacion.cierres == 1
    assert simulacion.emitidos[1].amplia_anterior is False


def test_dialogo_que_vuelve_despues_de_otro_se_emite_otra_vez():
    simulacion = Simulacion().mantener("Hello there").mantener("Goodbye").mantener("Hello there")
    assert simulacion.textos == ["Hello there", "Goodbye", "Hello there"]


def test_variacion_pequena_del_ocr_cuenta_como_repetido():
    simulacion = Simulacion()
    simulacion.mantener("Would you like to see my wares?")
    simulacion.mantener("Would you like to see my wares!")
    simulacion.mantener("Would you 1ike to see my wares?")
    assert simulacion.textos == ["Would you like to see my wares?"]


def test_ampliacion_tras_una_pausa_a_mitad_de_frase():
    simulacion = Simulacion().mantener("Welcome, traveler!").mantener(
        "Welcome, traveler! Would you like to see my wares?"
    )
    assert simulacion.textos == [
        "Welcome, traveler!",
        "Welcome, traveler! Would you like to see my wares?",
    ]
    assert [dialogo.amplia_anterior for dialogo in simulacion.emitidos] == [False, True]


def test_ampliacion_corta_de_un_texto_largo():
    # Comparado entero, el texto es muy parecido al anterior, pero agrega una
    # palabra al final: es una ampliación, no una repetición.
    largo = "I have potions, swords and maps of the old kingdom for brave travelers."
    simulacion = Simulacion().mantener(largo).mantener(largo + " Yes.")
    assert simulacion.textos == [largo, largo + " Yes."]
    assert simulacion.emitidos[1].amplia_anterior is True


def test_agregar_solo_puntuacion_no_es_ampliacion():
    simulacion = Simulacion().mantener("Hello there").mantener("Hello there!")
    assert simulacion.textos == ["Hello there"]


def test_fragmento_del_ultimo_dialogo_no_se_emite():
    # Por ejemplo, la caja desapareciendo de a poco.
    simulacion = Simulacion().mantener("Welcome, traveler! Would you like").mantener("Welcome, trav")
    assert simulacion.textos == ["Welcome, traveler! Would you like"]


def test_reconfigurar_conserva_el_ultimo_emitido():
    simulacion = Simulacion().mantener("Hello there")
    simulacion.estabilizador.reconfigurar(1.0, 3, 0.9)
    simulacion.leer("", veces=2).leer("Hello there", veces=8)
    assert simulacion.textos == ["Hello there"]


def test_reconfigurar_aplica_el_nuevo_tiempo_estable():
    simulacion = Simulacion()
    simulacion.estabilizador.reconfigurar(1.0, 3, 0.9)
    simulacion.leer("Hello there", veces=4)  # 0.6 s estable: con 1.0 s todavía no
    assert simulacion.textos == []
    simulacion.leer("Hello there", veces=2)  # 1.0 s
    assert simulacion.textos == ["Hello there"]


@pytest.mark.parametrize("tiempo_estable", [0.0, 0.1])
def test_siempre_hacen_falta_dos_lecturas_iguales(tiempo_estable):
    simulacion = Simulacion(tiempo_estable_s=tiempo_estable)
    simulacion.leer("Hello there")
    assert simulacion.textos == []
    simulacion.leer("Hello there")
    assert simulacion.textos == ["Hello there"]
