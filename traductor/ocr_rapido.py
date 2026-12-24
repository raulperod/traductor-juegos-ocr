"""RapidOCR: motor opcional para texto sobre fondos difíciles (PP-OCRv6 con onnxruntime).

Lee mucho mejor que el de Windows sobre un paisaje o con grano, pero cada lectura cuesta
unos 200 a 350 ms en lugar de 5 a 20. Se instala aparte (scripts/instalar_rapidocr.py) y
corre en el procesador, sin internet: los modelos vienen en el paquete.
"""

from __future__ import annotations

import asyncio
import importlib.util
import threading
from pathlib import Path
from typing import Any

import numpy as np

from traductor.ocr import MotorOCR, ResultadoOCR

HILOS = 2
"""Con más hilos termina antes, pero le quita más procesador al juego."""
LADO_DETECCION = 960
"""Ancho al que se achica la imagen para buscar dónde hay texto (lo más caro). Las letras
se leen después en la imagen grande."""
ANCHO_GRANDE = 2880
LADO_DETECCION_GRANDE = 1280
"""En una región más ancha, con 960 se perdía la letra de 26 px."""
LADO_MAXIMO = 2800
MODELO_DETECCION = "PP-OCRv6_det_small.onnx"
MODELO_LECTURA = "PP-OCRv6_rec_small.onnx"


def instalado() -> bool:
    return all(importlib.util.find_spec(nombre) for nombre in ("rapidocr", "onnxruntime"))


class OCRRapido(MotorOCR):
    imagen_cruda = True
    descanso_s = 1.0

    def __init__(self) -> None:
        self._lector: Any = None
        self._cerrojo = threading.Lock()  # el lector guarda estado entre sus pasos

    async def reconocer(self, imagen: np.ndarray) -> ResultadoOCR:
        return await asyncio.to_thread(self._leer, imagen)

    def _leer(self, imagen: np.ndarray) -> ResultadoOCR:
        with self._cerrojo:
            if self._lector is None:
                self._lector = _crear_lector()  # la primera vez tarda más de un segundo
            grande = imagen.shape[1] > ANCHO_GRANDE
            self._lector.text_det.limit_side_len = LADO_DETECCION_GRANDE if grande else LADO_DETECCION
            salida = self._lector(imagen)
        if salida.boxes is None or salida.txts is None:
            return ResultadoOCR(lineas=())
        return ResultadoOCR(lineas=juntar_renglones(salida.boxes, salida.txts))


def juntar_renglones(cajas: Any, textos: Any) -> tuple[str, ...]:
    """Las cajas de texto en orden de lectura; las que están a la misma altura van juntas."""
    renglones: list[tuple[float, list[tuple[float, str]]]] = []
    for caja, texto in sorted(zip(cajas, textos), key=lambda par: par[0][:, 1].mean()):
        centro, alto = caja[:, 1].mean(), np.ptp(caja[:, 1])
        trozo = (caja[:, 0].min(), texto)
        if renglones and centro - renglones[-1][0] < alto / 2:
            renglones[-1][1].append(trozo)
        else:
            renglones.append((centro, [trozo]))
    return tuple(" ".join(texto for _, texto in sorted(trozos)) for _, trozos in renglones)


def _crear_lector() -> Any:
    import onnxruntime
    import rapidocr

    onnxruntime.disable_telemetry_events()
    modelos = Path(rapidocr.__file__).parent / "models"
    lector = rapidocr.RapidOCR(
        params={
            "Global.log_level": "critical",
            "Global.use_cls": False,  # solo sirve para texto de cabeza
            "Global.max_side_len": LADO_MAXIMO,
            "Det.limit_type": "max",
            "Det.limit_side_len": LADO_DETECCION,
            # Con la ruta puesta nunca intenta descargar un modelo.
            "Det.model_path": str(modelos / MODELO_DETECCION),
            "Rec.model_path": str(modelos / MODELO_LECTURA),
        }
    )

    def sesion(modelo: str) -> onnxruntime.InferenceSession:
        opciones = onnxruntime.SessionOptions()
        opciones.log_severity_level = 4
        opciones.intra_op_num_threads = HILOS
        opciones.inter_op_num_threads = 1
        opciones.enable_cpu_mem_arena = False
        # Sin esto los hilos esperan dando vueltas: tarda lo mismo y gasta un 40 % más.
        opciones.add_session_config_entry("session.intra_op.allow_spinning", "0")
        return onnxruntime.InferenceSession(
            str(modelos / modelo), sess_options=opciones, providers=["CPUExecutionProvider"]
        )

    # RapidOCR no deja configurar eso, así que se le cambian las sesiones. Son partes
    # internas suyas: al subir de versión, correr tests/test_ocr_rapido.py.
    lector._load_det_model().session.session = sesion(MODELO_DETECCION)
    lector._load_rec_model().session.session = sesion(MODELO_LECTURA)
    return lector
