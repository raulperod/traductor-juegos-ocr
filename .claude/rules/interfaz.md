---
paths:
  - "traductor/ui/**"
  - "traductor/servidor.py"
  - "traductor/en_vivo.py"
  - "tests/test_ui*.py"
  - "tests/test_panel*.py"
  - "tests/test_menu*.py"
  - "tests/test_barra*.py"
  - "tests/test_atajo*.py"
  - "tests/test_acomodar*.py"
  - "tests/conftest.py"
---

# Interfaz de escritorio (panel, menú, overlay, barrita)

- **Modo manual** (`[control].modo`, para aligerar el juego): el servidor no
  captura ni hace OCR. Con cada pedido `{"tipo": "traducir_ahora"}` por `/ws`
  (botón Traducir de la barrita o el atajo, desde el panel) hace una ráfaga
  (`leer_una_vez`): un `BucleCaptura` nuevo, **sin memoria**, así el mismo texto
  pedido dos veces se vuelve a emitir; termina cuando el texto se queda quieto
  `tiempo_estable_ms`, o a los `TOPE_RAFAGA_S` (5 s) con la última lectura. Sin
  texto publica el fin del diálogo (el overlay se vacía). Un pedido durante una
  ráfaga o en automático se descarta (`ControlCaptura.pedir`), nunca se encola.
  Cambiar el modo cancela la tarea de captura en marcha (`asyncio.wait`, como
  `_cerrar_tareas`). El atajo de traducir (`RegisterHotKey`) se registra **solo en manual**:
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
  llama "Ctrl+Shift+%" a Ctrl+Shift+5 en un teclado español. Esc en ese
  campo sale sin grabar nada. El estado lleva el `atajo` que el panel tiene registrado de verdad
  (`{"tipo": "atajo_registrado"}`, en cada conexión y cada cambio), para que la página no diga
  "Presiona F9…" si otro programa lo ocupa o no hay panel; al cerrarse esa conexión pasa a null.
- **Traducir otra zona** (`zona.py`, `ui/zona.py`, `[control].atajo_zona`): atajo aparte, en los dos
  modos (vacío = apagado). Todo ocurre en el panel, sin pasar por el servidor: no toca el
  historial ni el contexto de los diálogos, pero sí usa glosario, caché y correcciones. La zona
  puede tener otro tamaño de letra que la caja de diálogo, así que se prueban las mismas
  combinaciones que en Calibrar. La ventana toma el foco (Esc) y al cerrarse se lo devuelve al
  juego. Los atajos se aplican soltando antes el de zona, para poder intercambiar sus teclas.
- **Overlay de las opciones**: otra ventana, junto a la del diálogo (`ubicar_opciones`) y sin tapar
  las del juego. Se muestra y se oculta siempre con `_ver_overlay`, y solo si se pudo excluir de
  la captura.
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
  lee la lista de monitores una vez, y de nuevo si falta el pedido o si Qt avisa que cambió
  (`_releer_monitores`).
  Una sección nueva que el menú edite va también en
  `SECCIONES_EDITABLES`, o "Deshacer cambios" no la toca. "Deshacer cambios" compara con el archivo leído en ese momento, no con
  una copia (la vigilancia llega hasta 0.5 s tarde). "Lo de al abrir" lo fija
  `VentanaAjustes.abrir()` (el ícono ▼) solo si la ventana estaba cerrada:
  minimizarla o que el panel la oculte un momento (Acomodar, Elegir sobre
  captura) no cuenta. Los errores que ve solo el panel (config.toml inválido
  con el servidor apagado, Acomodar que no puede abrir) van a la barra con
  `mostrar_error_local`. Cambiar de monitor calcula la región entera y escribe
  los cinco valores juntos; un máximo de spinbox nunca baja del mínimo (Qt
  bajaría también el mínimo y daría negativos). Los spinboxes usan
  `setKeyboardTracking(False)` para no guardar valores a medio teclear, y Esc devuelve el número
  que había (la segunda vez cierra la ventana).
- **Vista previa del OCR** (pestaña Lectura): corre en un `QThread`; se
  comprobó que el OCR de WinRT y mss funcionan fuera del hilo principal. Un
  pedido a la vez: los que llegan mientras el OCR trabaja se juntan en uno
  (nunca una cola de pedidos viejos). Solo con la pestaña a la vista; cada
  lectura abre su propia sesión de mss, y los errores vuelven en el resultado
  (sin resultado la pestaña esperaría para siempre). El panel le pasa la región
  con `usar_captura` y la detiene en `cerrar()` (destruir un `QThread` en
  marcha cierra el proceso). El texto del OCR va en un `QPlainTextEdit`
  (siempre texto plano).
- **Calibrar lectura** (`calibracion.py`, `menu/calibrar.py`): corre en el mismo hilo que la
  vista previa. Sin saber qué dice el texto, gana el ajuste cuyas lecturas más se parecen a las
  de todos los demás, en 4 capturas. Medido con 24 escenas y 10 frases distintas de la
  calibrada: nunca empeoró y con un paisaje detrás subió de 0.00–0.58 a 0.89–0.97 de parecido
  con el texto real. Entre casi iguales gana la escala más cercana a 1: una al límite
  lee este diálogo y falla en el siguiente. Nada se escribe hasta aceptar; cambiar la región o
  un ajuste retira la propuesta. `detener()` la cancela: puede tardar varios segundos.
- **Pestaña Traducción**: consultar a Ollama y la prueba rápida corren en
  hilos de Python (daemon), no en un `QThread`: pueden tardar hasta
  `tiempo_espera_s` y un `QThread` habría que esperarlo al cerrar el panel. Los
  resultados vuelven con señales de objetos propios (`ConsultaOllama`,
  `TrabajadorPrueba`), que siguen vivos aunque la pestaña se cierre. La prueba
  usa un traductor nuevo con la configuración de la pestaña (con los cambios
  aún sin escribir) y `cache = false`, así el tiempo es real; si tradujo el
  respaldo, el detalle dice por qué. Las consultas pedidas mientras otra está
  en curso se juntan en una.
- **Bucles anidados de Qt**: desde el panel ya hay un bucle en marcha; nunca
  llamar a `app.exec()` desde una acción (vuelve enseguida). Usar un
  `QEventLoop` local, como `seleccionar_region()`.
- **Modo Acomodar**: con el overlay "sobre la región" hay un solo marco (dos
  superpuestos no se podrían agarrar por separado); con encima/debajo, el
  marco del overlay sigue a la región hasta que se lo mueve, y moverlo lo
  guarda como `posicion = "personalizada"`. Nada se escribe hasta Guardar.
- **Qt y DPI**: crear `QApplication` **antes** de usar mss (Qt fija la
  conciencia de DPI del proceso). La región está en píxeles físicos; Qt usa
  lógicos (físicos / `devicePixelRatio`; p. ej., 4K al 300 %). El selector
  calcula sobre la captura misma, así que no depende del escalado.
  `tamano_letra` del overlay está en píxeles lógicos (como cualquier texto).
