# Traductor de diálogos de juegos

Captura una región fija de la pantalla donde un juego muestra diálogos en inglés,
extrae el texto con OCR, lo traduce al español y lo muestra en una página web
local en tiempo real. Uso local en Windows, sin servicios de pago.

## Reglas del proyecto

- **Todo en español**: nombres de módulos, clases, funciones y variables,
  comentarios, docstrings, mensajes e interfaz. Solo quedan en inglés las
  palabras clave de Python, las APIs de bibliotecas y las claves que exigen
  terceros (p. ej. `left`/`top` de mss).
- **Trabajo por fases** (ver abajo). Antes de cada fase: resumen del plan y
  esperar confirmación. Al terminar: indicar cómo probarla manualmente.
- **Cambios mínimos y enfocados.** No adelantar trabajo de fases posteriores:
  ni módulos, ni secciones de `config.toml`, ni dependencias.
- **Sin inyección en el proceso del juego**: solo captura de pantalla estándar.
- **El servidor escucha solo en 127.0.0.1** por defecto.

## Entorno y comandos

Python 3.12 (3.14 es demasiado reciente para algunas dependencias de fases
futuras). Comandos en PowerShell desde la raíz del proyecto:

```powershell
py -3.12 scripts\instalar.py                 # todo de una vez (con el Python del sistema)
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
python scripts\instalar_modelo_argos.py      # modelo en→es (87.5 MB) en modelos/
winget install Ollama.Ollama                 # opcional, motor "ollama"
python scripts\instalar_hy_mt.py            # modelo de [ollama].modelo: hy-mt2:1.8b (1.9 GB)
python scripts\instalar_hy_mt.py --modelo hy-mt3:7b  # más calidad, ~5.7 GB de VRAM
ollama pull gemma2:9b                        # opcional, más calidad y más VRAM (~5.4 GB)

python scripts\seleccionar_region.py         # marcar la caja de diálogo con el mouse
python scripts\iniciar_servidor.py           # todo junto: abre http://127.0.0.1:8765/
                                             # (config.toml se aplica en vivo mientras corre)
python scripts\iniciar_servidor.py --sin-panel # sin el panel (ícono ▼, menú y overlay)
python scripts\iniciar_panel.py              # solo el panel (con un servidor --sin-panel)
python scripts\crear_acceso_directo.py       # acceso directo sin consola (escritorio, Inicio y esta carpeta)

python scripts\probar_captura.py --listar-monitores
python scripts\probar_captura.py --retraso 5
python scripts\diagnosticar_ocr.py --retraso 5
python scripts\diagnosticar_ocr.py --imagen capturas\region_<fecha>.png --escala 2 --invertir
python scripts\ejecutar_bucle.py --detalle
python scripts\ejecutar_bucle.py --traducir
python scripts\traducir_texto.py "Welcome, traveler!"
pytest
```

## Arquitectura

Flujo de datos: captura → preprocesado → OCR → estabilizador → traducción → servidor web.

