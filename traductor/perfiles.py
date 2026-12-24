"""Perfiles por juego: copias con nombre de los ajustes de config.toml.

config.toml sigue siendo la configuración en uso. Un perfil guarda sus secciones
(salvo [servidor] y [perfil]) en perfiles/<nombre>.toml, junto a config.toml.
Cambiar de perfil es escribir sus valores en config.toml; el panel copia cada
versión nueva de config.toml al perfil activo (ver traductor/ui/panel.py).

Los valores se toman del texto de config.toml (con tomllib), no de Configuracion:
así las rutas quedan relativas, como en el archivo. Solo se guardan y se leen las
claves que conoce el traductor (CLAVES_POR_SECCION).

Cada perfil puede tener un glosario al lado (<nombre>.glosario.json): se renombra y se
borra con él.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

from traductor.configuracion import (
    BOM,
    CARPETA_PERFILES,
    CLAVES_POR_SECCION,
    ErrorConfiguracion,
    Valor,
    escribir_atomico,
    formatear_valor,
    ruta_glosario_de_perfil,
    validar_nombre,
)

__all__ = [
    "SECCIONES_FUERA_DE_PERFIL",
    "ZONAS_APAGADAS",
    "borrar_perfil",
    "carpeta_de_perfiles",
    "existe_perfil",
    "guardar_perfil",
    "leer_perfil",
    "listar_perfiles",
    "renombrar_perfil",
    "secciones_de_perfil",
    "validar_nombre",
]

ZONAS_APAGADAS = {"zona_nombre": {"activa": False}, "zona_opciones": {"activa": False}}
"""Lo que falta en un perfil anterior a las zonas: sin esto quedarían las del otro juego."""
SECCIONES_FUERA_DE_PERFIL = frozenset({"servidor", "perfil"})
ENCABEZADO = '# Perfil "{nombre}" del traductor. Lo escribe el panel. Para cambiarlo, actívalo y cambia los ajustes.\n'

Valores = dict[str, dict[str, Valor]]


def carpeta_de_perfiles(ruta_config: Path) -> Path:
    """La carpeta de los perfiles: perfiles/, junto a config.toml."""
    return Path(ruta_config).parent / CARPETA_PERFILES


def listar_perfiles(carpeta: Path) -> list[str]:
    """Nombres de los perfiles, en orden alfabético sin distinguir mayúsculas."""
    if not carpeta.is_dir():
        return []
    return sorted((archivo.stem for archivo in carpeta.glob("*.toml")), key=str.casefold)


def existe_perfil(carpeta: Path, nombre: str) -> str | None:
    """El nombre como está guardado, si hay un perfil igual sin distinguir mayúsculas
    (en Windows "witcher 3" y "Witcher 3" serían el mismo archivo)."""
    buscado = nombre.strip().casefold()
    return next((guardado for guardado in listar_perfiles(carpeta) if guardado.casefold() == buscado), None)


def secciones_de_perfil(texto_config: str) -> Valores:
    """Los valores de config.toml que van a un perfil."""
    try:
        datos = tomllib.loads(texto_config.removeprefix(BOM))
    except tomllib.TOMLDecodeError as error:
        raise ErrorConfiguracion(f"Error de sintaxis en config.toml: {error}") from None
    return _filtrar(datos)


def guardar_perfil(carpeta: Path, nombre: str, valores: Valores) -> bool:
    """Escribe el perfil si su contenido cambia; devuelve si escribió."""
    ruta = _archivo(carpeta, nombre)
    contenido = _texto_de_perfil(nombre, valores).encode("utf-8")
    try:
        if ruta.read_bytes() == contenido:
            return False
    except FileNotFoundError:
        pass
    except OSError as error:
        raise ErrorConfiguracion(f"No se pudo leer el perfil «{nombre}»: {error}") from None
    try:
        carpeta.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise ErrorConfiguracion(f"No se pudo crear la carpeta {carpeta}: {error}") from None
    escribir_atomico(ruta, contenido)
    return True


def leer_perfil(carpeta: Path, nombre: str) -> Valores:
    """Los valores del perfil (solo las claves conocidas)."""
    try:
        texto = _archivo(carpeta, nombre).read_text(encoding="utf-8")
        datos = tomllib.loads(texto.removeprefix(BOM))
    except FileNotFoundError:
        raise ErrorConfiguracion(f"No se pudo leer el perfil «{nombre}»: no existe") from None
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise ErrorConfiguracion(f"No se pudo leer el perfil «{nombre}»: {error}") from None
    try:
        return _filtrar(datos)
    except ErrorConfiguracion as error:
        raise ErrorConfiguracion(f"No se pudo leer el perfil «{nombre}»: {error}") from None


def renombrar_perfil(carpeta: Path, viejo: str, nuevo: str) -> str:
    """Cambia el nombre del perfil (también si solo cambian mayúsculas); devuelve el
    nombre nuevo validado."""
    nuevo = validar_nombre(nuevo)
    existente = existe_perfil(carpeta, nuevo)
    if existente is not None and existente.casefold() != viejo.casefold():
        raise ErrorConfiguracion(f"Ya hay un perfil «{existente}»")
    valores = leer_perfil(carpeta, viejo)
    try:
        _archivo(carpeta, viejo).rename(_archivo(carpeta, nuevo))
        try:
            glosario = ruta_glosario_de_perfil(carpeta, viejo)
            if glosario.exists():
                glosario.replace(ruta_glosario_de_perfil(carpeta, nuevo))
        except OSError:
            _archivo(carpeta, nuevo).rename(_archivo(carpeta, viejo))
            raise
    except OSError as error:
        raise ErrorConfiguracion(f"No se pudo renombrar el perfil «{viejo}»: {error}") from None
    try:
        guardar_perfil(carpeta, nuevo, valores)  # el encabezado lleva el nombre
    except ErrorConfiguracion:
        pass  # el archivo ya cambió de nombre; un encabezado viejo es solo cosmético
    return nuevo


def borrar_perfil(carpeta: Path, nombre: str) -> None:
    """Borra el perfil; si ya no estaba, no hace nada."""
    try:
        _archivo(carpeta, nombre).unlink(missing_ok=True)
        ruta_glosario_de_perfil(carpeta, nombre).unlink(missing_ok=True)
    except OSError as error:
        raise ErrorConfiguracion(f"No se pudo borrar el perfil «{nombre}»: {error}") from None


def _archivo(carpeta: Path, nombre: str) -> Path:
    # Defensa: un nombre con una ruta ("../config") nunca sale de la carpeta.
    if not nombre or nombre in {".", ".."} or Path(nombre).name != nombre or "/" in nombre or "\\" in nombre:
        raise ErrorConfiguracion(f"Nombre de perfil no válido {nombre!r}")
    return carpeta / f"{nombre}.toml"


def _filtrar(datos: dict) -> Valores:
    """Solo las secciones y claves que conoce el traductor, sin [servidor] ni [perfil]."""
    valores: Valores = {}
    for seccion, claves in CLAVES_POR_SECCION.items():
        if seccion in SECCIONES_FUERA_DE_PERFIL or not isinstance(datos.get(seccion), dict):
            continue
        conocidas = {clave: valor for clave, valor in datos[seccion].items() if clave in claves}
        for clave, valor in conocidas.items():
            # Una lista, una fecha o una tabla (editado a mano) no se puede escribir en config.toml.
            if not isinstance(valor, (bool, int, float, str)):
                raise ErrorConfiguracion(f"[{seccion}].{clave} no es un valor simple (valor recibido: {valor!r})")
        if conocidas:
            valores[seccion] = conocidas
    return valores


def _texto_de_perfil(nombre: str, valores: Valores) -> str:
    lineas = [ENCABEZADO.format(nombre=nombre)]
    for seccion in CLAVES_POR_SECCION:
        if seccion not in valores:
            continue
        lineas.append(f"\n[{seccion}]\n")
        lineas.extend(f"{clave} = {formatear_valor(valor)}\n" for clave, valor in valores[seccion].items())
    return "".join(lineas)
