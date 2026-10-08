"""Diagnóstico del OCR: muestra la imagen original, la procesada y el texto reconocido.

Por defecto captura la región configurada. Con --imagen usa un PNG guardado,
útil para ajustar el preprocesado sin tener el juego abierto. Los argumentos
de preprocesado reemplazan los valores de config.toml solo en esta ejecución.

Guarda en capturas/ la imagen original, la procesada y el texto reconocido.

Uso:
    python scripts/diagnosticar_ocr.py --retraso 5
    python scripts/diagnosticar_ocr.py --imagen capturas/region_20261007_183015.png
    python scripts/diagnosticar_ocr.py --imagen ... --escala 2 --binarizacion otsu --invertir
    python scripts/diagnosticar_ocr.py --sin-ventana
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))  # permite ejecutar el script sin instalar el paquete

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from traductor.captura import CapturadorRegion, ErrorCaptura  # noqa: E402
from traductor.configuracion import (  # noqa: E402
    BINARIZACIONES,
    RUTA_PREDETERMINADA,
    Configuracion,
    ConfigPreprocesado,
    ErrorConfiguracion,
    cargar_configuracion,
    reemplazar_preprocesado,
)
from traductor.imagen import guardar_png, leer_imagen  # noqa: E402
from traductor.ocr import ErrorOCR, OCRWindows, ResultadoOCR  # noqa: E402
from traductor.preprocesado import preprocesar  # noqa: E402

CARPETA_CAPTURAS = RAIZ / "capturas"
CAMPOS_PREPROCESADO = tuple(ConfigPreprocesado.__dataclass_fields__)
NOMBRE_VENTANA = "Diagnostico OCR"
ANCHO_MAXIMO_VISTA = 1800
ALTO_BARRA_TITULO = 40
SEPARADOR = "-" * 60


def leer_argumentos() -> argparse.Namespace:
    analizador = argparse.ArgumentParser(
        description="Muestra la imagen original, la procesada y el texto que reconoce el OCR."
    )
    analizador.add_argument(
        "--config", type=Path, default=RUTA_PREDETERMINADA, help="ruta al archivo config.toml"
    )
    origen = analizador.add_mutually_exclusive_group()
    origen.add_argument(
        "--imagen", type=Path, help="usa esta imagen en lugar de capturar la pantalla"
    )
    origen.add_argument(
        "--retraso",
        type=int,
        default=0,
        metavar="SEGUNDOS",
        help="espera antes de capturar, para cambiar a la ventana del juego",
    )
    analizador.add_argument(
        "--sin-ventana",
        action="store_true",
        help="no abre la ventana de imágenes; solo muestra el texto y guarda los archivos",
    )

    grupo = analizador.add_argument_group(
        "preprocesado", "reemplazan los valores de [preprocesado] solo en esta ejecución"
    )
    grupo.add_argument("--escala", type=float, help="factor de tamaño (0.25 a 4.0)")
    grupo.add_argument("--escala-grises", action=argparse.BooleanOptionalAction)
    grupo.add_argument("--contraste", type=float, help="1.0 = sin cambio (0.1 a 5.0)")
    grupo.add_argument("--binarizacion", choices=BINARIZACIONES)
    grupo.add_argument("--umbral", type=int, help="0 a 255, solo con --binarizacion umbral")
    grupo.add_argument("--invertir", action=argparse.BooleanOptionalAction)
    return analizador.parse_args()


def esperar(segundos: int) -> None:
    for restante in range(segundos, 0, -1):
        print(f"Capturando en {restante}...")
        time.sleep(1)


def obtener_original(argumentos: argparse.Namespace, config: Configuracion) -> np.ndarray:
    if argumentos.imagen is not None:
        return leer_imagen(argumentos.imagen)
    esperar(argumentos.retraso)
    with CapturadorRegion(config.captura) as capturador:
        return capturador.capturar()


def mostrar_resultado(
    preprocesado: ConfigPreprocesado,
    original: np.ndarray,
    procesada: np.ndarray,
    resultado: ResultadoOCR,
    idioma: str,
    milisegundos: float,
) -> None:
    valores = ", ".join(f"{clave}={valor}" for clave, valor in asdict(preprocesado).items())
    print(f"Preprocesado: {valores}")
    print(f"Imagen original: {_medidas(original)}  procesada: {_medidas(procesada)}")
    print(f"OCR ({idioma}): {milisegundos:.0f} ms, {len(resultado.lineas)} línea(s)")
    print(SEPARADOR)
    if resultado.lineas:
        for numero, linea in enumerate(resultado.lineas, start=1):
            print(f"{numero:>3} | {linea}")
    else:
        print("(no se reconoció texto)")
    print(SEPARADOR)


def guardar_archivos(original: np.ndarray, procesada: np.ndarray, resultado: ResultadoOCR) -> None:
    base = CARPETA_CAPTURAS / f"diagnostico_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    guardar_png(base.with_name(base.name + "_original.png"), original)
    guardar_png(base.with_name(base.name + "_procesada.png"), procesada)
    base.with_name(base.name + "_texto.txt").write_text(resultado.texto + "\n", encoding="utf-8")
    print(f"Archivos guardados en {CARPETA_CAPTURAS} con el prefijo {base.name}")


def componer_vista(original: np.ndarray, procesada: np.ndarray) -> np.ndarray:
    """Apila la imagen original sobre la procesada, al mismo ancho y con un título cada una."""
    ancho = min(ANCHO_MAXIMO_VISTA, original.shape[1])
    return np.vstack(
        [
            _panel(original, f"Original ({_medidas(original)})", ancho),
            _panel(procesada, f"Procesada ({_medidas(procesada)})", ancho),
        ]
    )


def mostrar_ventana(vista: np.ndarray) -> None:
    print("Presiona cualquier tecla sobre la ventana, o ciérrala, para terminar.")
    cv2.namedWindow(NOMBRE_VENTANA, cv2.WINDOW_AUTOSIZE)
    cv2.imshow(NOMBRE_VENTANA, vista)
    while True:
        if cv2.waitKey(100) != -1:
            break
        if cv2.getWindowProperty(NOMBRE_VENTANA, cv2.WND_PROP_VISIBLE) < 1:
            break
    cv2.destroyAllWindows()


def _panel(imagen: np.ndarray, titulo: str, ancho: int) -> np.ndarray:
    if imagen.ndim == 2:
        imagen = cv2.cvtColor(imagen, cv2.COLOR_GRAY2BGR)
    alto = round(imagen.shape[0] * ancho / imagen.shape[1])
    interpolacion = cv2.INTER_AREA if ancho < imagen.shape[1] else cv2.INTER_LINEAR
    redimensionada = cv2.resize(imagen, (ancho, alto), interpolation=interpolacion)
    barra = np.full((ALTO_BARRA_TITULO, ancho, 3), 40, np.uint8)
    cv2.putText(barra, titulo, (10, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
    return np.vstack([barra, redimensionada])


def _medidas(imagen: np.ndarray) -> str:
    return f"{imagen.shape[1]}x{imagen.shape[0]}"


def main() -> int:
    argumentos = leer_argumentos()
    try:
        config = cargar_configuracion(argumentos.config)
        cambios = {
            campo: getattr(argumentos, campo)
            for campo in CAMPOS_PREPROCESADO
            if getattr(argumentos, campo) is not None
        }
        preprocesado = reemplazar_preprocesado(config.preprocesado, **cambios)
        # Se crea antes de capturar para avisar enseguida si falta el idioma de OCR.
        motor = OCRWindows(config.ocr.idioma)
        original = obtener_original(argumentos, config)
        procesada = preprocesar(original, preprocesado)
        inicio = time.perf_counter()
        resultado = asyncio.run(motor.reconocer(procesada))
        milisegundos = (time.perf_counter() - inicio) * 1000
    except (ErrorConfiguracion, ErrorCaptura, ErrorOCR, FileNotFoundError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    mostrar_resultado(preprocesado, original, procesada, resultado, motor.idioma, milisegundos)
    guardar_archivos(original, procesada, resultado)
    if not argumentos.sin_ventana:
        mostrar_ventana(componer_vista(original, procesada))
    return 0


if __name__ == "__main__":
    sys.exit(main())