| Ruta | Responsabilidad |
|---|---|
| `config.toml` | Configuración del usuario. Una sección por componente. Git lo ignora: se crea copiando `config.ejemplo.toml` (la plantilla, la que va en git) la primera vez que se carga la ruta predeterminada (`crear_configuracion_si_falta`). |
| `traductor/configuracion.py` | Lee `config.toml` y lo convierte en dataclasses inmutables validadas. |
| `traductor/captura.py` | `CapturadorRegion`: captura la región con mss y devuelve un arreglo BGR. |
| `traductor/preprocesado.py` | `preprocesar()`: escala → grises → contraste → binarización → inversión, según `[preprocesado]`. |
| `traductor/ocr.py` | `OCRWindows` (Windows.Media.Ocr vía winrt): verifica el idioma al crearse y devuelve `ResultadoOCR` con las líneas. `MotorOCR` es la interfaz para otros motores. |
| `traductor/cambios.py` | `DetectorCambios`: diferencia máxima entre bloques de la captura y la imagen del último OCR. |
| `traductor/estabilizador.py` | `EstabilizadorTexto` (lógica pura): emite un `Dialogo` cuando el texto deja de cambiar, sin repetir el último. |
| `traductor/bucle.py` | `BucleCaptura`: une captura → cambio → preprocesado → OCR → estabilizador; `ejecutar()` es un generador async con un `ResultadoCiclo` por vuelta. |
| `traductor/imagen.py` | Utilidades de imagen compartidas (`leer_imagen`, `guardar_png`). |
| `traductor/traduccion/base.py` | Interfaz `Traductor` (`async traducir(texto, contexto)`), `LineaContexto(original, traduccion)` y `ErrorTraduccion`. |
| `traductor/traduccion/ollama.py` | `TraductorOllama`: API `/api/chat` de Ollama con urllib; prompt con contexto, limpieza de la respuesta, verificación, lista de modelos (`listar_modelos`), precarga y carga en segundo plano, `liberar()` (suelta el modelo de la memoria de video). Formato propio de Hy-MT (`armar_mensajes_hy_mt`) e instalación de los modelos de `MODELOS_HY_MT` con su plantilla oficial (`instalar_hy_mt`). |
| `traductor/traduccion/respaldo.py` | `TraductorConRespaldo`: principal (Ollama) y, si falla, respaldo (Argos); pausa el principal `reintento_s` tras un fallo. Su `nombre` indica el motor activo. |
| `traductor/traduccion/argos.py` | `TraductorArgos`: modelo de Argos con CTranslate2 + SentencePiece (sin el paquete `argostranslate`, que arrastra torch). Divide en oraciones y traduce en lote. Instalación y verificación del modelo. |
| `traductor/traduccion/cache.py` | `TraductorConCache`: envuelve cualquier `Traductor`; caché SQLite con clave (motor, texto). |
| `traductor/traduccion/__init__.py` | `crear_traductor(config)`: Argos, o Ollama con respaldo a Argos; cada motor con su propia caché. |
| `traductor/canal.py` | `CanalDialogos` (lógica pura): historial con ids, ampliaciones, traducciones pendientes y una cola de mensajes por cliente. Documenta el protocolo JSON (también los pedidos de los clientes: `traducir_ahora` del panel y `reintentar` de la página). |
| `traductor/servidor.py` | `crear_app()`: FastAPI con `/` (página) y `/ws`; al arrancar lanza las tareas de captura (continua en automático; en manual, `ControlCaptura` y una ráfaga por pedido), traducción (en orden, de a una) y, con una `Recarga`, vigilancia de `config.toml`. |
| `traductor/en_vivo.py` | `CapturaEnVivo` (captura → OCR → estabilizador, `aplicar(config)` sin cortar; `leer_una_vez()`, la ráfaga del modo manual), `ReferenciaTraductor` (traductor intercambiable), `secciones_cambiadas`, `lineas_de_contexto`. |
| `traductor/registro.py` | `configurar_registro(proceso)`: registro en `registro/<proceso>.log` (servidor y panel, uno cada uno: en Windows dos procesos no pueden reciclar el mismo archivo), reciclado a 1 MB × 3; INFO del traductor y WARNING de bibliotecas; ganchos `sys.excepthook`/`threading.excepthook` con traceback. Nunca el texto de los diálogos. |
| `traductor/avisos.py` | `avisar()` y `ejecutar_con_avisos()`: mensajes al usuario en la consola o, sin consola (`pythonw.exe`), en una ventana de aviso. |
| `traductor/perfiles.py` | Perfiles por juego (lógica sin Qt): `perfiles/<nombre>.toml` con las secciones de `config.toml` salvo `[servidor]` y `[perfil]`; listar, guardar (solo si cambió), leer, renombrar, borrar, `existe_perfil` (sin distinguir mayúsculas) y `secciones_de_perfil`. |
| `traductor/vigilancia.py` | `VigilanteConfiguracion.revisar()`: configuración nueva, error o `None` si el contenido (hash) no cambió. |
| `traductor/web/` | Página sin frameworks: `index.html`, `estilos.css`, `app.js` (WebSocket con reconexión, aviso de fallas en el escenario, Reintentar, "Ir a la línea nueva", atajos con Alt). |
| `traductor/ui/modelo_overlay.py` | Lógica sin Qt: `EstadoOverlay` (qué mostrar según los mensajes), geometría del overlay, correspondencia monitor↔pantalla, coordenadas del selector. |
| `traductor/ui/overlay.py` | `VentanaOverlay` (transparente, sin clics, excluida de la captura; `aplicar()` en vivo), `dibujar_overlay()`, `ClienteWebSocket` (QThread; `enviar()` manda el pedido de traducción), `crear_icono()`. |
| `traductor/ui/panel.py` | `AppPanel`: el proceso de escritorio (ícono ▼ en la bandeja, menú de ajustes, overlay, barrita, atajo, cliente WebSocket); vigila `config.toml` cada 0.5 s y aplica `[captura]`/`[overlay]` al overlay y `[control]` a la barrita y al atajo. `ejecutar_panel()` abre los ajustes al arrancar. `bloquear_instancia_unica()` evita dos paneles. |
| `traductor/ui/barra.py` | `VentanaBarra`: la barrita flotante ("▼ Ajustes", Auto \| Manual como selector discreto y, solo en manual, "Traducir · F9" como acción principal, con el atajo que de verdad funciona: `mostrar_atajo`; se ubica con su ancho final); siempre encima, sin tomar el foco y excluida de la captura; se arrastra y avisa su posición en píxeles físicos. |
| `traductor/ui/atajo.py` | `AtajoGlobal`: el atajo de `[control]` con `RegisterHotKey` (WM_HOTKEY por un filtro de eventos nativos de Qt); `codigos_win32()`. |
| `traductor/ui/menu/` | Menú de ajustes: `escritor.py` (`EscritorConfig`: junta cambios y escribe a los 500 ms), `ventana.py` (`VentanaAjustes`: pestañas, barra de estado con un resumen en estado normal y errores que marcan su pestaña con ⚠ y ofrecen "Ir a …" (`pestana_del_error`: la sección que nombra el error y, si no, lo que menciona, sin mirar las rutas), "Deshacer cambios", Esc cierra), `juego.py` (pestaña Juego, la primera: `[control]` (modo, atajo con `CampoAtajo`, barrita) y si se muestra el overlay), `pantalla.py` (pestaña Pantalla: región y overlay; un monitor que no está se ve como "2 · no conectado" y no se puede volver a elegir), `lectura.py` (pestaña Lectura: `[preprocesado]` y `[bucle]`, este plegado en "Avanzado" con "Valores por defecto" (`BUCLE_POR_DEFECTO`), con vista previa del OCR; `TrabajadorVistaPrevia` en un QThread), `perfiles.py` (`BarraPerfiles`, arriba de las pestañas: elegir, nuevo, renombrar, borrar; solo pide, el panel hace el trabajo), `traduccion.py` (pestaña Traducción: motor, caché, Ollama con su estado y lista de modelos, prueba rápida sin caché), `controles.py` (spinboxes, área desplazable y `conectar_control`/`mostrar_valor`, que unen cada control con su clave de `config.toml`). |
| `traductor/ui/acomodar.py` | Modo "Acomodar en pantalla": `MarcoEditable`/`MarcoRegion`/`MarcoOverlay` arrastrables sobre el juego y `ModoAcomodar` (Guardar/Cancelar). |
| `traductor/ui/geometria.py` | Lógica sin Qt para arrastrar, redimensionar y mover con flechas (píxeles físicos). |
| `traductor/ui/selector_region.py` | `SelectorRegion`: arrastrar un rectángulo sobre una captura congelada del monitor (corre su propio `QEventLoop`). |
| `scripts/` | Scripts de prueba y diagnóstico, ejecutables directamente. `instalar.py` (`Instalador`) instala todo en un paso: corre con el Python del sistema y solo biblioteca estándar hasta que existe `.venv`; después llama a los otros scripts con el Python del entorno. Cada paso se salta si ya está hecho; un fallo de pip detiene todo, los demás quedan como pendientes. |
| `tests/` | Pruebas con pytest. |
| `capturas/`, `modelos/`, `cache/`, `perfiles/`, `registro/` | Salida de scripts, modelos descargados, caché de traducciones, perfiles por juego y registros (ignorados por git). |
| `.github/ISSUE_TEMPLATE/falla.md` | Plantilla para reportar fallas (pide los dos `.log`). |

