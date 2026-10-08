"""Instala en Ollama el modelo de traducción Hy-MT2-1.8B (Tencent) como "hy-mt2:1.8b".

Es más liviano que gemma2:9b (~2.3 GB de memoria de video en lugar de ~6.8 GB),
útil con juegos pesados. Descarga el GGUF oficial (Q8_0, 1.9 GB) de Hugging Face
y lo crea con la plantilla de conversación corregida: la que Ollama toma del
archivo está rota y el modelo respondería basura. Para usarlo, elegirlo en el
menú (pestaña Traducción) o poner [ollama].modelo = "hy-mt2:1.8b" en config.toml.

Uso (con Ollama abierto):
    python scripts/instalar_hy_mt2.py
    python scripts/instalar_hy_mt2.py --forzar      lo vuelve a crear aunque ya exista
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))  # permite ejecutar el script sin instalar el paquete

from traductor.configuracion import (  # noqa: E402
    RUTA_PREDETERMINADA,
    ErrorConfiguracion,
    cargar_configuracion,
)
from traductor.traduccion.base import ErrorTraduccion  # noqa: E402
from traductor.traduccion.ollama import MODELO_HY_MT2, ORIGEN_HY_MT2, instalar_hy_mt2  # noqa: E402


def leer_argumentos() -> argparse.Namespace:
    analizador = argparse.ArgumentParser(
        description=f"Instala Hy-MT2-1.8B en Ollama como {MODELO_HY_MT2}."
    )
    analizador.add_argument(
        "--config", type=Path, default=RUTA_PREDETERMINADA, help="ruta al archivo config.toml"
    )
    analizador.add_argument(
        "--forzar", action="store_true", help="lo vuelve a crear aunque ya esté instalado"
    )
    return analizador.parse_args()


def main() -> int:
    argumentos = leer_argumentos()
    try:
        url = cargar_configuracion(argumentos.config).ollama.url
        print(f"Descargando {ORIGEN_HY_MT2} (1.9 GB) y creando {MODELO_HY_MT2}; puede tardar unos minutos...")
        if not instalar_hy_mt2(url, forzar=argumentos.forzar):
            print(f"{MODELO_HY_MT2} ya está instalado (usa --forzar para volver a crearlo).")
            return 0
    except (ErrorConfiguracion, ErrorTraduccion) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    print(f'Listo. Para usarlo: elígelo en el menú (pestaña Traducción) o pon modelo = "{MODELO_HY_MT2}" en [ollama].')
    return 0


if __name__ == "__main__":
    sys.exit(main())
