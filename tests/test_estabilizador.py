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


def test_lecturas_sin_relacion_entre_si_no_se_emiten():
    # Un fondo que el OCR lee como letras al azar: no hay ningún texto que traducir.
    simulacion = Simulacion()
    for basura in ["a8 Kj wq", "zz 41 Pm", "tR oo 9x", "vb NN 27"] * 5:
        simulacion.leer(basura)
    assert simulacion.textos == []


def test_descarta_ruido_con_pocos_caracteres():
    simulacion = Simulacion().mantener("| -").mantener("xq")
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


# ---- Diálogos que antes se perdían ----


@pytest.mark.parametrize(
    ("anterior", "nuevo"),
    [
        ("I will meet you at the north gate tonight.", "I will meet you at the south gate tonight."),
        ("You found 10 gold coins in the chest.", "You found 50 gold coins in the chest."),
        ("I can help you with that, my old friend.", "I can't help you with that, my old friend."),
        ("Do you want to open the door?", "Do you want to open the box?"),
    ],
)
def test_dialogo_parecido_con_otra_palabra_actualiza_el_anterior(anterior, nuevo):
    simulacion = Simulacion().mantener(anterior).mantener(nuevo)
    assert simulacion.textos == [anterior, nuevo]
    assert simulacion.emitidos[1].amplia_anterior is True


@pytest.mark.parametrize(
    "variacion",
    [
        "The b1acksmith owes me 50 coins, friend.",  # l leída como 1
        "The bIacksmith owes me SO coins, friend.",  # l como I, 50 como SO
        "The blacksrnith owes me 50 coins friend",  # m como rn y sin signos
        "The black smith owes me 50 coins, friend .",  # espacios de más
    ],
)
def test_confusiones_tipicas_del_ocr_no_repiten_el_dialogo(variacion):
    original = "The blacksmith owes me 50 coins, friend."
    assert Simulacion().mantener(original).mantener(variacion).textos == [original]


@pytest.mark.parametrize("corto", ["Wait.", "Wait. I have something!"])
def test_frase_terminada_que_es_el_principio_de_la_anterior_se_emite(corto):
    anterior = corto + " And please listen to me."
    simulacion = Simulacion().mantener(anterior).mantener(corto)
    assert simulacion.textos == [anterior, corto]
    assert simulacion.emitidos[1].amplia_anterior is False


@pytest.mark.parametrize("corto", ["No", "Ok.", "Go!", "Hi", "- No."])
def test_palabras_cortas_reales_se_emiten(corto):
    simulacion = Simulacion().mantener("Where are you going?").mantener(corto)
    assert simulacion.textos == ["Where are you going?", corto]
    assert simulacion.cierres == 0


BASE = "The road to the castle is closed until morning."
VARIANTE = "The roab to the castle is closed until morning."
OTRA_VARIANTE = "The road to the caslle is closed until morning."


def alternar(simulacion, *textos, veces):
    for indice in range(veces):
        simulacion.leer(textos[indice % len(textos)])
    return simulacion


def test_lecturas_que_alternan_emiten_la_mas_repetida_una_sola_vez():
    simulacion = alternar(Simulacion(), BASE, VARIANTE, BASE, OTRA_VARIANTE, veces=60)
    assert simulacion.textos == [BASE]


def test_lecturas_que_alternan_con_la_caja_vacia_tambien_se_emiten():
    assert alternar(Simulacion(), BASE, "", veces=60).textos == [BASE]


def test_texto_inestable_se_emite_cerca_del_tope():
    simulacion = alternar(Simulacion(), BASE, VARIANTE, BASE, OTRA_VARIANTE, veces=60)
    assert 1.5 <= simulacion.emitidos[0].instante <= 2.0


def test_texto_que_se_sigue_escribiendo_no_se_emite_por_partes():
    simulacion = Simulacion()
    for largo in range(1, len(BASE) + 1):  # más de 9 s escribiéndose
        simulacion.leer(BASE[:largo])
    assert simulacion.textos == []
    assert simulacion.mantener(BASE).textos == [BASE]


def test_cambio_de_palabra_con_fondo_inestable_se_emite():
    norte = "I will meet you at the north gate tonight."
    sur = norte.replace("north", "south")
    simulacion = alternar(Simulacion(), norte, norte.replace("gate", "gale"), veces=30)
    alternar(simulacion, sur, sur.replace("gate", "gale"), veces=30)
    assert simulacion.textos == [norte, sur]


def test_racha_de_una_mala_lectura_con_fondo_inestable_no_cambia_el_dialogo():
    simulacion = alternar(Simulacion(), BASE, VARIANTE, BASE, OTRA_VARIANTE, veces=30)
    simulacion.leer(VARIANTE, veces=5)  # quieta más de tiempo_estable
    alternar(simulacion, BASE, VARIANTE, veces=20)
    assert simulacion.textos == [BASE]


def test_cerrar_la_caja_olvida_las_lecturas_inestables():
    simulacion = alternar(Simulacion(), BASE, VARIANTE, BASE, OTRA_VARIANTE, veces=30).mantener("")
    assert simulacion.cierres == 1
    assert simulacion.leer("", veces=20).textos == [BASE]


def test_si_el_dialogo_reaparece_tras_una_lectura_distinta_las_rachas_malas_no_cuentan():
    # Se emitió quieto, y después el OCR empieza a dudar: volver al texto emitido delata que
    # la otra lectura era un error, no un cambio del juego.
    simulacion = Simulacion().mantener(BASE).leer(VARIANTE).leer(BASE)
    simulacion.leer(VARIANTE, veces=5).leer(BASE, veces=5).leer(OTRA_VARIANTE, veces=5)
    assert simulacion.textos == [BASE]


def test_ida_y_vuelta_entre_dos_lecturas_quietas_se_frena():
    simulacion = Simulacion()
    for _ in range(6):
        simulacion.mantener(BASE).mantener(VARIANTE)
    assert simulacion.textos == [BASE, VARIANTE, BASE]  # vuelve a la buena y ahí se queda


def test_opciones_sin_la_ultima_se_vuelven_a_emitir():
    from traductor.estabilizador import EstabilizadorOpciones

    opciones = EstabilizadorOpciones(tiempo_estable_s=0.5, min_caracteres=3, similitud_repetida=0.9)

    def leer(lineas, inicio):
        eventos = [opciones.procesar(lineas, inicio + paso * 0.25) for paso in range(4)]
        return [evento.lineas for evento in eventos if evento is not None]

    assert leer(("Ask about the war", "Leave"), 0.0) == [("Ask about the war", "Leave")]
    assert leer(("Ask about the war",), 1.0) == [("Ask about the war",)]