## Convenciones

- Estilo: `snake_case` para módulos, funciones y variables; `PascalCase` para
  clases; `MAYUSCULAS` para constantes. Anotaciones de tipo en funciones públicas.
- **Imágenes**: arreglos numpy `uint8` BGR de forma `(alto, ancho, 3)`, el
  formato de OpenCV. Después del preprocesado pueden ser grises `(alto, ancho)`;
  el OCR acepta ambos.
- **OCR asíncrono**: `MotorOCR.reconocer()` es `async` (la API de Windows lo es
  y el servidor de la fase 5 también). Desde código síncrono usar `asyncio.run`.
- **Límite de tamaño**: el OCR de Windows acepta como máximo 10 000 px por lado;
  región × escala no debe superarlo.
- **Detección de cambios**: usar la diferencia **máxima** por bloques, nunca la
  media de toda la región. Una letra nueva en 3840×520 mueve la media ~0.05
  pero el máximo >100; con la media el bucle emitía diálogos a medio escribir.
  Un falso positivo solo cuesta un OCR extra; un falso negativo emite texto
  incompleto.
- **Tiempo inyectable**: la lógica que depende del tiempo (`EstabilizadorTexto`,
  `BucleCaptura`) recibe el instante o un `reloj` para probarse sin esperas.
- **Traducción asíncrona**: `Traductor.traducir()` es `async`; el trabajo de CPU
  va en `asyncio.to_thread` para no bloquear el bucle ni el servidor. La caché
  SQLite se usa desde un hilo a la vez (`check_same_thread=False`: al recargar
  se crea en otro hilo).
- **Servidor**: la captura y la traducción son tareas separadas unidas por una
  cola de ids; la captura nunca espera a la traducción. Un fallo en cualquiera
  de las dos se informa en el canal (estado o entrada con `error`) y el
  servidor sigue en pie. Al cerrar tareas propias dentro de una conexión, esperar
  con `asyncio.wait` (`_cerrar_tareas`), nunca con `gather`: si llega la cancelación
  de anyio mientras se espera, `gather` la recrea sin su mensaje y anyio la deja
  escapar (fallaba de vez en cuando una prueba con `TestClient`). Los registros
  de uvicorn se silencian (`warning`); los scripts muestran sus propios mensajes
  en español.
