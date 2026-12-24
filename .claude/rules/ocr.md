---
paths:
  - "traductor/ocr*.py"
  - "traductor/bucle.py"
  - "traductor/zona.py"
  - "traductor/calibracion.py"
  - "scripts/instalar_rapidocr.py"
  - "requirements-rapidocr.txt"
  - "tests/test_ocr*.py"
  - "tests/test_bucle.py"
---

# Motores de OCR

- **Elección** (`[ocr].motor`): `crear_motor_ocr` da el de Windows o RapidOCR con el de Windows de
  respaldo. Si RapidOCR falta o falla, `aviso` llega al estado del servidor (`ocr_aviso`) y no se
  reintenta hasta que cambie `[ocr]` o se reinicie.
- **`imagen_cruda`**: RapidOCR lee la captura sin preprocesar, así que no se calibra, y el nombre y
  F10 se leen una sola vez. Usar `leer_imagen_capturada`, no `preprocesar` + `reconocer`.
- **`descanso_s`**: con el fondo en movimiento, un texto que ya está quieto se relee una vez por
  segundo. En esos ciclos no se llama al estabilizador: daría por quieto un texto sin leer.
- **RapidOCR** (`ocr_rapido.py`): la configuración de fábrica agranda la región hasta 736 px de alto
  y tarda de 1.7 a 3.5 s. Con 960 px de ancho para detectar, 2 hilos y sin espera activa tarda de 200
  a 350 ms. Los modelos van con su ruta puesta, para que nunca los descargue. Las versiones están
  fijas porque se cambian piezas internas suyas.
- **Medido** con texto sintético (diciembre de 2026), frases con todas las letras bien:

  | Fondo | Windows | Windows calibrado | RapidOCR |
  |---|---|---|---|
  | Caja, grano suave, paisaje claro y oscuro (120) | 99 % | 99 % | 100 % |
  | Grano fuerte (24) | 0 % | 54 % | 100 % |
  | Paisaje (24) | 8 % | 42 % | 92 % |
  | Paisaje con mucho detalle (24) | 0 % | 0 % | 96 % |

  En automático, con 9 diálogos y el paisaje en movimiento, Windows acertó 0 y RapidOCR 8 (7 con
  mucho detalle), con 1.1 a 1.3 s de espera y de 70 a 80 % de un núcleo. Con una caja fija leen
  igual, pero Windows gasta 10 % y RapidOCR 48 %.
