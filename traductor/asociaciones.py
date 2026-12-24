"""La ventana de cada juego y su perfil: perfiles/ventanas.json, {perfil: {titulo, clase}}.

No va en el archivo del perfil, que es una copia de config.toml y se reescribe entera.
Los nombres de perfil no distinguen mayúsculas, como los archivos en Windows.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from traductor.configuracion import ErrorConfiguracion, escribir_atomico

ARCHIVO = "ventanas.json"


@dataclass(frozen=True)
class Ventana:
    titulo: str
    """El título de una ventana o, en una asociación, la parte que se busca en él."""
    clase: str
    """Tipo interno de la ventana en Windows ("UnityWndClass"); en una asociación,
    vacío = cualquiera."""


Asociaciones = dict[str, Ventana]


def leer_asociaciones(carpeta: Path) -> Asociaciones:
    ruta = carpeta / ARCHIVO
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8-sig"))
        ventanas = {perfil: Ventana(valor["titulo"], valor["clase"]) for perfil, valor in datos.items()}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise ErrorConfiguracion(f"No se pudo leer {ruta}: {error}") from None
    except (AttributeError, KeyError, TypeError):
        raise ErrorConfiguracion(f"No se pudo leer {ruta}: no tiene el formato esperado") from None
    if not all(isinstance(texto, str) for v in ventanas.values() for texto in (v.titulo, v.clase)):
        raise ErrorConfiguracion(f"No se pudo leer {ruta}: no tiene el formato esperado")
    return ventanas


def asociar(carpeta: Path, perfil: str, ventana: Ventana) -> None:
    _guardar(carpeta, {**_sin(leer_asociaciones(carpeta), perfil), perfil: ventana})


def quitar(carpeta: Path, perfil: str) -> None:
    antes = leer_asociaciones(carpeta)
    despues = _sin(antes, perfil)
    if despues != antes:
        _guardar(carpeta, despues)


def renombrar(carpeta: Path, viejo: str, nuevo: str) -> None:
    ventana = ventana_de(leer_asociaciones(carpeta), viejo)
    if ventana is not None:
        _guardar(carpeta, {**_sin(leer_asociaciones(carpeta), viejo), nuevo: ventana})


def ventana_de(asociaciones: Asociaciones, perfil: str) -> Ventana | None:
    return next((v for p, v in asociaciones.items() if p.casefold() == perfil.casefold()), None)


def perfil_de(ventana: Ventana, asociaciones: Asociaciones, activo: str) -> str | None:
    """El perfil de esa ventana. Si coinciden varios, el del título más largo (el más
    preciso) y, entre iguales, el activo."""
    candidatos = [
        perfil
        for perfil, asociada in asociaciones.items()
        if asociada.titulo.strip()
        and asociada.titulo.casefold() in ventana.titulo.casefold()
        and asociada.clase in ("", ventana.clase)
    ]
    return max(
        candidatos,
        key=lambda perfil: (len(asociaciones[perfil].titulo), perfil.casefold() == activo.casefold()),
        default=None,
    )


def _sin(asociaciones: Asociaciones, perfil: str) -> Asociaciones:
    return {p: v for p, v in asociaciones.items() if p.casefold() != perfil.casefold()}


def _guardar(carpeta: Path, asociaciones: Asociaciones) -> None:
    try:
        carpeta.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise ErrorConfiguracion(f"No se pudo crear la carpeta {carpeta}: {error}") from None
    datos = {perfil: asdict(ventana) for perfil, ventana in asociaciones.items()}
    escribir_atomico(carpeta / ARCHIVO, json.dumps(datos, ensure_ascii=False, indent=2).encode("utf-8"))
