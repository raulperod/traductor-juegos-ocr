# Modo manual, barrita y atajo: plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Traducción en modo automático o manual, con una barrita flotante y un atajo global para pedirla, y la ventana de ajustes abierta al arrancar.

**Architecture:**
- El modo vive en `config.toml`, sección `[control]`, y se aplica en vivo como el resto.
- El pedido viaja del panel al servidor por el `/ws` existente: `{"tipo": "traducir_ahora"}`.
- En manual el servidor no captura. Con cada pedido hace una ráfaga corta (`CapturaEnVivo.leer_una_vez`) y vuelve a reposo.
- El panel suma la barrita (`VentanaBarra`) y el atajo (`AtajoGlobal`, con `RegisterHotKey`).

**Tech Stack:** Python 3.12, PySide6 6.11, FastAPI/anyio, websockets 17 (cliente sync), ctypes (user32), pytest.

**Spec:** `docs/superpowers/specs/2026-10-08-modo-manual-barra-design.md`

## Global Constraints

- Todo en español: identificadores, comentarios, docstrings, mensajes e interfaz (ver `CLAUDE.md`).
- Sin inyección en el juego: solo captura estándar y `RegisterHotKey`.
- El servidor sigue escuchando solo en 127.0.0.1. Los mensajes del cliente se aceptan solo en conexiones que pasaron `origen_valido`.
- Un `config.toml` sin `[control]` sigue cargando (valores por defecto `CONTROL_POR_DEFECTO`).
- Toda ventana que puede quedar sobre el juego se excluye de la captura (`WDA_EXCLUDEFROMCAPTURE`).
- Las tareas propias se cierran con `asyncio.wait` (`_cerrar_tareas`), nunca con `gather`.
- Las pruebas con atajos usan combinaciones improbables (`Ctrl+Alt+Shift+F24`, `Ctrl+Alt+Shift+F23`), nunca `F9`. Las ventanas Qt viven menos de un segundo.
- Sin dependencias nuevas.
- Pruebas: `.venv\Scripts\python.exe -m pytest` (suite completa al cerrar cada tarea).
- Rama `modo-manual`. Los commits terminan con `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. No se fusiona a `master` sin el OK del usuario.

## Review Focus

1. **Falla una ráfaga** (región fuera del monitor, OCR que rechaza la imagen): el error se ve en el `estado`, `leyendo` vuelve a `false` y el siguiente pedido lo intenta otra vez y retira el error. Prueba: Tarea 2, `test_error_en_una_rafaga_se_informa_y_el_siguiente_pedido_lo_retira`.
2. **Un pedido hecho en automático** no queda guardado: pasar después a manual no dispara una ráfaga sola. Prueba: Tarea 2, `test_en_automatico_el_pedido_se_ignora_y_no_queda_guardado`.
3. **Cambios rápidos de modo** (auto→manual→auto→manual→auto) dejan exactamente una captura continua en marcha. Prueba: Tarea 2, `test_cambios_rapidos_de_modo_dejan_una_sola_captura`.
4. **Texto que no es JSON o mensajes de otro tipo** no cortan la conexión ni el servidor. Prueba: Tarea 2, `test_mensajes_invalidos_no_cortan_la_conexion`.
5. **La barrita durante Acomodar y Elegir sobre captura:** se oculta y vuelve al terminar. No debe tapar los marcos ni salir en la captura congelada. Pruebas: Tarea 3, `test_acomodar_oculta_la_barra_y_la_restaura` y `test_el_selector_oculta_la_barra_y_la_restaura`.

---

### Tarea 1: `[control]`, `leer_atajo` y sección nueva en `guardar_valores`

**Files:**
- Modify: `traductor/configuracion.py`
- Modify: `config.toml` (sección `[control]` al final, con los comentarios de la spec §3)
- Test: `tests/test_configuracion.py`

**Interfaces:**
- Produces (en `traductor/configuracion.py`):
  - `MODOS_CONTROL = ("automatico", "manual")`
  - `MODIFICADORES_ATAJO = ("Ctrl", "Alt", "Shift", "Win")`, también el orden normal.
  - `LIMITES_CONTROL = {"barra_izquierda": (0, 20_000), "barra_arriba": (0, 20_000)}`
  - `CONTROL_POR_DEFECTO = {"modo": "automatico", "atajo": "F9", "barra": True, "barra_izquierda": 40, "barra_arriba": 40}`
  - `@dataclass(frozen=True) class Atajo: modificadores: tuple[str, ...]; tecla: str`, con `__str__` → `"Ctrl+Shift+T"`.
  - `def leer_atajo(texto: str) -> Atajo`, que lanza `ErrorConfiguracion("Atajo no válido {texto!r}: {motivo}")`.
  - `@dataclass(frozen=True) class ConfigControl: modo: str; atajo: str; barra: bool; barra_izquierda: int; barra_arriba: int`. `atajo` queda normalizado con `str(leer_atajo(...))`.
  - `Configuracion.control: ConfigControl`, último campo.
  - `guardar_valores` agrega al final del archivo una sección conocida que falta.

- [ ] **Paso 1: escribir las pruebas que fallan** en `tests/test_configuracion.py`

```python
CONTROL_MANUAL = '\n[control]\nmodo = "manual"\natajo = "shift+ctrl+t"\nbarra = false\nbarra_izquierda = 100\nbarra_arriba = 200\n'

def test_control_por_defecto_si_falta_la_seccion(tmp_path):
    assert cargar_configuracion_desde_texto(CONFIG_VALIDA, tmp_path).control == ConfigControl("automatico", "F9", True, 40, 40)

def test_control_lee_y_normaliza_los_valores(tmp_path):
    config = cargar_configuracion_desde_texto(CONFIG_VALIDA + CONTROL_MANUAL, tmp_path)
    assert config.control == ConfigControl("manual", "Ctrl+Shift+T", False, 100, 200)

def test_control_con_claves_faltantes_usa_las_de_por_defecto(tmp_path):
    config = cargar_configuracion_desde_texto(CONFIG_VALIDA + '\n[control]\nmodo = "manual"\n', tmp_path)
    assert config.control == ConfigControl("manual", "F9", True, 40, 40)

@pytest.mark.parametrize("linea, mensaje", [
    ('modo = "a veces"', r"\[control\]\.modo"),
    ('atajo = "T"', r"\[control\]\.atajo.*Atajo no válido"),
    ("barra_izquierda = -1", r"\[control\]\.barra_izquierda"),
    ('barra = "si"', r"\[control\]\.barra"),
])
def test_control_invalido(tmp_path, linea, mensaje):
    with pytest.raises(ErrorConfiguracion, match=mensaje):
        cargar_configuracion_desde_texto(CONFIG_VALIDA + f"\n[control]\n{linea}\n", tmp_path)

@pytest.mark.parametrize("texto, normal", [
    ("F9", "F9"), ("ctrl+shift+t", "Ctrl+Shift+T"), ("shift+alt+5", "Alt+Shift+5"),
    ("Win+F12", "Win+F12"), (" F24 ", "F24"), ("Ctrl + F1", "Ctrl+F1"), ("meta+f2", "Win+F2"),
])
def test_leer_atajo_valido(texto, normal):
    assert str(leer_atajo(texto)) == normal

