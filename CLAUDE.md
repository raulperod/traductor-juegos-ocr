# Traductor de diálogos de juegos

Captura una región fija de la pantalla donde un juego muestra diálogos en inglés,
extrae el texto con OCR, lo traduce al español y lo muestra en un overlay y en una
página web local, en tiempo real. Uso local en Windows, sin servicios de pago.

Captura → preprocesado → OCR → estabilizador → traducción → servidor web y overlay.
El módulo de cada paso explica lo suyo en su docstring. El protocolo del WebSocket
está en `traductor/canal.py`.

Lo que solo importa en una parte del proyecto está en `.claude/rules/` y se carga al
abrir esos archivos: `interfaz.md`, `traduccion.md`, `configuracion.md`, `pagina.md` y `ocr.md`.
Si cambias uno de esos archivos sin abrirlo antes (por ejemplo, con `sed`), lee primero su regla.

## Reglas del proyecto

- **Todo en español**: nombres de módulos, clases, funciones y variables,
  comentarios, docstrings, mensajes e interfaz. Solo quedan en inglés las
  palabras clave de Python, las APIs de bibliotecas y las claves que exigen
  terceros (p. ej. `left`/`top` de mss).
- Los textos que ve el usuario van en español de México ("presiona", "falla").
- **Antes de cada trabajo nuevo**: resumen del plan y esperar confirmación. Al
  terminar: indicar cómo probarlo a mano.
- **Cambios mínimos y enfocados.** No agregar módulos, secciones de `config.toml` ni
  dependencias que el trabajo de hoy no use.
- **Sin inyección en el proceso del juego**: solo captura de pantalla estándar. Los
  anti-trampas pueden sancionar al jugador por lo demás.
- **El servidor escucha solo en 127.0.0.1** por defecto, para que nadie más en la red
  lea los diálogos.
- **El registro nunca guarda el texto de los diálogos**: la gente lo comparte al
  reportar fallas.
- `config.toml`, `glosario.json` y `perfiles/` son del usuario y no están en git, así que no se pueden
  recuperar. No editarlos ni borrarlos: los valores de fábrica van en `config.ejemplo.toml`.

## Forma de trabajar

- Cada trabajo va en su rama. Unirla a `master`, hacer push, etiquetar o publicar un
  release solo cuando el usuario lo pida: el repositorio es público.
- Antes de cada commit, toda la suite: `.venv\Scripts\python.exe -m pytest` (~2 min).
  Abre ventanas reales, así que no conviene mover el mouse mientras corre. Para
  repartirla en procesos, las pruebas con ventanas (`acomodar`, `atajo`, `barra`,
  `cliente_websocket`, `menu_*`, `panel` y `ui_*`) van juntas en uno solo: en
  procesos distintos se taparían entre sí.
- GitHub corre la suite con cada push (`.github/workflows/pruebas.yml`). Las acciones van fijadas al
  hash de su commit; al subir una, cambiar también el comentario con la versión.
- Las pruebas con Ollama real se omiten si está apagado: decirlo al informar.
- Lo que se deja para después se anota en `docs/pendientes.md`.

## Entorno

Python 3.12 en `.venv` (3.14 es demasiado reciente para algunas dependencias). Instalar
todo: `py -3.12 scripts\instalar.py`. Los demás comandos están en el README. Los de
diagnóstico aceptan `--help`:

```powershell
python scripts\iniciar_servidor.py           # todo junto, en http://127.0.0.1:8765/
python scripts\iniciar_servidor.py --sin-panel
python scripts\probar_captura.py --listar-monitores
python scripts\diagnosticar_ocr.py --retraso 5
python scripts\ejecutar_bucle.py --traducir
python scripts\traducir_texto.py "Welcome, traveler!"
```

## Lo que no se ve en el código

- `scripts/instalar.py` corre con el Python del sistema y solo biblioteca estándar
  hasta que existe `.venv`.
