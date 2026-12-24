# Cambios

Cada versión, con lo más reciente arriba.

## Sin publicar

- **Ya no se pierden diálogos:** se traducen los que se parecen mucho al anterior ("can" y
  "can't"), las frases que eran el principio de la anterior, las respuestas cortas ("No",
  "Ok") y el texto que el OCR no lee siempre igual por un fondo en movimiento.
- **RapidOCR, un segundo motor de OCR (opcional):** lee mucho mejor sobre paisajes y fondos con
  grano. Se instala con `python scripts\instalar_rapidocr.py` y se elige por perfil en
  Ajustes > Lectura. Gasta más procesador que el de Windows, que sigue siendo el de fábrica.
- **Nombre de quien habla:** marca en Ajustes > Pantalla dónde sale y aparece arriba de la
  traducción. Con Ollama también ayuda a elegir entre "cansado" y "cansada".
- **Opciones de respuesta:** marca dónde salen y se traducen en una lista numerada, en el
  overlay y en la página.
- **Perfil automático:** asocia un perfil a la ventana de su juego (Ajustes > Juego) y se carga
  solo al pasar a ella. Solo se lee el título y el tipo de la ventana, nunca el proceso del juego.
- **Historial guardado:** si lo enciendes en Ajustes > Traducción, los diálogos y sus traducciones
  quedan en tu PC, separados por juego. En la página los buscas, los exportas (texto o CSV) y
  los borras.
- **Traducir otra zona:** con F10 marcas con el mouse una carta, una misión o la descripción de
  un objeto y la traducción sale junto a ella. El atajo se cambia o se quita en Ajustes > Juego.
- **Glosario por juego:** en Ajustes > Traducción fijas cómo se traducen los nombres y términos
  de cada juego, o cuáles se quedan en inglés. Funciona con Ollama; Argos no puede usarlo.
- **Calibrar lectura:** un botón en Ajustes > Lectura prueba varias formas de preparar la
  imagen con el diálogo en pantalla y propone la que mejor se lee.
- **Corregir:** cada línea de la página tiene un botón para escribir tu propia traducción.
  Se usa siempre que vuelva a salir esa misma línea, con cualquier motor y en cualquier juego.
- **Traducir otra vez:** pide otra versión de una línea sin usar la caché.
- La caché distingue la variante del español: al cambiarla ya no salen las traducciones de la
  anterior.
- **Arreglos en la página:** dice "Presiona F9" solo si esa tecla funciona de verdad; el aviso de
  falla muestra la hora real y no repite el título; en modo manual también avisa si traduce el
  respaldo; "Ir a la línea nueva" se oculta bien en el celular; y con lector de pantalla cada
  botón dice de qué línea es y Reintentar no pierde el foco.
- **Arreglos en Ajustes:** un monitor conectado después aparece en la lista; Esc ya no guarda un
  número a medio escribir ni se graba como atajo; "Deshacer cambios" incluye el motor de lectura
  y las zonas; y un cambio de perfil que falla ya no muestra ni oculta el overlay.

## 1.0.0 (diciembre de 2026)

Primera versión publicada. Traduce al español, en tiempo real, los diálogos en inglés de
juegos de PC: lee una parte de la pantalla con el OCR de Windows, traduce con un modelo
local y muestra el resultado sobre el juego y en una página web.

- **Lectura:** captura de una región fija, preprocesado ajustable (escala, contraste,
  binarización, inversión) y espera a que el texto que se escribe letra por letra se
  quede quieto. No repite líneas ya traducidas.
- **Traducción:** Ollama con contexto de los diálogos anteriores (por defecto hy-mt2:1.8b;
  también hy-mt3:7b, qwen3.5:9b, gemma2:9b y translategemma:12b) y Argos como respaldo
  automático. Caché de traducciones.
- **Dónde se ve:** overlay transparente sobre el juego (el OCR no lo lee) y página web local
  con el original y el historial, que también funciona en el celular.
- **Modo manual:** traduce solo al presionar un atajo (F9 por defecto), para aligerar el
  juego. Barrita flotante para cambiar de modo.
- **Ajustes en vivo:** menú desde el ícono ▼ de la bandeja, con vista previa del OCR,
  prueba rápida de traducción y modo "Acomodar en pantalla". Todo se aplica sin reiniciar.
- **Perfiles por juego**, guardados solos.
- **Instalación en un paso:** `py -3.12 scripts\instalar.py`.
- **Registro de errores** en `registro\` y plantilla para reportar fallas.