@pytest.mark.parametrize("texto", [
    "", "T", "5", "Ctrl+", "Ctrl+Shift", "Ctrl+Ctrl+T", "F25", "F0", "Ctrl+Ñ", "Hyper+T", "Ctrl+T+U", "Ctrl+F9+Alt",
])
def test_leer_atajo_invalido(texto):
    with pytest.raises(ErrorConfiguracion, match="Atajo no válido"):
        leer_atajo(texto)

def test_atajo_separa_modificadores_y_tecla():
    assert leer_atajo("alt+ctrl+f9") == Atajo(("Ctrl", "Alt"), "F9")

def test_guardar_valores_agrega_una_seccion_que_falta(tmp_path):
    ruta = escribir_config(tmp_path, CONFIG_VALIDA)
    guardar_valores(ruta, {"control": {"modo": "manual", "barra_arriba": 300}})
    texto = ruta.read_text(encoding="utf-8")
    assert texto == CONFIG_VALIDA + '\n[control]\nmodo = "manual"\nbarra_arriba = 300\n'
    assert cargar_configuracion(ruta).control.modo == "manual"

def test_guardar_valores_agrega_la_seccion_con_finales_crlf(tmp_path):
    ruta = tmp_path / "config.toml"
    ruta.write_bytes(CONFIG_VALIDA.replace("\n", "\r\n").encode("utf-8"))
    guardar_valores(ruta, {"control": {"modo": "manual"}})
    assert ruta.read_bytes().endswith(b'false\r\n\r\n[control]\r\nmodo = "manual"\r\n')
```

`Meta` se acepta como sinónimo de `Win`, porque Qt lo llama así (Tarea 5). La prueba existente `test_guardar_valores_seccion_inexistente_es_error` (sección `[nada]`) debe seguir pasando: una sección que **no** es campo de `Configuracion` sigue siendo un error.

- [ ] **Paso 2: correr y ver que fallan**

Run: `.venv\Scripts\python.exe -m pytest tests/test_configuracion.py -q`
Expected: error de importación de `ConfigControl`/`leer_atajo`/`Atajo`.

- [ ] **Paso 3: implementar en `traductor/configuracion.py`**

- **`leer_atajo`:**
  - Separa por `+`, quita espacios y compara sin distinguir mayúsculas.
  - Modificadores válidos: `ctrl`, `alt`, `shift`, `win`, y `meta` (= `Win`). Se devuelven en el orden de `MODIFICADORES_ATAJO`.
  - La última parte es la tecla: `F1`–`F24`, `A`–`Z` (ASCII) o `0`–`9`. Las letras van en mayúscula.
  - Motivos, en este orden:
    - vacío → "está vacío";
    - parte vacía o que no es ni modificador ni tecla → "parte desconocida: {parte!r} (usa F1-F24, A-Z o 0-9 con Ctrl, Alt, Shift o Win)";
    - modificador repetido → "{Mod} está repetido";
    - sin tecla, o con una tecla que no va al final → "debe terminar en una tecla: F1-F24, A-Z o 0-9";
    - letra o número sin modificador → "una letra o un número solos necesitan Ctrl, Alt, Shift o Win".
- **`_LectorSeccion.opcion` y `.texto`:** aceptan `por_defecto` como `entero`/`booleano`.
- **`_leer_control(valores)`:**
  - Usa `datos.get("control", {})`, no `_obtener_seccion`, y los valores de `CONTROL_POR_DEFECTO`.
  - El error de `leer_atajo` se envuelve como `[control].atajo {mensaje}`, con el mismo formato que `_LectorSeccion._error`.
- **`_escribir_en_seccion`:**
  - Si la cabecera no está y `seccion` es un campo de `Configuracion` (`dataclasses.fields`), agrega al final:
    - asegura el salto de línea final;
    - una línea en blanco;
    - `[seccion]` y las claves, con el `fin_de_linea` del archivo.
  - Si la sección no se conoce: `ErrorConfiguracion(f"Sección desconocida [{seccion}] en {ruta}")`.
- **`config.toml`:** suma la sección `[control]` de la spec §3 al final.

- [ ] **Paso 4: correr y ver que pasan, con la suite completa**

Run: `.venv\Scripts\python.exe -m pytest -q`
Expected: todo pasa; solo se saltan las 2 pruebas de Ollama real si está apagado.

- [ ] **Paso 5: commit**

```bash
git add traductor/configuracion.py config.toml tests/test_configuracion.py
git commit -m "Configuración [control]: modo, atajo y barrita; guardar_valores agrega secciones que faltan"
```

---

### Tarea 2: modo manual en el servidor y estado en la página

**Files:**
- Modify: `traductor/en_vivo.py`: `TOPE_RAFAGA_S`, `CapturaEnVivo(tope_rafaga_s=...)` y `leer_una_vez`.
- Modify: `traductor/servidor.py`: `ControlCaptura`, `FuenteReconfigurable.leer_una_vez`, `_capturar` con `_capturar_continuo`/`_atender_pedidos`, `_recibir_mensajes` en lugar de `_esperar_desconexion`, y `[control]` en `_aplicar_configuracion`.
- Modify: `traductor/canal.py`: `TIPO_TRADUCIR_AHORA`, `modo`/`leyendo` en el estado inicial y el docstring del protocolo.
- Modify: `traductor/web/app.js`: `pintarEstado` y el estado inicial.
- Test: `tests/test_en_vivo.py`, `tests/test_servidor.py`, `tests/test_canal.py`. A los dos diccionarios esperados de `test_actualizar_estado_combina_y_difunde` y `test_visibilidad_del_dialogo` se les suma `"modo": "automatico", "leyendo": False`.

**Interfaces:**
- Consumes: `Configuracion.control.modo`, y `guardar_valores` con `[control]` aunque falte (Tarea 1).
- Produces:
  - `traductor/canal.py`: `TIPO_TRADUCIR_AHORA = "traducir_ahora"`; el estado lleva `"modo"` (`"automatico"`/`"manual"`) y `"leyendo"` (bool).
  - `traductor/en_vivo.py`: `TOPE_RAFAGA_S = 5.0`; `CapturaEnVivo(config, crear_capturador=..., crear_motor_ocr=..., tope_rafaga_s: float = TOPE_RAFAGA_S)`; `async def leer_una_vez(self) -> Dialogo | None`.
  - `traductor/servidor.py`: `@dataclass class ControlCaptura` con `modo: str`, `leyendo: bool = False`, `cambio: asyncio.Event`, `pedido: asyncio.Event`; `cambiar_modo(modo: str) -> None` (si es otro, lo guarda y activa `cambio`); `pedir() -> bool` (solo en manual y sin ráfaga en curso: activa `pedido` y devuelve True).

- [ ] **Paso 1: pruebas de la ráfaga** en `tests/test_en_vivo.py`

Fakes nuevos:
- `MotorVacio`: siempre `ResultadoOCR(lineas=())`.
- `MotorCambiante`: cuenta `llamadas` y devuelve `(f"Line number {llamadas}",)`.
- `CapturadorCambiante(region)`, subclase de `CapturadorFalso`: cada `capturar()` devuelve un gris 10 más claro, así el detector de cambios pide OCR en cada ciclo.

```python
def test_leer_una_vez_devuelve_el_dialogo_y_cierra_el_capturador(config):
    capturadores, motores = FabricaCapturadores(), FabricaMotores()
    dialogo = correr(CapturaEnVivo(config, capturadores, motores).leer_una_vez())
    assert dialogo.texto == "Hello there" and dialogo.amplia_anterior is False
    assert motores.idiomas == ["en-US"]
    assert len(capturadores.creados) == 1 and capturadores.creados[0].cerrado

