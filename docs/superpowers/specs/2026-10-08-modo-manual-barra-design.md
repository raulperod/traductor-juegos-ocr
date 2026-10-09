# Modo manual, barrita flotante, atajo y menú al arrancar

Fecha: 2026-10-08 · Estado: diseño aprobado por partes en la conversación, pendiente de revisión escrita.

## 1. Objetivo

- Al ejecutar el traductor, la **ventana de ajustes se abre** (hoy queda oculta en la bandeja).
- Una opción para generar la traducción en modo **automático o manual**, con un control **siempre en pantalla**.

### Lo que pidió el usuario (respuestas en la conversación)

- Motivo del modo manual: **aligerar el juego**. En manual no se captura la pantalla salvo cuando se pide.
- Cómo se pide en manual: **botón en pantalla y atajo de teclado**.
- Dónde va el control: **barrita flotante movible**, independiente del overlay, que recuerda su lugar.
- Enfoque técnico: **A**, pedido por el WebSocket existente y modo en `config.toml`.

### Criterios de éxito

1. Al iniciar el traductor (acceso directo, `iniciar_servidor.py` o `iniciar_panel.py`), la ventana de ajustes queda visible al frente.
2. En modo manual, sin pedidos, el servidor no captura ni ejecuta el OCR, y la sesión de mss está cerrada.
3. Con el juego en primer plano, pulsar el atajo traduce el diálogo visible en ~1 s (ráfaga ~0.5 s + OCR + traducción), sin que el juego pierda el foco.
4. La barrita está siempre a la vista, el OCR no la lee, hacer clic en ella no le quita el foco al juego y vuelve a aparecer donde se la dejó.
5. Cambiar Automático/Manual desde la barrita, el menú o el archivo se aplica en menos de ~1 s y queda guardado en `config.toml`.
6. En modo automático, la tecla del atajo llega al juego como siempre.

### Fuera de alcance

- Botón de traducir en la página web.
- Un atajo para cambiar de modo.
- Liberar la memoria de video de Ollama en modo manual (pendiente de la prueba de FPS del usuario).
- Una opción para no abrir el menú al arrancar.

## 2. Decisión de arquitectura

- **El modo vive en `config.toml`**, sección nueva `[control]`, como el resto de la configuración. El servidor y el panel lo vigilan y lo aplican en vivo, y sobrevive a un reinicio.
- **El pedido de traducción es una orden**, no configuración. Viaja del panel al servidor por el `/ws` que ya existe: `{"tipo": "traducir_ahora"}`.

Alternativas descartadas:

- **Endpoint HTTP (`POST /traducir`):** otra puerta que proteger contra páginas abiertas en el navegador, sin ventaja sobre el WebSocket, que ya verifica el origen.
- **Captura y OCR en el panel:** duplicaría el flujo y lo partiría entre dos procesos.

## 3. Configuración: `[control]`

```toml
[control]
# "automatico": captura cada intervalo_ms y traduce cada diálogo nuevo.
# "manual": no captura nada hasta que se pide (botón Traducir de la barrita o el atajo).
modo = "automatico"
# Tecla que pide la traducción en modo manual; mientras está en manual, el juego no la
# recibe. Ctrl, Alt, Shift y Win con F1-F24, una letra o un número: "F9", "Ctrl+Shift+T".
atajo = "F9"
# Barrita flotante con el modo y el botón Traducir.
barra = true
# Posición de la barrita: píxeles físicos, relativos al monitor de [captura].
barra_izquierda = 40
barra_arriba = 40
```