- **Versión**: `traductor.__version__` es la única fuente (sale en la primera línea
  del registro); al subirla se agrega su entrada en `CHANGELOG.md` (lo verifica una
  prueba) y una etiqueta `vX.Y.Z` en master.
- **Plantilla**: los valores de fábrica y los comentarios nuevos van en
  `config.ejemplo.toml`; su región cabe en un monitor de 1920x1080 (lo verifica una
  prueba). `cargar_configuracion` crea `config.toml` solo para la ruta
  predeterminada (un `--config` que no existe sigue siendo un error) y nunca lo pisa.
- **Configuración en vivo**: `config.toml` es la única fuente de verdad. El
  servidor lo revisa cada 0.5 s (`VigilanteConfiguracion`, por hash) y aplica
  **por secciones** (`secciones_cambiadas`): `[captura]`/`[preprocesado]`/
  `[bucle]`/`[ocr]` → `CapturaEnVivo.aplicar` (el estabilizador **conserva su
  memoria**, así el diálogo en pantalla no se reemite); `[traduccion]`/
  `[ollama]`/`[argos]` → traductor nuevo armado en otro hilo e intercambiado
  entre dos traducciones; `[control]` → `ControlCaptura.cambiar_modo` (el panel
  lo aplica a la barrita y al atajo); `[servidor]` → solo `config_aviso` (requiere
  reiniciar). Primero se arma todo lo que puede fallar; si algo falla se
  publica `config_error` y sigue la configuración anterior. `config_aplicada`
  es el hash de lo aplicado. `CapturaEnVivo.aplicar` rechaza una región ×
  escala que el OCR no acepta (`validar_tamano`, máx. 10 000 px por lado): si
  no, el primer ciclo detendría la captura. Si la captura se detuvo (por
  cualquier error), aplicar `[captura]`/`[preprocesado]`/`[bucle]`/`[ocr]` la
  vuelve a arrancar. Tras un error de lectura (archivo bloqueado) la vigilancia
  devuelve la configuración en la siguiente lectura buena, aunque no haya
  cambiado, para retirar el error publicado.
- **Contexto de traducción**: lo arma el servidor desde el historial del canal
  (`contexto_para`), no el motor: así incluye las líneas que salieron de la
  caché o del respaldo y excluye las reemplazadas por ampliaciones.
- **Ollama**:
  - Si el cliente corta por tiempo de espera, Ollama **aborta la carga del
    modelo**. Por eso `traducir()` consulta `/api/ps` y, si el modelo no está en
    memoria, lo carga aparte (`cargar_en_segundo_plano`) y falla enseguida
    para que traduzca el respaldo. Nunca esperar una carga dentro del tiempo de
    espera de una traducción.
  - El prompt está en **inglés** a propósito (excepción a la regla de idioma):
    es un dato para el modelo, no código ni interfaz; medido con qwen2.5:7b, en
    español cometía errores de concordancia y de sentido que en inglés no.
  - urllib sin proxies (`ProxyHandler({})`): Ollama es local.
  - Cada traducción pide `"think": false`: los modelos que razonan (qwen3.5:9b)
    gastaban los `MAXIMO_TOKENS_RESPUESTA` en el razonamiento y devolvían la
    traducción vacía (~5 s por línea y todo al respaldo). Los que no razonan lo
    ignoran (verificado con hy-mt2 y gemma2 en Ollama 0.40).
  - El modelo queda en la memoria de video `MANTENER_CARGADO` (30 min) tras la
    última traducción. Al aplicar una configuración que lo deja sin uso (motor a
    Argos, otro modelo u otra URL; `modelo_ollama_a_liberar`), el servidor lo
    libera en otro hilo (`liberar_modelo_ollama`, `keep_alive: 0`): esa memoria
    vuelve al juego. Liberar un modelo que no está cargado no lo carga (verificado
    con Ollama 0.40). Solo se libera si el traductor nuevo se armó bien.
  - **Hy-MT2** (`hy-mt2:1.8b`, el modelo por defecto): la plantilla que Ollama
    saca de su GGUF está rota (no inserta el texto; respondía "onse"), así que
    `instalar_hy_mt()` lo descarga, lo crea con la oficial (`PLANTILLA_HY_MT`)
    y borra el original; por eso los avisos dicen `comando_para_instalar()` y no
    `ollama pull`. `MODELOS_HY_MT` es el catálogo que sabe instalar: `hy-mt2:1.8b`,
    `hy-mt3:1.8b` (misma plantilla y misma calidad) y `hy-mt3:7b` (Q4_K_M, ~5.7 GB,
    el mejor de los medianos), que usa otra familia de tokens (`PLANTILLA_HY_MT_7B`):
    la plantilla de su GGUF solo arma un turno y perdería el contexto. El formato se elige por el nombre (`usa_formato_hy_mt`): el
    pedido oficial de Tencent por línea y el contexto como **turnos anteriores**
    (usuario pide, asistente responde). Con el contexto como información de fondo
    (el formato oficial), el modelo de 1.8B traducía la consigna entera.
