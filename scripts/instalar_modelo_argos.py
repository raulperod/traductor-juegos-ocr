"""Descarga e instala el modelo de traducción inglés → español de Argos Translate.

El enlace de descarga se toma del índice oficial de paquetes de Argos. El
modelo se instala en la ruta [argos].ruta_modelo de config.toml.

Uso:
    python scripts/instalar_modelo_argos.py
    python scripts/instalar_modelo_argos.py --forzar          reinstala aunque ya exista
    python scripts/instalar_modelo_argos.py --archivo X.argosmodel   instala un archivo ya descargado
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))  # permite ejecutar el script sin instalar el paquete

from traductor.configuracion import (  # noqa: E402
    RUTA_PREDETERMINADA,
    ErrorConfiguracion,
    cargar_configuracion,
)
from traductor.traduccion.argos import (  # noqa: E402
    IDIOMA_DESTINO,
    IDIOMA_ORIGEN,
    instalar_modelo,
    verificar_modelo,
)
from traductor.traduccion.base import ErrorTraduccion  # noqa: E402

INDICE_ARGOS = "https://raw.githubusercontent.com/argosopentech/argospm-index/main/index.json"
# El servidor de modelos de Argos rechaza el agente por defecto de urllib.
AGENTE = "ArgosTranslate"
TAMANO_BLOQUE = 1 << 20  # 1 MB


def leer_argumentos() -> argparse.Namespace:
    analizador = argparse.ArgumentParser(
        description="Descarga e instala el modelo de traducción en→es de Argos Translate."
    )
    analizador.add_argument(
        "--config", type=Path, default=RUTA_PREDETERMINADA, help="ruta al archivo config.toml"
    )
    analizador.add_argument(
        "--archivo", type=Path, help="instala desde un archivo .argosmodel ya descargado"
    )
    analizador.add_argument(
        "--forzar", action="store_true", help="reinstala aunque el modelo ya esté instalado"
    )
    return analizador.parse_args()


def buscar_enlace() -> str:
    """Devuelve el enlace de descarga del paquete en→es según el índice oficial."""
    with urllib.request.urlopen(_peticion(INDICE_ARGOS), timeout=30) as respuesta:
        indice = json.load(respuesta)
    for paquete in indice:
        if (paquete.get("from_code"), paquete.get("to_code")) == (IDIOMA_ORIGEN, IDIOMA_DESTINO):
            for enlace in paquete.get("links", []):
                if enlace.startswith("https://"):
                    return enlace
    raise ErrorTraduccion(
        f"El índice de Argos no tiene un paquete {IDIOMA_ORIGEN}→{IDIOMA_DESTINO} descargable"
    )


def descargar(enlace: str, destino: Path) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(_peticion(enlace), timeout=60) as respuesta:
        total = int(respuesta.headers.get("Content-Length") or 0)
        descargado = 0
        with destino.open("wb") as archivo:
            while bloque := respuesta.read(TAMANO_BLOQUE):
                archivo.write(bloque)
                descargado += len(bloque)
                if total:
                    print(
                        f"\rDescargando... {100 * descargado / total:3.0f} % "
                        f"({descargado / 1e6:.1f} de {total / 1e6:.1f} MB)",
                        end="",
                        flush=True,
                    )
    print()


def _peticion(url: str) -> urllib.request.Request:
    return urllib.request.Request(url, headers={"User-Agent": AGENTE})


def main() -> int:
    argumentos = leer_argumentos()
    try:
        destino = cargar_configuracion(argumentos.config).argos.ruta_modelo
    except ErrorConfiguracion as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    if not argumentos.forzar and argumentos.archivo is None:
        try:
            verificar_modelo(destino)
            print(f"El modelo ya está instalado en {destino}. Usa --forzar para reinstalarlo.")
            return 0
        except ErrorTraduccion:
            pass

    descarga = destino.with_name(destino.name + ".argosmodel.descarga")
    paquete = argumentos.archivo
    try:
        if paquete is None:
            enlace = buscar_enlace()
            print(f"Descargando {enlace}")
            descargar(enlace, descarga)
            paquete = descarga
        print(f"Instalando en {destino}...")
        instalar_modelo(paquete, destino)
    except urllib.error.URLError as error:
        print(
            f"Error: no se pudo descargar el modelo ({error}). Revisa la conexión, o descarga "
            "el archivo .argosmodel a mano y usa --archivo.",
            file=sys.stderr,
        )
        return 1
    except (ErrorTraduccion, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    finally:
        descarga.unlink(missing_ok=True)

    print("Modelo instalado correctamente.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
