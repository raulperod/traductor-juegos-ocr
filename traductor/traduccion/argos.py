"""Motor de traducción con los modelos de Argos Translate, ejecutados con CTranslate2.

Se usa el modelo de Argos directamente (CTranslate2 + SentencePiece) en lugar
del paquete argostranslate, que arrastra torch y otras dependencias pesadas
que no hacen falta para traducir.

Estructura de un modelo instalado (paquete .argosmodel descomprimido):
    model/model.bin        modelo de CTranslate2
    sentencepiece.model    tokenizador
    metadata.json          idiomas de origen y destino
"""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import zipfile
from collections.abc import Sequence
from pathlib import Path

import ctranslate2
import sentencepiece

from traductor.traduccion.base import ErrorTraduccion, LineaContexto

IDIOMA_ORIGEN = "en"
IDIOMA_DESTINO = "es"
ARCHIVOS_MODELO = ("model/model.bin", "sentencepiece.model", "metadata.json")
INSTRUCCIONES_INSTALACION = "Para instalarlo ejecuta: python scripts\\instalar_modelo_argos.py"

# Parámetros de decodificación iguales a los de Argos Translate.
TAMANO_HAZ = 4
LARGO_MAXIMO_TOKENS = 256

# Fin de oración: . ! ? o … (opcionalmente seguidos de comilla o paréntesis de
# cierre) y después espacio. Dos lookbehind porque cada uno debe tener ancho fijo.
_FIN_DE_ORACION = re.compile(r"(?<=[.!?…])\s+|(?<=[.!?…][\"'”’)\]])\s+")
# Abreviaturas que terminan en punto sin cerrar la oración.
ABREVIATURAS = frozenset(
    {"mr.", "mrs.", "ms.", "dr.", "st.", "sr.", "jr.", "prof.", "capt.", "lt.", "sgt.", "vs."}
)


class TraductorArgos:
    nombre = "argos"

    def __init__(self, ruta_modelo: Path, hilos: int = 0) -> None:
        verificar_modelo(ruta_modelo)
        try:
            self._modelo = ctranslate2.Translator(
                str(ruta_modelo / "model"), device="cpu", intra_threads=hilos
            )
            # Se pasa el contenido y no la ruta para evitar problemas con rutas no ASCII.
            self._tokenizador = sentencepiece.SentencePieceProcessor(
                model_proto=(ruta_modelo / "sentencepiece.model").read_bytes()
            )
        except (RuntimeError, OSError) as error:
            raise ErrorTraduccion(
                f"No se pudo cargar el modelo de Argos en {ruta_modelo}: {error}"
            ) from None

    async def traducir(
        self, texto: str, contexto: Sequence[LineaContexto] = (), hablante: str = ""
    ) -> str:
        # La traducción usa mucha CPU: se ejecuta en otro hilo para no bloquear el bucle.
        return await asyncio.to_thread(self.traducir_sincrono, texto)

    def traducir_sincrono(self, texto: str) -> str:
        oraciones = dividir_oraciones(texto)
        if not oraciones:
            return ""
        tokens = [self._tokenizador.encode(oracion, out_type=str) for oracion in oraciones]
        resultados = self._modelo.translate_batch(
            tokens,
            beam_size=TAMANO_HAZ,
            max_decoding_length=LARGO_MAXIMO_TOKENS,
            replace_unknowns=True,
        )
        return " ".join(
            self._tokenizador.decode(resultado.hypotheses[0]) for resultado in resultados
        )


def dividir_oraciones(texto: str) -> list[str]:
    """Divide el texto en oraciones; los modelos de Argos traducen mejor de a una."""
    oraciones: list[str] = []
    for fragmento in _FIN_DE_ORACION.split(texto.strip()):
        if not fragmento:
            continue
        if oraciones and oraciones[-1].split()[-1].lower() in ABREVIATURAS:
            oraciones[-1] = f"{oraciones[-1]} {fragmento}"
        else:
            oraciones.append(fragmento)
    return oraciones


def verificar_modelo(ruta: Path) -> None:
    """Comprueba que en ruta haya un modelo de Argos en→es completo."""
    faltantes = [archivo for archivo in ARCHIVOS_MODELO if not (ruta / archivo).is_file()]
    if faltantes:
        raise ErrorTraduccion(
            f"No hay un modelo de Argos instalado en {ruta} "
            f"(faltan: {', '.join(faltantes)}).\n{INSTRUCCIONES_INSTALACION}"
        )
    try:
        metadatos = json.loads((ruta / "metadata.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ErrorTraduccion(f"No se pudo leer {ruta / 'metadata.json'}: {error}") from None
    idiomas = (metadatos.get("from_code"), metadatos.get("to_code"))
    if idiomas != (IDIOMA_ORIGEN, IDIOMA_DESTINO):
        raise ErrorTraduccion(
            f"El modelo en {ruta} traduce {idiomas[0]}→{idiomas[1]}, "
            f"se esperaba {IDIOMA_ORIGEN}→{IDIOMA_DESTINO}.\n{INSTRUCCIONES_INSTALACION}"
        )


def instalar_modelo(paquete: Path, destino: Path) -> None:
    """Descomprime un paquete .argosmodel en destino, reemplazando una instalación anterior.

    El paquete contiene una sola carpeta raíz (p. ej. en_es/) con el modelo.
    Se descomprime primero en una carpeta temporal y solo se reemplaza el
    destino si el modelo es válido.
    """
    temporal = destino.with_name(destino.name + ".instalando")
    shutil.rmtree(temporal, ignore_errors=True)
    try:
        try:
            with zipfile.ZipFile(paquete) as archivo_zip:
                raices = {nombre.split("/", 1)[0] for nombre in archivo_zip.namelist()}
                if len(raices) != 1:
                    raise ErrorTraduccion(
                        f"{paquete} no tiene la estructura de un paquete de Argos "
                        "(se esperaba una sola carpeta raíz)"
                    )
                archivo_zip.extractall(temporal)
        except zipfile.BadZipFile:
            raise ErrorTraduccion(f"{paquete} no es un paquete .argosmodel válido") from None
        contenido = temporal / raices.pop()
        verificar_modelo(contenido)
        shutil.rmtree(destino, ignore_errors=True)
        destino.parent.mkdir(parents=True, exist_ok=True)
        contenido.rename(destino)
    finally:
        shutil.rmtree(temporal, ignore_errors=True)
