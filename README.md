# traductor-juegos-ocr

[![Pruebas](https://github.com/raulperod/traductor-juegos-ocr/actions/workflows/pruebas.yml/badge.svg?branch=master)](https://github.com/raulperod/traductor-juegos-ocr/actions/workflows/pruebas.yml)

Traduce al español, en tiempo real, los diálogos en inglés de cualquier juego de PC.
Lee una parte fija de la pantalla con el OCR de Windows, traduce el texto con un modelo
local y te muestra la traducción encima del juego o en una página web, que también puedes
abrir en el celular.

Todo corre en tu computadora: no usa servicios de pago ni manda nada a internet, y no
se mete en el proceso del juego (solo captura la pantalla).

## Cómo funciona

```
captura de pantalla → preprocesado → OCR de Windows → espera a que el texto se quede quieto
→ traducción (Ollama o Argos) → overlay sobre el juego y página web local
```

- **Espera al texto completo.** Muchos juegos escriben el diálogo letra por letra. El
  traductor espera a que deje de cambiar y no vuelve a traducir una línea repetida.
- **Dos motores de traducción.** [Ollama](https://ollama.com) con un modelo local (mejor
  calidad, usa la tarjeta de video) y [Argos Translate](https://www.argosopentech.com)
  como respaldo (liviano, solo procesador). Si Ollama falla o tarda, traduce Argos.
- **Contexto.** A Ollama se le mandan los diálogos anteriores, así el trato y los nombres
  se mantienen de una línea a otra.
- **Caché.** Una línea que ya se tradujo no se vuelve a traducir, aunque cierres el programa.
- **Glosario por juego.** Decides cómo se traducen los nombres y términos ("Whiterun" →
  "Carrera Blanca") en Ajustes > Traducción. Cada perfil tiene el suyo. Solo con Ollama.
- **Correcciones.** En la página, *Corregir* guarda tu propia traducción de una línea y
  *Traducir otra vez* pide otra versión. Las correcciones están en el mismo archivo que la
  caché (`cache/traducciones.sqlite`): si lo borras, también se pierden.

## Lo que puedes hacer

- Ver la traducción **sobre el juego** (una capa transparente que no recibe clics y que el
  OCR no lee) o en la **página web** `http://127.0.0.1:8765/`, con el original y el historial.
- Marcar con el mouse la parte de la pantalla donde sale el diálogo y acomodar todo
  arrastrándolo sobre el juego.
- Elegir entre el modo **automático** (lee la pantalla todo el tiempo) y el **manual**
  (solo traduce cuando presionas un atajo, como F9, y así el juego corre más ligero).
- Marcar dónde sale el **nombre de quien habla** y dónde las **opciones de respuesta** (Ajustes >
  Pantalla), para verlos junto a la traducción.
- Usar **RapidOCR** si el texto sale sobre un fondo difícil y no se lee bien. Descarga unos
  55 MB con `.venv\Scripts\python.exe scripts\instalar_rapidocr.py`; luego se elige en Ajustes >
  Lectura. Gasta más procesador.
- Traducir **otra zona** con F10: marcas con el mouse una carta, una misión o la descripción
  de un objeto y la traducción sale al lado.
- Guardar el **historial de diálogos** de cada juego (apagado de fábrica): se busca, se exporta
  y se borra en la página web, y nunca sale de tu PC.
- Guardar **perfiles por juego**: cada uno recuerda su región, su preprocesado y su modelo.
  Puedes asociarlo a la ventana del juego para que se cargue solo.
- Cambiar cualquier ajuste desde el ícono ▼ de la bandeja. Todo se aplica en vivo, sin
  reiniciar.

## Requisitos

- **Windows 10 versión 2004 o posterior, u 11.**
- **Python 3.12** (3.14 es demasiado nuevo para algunas dependencias).
- **El idioma inglés con OCR instalado en Windows.** Si falta, el programa te dice cómo
  agregarlo (Configuración → Hora e idioma → Idioma).
- **Visual C++ Redistributable 14.40 o posterior** (casi siempre ya está instalado).
- **Opcional: [Ollama](https://ollama.com)** y una tarjeta de video para la mejor calidad.
  Sin Ollama, traduce Argos.

**Sobre la tarjeta de video:**

- **NVIDIA:** es lo que se probó. Revisa en la [tabla de modelos](#modelos) cuánta memoria
  de video ocupa cada uno, porque el juego necesita la suya.
- **AMD:** Ollama también funciona con las Radeon recientes, pero no está medido.
- **Sin tarjeta de video:** usa el motor `"argos"` (pestaña Traducción). Ollama en el
  procesador es demasiado lento para traducir mientras juegas.

## Instalación

Si vas a traducir con Ollama (recomendado si tienes tarjeta de video), instálalo y ábrelo
primero:

```powershell
winget install Ollama.Ollama
```

Después, en PowerShell y desde la carpeta del proyecto:

```powershell
py -3.12 scripts\instalar.py
```

El instalador crea el entorno de Python, instala las dependencias, baja el modelo de Argos
(87.5 MB), revisa que Windows tenga el OCR en inglés y, si Ollama está abierto, ofrece
instalar el modelo de traducción (hy-mt2:1.8b, 1.9 GB) y un acceso directo. Lo puedes volver
a correr cuando quieras: lo que ya está hecho se salta. Con `--si` contesta que sí a todo.

<details>
<summary>Instalación paso a paso, sin el instalador</summary>

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python scripts\instalar_modelo_argos.py      # modelo inglés→español de Argos (87.5 MB)
python scripts\instalar_hy_mt.py            # modelo de Ollama por defecto, hy-mt2:1.8b (1.9 GB)
python scripts\crear_acceso_directo.py       # acceso directo sin consola en el escritorio
```

</details>

Los modelos Hy-MT se instalan con este script y no con `ollama pull`, porque la plantilla
que trae su archivo no sirve y el script les pone la correcta. Para el de más calidad:
`python scripts\instalar_hy_mt.py --modelo hy-mt3:7b` (4.9 GB).

## Uso

Abre el traductor con el acceso directo «Traductor de diálogos» o con:

```powershell
.venv\Scripts\python.exe scripts\iniciar_servidor.py
```

Al arrancar se abren los ajustes. Los pasos para empezar:

1. Pon el juego en **ventana sin bordes**. En pantalla completa exclusiva la captura
   puede salir en negro.
2. En la pestaña **Pantalla**, elige "Elegir sobre captura" y marca con el mouse la caja
   donde aparecen los diálogos. La región que trae de fábrica es solo un punto de partida:
   la franja de abajo de una pantalla de 1920x1080.
3. En la pestaña **Lectura** revisa la vista previa del OCR. Si lee mal, deja un diálogo completo
   en pantalla y presiona **Calibrar lectura**: prueba varios ajustes y te propone el mejor.
4. Juega. La traducción aparece sobre el juego y en `http://127.0.0.1:8765/`.

Para cerrar el traductor usa **Salir** en el ícono ▼ de la bandeja.

## Configuración

Todo se guarda en `config.toml`, con un comentario en cada valor. Puedes editarlo a mano
o desde el menú, y el traductor lo vuelve a leer mientras corre. Los perfiles por juego se
guardan en `perfiles/`.

`config.toml` se crea solo la primera vez, copiando `config.ejemplo.toml`. Git lo ignora,
así que puedes actualizar el proyecto con `git pull` sin perder tus ajustes. Para volver
a los valores de fábrica, borra `config.toml` y abre el traductor.

El servidor solo acepta conexiones de esta computadora (`127.0.0.1`). Para ver la página
en el celular, cambia `[servidor].host` a `"0.0.0.0"`. Así cualquier equipo de tu red
podrá ver los diálogos y el historial guardado, y también borrarlo. Si el Firewall de Windows
pregunta por Python, permítelo solo en redes privadas.

## Modelos

Medidos en una RTX 4070 (12 GB) con 20 líneas de diálogo de prueba (modismos, errores de
OCR, nombres, interfaz):

| Modelo | Memoria de video | Por línea | Para qué |
|---|---|---|---|
| `hy-mt2:1.8b` (por defecto) | ~2.3 GB | 150–300 ms | Juegos pesados: deja casi toda la tarjeta al juego. |
| `hy-mt3:7b` | ~5.7 GB | ~290 ms | La mejor opción si el juego deja unos 6 GB libres. |
| `gemma2:9b` | ~6.8 GB | ~430 ms | Juegos livianos: menos errores con modismos. |
| `qwen3.5:9b` | ~6.7 GB | ~300 ms | Alternativa a gemma2, algo más precisa que hy-mt2. |
| `translategemma:12b` | ~8.2 GB | ~450 ms | La de menos errores, si el juego deja la memoria libre. |
| Argos | (procesador) | rápido | Respaldo automático. Falla con vocabulario poco común. |

Para probar otro modelo de Ollama basta con descargarlo (`ollama pull <modelo>`) y elegirlo
en la pestaña **Traducción** del menú.

## Limitaciones

- **Solo Windows.** Usa el OCR y la captura de pantalla de Windows.
- **Pantalla completa exclusiva:** la captura puede salir en negro. Pon el juego en ventana
  sin bordes.
- **Fuentes muy decoradas o texto sobre fondos con mucho movimiento** se leen peor. Se
  mejora con **Calibrar lectura**, en la pestaña Lectura, o moviendo ahí los ajustes a mano.
- **Solo de inglés a español.**

## Si algo falla

El traductor guarda lo que pasa en `registro\servidor.log` y `registro\panel.log`, dentro
de la carpeta del proyecto: cuándo arrancó, con qué motor y modelo, y cada error con su
detalle. No guarda el texto de los diálogos, así que puedes compartirlos sin problema.

Para reportar una falla, abre un *issue* en GitHub con la plantilla «Reportar una falla» y
adjunta esos dos archivos.

## Desarrollo

```powershell
pip install -r requirements-dev.txt
pytest
```

`CLAUDE.md` y `.claude/rules/` guardan las convenciones y decisiones del proyecto (los lee
[Claude Code](https://claude.com/claude-code), con el que se desarrolló, pero sirven igual a
cualquier persona), y `docs/superpowers/` guarda los diseños y planes de cada etapa.
`scripts/` tiene herramientas de diagnóstico (captura, OCR y traducción por separado).
El código, los comentarios y la interfaz están en español.

## Versiones

Los cambios de cada versión están en [CHANGELOG.md](CHANGELOG.md).

## Licencia

[MIT](LICENSE). Los modelos (Hy-MT2, Gemma, Qwen, Argos) no vienen incluidos: cada uno se
descarga aparte y tiene su propia licencia.