- `ConfigControl(modo, atajo, barra, barra_izquierda, barra_arriba)` en `configuracion.py`.
- **Si falta la sección**, se usan esos valores (`CONTROL_POR_DEFECTO`), así un `config.toml` anterior sigue cargando. Si falta una clave, se usa la suya.
- `modo` solo acepta `"automatico"` o `"manual"`.
- `atajo` se valida con `leer_atajo(texto) -> Atajo`, una función pura sin Qt:
  - Modificadores `Ctrl`, `Alt`, `Shift` y `Win`, sin importar mayúsculas, separados por `+`.
  - Una tecla: `F1`–`F24`, `A`–`Z` o `0`–`9`.
  - **Una letra o un número solos no se aceptan**, porque robarían esa tecla al escribir; necesitan al menos un modificador. Las F solas sí.
  - Un modificador repetido o una tecla desconocida es un error con mensaje claro.
  - `Atajo` tiene `modificadores` y `tecla`, y `str(atajo)` da la forma normal (`"Ctrl+Shift+T"`).
- **`guardar_valores` agrega una sección que falta** al final del archivo, con sus claves. Así la barrita y el menú pueden escribir `[control]` aunque el archivo no la tenga. Hoy lanza "Falta la sección".
- El `config.toml` del proyecto suma la sección con estos comentarios.

## 4. Servidor: modo manual

### Automático

Igual que hoy.

### Manual

- La captura continua se detiene y la sesión de mss se cierra. No hay capturas ni OCR.
- `_capturar` espera un pedido. Con cada pedido hace una **ráfaga**:
  1. Abre el capturador y arma un `BucleCaptura` **nuevo**, con estabilizador y detector sin memoria. Así el pedido siempre emite, aunque sea el mismo texto que el anterior (la caché de traducciones lo hace instantáneo).
  2. Ejecuta ciclos cada `intervalo_ms` hasta que el texto se mantiene igual `tiempo_estable_ms`:
     - si tiene al menos `min_caracteres`, se publica como diálogo nuevo (nunca como ampliación) y va a la cola de traducción;
     - si no hay texto, o solo ruido, se publica el fin del diálogo y el overlay se vacía. Pulsar el atajo con la caja del juego cerrada sirve para limpiarlo.
  3. **Tope de la ráfaga: 5 s** (`TOPE_RAFAGA_S`). Si el texto no se quedó quieto, se publica la última lectura si tiene al menos `min_caracteres`; si no, el fin del diálogo.
  4. Cierra el capturador y vuelve a esperar.
- Un pedido que llega durante una ráfaga **se descarta**: la ráfaga en curso ya lo responde. Nunca hay cola de pedidos.
- La ráfaga usa la configuración vigente de `[captura]`, `[preprocesado]`, `[bucle]` y `[ocr]`.
- **Error en una ráfaga** (región fuera del monitor, OCR): se publica en el `estado` (`error`) y el servidor sigue esperando pedidos. El siguiente pedido lo vuelve a intentar; no hay "captura detenida".

### Cambio de modo en vivo

- `[control]` se suma a las secciones que la vigilancia aplica.
- **A manual:** la captura continua termina (el iterador de eventos se cierra y con él mss) y se pasa a esperar pedidos.
- **A automático:** se descarta cualquier espera y arranca la captura continua.
- El estabilizador de la captura automática empieza sin memoria tras volver de manual; el diálogo en pantalla puede volver a emitirse una vez.

### Protocolo

- **Cliente → servidor (nuevo):** `{"tipo": "traducir_ahora"}`.
  - Solo pueden enviarlo las conexiones aceptadas por `origen_valido` (el panel y la página).
  - El texto que no es JSON, o que trae otro `tipo`, se ignora.
  - En modo automático se ignora.
  - `_esperar_desconexion` pasa a leer y despachar estos mensajes.
- **`estado` suma dos campos:**
  - `modo`: `"automatico"` o `"manual"`.
  - `leyendo`: `true` mientras dura una ráfaga.
  - En manual, en reposo, `capturando` es `false`.
- Se documenta en el docstring de `canal.py`.

## 5. Panel: la barrita

`traductor/ui/barra.py`, clase `VentanaBarra(QWidget)`.

- **Ventana:** sin bordes, siempre encima, sin entrada en la barra de tareas (`Tool`). Estilo oscuro y ámbar, como el overlay.
- **Contenido, de izquierda a derecha:**
  - `⋮⋮` para arrastrarla;
  - `▼`, que abre los ajustes;
  - selector **Auto | Manual**;
  - botón **Traducir**: deshabilitado en automático o sin conexión con el servidor; muestra "Leyendo…" mientras `leyendo` es `true`.
