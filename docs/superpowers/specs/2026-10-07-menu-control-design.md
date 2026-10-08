# Menú de control: mover y editar la configuración en vivo

Fecha: 2026-10-07 · Estado: diseño aprobado por partes en la conversación, pendiente de revisión escrita.

## 1. Objetivo

Una ventana de escritorio para, mientras se juega:

- **Mover y redimensionar** el overlay y la región de captura directamente sobre la pantalla.
- **Editar** los ajustes de overlay, lectura de pantalla y traducción.
- Que **todo se aplique en vivo**, sin reiniciar el traductor, y quede guardado en `config.toml`.

### Lo que pidió el usuario

- Un menú de control para mover y editar las configuraciones.
- Mover: el overlay **y** la región de captura.
- Ubicación: ventana de escritorio (no la página web).
- Aplicación: en vivo.
- Grupos de ajustes: Overlay, Lectura de pantalla, Traducción.
- Enfoque técnico: A (`config.toml` como única fuente, vigilado por cada proceso).

### Supuestos (validados al aprobar el diseño)

- El menú se abre desde el ícono ▼ de la bandeja.
- Los ajustes de `[servidor]` (puerto, dirección, historial) quedan fuera del menú.

### Criterios de éxito

1. Con el juego abierto, se puede alinear la región y el overlay con la caja de diálogo arrastrando, sin editar archivos ni reiniciar.
2. Cambiar cualquier ajuste del menú se refleja en el traductor en menos de ~1 s, y en `config.toml` con sus comentarios intactos.
3. Cambiar preprocesado o bucle no vuelve a emitir el diálogo que ya está en pantalla.
4. Un `config.toml` inválido (editado a mano) no detiene nada: se sigue con la configuración anterior y el error se ve en el menú y en la página.
5. Editar `config.toml` a mano también se aplica en vivo y el menú se actualiza solo.

### Fuera de alcance

- Editar `[servidor]` desde el menú.
- Arrastrar la región a otro monitor (el monitor se elige en una lista).
- Perfiles por juego, atajos de teclado globales.

## 2. Decisión de arquitectura

**`config.toml` es la única fuente de verdad.** El menú lo escribe; el servidor y el panel lo vigilan (cada 0.5 s, por hash de contenido) y aplican solo las secciones que cambiaron.

Alternativas descartadas:

- **API HTTP en el servidor:** el menú dependería de que el servidor esté corriendo, habría que proteger la API contra sitios web abiertos en el navegador y las ediciones a mano no se aplicarían.
- **Un solo proceso Qt + asyncio:** reestructuración grande, dependencia nueva (`qasync`) y acople del servidor web con Qt.

## 3. Procesos

```
iniciar_servidor.py ──► proceso servidor (asyncio + uvicorn)
        │                  captura en vivo → OCR → estabilizador → canal → WebSocket
        │                  vigila config.toml
        └─(salvo --sin-panel)─► proceso panel (Qt)
                               ícono en la bandeja + menú de ajustes + overlay
                               vigila config.toml; escribe config.toml
```

- El **panel** une ícono, menú y overlay en un solo proceso porque "Acomodar en pantalla" mueve la ventana del overlay en vivo.
- `iniciar_servidor.py` arranca el panel siempre, salvo con `--sin-panel`. `scripts/iniciar_panel.py` lo inicia por separado.
- **Se eliminan** `--overlay` y `scripts/iniciar_overlay.py`: el overlay pasa a ser el ajuste `[overlay].activo`.

## 4. Configuración

Cambios en `[overlay]`:

```toml
activo = true
# "sobre_region" | "encima_de_region" | "debajo_de_region" | "personalizada"
posicion = "sobre_region"
# Alto del overlay para encima/debajo/personalizada (píxeles físicos).
alto = 260
# Solo para "personalizada" (píxeles físicos, relativos al monitor de [captura]).
izquierda = 0
arriba = 0
ancho = 1200
```

- `ConfigOverlay` suma `activo`, `izquierda`, `arriba`, `ancho`.
- `calcular_rectangulo` agrega el caso `personalizada`: usa esos valores, recortados al monitor.

### Escritura: `guardar_valores(ruta, cambios)`