- **Fin de diálogo**: cuando la región lleva `tiempo_estable_ms` sin texto, el
  estabilizador emite `FinDialogo` y el canal difunde `estado` con
  `dialogo_visible: false` (el overlay se vacía, la página atenúa). Tras un
  cierre, un diálogo igual al anterior se vuelve a emitir (nueva aparición).
- **Modo manual** (`[control].modo`, para aligerar el juego): el servidor no
  captura ni hace OCR. Con cada pedido `{"tipo": "traducir_ahora"}` por `/ws`
  (botón Traducir de la barrita o el atajo, desde el panel) hace una ráfaga
  (`leer_una_vez`): un `BucleCaptura` nuevo, **sin memoria**, así el mismo texto
  pedido dos veces se vuelve a emitir; termina cuando el texto se queda quieto
  `tiempo_estable_ms`, o a los `TOPE_RAFAGA_S` (5 s) con la última lectura. Sin
  texto publica el fin del diálogo (el overlay se vacía). Un pedido durante una
  ráfaga o en automático se descarta (`ControlCaptura.pedir`), nunca se encola.
  Cambiar el modo cancela la tarea de captura en marcha (`asyncio.wait`, como
  `_cerrar_tareas`). El atajo (`RegisterHotKey`) se registra **solo en manual**:
  mientras está registrado, ninguna otra ventana recibe esa tecla. Las pruebas
  usan atajos como `Ctrl+Alt+Shift+F24`, nunca F9, y simulan la tecla con
  `PostThreadMessageW(WM_HOTKEY)`. La barrita no toma el foco
  (`WS_EX_NOACTIVATE`) y se oculta, como el overlay, durante Acomodar y Elegir
  sobre captura; el modo y su posición se escriben enseguida (`escribir_ya`). Su
  botón Traducir se habilita con el modo que **aplicó el servidor** (llega en
  `estado`), no con el de `config.toml`: antes de aplicarlo, el pedido se
  descartaría. Los avisos van escritos en la barrita: una ventana que nunca está
  activa no muestra ayudas emergentes. Si falta el monitor de `[captura]`, el
  panel no aplica nada (tampoco el modo ni el atajo), como el servidor. El campo
  del atajo (`CampoAtajo`) graba la tecla física (código virtual de Windows): Qt
  llama "Ctrl+Shift+%" a Ctrl+Shift+5 en un teclado español. El estado lleva el
  `atajo` de `[control]` para que la página diga qué presionar ("Presiona F9…").
- **Perfiles por juego**: `config.toml` sigue siendo la configuración en uso; un
  perfil es una copia de sus valores (tal como están escritos, con rutas
  relativas, solo claves conocidas: `CLAVES_POR_SECCION`) en
  `perfiles/<nombre>.toml`, salvo `[servidor]` y `[perfil]`. `[perfil].activo`
  dice cuál está en uso (vacío = sin perfil). Cambiar de perfil (`AppPanel`):
  primero se escribe lo pendiente del menú y se guarda el perfil activo; después,
  una sola `guardar_valores` con los valores del elegido y `activo` (validada
  entera: un valor inválido no cambia nada); se aplica en el acto, se recargan
  todas las pestañas y "Deshacer cambios" pasa a referirse al perfil nuevo.
  Se cancela si un ajuste del menú no se pudo escribir (archivo en uso): se
  escribiría después con otro perfil activo y quedaría en el perfil equivocado.
  Guardado automático: cada versión nueva de `config.toml` se copia al perfil
  activo con el texto que leyó la vigilancia (`texto_actual`) y el `activo` de
  ese texto, no de `self.config` (que queda viejo si no se pudo aplicar); también
  al arrancar el panel. Los nombres no distinguen mayúsculas (en Windows serían
  el mismo archivo). Los diálogos de la barra se excluyen de la captura.
  `activo` cambiado a mano con el panel abierto carga ese perfil si existe
  (`_cambio_de_perfil_a_mano`, comparando con `_activo_conocido`); con el panel
  cerrado no se puede distinguir de un cambio de valores y los ajustes pasan a
  ese perfil al arrancar. Las escrituras de perfiles se registran como propias
  del escritor (`registrar_propio`) para que la barra de estado las siga. Un
  perfil con un valor que no es escalar (lista, fecha, tabla) es ilegible. La
  rueda del mouse no cambia de perfil (cada paso cargaría otro modelo).
  Los errores de las operaciones de perfil van a su propio aviso
  (`mostrar_aviso_perfil`), que la vigilancia no retira: dura hasta la siguiente
  operación que sale bien. Durante Acomodar no se opera sobre perfiles. Crear y
  borrar el activo escriben primero `activo` y después el archivo, y renombrar el
  activo se deshace si `activo` no se pudo escribir: un fallo de `config.toml`
  (p. ej., OneDrive) no deja perfiles a medias. Los nombres no pueden ser
  "(sin perfil)" ni de dispositivo de Windows (CON, NUL, COM1…), y un nombre con
  ruta nunca sale de `perfiles/`.
