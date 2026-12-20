"""Instala el traductor en un solo paso.

Se ejecuta con el Python del sistema, desde la carpeta del proyecto:
    py -3.12 scripts\\instalar.py
    py -3.12 scripts\\instalar.py --si        contesta que sí a todas las preguntas

Crea el entorno virtual (.venv), instala las dependencias, crea config.toml, baja el
modelo de Argos, comprueba el OCR de Windows y, si Ollama está abierto, ofrece instalar
su modelo de traducción y el acceso directo. Se puede volver a ejecutar: lo que ya está
hecho se salta. Hasta que existe el entorno solo usa la biblioteca estándar; después
llama a los scripts del proyecto con el Python del entorno.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tomllib
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
VERSION_REQUERIDA = (3, 12)
MODELO_POR_DEFECTO = "hy-mt2:1.8b"
URL_OLLAMA = "http://127.0.0.1:11434"

# Se ejecutan con el Python del entorno; reciben la raíz del proyecto como argumento.
PROGRAMA_CONFIGURACION = (
    "import sys; sys.path.insert(0, sys.argv[1]); "
    "from traductor.configuracion import cargar_configuracion; cargar_configuracion()"
)
PROGRAMA_OCR = (
    "import sys, tomllib; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
    "from traductor.ocr import ErrorOCR, OCRWindows\n"
    "idioma = tomllib.loads(Path(sys.argv[1], 'config.toml').read_text('utf-8-sig'))['ocr']['idioma']\n"
    "try:\n    OCRWindows(idioma)\n"
    "except ErrorOCR as error:\n    print(error); sys.exit(1)"
)

Ejecutor = Callable[[list], int]


def escribir(*partes: object) -> None:
    """print que sale al momento: si no, con la salida redirigida los títulos de cada paso
    aparecían después de lo que escribieron sus comandos."""
    print(*partes, flush=True)


def version_compatible(version: tuple[int, ...]) -> bool:
    """Solo Python 3.12: 3.14 es demasiado nuevo para algunas dependencias."""
    return tuple(version[:2]) == VERSION_REQUERIDA


def preguntar(texto: str, si_a_todo: bool, entrada: Callable[[str], str] = input) -> bool:
    """Pregunta sí o no; Enter (o no tener teclado) es sí."""
    if si_a_todo:
        return True
    try:
        respuesta = entrada(f"{texto} [S/n] ").strip().lower()
    except EOFError:
        return True
    return not respuesta.startswith("n")


def ollama_responde(url: str, espera_s: float = 3.0) -> bool:
    abridor = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # Ollama es local
    try:
        with abridor.open(url.rstrip("/") + "/api/tags", timeout=espera_s):
            return True
    except (urllib.error.URLError, OSError):
        return False


def ejecutar_comando(comando: list) -> int:
    return subprocess.call([str(parte) for parte in comando])


def leer_ollama(raiz: Path) -> tuple[str, str]:
    """(url, modelo) de [ollama] en config.toml; los de fábrica si no se puede leer."""
    try:
        datos = tomllib.loads((raiz / "config.toml").read_text(encoding="utf-8-sig"))
        seccion = datos.get("ollama", {})
        return seccion.get("url", URL_OLLAMA), seccion.get("modelo", MODELO_POR_DEFECTO)
    except (OSError, tomllib.TOMLDecodeError):
        return URL_OLLAMA, MODELO_POR_DEFECTO


class Instalador:
    def __init__(
        self,
        raiz: Path = RAIZ,
        ejecutor: Ejecutor = ejecutar_comando,
        si_a_todo: bool = False,
        entrada: Callable[[str], str] = input,
        detectar_ollama: Callable[[str], bool] = ollama_responde,
        modelo_ollama: Callable[[], str] | None = None,
        salida: Callable[..., None] = escribir,
    ) -> None:
        self.raiz = raiz
        self.python = raiz / ".venv" / "Scripts" / "python.exe"
        self._ejecutor = ejecutor
        self._si_a_todo = si_a_todo
        self._entrada = entrada
        self._detectar_ollama = detectar_ollama
        self._modelo_ollama = modelo_ollama or (lambda: leer_ollama(raiz)[1])
        self._salida = salida
        self.listo: list[str] = []
        self.pendientes: list[str] = []
        self.notas: list[str] = []
        self._con_acceso_directo = False

    def ejecutar(self) -> int:
        """Corre todos los pasos; 0 si no quedó nada pendiente."""
        if not self._preparar_entorno():
            self._resumir()
            return 1
        self._paso("Configuración", [self.python, "-c", PROGRAMA_CONFIGURACION, self.raiz],
                   "config.toml no se pudo crear o tiene un error (revisa el mensaje de arriba)")
        self._paso("Modelo de Argos", [self.python, self.raiz / "scripts" / "instalar_modelo_argos.py"],
                   "el modelo de Argos no se pudo descargar: python scripts\\instalar_modelo_argos.py")
        self._paso("OCR de Windows", [self.python, "-c", PROGRAMA_OCR, self.raiz],
                   "falta el OCR de Windows en inglés: agrégalo como dice el mensaje de arriba")
        self._ollama()
        if preguntar("¿Crear un acceso directo en el escritorio?", self._si_a_todo, self._entrada):
            self._con_acceso_directo = self._paso(
                "Acceso directo", [self.python, self.raiz / "scripts" / "crear_acceso_directo.py"],
                "el acceso directo no se pudo crear: python scripts\\crear_acceso_directo.py")
        self._resumir()
        return 1 if self.pendientes else 0

    def _titulo(self, texto: str) -> None:
        self._salida(f"\n== {texto} ==")

    def _paso(self, nombre: str, comando: list, pendiente: str) -> bool:
        self._titulo(nombre)
        if self._ejecutor(comando) == 0:
            self.listo.append(nombre)
            return True
        self.pendientes.append(pendiente)
        return False

    def _preparar_entorno(self) -> bool:
        if not self.python.exists():
            self._titulo("Entorno virtual (.venv)")
            if self._ejecutor([sys.executable, "-m", "venv", self.raiz / ".venv"]) != 0:
                self.pendientes.append("no se pudo crear el entorno virtual .venv")
                return False
            self.listo.append("Entorno virtual (.venv)")
        return self._paso(
            "Dependencias",
            [self.python, "-m", "pip", "install", "--disable-pip-version-check",
             "-r", self.raiz / "requirements.txt"],
            "no se pudieron instalar las dependencias (revisa la conexión y el mensaje de arriba)",
        )

    def _ollama(self) -> None:
        url = leer_ollama(self.raiz)[0]
        modelo = self._modelo_ollama()
        if not self._detectar_ollama(url):
            self.notas.append(
                "Ollama no está abierto o no está instalado, así que traduce Argos. Para más "
                "calidad: winget install Ollama.Ollama, ábrelo y vuelve a correr este instalador."
            )
            return
        if "hy-mt" not in modelo.lower():
            self.notas.append(f"Tu config.toml usa {modelo}. Instálalo con: ollama pull {modelo}")
            return
        if preguntar(f"¿Instalar el modelo de traducción {modelo} en Ollama?", self._si_a_todo, self._entrada):
            self._paso(f"Modelo de Ollama ({modelo})",
                       [self.python, self.raiz / "scripts" / "instalar_hy_mt.py", "--modelo", modelo],
                       f"el modelo {modelo} no se pudo instalar: python scripts\\instalar_hy_mt.py")

    def _resumir(self) -> None:
        self._titulo("Resumen")
        for nombre in self.listo:
            self._salida(f"  Listo: {nombre}")
        for pendiente in self.pendientes:
            self._salida(f"  Falta: {pendiente}")
        for nota in self.notas:
            self._salida(f"  Nota: {nota}")
        if not self.pendientes:
            comando = ".venv\\Scripts\\python.exe scripts\\iniciar_servidor.py"
            if self._con_acceso_directo:
                self._salida(f"\nPara abrir el traductor: el acceso directo «Traductor de diálogos» o\n  {comando}")
            else:
                self._salida(f"\nPara abrir el traductor:\n  {comando}")
            self._salida(
                "Lo primero es marcar dónde aparecen los diálogos: Ajustes > Pantalla > "
                "Elegir sobre captura."
            )


def main() -> int:
    analizador = argparse.ArgumentParser(description="Instala el traductor en un solo paso.")
    analizador.add_argument("--si", action="store_true", help="contesta que sí a todas las preguntas")
    argumentos = analizador.parse_args()
    if not version_compatible(sys.version_info):
        version = ".".join(map(str, sys.version_info[:3]))
        print(
            f"Este instalador necesita Python 3.12 y se ejecutó con {version}.\n"
            "Instálalo (winget install Python.Python.3.12) y ejecuta:\n"
            "  py -3.12 scripts\\instalar.py",
            file=sys.stderr,
        )
        return 1
    return Instalador(si_a_todo=argumentos.si).ejecutar()


if __name__ == "__main__":
    sys.exit(main())
