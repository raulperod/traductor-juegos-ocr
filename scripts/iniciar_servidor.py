"""Inicia el traductor: captura, OCR, traducción y página web local.

Antes de arrancar comprueba el OCR, el modelo de traducción, la región de
captura y que el puerto esté libre, para avisar de cualquier problema con un
mensaje claro. Con el motor Ollama, si no está listo solo avisa (se traduce
con Argos mientras tanto) y, si lo está, carga el modelo en segundo plano.

También abre el panel: el ícono ▼ en la bandeja con el menú de ajustes y el
overlay (ver scripts/iniciar_panel.py). "Salir" en el ícono cierra el panel y,
con él, el servidor.

Sin consola (el acceso directo de scripts/crear_acceso_directo.py lo abre con
pythonw.exe), los errores al arrancar se muestran en una ventana de aviso.

Mientras corre, los cambios en config.toml se aplican en vivo (salvo los de
[servidor], que requieren reiniciar).

Uso:
    python scripts/iniciar_servidor.py
    python scripts/iniciar_servidor.py --no-abrir      no abre el navegador
    python scripts/iniciar_servidor.py --sin-panel     sin el panel (ícono, menú y overlay)
Detener con "Salir" en el ícono ▼ o con Ctrl+C.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import socket
import subprocess
import sys
import webbrowser
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))  # permite ejecutar el script sin instalar el paquete

import uvicorn  # noqa: E402

from traductor.avisos import avisar, ejecutar_con_avisos  # noqa: E402
from traductor.canal import CanalDialogos  # noqa: E402
from traductor.captura import CapturadorRegion, ErrorCaptura  # noqa: E402
from traductor.configuracion import (  # noqa: E402
    RUTA_PREDETERMINADA,
    ConfigOllama,
    ConfigServidor,
    ErrorConfiguracion,
    cargar_configuracion,
    crear_configuracion_si_falta,
)
from traductor.en_vivo import (  # noqa: E402
    CapturaEnVivo,
    ReferenciaTraductor,
    lineas_de_contexto,
)
from traductor.ocr import ErrorOCR, crear_motor_ocr  # noqa: E402
from traductor.registro import configurar_registro  # noqa: E402
from traductor.servidor import (  # noqa: E402
    Recarga,
    crear_app,
    nombres_host_permitidos,
)
from traductor.vigilancia import VigilanteConfiguracion  # noqa: E402
from traductor.traduccion import (  # noqa: E402
    ErrorTraduccion,
    crear_traductor,
    crear_traductor_ollama,
)
from traductor.traduccion.correcciones import Correcciones  # noqa: E402
from traductor.traduccion.glosario import Glosario  # noqa: E402

registro = logging.getLogger("traductor.inicio")

# Segundos que se espera a que las conexiones abiertas se cierren al detener.
ESPERA_CIERRE_S = 3
# Cada cuánto se revisa si el panel sigue abierto.
INTERVALO_PANEL_S = 0.5


class ErrorServidor(Exception):
    pass


def leer_argumentos() -> argparse.Namespace:
    analizador = argparse.ArgumentParser(description="Inicia el traductor y su página local.")
    analizador.add_argument(
        "--config", type=Path, default=RUTA_PREDETERMINADA, help="ruta al archivo config.toml"
    )
    analizador.add_argument(
        "--no-abrir", action="store_true", help="no abre la página en el navegador"
    )
    analizador.add_argument(
        "--sin-panel",
        action="store_true",
        help="no abre el panel (ícono en la bandeja, menú de ajustes y overlay)",
    )
    return analizador.parse_args()


def verificar_puerto_libre(config: ConfigServidor) -> None:
    familia = socket.AF_INET6 if ":" in config.host else socket.AF_INET
    with socket.socket(familia, socket.SOCK_STREAM) as prueba:
        try:
            prueba.bind((config.host, config.puerto))
        except OSError as error:
            raise ErrorServidor(
                f"No se puede usar {config.host}:{config.puerto} ({error.strerror}). "
                "¿Ya hay otro traductor abierto? Ciérralo o cambia [servidor].puerto."
            ) from None


def preparar_ollama(config: ConfigOllama) -> None:
    """Avisa si Ollama no está listo; si lo está, carga el modelo en segundo plano."""
    ollama = crear_traductor_ollama(config)
    aviso = ollama.verificar()
    if aviso is not None:
        print(f"Aviso: {aviso}\n       Mientras tanto se traduce con Argos.")
        return
    print(f"Cargando {config.modelo} en Ollama en segundo plano…")
    ollama.cargar_en_segundo_plano()


async def servir(
    servidor: uvicorn.Server,
    direccion: str,
    abrir_navegador: bool,
    comando_panel: list[str] | None,
) -> None:
    tarea = asyncio.create_task(servidor.serve())
    while not servidor.started and not tarea.done():
        await asyncio.sleep(0.05)
    panel = None
    if servidor.started:
        print(f"Traductor en marcha: {direccion}   (Ctrl+C para detener)")
        if abrir_navegador:
            await asyncio.to_thread(webbrowser.open, direccion)
        if comando_panel is not None:
            panel = subprocess.Popen(comando_panel)
    vigia = None if panel is None else asyncio.create_task(_detener_al_cerrar(panel, servidor))
    try:
        await tarea
    finally:
        if vigia is not None:
            vigia.cancel()
        if panel is not None and panel.poll() is None:
            panel.terminate()


async def _detener_al_cerrar(panel: subprocess.Popen, servidor: uvicorn.Server) -> None:
    """Cuando el panel termina ("Salir" en el ícono ▼), se detiene también el servidor:
    sin consola no habría otra forma de cerrarlo."""
    while panel.poll() is None:
        await asyncio.sleep(INTERVALO_PANEL_S)
    print("Se cerró el panel. Deteniendo el traductor…")
    servidor.should_exit = True


def main() -> int:
    argumentos = leer_argumentos()
    configurar_registro("servidor")
    try:
        if argumentos.config == RUTA_PREDETERMINADA and crear_configuracion_si_falta(argumentos.config):
            print(
                "Se creó config.toml a partir de config.ejemplo.toml. Primero marca dónde "
                "aparecen los diálogos: Ajustes > Pantalla > Elegir sobre captura."
            )
        config = cargar_configuracion(argumentos.config)
        crear_motor_ocr(config.ocr)  # valida ahora que el idioma de OCR esté instalado
        traductor = crear_traductor(config)
        # Valida el monitor y la región ahora; la captura real empieza con el servidor.
        CapturadorRegion(config.captura).cerrar()
        verificar_puerto_libre(config.servidor)
    except (ErrorConfiguracion, ErrorOCR, ErrorTraduccion, ErrorCaptura, ErrorServidor) as error:
        registro.error("No arrancó: %s", error)
        avisar(f"Error: {error}")
        return 1
    registro.info(
        "Motor %s (Ollama: %s), modo %s, monitor %s, región %sx%s",
        config.traduccion.motor, config.ollama.modelo, config.control.modo,
        config.captura.monitor, config.captura.ancho, config.captura.alto,
    )

    nombres_host = nombres_host_permitidos(config.servidor.host)
    if nombres_host is None:
        print(
            f"Advertencia: el servidor escucha en {config.servidor.host}, así que otros equipos "
            "de la red pueden ver los diálogos."
        )
    if config.traduccion.motor == "ollama":
        preparar_ollama(config.ollama)

    canal = CanalDialogos(config.servidor.historial)
    app = crear_app(
        canal,
        CapturaEnVivo(config),
        ReferenciaTraductor(
            traductor,
            lineas_de_contexto(config),
            Correcciones(config.traduccion.ruta_cache),
            Glosario(config.perfil.ruta_glosario),
        ),
        nombres_host,
        Recarga(VigilanteConfiguracion(argumentos.config), config),
    )
    servidor = uvicorn.Server(
        uvicorn.Config(
            app,
            host=config.servidor.host,
            port=config.servidor.puerto,
            log_level="warning",
            timeout_graceful_shutdown=ESPERA_CIERRE_S,
        )
    )
    abrir = config.servidor.abrir_navegador and not argumentos.no_abrir
    comando_panel = None
    if not argumentos.sin_panel:
        script = RAIZ / "scripts" / "iniciar_panel.py"
        comando_panel = [sys.executable, str(script), "--config", str(argumentos.config)]
    try:
        asyncio.run(
            servir(servidor, config.servidor.direccion() + "/", abrir, comando_panel)
        )
    except KeyboardInterrupt:
        pass
    print("Traductor detenido.")
    return 0


if __name__ == "__main__":
    sys.exit(ejecutar_con_avisos(main))