- **Panel y menú**: un solo proceso Qt (ícono, menú, overlay y barrita); al
  arrancar se abren los ajustes y el clic izquierdo en el ▼ los vuelve a abrir. "Salir" cierra el panel e
  `iniciar_servidor.py` se detiene al ver que el panel terminó (sin consola,
  es la única forma de cerrarlo). El menú escribe con `EscritorConfig`
  (retardo de 500 ms, sin escribir a cada paso de un control) y previsualiza
  `[captura]`/`[overlay]` en el overlay en el acto (`vista_previa`; de esa copia
  el panel toma solo la región y el overlay: las otras secciones de la pestaña
  Pantalla pueden estar viejas). Al volver un cambio por la vigilancia, los
  controles se recargan solo si no es propio (`es_propio(hash)`, que reconoce
  cada versión propia una sola vez) y no hay cambios sin escribir
  (`hay_pendientes`); con cambios sin escribir, el overlay sigue mostrando la
  región y el overlay del menú. Acomodar y Elegir sobre captura recargan solo
  la pestaña Pantalla y dejan el overlay real oculto mientras duran. El panel
  lee la lista de monitores una vez (y de nuevo si falta el pedido).
  "Deshacer cambios" compara con el archivo leído en ese momento, no con
  una copia (la vigilancia llega hasta 0.5 s tarde). "Lo de al abrir" lo fija
  `VentanaAjustes.abrir()` (el ícono ▼) solo si la ventana estaba cerrada:
  minimizarla o que el panel la oculte un momento (Acomodar, Elegir sobre
  captura) no cuenta. Los errores que ve solo el panel (config.toml inválido
  con el servidor apagado, Acomodar que no puede abrir) van a la barra con
  `mostrar_error_local`. Cambiar de monitor calcula la región entera y escribe
  los cinco valores juntos; un máximo de spinbox nunca baja del mínimo (Qt
  bajaría también el mínimo y daría negativos). Los spinboxes usan
  `setKeyboardTracking(False)` para no guardar valores a medio teclear.
- **Vista previa del OCR** (pestaña Lectura): corre en un `QThread`; se
  comprobó que el OCR de WinRT y mss funcionan fuera del hilo principal. Un
  pedido a la vez: los que llegan mientras el OCR trabaja se juntan en uno
  (nunca una cola de pedidos viejos). Solo con la pestaña a la vista; cada
  lectura abre su propia sesión de mss, y los errores vuelven en el resultado
  (sin resultado la pestaña esperaría para siempre). El panel le pasa la región
  con `usar_captura` y la detiene en `cerrar()` (destruir un `QThread` en
  marcha cierra el proceso). El texto del OCR va en un `QPlainTextEdit`
  (siempre texto plano).
- **Pestaña Traducción**: consultar a Ollama y la prueba rápida corren en
  hilos de Python (daemon), no en un `QThread`: pueden tardar hasta
  `tiempo_espera_s` y un `QThread` habría que esperarlo al cerrar el panel. Los
  resultados vuelven con señales de objetos propios (`ConsultaOllama`,
  `TrabajadorPrueba`), que siguen vivos aunque la pestaña se cierre. La prueba
  usa un traductor nuevo con la configuración de la pestaña (con los cambios
  aún sin escribir) y `cache = false`, así el tiempo es real; si tradujo el
  respaldo, el detalle dice por qué. Las consultas pedidas mientras otra está
  en curso se juntan en una.
- **Límites de los valores**: `LIMITES_PREPROCESADO`/`LIMITES_BUCLE`/
  `LIMITES_OVERLAY`/`LIMITES_OLLAMA` de `configuracion.py` validan el archivo
  y fijan el rango de los controles (también el tamaño mínimo del marco del
  overlay en Acomodar).
- **Bucles anidados de Qt**: desde el panel ya hay un bucle en marcha; nunca
  llamar a `app.exec()` desde una acción (vuelve enseguida). Usar un
  `QEventLoop` local, como `seleccionar_region()`.
- **Modo Acomodar**: con el overlay "sobre la región" hay un solo marco (dos
  superpuestos no se podrían agarrar por separado); con encima/debajo, el
  marco del overlay sigue a la región hasta que se lo mueve, y moverlo lo
  guarda como `posicion = "personalizada"`. Nada se escribe hasta Guardar.
- **Overlay y captura**: el overlay usa `SetWindowDisplayAffinity(...,
  WDA_EXCLUDEFROMCAPTURE)`; si falla, no se muestra con "sobre_region" porque
  el OCR leería la traducción. Lo mismo vale para toda ventana que pueda quedar
  sobre el juego (menú, barrita, marcos y barra de Acomodar). `tests/test_ui_qt.py` verifica que mss no lo ve.
- **Qt y DPI**: crear `QApplication` **antes** de usar mss (Qt fija la
  conciencia de DPI del proceso). La región está en píxeles físicos; Qt usa
  lógicos (físicos / `devicePixelRatio`; p. ej., 4K al 300 %). El selector
  calcula sobre la captura misma, así que no depende del escalado.
  `tamano_letra` del overlay está en píxeles lógicos (como cualquier texto).
