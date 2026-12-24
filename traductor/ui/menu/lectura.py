"""Pestaña Lectura del menú: calibrar el OCR de un juego. Vista previa de lo que
lee el OCR, [preprocesado] y, plegado en "Avanzado", [bucle] con sus valores por
defecto. El modo y el atajo están en la pestaña Juego.

La vista previa (cada 1 s, solo con la pestaña a la vista) captura la región,
la preprocesa y ejecuta el OCR en un QThread, así el menú no se traba mientras
lee. Se comprobó que el OCR de Windows (WinRT) y mss funcionan desde un hilo
que no es el principal, con el motor creado en ese hilo o en el principal:
~4 ms por OCR de una línea y ~25–40 ms por captura de 3840×520.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace

import numpy as np
from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal, Slot
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGridLayout,
    QGroupBox,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from traductor import calibracion
from traductor.captura import CapturadorRegion, ErrorCaptura
from traductor.configuracion import (
    BUCLE_POR_DEFECTO,
    LIMITES_BUCLE,
    LIMITES_PREPROCESADO,
    ConfigCaptura,
    ConfigOCR,
    ConfigPreprocesado,
    Configuracion,
    Valor,
)
from traductor.ocr import ErrorOCR, FALTA_RAPIDOCR, MotorOCR, crear_motor_ocr
from traductor.ocr_rapido import instalado
from traductor.preprocesado import preprocesar
from traductor.ui.menu.calibrar import PanelCalibrar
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
MOTORES = [
    ("windows", "Windows"),
    ("rapidocr", "RapidOCR (fondos difíciles)"),
]
NOTA_RAPIDOCR = "Gasta más procesador. No hace falta calibrar ni preparar la imagen."
BINARIZACIONES = [
    ("ninguna", "No"),
    ("otsu", "Automático"),
    ("umbral", "Con umbral fijo"),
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
    avance = Signal(float)
    calibrado = Signal(object, object, str)
    """La configuración con la que se calibró, su Calibracion (o None) y el error (o "")."""

    def __init__(
        self,
        crear_capturador: Callable[[ConfigCaptura], CapturadorRegion] = CapturadorRegion,
        crear_motor_ocr: Callable[[ConfigOCR], MotorOCR] = crear_motor_ocr,
    ) -> None:
        super().__init__()
        self._crear_capturador = crear_capturador
        self._crear_motor_ocr = crear_motor_ocr
        self._motor: MotorOCR | None = None
        self._config_motor: ConfigOCR | None = None
        self._cancelada = threading.Event()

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
            motor = self._motor_para(config.ocr)
            procesada = original if motor.imagen_cruda else preprocesar(original, config.preprocesado)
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

    @Slot(object)
    def calibrar(self, config: Configuracion) -> None:
        hallada, motivo = None, ""
        try:
            with self._crear_capturador(config.captura) as capturador:
                hallada = asyncio.run(
                    calibracion.calibrar(
                        capturador.capturar,
                        self._motor_para(config.ocr),
                        config.preprocesado,
                        self.avance.emit,
                        self._cancelada.is_set,
                        calibracion.PAUSA_S,
                    )
                )
        except calibracion.CalibracionCancelada:
            return
        except (ErrorCaptura, ErrorOCR) as error:
            motivo = str(error)
        except Exception as error:  # noqa: BLE001 (como en procesar)
            motivo = f"Error inesperado: {error}"
        self.calibrado.emit(config, hallada, motivo)

    def cancelar(self) -> None:
        """Corta la calibración en marcha; se puede llamar desde otro hilo."""
        self._cancelada.set()

    def _motor_para(self, config: ConfigOCR) -> MotorOCR:
        if self._motor is None or config != self._config_motor:
            self._motor = self._crear_motor_ocr(config)
            self._config_motor = config
        return self._motor


class PestanaLectura(QWidget):
    _pedido = Signal(object)
    _pedido_calibrar = Signal(object)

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
        self._calibrando = False
        self.temporizador = QTimer(self)
        self.temporizador.setInterval(INTERVALO_VISTA_PREVIA_MS)
        self.temporizador.timeout.connect(self.pedir_vista_previa)
        self._pedido.connect(trabajador.ejecutar)
        trabajador.resultado.connect(self._al_recibir_resultado)
        self.calibrar = PanelCalibrar()
        self.calibrar.pedida.connect(self._pedir_calibracion)
        self.calibrar.aceptada.connect(self._usar_preprocesado)
        self._pedido_calibrar.connect(trabajador.calibrar)
        trabajador.avance.connect(self.calibrar.mostrar_avance)
        trabajador.calibrado.connect(self._al_calibrar)

        contenido = QWidget()
        diseno = QVBoxLayout(contenido)
        diseno.addWidget(self._crear_grupo_vista_previa())
        self.grupo_preprocesado = self._crear_grupo_preprocesado()
        diseno.addWidget(self.grupo_preprocesado)
        diseno.addWidget(self._crear_avanzado())
        diseno.addStretch()
        exterior = QVBoxLayout(self)
        exterior.setContentsMargins(0, 0, 0, 0)
        exterior.addWidget(DesplazableVertical(contenido))

    # ---- Construcción ----

    def _crear_grupo_vista_previa(self) -> QGroupBox:
        grupo = QGroupBox("Lo que lee el OCR")
        diseno = QVBoxLayout(grupo)
        fila_motor = QGridLayout()
        fila_motor.setColumnStretch(1, 1)
        motor = QComboBox()
        for valor, texto in MOTORES:
            motor.addItem(texto, valor)
        self._agregar(fila_motor, 0, 0, "Motor", "ocr", "motor", motor)
        self.nota_motor = QLabel()
        self.nota_motor.setObjectName("ayuda")
        self.nota_motor.setWordWrap(True)
        self.nota_motor.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        diseno.addLayout(fila_motor)
        diseno.addWidget(self.nota_motor)
        self.imagen_original = self._crear_imagen("Región capturada")
        self.imagen_procesada = self._crear_imagen("Imagen que recibe el OCR")
        self.texto = QPlainTextEdit()  # texto plano siempre: el OCR puede leer "<b>"
        self.texto.setObjectName("texto_ocr")
        self.texto.setReadOnly(True)
        self.texto.setFixedHeight(ALTO_TEXTO)
        self.texto.setPlaceholderText("Aquí aparece el texto que lee el OCR")
        self.medidas = QLabel()
        self.medidas.setObjectName("medidas")
        for widget in (self.imagen_original, self.imagen_procesada, self.texto, self.medidas, self.calibrar):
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
        grupo = QGroupBox("Cómo se prepara la imagen")
        cuadricula = self._crear_cuadricula(grupo)

        escala = crear_spinbox_decimal(*LIMITES_PREPROCESADO["escala"], paso=0.25, sufijo=" ×")
        escala.setToolTip("Mayor que 1 ayuda con texto pequeño")
        contraste = crear_spinbox_decimal(*LIMITES_PREPROCESADO["contraste"], paso=0.1)
        contraste.setToolTip("1 = sin cambio; mayor que 1 aumenta el contraste")
        binarizacion = QComboBox()
        for valor, texto in BINARIZACIONES:
            binarizacion.addItem(texto, valor)
        binarizacion.setToolTip(
            "Deja la imagen en blanco y negro puros. «Automático» elige el corte solo (Otsu).\n"
            "«Con umbral fijo» corta en el valor de Umbral."
        )
        umbral = crear_spinbox(*LIMITES_PREPROCESADO["umbral"])
        umbral.setToolTip("Solo cuenta con «Con umbral fijo». Cuanto más alto, menos píxeles quedan en blanco")
        grises = QCheckBox("Escala de grises")
        invertir = QCheckBox("Invertir colores")
        invertir.setToolTip("Texto claro sobre fondo oscuro → texto oscuro sobre fondo claro")

        self._agregar(cuadricula, 0, 0, "Escala", "preprocesado", "escala", escala)
        self._agregar(cuadricula, 0, 2, "Contraste", "preprocesado", "contraste", contraste)
        self._agregar(cuadricula, 1, 0, "Blanco y negro", "preprocesado", "binarizacion", binarizacion)
        self._agregar(cuadricula, 1, 2, "Umbral", "preprocesado", "umbral", umbral)
        self._agregar(cuadricula, 2, 0, None, "preprocesado", "escala_grises", grises)
        self._agregar(cuadricula, 2, 2, None, "preprocesado", "invertir", invertir)
        binarizacion.currentIndexChanged.connect(self._habilitar_umbral)
        return grupo

    def _crear_avanzado(self) -> QWidget:
        """El bucle, plegado: casi nunca hace falta tocarlo."""
        contenedor = QWidget()
        diseno = QVBoxLayout(contenedor)
        diseno.setContentsMargins(0, 0, 0, 0)
        self.boton_avanzado = QToolButton()
        self.boton_avanzado.setObjectName("plegable")
        self.boton_avanzado.setText("Avanzado: cuándo termina un diálogo")
        self.boton_avanzado.setCheckable(True)
        self.boton_avanzado.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.boton_avanzado.setArrowType(Qt.ArrowType.RightArrow)
        self.boton_avanzado.toggled.connect(self._plegar_avanzado)
        self.contenido_avanzado = self._crear_grupo_bucle()
        self.contenido_avanzado.hide()
        diseno.addWidget(self.boton_avanzado)
        diseno.addWidget(self.contenido_avanzado)
        return contenedor

    def _plegar_avanzado(self, abierto: bool) -> None:
        self.contenido_avanzado.setVisible(abierto)
        self.boton_avanzado.setArrowType(Qt.ArrowType.DownArrow if abierto else Qt.ArrowType.RightArrow)

    def _volver_a_valores_por_defecto(self) -> None:
        for clave, valor in BUCLE_POR_DEFECTO.items():
            mostrar_valor(self._controles[("bucle", clave)], valor)  # cada control escribe su valor

    def _crear_grupo_bucle(self) -> QGroupBox:
        grupo = QGroupBox()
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
        caracteres.setToolTip(
            "Las lecturas con menos letras o números se descartan como ruido,\n"
            "salvo respuestas cortas reales como \"No\" u \"Ok\""
        )
        similitud = crear_spinbox_decimal(*LIMITES_BUCLE["similitud_repetida"], paso=0.01)
        similitud.setToolTip(
            "Desde esta similitud, un texto que cambió una palabra actualiza el último\n"
            "diálogo en lugar de agregar otro"
        )

        self._agregar(cuadricula, 0, 0, "Capturar cada", "bucle", "intervalo_ms", intervalo)
        self._agregar(cuadricula, 0, 2, "Completo tras", "bucle", "tiempo_estable_ms", estable)
        self._agregar(cuadricula, 1, 0, "Cambio para releer", "bucle", "umbral_cambio", cambio)
        self._agregar(cuadricula, 1, 2, "Mínimo de letras", "bucle", "min_caracteres", caracteres)
        self._agregar(cuadricula, 2, 0, "Actualizar desde", "bucle", "similitud_repetida", similitud)
        self.boton_por_defecto = QPushButton("Valores por defecto")
        self.boton_por_defecto.setToolTip("Vuelve a los valores con los que viene el traductor")
        self.boton_por_defecto.clicked.connect(self._volver_a_valores_por_defecto)
        cuadricula.addWidget(self.boton_por_defecto, 2, 3, Qt.AlignmentFlag.AlignRight)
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
            if self._config is not None and _lo_que_lee(config) != _lo_que_lee(self._config):
                self.calibrar.descartar()
            self._config = config
            for (seccion, clave), control in self._controles.items():
                mostrar_valor(control, getattr(getattr(config, seccion), clave))
            self._habilitar_umbral()
            self._mostrar_motor()
        finally:
            self._cargando = False

    @property
    def config(self) -> Configuracion | None:
        """La configuración que usa la vista previa (con los cambios aún sin escribir)."""
        return self._config

    def usar_captura(self, captura: ConfigCaptura) -> None:
        """La región cambió fuera de esta pestaña: la vista previa lee la nueva."""
        if self._config is not None and captura != self._config.captura:
            self._config = replace(self._config, captura=captura)
            self.calibrar.descartar()

    def _cambiar(self, seccion: str, clave: str, valor: Valor) -> None:
        if self._cargando or self._config is None:
            return
        actual = getattr(self._config, seccion)
        if getattr(actual, clave) == valor:
            return
        self._config = replace(self._config, **{seccion: replace(actual, **{clave: valor})})
        self._escritor.cambiar(seccion, clave, valor)
        if seccion == "ocr":
            self._mostrar_motor()
        if seccion in ("preprocesado", "ocr"):
            self.calibrar.descartar()  # su "Ahora lee" ya no es cierto
            self.pedir_vista_previa()  # sin esperar al próximo segundo

    def _mostrar_motor(self) -> None:
        """Con RapidOCR, lo que solo sirve para el OCR de Windows se apaga."""
        elegido = self._config is not None and self._config.ocr.motor == "rapidocr"
        en_uso = elegido and instalado()
        self.nota_motor.setText(NOTA_RAPIDOCR if en_uso else FALTA_RAPIDOCR)
        self.nota_motor.setVisible(elegido)
        self.calibrar.setVisible(not en_uso)
        self.grupo_preprocesado.setEnabled(not en_uso)

    def _habilitar_umbral(self) -> None:
        self.umbral.setEnabled(self.binarizacion.currentData() == "umbral")

    # ---- Vista previa ----

    def pedir_vista_previa(self) -> None:
        if self._config is None or self._detenida or not self.isVisible():
            return
        if self.window().isMinimized():
            return
        if self._calibrando:
            return  # se pide al terminar
        if self._ocupado:
            self._pendiente = True  # se pide al llegar el resultado, con los valores de ese momento
            return
        self._arrancar_hilo()
        self._ocupado = True
        self._pedido.emit(self._config)

    def _arrancar_hilo(self) -> None:
        if self._hilo is None:
            self._hilo = QThread()
            self._trabajador.moveToThread(self._hilo)
            self._hilo.start()

    # ---- Calibración ----

    def _pedir_calibracion(self) -> None:
        if self._config is None or self._detenida:
            return
        # Si hay una lectura en curso, el hilo calibra al terminarla.
        self._arrancar_hilo()
        self._calibrando = True
        self._pedido_calibrar.emit(self._config)

    def _al_calibrar(
        self, config: Configuracion, hallada: calibracion.Calibracion | None, motivo: str
    ) -> None:
        self._calibrando = False
        if self._detenida or self._config is None:
            return
        if motivo:
            self.calibrar.mostrar_error(motivo)
        elif _lo_que_lee(config) != _lo_que_lee(self._config):
            self.calibrar.mostrar_error("Los ajustes cambiaron mientras calibraba. Presiona otra vez.")
        else:
            self.calibrar.mostrar(hallada)
        self.pedir_vista_previa()

    def _usar_preprocesado(self, preprocesado: ConfigPreprocesado) -> None:
        for (seccion, clave), control in self._controles.items():
            if seccion == "preprocesado":
                mostrar_valor(control, getattr(preprocesado, clave))  # cada control escribe su valor

    # ---- Resultados de la vista previa ----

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
        self._trabajador.cancelar()
        self.temporizador.stop()
        if self._hilo is not None:
            self._hilo.quit()
            self._hilo.wait()
            self._hilo = None


def _lo_que_lee(config: Configuracion) -> tuple:
    """Lo que hace que una calibración valga: región, idioma y ajustes de la imagen."""
    return config.captura, config.ocr, config.preprocesado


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
