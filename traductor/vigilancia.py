"""Vigilancia de config.toml: detecta cambios comparando un hash del contenido.

El servidor y el panel la usan para aplicar en vivo lo que se edite, desde el
menú o a mano. Volver a guardar el mismo contenido no cuenta como cambio.
"""

from __future__ import annotations

from pathlib import Path

from traductor.configuracion import (
    Configuracion,
    ErrorConfiguracion,
    cargar_configuracion_desde_texto,
    hash_configuracion,
)

# Hash centinela para un archivo inexistente; distinto del None inicial, para
# que un archivo ausente desde el principio se informe y su reaparición cuente
# como cambio.
AUSENTE = "<ausente>"
# Hash centinela tras un error de lectura (archivo bloqueado): la próxima lectura
# buena cuenta como cambio aunque el contenido sea el mismo, así se sabe que se
# recuperó y se retira el error publicado.
ILEGIBLE = "<ilegible>"


class VigilanteConfiguracion:
    def __init__(self, ruta: Path) -> None:
        self.ruta = Path(ruta)
        self.hash_actual: str | None = None
        """Hash de la última versión leída, válida o no (AUSENTE si el archivo no existe,
        ILEGIBLE si no se pudo leer)."""
        self.texto_actual: str | None = None
        """Texto de la última versión leída, válida o no; None si no se pudo leer. El
        panel lo copia al perfil activo: es exactamente lo que se aplicó."""

    def revisar(self) -> Configuracion | ErrorConfiguracion | None:
        """La configuración nueva, el error que tiene, o None si el archivo no cambió."""
        try:
            datos = self.ruta.read_bytes()
        except FileNotFoundError:
            self.texto_actual = None
            if self.hash_actual == AUSENTE:
                return None
            self.hash_actual = AUSENTE
            return ErrorConfiguracion(f"No se encontró el archivo de configuración: {self.ruta}")
        except OSError as error:
            # Bloqueo momentáneo (otro proceso escribiendo): la próxima revisión
            # vuelve a intentarlo y, si lee bien, devuelve la configuración.
            self.hash_actual = ILEGIBLE
            self.texto_actual = None
            return ErrorConfiguracion(f"No se pudo leer {self.ruta}: {error}")

        hash_nuevo = hash_configuracion(datos)
        if hash_nuevo == self.hash_actual:
            return None
        self.hash_actual = hash_nuevo
        try:
            texto = datos.decode("utf-8")
        except UnicodeDecodeError as error:
            self.texto_actual = None
            return ErrorConfiguracion(f"{self.ruta} no está guardado en UTF-8: {error}")
        self.texto_actual = texto
        try:
            return cargar_configuracion_desde_texto(texto, self.ruta.parent, origen=str(self.ruta))
        except ErrorConfiguracion as error:
            return error