- **No toma el foco:** `WS_EX_NOACTIVATE`, `WindowDoesNotAcceptFocus` y `WA_ShowWithoutActivating`. Hacer clic no le quita el teclado al juego.
- **Excluida de la captura** con `SetWindowDisplayAffinity(..., WDA_EXCLUDEFROMCAPTURE)`, como el overlay y el menú. Si Windows no lo permite, se muestra igual y la ayuda lo dice: es pequeña y se puede dejar fuera de la región.
- **Posición:**
  - Se lee de `[control].barra_izquierda`/`barra_arriba`, en píxeles físicos relativos al monitor de `[captura]`, y se convierte a lógicos como el overlay.
  - Si quedaría fuera del monitor, se acomoda adentro (`ubicar_barra`, lógica pura en `modelo_overlay.py`).
  - Al soltarla después de arrastrar, guarda su posición con el escritor del menú.
- **Señales:**
  - `pedido_traduccion`;
  - `modo_elegido(str)`, que el panel escribe enseguida (`escribir_ya`, sin los 500 ms);
  - `ajustes_pedidos`;
  - `movida(int, int)`, en píxeles físicos.
- **Métodos:**
  - `mostrar_estado(modo, conectado, leyendo)`;
  - `ubicar(rectangulo_logico)`;
  - `avisar(texto | None)`, que pone la ayuda; por ejemplo, el atajo ocupado.
- **Lo que hace el panel:**
  - La crea si `[control].barra` es `true` y la actualiza al cambiar la configuración: modo, posición y visibilidad.
  - Le pasa el estado del servidor (`modo`, `leyendo`) y la conexión.
  - Mientras dura Acomodar o Elegir sobre captura, la oculta, como al overlay.

### Del panel al servidor

- `ClienteWebSocket.enviar(mensaje: dict)` deja el mensaje en una cola protegida para hilos.
- El hilo del cliente lo manda entre dos lecturas, cuyo tiempo de espera baja de 0.5 s a 0.1 s para que el pedido salga sin demora.
- Sin conexión, el mensaje se descarta: el botón ya está deshabilitado.

## 6. Panel: el atajo global

`traductor/ui/atajo.py`, clase `AtajoGlobal(QObject)` con un `QAbstractNativeEventFilter`.

- `registrar(atajo: Atajo) -> str | None`:
  - Llama a `RegisterHotKey(None, id, modificadores | MOD_NOREPEAT, vk)` en el hilo de Qt.
  - Devuelve `None` si se pudo, o el motivo: "El atajo F9 ya lo usa otro programa" (`ERROR_HOTKEY_ALREADY_REGISTERED`) u otro mensaje claro.
- `quitar()`: `UnregisterHotKey`.
- **Señal `pulsado`:** `WM_HOTKEY` llega como mensaje del hilo y lo ve el filtro nativo (`windows_generic_MSG`).
- Teclas virtuales: F1–F24 → `0x70`–`0x87`; letras y números → su código ASCII en mayúscula. Modificadores: Alt=1, Ctrl=2, Shift=4, Win=8.
- **Solo está registrado en modo manual.** En automático se quita, para que la tecla llegue al juego.
- Cambiar el atajo o el modo lo vuelve a registrar en vivo.
- **Si el registro falla:** el motivo va a la barra de estado del menú (`mostrar_error_local`) y a la ayuda de la barrita. El botón sigue funcionando.
- `pulsado` → `ClienteWebSocket.enviar({"tipo": "traducir_ahora"})`, igual que el botón.
- Al cerrar el panel se quita el registro.

## 7. Menú

### Abrir al arrancar

- `ejecutar_panel` llama a `panel.abrir_ajustes()` después de crear el panel: la ventana queda al frente, sin minimizar, y fija "lo de al abrir" para "Restaurar al abrir".
- Cerrarla con la X la oculta, como hoy. Se vuelve a abrir con el ▼ de la bandeja o el `▼` de la barrita.