`cambios` es `{seccion: {clave: valor}}`. Reemplaza a `guardar_region`, que pasa a usarla.

- Reemplaza solo el valor de cada clave dentro de su sección, conservando comentarios, orden y finales de línea.
- Si la clave no existe en la sección, la agrega al final de esa sección. Si la sección no existe, error.
- Formato de valores: `int` → `12`; `float` → `0.8`; `bool` → `true`/`false`; `str` → cadena TOML básica con escape de `\` y `"`.
- Valida antes de escribir: arma el texto nuevo y lo carga con el mismo validador. Si queda inválido, lanza `ErrorConfiguracion` y no escribe.
- Escritura atómica (temporal + `replace`). Ante `PermissionError` (otro proceso leyendo en ese instante), reintenta hasta 5 veces con 50 ms de espera.
- Devuelve el hash del contenido escrito.

### Hash

`hash_configuracion(bytes) -> str`: primeros 12 caracteres hexadecimales del SHA-1 del archivo. Identifica una versión del archivo entre procesos.

## 5. Vigilancia: `traductor/vigilancia.py`

`VigilanteConfiguracion(ruta)`:

- `revisar() -> Configuracion | ErrorConfiguracion | None`. Lee el archivo; si el hash no cambió desde la última revisión devuelve `None`; si cambió, lo carga y devuelve la configuración nueva o el error.
- `hash_actual` es el hash de la última versión leída.
- Se usa con un bucle async en el servidor (cada 0.5 s) y con `QTimer` en el panel.

## 6. Servidor en vivo

### `BucleCaptura`

- `reconfigurar(preprocesado, bucle)`: cambia la configuración en el mismo objeto. El estabilizador actualiza sus parámetros y **conserva su memoria** (último emitido, candidato, visibilidad).
- `cambiar_capturador(capturador)`: reemplaza el capturador y reinicia el detector de cambios. El estabilizador conserva su memoria: si la caja es la misma, su texto no se reemite.

### `CapturaEnVivo` (en `servidor.py`)

Reemplaza a `fuente_de_captura`. Dueña del `CapturadorRegion`, del motor OCR y del `BucleCaptura`.

- `eventos()`: iterador async de `Dialogo | FinDialogo`.
- `aplicar(config)`: compara sección por sección con la vigente:

| Cambió | Acción |
|---|---|
| `[captura]` | Crea el capturador nuevo (validando la región) y lo pasa al bucle; cierra el anterior |
| `[preprocesado]`, `[bucle]` | `reconfigurar` |
| `[ocr]` | Crea el motor OCR nuevo |

Si falla, por ejemplo por una región fuera del monitor, lanza el error y mantiene lo anterior.

### Traductor intercambiable

- El servidor guarda el traductor vigente en un contenedor que la tarea de traducción lee en cada vuelta.
- Si cambian `[traduccion]`, `[ollama]` o `[argos]`, arma el nuevo con `crear_traductor` en otro hilo (Argos tarda ~150 ms en cargar) y lo intercambia entre dos traducciones.
- Si el motor es Ollama, lanza `cargar_en_segundo_plano`.
- `lineas_contexto` sale de la configuración vigente.

### Tarea de vigilancia

Una tercera tarea en el ciclo de vida del servidor:

1. Cada 0.5 s llama a `VigilanteConfiguracion.revisar()`.
2. Si hay configuración nueva, aplica captura, traductor y contexto según lo que cambió.
3. Si `[servidor]` en el archivo difiere de la configuración con la que arrancó el servidor, publica `config_aviso = "Los cambios de [servidor] se aplican al reiniciar"`. El aviso sigue mientras esa diferencia exista y se borra si `[servidor]` vuelve a coincidir.
4. Publica `config_aplicada = hash` y `config_error = None`.
5. Ante `ErrorConfiguracion` o un error al aplicar, publica `config_error` con el motivo y conserva la configuración anterior.

### Protocolo

El mensaje `estado` suma tres campos:

- `config_aplicada: str | None`: hash de la versión aplicada.
- `config_error: str | None`.
- `config_aviso: str | None`.

En la página, `config_error` se muestra en el indicador de estado como error; `config_aviso`, en el `title`.

## 7. Panel (Qt)

### Estructura

