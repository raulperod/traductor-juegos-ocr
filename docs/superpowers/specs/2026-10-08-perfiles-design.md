# Perfiles de configuración por juego

Fecha: 2026-10-08 · Estado: diseño aprobado por partes en la conversación, pendiente de revisión escrita.

## 1. Objetivo

Guardar los ajustes de cada juego con un nombre y volver a ellos desde el menú, sin rehacer la región, la lectura, el overlay ni la elección de modelo cada vez que se cambia de juego.

### Lo que pidió el usuario (respuestas en la conversación)

- **Contenido de un perfil:** todo menos el servidor: región, lectura (`[preprocesado]`, `[bucle]`, `[ocr]`), overlay, modo/atajo/barrita (`[control]`) y traducción (`[traduccion]`, `[ollama]`, `[argos]`).
- **Cambio de perfil:** a mano desde el menú de ajustes.
- **Guardado:** automático. Lo que se ajusta con un perfil activo queda en ese perfil, sin botón Guardar.
- **Enfoque:** A. `config.toml` sigue siendo la configuración en uso y los perfiles son copias aparte que el panel mantiene al día.

### Criterios de éxito

1. Crear un perfil desde el menú guarda los ajustes actuales con ese nombre y lo deja activo.
2. Elegir otro perfil aplica todos sus ajustes en vivo (en menos de ~1 s, como cualquier cambio): la región, el overlay, el modo, el atajo y el modelo. El modelo anterior se libera de la memoria de video.
3. Lo que se ajusta con un perfil activo, por cualquier vía (menú, barrita, Acomodar, `config.toml` a mano), queda en el perfil sin hacer nada más. Al volver a ese perfil está tal como se dejó.
4. Cambiar de perfil nunca pierde un ajuste del perfil anterior, aunque se haya hecho medio segundo antes.
5. Un `config.toml` sin `[perfil]` sigue cargando ("sin perfil"), y sin perfil activo todo funciona como hasta ahora.

### Fuera de alcance

- Cambio automático según el juego en primer plano.
- Selector de perfiles en la barrita.
- Perfiles para `[servidor]`.
- Importar o exportar perfiles. Los archivos de `perfiles/` se pueden copiar a mano.

## 2. Decisión de arquitectura

`config.toml` sigue siendo la única configuración que vigilan y aplican el servidor y el panel. Un perfil es una copia de sus valores en `perfiles/<nombre>.toml`:

- **Cambiar de perfil** = escribir sus valores en `config.toml`, en una sola escritura atómica. Lo aplica la vigilancia de siempre.
- **Guardado automático** = el panel copia `config.toml` al perfil activo cada vez que ve una versión nueva.

El servidor no cambia.

Alternativas descartadas:

- **Perfiles dentro de `config.toml`** (`[perfiles.<nombre>.<seccion>]`): el archivo se vuelve enorme y la edición línea por línea que conserva los comentarios se complica con tablas anidadas.
- **El perfil activo como configuración en uso** (`config.toml` solo con el servidor y el nombre): habría que reestructurar la vigilancia, el escritor y el servidor para el mismo resultado.

## 3. Archivos y datos

### `perfiles/<nombre>.toml`

- **Ubicación:** carpeta `perfiles/` junto a `config.toml`. Se crea al guardar el primer perfil.
- **Contenido:** todas las secciones de `config.toml` salvo `[servidor]` y `[perfil]`.
  - Los valores salen del texto de `config.toml` leído con `tomllib`, no de `Configuracion`: las rutas siguen relativas, como en el archivo.
  - Solo las claves que el traductor conoce: los campos de la dataclass de cada sección.
- **Formato:** TOML simple, sin los comentarios explicativos (esos viven en `config.toml`). Arriba lleva una línea:
  ```toml
  # Perfil "Witcher 3" del traductor. Lo escribe el panel: para cambiarlo, actívalo y cambia los ajustes.
  ```
  Los valores se escriben con el mismo formato que `guardar_valores` (`_formatear_valor`), sin agregar un serializador TOML.
- **Escritura:** atómica (archivo temporal + reemplazo, con reintentos si está en uso, como `config.toml`).
- **Git:** `perfiles/` va a `.gitignore`.

### `[perfil]` en `config.toml`

```toml
[perfil]
# Perfil del juego en uso; los ajustes se guardan solos en perfiles/<nombre>.toml.
# Vacío = sin perfil. Se elige en el menú (arriba de las pestañas).
activo = ""
```

- `ConfigPerfil(activo: str)`. Si falta la sección o la clave, se usa `""` (`PERFIL_POR_DEFECTO`).
- **Validación:** un texto. Si no está vacío, debe pasar `validar_nombre`.
- **En el servidor:** `perfil` no está en ningún grupo de secciones que aplica, así que solo actualiza `config_aplicada`.

### Nombres

`validar_nombre(nombre: str) -> str` devuelve el nombre sin espacios al principio ni al final, o lanza `ErrorConfiguracion` con el motivo:

- vacío;
- más de 40 caracteres;
- con `< > : " / \ | ? *` o caracteres de control;
- `.` o `..`, o que termina en punto (Windows lo quita del nombre de archivo).

La unicidad no distingue mayúsculas: "witcher 3" y "Witcher 3" son el mismo archivo en Windows.

### `traductor/perfiles.py` (lógica sin Qt)

| Función | Qué hace |
|---|---|
| `carpeta_de_perfiles(ruta_config) -> Path` | `ruta_config.parent / "perfiles"` |
| `listar_perfiles(carpeta) -> list[str]` | Nombres de los `*.toml`, en orden alfabético sin distinguir mayúsculas; `[]` si no existe la carpeta. |
| `validar_nombre(nombre) -> str` | Ver arriba. |
| `secciones_de_perfil(texto_config: str) -> dict[str, dict[str, Valor]]` | Los valores de `config.toml` que van a un perfil. |
| `guardar_perfil(carpeta, nombre, valores) -> bool` | Escribe el archivo si su contenido cambia; devuelve si escribió. |
| `leer_perfil(carpeta, nombre) -> dict[str, dict[str, Valor]]` | Lee y filtra las claves conocidas. `ErrorConfiguracion` si falta, no se puede leer o no es TOML válido. |
| `renombrar_perfil(carpeta, viejo, nuevo) -> None` | `ErrorConfiguracion` si `nuevo` ya existe (sin distinguir mayúsculas, salvo que sea el mismo perfil con otras mayúsculas). |
| `borrar_perfil(carpeta, nombre) -> None` | Borra el archivo; no falla si ya no estaba. |
| `existe_perfil(carpeta, nombre) -> str \| None` | El nombre como está guardado, si existe uno igual sin distinguir mayúsculas. |

Todo problema de disco sale como `ErrorConfiguracion`; un archivo en uso, como `ErrorArchivoEnUso`.

## 4. Comportamiento

Lo hace el panel (`AppPanel`), que ya tiene el escritor y la vigilancia.

### Sin perfil (`activo = ""`)

Todo como hoy; no se escribe nada en `perfiles/`.

### Nuevo perfil (`crear_perfil(nombre)`)

1. `validar_nombre`. Si ya existe uno igual: error "Ya hay un perfil «X»".
2. `escritor.escribir_ya()`: los cambios pendientes del menú entran.
3. Si había un perfil activo, se guarda con lo actual (paso 1 de "Cambiar").
4. Crea el archivo con `secciones_de_perfil(config.toml)`.
5. `guardar_valores(config, {"perfil": {"activo": nombre}})`.

Los ajustes no cambian; solo queda activo el perfil nuevo.

### Cambiar de perfil (`cambiar_perfil(nombre | None)`)

`None` es "(sin perfil)".

1. `escritor.escribir_ya()` y, si había un perfil activo, `guardar_perfil(activo, secciones_de_perfil(config.toml))` en el acto, sin esperar a la vigilancia. Así el perfil anterior conserva hasta el último cambio.
2. Con un nombre: `leer_perfil(nombre)`. Si falla, el error va a la barra de estado y no se cambia nada.
3. Una sola llamada a `guardar_valores(config, {**valores_del_perfil, "perfil": {"activo": nombre}})`. Es atómica y la valida entera: si el perfil tiene un valor fuera de rango, error y nada cambia. A "(sin perfil)" solo se escribe `activo = ""` y los ajustes quedan como están.
4. El panel aplica la configuración nueva sin esperar a la vigilancia: overlay, barrita y atajo. La ventana de ajustes recarga **todas** las pestañas y fija "lo de al abrir" a la configuración nueva.
   - Sin esto, el cambio es propio (`es_propio`) y no recargaría.
   - Y "Restaurar al abrir" metería los valores del perfil anterior en el nuevo.
5. El servidor lo aplica con su vigilancia de siempre:
   - captura y lectura en vivo;
   - traductor nuevo si cambió `[traduccion]`/`[ollama]`/`[argos]`, con el modelo anterior liberado;
   - modo manual o automático.

Un perfil al que le falta una clave (guardado antes de que existiera) deja el valor actual de `config.toml`; el siguiente guardado automático la agrega.

### Guardado automático

- **Cuándo:** en `_revisar_configuracion`, cada vez que la vigilancia trae una versión nueva **válida** y hay un perfil activo.
- **Qué hace:** `guardar_perfil(activo, secciones_de_perfil(texto))`, que solo escribe si cambió.
- **Qué texto usa:** el que leyó la vigilancia. `VigilanteConfiguracion` expone el último texto leído (`texto_actual`), así no se lee el archivo dos veces ni se arriesga a leer una versión posterior.
- **Al arrancar el panel:** también se sincroniza una vez. Si el archivo del perfil activo no existe, se vuelve a crear.
- **Si falla** (disco o archivo en uso): el error va a la barra de estado y se reintenta con el siguiente cambio.

