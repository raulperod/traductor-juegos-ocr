"""Carga y validación de config.toml.

Cada sección del archivo se convierte en una dataclass inmutable. Los errores
del usuario (archivo faltante, sintaxis, valores inválidos) se reportan con
ErrorConfiguracion y un mensaje en español que indica qué corregir.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

RUTA_PREDETERMINADA = Path(__file__).resolve().parent.parent / "config.toml"


class ErrorConfiguracion(Exception):
    """El archivo de configuración falta, no se puede leer o tiene valores inválidos."""


@dataclass(frozen=True)
class ConfigCaptura:
    """Región de pantalla a capturar, en píxeles físicos relativos al monitor."""

    monitor: int
    izquierda: int
    arriba: int
    ancho: int
    alto: int


@dataclass(frozen=True)
class Configuracion:
    captura: ConfigCaptura


def cargar_configuracion(ruta: Path | str = RUTA_PREDETERMINADA) -> Configuracion:
    """Lee el archivo TOML y devuelve la configuración validada."""
    ruta = Path(ruta)
    try:
        # utf-8-sig acepta archivos guardados con BOM (PowerShell 5.1, algunos editores).
        datos = tomllib.loads(ruta.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise ErrorConfiguracion(f"No se encontró el archivo de configuración: {ruta}") from None
    except tomllib.TOMLDecodeError as error:
        raise ErrorConfiguracion(f"Error de sintaxis en {ruta}: {error}") from None

    return Configuracion(captura=_leer_captura(datos))


def _leer_captura(datos: dict[str, Any]) -> ConfigCaptura:
    seccion = _obtener_seccion(datos, "captura")
    return ConfigCaptura(
        monitor=_leer_entero(seccion, "captura", "monitor", minimo=1),
        izquierda=_leer_entero(seccion, "captura", "izquierda", minimo=0),
        arriba=_leer_entero(seccion, "captura", "arriba", minimo=0),
        ancho=_leer_entero(seccion, "captura", "ancho", minimo=1),
        alto=_leer_entero(seccion, "captura", "alto", minimo=1),
    )


def _obtener_seccion(datos: dict[str, Any], nombre: str) -> dict[str, Any]:
    seccion = datos.get(nombre)
    if not isinstance(seccion, dict):
        raise ErrorConfiguracion(f"Falta la sección [{nombre}] en config.toml")
    return seccion


def _leer_entero(seccion: dict[str, Any], nombre_seccion: str, clave: str, minimo: int) -> int:
    if clave not in seccion:
        raise ErrorConfiguracion(f"Falta el valor '{clave}' en la sección [{nombre_seccion}]")
    valor = seccion[clave]
    # bool es subclase de int en Python; true/false no son coordenadas válidas.
    if isinstance(valor, bool) or not isinstance(valor, int):
        raise ErrorConfiguracion(
            f"[{nombre_seccion}].{clave} debe ser un número entero (valor recibido: {valor!r})"
        )
    if valor < minimo:
        raise ErrorConfiguracion(
            f"[{nombre_seccion}].{clave} debe ser mayor o igual a {minimo} (valor recibido: {valor})"
        )
    return valor