def test_leer_una_vez_repite_el_mismo_texto(config):
    captura = CapturaEnVivo(config, FabricaCapturadores(), FabricaMotores())
    assert correr(captura.leer_una_vez()).texto == "Hello there"
    assert correr(captura.leer_una_vez()).texto == "Hello there"  # sin memoria entre pedidos

def test_leer_una_vez_sin_texto_devuelve_none_sin_esperar_al_tope(config):
    captura = CapturaEnVivo(config, FabricaCapturadores(), lambda idioma: MotorVacio())
    inicio = time.monotonic()
    assert correr(captura.leer_una_vez()) is None
    assert time.monotonic() - inicio < 1.0

def test_leer_una_vez_con_texto_que_no_se_aquieta_entrega_la_ultima_lectura(config):
    motor = MotorCambiante()
    captura = CapturaEnVivo(config, CapturadorCambiante, lambda idioma: motor, tope_rafaga_s=0.3)
    dialogo = correr(captura.leer_una_vez())
    assert dialogo.texto == f"Line number {motor.llamadas}"

def test_leer_una_vez_usa_la_configuracion_aplicada(config):
    capturadores = FabricaCapturadores()
    captura = CapturaEnVivo(config, capturadores, FabricaMotores())
    nueva = con_cambios(config, captura={"izquierda": 50})
    captura.aplicar(nueva)
    correr(captura.leer_una_vez())
    assert capturadores.creados[0].region == nueva.captura

def test_leer_una_vez_propaga_el_error_de_la_region(config):
    with pytest.raises(ErrorCaptura):
        correr(CapturaEnVivo(config, FabricaCapturadores(fallar_desde=1), FabricaMotores()).leer_una_vez())
```

- [ ] **Paso 2: correr y ver que fallan**

Run: `.venv\Scripts\python.exe -m pytest tests/test_en_vivo.py -q`
Expected: `AttributeError: 'CapturaEnVivo' object has no attribute 'leer_una_vez'`, y `TypeError` por `tope_rafaga_s`.

- [ ] **Paso 3: implementar `leer_una_vez` en `traductor/en_vivo.py`**

No toca `self._capturador` ni `self._bucle`, que son de la captura continua; así `aplicar()` durante una ráfaga solo guarda la configuración. El algoritmo:

```python
config = self._config
motor = self._crear_motor_ocr(config.ocr.idioma)
capturador = self._crear_capturador(config.captura)
try:
    bucle = BucleCaptura(capturador, motor, config.preprocesado, config.bucle)  # estabilizador sin memoria
    estable_s, minimo = config.bucle.tiempo_estable_ms / 1000, config.bucle.min_caracteres
    inicio = time.monotonic()
    texto, desde = None, inicio
    async with aclosing(bucle.ejecutar()) as ciclos:
        async for resultado in ciclos:
            if resultado.dialogo is not None:
                return resultado.dialogo
            ahora = time.monotonic()
            if resultado.texto != texto:
                texto, desde = resultado.texto, ahora
            elif ahora - desde >= estable_s and contar_alfanumericos(texto) < minimo:
                return None  # quieto y sin texto (o solo ruido)
            if ahora - inicio >= self._tope_rafaga_s:
                if contar_alfanumericos(texto) >= minimo:
                    return Dialogo(texto, (texto,), amplia_anterior=False, instante=ahora)
                return None
finally:
    capturador.cerrar()
```

- [ ] **Paso 4: correr `tests/test_en_vivo.py`.** Expected: PASS.

- [ ] **Paso 5: pruebas del servidor** en `tests/test_servidor.py`

Fake nuevo `FuenteManual(FuenteControlada)`:
- `__init__(self, resultados=(), retener=False)`.
- `leer_una_vez()` cuenta `lecturas` y, si `retener`, espera a `liberar: threading.Event` con `await asyncio.sleep(0.01)`. Después entrega el siguiente de `resultados`: un `Dialogo`, `None` o una excepción, que se lanza; si se acaban, `None`.
- Envuelve el generador de eventos para contar `inicios` y `cierres` (en un `finally`).

Ayudantes nuevos:
- `ruta_manual(tmp_path)`: escribe `CONFIG_VALIDA + '\n[control]\nmodo = "manual"\n'`.
- `PEDIDO = {"tipo": "traducir_ahora"}`.

Todas usan `iniciar_con_recarga`, porque el modo inicial sale de `recarga.config`.

```python
def test_en_manual_no_se_captura_sin_pedido(tmp_path):
    fuente = FuenteManual()
    canal, cliente = iniciar_con_recarga(ruta_manual(tmp_path), fuente)
    with cliente:
        esperar(lambda: canal.estado["config_aplicada"] is not None)
        time.sleep(0.3)
        assert (fuente.inicios, fuente.lecturas) == (0, 0)
        assert canal.estado["modo"] == "manual" and canal.estado["capturando"] is False

def test_un_pedido_emite_el_dialogo_y_el_mismo_texto_se_vuelve_a_emitir(tmp_path):
    fuente = FuenteManual([dialogo("Hello"), dialogo("Hello")])
    canal, cliente = iniciar_con_recarga(ruta_manual(tmp_path), fuente)
    with cliente, cliente.websocket_connect("/ws") as ws:
        ws.send_json(PEDIDO)
        esperar(lambda: traduccion_de(canal, "Hello") == "viejo:Hello")
        ws.send_json(PEDIDO)
        esperar(lambda: len(canal.entradas) == 2)
        esperar(lambda: canal.estado["leyendo"] is False)

def test_un_pedido_durante_una_rafaga_se_descarta(tmp_path):
    fuente = FuenteManual([dialogo("Hello")], retener=True)
    canal, cliente = iniciar_con_recarga(ruta_manual(tmp_path), fuente)
    with cliente, cliente.websocket_connect("/ws") as ws:
        ws.send_json(PEDIDO)
        esperar(lambda: canal.estado["leyendo"] is True)
        ws.send_json(PEDIDO); ws.send_json(PEDIDO)
        time.sleep(0.2)  # que el servidor los reciba durante la ráfaga
        fuente.liberar.set()
        esperar(lambda: canal.estado["leyendo"] is False)
        time.sleep(0.2)
        assert fuente.lecturas == 1

def test_sin_texto_se_publica_el_fin_del_dialogo(tmp_path):
    fuente = FuenteManual([dialogo("Hello"), None])
    # pedido → traducción de "Hello" y dialogo_visible True; pedido → dialogo_visible False; una sola entrada

