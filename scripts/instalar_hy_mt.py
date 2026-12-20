"""Instala en Ollama un modelo de traducción Hy-MT (Tencent) con su plantilla correcta.

Modelos que conoce (traductor.traduccion.ollama.MODELOS_HY_MT):
    hy-mt2:1.8b   el de por defecto: ~2.3 GB de memoria de video, para juegos pesados
    hy-mt3:1.8b   la versión nueva del anterior, con la misma calidad
    hy-mt3:7b     ~5.7 GB y menos errores, para juegos que dejan memoria libre

Descarga el GGUF oficial de Hugging Face y lo crea con la plantilla de conversación
oficial: la que Ollama toma del archivo no sirve (Hy-MT2 respondía basura y la del 7B
perdería el contexto). Por eso no se instalan con "ollama pull". Para usarlo, elígelo
en el menú (pestaña Traducción) o ponlo en [ollama].modelo de config.toml.

Uso (con Ollama abierto):
    python scripts/instalar_hy_mt.py                      el de [ollama].modelo, o hy-mt2:1.8b
    python scripts/instalar_hy_mt.py --modelo hy-mt3:7b
    python scripts/instalar_hy_mt.py --forzar             lo vuelve a crear aunque ya exista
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
from traductor.traduccion.ollama import (  # noqa: E402
    MODELOS_HY_MT,
    instalar_hy_mt,
    modelo_hy_mt_a_instalar,
)


def leer_argumentos() -> argparse.Namespace:
    analizador = argparse.ArgumentParser(description="Instala un modelo Hy-MT en Ollama.")
    analizador.add_argument(
        "--modelo",
        choices=list(MODELOS_HY_MT),
        help="cuál instalar (por defecto, el de [ollama].modelo si es Hy-MT, o hy-mt2:1.8b)",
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
        ollama = cargar_configuracion(argumentos.config).ollama
        modelo = argumentos.modelo or modelo_hy_mt_a_instalar(ollama.modelo)
        print(f"Instalando {modelo}. Si falta, se descarga {MODELOS_HY_MT[modelo].origen}, "
              "y eso puede tardar unos minutos…")
        if not instalar_hy_mt(ollama.url, modelo, forzar=argumentos.forzar):
            print(f"{modelo} ya está instalado (usa --forzar para volver a crearlo).")
            return 0
    except (ErrorConfiguracion, ErrorTraduccion) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    print(f'Listo. Para usarlo: elígelo en el menú (pestaña Traducción) o pon modelo = "{modelo}" en [ollama].')
    return 0


if __name__ == "__main__":
    sys.exit(main())