### Pestaña Lectura: grupo "Modo", arriba de todo

- **Automático / Manual:** sincronizado con la barrita y el archivo, en los dos sentidos.
- **Atajo:** un `QKeySequenceEdit` de una sola combinación: se hace clic y se pulsa.
  - El texto de Qt (`PortableText`, con `Meta` → `Win`) se valida con `leer_atajo`.
  - Si no es válido, el motivo va a la barra de estado y no se escribe.
- **Mostrar barrita:** casilla para `[control].barra`.
- Los ajustes del bucle que ya existen siguen valiendo en manual: controlan la ráfaga.

## 8. Página web

- En `app.js`, el texto del estado, sin error y con `modo == "manual"`:
  - "Leyendo…" si `leyendo`;
  - si no, "Modo manual · en espera", en lugar de "Captura detenida".
- No hay botón en la página.

## 9. Errores

| Situación | Qué pasa |
|---|---|
| `[control]` inválido (modo o atajo) | Es un error de configuración como cualquier otro: `config_error` y sigue la configuración anterior. |
| Atajo ocupado por otro programa | Aviso en la barra del menú y en la ayuda de la barrita; el botón funciona. |
| Pedido sin conexión con el servidor | El botón está deshabilitado; el atajo no hace nada. |
| Falla una ráfaga | `error` en el `estado`; el siguiente pedido vuelve a intentarlo. |
| La barrita no se puede excluir de la captura | Se muestra igual y la ayuda lo dice. |

## 10. Pruebas

- **Configuración:**
  - `[control]` con y sin la sección;
  - modos válidos e inválidos;
  - `leer_atajo` con casos válidos (`F9`, `ctrl+shift+t` → `Ctrl+Shift+T`, `Win+F12`) e inválidos (`T` solo, `Ctrl+`, `Ctrl+Ctrl+T`, `F25`, `Ctrl+Ñ`);
  - `guardar_valores` agrega una sección que falta.
- **Servidor** (`TestClient`, fuente y OCR falsos):
  - en manual no se captura sin pedido;
  - un pedido emite el diálogo;
  - el mismo texto pedido dos veces se emite dos veces;
  - un pedido durante una ráfaga se descarta;
  - sin texto, se publica el fin del diálogo;
  - el tope de 5 s publica la última lectura (con reloj inyectable);
  - en automático, el pedido se ignora;
  - pasar a manual cierra el capturador y volver a automático retoma la captura;
  - un mensaje inválido se ignora;
  - `estado` trae `modo` y `leyendo`.
- **Barrita** (ventanas Qt reales, menos de un segundo):
  - habilitación del botón según modo, conexión y `leyendo`;
  - el clic emite el pedido;
  - el selector emite el modo;
  - una posición fuera del monitor se acomoda;
  - mss no ve la barrita (con `fondo_distintivo`).
- **Atajo:**
  - se registra en manual y se quita en automático;
  - un `WM_HOTKEY` enviado al propio hilo con `PostThreadMessageW` emite `pulsado`, sin pulsar teclas de verdad;
  - un atajo ya registrado por la misma prueba devuelve el motivo.
- **Panel:**
  - `ejecutar_panel` abre los ajustes;
  - el pedido de la barrita llega a `enviar`;
  - los cambios de `[control]` actualizan la barrita y el atajo.
- **Página:** el texto del estado en manual (lógica en `app.js`, verificada a mano).

## 11. Etapas

En la rama `modo-manual`, con prueba primero en cada paso:

1. `[control]`, `leer_atajo` y `guardar_valores` con sección nueva; `config.toml`.
2. Modo manual en el servidor (ráfaga, protocolo, cambio en vivo, `estado`) y texto del estado en la página.
3. `ClienteWebSocket.enviar` y la barrita, con su lugar en el panel.
4. El atajo global.
5. El grupo "Modo" de la pestaña Lectura, el menú al arrancar y `CLAUDE.md`.

Al final, una revisión de toda la rama antes de proponer la fusión.