def test_error_en_una_rafaga_se_informa_y_el_siguiente_pedido_lo_retira(tmp_path):
    fuente = FuenteManual([ErrorCaptura("La región se sale del monitor"), dialogo("Hello")])
    # pedido → esperar(estado["error"] == "No se pudo leer la región: La región se sale del monitor")
    #          y estado["leyendo"] is False, estado["modo"] == "manual"
    # pedido → esperar(traduccion_de(canal, "Hello") is not None); estado["error"] is None

def test_en_automatico_el_pedido_se_ignora_y_no_queda_guardado(ruta):
    fuente = FuenteManual([dialogo("Hello")])
    canal, cliente = iniciar_con_recarga(ruta, fuente)  # CONFIG_VALIDA: automático
    with cliente, cliente.websocket_connect("/ws") as ws:
        esperar(lambda: fuente.inicios == 1)
        ws.send_json(PEDIDO)
        time.sleep(0.2)
        guardar_valores(ruta, {"control": {"modo": "manual"}})
        esperar(lambda: canal.estado["modo"] == "manual")
        time.sleep(0.3)
        assert fuente.lecturas == 0

def test_cambiar_de_modo_en_vivo_detiene_y_retoma_la_captura(ruta):
    # automático: esperar(inicios == 1 and capturando)
    # → manual: esperar(cierres == 1 and modo == "manual" and not capturando)
    # → automático: esperar(inicios == 2 and capturando)

def test_cambios_rapidos_de_modo_dejan_una_sola_captura(ruta):
    # escribe manual, automatico, manual, automatico con 0.05 s entre cada uno;
    # esperar(modo == "automatico" and capturando); time.sleep(0.6); assert inicios - cierres == 1

def test_mensajes_invalidos_no_cortan_la_conexion(tmp_path):
    fuente = FuenteManual([dialogo("Hello")])
    canal, cliente = iniciar_con_recarga(ruta_manual(tmp_path), fuente)
    with cliente, cliente.websocket_connect("/ws") as ws:
        ws.send_text("no es json"); ws.send_json({"tipo": "otro"}); ws.send_json([1, 2])
        ws.send_json(PEDIDO)
        esperar(lambda: traduccion_de(canal, "Hello") is not None)
