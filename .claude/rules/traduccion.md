---
paths:
  - "traductor/traduccion/**"
  - "scripts/instalar_hy_mt.py"
  - "scripts/instalar_modelo_argos.py"
  - "scripts/traducir_texto.py"
  - "tests/test_traduccion*.py"
---

# Traducción (Ollama, Hy-MT, Argos)

- **Traducción asíncrona**: `Traductor.traducir()` es `async`; el trabajo de CPU
  va en `asyncio.to_thread` para no bloquear el bucle ni el servidor. La caché
  SQLite se usa desde un hilo a la vez (`check_same_thread=False`: al recargar
  se crea en otro hilo).
- **Clave de la caché**: `clave_cache(texto, hablante)` del motor o, si no tiene, su `nombre`. La de
  Ollama agrega los términos del glosario que lleva la línea (cambiar uno retraduce solo
  esas líneas) y la variante si no es `VARIANTE_DE_FABRICA`: lo guardado antes de distinguirla vale
  como de esa. Si cambia la variante de la plantilla, no cambiar la constante sin migrar.
- **Glosario** (`glosario.py`): un JSON por perfil (`ConfigPerfil.ruta_glosario`, que no está
  en config.toml), que `Glosario` relee cuando cambia. Solo van al modelo los términos que
  aparecen en la línea; uno con mayúscula es un nombre ("Ash" no es "ash"). A Hy-MT
  van dos veces, como turnos anteriores y con el formato oficial de Tencent: medido con varios
  términos por línea, hy-mt2 usó 72 de 74 (67 solo con turnos). Argos no lo usa.
- **Quien habla**: entra en el pedido y en la clave de la caché. En primera persona decide el
  género. Medido con 5 líneas de mujeres: qwen3.5:9b pasó de 1 a 5 con una instrucción aparte. A
  Hy-MT va como en un guion ("Triss: …"), y `quitar_hablante` lo quita de la respuesta: hy-mt2
  pasó de 0 a 4, y hy-mt3:7b, de 0 a 6 de 6. Las opciones no lo llevan: las dice el jugador.
- **Correcciones del usuario** (`correcciones.py`): tabla aparte en el archivo de la caché.
  Las consulta el servidor antes del traductor, así ganan con cualquier motor y sin caché.
- **Traducir otra vez**: `traducir_de_nuevo()` es opcional en un motor (`base.py`). Medido:
  hy-mt2 repite siempre con su `top_p` de 0.6 y qwen3.5 inventa palabras con temperatura 1 o
  más; por eso 0.7 con `top_p` 0.95 y hasta 3 intentos. Una línea muy corta puede no variar.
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
- El servidor de modelos de Argos (`argos-net.com`) rechaza el User-Agent por
  defecto de urllib; el instalador usa `ArgosTranslate`.
- Calidad de Argos: correcta para frases simples, con errores en vocabulario
  menos común (p. ej. "wares" → "guerras").
- **Modelos medidos** en 20 líneas con contexto (RTX 4070 de 12 GB, temperatura 0,
  diciembre de 2026). El defecto es hy-mt2:1.8b porque deja la memoria de video al juego.
  Con ~6 GB libres conviene hy-mt3:7b.

  | Modelo | VRAM | ms por línea | Errores graves |
  |---|---|---|---|
  | hy-mt2:1.8b | 2.3 a 2.6 GB | 166 a 316 | 2 |
  | hy-mt3:1.8b | 2.3 GB | 313 | 2 |
  | hy-mt3:7b | 5.7 GB | 290 | 1 |
  | qwen3.5:9b | 6.1 a 6.7 GB | 334 a 341 | 1 |
  | translategemma:12b | 8.2 GB | 489 | 0 |

  En octubre, con las mismas 20 líneas, gemma2:9b tuvo 1 error grave (+6.8 GB, 315 ms) y
  translategemma:4b, 3. qwen2.5:7b se descartó en otra escena de 14 líneas, con 4 graves.
- Ollama se actualiza solo y reinicia su servidor; la primera carga tras
  instalar o actualizar tarda ~20 s (luego ~2.5 s). El respaldo lo cubre.
- Con Ollama apagado, cada reintento tarda ~2 s (Windows tarda en rechazar la
  conexión); por eso `reintento_s` evita probar en cada línea.
