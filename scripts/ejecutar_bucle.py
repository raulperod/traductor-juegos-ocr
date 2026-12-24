"""Ejecuta el bucle de captura y muestra cada diálogo estabilizado con su hora.

Con --detalle muestra además cada ciclo (diferencia de imagen, duración del
OCR y texto leído), útil para ajustar los valores de [bucle]. Con --traducir
muestra la traducción debajo de cada diálogo.

Uso:
    python scripts/ejecutar_bucle.py
    python scripts/ejecutar_bucle.py --detalle
    python scripts/ejecutar_bucle.py --traducir
Detener con Ctrl+C.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))  # permite ejecutar el script sin instalar el paquete

from traductor.bucle import BucleCaptura, ResultadoCiclo  # noqa: E402
from traductor.captura import CapturadorRegion, ErrorCaptura  # noqa: E402
from traductor.configuracion import (  # noqa: E402
    RUTA_PREDETERMINADA,
    ErrorConfiguracion,
    cargar_configuracion,
)
from traductor.estabilizador import Dialogo  # noqa: E402
from traductor.ocr import ErrorOCR, crear_motor_ocr  # noqa: E402
from traductor.traduccion import ErrorTraduccion, Traductor, crear_traductor  # noqa: E402

LARGO_MAXIMO_DETALLE = 90


@dataclass
class Estadisticas:
    inicio: float = field(default_factory=time.monotonic)
    ciclos: int = 0
    ocr_ejecutados: int = 0
    ocr_ms_total: float = 0.0
    dialogos: int = 0

    def registrar(self, resultado: ResultadoCiclo) -> None:
        self.ciclos += 1
        if resultado.ocr_ms is not None:
            self.ocr_ejecutados += 1
            self.ocr_ms_total += resultado.ocr_ms
        if resultado.dialogo is not None:
            self.dialogos += 1

    def resumen(self) -> str:
        segundos = time.monotonic() - self.inicio
        porcentaje = 100 * self.ocr_ejecutados / self.ciclos if self.ciclos else 0
        media = self.ocr_ms_total / self.ocr_ejecutados if self.ocr_ejecutados else 0
        return (
            f"Resumen: {self.ciclos} ciclos en {segundos:.1f} s; OCR en {self.ocr_ejecutados} "
            f"({porcentaje:.0f} %), media {media:.0f} ms; {self.dialogos} diálogo(s)."
        )


def leer_argumentos() -> argparse.Namespace:
    analizador = argparse.ArgumentParser(
        description="Ejecuta el bucle de captura y muestra los diálogos estabilizados."
    )
    analizador.add_argument(
        "--config", type=Path, default=RUTA_PREDETERMINADA, help="ruta al archivo config.toml"
    )
    analizador.add_argument(
        "--detalle", action="store_true", help="muestra también cada ciclo del bucle"
    )
    analizador.add_argument(
        "--traducir", action="store_true", help="muestra la traducción de cada diálogo"
    )
    return analizador.parse_args()


def linea_dialogo(dialogo: Dialogo) -> str:
    hora = datetime.now().strftime("%H:%M:%S")
    marca = "(amplía la anterior) " if dialogo.amplia_anterior else ""
    return f"[{hora}] {marca}{dialogo.texto}"


def linea_detalle(resultado: ResultadoCiclo) -> str:
    ocr = f"OCR {resultado.ocr_ms:4.0f} ms" if resultado.ocr_ms is not None else "sin OCR    "
    texto = resultado.texto
    if len(texto) > LARGO_MAXIMO_DETALLE:
        texto = texto[: LARGO_MAXIMO_DETALLE - 1] + "…"
    return f"    dif {resultado.diferencia:6.1f}  {ocr} | {texto}"


async def mostrar_ciclos(
    bucle: BucleCaptura,
    estadisticas: Estadisticas,
    detalle: bool,
    traductor: Traductor | None,
) -> None:
    async for resultado in bucle.ejecutar():
        estadisticas.registrar(resultado)
        if detalle:
            print(linea_detalle(resultado))
        if resultado.dialogo is None:
            continue
        print(linea_dialogo(resultado.dialogo))
        if traductor is not None:
            inicio = time.perf_counter()
            traduccion = await traductor.traducir(resultado.dialogo.texto)
            print(f"           → {traduccion}  ({(time.perf_counter() - inicio) * 1000:.0f} ms)")


def main() -> int:
    argumentos = leer_argumentos()
    try:
        config = cargar_configuracion(argumentos.config)
        motor = crear_motor_ocr(config.ocr)
        traductor = crear_traductor(config) if argumentos.traducir else None
        capturador = CapturadorRegion(config.captura)
    except (ErrorConfiguracion, ErrorCaptura, ErrorOCR, ErrorTraduccion) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    c = config.captura
    print(
        f"Capturando la región ({c.izquierda}, {c.arriba}) de {c.ancho}x{c.alto} "
        f"del monitor {c.monitor} cada {config.bucle.intervalo_ms} ms. Ctrl+C para detener."
    )
    estadisticas = Estadisticas()
    bucle = BucleCaptura(capturador, motor, config.preprocesado, config.bucle)
    try:
        with capturador:
            asyncio.run(mostrar_ciclos(bucle, estadisticas, argumentos.detalle, traductor))
    except KeyboardInterrupt:
        pass
    except (ErrorOCR, ErrorTraduccion) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    finally:
        print(estadisticas.resumen())
    return 0


if __name__ == "__main__":
    sys.exit(main())
