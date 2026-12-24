# Pendientes

Lo que se dejó para después a propósito. Nada de esto impide usar el traductor. Al resolver
un punto, bórralo de aquí en el mismo commit.

## Menores de la revisión de la página y el menú (9 de octubre de 2026)

Copiados tal cual del informe. Desde entonces "Pulsa F9" pasó a "Presiona F9" y el botón
"Línea nueva" a "Ir a la línea nueva".

- La página dice "Pulsa F9" aunque F9 esté ocupado por otro programa o se haya arrancado sin panel.
- La pestaña Pantalla no se entera si conectas un monitor después de abrir el panel.
- Los botones del historial no dicen al lector de pantalla de qué línea son. Reintentar: el foco se pierde al presionarlo y un reintento que vuelve a fallar con el mismo error no se anuncia.
- "Línea nueva" no se oculta si la caja mide más del doble de la pantalla (celular con letra al máximo).
- El ▼ no vuelve a rebotar si dos traducciones llegan a menos de 1,8 s.
- El título del aviso se repite en el detalle, y los mensajes de varias líneas salen en un solo párrafo.
- El sello "desde HH:MM" usa la hora en que la página vio la falla, no la real; el respaldo no se ve en modo manual.
- La casilla del overlay se aplica aunque falle un cambio de perfil.
- Esc guarda un número a medio escribir, y en el campo del atajo graba "Esc".
- Antes de conectar, la barra de estado muestra solo el perfil; "esperando al servidor" queda fijo si editas `config.toml` a mano.
- Vista desde el celular, la ayuda dice "solo atiende a esta PC" y no menciona el firewall.

## Pruebas

- Aislar la prueba del selector de región del mouse real: falla a veces si se mueve el mouse mientras corre (`tests/test_ui_qt.py`).

## Corregir errores típicos del OCR (diciembre de 2026)

- Cambiar "bIacksmith" por "blacksmith" con una lista de palabras en inglés. Se dejó para después de Calibrar lectura: medido con texto sintético, como máximo mejoraría 3 % de los diálogos con los ajustes de fábrica y 7 % con escala 0.25 a 0.5. Falta elegir la lista y leer su licencia (candidata: hunspell-en_US de en-wl/wordlist).