```
traductor/ui/
├── panel.py              AppPanel: ícono de bandeja, overlay, menú, cliente WebSocket, vigilante
├── overlay.py            (existente) VentanaOverlay suma aplicar(config) para cambiar geometría y estilo en vivo
├── acomodar.py           modo "Acomodar en pantalla": marcos editables + barra flotante
├── geometria.py          lógica pura: mover, redimensionar por manija, recortar al monitor, flechas
├── menu/
│   ├── ventana.py        VentanaAjustes: pestañas + barra de estado
│   ├── escritor.py       EscritorConfig: junta cambios, espera 500 ms y llama a guardar_valores
│   ├── pantalla.py       pestaña Pantalla
│   ├── lectura.py        pestaña Lectura (OCR) con vista previa
│   └── traduccion.py     pestaña Traducción con prueba rápida
└── modelo_overlay.py     (existente) + caso "personalizada"
```

### Ícono de la bandeja

- **Clic izquierdo:** abre el menú.
- **Clic derecho:** "Ajustes…", "Mostrar/ocultar overlay", "Salir".
- **Diferencia entre las dos formas de ocultar el overlay:**
  - "Mostrar/ocultar overlay" de la bandeja es temporal: no se guarda y dura hasta cerrar el panel.
  - `[overlay].activo` del menú se guarda en `config.toml`.

### Menú: pestaña Pantalla

- **Monitor:** lista con los monitores de mss.
- **Región:** `x`, `y`, `ancho`, `alto` en spinboxes con los límites del monitor, más los botones **Acomodar en pantalla** y **Elegir sobre captura** (abre `SelectorRegion`).
- **Overlay:** activo, posición, alto, tamaño de letra (control deslizante 10–200), opacidad del fondo (0–100 %), mostrar original, y el botón **Pegar a la región** (posición = `sobre_region`).

### Menú: pestaña Lectura (OCR)

- **Controles:** el preprocesado completo y el bucle completo, con los límites de `configuracion.py`.
- **Vista previa:** se actualiza cada 1 s y solo mientras la pestaña está visible. Un `QThread` captura la región, preprocesa y ejecuta el OCR, y muestra la imagen original, la procesada, el texto y los milisegundos.
- **Riesgo a verificar:** el OCR de WinRT llamado desde un hilo que no es el principal. Si falla, el trabajo se hace con un `QTimer` en el hilo principal, que tarda unos 30–50 ms.

### Menú: pestaña Traducción

- **Ajustes:** motor (Argos / Ollama) y caché.
- **Ollama:**
  - El modelo se elige de una lista que viene de `TraductorOllama.listar_modelos()` (nuevo, usa `/api/tags`).
  - Variante, contexto, temperatura, tiempo de espera y reintento.
  - Estado: disponible o no, y si el modelo está cargado (`/api/ps`).
- **Prueba rápida:**
  - Un campo de texto y el botón **Traducir** muestran la traducción y su tiempo.
  - La traducción se hace en un hilo, con `crear_traductor` aplicado a la configuración actual y la caché desactivada, así el tiempo es real.

### Escritura y estado

- **`EscritorConfig`:** junta los cambios de los controles. A los 500 ms sin cambios nuevos llama a `guardar_valores` y recuerda el hash escrito.
- **Barra inferior:**
  - "Guardando…" mientras escribe.
  - "✓ El servidor lo aplicó" cuando el `config_aplicada` del WebSocket coincide con el hash escrito.
  - El `config_error` o `config_aviso` que llegue.
  - "Servidor sin conexión: guardado en config.toml" si no hay conexión.
- **Restaurar al abrir:** vuelve a escribir los valores que había al abrir el menú.
- **Cambios externos:** si el vigilante del panel ve un hash que el panel no escribió (edición a mano), actualiza los controles sin volver a escribir el archivo.
- **Overlay inmediato:** los cambios de `[overlay]` hechos en el menú se aplican al overlay en el acto, sin esperar al vigilante.
- **Overlay y región:** el panel recalcula el rectángulo del overlay cuando cambia `[captura]` o `[overlay]`. Con `sobre_region`, `encima_de_region` o `debajo_de_region`, el overlay sigue a la región; con `personalizada`, se queda donde está.

### Modo "Acomodar en pantalla"