```

- [ ] **Paso 6: correr y ver que fallan**

Run: `.venv\Scripts\python.exe -m pytest tests/test_servidor.py tests/test_canal.py -q`
Expected: las pruebas nuevas fallan (`KeyError: 'modo'`, o capturas que arrancan en manual). Las de `test_canal.py` fallan por las claves nuevas del diccionario esperado.

- [ ] **Paso 7: implementar en el servidor y el canal**

- **`crear_app`** crea `control = ControlCaptura(recarga.config.control.modo if recarga else "automatico")`, se lo pasa a `_capturar`, `_vigilar`/`_aplicar_configuracion` y `_recibir_mensajes`, y en `ciclo_de_vida` publica `modo=control.modo`.
- **`_capturar`** alterna los dos modos. Cada uno corre en una tarea que se cancela cuando cambia el modo:

```python
while True:
    control.cambio.clear()
    canal.actualizar_estado(modo=control.modo)
    trabajo = (_capturar_continuo(captura, canal, pendientes, reinicio) if control.modo == "automatico"
               else _atender_pedidos(captura, canal, pendientes, control))
    tarea = asyncio.create_task(trabajo)
    cambio = asyncio.create_task(control.cambio.wait())
    try:
        await asyncio.wait({tarea, cambio}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        await _cerrar_tareas(tarea, cambio)
    if not control.cambio.is_set():
        return  # la fuente terminó (fuentes finitas de las pruebas)
```

- **`_capturar_continuo`** es el cuerpo actual de `_capturar`, sin cambios: el bucle con `aclosing`, la espera de `reinicio` tras un error y el `return` cuando la fuente termina.
- **`_atender_pedidos`:**
  1. Al empezar: `control.pedido.clear()` (un pedido de antes no cuenta) y `actualizar_estado(capturando=False, error=None, leyendo=False)`.
  2. En bucle: espera `pedido`, lo limpia y pone `control.leyendo = True` y `leyendo=True` en el estado.
  3. `await captura.leer_una_vez()`:
     - si sale un `Dialogo`, `publicar_dialogo(texto)` y su id a `pendientes`;
     - si sale `None`, `publicar_fin_dialogo()`;
     - si es un error: `registro.exception` y `error=f"No se pudo leer la región: {error}"`;
     - si salió bien, `error=None`.
  4. En `finally`: `control.leyendo = False` y `leyendo=False`.
- **`_recibir_mensajes(websocket, control)`:**
  - Reemplaza a `_esperar_desconexion` en la conexión.
  - Lee con `receive_text()`; si `json.loads` falla (`ValueError`), sigue.
  - Si es un `dict` con `tipo == TIPO_TRADUCIR_AHORA`, llama a `control.pedir()`. Lo demás se ignora.
- **`_aplicar_configuracion`:** después de `recarga.config = nueva`, `if "control" in cambios: control.cambiar_modo(nueva.control.modo)`.
- **`canal.py`:**
  - el estado inicial suma `"modo": "automatico", "leyendo": False`;
  - el docstring documenta los dos campos y el mensaje del cliente `{"tipo": "traducir_ahora"}`, que se ignora en automático o durante una ráfaga;
  - se actualizan los dos diccionarios esperados de `tests/test_canal.py`.
- **Docstring de `servidor.py`:** la captura tiene dos modos (continuo y por pedidos).

- [ ] **Paso 8: página.** En `traductor/web/app.js`:
- `estado.servidor` inicial suma `modo: "automatico", leyendo: false`.
- En `pintarEstado`, después de `else if (capturando)`, agregar:
  - `else if (modo === "manual")`: con `leyendo`, `clase = "conectado"` y `"Leyendo…"`; si no, `clase = "pausa"` y `"Modo manual · en espera"`.
- El `else` final ("Captura detenida") queda igual.

- [ ] **Paso 9: correr la suite completa**

Run: `.venv\Scripts\python.exe -m pytest -q`
Expected: todo pasa. Si alguna prueba con `TestClient` falla de vez en cuando, revisar que toda espera de tareas propias use `asyncio.wait`.

- [ ] **Paso 10: verificación a mano de la página**
  1. Copia de `config.toml` en el scratchpad con `[control] modo = "manual"` y una región que entre en el monitor.
  2. `.venv\Scripts\python.exe scripts\iniciar_servidor.py --sin-panel --config <copia>`.
  3. Abrir `http://127.0.0.1:8765/` en el navegador integrado. El estado debe decir "Modo manual · en espera".
  4. Desde la consola del navegador, enviar el pedido por un WebSocket nuevo: debe aparecer "Leyendo…" y luego el diálogo o el estado vacío.
  5. Detener el servidor.

- [ ] **Paso 11: commit**

```bash
git add traductor/en_vivo.py traductor/servidor.py traductor/canal.py traductor/web/app.js tests/test_en_vivo.py tests/test_servidor.py tests/test_canal.py
git commit -m "Servidor: modo manual con ráfagas a pedido por el WebSocket"
```

---

### Tarea 3: `ClienteWebSocket.enviar` y la barrita

**Files:**
- Modify: `traductor/ui/overlay.py`: `ClienteWebSocket.enviar`, y la espera de `recv` baja de 0.5 a 0.1 s.
- Modify: `traductor/ui/modelo_overlay.py`: `ubicar_barra`.
- Create: `traductor/ui/barra.py`
- Modify: `traductor/ui/panel.py`
- Test: `tests/test_cliente_websocket.py` (nuevo), `tests/test_barra.py` (nuevo), `tests/test_modelo_overlay.py`, `tests/test_panel.py`

**Interfaces:**
- Consumes:
  - `ConfigControl` (Tarea 1);
  - `TIPO_TRADUCIR_AHORA` y las claves `modo`/`leyendo` del estado (Tarea 2).
- Produces:
  - `ClienteWebSocket.enviar(mensaje: dict) -> None`: se envía si hay conexión; si no, se descarta.
  - `ubicar_barra(izquierda: int, arriba: int, ancho: int, alto: int, ancho_monitor: int, alto_monitor: int) -> tuple[int, int]`: píxeles físicos, recortados para que la barra entre entera; `(0, 0)` si no entra.
  - `traductor/ui/barra.py`:
    - `class VentanaBarra(QWidget)` con señales `pedido_traduccion = Signal()`, `modo_elegido = Signal(str)`, `ajustes_pedidos = Signal()` y `movida = Signal(int, int)` (píxeles físicos relativos al monitor);
    - atributos `boton_ajustes`, `boton_auto`, `boton_manual`, `boton_traducir` y `excluida: bool`;
    - métodos `mostrar_estado(modo: str, conectado: bool, leyendo: bool) -> None`, `ubicar(punto: QPoint, origen: QPoint, escala: float) -> None` (`punto` y `origen` lógicos; `origen` es la esquina de la pantalla del monitor) y `avisar(texto: str | None) -> None`;
    - constantes `TEXTO_TRADUCIR = "Traducir"`, `TEXTO_LEYENDO = "Leyendo…"` y `AYUDA_TRADUCIR = "Pide la traducción del diálogo en pantalla (modo manual)"`.
  - `AppPanel`:
    - atributo `barra: VentanaBarra`;
    - `pedir_traduccion() -> None`: con cliente, `enviar({"tipo": TIPO_TRADUCIR_AHORA})`;
    - `elegir_modo(modo: str) -> None`: `escritor.cambiar("control", "modo", modo)`, después `escribir_ya()` y `aplicar_configuracion` con el modo nuevo.

- [ ] **Paso 1: pruebas que fallan**

`tests/test_cliente_websocket.py`, con un servidor `websockets.sync.server.serve(atender, "127.0.0.1", 0)` en un hilo daemon (`serve_forever`), que pone en una cola cada texto recibido:

```python
def test_enviar_llega_al_servidor_y_lo_de_antes_de_conectar_se_descarta(app):
    # cliente = ClienteWebSocket(f"ws://127.0.0.1:{puerto}/ws")
    # cliente.enviar({"tipo": "antes"}); cliente.start(); esperar_qt(conectado)
    # cliente.enviar({"tipo": "traducir_ahora"})
    # assert recibidos.get(timeout=2) == {"tipo": "traducir_ahora"}; assert recibidos.empty()
    # finally: cliente.detener(); servidor.shutdown()
```

`tests/test_modelo_overlay.py`:

```python
@pytest.mark.parametrize("izquierda, arriba, esperado", [
    (40, 40, (40, 40)), (2500, 40, (2260, 40)), (40, 1070, (40, 1030)), (9000, 9000, (2260, 1030)),
])
def test_ubicar_barra_la_deja_dentro_del_monitor(izquierda, arriba, esperado):
    assert ubicar_barra(izquierda, arriba, 300, 50, 2560, 1080) == esperado

def test_ubicar_barra_mas_grande_que_el_monitor():
    assert ubicar_barra(10, 10, 3000, 50, 2560, 1080) == (0, 10)
```

`tests/test_barra.py`, con la fixture `barra(app)`: crea, muestra, `procesar_eventos(50)` y cierra.

```python
def test_traducir_solo_en_manual_con_conexion_y_sin_rafaga(barra):
    barra.mostrar_estado("automatico", True, False)
    assert barra.boton_auto.isChecked() and not barra.boton_traducir.isEnabled()
    barra.mostrar_estado("manual", False, False)
    assert barra.boton_manual.isChecked() and not barra.boton_traducir.isEnabled()
    barra.mostrar_estado("manual", True, False)
    assert barra.boton_traducir.isEnabled() and barra.boton_traducir.text() == TEXTO_TRADUCIR
    barra.mostrar_estado("manual", True, True)
    assert not barra.boton_traducir.isEnabled() and barra.boton_traducir.text() == TEXTO_LEYENDO

def test_botones_emiten_sus_senales_y_mostrar_estado_no(barra):
    pedidos, modos, ajustes = [], [], []
    barra.pedido_traduccion.connect(lambda: pedidos.append(1)); barra.modo_elegido.connect(modos.append)
    barra.ajustes_pedidos.connect(lambda: ajustes.append(1))
    barra.mostrar_estado("automatico", True, False)
    barra.boton_manual.click(); barra.mostrar_estado("manual", True, False)
    barra.boton_traducir.click(); barra.boton_auto.click(); barra.boton_ajustes.click()
    assert (pedidos, modos, ajustes) == ([1], ["manual", "automatico"], [1])

def test_soltar_tras_arrastrar_avisa_la_posicion_fisica(barra):
    # barra.ubicar(QPoint(100, 100), QPoint(0, 0), 1.5)
    # QApplication.sendEvent con QMouseEvent: press en (5, 5) local; move a global +20,+10; release
    # assert barra.pos() == QPoint(120, 110); assert movidas == [(180, 165)]

def test_la_barra_no_toma_el_foco_ni_sale_en_la_captura(barra):
    # esperar_qt(lambda: barra.excluida)
    # GetWindowDisplayAffinity(hwnd) == WDA_EXCLUDEFROMCAPTURE
    # GetWindowLongPtrW(hwnd, GWL_EXSTYLE) & WS_EX_NOACTIVATE

def test_avisar_agrega_el_motivo_a_la_ayuda(barra):
    barra.avisar("El atajo F9 ya lo usa otro programa")
    assert "ya lo usa otro programa" in barra.toolTip()
    barra.avisar(None); assert "ya lo usa" not in barra.toolTip()
```

La captura se verifica con la afinidad de la ventana y no con el color: el centro de la barrita son botones, no fondo, y la prueba de color no distinguiría.

`tests/test_panel.py`:
- El fixture `ruta` pasa a escribir `CONFIG_VALIDA + '\n[control]\natajo = "Ctrl+Alt+Shift+F22"\n'`. Desde la Tarea 4, el panel registra el atajo en manual, y las pruebas nunca deben tomar F9.
- Ayudante `con_control(config, **campos)`.
- Un cliente falso `SimpleNamespace(enviar=enviados.append, detener=lambda: None)` asignado a `panel._cliente`.

```python
def test_la_barra_se_muestra_en_su_lugar(panel):
    esperado, _ = rectangulo_logico(Rectangulo(40, 40, 1, 1), buscar_monitor(1))
    assert panel.barra.isVisible() and panel.barra.pos() == esperado.topLeft()

def test_barra_falsa_la_oculta(panel): ...            # barra=False → oculta; True → visible

def test_la_barra_sigue_al_modo_la_conexion_y_la_rafaga(panel):
    panel.aplicar_configuracion(con_control(panel.config, modo="manual")); panel.cambiar_conexion(True)
    assert panel.barra.boton_manual.isChecked() and panel.barra.boton_traducir.isEnabled()
    panel.recibir_mensaje({"tipo": "estado", "leyendo": True, "dialogo_visible": False})
    assert not panel.barra.boton_traducir.isEnabled()

def test_el_pedido_de_la_barra_se_envia_al_servidor(panel):
    # modo manual + conexión; click en Traducir → enviados == [{"tipo": "traducir_ahora"}]

def test_elegir_modo_en_la_barra_lo_escribe_enseguida(panel, ruta):
    panel.barra.boton_manual.click()
    assert cargar_configuracion(ruta).control.modo == "manual"  # sin esperar los 500 ms
    assert panel.config.control.modo == "manual"

def test_mover_la_barra_guarda_su_posicion(panel, ruta):
    panel.barra.movida.emit(300, 200)
    control = cargar_configuracion(ruta).control
    assert (control.barra_izquierda, control.barra_arriba) == (300, 200)

def test_el_boton_de_ajustes_de_la_barra_abre_el_menu(panel): ...

def test_acomodar_oculta_la_barra_y_la_restaura(panel):
    panel.acomodar(); assert not panel.barra.isVisible()
    panel.modo_acomodar.cancelar(); assert panel.barra.isVisible()

def test_el_selector_oculta_la_barra_y_la_restaura(panel, monkeypatch):
    # como test_un_cambio_durante_el_selector_no_vuelve_a_mostrar_el_overlay: seleccionar_region
    # falso que anota panel.barra.isVisible() y devuelve None; anotado False; al final visible
```

- [ ] **Paso 2: correr y ver que fallan**

Run: `.venv\Scripts\python.exe -m pytest tests/test_cliente_websocket.py tests/test_barra.py tests/test_modelo_overlay.py tests/test_panel.py -q`
Expected: imports que faltan (`barra`, `ubicar_barra`), `enviar` inexistente y `AttributeError: 'AppPanel' object has no attribute 'barra'`.

- [ ] **Paso 3: implementar**

- **`ClienteWebSocket`:**
  - `queue.Queue` de salientes y un indicador de conexión;
  - `enviar` encola solo con conexión;
  - en `run`, después de cada `recv(timeout=0.1)` (o de su `TimeoutError`), manda lo encolado con `websocket.send(json.dumps(m, ensure_ascii=False))`;
  - al desconectarse vacía la cola.
- **`VentanaBarra`:**
  - Ventana: flags `Frameless | WindowStaysOnTop | Tool | WindowDoesNotAcceptFocus` y `WA_ShowWithoutActivating`.
  - En el primer `showEvent`:
    - `self.excluida = excluir_de_captura(self)`;
    - `SetWindowLongPtrW(hwnd, GWL_EXSTYLE, estilo | WS_EX_NOACTIVATE)` (`GWL_EXSTYLE = -20`, `WS_EX_NOACTIVATE = 0x08000000`);
    - si no se pudo excluir, `avisar` lo dice.
  - Contenido, de izquierda a derecha:
    - etiqueta `⋮⋮` transparente al mouse;
    - `boton_ajustes` (`▼`);
    - `boton_auto`/`boton_manual`, verificables y en un `QButtonGroup` exclusivo;
    - `boton_traducir`.
  - Estilo QSS oscuro y ámbar. Lee `overlay.COLOR_FONDO` y `overlay.COLOR_AMBAR` del módulo (`from traductor.ui import overlay`) al construirse.
  - Comportamiento:
    - arrastre: `mousePressEvent`/`mouseMoveEvent`/`mouseReleaseEvent` sobre la propia barra;
    - al soltar, si se movió, emite `movida(round((x - origen.x()) * escala), round((y - origen.y()) * escala))`;
    - `mostrar_estado` bloquea las señales del grupo mientras marca el botón;
    - un clic en el modo que ya está no emite.
- **`AppPanel`:**
  - Crea `self.barra`, conecta `pedido_traduccion` → `pedir_traduccion`, `modo_elegido` → `elegir_modo`, `ajustes_pedidos` → `abrir_ajustes` y `movida` → guardar `barra_izquierda`/`barra_arriba` con `escribir_ya()`.
  - `_aplicar_barra(config)`, llamado desde `__init__` y `aplicar_configuracion`, ubica la barra:
    1. `pantalla = pantalla_del_monitor(monitor)`;
    2. con el tamaño físico de `barra.sizeHint()` × escala, `ubicar_barra(...)`;
    3. `barra.ubicar(origen + físico/escala, origen, escala)`;
    4. visible si `config.control.barra` y no está suspendido;
    5. `mostrar_estado(config.control.modo, conectado, leyendo)`.
  - `recibir_mensaje` guarda `leyendo` de cada `estado`; `cambiar_conexion` actualiza la barra.
  - `acomodar`/`_al_terminar_acomodar`/`elegir_sobre_captura` la ocultan y la vuelven a mostrar junto con el overlay, usando `_overlay_suspendido`.
  - `cerrar()` la cierra.

- [ ] **Paso 4: correr la suite completa**

Run: `.venv\Scripts\python.exe -m pytest -q`
Expected: todo pasa.

- [ ] **Paso 5: commit**

```bash
git add traductor/ui/overlay.py traductor/ui/modelo_overlay.py traductor/ui/barra.py traductor/ui/panel.py tests/test_cliente_websocket.py tests/test_barra.py tests/test_modelo_overlay.py tests/test_panel.py
git commit -m "Barrita flotante con el modo y el botón Traducir; el panel envía el pedido al servidor"
```

---

### Tarea 4: el atajo global

**Files:**
- Create: `traductor/ui/atajo.py`
- Modify: `traductor/ui/menu/ventana.py`: `mostrar_aviso_atajo`.
- Modify: `traductor/ui/panel.py`
- Test: `tests/test_atajo.py` (nuevo), `tests/test_panel.py`

**Interfaces:**
- Consumes:
  - `Atajo` y `leer_atajo` (Tarea 1);
  - `AppPanel.pedir_traduccion` y `VentanaBarra.avisar` (Tarea 3).
- Produces:
  - `traductor/ui/atajo.py`:
    - `WM_HOTKEY = 0x0312`, `MOD_NOREPEAT = 0x4000`, `ERROR_HOTKEY_ALREADY_REGISTERED = 1409`;
    - `def codigos_win32(atajo: Atajo) -> tuple[int, int]`: devuelve `(modificadores | MOD_NOREPEAT, vk)`, con Alt=1, Ctrl=2, Shift=4 y Win=8; F1–F24 → `0x70`–`0x87`; letras y números → su ASCII en mayúscula;
    - `class AtajoGlobal(QObject)` con señal `pulsado = Signal()`, atributo `id: int` (único por objeto, desde `0xA000`), propiedad `registrado: Atajo | None`, `registrar(atajo: Atajo) -> str | None` (quita el anterior; `None` si se pudo, si no el motivo) y `quitar() -> None`.
  - `VentanaAjustes.mostrar_aviso_atajo(mensaje: str | None) -> None`.
  - `AppPanel.atajo: AtajoGlobal`.

- [ ] **Paso 1: pruebas que fallan**

`tests/test_atajo.py`:

```python
PRUEBA, OTRO = leer_atajo("Ctrl+Alt+Shift+F24"), leer_atajo("Ctrl+Alt+Shift+F23")

@pytest.mark.parametrize("texto, codigos", [
    ("F9", (0x4000, 0x78)), ("F1", (0x4000, 0x70)), ("F24", (0x4000, 0x87)),
    ("Ctrl+Shift+T", (0x4006, 0x54)), ("Alt+5", (0x4001, 0x35)), ("Win+F12", (0x4008, 0x7B)),
])
def test_codigos_win32(texto, codigos):
    assert codigos_win32(leer_atajo(texto)) == codigos

def test_wm_hotkey_emite_pulsado(app):
    atajo = AtajoGlobal(); assert atajo.registrar(PRUEBA) is None
    try:
        pulsos = []; atajo.pulsado.connect(lambda: pulsos.append(1))
        hilo = ctypes.windll.kernel32.GetCurrentThreadId()
        assert ctypes.windll.user32.PostThreadMessageW(hilo, WM_HOTKEY, atajo.id, 0)
        esperar_qt(lambda: pulsos)
    finally:
        atajo.quitar()

def test_un_atajo_ocupado_devuelve_el_motivo(app):
    primero, segundo = AtajoGlobal(), AtajoGlobal()
    assert primero.registrar(PRUEBA) is None
    try:
        assert segundo.registrar(PRUEBA) == "El atajo Ctrl+Alt+Shift+F24 ya lo usa otro programa"
        assert segundo.registrado is None
    finally:
        primero.quitar(); segundo.quitar()

def test_quitar_y_registrar_otro_liberan_la_tecla(app):
    # primero.registrar(PRUEBA); primero.registrar(OTRO) → primero.registrado == OTRO;
    # segundo.registrar(PRUEBA) is None; primero.quitar() → tercero.registrar(OTRO) is None
```

`tests/test_panel.py` (con `con_control` de la Tarea 3):

```python
def test_el_atajo_se_registra_solo_en_manual(panel):
    con_atajo = con_control(panel.config, atajo="Ctrl+Alt+Shift+F24")
    panel.aplicar_configuracion(con_atajo); assert panel.atajo.registrado is None
    panel.aplicar_configuracion(con_control(con_atajo, modo="manual"))
    assert str(panel.atajo.registrado) == "Ctrl+Alt+Shift+F24"
    panel.aplicar_configuracion(con_atajo); assert panel.atajo.registrado is None

def test_el_atajo_pulsado_pide_la_traduccion(panel):
    # cliente falso, manual, conexión; panel.atajo.pulsado.emit() → enviados == [{"tipo": "traducir_ahora"}]

def test_atajo_ocupado_se_avisa_en_el_menu_y_en_la_barra(panel):
    otro = AtajoGlobal(); otro.registrar(leer_atajo("Ctrl+Alt+Shift+F24"))
    try:
        panel.aplicar_configuracion(con_control(panel.config, modo="manual", atajo="Ctrl+Alt+Shift+F24"))
        assert "ya lo usa otro programa" in panel.ventana_ajustes.texto_estado()
        assert "ya lo usa otro programa" in panel.barra.toolTip()
    finally:
        otro.quitar()

def test_cerrar_el_panel_quita_el_atajo(app, ruta):
    # AppPanel con config manual y atajo de prueba (conectar=False); panel.cerrar();
    # AtajoGlobal().registrar(...) is None (y quitar)
```

- [ ] **Paso 2: correr y ver que fallan**

Run: `.venv\Scripts\python.exe -m pytest tests/test_atajo.py tests/test_panel.py -q`
Expected: `ModuleNotFoundError: traductor.ui.atajo`.

- [ ] **Paso 3: implementar**

- **`AtajoGlobal`:**
  - Instala en `QCoreApplication.instance()` un `QAbstractNativeEventFilter` propio, que se guarda como atributo para que no lo recolecte la basura.
  - `nativeEventFilter(tipo, mensaje)`: con `tipo == b"windows_generic_MSG"`, lee `ctypes.wintypes.MSG.from_address(int(mensaje))`. Si es `WM_HOTKEY` con `wParam == self.id`, emite `pulsado`. Devuelve `(False, 0)`.
  - `registrar`: `RegisterHotKey(None, self.id, *codigos_win32(atajo))` con `ctypes.WinDLL("user32", use_last_error=True)`. Si falla con 1409: "El atajo {atajo} ya lo usa otro programa"; con otro código: "No se pudo registrar el atajo {atajo} (error {código})".
  - `quitar`: `UnregisterHotKey` si había uno registrado; `registrado = None`. El filtro nativo queda instalado mientras viva el objeto.
- **`AppPanel._aplicar_atajo(config)`**, llamado desde `__init__` y `aplicar_configuracion`:
  - se queda con `(modo, atajo)` y vuelve a registrar solo si cambiaron;
  - en manual, `registrar(leer_atajo(config.control.atajo))`; en automático, `quitar()` y el motivo es `None`;
  - el motivo va a `ventana_ajustes.mostrar_aviso_atajo` y a `barra.avisar`.
- **Señales y cierre:** `atajo.pulsado` → `pedir_traduccion`. `cerrar()` llama a `atajo.quitar()`.
- **`VentanaAjustes`:** guarda `_aviso_atajo`. En `_pintar_estado`, el aviso se muestra como `_error_local` (`⚠ …`, tono error), justo después de él en prioridad.

- [ ] **Paso 4: correr la suite completa.** Expected: todo pasa.

- [ ] **Paso 5: commit**

```bash
git add traductor/ui/atajo.py traductor/ui/menu/ventana.py traductor/ui/panel.py tests/test_atajo.py tests/test_panel.py
git commit -m "Atajo global (RegisterHotKey) que pide la traducción en modo manual"
```

---

### Tarea 5: grupo "Modo" en Lectura, menú al arrancar y CLAUDE.md

**Files:**
- Modify: `traductor/ui/menu/lectura.py`: grupo "Modo", primero de la pestaña.
- Modify: `traductor/ui/menu/ventana.py`: `"control"` en `SECCIONES_EDITABLES`.
- Modify: `traductor/ui/panel.py`:
  - `ejecutar_panel(app, ruta_config, conectar: bool = True)` abre los ajustes;
  - `elegir_modo` actualiza la pestaña;
  - el aviso de la pestaña va a la ventana.
- Modify: `CLAUDE.md`
- Test: `tests/test_menu_lectura.py`, `tests/test_panel.py`

**Interfaces:**
- Consumes:
  - `leer_atajo` (Tarea 1);
  - `AppPanel.elegir_modo` (Tarea 3);
  - `VentanaAjustes.mostrar_aviso_atajo` (Tarea 4).
- Produces:
  - `PestanaLectura`:
    - controles `modo` (`QComboBox`, datos `"automatico"`/`"manual"`, textos "Automático"/"Manual"), `atajo` (`QKeySequenceEdit`, `setMaximumSequenceLength(1)`) y `barra` (`QCheckBox`, "Mostrar barrita");
    - señal `aviso_atajo = Signal(object)` (`str | None`);
    - método `mostrar_modo(modo: str) -> None`, que actualiza el combo sin escribir.
  - `texto_de_secuencia(secuencia: QKeySequence) -> str` en `lectura.py`: `PortableText`, con `Meta` → `Win`.
  - `ejecutar_panel(app: QApplication, ruta_config: Path, conectar: bool = True) -> int`.

- [ ] **Paso 1: pruebas que fallan**

`tests/test_menu_lectura.py`:

```python
def test_el_grupo_modo_escribe_modo_y_barra(pestana, ruta):
    pestana.modo.setCurrentIndex(pestana.modo.findData("manual"))
    pestana.barra.setChecked(False)
    procesar_eventos(500)
    control = cargar_configuracion(ruta).control
    assert (control.modo, control.barra) == ("manual", False)

def test_un_atajo_valido_se_escribe_normalizado(pestana, ruta):
    avisos = []; pestana.aviso_atajo.connect(avisos.append)
    pestana.atajo.setKeySequence(QKeySequence("Ctrl+Shift+T")); pestana.atajo.editingFinished.emit()
    procesar_eventos(500)
    assert cargar_configuracion(ruta).control.atajo == "Ctrl+Shift+T" and avisos == [None]

def test_un_atajo_invalido_avisa_y_no_se_escribe(pestana, ruta):
    avisos = []; pestana.aviso_atajo.connect(avisos.append)
    pestana.atajo.setKeySequence(QKeySequence("T")); pestana.atajo.editingFinished.emit()
    procesar_eventos(500)
    assert "Atajo no válido" in avisos[-1]
    assert cargar_configuracion(ruta).control.atajo == "F9"
    assert texto_de_secuencia(pestana.atajo.keySequence()) == "F9"  # vuelve al vigente

def test_texto_de_secuencia_usa_win():
    assert texto_de_secuencia(QKeySequence("Meta+F12")) == "Win+F12"

def test_mostrar_modo_no_escribe(pestana, ruta):
    antes = ruta.read_text(encoding="utf-8")
    pestana.mostrar_modo("manual"); procesar_eventos(400)
    assert pestana.modo.currentData() == "manual" and ruta.read_text(encoding="utf-8") == antes
```

`tests/test_panel.py`:

```python
def test_ejecutar_panel_abre_los_ajustes(app, ruta, monkeypatch):
    monkeypatch.setattr(panel_modulo.signal, "signal", lambda *args: None)  # no tocar Ctrl+C de pytest
    visibles = []
    def revisar():
        visibles.append(any(isinstance(v, VentanaAjustes) and v.isVisible() for v in app.topLevelWidgets()))
        app.quit()
    QTimer.singleShot(300, revisar)
    assert ejecutar_panel(app, ruta, conectar=False) == 0
    assert visibles == [True]

def test_elegir_modo_en_la_barra_actualiza_el_menu(panel):
    panel.barra.boton_manual.click()
    assert panel.pestana_lectura.modo.currentData() == "manual"

def test_un_atajo_invalido_en_el_menu_se_ve_en_la_barra_de_estado(panel):
    panel.pestana_lectura.aviso_atajo.emit("Atajo no válido 'T': …")
    assert "Atajo no válido" in panel.ventana_ajustes.texto_estado()

def test_restaurar_al_abrir_incluye_el_modo(panel, ruta):
    panel.abrir_ajustes(); panel.barra.boton_manual.click()
    panel.ventana_ajustes.boton_restaurar.click()
    assert cargar_configuracion(ruta).control.modo == "automatico"
```

- [ ] **Paso 2: correr y ver que fallan**

Run: `.venv\Scripts\python.exe -m pytest tests/test_menu_lectura.py tests/test_panel.py -q`
Expected: atributos `modo`/`atajo` inexistentes; `ejecutar_panel` no acepta `conectar`.

- [ ] **Paso 3: implementar**

- **`PestanaLectura._crear_grupo_modo()`** ("Modo · cuándo se traduce"), agregado antes de la vista previa:
  - `modo` y `barra` con `_agregar(..., "control", ...)`.
  - `atajo` a mano: `editingFinished`:
    1. `leer_atajo(texto_de_secuencia(...))`;
    2. si sale bien, `_cambiar("control", "atajo", str(atajo))` y `aviso_atajo.emit(None)`;
    3. si falla con `ErrorConfiguracion`, `aviso_atajo.emit(str(error))` y vuelve a mostrar el atajo vigente de `self._config`.
  - `cargar` muestra el atajo con `QKeySequence.fromString(atajo.replace("Win", "Meta"), PortableText)`.
  - Ayuda del combo: "Manual: no se captura nada hasta pulsar Traducir en la barrita o el atajo". Ayuda del atajo: "Mientras está en manual, el juego no recibe esta tecla".
- **`SECCIONES_EDITABLES`** suma `"control"`.
- **Panel:**
  - conecta `pestana_lectura.aviso_atajo` → `ventana_ajustes.mostrar_aviso_atajo`;
  - `elegir_modo` además llama a `pestana_lectura.mostrar_modo(modo)`, porque el cambio propio no recarga el menú (`es_propio`);
  - `ejecutar_panel` crea el panel con `conectar` y llama a `panel.abrir_ajustes()` antes de `app.exec()`.
- **`CLAUDE.md`:**
  - **Tabla de arquitectura:** `barra.py`, `atajo.py` y lo nuevo de `en_vivo.py`/`servidor.py`/`canal.py`.
  - **Convención "Modo manual":**
    - ráfaga sin memoria, tope de 5 s;
    - pedidos descartados durante una ráfaga;
    - el atajo solo registrado en manual;
    - la barrita no toma el foco y está excluida de la captura;
    - `guardar_valores` agrega una sección conocida que falta.
  - **"Panel y menú":** se abre al arrancar.
  - **Línea de "Después de las fases":** modo manual, barrita y atajo.

- [ ] **Paso 4: correr la suite completa**

Run: `.venv\Scripts\python.exe -m pytest -q`
Expected: todo pasa.

- [ ] **Paso 5: verificación a mano**
  1. Abrir con el acceso directo. Los ajustes deben quedar al frente y la barrita en (40, 40).
  2. Cambiar a Manual en la barrita. El menú lo muestra y la página dice "Modo manual · en espera".
  3. Con un texto en la región, pulsar F9 o Traducir: "Leyendo…" y, en ~1 s, la traducción.
  4. Pulsar con la región vacía: el overlay se vacía.
  5. Volver a Auto: F9 llega a otras ventanas (por ejemplo, el Bloc de notas no lo pierde).
  6. Salir desde el ▼.

- [ ] **Paso 6: commit**

```bash
git add traductor/ui/menu/lectura.py traductor/ui/menu/ventana.py traductor/ui/panel.py CLAUDE.md tests/test_menu_lectura.py tests/test_panel.py
git commit -m "Menú: grupo Modo (automático/manual, atajo, barrita) y ajustes abiertos al arrancar"
```
