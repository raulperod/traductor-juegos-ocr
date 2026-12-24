---
paths:
  - "traductor/web/**"
---

# Página web

- **Página**: todo texto se inserta con `textContent` (el OCR puede leer `<`);
  solo fuentes incluidas en Windows (Sitka, Bahnschrift, Cascadia), sin
  peticiones externas; preferencias en `localStorage` con try/catch. Una falla
  (sin conexión, `error`, `config_error`) se ve **en el escenario** (`#alerta`:
  el título es lo que va antes de ": " en el mensaje del servidor, más qué
  hacer), cambia el filete de la caja y pone el sello "sin actualizar desde las
  HH:MM" (la hora es la del servidor, `error_desde`; sin conexión, la de la página); la píldora solo resume. Una línea que no se tradujo tiene Reintentar
  (`{"tipo": "reintentar", "id"}`: el canal la deja pendiente y el servidor la
  vuelve a encolar), solo si el estado trae `atajo` (un servidor anterior no lo
  entiende y el botón no haría nada). Corregir y Traducir otra vez salen solo si la entrada
  trae `corregida`, por lo mismo. Mientras traduce se apagan con `aria-disabled`, sin
  ocultarse, para no perder el foco; Reintentar igual, y si la línea sale, el foco pasa a Corregir. En el
  historial, el `aria-label` de cada botón dice de qué línea es. Se corrige en un `<dialog>`: las líneas se repintan
  mientras uno escribe; si no se pudo guardar, el texto sigue ahí. El respaldo se reconoce por el nombre que
  arma `respaldo.py` (`RESPALDO`) y se ve en ámbar. Atajos con Alt (una tecla
  sola choca con el lector de pantalla, WCAG 2.1.4); el lector oye cada
  traducción terminada (`#anuncio`; lo que se volvió a pedir, aunque el resultado sea el mismo) y las fallas (`#alerta`), no la píldora, y
  las regiones vivas se escriben solo si cambian (`fijarTexto`). Movimiento: un momento por línea (el ▼ rebota al
  terminar la traducción); nada se anima sin fin salvo "traduciendo…" y la
  reconexión. Sin grano ni texto con degradado; `--apagado` da ≥ 4,5:1 en todos
  los fondos y la caja cerrada se atenúa por color, no por opacidad. Mientras
  traduce, la caja no se encoge (cambia de alto una vez). Si llega una línea
  mientras se lee más abajo, aparece "Ir a la línea nueva" (`cajaALaVista` se calcula al desplazarse: un
  `IntersectionObserver` avisa por escalones y falla con una caja más alta que la ventana). El servidor del usuario sirve
  `traductor/web` desde el disco: la página nueva tiene que funcionar también
  con un servidor anterior.
- **Nombre de quien habla**: va en `data-hablante` y se pinta con `::before`, para que no se mezcle
  con el texto que se copia o se corrige.
- **Historial guardado** (`historial.html`, `historial.js`): usa HTTP y no el WebSocket. Un 404 de
  la API significa que el servidor es anterior: lo dice y pide reiniciar.