- **Editar config.toml**: `guardar_valores(ruta, {seccion: {clave: valor}})`
  reemplaza solo valores línea por línea, conservando comentarios, BOM y
  finales de línea; agrega las claves que faltan al final de su sección (y una
  sección conocida que falta, al final del archivo, p. ej. `[control]`); valida
  antes de escribir y escribe de forma atómica (reintenta si el archivo está en
  uso). Reconoce cadenas con `#` adentro y, después de editar, verifica con
  `tomllib` que cambió solo lo pedido (una cadena de varias líneas puede tener
  algo parecido a "clave = valor"); si no, no escribe. Todo problema de
  lectura o escritura sale como `ErrorConfiguracion` (`ErrorArchivoEnUso` si
  vale reintentar). Devuelve el hash. `guardar_region()` la usa. No usar un
  serializador TOML (borraría los comentarios). `formatear_valor`,
  `escribir_atomico` y `leer_texto_configuracion` son públicas: los perfiles
  escriben con el mismo formato y la misma escritura atómica.
- **Seguridad del WebSocket**: `origen_valido()` exige Origin == `http://{Host}`
  y, si se escucha solo en 127.0.0.1, que Host sea un nombre local (evita que
  otros sitios o un DNS rebinding lean los diálogos).
- **Página**: todo texto se inserta con `textContent` (el OCR puede leer `<`);
  solo fuentes incluidas en Windows (Sitka, Bahnschrift, Cascadia), sin
  peticiones externas; preferencias en `localStorage` con try/catch. Una falla
  (sin conexión, `error`, `config_error`) se ve **en el escenario** (`#alerta`:
  el título es lo que va antes de ": " en el mensaje del servidor, más qué
  hacer), cambia el filete de la caja y pone el sello "sin actualizar desde las
  HH:MM"; la píldora solo resume. Una línea que no se tradujo tiene Reintentar
  (`{"tipo": "reintentar", "id"}`: el canal la deja pendiente y el servidor la
  vuelve a encolar), solo si el estado trae `atajo` (un servidor anterior no lo
  entiende y el botón no haría nada). El respaldo se reconoce por el nombre que
  arma `respaldo.py` (`RESPALDO`) y se ve en ámbar. Atajos con Alt (una tecla
  sola choca con el lector de pantalla, WCAG 2.1.4); el lector oye cada
  traducción terminada (`#anuncio`) y las fallas (`#alerta`), no la píldora, y
  las regiones vivas se escriben solo si cambian (`fijarTexto`). Movimiento: un momento por línea (el ▼ rebota al
  terminar la traducción); nada se anima sin fin salvo "traduciendo…" y la
  reconexión. Sin grano ni texto con degradado; `--apagado` da ≥ 4,5:1 en todos
  los fondos y la caja cerrada se atenúa por color, no por opacidad. Mientras
  traduce, la caja no se encoge (cambia de alto una vez). Si llega una línea
  mientras se lee más abajo, aparece "Ir a la línea nueva". El servidor del usuario sirve
  `traductor/web` desde el disco: la página nueva tiene que funcionar también
  con un servidor anterior.
- **Runtime de C++ (msvcp140.dll)**: `traductor/__init__.py` precarga la DLL del
  sistema antes de que se importe winrt, que trae una copia vieja (14.29) que
  hace caer a sentencepiece con un access violation. No importar winrt fuera
  del paquete `traductor` ni antes que él. Requiere el redistribuible de
  Visual C++ 14.40 o superior.
- **Coordenadas**: píxeles físicos relativos al monitor elegido. mss activa la
  conciencia de DPI, así que el escalado de Windows no las afecta.
- **Configuración**: cada sección de `config.toml` se corresponde con una
  dataclass `frozen` en `configuracion.py`, validada al cargar con mensajes
  claros. Las secciones nuevas se agregan en la fase que las usa. Las claves
  que se suman a una sección existente llevan un valor por defecto, para que
  un config.toml anterior siga cargando (`OVERLAY_POR_DEFECTO`). Las rutas
  relativas se resuelven desde la carpeta de `config.toml` (`_LectorSeccion.ruta`).
- **Errores del usuario** (config inválido, región fuera del monitor, idioma de
  OCR no instalado, modelo faltante) usan excepciones propias
  (`ErrorConfiguracion`, `ErrorCaptura`, `ErrorOCR`, `ErrorTraduccion`). Los
  scripts las muestran como un mensaje sin traceback.
- **Leer y guardar imágenes** con `leer_imagen` y `guardar_png`, no con
  `cv2.imread`/`cv2.imwrite`: estos fallan en silencio con rutas no ASCII en Windows.
