---
paths:
  - "config.ejemplo.toml"
  - "traductor/configuracion.py"
  - "traductor/perfiles.py"
  - "traductor/vigilancia.py"
  - "traductor/servidor.py"
  - "traductor/en_vivo.py"
  - "traductor/canal.py"
  - "traductor/ui/panel.py"
  - "traductor/ui/menu/**"
  - "tests/test_configuracion*.py"
  - "tests/test_perfiles*.py"
  - "tests/test_vigilancia*.py"
  - "tests/test_servidor*.py"
---

# Configuración, perfiles y servidor

- **Configuración**: cada sección de `config.toml` se corresponde con una
  dataclass `frozen` en `configuracion.py`, validada al cargar con mensajes
  claros. Las claves
  que se suman a una sección existente llevan un valor por defecto, para que
  un config.toml anterior siga cargando (`OVERLAY_POR_DEFECTO`). Las rutas
  relativas se resuelven desde la carpeta de `config.toml` (`_LectorSeccion.ruta`).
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
- **Plantilla**: los valores de fábrica y los comentarios nuevos van en
  `config.ejemplo.toml`; su región cabe en un monitor de 1920x1080 (lo verifica una
  prueba). `cargar_configuracion` crea `config.toml` solo para la ruta
  predeterminada (un `--config` que no existe sigue siendo un error) y nunca lo pisa.
- **Límites de los valores**: `LIMITES_PREPROCESADO`/`LIMITES_BUCLE`/
  `LIMITES_OVERLAY`/`LIMITES_OLLAMA` de `configuracion.py` validan el archivo
  y fijan el rango de los controles (también el tamaño mínimo del marco del
  overlay en Acomodar).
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
- **Perfil automático** (`asociaciones.py`, `ui/ventanas.py`, `perfiles/ventanas.json`): cada 0.5 s el
  panel mira la ventana al frente y, si es la de otro juego asociado, carga su perfil. Solo título
  y clase: **nunca abrir el proceso del juego** (`OpenProcess`), ni para saber su nombre. Se compara
  con el perfil del último juego que estuvo al frente y no con el activo: así volver al mismo juego
  respeta el perfil elegido a mano. Un perfil que falla se intenta una vez por cambio de juego.
- **Zonas opcionales** (`[zona_nombre]`, `[zona_opciones]`): relativas al monitor de `[captura]`. El
  panel carga los perfiles sobre `ZONAS_APAGADAS`: uno anterior no las menciona y se quedaría con
  las del otro juego. Una zona que no cabe en el monitor detiene la captura, como la región.
- **Glosario de un perfil** (`perfiles/<nombre>.glosario.json`, o `glosario.json` sin perfil):
  un perfil nuevo copia el que está en uso; renombrar y borrar lo llevan consigo. Se guarda
  aparte del escritor, así que "Deshacer cambios" no lo toca. Uno ilegible no se puede editar
  en el menú, para no pisarlo.
- **Historial guardado** (`historial.py`, `[traduccion].guardar_historial`): `cache/historial.sqlite`.
  Una tarea del servidor escucha el canal como un cliente más y guarda cada línea al terminar su
  traducción; una ampliación, una corrección u otra versión cambian la misma fila. Los errores van
  al registro sin el texto del diálogo. La API (`/api/historial`) revisa el Host en todos los
  pedidos: un GET de la propia página no trae Origin, así que `origen_valido` solo no frena un DNS
  rebinding. Renombrar un perfil renombra sus líneas; borrarlo las deja.
- **Nombre y opciones** (`en_vivo.py`, `zona.py`): el nombre se lee solo con cada diálogo, probando
  las combinaciones de Calibrar (unos 90 ms); si las lecturas no coinciden queda vacío, porque es
  mejor ninguno que uno roto. Las opciones tienen su propio `BucleCaptura`: sin cambios cuestan
  una captura más por ciclo (unos 17 ms) y nada de OCR. Se traducen de a una y vuelven al final
  de la cola, para que un diálogo nuevo pase antes.
- **Servidor**: la captura y la traducción son tareas separadas unidas por una
  cola de ids; la captura nunca espera a la traducción. Un fallo en cualquiera
  de las dos se informa en el canal (estado o entrada con `error`) y el
  servidor sigue en pie. Al cerrar tareas propias dentro de una conexión, esperar
  con `asyncio.wait` (`_cerrar_tareas`), nunca con `gather`: si llega la cancelación
  de anyio mientras se espera, `gather` la recrea sin su mensaje y anyio la deja
  escapar (fallaba de vez en cuando una prueba con `TestClient`). Los registros
  de uvicorn se silencian (`warning`); los scripts muestran sus propios mensajes
  en español.