- **Dos marcos sobre el monitor de `[captura]`:**
  - **Región:** borde ámbar punteado con la etiqueta "Lo que lee el OCR".
  - **Overlay:** se dibuja como en el juego, con la última traducción o un texto de ejemplo.
- **Edición:** ambos muestran sus medidas en píxeles físicos y reciben el mouse. Se arrastra el centro para mover y los bordes o esquinas para redimensionar. El marco seleccionado se mueve con las flechas: 1 px, o 10 px con Shift.
- **Exclusión de la captura:** los marcos y la barra se excluyen de la captura (`WDA_EXCLUDEFROMCAPTURE`).
- **Barra flotante:**
  - **Guardar** (Enter) escribe la región y, si el overlay se movió, `posicion = "personalizada"` con su rectángulo.
  - **Cancelar** (Esc) descarta los cambios.
- **Mientras se arrastra no se escribe nada:** el servidor no recrea el capturador a cada movimiento.
- **Al salir:** el overlay vuelve a dejar pasar los clics.
- **Coordenadas:** la lógica de `geometria.py` opera en píxeles físicos. La conversión a lógicos usa `rectangulo_logico` y la escala de la pantalla.

## 8. Errores

| Situación | Comportamiento |
|---|---|
| `config.toml` con error de sintaxis o de validación | Servidor y panel siguen con la configuración anterior; se publica `config_error` y el menú lo muestra |
| Región fuera del monitor al aplicar | Igual que lo anterior; la captura sigue con la región anterior |
| Falla al armar el traductor nuevo (por ejemplo, falta el modelo de Argos) | Se conserva el traductor anterior; se publica `config_error` |
| `PermissionError` al escribir | Reintentos; si persiste, el menú lo muestra y no pierde el cambio pendiente |
| Servidor apagado | El menú funciona y escribe; la barra lo indica |
| Exclusión de la captura no disponible | El modo Acomodar se niega a abrir, con el mismo motivo que el overlay "sobre_region" |

## 9. Pruebas

- **Configuración:**
  - `guardar_valores`: reemplazo, clave nueva al final de la sección, sección inexistente, formato de cada tipo, cadenas con comillas y barras, que no escriba si queda inválido, CRLF y hash.
  - `guardar_region` sigue pasando sus pruebas.
- **Vigilancia** (archivos temporales): detecta el cambio, ignora reescrituras idénticas, informa el error y se recupera.
- **`BucleCaptura`:**
  - Tras `reconfigurar`, el diálogo en pantalla no se reemite.
  - `cambiar_capturador` usa el capturador nuevo.
- **Servidor** (`TestClient`, con fuente, capturador y traductor falsos):
  - Un cambio de preprocesado no reemite el diálogo.
  - Un cambio de región recrea el capturador.
  - Un cambio de motor intercambia el traductor.
  - Un archivo inválido publica `config_error` y conserva la configuración.
  - Un cambio en `[servidor]` publica `config_aviso`.
  - `config_aplicada` coincide con el hash.
- **`geometria.py`:** mover, cada manija, tamaño mínimo, recorte al monitor, flechas con y sin Shift.
- **`modelo_overlay`:** caso `personalizada`.
- **Qt real** (`test_ui_qt.py`):
  - Cambiar un spinbox del menú escribe el valor en el archivo tras el retardo.
  - Un cambio externo actualiza los controles.
  - Los marcos del modo Acomodar no aparecen en la captura.
- **Manual con el juego:** acomodar la región y el overlay, ajustar el preprocesado viendo la vista previa y cambiar de motor.

## 10. Orden de implementación

1. `guardar_valores`, hash, vigilancia, `BucleCaptura.reconfigurar`/`cambiar_capturador`, `CapturaEnVivo`, traductor intercambiable, campos nuevos del estado y la página.
2. Panel (`panel.py`, `iniciar_panel.py`, cambios en `iniciar_servidor.py`), `[overlay]` nuevo, ventana del menú con la pestaña Pantalla, `EscritorConfig`, modo Acomodar.
3. Pestaña Lectura con la vista previa.
4. Pestaña Traducción con la prueba rápida.

Cada etapa termina con las pruebas en verde, `CLAUDE.md` actualizado y un commit.