- **Scripts**: agregan la raíz del proyecto a `sys.path` para importar
  `traductor` sin instalarlo. Los que el usuario abre (`iniciar_servidor.py`,
  `iniciar_panel.py`) informan con `avisar()` y corren con
  `ejecutar_con_avisos()` (`traductor/avisos.py`): el acceso directo usa
  `pythonw.exe`, sin consola (`sys.stderr` es None), y los errores se muestran
  en una ventana de aviso en lugar de perderse. `preparar_salidas()` también
  hace que una salida redirigida (Windows usa cp1252, sin "▼" ni "→")
  escriba "?" en lugar de lanzar `UnicodeEncodeError` (el panel se cerraba).
- **Pruebas**: cubren la lógica pura (configuración, preprocesado, cálculos,
  estabilización). El OCR se prueba con texto sintético y el OCR real de Windows
  (se omite si falta el idioma); la traducción, con el modelo real (se omite si
  no está instalado); Ollama, contra un servidor falso que imita su API (y
  con el real si está corriendo); el servidor, con `TestClient` y
  fuente/traductor falsos; el overlay, el panel, el menú y Acomodar, con
  ventanas Qt reales durante menos de un segundo (`tests/conftest.py` da la
  `QApplication` y ayudantes como `esperar_qt` y `capturar_centro`; las
  pruebas que buscan el overlay en la captura usan `fondo_distintivo`, porque
  el fondo real se confunde con cualquier ventana oscura que haya detrás).
  La captura de pantalla real se verifica con los scripts de diagnóstico.

## Notas

- Los juegos en **pantalla completa exclusiva** pueden capturarse en negro con
  captura estándar. Solución: usar modo ventana sin bordes.
- El servidor de modelos de Argos (`argos-net.com`) rechaza el User-Agent por
  defecto de urllib; el instalador usa `ArgosTranslate`.
- Calidad de Argos: correcta para frases simples, con errores en vocabulario
  menos común (p. ej. "wares" → "guerras").
- Modelo de Ollama: se eligió **gemma2:9b** comparándolo con qwen2.5:7b en una
  escena de 14 líneas (modismos, trato formal, errores de OCR, hablantes).
  gemma2: 0 errores graves, ~430 ms/línea, 6.3 GB de VRAM; a veces omite el
  "Nombre:" del hablante. qwen2.5: 4 errores graves (modismos literales,
  palabras inventadas, salida cortada con caracteres chinos), ~250 ms, 4.7 GB.
  Probar otro modelo es solo cambiar `[ollama].modelo` y hacer `ollama pull`.
- Para juegos pesados se pasó a **Hy-MT2-1.8B** (Q8_0), comparado con gemma2:9b y
  translategemma:4b en 20 líneas (RTX 4070, 12 GB): VRAM +2.3 GB (gemma2 +6.8,
  translategemma +3.8), 147 ms/línea (315 y 182), 2 errores graves (dejó en inglés
  "bIacksmith" y "nightshade") y 5 leves frente a 1 y 3 de gemma2;
  translategemma, 3 graves ("Press E" → "Mantenga presionada", "vial" → "jeringa").
  gemma2:9b sigue instalado para juegos livianos: se cambia desde el menú.
- Ollama se actualiza solo y reinicia su servidor; la primera carga tras
  instalar o actualizar tarda ~20 s (luego ~2.5 s). El respaldo lo cubre.
- Con Ollama apagado, cada reintento tarda ~2 s (Windows tarda en rechazar la
  conexión); por eso `reintento_s` evita probar en cada línea.

## Fases

1. ✅ Estructura, `CLAUDE.md`, `config.toml` y script de captura de prueba.
2. ✅ OCR (Windows OCR nativo vía winrt; plan B RapidOCR, aún no implementado)
   con preprocesado ajustable y script de diagnóstico.
3. ✅ Bucle de captura con detección de cambio y de texto estabilizado (el diálogo
   aparece letra por letra); no reprocesar líneas repetidas.
4. ✅ Interfaz `Traductor`, motor Argos Translate en→es y caché de traducciones.
5. ✅ FastAPI + WebSocket + página HTML/JS con original, traducción e historial.
6. ✅ Motor Ollama con contexto de líneas previas y respaldo automático a Argos.
7. ✅ (Opcional) Selector visual de región y overlay transparente con PySide6.

Después de las fases: ✅ menú de control (ícono ▼ de la bandeja) con las pestañas
Pantalla, Lectura y Traducción y el modo "Acomodar en pantalla"; todo se aplica
en vivo (`docs/superpowers/specs/2026-10-07-menu-control-design.md`).
✅ Modo manual con barrita flotante y atajo global, y ajustes abiertos al arrancar
(`docs/superpowers/specs/2026-10-08-modo-manual-barra-design.md`).
✅ Perfiles de configuración por juego, elegidos desde el menú y guardados solos
(`docs/superpowers/specs/2026-10-08-perfiles-design.md`).
✅ Pulido de la página y el menú tras una crítica de diseño: pestaña Juego, fallas
con salida, textos sin jerga, un solo momento de movimiento por línea y la
página lista para el celular.