### Renombrar (`renombrar_perfil(viejo, nuevo)`)

Valida el nombre nuevo y renombra el archivo. Si era el activo, `guardar_valores(config, {"perfil": {"activo": nuevo}})`.

### Borrar (`borrar_perfil(nombre)`)

Borra el archivo. Si era el activo, `activo = ""` y los ajustes quedan como están.

### Ventanas sobre el juego

Los cuadros de diálogo (nombre y confirmación) se excluyen de la captura (`excluir_de_captura`) al mostrarse, como la ventana de ajustes.

## 5. Interfaz

### `BarraPerfiles` (`traductor/ui/menu/perfiles.py`)

Arriba de las pestañas de `VentanaAjustes`, visible desde todas:

```
Perfil: [ Witcher 3        ▼ ]  [Nuevo…] [Renombrar…] [Borrar]
```

- **Lista:** "(sin perfil)" (dato `None`) y los perfiles en orden alfabético. Elegir uno emite `cambio_pedido(str | None)`.
- **Nuevo…:** `QInputDialog` "Nombre del juego:" → `nuevo_pedido(str)`.
- **Renombrar…:** el mismo diálogo, con el nombre actual → `renombrar_pedido(str, str)`.
- **Borrar:** `QMessageBox` "¿Borrar el perfil «X»? Los ajustes actuales no cambian." → `borrar_pedido(str)`.
- Renombrar y Borrar están deshabilitados con "(sin perfil)".
- **`mostrar(perfiles: list[str], activo: str | None)`:** actualiza la lista sin emitir señales.
- La barra no toca archivos: solo pide. El panel hace el trabajo, informa los errores con `mostrar_error_local` y vuelve a llamar a `mostrar()`.

### `VentanaAjustes`

- Ubica `BarraPerfiles` arriba de las pestañas.
- **`cambiar_de_perfil(config)`:** carga todas las pestañas y fija "lo de al abrir".
- **Título:** "Traductor · Ajustes — <perfil>" con un perfil activo; "Traductor · Ajustes" sin perfil.
- `SECCIONES_EDITABLES` no incluye `perfil`: "Restaurar al abrir" no cambia de perfil.

## 6. Errores

| Situación | Qué pasa |
|---|---|
| Nombre inválido o repetido | Motivo en la barra de estado; no se crea ni se renombra nada. |
| Perfil ilegible o con un valor inválido | Motivo en la barra de estado; `config.toml` y el perfil activo no cambian. |
| No se puede escribir un perfil (disco, en uso) | Motivo en la barra de estado; se reintenta con el siguiente cambio. |
| `[perfil].activo` inválido en `config.toml` | Error de configuración como cualquier otro (`config_error`). |
| El archivo del perfil activo desapareció | Se vuelve a crear con el siguiente guardado (o al arrancar). |

## 7. Pruebas

- **`traductor/perfiles.py`:**
  - listar (vacío, sin carpeta, orden);
  - guardar (solo escribe si cambió) y leer (filtra claves desconocidas; archivo inválido → `ErrorConfiguracion`);
  - renombrar (también cambiando solo mayúsculas) y borrar;
  - `validar_nombre` (válidos e inválidos);
  - `existe_perfil` sin distinguir mayúsculas;
  - `secciones_de_perfil`: no copia `[servidor]` ni `[perfil]` y conserva las rutas relativas.
- **Configuración:** `[perfil]` con y sin la sección; `activo` inválido.
- **`VigilanteConfiguracion.texto_actual`.**
- **Panel** (Qt real, carpeta temporal):
  - crear deja el archivo y el perfil activo;
  - un ajuste cambiado se guarda solo en el perfil activo;
  - al cambiar de perfil, `config.toml` toma sus valores, el overlay se mueve y el menú se recarga, y el perfil anterior conserva un cambio que estaba pendiente en el escritor;
  - a "(sin perfil)" no cambian los ajustes;
  - renombrar y borrar el activo;
  - un perfil inválido no toca `config.toml`;
  - al arrancar se vuelve a crear el archivo del perfil activo;
  - "Restaurar al abrir" después de cambiar no trae valores del perfil anterior.
- **`BarraPerfiles`:**
  - `mostrar()` sin emitir;
  - elegir emite `cambio_pedido`;
  - botones habilitados según el perfil;
  - los diálogos se prueban reemplazando `QInputDialog.getText`/`QMessageBox.question`.

## 8. Etapas

En la rama `perfiles`, con prueba primero en cada paso:

1. `traductor/perfiles.py`, `[perfil]` en la configuración, `texto_actual` en la vigilancia, `.gitignore` y `config.toml`.
2. Panel: crear, cambiar, renombrar, borrar, guardado automático y sincronización al arrancar.
3. `BarraPerfiles` en la ventana de ajustes (título, recarga, diálogos excluidos de la captura) y `CLAUDE.md`.

Al final, una revisión de toda la rama antes de proponer la fusión.
