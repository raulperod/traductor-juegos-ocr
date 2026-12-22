# Instrucciones de revisión

Traductor de escritorio para Windows que corre junto a un juego. Lo usa gente que no
programa, y el repositorio es público.

## Qué es grave

- Leer, modificar o inyectar algo en el proceso del juego. Solo se permite captura de pantalla.
- Que el servidor escuche fuera de 127.0.0.1 sin que el usuario lo haya configurado, o que
  `/ws` acepte conexiones de otros sitios (`origen_valido`).
- Perder o pisar `config.toml` o un perfil: no están en git y no se recuperan.
- Escribir el texto de los diálogos en `registro/`, o enviarlo a un servicio externo.
- Que la captura, la traducción o el panel se detengan sin que el usuario lo vea.
- Que el OCR lea una ventana propia: toda ventana sobre el juego se excluye de la captura.
- Que un `config.toml` de una versión anterior deje de cargar.

## Cómo reportar

- Cada hallazgo lleva archivo y línea, y qué tiene que pasar para que falle. Sin esa
  evidencia, no se reporta.
- Si el error se repite en otros lugares, decirlo una vez con todos los lugares.
- No repetir lo que ya comprueba una prueba de `tests/`, salvo que la prueba esté mal.
- Estilo, nombres y textos son observaciones menores: cinco como máximo.
- Saltar `docs/superpowers/`, que es historia. Lo que ya está en `docs/pendientes.md` no es nuevo.