- RapidOCR es opcional (`requirements-rapidocr.txt`): se instala con `--no-deps` porque pip pondría
  `opencv-python-headless` encima de `opencv-python`. Sus pruebas se omiten si no está.
- Argos se usa sin el paquete `argostranslate`, que arrastra torch.
- Servidor y panel escriben cada uno su `.log`: en Windows dos procesos no pueden
  reciclar el mismo archivo.
- Los diseños y planes de cada etapa están en `docs/superpowers/`.

## Convenciones

- Estilo: `snake_case` para módulos, funciones y variables; `PascalCase` para
  clases; `MAYUSCULAS` para constantes. Anotaciones de tipo en funciones públicas.
- **Imágenes**: arreglos numpy `uint8` BGR de forma `(alto, ancho, 3)`, el
  formato de OpenCV. Después del preprocesado pueden ser grises `(alto, ancho)`;
  el OCR acepta ambos.
- **OCR asíncrono**: `MotorOCR.reconocer()` es `async` (la API de Windows lo es
  y el servidor también). Desde código síncrono usar `asyncio.run`.
- **Límite de tamaño**: el OCR de Windows acepta como máximo 10 000 px por lado;
  región × escala no debe superarlo.
- **Detección de cambios**: usar la diferencia **máxima** por bloques, nunca la
  media de toda la región. Una letra nueva en 3840×520 mueve la media ~0.05
  pero el máximo >100; con la media el bucle emitía diálogos a medio escribir.
  Un falso positivo solo cuesta un OCR extra; un falso negativo emite texto
  incompleto.
- **Tiempo inyectable**: la lógica que depende del tiempo (`EstabilizadorTexto`,
  `BucleCaptura`) recibe el instante o un `reloj` para probarse sin esperas.
- **Versión**: `traductor.__version__` es la única fuente (sale en la primera línea
  del registro); al subirla se agrega su entrada en `CHANGELOG.md` (lo verifica una
  prueba) y una etiqueta `vX.Y.Z` en master.
- **Diálogo repetido**: solo se ignora si difiere en lo que el OCR suele confundir
  (`misma_lectura`). Ignorar todo lo parecido perdía "can" → "can't". Con un fondo
  en movimiento el texto nunca se queda quieto: a los 1.5 s se emite la lectura más
  repetida y, desde ahí, una racha de malas lecturas no cuenta como cambio.
- **Fin de diálogo**: cuando la región lleva `tiempo_estable_ms` sin texto, el
  estabilizador emite `FinDialogo` y el canal difunde `estado` con
  `dialogo_visible: false` (el overlay se vacía, la página atenúa). Tras un
  cierre, un diálogo igual al anterior se vuelve a emitir (nueva aparición).
- **Overlay y captura**: el overlay usa `SetWindowDisplayAffinity(...,
  WDA_EXCLUDEFROMCAPTURE)`; si falla, no se muestra con "sobre_region" porque
  el OCR leería la traducción. Lo mismo vale para toda ventana que pueda quedar
  sobre el juego (menú, barrita, marcos y barra de Acomodar). `tests/test_ui_qt.py` verifica que mss no lo ve.
- **Seguridad del WebSocket**: `origen_valido()` exige Origin == `http://{Host}`
  y, si se escucha solo en 127.0.0.1, que Host sea un nombre local (evita que
  otros sitios o un DNS rebinding lean los diálogos).
- **Runtime de C++ (msvcp140.dll)**: `traductor/__init__.py` precarga la DLL del
  sistema antes de que se importe winrt, que trae una copia vieja (14.29) que
  hace caer a sentencepiece con un access violation. No importar winrt fuera
  del paquete `traductor` ni antes que él. Requiere el redistribuible de
  Visual C++ 14.40 o superior.
- **Coordenadas**: píxeles físicos relativos al monitor elegido. mss activa la
  conciencia de DPI, así que el escalado de Windows no las afecta.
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
- Los juegos en **pantalla completa exclusiva** pueden capturarse en negro con
  captura estándar. Solución: usar modo ventana sin bordes.
