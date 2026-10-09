"""Pestaña Lectura del menú: el modo ([control]: automático o manual, atajo y
barrita), [preprocesado] y [bucle], con una vista previa del OCR.

La vista previa (cada 1 s, solo con la pestaña a la vista) captura la región,
la preprocesa y ejecuta el OCR en un QThread, así el menú no se traba mientras
lee. Se comprobó que el OCR de Windows (WinRT) y mss funcionan desde un hilo
que no es el principal, con el motor creado en ese hilo o en el principal:
~4 ms por OCR de una línea y ~25–40 ms por captura de 3840×520.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass, replace

import numpy as np
from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal, Slot
from PySide6.QtGui import QImage, QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGridLayout,
    QGroupBox,
    QKeySequenceEdit,
    QLabel,
    QPlainTextEdit,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from traductor.captura import CapturadorRegion, ErrorCaptura
from traductor.configuracion import (
    LIMITES_BUCLE,
    LIMITES_PREPROCESADO,
    ConfigCaptura,
    Configuracion,
    ErrorConfiguracion,
    Valor,
    leer_atajo,
)
from traductor.ocr import ErrorOCR, MotorOCR, OCRWindows
from traductor.preprocesado import preprocesar
from traductor.ui.menu.controles import (
    DesplazableVertical,
    cambiar_tono,
    conectar_control,
    crear_spinbox,
    crear_spinbox_decimal,
    mostrar_valor,
)
from traductor.ui.menu.escritor import EscritorConfig

INTERVALO_VISTA_PREVIA_MS = 1000
ALTO_IMAGEN = 60
"""Alto (píxeles lógicos) de cada imagen de la vista previa."""
ALTO_TEXTO = 64
"""Unas 3 líneas; si el OCR lee más, el cuadro se desplaza y los controles no se mueven."""
MODOS = [("automatico", "Automático"), ("manual", "Manual")]
BINARIZACIONES = [
    ("ninguna", "Ninguna"),
    ("otsu", "Otsu (umbral automático)"),
    ("umbral", "Umbral fijo"),
]


@dataclass(frozen=True)
class ResultadoVistaPrevia:
    original: np.ndarray | None
    """La región capturada (BGR); None si no se pudo capturar."""
    procesada: np.ndarray | None
    """Lo que recibe el OCR (BGR o gris); None si no se llegó a preprocesar."""
    lineas: tuple[str, ...]
    ocr_ms: float
    error: str | None


class TrabajadorVistaPrevia(QObject):
    """Captura, preprocesa y lee la región. PestanaLectura lo mueve a un QThread."""

    resultado = Signal(object)

    def __init__(
        self,
        crear_capturador: Callable[[ConfigCaptura], CapturadorRegion] = CapturadorRegion,
        crear_motor_ocr: Callable[[str], MotorOCR] = OCRWindows,
    ) -> None:
        super().__init__()
        self._crear_capturador = crear_capturador
        self._crear_motor_ocr = crear_motor_ocr
        self._motor: MotorOCR | None = None
        self._idioma: str | None = None

    @Slot(object)
    def ejecutar(self, config: Configuracion) -> None:
        self.resultado.emit(self.procesar(config))

    def procesar(self, config: Configuracion) -> ResultadoVistaPrevia:
        """Una lectura completa; los errores vuelven en el resultado, nunca como excepción."""
        original = procesada = None
        try:
            # Una sesión de mss por lectura: así sigue a la región sin más estado.
            with self._crear_capturador(config.captura) as capturador:
                original = capturador.capturar()
            procesada = preprocesar(original, config.preprocesado)
            motor = self._motor_para(config.ocr.idioma)
            inicio = time.perf_counter()
            lineas = asyncio.run(motor.reconocer(procesada)).lineas
            ocr_ms = (time.perf_counter() - inicio) * 1000
            return ResultadoVistaPrevia(original, procesada, lineas, ocr_ms, None)
        except (ErrorCaptura, ErrorOCR) as error:
            mensaje = str(error)
        except Exception as error:  # noqa: BLE001
            # Sin resultado la pestaña esperaría para siempre: todo error se informa.
            mensaje = f"Error inesperado: {error}"
        return ResultadoVistaPrevia(original, procesada, (), 0.0, mensaje)

    def _motor_para(self, idioma: str) -> MotorOCR:
        if self._motor is None or idioma != self._idioma:
            self._motor = self._crear_motor_ocr(idioma)
            self._idioma = idioma
        return self._motor


_MODIFICADORES_QT = (
    ("Ctrl", Qt.KeyboardModifier.ControlModifier),
    ("Alt", Qt.KeyboardModifier.AltModifier),
    ("Shift", Qt.KeyboardModifier.ShiftModifier),
    ("Win", Qt.KeyboardModifier.MetaModifier),
)


def tecla_de_virtual(virtual: int) -> str | None:
    """La tecla de atajo (F1-F24, A-Z, 0-9) de un código virtual de Windows, o None."""
    if 0x70 <= virtual <= 0x87:
        return f"F{virtual - 0x6F}"
    if 0x41 <= virtual <= 0x5A or 0x30 <= virtual <= 0x39:
        return chr(virtual)
    return None


class CampoAtajo(QKeySequenceEdit):
    """Campo del atajo que recuerda la tecla física (código virtual de Windows), no el
    símbolo que escribe: para Qt, Ctrl+Shift+5 en un teclado español es "Ctrl+Shift+%"."""

    def __init__(self) -> None:
        super().__init__()
        self.setMaximumSequenceLength(1)
        self._pulsado: str | None = None

    def keyPressEvent(self, evento) -> None:  # noqa: N802 (nombre de Qt)
        tecla = tecla_de_virtual(evento.nativeVirtualKey())
        if tecla is not None:
            modificadores = [nombre for nombre, bandera in _MODIFICADORES_QT if evento.modifiers() & bandera]
            self._pulsado = "+".join((*modificadores, tecla))
        # Con una sola combinación, Qt termina la edición acá mismo (editingFinished).
        super().keyPressEvent(evento)

    def texto(self) -> str:
        """Lo último pulsado o, si no se pulsó nada (se fijó desde el código, o solo se
        entró y salió del campo), el texto de la secuencia."""
        texto, self._pulsado = self._pulsado, None
        return texto or texto_de_secuencia(self.keySequence())


def texto_de_secuencia(secuencia: QKeySequence) -> str:
    """El atajo como lo escribe config.toml ("Ctrl+Shift+T"); Qt llama "Meta" a Win."""
    texto = secuencia.toString(QKeySequence.SequenceFormat.PortableText)
    return "+".join("Win" if parte == "Meta" else parte for parte in texto.split("+"))


def _secuencia_de_texto(atajo: str) -> QKeySequence:
    texto = "+".join("Meta" if parte == "Win" else parte for parte in atajo.split("+"))
    return QKeySequence.fromString(texto, QKeySequence.SequenceFormat.PortableText)


class PestanaLectura(QWidget):
    _pedido = Signal(object)
    aviso_atajo = Signal(object)
    """Por qué no se aceptó el atajo tecleado (str), o None si se aceptó."""

    def __init__(self, escritor: EscritorConfig, trabajador: TrabajadorVistaPrevia) -> None:
        super().__init__()
        self._escritor = escritor
        self._trabajador = trabajador
        self._config: Configuracion | None = None
        self._cargando = False
        self._controles: dict[tuple[str, str], QWidget] = {}
        # Vista previa: un pedido a la vez; los que llegan mientras tanto se juntan en uno.
        self._hilo: QThread | None = None
        self._detenida = False
        self._ocupado = False
        self._pendiente = False
        self.temporizador = QTimer(self)
        self.temporizador.setInterval(INTERVALO_VISTA_PREVIA_MS)
        self.temporizador.timeout.connect(self.pedir_vista_previa)
        self._pedido.connect(trabajador.ejecutar)
        trabajador.resultado.connect(self._al_recibir_resultado)

        contenido = QWidget()
        diseno = QVBoxLayout(contenido)
        diseno.addWidget(self._crear_grupo_modo())
        diseno.addWidget(self._crear_grupo_vista_previa())
        diseno.addWidget(self._crear_grupo_preprocesado())
        diseno.addWidget(self._crear_grupo_bucle())
        diseno.addStretch()
        exterior = QVBoxLayout(self)
        exterior.setContentsMargins(0, 0, 0, 0)
        exterior.addWidget(DesplazableVertical(contenido))

    # ---- Construcción ----

    def _crear_grupo_modo(self) -> QGroupBox:
        grupo = QGroupBox("Modo · cuándo se traduce")
        cuadricula = self._crear_cuadricula(grupo)

        modo = QComboBox()
        for valor, texto in MODOS:
            modo.addItem(texto, valor)
        modo.setToolTip(
            "Automático: traduce cada diálogo nuevo.\n"
            "Manual: no se captura nada hasta pulsar Traducir en la barrita o el atajo\n"
            "(aligera el juego)."
        )
        self.atajo = CampoAtajo()
        self.atajo.setToolTip(
            "Haz clic y pulsa la combinación: F1-F24, o una letra o un número con\n"
            "Ctrl, Alt, Shift o Win. Mientras está en manual, el juego no recibe esta tecla."
        )
        self.atajo.editingFinished.connect(self._al_terminar_atajo)
        barra = QCheckBox("Mostrar barrita")
        barra.setToolTip("La barrita flotante con el modo y el botón Traducir")

        self._agregar(cuadricula, 0, 0, "Modo", "control", "modo", modo)
        cuadricula.addWidget(QLabel("Atajo"), 0, 2)
        cuadricula.addWidget(self.atajo, 0, 3)
        self._agregar(cuadricula, 1, 0, None, "control", "barra", barra)
        return grupo

    def _crear_grupo_vista_previa(self) -> QGroupBox:
        grupo = QGroupBox("Vista previa · lo que lee el OCR")
        diseno = QVBoxLayout(grupo)
        self.imagen_original = self._crear_imagen("Región capturada")
        self.imagen_procesada = self._crear_imagen("Imagen que recibe el OCR")
        self.texto = QPlainTextEdit()  # texto plano siempre: el OCR puede leer "<b>"
        self.texto.setObjectName("texto_ocr")
        self.texto.setReadOnly(True)
        self.texto.setFixedHeight(ALTO_TEXTO)
        self.medidas = QLabel()
        self.medidas.setObjectName("medidas")
        for widget in (self.imagen_original, self.imagen_procesada, self.texto, self.medidas):
            diseno.addWidget(widget)
        return grupo

    @staticmethod
    def _crear_imagen(lugar: str) -> QLabel:
        imagen = QLabel()
        imagen.setObjectName("imagen")
        imagen.setAlignment(Qt.AlignmentFlag.AlignCenter)
        imagen.setFixedHeight(ALTO_IMAGEN)
        # La imagen se adapta al ancho de la pestaña, nunca al revés.
        imagen.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        imagen.setProperty("lugar", lugar)
        imagen.setText(lugar)
        return imagen

    def _crear_grupo_preprocesado(self) -> QGroupBox:
        grupo = QGroupBox("Preprocesado · cómo se prepara la imagen")
        cuadricula = self._crear_cuadricula(grupo)

        escala = crear_spinbox_decimal(*LIMITES_PREPROCESADO["escala"], paso=0.25, sufijo=" ×")
        escala.setToolTip("Mayor que 1 ayuda con texto pequeño")
        contraste = crear_spinbox_decimal(*LIMITES_PREPROCESADO["contraste"], paso=0.1)
        contraste.setToolTip("1 = sin cambio; mayor que 1 aumenta el contraste")
        binarizacion = QComboBox()
        for valor, texto in BINARIZACIONES:
            binarizacion.addItem(texto, valor)
        binarizacion.setToolTip("Cualquier binarización convierte la imagen a escala de grises")
        umbral = crear_spinbox(*LIMITES_PREPROCESADO["umbral"])
        umbral.setToolTip('Solo con "Umbral fijo"')
        grises = QCheckBox("Escala de grises")
        invertir = QCheckBox("Invertir colores")
        invertir.setToolTip("Texto claro sobre fondo oscuro → texto oscuro sobre fondo claro")

        self._agregar(cuadricula, 0, 0, "Escala", "preprocesado", "escala", escala)
        self._agregar(cuadricula, 0, 2, "Contraste", "preprocesado", "contraste", contraste)
        self._agregar(cuadricula, 1, 0, "Binarización", "preprocesado", "binarizacion", binarizacion)
        self._agregar(cuadricula, 1, 2, "Umbral", "preprocesado", "umbral", umbral)
        self._agregar(cuadricula, 2, 0, None, "preprocesado", "escala_grises", grises)
        self._agregar(cuadricula, 2, 2, None, "preprocesado", "invertir", invertir)
        binarizacion.currentIndexChanged.connect(self._habilitar_umbral)
        return grupo

    def _crear_grupo_bucle(self) -> QGroupBox:
        grupo = QGroupBox("Bucle · cuándo se emite un diálogo")
        cuadricula = self._crear_cuadricula(grupo)

        intervalo = crear_spinbox(*LIMITES_BUCLE["intervalo_ms"], sufijo=" ms")
        intervalo.setSingleStep(50)
        intervalo.setToolTip("Tiempo entre capturas")
        estable = crear_spinbox(*LIMITES_BUCLE["tiempo_estable_ms"], sufijo=" ms")
        estable.setSingleStep(50)
        estable.setToolTip(
            "Tiempo que el texto debe mantenerse igual para considerarlo completo.\n"
            "Súbelo si el juego hace pausas largas a mitad de frase."
        )
        cambio = crear_spinbox_decimal(*LIMITES_BUCLE["umbral_cambio"], paso=1.0, decimales=1)
        cambio.setToolTip(
            "Diferencia de gris que vuelve a ejecutar el OCR (una letra nueva suele dar\n"
            "más de 100). Bájalo si no se detectan letras nuevas con poco contraste."
        )
        caracteres = crear_spinbox(*LIMITES_BUCLE["min_caracteres"])
        caracteres.setToolTip("Las lecturas con menos letras o números se descartan como ruido")
        similitud = crear_spinbox_decimal(*LIMITES_BUCLE["similitud_repetida"], paso=0.01)
        similitud.setToolTip(
            "Desde esta similitud un texto se considera repetición del último diálogo"
        )

        self._agregar(cuadricula, 0, 0, "Intervalo", "bucle", "intervalo_ms", intervalo)
        self._agregar(cuadricula, 0, 2, "Tiempo estable", "bucle", "tiempo_estable_ms", estable)
        self._agregar(cuadricula, 1, 0, "Umbral de cambio", "bucle", "umbral_cambio", cambio)
        self._agregar(cuadricula, 1, 2, "Mín. caracteres", "bucle", "min_caracteres", caracteres)
        self._agregar(cuadricula, 2, 0, "Similitud repetida", "bucle", "similitud_repetida", similitud)
        return grupo

    @staticmethod
    def _crear_cuadricula(grupo: QGroupBox) -> QGridLayout:
        """Dos pares etiqueta–control por fila; solo los controles se estiran."""
        cuadricula = QGridLayout(grupo)
        cuadricula.setColumnStretch(1, 1)
        cuadricula.setColumnStretch(3, 1)
        cuadricula.setHorizontalSpacing(10)
        return cuadricula

    def _agregar(
        self,
        cuadricula: QGridLayout,
        fila: int,
        columna: int,
        etiqueta: str | None,
        seccion: str,
        clave: str,
        control: QWidget,
    ) -> None:
        """Ubica el control, lo publica como atributo (self.<clave>) y lo conecta."""
        if etiqueta is None:
            cuadricula.addWidget(control, fila, columna, 1, 2)
        else:
            cuadricula.addWidget(QLabel(etiqueta), fila, columna)
            cuadricula.addWidget(control, fila, columna + 1)
        setattr(self, clave, control)
        self._controles[(seccion, clave)] = control
        conectar_control(control, lambda valor: self._cambiar(seccion, clave, valor))

    # ---- Carga y cambios ----

    def cargar(self, config: Configuracion) -> None:
        """Muestra la configuración sin escribir nada."""
        self._cargando = True
        try:
            self._config = config
            for (seccion, clave), control in self._controles.items():
                mostrar_valor(control, getattr(getattr(config, seccion), clave))
            self.atajo.setKeySequence(_secuencia_de_texto(config.control.atajo))
            self._habilitar_umbral()
        finally:
            self._cargando = False

    @property
    def config(self) -> Configuracion | None:
        """La configuración que usa la vista previa (con los cambios aún sin escribir)."""
        return self._config

    def usar_captura(self, captura: ConfigCaptura) -> None:
        """La región cambió fuera de esta pestaña: la vista previa lee la nueva."""
        if self._config is not None:
            self._config = replace(self._config, captura=captura)

    def _cambiar(self, seccion: str, clave: str, valor: Valor) -> None:
        if self._cargando or self._config is None:
            return
        actual = getattr(self._config, seccion)
        if getattr(actual, clave) == valor:
            return
        self._config = replace(self._config, **{seccion: replace(actual, **{clave: valor})})
        self._escritor.cambiar(seccion, clave, valor)
        if seccion == "preprocesado":
            self.pedir_vista_previa()  # sin esperar al próximo segundo

    def mostrar_modo(self, modo: str) -> None:
        """El modo cambió fuera del menú (la barrita): lo muestra sin escribir nada."""
        if self._config is not None:
            self._config = replace(self._config, control=replace(self._config.control, modo=modo))
        self._cargando = True
        try:
            mostrar_valor(self.modo, modo)
        finally:
            self._cargando = False

    def _al_terminar_atajo(self) -> None:
        if self._cargando or self._config is None:
            return
        try:
            atajo = leer_atajo(self.atajo.texto())
        except ErrorConfiguracion as error:
            self.aviso_atajo.emit(str(error))
            # Vuelve al vigente: lo que quedó en el campo no se escribió.
            self.atajo.setKeySequence(_secuencia_de_texto(self._config.control.atajo))
            return
        # Lo que grabó Qt ("Ctrl+Shift+%") pasa a mostrarse como se guarda.
        self.atajo.setKeySequence(_secuencia_de_texto(str(atajo)))
        if str(atajo) == self._config.control.atajo:
            return  # sin cambios (p. ej., un clic en el campo y afuera): el aviso vigente queda
        self._cambiar("control", "atajo", str(atajo))
        self.aviso_atajo.emit(None)

    def _habilitar_umbral(self) -> None:
        self.umbral.setEnabled(self.binarizacion.currentData() == "umbral")

    # ---- Vista previa ----

    def pedir_vista_previa(self) -> None:
        if self._config is None or self._detenida or not self.isVisible():
            return
        if self.window().isMinimized():
            return
        if self._ocupado:
            self._pendiente = True  # se pide al llegar el resultado, con los valores de ese momento
            return
        if self._hilo is None:
            self._hilo = QThread()
            self._trabajador.moveToThread(self._hilo)
            self._hilo.start()
        self._ocupado = True
        self._pedido.emit(self._config)

    def _al_recibir_resultado(self, resultado: ResultadoVistaPrevia) -> None:
        self._ocupado = False
        self.mostrar_resultado(resultado)
        if self._pendiente:
            self._pendiente = False
            self.pedir_vista_previa()

    def mostrar_resultado(self, resultado: ResultadoVistaPrevia) -> None:
        self._mostrar_imagen(self.imagen_original, resultado.original)
        self._mostrar_imagen(self.imagen_procesada, resultado.procesada)
        if resultado.error:
            texto, tono = resultado.error, "error"
        elif resultado.lineas:
            texto, tono = "\n".join(resultado.lineas), ""
        else:
            texto, tono = "(no se leyó texto)", "vacio"
        self.texto.setPlainText(texto)
        cambiar_tono(self.texto, tono)

        medidas = []
        if resultado.procesada is not None:
            alto, ancho = resultado.procesada.shape[:2]
            medidas.append(f"{ancho}×{alto} px al OCR")
        if resultado.error is None:
            medidas.append(f"OCR {resultado.ocr_ms:.0f} ms")
        self.medidas.setText(" · ".join(medidas))

    def _mostrar_imagen(self, etiqueta: QLabel, imagen: np.ndarray | None) -> None:
        if imagen is None:
            etiqueta.clear()
            etiqueta.setText(etiqueta.property("lugar"))
            return
        escala = etiqueta.devicePixelRatioF()
        etiqueta.setPixmap(
            a_pixmap(imagen, round(etiqueta.width() * escala), round(ALTO_IMAGEN * escala), escala)
        )

    def showEvent(self, evento) -> None:  # noqa: N802 (nombre de Qt)
        super().showEvent(evento)
        self.temporizador.start()
        self.pedir_vista_previa()

    def hideEvent(self, evento) -> None:  # noqa: N802 (nombre de Qt)
        super().hideEvent(evento)
        self.temporizador.stop()

    def detener(self) -> None:
        """Detiene la vista previa y su hilo (al cerrar el panel)."""
        self._detenida = True
        self.temporizador.stop()
        if self._hilo is not None:
            self._hilo.quit()
            self._hilo.wait()
            self._hilo = None


def a_pixmap(imagen: np.ndarray, ancho: int, alto: int, escala: float) -> QPixmap:
    """Imagen BGR o gris → QPixmap que entra en ancho×alto (píxeles físicos)."""
    datos = np.ascontiguousarray(imagen)
    alto_imagen, ancho_imagen = datos.shape[:2]
    formato = QImage.Format.Format_Grayscale8 if datos.ndim == 2 else QImage.Format.Format_BGR888
    # scaled() copia los datos: el arreglo puede liberarse después.
    reducida = QImage(datos.data, ancho_imagen, alto_imagen, datos.strides[0], formato).scaled(
        max(ancho, 1),
        max(alto, 1),
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    pixmap = QPixmap.fromImage(reducida)
    pixmap.setDevicePixelRatio(escala)
    return pixmap
