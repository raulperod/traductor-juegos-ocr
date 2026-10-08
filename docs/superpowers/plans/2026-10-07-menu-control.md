# Menú de control con configuración en vivo: plan de implementación

> **Para agentes:** SUB-SKILL REQUERIDA: usar superpowers:subagent-driven-development (recomendado) o superpowers:executing-plans para implementar este plan tarea por tarea. Los pasos usan casillas (`- [ ]`) para el seguimiento.

**Objetivo:** una ventana de escritorio para mover el overlay y la región sobre la pantalla y editar los ajustes de overlay, lectura y traducción, con todo aplicado en vivo.

**Arquitectura:**
- `config.toml` es la única fuente de verdad. El menú lo escribe con `guardar_valores` (conserva comentarios), y servidor y panel lo vigilan por hash cada 0.5 s para aplicar solo las secciones que cambiaron.
- **Servidor:** la captura pasa a ser `CapturaEnVivo`, reconfigurable sin reiniciar, y el traductor vive en una `ReferenciaTraductor` intercambiable.
- **Panel:** es un único proceso Qt con el ícono de la bandeja, el menú y el overlay.

**Tecnología:** Python 3.12, PySide6-Essentials, FastAPI/uvicorn, websockets, pytest.

**Especificación:** `docs/superpowers/specs/2026-10-07-menu-control-design.md` (léela junto con este plan; las secciones se citan como §N).

## Restricciones globales

- Python 3.12 en `.venv`, Windows 11. Pruebas: `.\.venv\Scripts\python.exe -m pytest -q` (PowerShell, desde la raíz).
- **Idioma:** todo en español (módulos, clases, funciones, variables, comentarios, mensajes, interfaz). Única excepción: el prompt de Ollama (ya existente).
- **Dependencias:** ninguna nueva.
- **`config.toml`:** nunca usar un serializador TOML. Se editan valores línea por línea, conservando comentarios y finales de línea.
- **Valores fijos:**

  | Parámetro | Valor |
  |---|---|
  | Intervalo del vigilante | 0.5 s |
  | Retardo del escritor | 500 ms |
  | Hash | primeros 12 hexadecimales del SHA-1 de los bytes del archivo |
  | Reintentos de escritura | 5 × 50 ms ante `PermissionError` |
  | Vista previa | cada 1 s |
  | Flechas | 1 px, o 10 px con Shift |
  | Letra | 10–200 |
  | Opacidad | 0–100 % |

