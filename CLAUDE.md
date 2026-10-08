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
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
python scripts\instalar_modelo_argos.py      # modelo en→es (87.5 MB) en modelos/

python scripts\iniciar_servidor.py           # todo junto: abre http://127.0.0.1:8765/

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
| `config.toml` | Configuración del usuario. Una sección por componente. |
| `traductor/configuracion.py` | Lee `config.toml` y lo convierte en dataclasses inmutables validadas. |
| `traductor/captura.py` | `CapturadorRegion`: captura la región con mss y devuelve un arreglo BGR. |
| `traductor/preprocesado.py` | `preprocesar()`: escala → grises → contraste → binarización → inversión, según `[preprocesado]`. |
| `traductor/ocr.py` | `OCRWindows` (Windows.Media.Ocr vía winrt): verifica el idioma al crearse y devuelve `ResultadoOCR` con las líneas. `MotorOCR` es la interfaz para otros motores. |
| `traductor/cambios.py` | `DetectorCambios`: diferencia máxima entre bloques de la captura y la imagen del último OCR. |
| `traductor/estabilizador.py` | `EstabilizadorTexto` (lógica pura): emite un `Dialogo` cuando el texto deja de cambiar, sin repetir el último. |
| `traductor/bucle.py` | `BucleCaptura`: une captura → cambio → preprocesado → OCR → estabilizador; `ejecutar()` es un generador async con un `ResultadoCiclo` por vuelta. |
| `traductor/imagen.py` | Utilidades de imagen compartidas (`leer_imagen`, `guardar_png`). |
| `traductor/traduccion/base.py` | Interfaz `Traductor` (`async traducir(texto, contexto)`) y `ErrorTraduccion`. |
| `traductor/traduccion/argos.py` | `TraductorArgos`: modelo de Argos con CTranslate2 + SentencePiece (sin el paquete `argostranslate`, que arrastra torch). Divide en oraciones y traduce en lote. Instalación y verificación del modelo. |
| `traductor/traduccion/cache.py` | `TraductorConCache`: envuelve cualquier `Traductor`; caché SQLite con clave (motor, texto). |
| `traductor/traduccion/__init__.py` | `crear_traductor(config)`: motor de `[traduccion]` + caché si está activada. |
| `traductor/canal.py` | `CanalDialogos` (lógica pura): historial con ids, ampliaciones, traducciones pendientes y una cola de mensajes por cliente. Documenta el protocolo JSON. |
| `traductor/servidor.py` | `crear_app()`: FastAPI con `/` (página) y `/ws`; al arrancar lanza la tarea de captura y la de traducción (en orden, de a una). `fuente_de_captura()` conecta el bucle real. |
| `traductor/web/` | Página sin frameworks: `index.html`, `estilos.css`, `app.js` (WebSocket con reconexión). |
| `scripts/` | Scripts de prueba y diagnóstico, ejecutables directamente. |
| `tests/` | Pruebas con pytest. |
| `capturas/`, `modelos/`, `cache/` | Salida de scripts, modelos descargados y caché de traducciones (ignorados por git). |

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
  SQLite se usa desde el hilo del bucle de eventos.
- **Servidor**: la captura y la traducción son tareas separadas unidas por una
  cola de ids; la captura nunca espera a la traducción. Un fallo en cualquiera
  de las dos se informa en el canal (estado o entrada con `error`) y el
  servidor sigue en pie. Los registros de uvicorn se silencian (`warning`); los
  scripts muestran sus propios mensajes en español.
- **Seguridad del WebSocket**: `origen_valido()` exige Origin == `http://{Host}`
  y, si se escucha solo en 127.0.0.1, que Host sea un nombre local (evita que
  otros sitios o un DNS rebinding lean los diálogos).
- **Página**: todo texto se inserta con `textContent` (el OCR puede leer `<`);
  solo fuentes incluidas en Windows (Sitka, Bahnschrift, Cascadia), sin
  peticiones externas; preferencias en `localStorage` con try/catch.
- **Runtime de C++ (msvcp140.dll)**: `traductor/__init__.py` precarga la DLL del
  sistema antes de que se importe winrt, que trae una copia vieja (14.29) que
  hace caer a sentencepiece con un access violation. No importar winrt fuera
  del paquete `traductor` ni antes que él. Requiere el redistribuible de
  Visual C++ 14.40 o superior.
- **Coordenadas**: píxeles físicos relativos al monitor elegido. mss activa la
  conciencia de DPI, así que el escalado de Windows no las afecta.
- **Configuración**: cada sección de `config.toml` se corresponde con una
  dataclass `frozen` en `configuracion.py`, validada al cargar con mensajes
  claros. Las secciones nuevas se agregan en la fase que las usa. Las rutas
  relativas se resuelven desde la carpeta de `config.toml` (`_LectorSeccion.ruta`).
- **Errores del usuario** (config inválido, región fuera del monitor, idioma de
  OCR no instalado, modelo faltante) usan excepciones propias
  (`ErrorConfiguracion`, `ErrorCaptura`, `ErrorOCR`, `ErrorTraduccion`). Los
  scripts las muestran como un mensaje sin traceback.
- **Leer y guardar imágenes** con `leer_imagen` y `guardar_png`, no con
  `cv2.imread`/`cv2.imwrite`: estos fallan en silencio con rutas no ASCII en Windows.
- **Scripts**: agregan la raíz del proyecto a `sys.path` para importar
  `traductor` sin instalarlo.
- **Pruebas**: cubren la lógica pura (configuración, preprocesado, cálculos,
  estabilización). El OCR se prueba con texto sintético y el OCR real de Windows
  (se omite si falta el idioma); la traducción, con el modelo real (se omite si
  no está instalado); el servidor, con `TestClient` y fuente/traductor falsos.
  La captura de pantalla real se verifica con los scripts de diagnóstico.

## Notas

- Los juegos en **pantalla completa exclusiva** pueden capturarse en negro con
  captura estándar. Solución: usar modo ventana sin bordes.
- El servidor de modelos de Argos (`argos-net.com`) rechaza el User-Agent por
  defecto de urllib; el instalador usa `ArgosTranslate`.
- Calidad de Argos: correcta para frases simples, con errores en vocabulario
  menos común (p. ej. "wares" → "guerras"). Ollama (fase 6) apunta a mejorarla.

## Fases

1. ✅ Estructura, `CLAUDE.md`, `config.toml` y script de captura de prueba.
2. ✅ OCR (Windows OCR nativo vía winrt; plan B RapidOCR, aún no implementado)
   con preprocesado ajustable y script de diagnóstico.
3. ✅ Bucle de captura con detección de cambio y de texto estabilizado (el diálogo
   aparece letra por letra); no reprocesar líneas repetidas.
4. ✅ Interfaz `Traductor`, motor Argos Translate en→es y caché de traducciones.
5. ✅ FastAPI + WebSocket + página HTML/JS con original, traducción e historial.
6. Motor Ollama con contexto de líneas previas y respaldo automático a Argos.
7. (Opcional) Selector visual de región y overlay transparente con PySide6.