- **Qt:** crear `QApplication` antes de usar mss (Qt fija la conciencia de DPI).
- **Exclusión de la captura:** toda ventana nueva que se dibuje sobre el juego se excluye con `excluir_de_captura()` (`traductor/ui/overlay.py`). Si no se puede, se niega a abrirse.
- **Página:** el texto siempre con `textContent`.
- **Commits:** cada commit termina con la línea `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- **Documentación:** al final de cada etapa, actualizar `CLAUDE.md` (arquitectura, convenciones, comandos).

## Puntos a vigilar en la revisión

1. **`config.toml` con BOM** (guardado con el Bloc de notas): `guardar_valores` debe dejarlo válido y legible, sin BOM duplicado. Prueba en la Tarea 1.
2. **Eco de la propia escritura:** cuando el vigilante del panel ve un hash que escribió el propio panel, no debe recargar los controles, porque se perdería lo que el usuario está tocando. Prueba en la Tarea 10.
3. **Valores intermedios al teclear:** en un spinbox, escribir "3000" pasa por "3"; no se debe guardar el "3". Los spinboxes usan `setKeyboardTracking(False)`. Prueba en la Tarea 10.
4. **`config.toml` ausente o bloqueado** al leerlo el vigilante: se informa el error, se sigue con lo anterior y se recupera al volver el archivo. Prueba en la Tarea 2.
5. **Dos paneles abiertos a la vez** (iniciar el panel dos veces): el segundo se niega con un mensaje en lugar de crear otro ícono y otro overlay. Prueba en la Tarea 8.

---

# Etapa 1: servidor en vivo

### Tarea 1: escritura genérica de `config.toml` y hash

**Archivos:**
- Modificar: `traductor/configuracion.py` (`cargar_configuracion`, `guardar_region`)
- Pruebas: `tests/test_configuracion.py`

**Interfaces:**
- Produce:
  - `cargar_configuracion_desde_texto(texto: str, carpeta_base: Path) -> Configuracion` (lanza `ErrorConfiguracion`). `cargar_configuracion(ruta)` pasa a delegar en ella, con `carpeta_base = ruta.parent`.
  - `hash_configuracion(datos: bytes) -> str`: 12 hexadecimales del SHA-1.
  - `guardar_valores(ruta: Path | str, cambios: dict[str, dict[str, int | float | bool | str]]) -> str`: devuelve el hash de lo escrito.
  - `guardar_region(ruta, region) -> str`, que ahora delega en `guardar_valores` y devuelve el hash.

- [ ] **Paso 1: escribir las pruebas que fallan**, usando `CONFIG_VALIDA` y `escribir_config` del archivo de pruebas:
  - `test_guardar_valores_reemplaza_conservando_comentarios`: `{"overlay": {"tamano_letra": 40}, "bucle": {"umbral_cambio": 9.5}}`. El texto nuevo contiene `tamano_letra = 40` y `umbral_cambio = 9.5`, y el resto del archivo (comentarios incluidos) es idéntico.
  - `test_guardar_valores_formatea_cada_tipo`: `True` se escribe `true`; `0.8` se escribe `0.8`; `'español "neutro" \\ x'` se escribe `"español \"neutro\" \\\\ x"`. Al recargar, `config.ollama.variante == 'español "neutro" \\ x'`.
  - `test_guardar_valores_agrega_clave_faltante_al_final_de_su_seccion`: quitando `mostrar_original` de `[overlay]`, al guardarla queda dentro de `[overlay]` (antes de la siguiente cabecera o al final del archivo).
  - `test_guardar_valores_seccion_inexistente_es_error`: `ErrorConfiguracion` con `"[nada]"`, y el archivo queda igual.
  - `test_guardar_valores_invalido_no_escribe`: `{"bucle": {"intervalo_ms": 10}}` lanza `ErrorConfiguracion` y el archivo queda igual.
  - `test_guardar_valores_devuelve_el_hash_del_archivo`: el valor devuelto es igual a `hash_configuracion(ruta.read_bytes())` y tiene 12 caracteres.
  - `test_guardar_valores_archivo_con_bom` (punto a vigilar 1): el archivo escrito empieza con BOM; tras guardar, `cargar_configuracion` funciona y los bytes no empiezan con dos BOM.
  - `test_guardar_valores_reintenta_si_el_archivo_esta_bloqueado`: con `Path.replace` parcheado para fallar 2 veces con `PermissionError` y luego funcionar, la escritura termina bien.
  - Las pruebas existentes de `guardar_region` siguen igual; se agrega que devuelve el hash.

- [ ] **Paso 2: ejecutarlas y ver que fallan.** `.\.venv\Scripts\python.exe -m pytest tests\test_configuracion.py -q`. Fallan con `ImportError` por `guardar_valores`.

- [ ] **Paso 3: implementar.**
  - Generalizar el recorrido de secciones de `guardar_region`. La cabecera se detecta con `^\s*\[nombre\]\s*(#.*)?$`, y la clave nueva se inserta antes de la siguiente cabecera, saltando las líneas en blanco finales de la sección y usando el final de línea del archivo.
  - Formato de cadenas: escapar `\` y `"`, entre comillas dobles.
  - Validar llamando a `cargar_configuracion_desde_texto` antes de escribir.
  - Escritura atómica: temporal más `replace`, con los reintentos.
  - El BOM se conserva si el original lo tenía.

- [ ] **Paso 4: ejecutar todas las pruebas.** `.\.venv\Scripts\python.exe -m pytest -q`. Todo debe pasar.

- [ ] **Paso 5: commit** con el mensaje "Escritura genérica de config.toml conservando comentarios".

### Tarea 2: vigilante de `config.toml`

**Archivos:**
- Crear: `traductor/vigilancia.py`
- Pruebas: `tests/test_vigilancia.py`

**Interfaces:**
- Usa: `cargar_configuracion_desde_texto` y `hash_configuracion` (Tarea 1).
- Produce: `class VigilanteConfiguracion`:
  - `__init__(self, ruta: Path)`
  - `revisar(self) -> Configuracion | ErrorConfiguracion | None`
  - `hash_actual: str | None`, el hash de la última versión leída, válida o no.

- [ ] **Paso 1: escribir las pruebas que fallan:**
  - `test_primera_revision_devuelve_la_configuracion`
  - `test_sin_cambios_devuelve_none`: llamar dos veces seguidas; la segunda devuelve `None`.
  - `test_reescritura_identica_no_cuenta_como_cambio`: escribir los mismos bytes y que devuelva `None`.
  - `test_cambio_devuelve_configuracion_nueva`: cambiar `tamano_letra` y que la devuelta tenga el valor nuevo.
  - `test_archivo_invalido_devuelve_error_una_sola_vez`: devuelve `ErrorConfiguracion` y, en la siguiente revisión sin cambios, `None`.
  - `test_archivo_inexistente_es_error_y_luego_se_recupera` (punto a vigilar 4): borrar el archivo devuelve `ErrorConfiguracion` que menciona "No se encontró"; restaurarlo devuelve una `Configuracion`.
  - `test_archivo_bloqueado_es_error_y_luego_se_recupera`: con `Path.read_bytes` parcheado para lanzar `PermissionError` una vez, devuelve `ErrorConfiguracion` y luego se recupera.

- [ ] **Paso 2: ejecutarlas y ver que fallan.** `.\.venv\Scripts\python.exe -m pytest tests\test_vigilancia.py -q`. Fallan con `ModuleNotFoundError`.

- [ ] **Paso 3: implementar** `VigilanteConfiguracion`. Lee los bytes, calcula el hash y lo compara con `hash_actual`. Los errores de E/S (`OSError`) se convierten en `ErrorConfiguracion` con el motivo. Un archivo inexistente cuenta como "hash" especial `None`, para que reaparecer se detecte como cambio.

- [ ] **Paso 4: ejecutar las pruebas.** Deben pasar.

- [ ] **Paso 5: commit** con el mensaje "Vigilante de config.toml por hash".

### Tarea 3: reconfigurar el bucle sin perder el estado

**Archivos:**
- Modificar: `traductor/estabilizador.py` (`EstabilizadorTexto`) y `traductor/bucle.py` (`BucleCaptura`)
- Pruebas: `tests/test_estabilizador.py` y `tests/test_bucle.py`

**Interfaces:**
- Produce:
  - `EstabilizadorTexto.reconfigurar(self, tiempo_estable_s: float, min_caracteres: int, similitud_repetida: float) -> None`
  - `BucleCaptura.reconfigurar(self, config_preprocesado: ConfigPreprocesado, config_bucle: ConfigBucle) -> None`
  - `BucleCaptura.cambiar_capturador(self, capturador: Capturador) -> None`: reinicia `DetectorCambios`.

- [ ] **Paso 1: escribir las pruebas que fallan:**
  - `test_reconfigurar_conserva_el_ultimo_emitido`: emitir "Hello there", luego `reconfigurar(1.0, 3, 0.9)` y mantener "Hello there"; `textos == ["Hello there"]`.
  - `test_reconfigurar_aplica_el_nuevo_tiempo_estable`: con 1.0 s, el texto no se emite a los 0.6 s y sí a los 1.0 s.
  - En `test_bucle.py`:
    - `test_reconfigurar_no_reemite_el_dialogo_en_pantalla`: tras emitir, `reconfigurar` con otro `PREPROCESADO_NEUTRO` y `umbral_cambio=50.0`, más 10 ciclos, da un solo diálogo.
    - `test_cambiar_capturador_usa_el_nuevo_y_reinicia_el_detector`: el `CapturadorFalso` nuevo se usa en el siguiente ciclo y el primer ciclo tras el cambio tiene `ocr_ms is not None`.
    - `test_reconfigurar_cambia_el_intervalo`: `bucle._config.intervalo_ms` refleja el valor nuevo.

- [ ] **Paso 2: ejecutarlas y ver que fallan.** `.\.venv\Scripts\python.exe -m pytest tests\test_estabilizador.py tests\test_bucle.py -q`. Fallan con `AttributeError`.

- [ ] **Paso 3: implementar** los tres métodos. `ejecutar()` lee el intervalo de `self._config` en cada vuelta, no una sola vez al empezar.

- [ ] **Paso 4: ejecutar todas las pruebas.** Deben pasar.

- [ ] **Paso 5: commit** con el mensaje "Reconfigurar el bucle de captura en vivo".

### Tarea 4: `CapturaEnVivo`, `ReferenciaTraductor` y caché usable desde otro hilo

**Archivos:**
- Crear: `traductor/en_vivo.py`
- Modificar: `traductor/traduccion/cache.py` (`sqlite3.connect(..., check_same_thread=False)`, con un comentario que explique que se usa desde un hilo a la vez)
- Pruebas: `tests/test_en_vivo.py` y `tests/test_traduccion_cache.py`

**Interfaces:**
- Usa: `BucleCaptura.reconfigurar` y `cambiar_capturador` (Tarea 3).
- Produce:
  - `secciones_cambiadas(anterior: Configuracion, nueva: Configuracion) -> set[str]`: nombres de los campos de `Configuracion` cuyo valor difiere, por ejemplo `{"overlay", "bucle"}`.
  - `class CapturaEnVivo`:
    - `__init__(self, config: Configuracion, crear_capturador: Callable[[ConfigCaptura], CapturadorRegion] = CapturadorRegion, crear_motor_ocr: Callable[[str], MotorOCR] = OCRWindows)`
    - `async eventos(self) -> AsyncIterator[Dialogo | FinDialogo]`: abre el capturador al empezar y lo cierra al terminar.
    - `aplicar(self, config: Configuracion) -> None`: según `secciones_cambiadas`, aplica `[captura]`, `[preprocesado]`, `[bucle]` y `[ocr]` según §6. Si lanza (`ErrorCaptura`, `ErrorOCR`), no cambia nada.
  - `@dataclass class ReferenciaTraductor: traductor: Traductor; lineas_contexto: int`.

- [ ] **Paso 1: escribir las pruebas que fallan** (capturador falso con `capturar()` y `cerrar()`, y motor OCR falso, como en `tests/test_bucle.py`):
  - `test_secciones_cambiadas`: cambiar `overlay.tamano_letra` y `bucle.intervalo_ms` da `{"overlay", "bucle"}`; configuraciones iguales dan `set()`.
  - `test_eventos_emite_dialogos_del_bucle`: un capturador falso con texto fijo emite un `Dialogo`.
  - `test_aplicar_captura_crea_capturador_nuevo_y_cierra_el_anterior`.
  - `test_aplicar_region_invalida_no_cambia_nada`: la fábrica lanza `ErrorCaptura`, el error se propaga y sigue el capturador anterior.
  - `test_aplicar_preprocesado_no_crea_capturador`.
  - `test_aplicar_ocr_crea_motor_nuevo`.
  - En `test_traduccion_cache.py`: `test_cache_creada_en_un_hilo_se_usa_en_otro`. Crear `TraductorConCache` dentro de `threading.Thread` y traducir desde el hilo principal sin `ProgrammingError`.

- [ ] **Paso 2: ejecutarlas y ver que fallan.** `.\.venv\Scripts\python.exe -m pytest tests\test_en_vivo.py tests\test_traduccion_cache.py -q`.

- [ ] **Paso 3: implementar.** `CapturaEnVivo.eventos` reemplaza la lógica de `fuente_de_captura` (`servidor.py`), que se elimina en la Tarea 5. `aplicar` antes de que empiece `eventos` solo guarda la configuración.

- [ ] **Paso 4: ejecutar todas las pruebas.** Deben pasar.

- [ ] **Paso 5: commit** con el mensaje "Captura reconfigurable y referencia de traductor".

### Tarea 5: recarga en vivo en el servidor, estado y página

**Archivos:**
- Modificar:
  - `traductor/servidor.py` (`crear_app`, `_capturar`, `_traducir`; eliminar `fuente_de_captura`)
  - `traductor/canal.py` (estado inicial)
  - `traductor/web/app.js` (`pintarEstado`)
  - `scripts/iniciar_servidor.py`
  - `CLAUDE.md`
- Pruebas: `tests/test_servidor.py`

**Interfaces:**
- Usa: `VigilanteConfiguracion` (Tarea 2), `CapturaEnVivo`, `ReferenciaTraductor` y `secciones_cambiadas` (Tarea 4), y `crear_traductor` y `crear_traductor_ollama` (existentes).
- Produce:
  - `class FuenteReconfigurable(Protocol)`, con `eventos()` y `aplicar(config)`.
  - `@dataclass class Recarga: vigilante: VigilanteConfiguracion; config: Configuracion; fabrica_traductor: Callable[[Configuracion], Traductor] = crear_traductor`. `config` es la vigente y se actualiza al aplicar.
  - `crear_app(canal: CanalDialogos, captura: FuenteReconfigurable, referencia: ReferenciaTraductor, nombres_host: frozenset[str] | None = NOMBRES_LOCALES, recarga: Recarga | None = None) -> FastAPI`.
  - El estado del canal suma `config_aplicada`, `config_error` y `config_aviso` (iniciales `None`).
  - El texto del aviso es exactamente `"Los cambios de [servidor] se aplican al reiniciar"`.

- [ ] **Paso 1: escribir las pruebas que fallan:**
  - Adaptar las existentes con un ayudante `FuenteFija(fuente_callable)`, que implementa `eventos()` con el generador actual y un `aplicar()` que registra llamadas, y `ReferenciaTraductor(TraductorFalso(), 0)`. Los diccionarios de estado esperados suman los tres campos nuevos.
  - Pruebas nuevas, con `Recarga` sobre un `config.toml` temporal (copia de `CONFIG_VALIDA` de `test_configuracion.py`), escribiendo con `guardar_valores` y esperando hasta 2 s el mensaje de estado:
    - `test_recarga_publica_config_aplicada_con_el_hash_del_archivo`
    - `test_recarga_aplica_preprocesado_a_la_captura`: `FuenteFija.aplicar` recibe la configuración con el valor nuevo.
    - `test_recarga_intercambia_el_traductor`: con una `fabrica_traductor` falsa que devuelve `TraductorFalso("nuevo")`, el siguiente diálogo se traduce con el nuevo, y el `motor` del estado es `"nuevo"`.
    - `test_recarga_invalida_publica_config_error_y_conserva_todo`: se escribe `intervalo_ms = 10` a mano, saltándose la validación; `config_error` contiene "intervalo_ms" y `aplicar` no se llamó.
    - `test_recarga_error_al_aplicar_publica_config_error`: `aplicar` lanza `ErrorCaptura`.
    - `test_recarga_falla_del_traductor_conserva_el_anterior`: la fábrica lanza `ErrorTraduccion("falta el modelo")`; `config_error` contiene "falta el modelo" y el siguiente diálogo se traduce con el traductor anterior.
    - `test_cambio_en_servidor_publica_aviso`: cambiar `historial` da `config_aviso == "Los cambios de [servidor] se aplican al reiniciar"`, y volverlo al valor original lo borra.

- [ ] **Paso 2: ejecutarlas y ver que fallan.** `.\.venv\Scripts\python.exe -m pytest tests\test_servidor.py -q`.

- [ ] **Paso 3: implementar.**
  - `_capturar` itera `captura.eventos()`.
  - `_traducir` lee `referencia.traductor` y `referencia.lineas_contexto` en cada vuelta.
  - Nueva tarea `_vigilar(recarga, captura, referencia, canal, config_arranque)`, que cada 0.5 s sigue el §6 "Tarea de vigilancia". Usa `asyncio.to_thread(recarga.fabrica_traductor, nueva)` y, si `nueva.traduccion.motor == "ollama"`, llama a `crear_traductor_ollama(nueva.ollama).cargar_en_segundo_plano()`.
  - El traductor anterior no se cierra explícitamente: puede estar en uso.
  - En `app.js`, `pintarEstado` muestra `config_error` como estado `"error"` con el texto `"Configuración: <error>"` (con prioridad después de `error`) y agrega `config_aviso` al `title`.
  - En `iniciar_servidor.py`, construir `CapturaEnVivo(config)`, `ReferenciaTraductor(crear_traductor(config), contexto)` y `Recarga(VigilanteConfiguracion(argumentos.config), config)`.

- [ ] **Paso 4: verificar.**
  - Todas las pruebas deben pasar.
  - Prueba a mano: con `iniciar_servidor.py --no-abrir` corriendo, editar `[bucle].tiempo_estable_ms` en `config.toml`; antes de 1 s, el estado de la página deja de mostrar el error y no hay reinicio.

- [ ] **Paso 5: `CLAUDE.md`.** Documentar la recarga en vivo, `en_vivo.py`, `vigilancia.py` y la convención "la configuración se aplica por secciones; el estabilizador conserva su memoria".

- [ ] **Paso 6: commit** con el mensaje "Etapa 1: el servidor aplica config.toml en vivo".

---

# Etapa 2: panel, pestaña Pantalla y modo Acomodar

### Tarea 6: `[overlay]` con `activo` y posición personalizada

**Archivos:**
- Modificar:
  - `traductor/configuracion.py` (`ConfigOverlay`, `POSICIONES_OVERLAY`, `_leer_overlay`)
  - `config.toml` (claves nuevas con comentarios en español, como en §4)
  - `traductor/ui/modelo_overlay.py` (`calcular_rectangulo`)
- Pruebas: `tests/test_configuracion.py` (agregar las claves a `CONFIG_VALIDA`) y `tests/test_modelo_overlay.py`

**Interfaces:**
- Produce:
  - `ConfigOverlay` suma `activo: bool`, `izquierda: int` (0..), `arriba: int` (0..), `ancho: int` (40..10000).
  - `POSICIONES_OVERLAY` suma `"personalizada"`.
  - `calcular_rectangulo` con `"personalizada"` devuelve `Rectangulo(izquierda, arriba, ancho, alto)` recortado al monitor.

- [ ] **Paso 1: escribir las pruebas que fallan:**
  - `test_carga_overlay` con los campos nuevos.
  - `test_rechaza_ancho_de_overlay_pequeno` (`ancho = 10`).
  - `test_overlay_personalizado`: `Rectangulo(100, 200, 1200, 260)`.
  - `test_overlay_personalizado_se_recorta_al_monitor`: con `izquierda=3000`, `ancho=1200` en un monitor de 3840, queda `izquierda == 2640`.

- [ ] **Paso 2: ejecutarlas y ver que fallan.** `.\.venv\Scripts\python.exe -m pytest tests\test_configuracion.py tests\test_modelo_overlay.py -q`.

- [ ] **Paso 3: implementar.** Agregar a `config.toml` `activo = true`, `izquierda = 0`, `arriba = 0` y `ancho = 1200`, con comentarios.

- [ ] **Paso 4: ejecutar todas las pruebas.** Deben pasar (`test_config_del_proyecto_es_valida` incluida).

- [ ] **Paso 5: commit** con el mensaje "Overlay: ajuste activo y posición personalizada".

### Tarea 7: geometría para arrastrar y redimensionar

**Archivos:**
- Crear: `traductor/ui/geometria.py` (sin Qt)
- Pruebas: `tests/test_geometria.py`

**Interfaces:**
- Usa: `Rectangulo`, `ANCHO_MINIMO_SELECCION` (40) y `ALTO_MINIMO_SELECCION` (20) de `modelo_overlay.py`.
- Produce (todo en píxeles físicos, relativos al monitor):
  - `Manija = Literal["mover", "n", "s", "e", "o", "ne", "no", "se", "so"]`
  - `manija_en(x: int, y: int, rect: Rectangulo, margen: int) -> Manija | None`: las esquinas tienen prioridad sobre los bordes; dentro del rectángulo, `"mover"`; fuera, `None`.
  - `arrastrar(rect: Rectangulo, manija: Manija, dx: int, dy: int, ancho_monitor: int, alto_monitor: int) -> Rectangulo`: el borde contrario a la manija queda fijo; tamaño mínimo 40×20; nunca sale del monitor.
  - `desplazar(rect: Rectangulo, direccion: Literal["izquierda", "derecha", "arriba", "abajo"], grande: bool, ancho_monitor: int, alto_monitor: int) -> Rectangulo`: 1 px, o 10 px si `grande`.

- [ ] **Paso 1: escribir las pruebas que fallan**, con `R = Rectangulo(100, 100, 400, 200)` y un monitor de 3840×2160:
  - `test_manija_en_esquina_y_borde`: `(100, 100)` → `"no"`; `(300, 100)` → `"n"`; `(300, 200)` → `"mover"`; `(50, 50)` → `None` (con `margen = 8`).
  - `test_arrastrar_mueve`: `("mover", 10, -5)` → `Rectangulo(110, 95, 400, 200)`.
  - `test_arrastrar_esquina_se`: `("se", 50, 30)` → `Rectangulo(100, 100, 450, 230)`.
  - `test_arrastrar_borde_o_deja_fijo_el_derecho`: `("o", 20, 0)` → `Rectangulo(120, 100, 380, 200)`.
  - `test_tamano_minimo`: `("e", -1000, 0)` da ancho 40.
  - `test_no_sale_del_monitor_al_mover`: `("mover", -500, 0)` da izquierda 0.
  - `test_desplazar`: `("derecha", False)` da izquierda 101; `("abajo", True)` da arriba 110; en el borde no sale del monitor.

- [ ] **Paso 2: ejecutarlas y ver que fallan.** `.\.venv\Scripts\python.exe -m pytest tests\test_geometria.py -q`.

- [ ] **Paso 3: implementar** las tres funciones.

- [ ] **Paso 4: ejecutar las pruebas.** Deben pasar.

- [ ] **Paso 5: commit** con el mensaje "Geometría para mover y redimensionar marcos".

### Tarea 8: proceso panel (bandeja, overlay en vivo y vigilante)

**Archivos:**
- Crear: `traductor/ui/panel.py`, `scripts/iniciar_panel.py` y `tests/conftest.py`
- Modificar:
  - `traductor/ui/overlay.py`: extraer el dibujo, agregar `aplicar` y eliminar `ejecutar_overlay`
  - `scripts/iniciar_servidor.py`: cambiar `--overlay` por `--sin-panel` y lanzar el panel siempre
  - `tests/test_ui_qt.py`: usar el fixture de `conftest.py`
- Eliminar: `scripts/iniciar_overlay.py`
- Pruebas: `tests/test_panel.py`

**Interfaces:**
- Usa: `VigilanteConfiguracion` (Tarea 2) y `calcular_rectangulo` con `personalizada` (Tarea 6).
- Produce:
  - En `overlay.py`:
    - `dibujar_overlay(pintor: QPainter, area: QRect, vista: Vista, config: ConfigOverlay, escala: float) -> None`. Es el cuerpo actual de `VentanaOverlay.paintEvent`, sin cambios de aspecto.
    - `VentanaOverlay.aplicar(self, geometria: QRect, escala: float, config: ConfigOverlay) -> None`.
  - En `panel.py`:
    - `class AppPanel(QObject)`, con `__init__(self, app: QApplication, ruta_config: Path, config: Configuracion)`.
    - `AppPanel.configuracion_cambiada = Signal(object)`: emite la `Configuracion` nueva tras aplicarla.
    - `AppPanel.estado_servidor = Signal(dict)`: reenvía los mensajes `estado` del WebSocket.
    - `AppPanel.aplicar_configuracion(self, config: Configuracion) -> None`: overlay en vivo, que respeta `activo` y recalcula el rectángulo.
    - `AppPanel.ventana_ajustes`, el atributo para la Tarea 10 (en esta tarea, `None`).
    - `ejecutar_panel(app: QApplication, ruta_config: Path) -> int`.
    - `bloquear_instancia_unica() -> QLockFile | None`: usa `QLockFile` en `QDir.tempPath() + "/traductor_panel.lock"` y devuelve `None` si ya hay otro panel.
  - En `tests/conftest.py`: el fixture `app` (`QApplication`, de sesión) y el ayudante `procesar_eventos(ms: int)`.

- [ ] **Paso 1: escribir las pruebas que fallan**, con un `config.toml` temporal:
  - `test_aplicar_mueve_el_overlay`: cambiar `[overlay].posicion` a `personalizada` y llamar a `aplicar_configuracion` cambia la geometría de la ventana del overlay.
  - `test_overlay_inactivo_se_oculta`: con `activo = false`, la ventana no es visible.
  - `test_cambio_externo_se_aplica_por_vigilancia`: escribir con `guardar_valores` y procesar eventos hasta 1.5 s emite `configuracion_cambiada` con el valor nuevo.
  - `test_segunda_instancia_se_niega` (punto a vigilar 5): mientras se conserva el primer `bloquear_instancia_unica()`, el segundo devuelve `None`.
  - En `test_ui_qt.py`, `test_el_overlay_se_dibuja` sigue pasando con `dibujar_overlay`.

- [ ] **Paso 2: ejecutarlas y ver que fallan.** `.\.venv\Scripts\python.exe -m pytest tests\test_panel.py tests\test_ui_qt.py -q`.

- [ ] **Paso 3: implementar.**
  - En `AppPanel`, el ícono de la bandeja:
    - Clic izquierdo: abre `ventana_ajustes` si existe.
    - Menú contextual: "Ajustes…", "Mostrar/ocultar overlay" (temporal, sin guardar) y "Salir".
  - Un `QTimer` de 500 ms llama a `VigilanteConfiguracion.revisar()`. Ante una configuración nueva llama a `aplicar_configuracion` y emite `configuracion_cambiada`; ante un error, lo guarda en `ultimo_error_config` para la barra de estado.
  - Cliente WebSocket y `EstadoOverlay` como en el `ejecutar_overlay` actual.
  - Manejo de Ctrl+C como en el `ejecutar_overlay` actual.
  - `iniciar_panel.py`: igual que el `iniciar_overlay.py` actual, pero llama a `bloquear_instancia_unica()`. Si devuelve `None`, imprime `"El panel ya está abierto (ícono ▼ en la bandeja)."` y sale con código 0.
  - `iniciar_servidor.py`:
    - Lanza el panel salvo con `--sin-panel`.
    - Con `--overlay` (que ya no existe), argparse da error.
    - Actualizar el docstring.

- [ ] **Paso 4: verificar.**
  - Todas las pruebas deben pasar.
  - Prueba a mano: `iniciar_servidor.py --no-abrir`; aparece el ▼ y, al editar `[overlay].tamano_letra` a mano, el overlay cambia en menos de 1 s.

- [ ] **Paso 5: commit** con el mensaje "Panel: bandeja, overlay en vivo y vigilancia de config.toml".

### Tarea 9: `EscritorConfig` (escritura con retardo)

**Archivos:**
- Crear: `traductor/ui/menu/__init__.py` y `traductor/ui/menu/escritor.py`
- Pruebas: `tests/test_menu_escritor.py`

**Interfaces:**
- Usa: `guardar_valores` (Tarea 1).
- Produce: `class EscritorConfig(QObject)`:
  - `__init__(self, ruta: Path, retardo_ms: int = 500)`
  - `cambiar(self, seccion: str, clave: str, valor: int | float | bool | str) -> None`: acumula el cambio y reinicia el temporizador.
  - `escribir_ya(self) -> None`
  - `es_propio(self, hash_: str) -> bool`: indica si ese hash lo escribió este escritor.
  - Señales: `guardando = Signal()`, `guardado = Signal(str)` (con el hash) y `fallo = Signal(str)` (con el mensaje).

- [ ] **Paso 1: escribir las pruebas que fallan:**
  - `test_cambios_seguidos_se_escriben_una_vez`: tres `cambiar` en menos de 100 ms y, tras procesar eventos 700 ms, `guardado` se emitió una vez y el archivo tiene los tres valores.
  - `test_escribir_ya_no_espera`.
  - `test_es_propio_reconoce_su_hash`.
  - `test_valor_invalido_emite_fallo_y_no_escribe`: `fallo` contiene el mensaje de `ErrorConfiguracion` y el archivo queda igual.
  - `test_tras_un_fallo_los_cambios_validos_siguientes_se_escriben`.

- [ ] **Paso 2: ejecutarlas y ver que fallan.** `.\.venv\Scripts\python.exe -m pytest tests\test_menu_escritor.py -q`.

- [ ] **Paso 3: implementar** con un `QTimer` de un solo disparo. Si el fallo es `PermissionError` persistente, los cambios pendientes se conservan.

- [ ] **Paso 4: ejecutar las pruebas.** Deben pasar.

- [ ] **Paso 5: commit** con el mensaje "Escritor de configuración con retardo".

### Tarea 10: ventana de ajustes y pestaña Pantalla

**Archivos:**
- Crear: `traductor/ui/menu/ventana.py` y `traductor/ui/menu/pantalla.py`
- Modificar: `traductor/ui/panel.py` (crear `ventana_ajustes`; conectar `configuracion_cambiada` y `estado_servidor`)
- Pruebas: `tests/test_menu_pantalla.py`

**Interfaces:**
- Usa: `EscritorConfig` (Tarea 9), las señales de `AppPanel` (Tarea 8), `listar_monitores()` y `SelectorRegion` (existentes).
- Produce:
  - `class PestanaMenu(Protocol)`: `cargar(self, config: Configuracion) -> None`. Actualiza los controles sin escribir: usa `blockSignals`.
  - `class VentanaAjustes(QWidget)`:
    - `__init__(self, escritor: EscritorConfig, config: Configuracion, pestanas: list[tuple[str, PestanaMenu]])`
    - `cargar(config)`
    - `mostrar_estado_servidor(estado: dict)`
    - `cambio_externo(config: Configuracion, hash_: str)`: recarga los controles solo si `not escritor.es_propio(hash_)`.
    - Botón "Restaurar al abrir": escribe con `escribir_ya` los valores de la configuración que había al abrir la ventana.
  - `class PestanaPantalla(QWidget)`:
    - `__init__(self, escritor: EscritorConfig)`
    - Señales `acomodar_pedido = Signal()` y `elegir_sobre_captura_pedido = Signal()`.
    - Controles según §7 "Pestaña Pantalla". Todos los spinbox con `setKeyboardTracking(False)` y los límites de `configuracion.py` y del monitor elegido.
    - "Pegar a la región" llama a `cambiar("overlay", "posicion", "sobre_region")`.
    - `vista_previa = Signal(object)`: emite en el acto, antes de escribir, la `Configuracion` vigente con los cambios de `[captura]` y `[overlay]` aplicados (`dataclasses.replace`). `AppPanel` la conecta a `aplicar_configuracion`, así el overlay reacciona sin esperar al escritor ni al vigilante (§7 "Overlay inmediato").

- [ ] **Paso 1: escribir las pruebas que fallan:**
  - `test_cambiar_spinbox_escribe_el_valor`: poner 1500 en el spinbox `arriba` y, tras procesar eventos 700 ms, el archivo tiene `arriba = 1500` en `[captura]`.
  - `test_spinbox_no_escribe_mientras_se_teclea` (punto a vigilar 3): los spinbox tienen `keyboardTracking() is False`.
  - `test_cargar_no_escribe`: `cargar(config)` no emite `guardando`.
  - `test_cambio_propio_no_recarga_controles` (punto a vigilar 2): después de que el escritor guarde, `cambio_externo` con ese hash no modifica un spinbox que el usuario cambió pero que aún no se escribió.
  - `test_cambio_externo_recarga_controles`.
  - `test_pegar_a_la_region`.
  - `test_cambio_de_overlay_se_previsualiza_al_instante`: mover el control de letra emite `vista_previa` con el `tamano_letra` nuevo antes de que `guardando` se emita.
  - `test_barra_de_estado`, con cuatro casos:
    - `config_aplicada` igual al hash escrito → contiene "✓ El servidor lo aplicó".
    - `config_error` → muestra el error.
    - `config_aviso` → muestra el aviso.
    - Sin conexión → "Servidor sin conexión: guardado en config.toml".
  - `test_restaurar_al_abrir`.

- [ ] **Paso 2: ejecutarlas y ver que fallan.** `.\.venv\Scripts\python.exe -m pytest tests\test_menu_pantalla.py -q`.

- [ ] **Paso 3: implementar.**
  - "Elegir sobre captura" lo maneja `AppPanel`:
    1. Oculta el overlay.
    2. Llama a `capturar_monitor` y a `seleccionar_region`.
    3. Escribe la región con `escritor.cambiar` y `escribir_ya`.
    4. Vuelve a mostrar el overlay.
  - `AppPanel` conecta `configuracion_cambiada` a `ventana_ajustes.cambio_externo(config, vigilante.hash_actual)` y `estado_servidor` a `mostrar_estado_servidor`.

- [ ] **Paso 4: verificar.**
  - Todas las pruebas deben pasar.
  - Prueba a mano: abrir el menú desde el ▼, mover el control de letra y ver el overlay cambiar al instante; mover la región y que la página siga capturando sin reiniciar.

- [ ] **Paso 5: commit** con el mensaje "Menú de ajustes con la pestaña Pantalla".

### Tarea 11: modo "Acomodar en pantalla"

**Archivos:**
- Crear: `traductor/ui/acomodar.py`
- Modificar: `traductor/ui/panel.py` (conectar `acomodar_pedido`) y `CLAUDE.md`
- Pruebas: `tests/test_acomodar.py`

**Interfaces:**
- Usa: `geometria.manija_en`, `arrastrar` y `desplazar` (Tarea 7); `dibujar_overlay`, `rectangulo_logico` y `excluir_de_captura` (Tarea 8); `EscritorConfig` (Tarea 9).
- Produce:
  - `class MarcoEditable(QWidget)`:
    - `__init__(self, rect: Rectangulo, monitor: Monitor, etiqueta: str)`
    - `rect: Rectangulo`, en píxeles físicos.
    - `cambiado = Signal()` y `seleccionado = Signal()`.
    - Método que se puede redefinir: `dibujar_contenido(self, pintor: QPainter, area: QRect) -> None`.
    - Teclas: flechas con `desplazar`, Enter emite `guardar_pedido` y Esc emite `cancelar_pedido`.
  - `class MarcoOverlay(MarcoEditable)`: dibuja con `dibujar_overlay`.
  - `class ModoAcomodar(QObject)`:
    - `__init__(self, config: Configuracion, monitor: Monitor, vista: Vista, escritor: EscritorConfig)`
    - `abrir() -> bool`: devuelve `False` si `excluir_de_captura` falla en algún marco.
    - `guardar()` y `cancelar()`.
    - `terminado = Signal(bool)`, que emite `True` si se guardó.

- [ ] **Paso 1: escribir las pruebas que fallan** (Qt real, ventanas por menos de 1 s):
  - `test_flechas_mueven_el_marco_seleccionado`: Shift+Derecha da `izquierda + 10`.
  - `test_guardar_escribe_region_y_overlay_personalizado`: tras mover el marco del overlay y llamar a `guardar()`, el archivo tiene `[overlay].posicion = "personalizada"` con el rectángulo nuevo, y `[captura]` con la región del marco de región.
  - `test_guardar_sin_mover_el_overlay_no_lo_vuelve_personalizado`.
  - `test_cancelar_no_escribe`.
  - `test_marcos_no_aparecen_en_la_captura`: con la misma técnica que `capturar_centro` de `test_ui_qt.py`, los colores del marco no aparecen.
  - `test_no_abre_si_no_se_puede_excluir`: con `excluir_de_captura` parcheado para devolver `False`, `abrir()` devuelve `False` y no queda ninguna ventana visible.

- [ ] **Paso 2: ejecutarlas y ver que fallan.** `.\.venv\Scripts\python.exe -m pytest tests\test_acomodar.py -q`.

- [ ] **Paso 3: implementar.**
  - Los movimientos del mouse, en coordenadas lógicas, se convierten a físicas multiplicando por la escala de la pantalla antes de llamar a `arrastrar`.
  - Barra flotante con Guardar y Cancelar, también excluida de la captura.
  - `AppPanel` oculta el overlay real mientras dura el modo y lo restaura al recibir `terminado`.
  - Mientras se arrastra no se escribe nada.

- [ ] **Paso 4: verificar.**
  - Todas las pruebas deben pasar.
  - Prueba a mano con el juego: acomodar la región sobre la caja de diálogo y el overlay al lado; Guardar; los clics vuelven al juego.

- [ ] **Paso 5: `CLAUDE.md`.** Documentar el panel, el menú, el modo Acomodar, `--sin-panel` y la eliminación de `iniciar_overlay.py`.

- [ ] **Paso 6: commit** con el mensaje "Etapa 2: panel, menú Pantalla y modo Acomodar".

---

# Etapa 3: pestaña Lectura (OCR)

### Tarea 12: pestaña Lectura con vista previa en vivo

**Archivos:**
- Crear: `traductor/ui/menu/lectura.py`
- Modificar: `traductor/ui/panel.py` (agregar la pestaña) y `CLAUDE.md`
- Pruebas: `tests/test_menu_lectura.py`

**Interfaces:**
- Usa: `EscritorConfig` y `PestanaMenu` (Tareas 9 y 10); `CapturadorRegion`, `preprocesar` y `OCRWindows` (existentes).
- Produce:
  - `@dataclass(frozen=True) class ResultadoVistaPrevia`, con los campos `original: np.ndarray`, `procesada: np.ndarray`, `lineas: tuple[str, ...]`, `ocr_ms: float` y `error: str | None`.
  - `class TrabajadorVistaPrevia(QObject)`:
    - `__init__(self, crear_capturador=CapturadorRegion, crear_motor_ocr=OCRWindows)`
    - `procesar(self, config: Configuracion) -> ResultadoVistaPrevia`, síncrono y testeable.
    - `resultado = Signal(object)`.
  - `class PestanaLectura(QWidget)`:
    - `__init__(self, escritor: EscritorConfig, trabajador: TrabajadorVistaPrevia)`
    - Controles de `[preprocesado]` y `[bucle]` con los límites de `configuracion.py`.
    - Vista previa cada 1 s, solo mientras la pestaña está visible.

- [ ] **Paso 1: comprobar el riesgo de §7.** En el directorio temporal de la sesión (no en el proyecto), ejecutar un `QThread` que llame a `asyncio.run(OCRWindows("en-US").reconocer(imagen))` con una imagen que diga "HELLO WORLD".
  - Si funciona, la vista previa corre en un `QThread`.
  - Si falla, corre con un `QTimer` en el hilo principal.
  - Anotar el resultado en el docstring de `lectura.py`.

- [ ] **Paso 2: escribir las pruebas que fallan:**
  - `test_procesar_devuelve_texto_e_imagenes`: con un capturador falso y el `MotorFalso` de `tests/test_bucle.py`, devuelve `lineas == ("Hello there",)` y `procesada.ndim` según el preprocesado.
  - `test_procesar_con_region_invalida_devuelve_error`: la fábrica lanza `ErrorCaptura` y el resultado trae `error` con el mensaje y sin excepción.
  - `test_cambiar_control_escribe`: cambiar `escala` a 0.5 da `escala = 0.5` en el archivo.
  - `test_vista_previa_solo_corre_visible`: con la pestaña oculta, el `QTimer` está detenido.
  - `test_cargar_no_escribe`.

- [ ] **Paso 3: ejecutarlas y ver que fallan.** `.\.venv\Scripts\python.exe -m pytest tests\test_menu_lectura.py -q`.

- [ ] **Paso 4: implementar.** Las imágenes se muestran escaladas en `QLabel` (BGR o gris → `QImage`, como `SelectorRegion`), junto con el texto y los ms.

- [ ] **Paso 5: verificar.**
  - Todas las pruebas deben pasar.
  - Prueba a mano: con el juego, cambiar binarización e invertir y ver la vista previa actualizarse.

- [ ] **Paso 6: `CLAUDE.md`** (pestaña Lectura y el resultado de la comprobación del hilo) y **commit** con el mensaje "Etapa 3: pestaña Lectura con vista previa del OCR".

---

# Etapa 4: pestaña Traducción

### Tarea 13: pestaña Traducción con prueba rápida

**Archivos:**
- Crear: `traductor/ui/menu/traduccion.py`
- Modificar: `traductor/traduccion/ollama.py`, `traductor/ui/panel.py` (agregar la pestaña) y `CLAUDE.md`
- Pruebas: `tests/test_traduccion_ollama.py` y `tests/test_menu_traduccion.py`

**Interfaces:**
- Usa: `EscritorConfig` y `PestanaMenu` (Tareas 9 y 10), `crear_traductor` y `crear_traductor_ollama` (existentes).
- Produce:
  - `TraductorOllama.listar_modelos(self) -> list[str]`: nombres de `/api/tags`; lanza `ErrorTraduccion` si no responde.
  - `class TrabajadorPrueba(QObject)`:
    - `__init__(self, fabrica_traductor=crear_traductor)`
    - `traducir(self, config: Configuracion, texto: str) -> tuple[str, float, str]`: devuelve traducción, ms y motor. Es síncrono y usa la configuración con `traduccion.cache = False`.
    - `listo = Signal(str, float, str)` y `fallo = Signal(str)`.
  - `class PestanaTraduccion(QWidget)`:
    - `__init__(self, escritor: EscritorConfig, trabajador: TrabajadorPrueba, crear_ollama=crear_traductor_ollama)`
    - Controles de §7 "Pestaña Traducción".
    - Los controles de Ollama se desactivan con `motor = "argos"`.

- [ ] **Paso 1: escribir las pruebas que fallan:**
  - En `test_traduccion_ollama.py`, contra `ServidorOllamaFalso`:
    - `test_listar_modelos`: devuelve `["qwen2.5:7b"]`.
    - `test_listar_modelos_sin_ollama`: lanza `ErrorTraduccion`.
  - En `test_menu_traduccion.py`, con un `ServidorOllamaFalso` importado de ese módulo:
    - `test_lista_de_modelos_incluye_el_actual_aunque_ollama_no_responda`: el combo contiene el modelo de la configuración y la etiqueta de estado empieza con "no disponible".
    - `test_estado_modelo_cargado`: con el servidor falso (`cargados = ["qwen2.5:7b"]`), la etiqueta dice "disponible · modelo cargado".
    - `test_cambiar_motor_escribe_y_desactiva_ollama`.
    - `test_prueba_rapida_sin_cache`: con una fábrica falsa, la configuración recibida tiene `traduccion.cache is False`.
    - `test_prueba_rapida_error_se_muestra`.
    - `test_cargar_no_escribe`.

- [ ] **Paso 2: ejecutarlas y ver que fallan.** `.\.venv\Scripts\python.exe -m pytest tests\test_traduccion_ollama.py tests\test_menu_traduccion.py -q`.

- [ ] **Paso 3: implementar.**
  - La prueba rápida y la consulta de modelos corren en un `QThread`, para no congelar el menú: Ollama puede tardar hasta `ESPERA_VERIFICACION_S`.
  - El estado de Ollama se refresca al mostrar la pestaña, con `listar_modelos()` y `modelo_cargado()`. La etiqueta dice "disponible · modelo cargado", "disponible · modelo sin cargar" o "no disponible: <motivo>".

- [ ] **Paso 4: verificar.**
  - Todas las pruebas deben pasar.
  - Prueba a mano: cambiar el motor a Argos desde el menú y ver la página mostrar "Capturando · argos" sin reiniciar; probar una frase.

- [ ] **Paso 5: `CLAUDE.md`** (pestaña Traducción y estado final del menú) y **commit** con el mensaje "Etapa 4: pestaña Traducción con prueba rápida".
