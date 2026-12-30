# YMusic Desktop 0.9.1

Reproductor de música de YouTube para PC, al estilo de YMusic (Android), con interfaz moderna en **PySide6 (Qt 6)**, extracción de audio con **yt-dlp**, reproducción con **VLC** y descargas en MP3.

![Captura de YMusic Desktop](docs/screenshot.png)

## Funciones

- **Búsqueda en YouTube** sin navegador (título, canal, duración y miniaturas), con **orden** por relevancia o duración y **paginación**: al pie de la lista, debajo de la última canción, aparece **«⟳ Cargar más canciones»** (se oculta cuando ya no hay más).
- **Filtros de resultados**: ocultar las ya descargadas o favoritas y filtrar por **duración mínima/máxima** en minutos (se recuerdan entre sesiones).
- **Historial de búsquedas**: las últimas 20 búsquedas se sugieren automáticamente al escribir en el buscador.
- **URL directa de video o de playlist de YouTube** (`watch?v=…`, `youtu.be/…`, Shorts, `playlist?list=…`): una playlist se carga completa (hasta 50 canciones) en los resultados.
- **Streaming solo audio** con VLC, **calidad seleccionable** (Ahorro / Normal / Alta) y **reintento automático** si el audio falla al abrir (vuelve a resolver el enlace una vez).
- **Modo vídeo**: botón **🎬** en la barra del reproductor y página **Vídeo** en la barra lateral; VLC dibuja la imagen de la canción actual dentro de la app, con **calidad** Automática / 360p / 480p / 720p (progresiva, sin recodificar) recordada entre sesiones. Al activar el modo vídeo o cambiar la calidad, la canción se reanuda en el mismo punto; **♫ Solo audio** vuelve al modo normal. La caché y las descargas siguen siendo solo de audio.
- **Caché de reproducción**: guarda temporalmente el audio de lo que escuchas (0/300/500/1000 MB, por defecto 500) en `%APPDATA%\YMusicDesktop\cache`; si una canción está en caché suena desde disco sin gastar datos. Se puede desactivar en Ajustes.
- **Ecualizador** (Ajustes → Ecualizador): presets de VLC (Normal, Rock, Pop, Voces, Graves, Dance, Party, Clásica, Reggae, Techno) y **10 bandas ajustables a mano** de −20 a +20 dB, guardadas como «Personalizado».
- **Cola de reproducción** con auto-avance, **aleatorio**, **repetir** (toda / una) y **reordenar arrastrando**; se guarda y se restaura al abrir. Muestra la **duración total** de la cola y de cada playlist, y resalta en color la canción que suena en cola, playlists, favoritos, historial y descargas.
- **Mini-reproductor flotante** (botón 🗗 o menú de la bandeja): ventana compacta siempre encima con título, controles, tiempo y barra de progreso, arrastrable.
- **Atajos de teclado**: `Espacio` play/pausa, `Ctrl+F` buscar, `Ctrl+←/→` anterior/siguiente, `Ctrl+↑/↓` volumen; **teclas multimedia** globales (⏯ ⏭ ⏮) y `Ctrl+Shift+Espacio` global para play/pausa.
- **Playlists** locales: crear, renombrar, eliminar, añadir canciones (sin duplicados), reordenar arrastrando y **exportar/importar** en **JSON** o **M3U**. Puedes **arrastrar canciones** desde los resultados de búsqueda y soltarlas sobre una playlist.
- **Biblioteca offline** con **música local**: «Añadir archivos…» / «Añadir carpeta…» en Descargas (etiquetas y duración leídas con mutagen) mezclada con las descargas.
- **Favoritos e Historial**: marca con **★** y consulta las últimas 100 reproducidas; **Copiar enlace / Abrir en YouTube** desde el menú contextual. Selección múltiple con Ctrl/Shift para reproducir, añadir a la cola o quitar.
- **Descargas**:
  - **MP3 con carátula y etiquetas**, bitrate 128/192/320 kbps, o **original m4a/webm**.
  - **Cola de descargas** con progreso individual: pausar/reanudar, cancelar, reintentar, limpiar finalizadas y **reintento automático** (hasta 3 intentos). Al cancelar se **conserva el `.part`** (ajuste «Conservar descargas a medias») y al reintentar **continúa donde se quedó**; los parciales con más de 7 días se limpian solos. **1 a 3 descargas simultáneas** (ajuste). Al terminar toda la cola, **avisa con un resumen** (descargadas / con error / canceladas).
  - Canciones descargadas marcadas con **✔** y reproducción automática desde el archivo local.
  - **ffmpeg bajo demanda**: se instala solo la primera vez que descargues un MP3 (requiere Python/pip); no va incrustado en la app.
- **Letra de la canción actual** (lrclib.net): sincronizada con la línea resaltada si hay tiempos; texto plano si no. Con **ajuste fino** (`−/+ 0.5 s` y `0 s`), **copiar letra** y **búsqueda manual** («artista - título») si lrclib no la encuentra.
- **Panel multimedia de Windows 11 (SMTC)**: título, artista, carátula, barra de tiempo y botones ⏯ ⏭ ⏮ en el overlay del sistema (el que sale con las teclas multimedia o en la pantalla de bloqueo). Requiere los paquetes `winrt-*` (van en `requirements.txt`); si faltan, la app sigue funcionando igual.
- **Temporizador de apagado** (⏱ en la barra del reproductor): detener en 10/15/30/45/60/120 minutos, **al terminar la canción actual** o **al terminar la cola** (cierra la app).
- **Mini-reproductor en la bandeja del sistema** e **inicio con Windows** minimizado (Ajustes).
- **Ajustes**: **tamaño de fuente** (8–16 pt) y **color de acento** personalizable, **Buscar actualizaciones** contra las releases de GitHub, **copia de seguridad** (exportar/restaurar un ZIP con ajustes, playlists, favoritos, historial y cola), cookies de YouTube con **auto-fallback** (si YouTube pide anti-bot, reintenta con cookies de Edge/Chrome/Firefox) y **asistente de cookies** (guía paso a paso para exportar `cookies.txt` y comprobación del archivo), formato/bitrate/carpeta de descargas, caché, calidad de streaming, tema, bandeja, inicio con Windows, **autoactualización de yt-dlp cada 7 días** (desactivable), **Actualizar yt-dlp** manual, **Abrir registro** y carpeta de datos. El diálogo tiene **scroll** y se limita al alto de la pantalla, así que Guardar/Cancelar siempre quedan visibles. La descarga de la actualización se puede **cancelar** (botón Cancelar, Esc o cerrar la ventana): se detiene al momento, borra el archivo a medias y no vuelve a abrir el instalador ni a repetir el aviso.

## Requisitos

- Windows con Python 3.10+ (probado con 3.15) para ejecutar desde código y para instalar ffmpeg/actualizar yt-dlp bajo demanda.
- **VLC 64 bits instalado** para reproducir audio: `C:\Program Files\VideoLAN\VLC`.
- Dependencias Python (`python -m pip install -r requirements.txt`): `PySide6-Essentials`, `yt-dlp`, `python-vlc`, `requests`, `imageio-ffmpeg` (desarrollo/tests), `mutagen` y los paquetes `winrt-*` del panel multimedia (opcionales). Para los tests de interfaz: `pytest` y `pytest-qt`.
- **Inno Setup 7** solo para compilar el instalador (`build_installer.bat`).

## Cómo ejecutar

- **Instalada**: acceso directo del Escritorio o Menú Inicio.
- **Compilación**: `dist\YMusicDesktop\YMusicDesktop.exe`.
- **Python**: `python run.py`.
- **Oculta en bandeja**: `YMusicDesktop.exe --minimized`.

## Uso

1. Busca por texto o pega una URL de video/playlist; ordena con el desplegable, filtra con **«Ocultar descargadas / favoritas»** y el rango de **duración** (min), y pulsa **Cargar más canciones** (al pie de la lista) para ampliar resultados.
2. Selecciona y pulsa **Reproducir** o doble clic (si está descargada o en caché, suena desde disco).
3. **Añadir a la cola**, **Añadir a playlist**, **★ Favorito**, **Descargar** (Ctrl/Shift para varias). Clic derecho: copiar enlace, abrir en YouTube, añadir a playlist.
4. Barra inferior: ⏮ ▶/⏸ ⏭ 🔀 🔁/🔂, progreso y volumen.
5. **Letra** muestra la letra sincronizada si está disponible; ajusta el desfase con **− / + 0.5 s**, copia la letra o busca otra con «artista - título».
6. El botón **⏱** de la barra inferior programa el temporizador: en X minutos, al terminar la canción o al terminar la cola; el botón **🗗** abre el mini-reproductor flotante.
7. El botón **🎬** (o la entrada **Vídeo** de la barra lateral) activa el modo vídeo y reanuda la canción actual en el mismo punto; el desplegable de la página Vídeo elige la calidad y **♫ Solo audio** vuelve al modo audio.
8. Pestañas **Descargas** (cola + biblioteca offline), **Favoritos** e **Historial**.
9. **Playlists → Exportar…/Importar…** (JSON o M3U).
10. Cerrar la ventana la oculta en la bandeja; salir de verdad desde el menú del icono.

Descargas por defecto en `C:\Users\<usuario>\Music\YMusicDesktop`.

## Cookies y anti-bot

En **Ajustes → Cookies de YouTube** puedes elegir cookies de Edge/Chrome/Firefox o un `cookies.txt`, y activar **«Si YouTube pide anti-bot, reintentar con cookies de Edge/Chrome/Firefox»** (desactivado por defecto). Lo primero sigue siendo desactivar la VPN. Si YouTube cambia, usa **Actualizar yt-dlp** en Ajustes.

El **botón «Asistente…»** de esa misma fila explica cómo exportar `cookies.txt` con una extensión del navegador y **comprueba el archivo** (cabecera Netscape, número de cookies de YouTube y cuántas están caducadas) antes de usarlo.

Si **«Actualizar yt-dlp automáticamente cada 7 días»** está activo, la app lo actualiza en segundo plano al arrancar (sin bloquear la interfaz) y avisa por la bandeja; el cambio se aplica al reiniciar.

## Datos y diagnóstico

En `%APPDATA%\YMusicDesktop\`: `config.json`, `playlists.json`, `downloads.json`, `local.json` (música local), `queue.json`, `favorites.json`, `history.json`, `cache.json`, `cache\`, `ymusic.log`, `pylibs\` (yt-dlp actualizado), `ffmpeg\` (ffmpeg bajo demanda).

## Pruebas

```bat
python -m unittest discover -s tests -v
python -m pytest tests/test_ui.py -q
```

`tests/test_core.py` son las pruebas sin red de lógica y en vivo con VLC; `tests/test_ui.py` son 32 pruebas de interfaz con **pytest-qt** (búsqueda, filtros, cola, playlists, descargas, ajustes, temas, letra, modo vídeo y actualización) que se ejecutan en modo `offscreen`, sin abrir ventanas.

82 pruebas sin red: modelos, configuración, cola persistente, playlists, descargas, URL de video y playlist, orden/paginación, aleatorio/repetir, letras (texto y sincronizadas), ffmpeg, calidad de streaming, bitrate MP3, caché, fallback de cookies, reintento de streaming, teclas multimedia, descargas, inicio con Windows, historial y favoritos, errores de yt-dlp, filtros de resultados, comprobación de `cookies.txt`, autoactualización de yt-dlp, temporizador y desfase de letra, duración total, copia de seguridad ZIP, resumen de descargas, volumen por pasos, resaltado de la canción actual, historial de búsquedas, presets/bandas del ecualizador, lectura de audio local, MIME de canciones arrastradas y límite de descargas simultáneas, **formato y opciones de entrada del modo vídeo**, **descarga y cancelación de la actualización**, y reproducción real de un WAV con VLC.

Validado en vivo: búsqueda y paginación/orden real, playlist real, descarga a caché, streaming con VLC, MP3 con carátula, pausar/cancelar/reintentar descargas, ffmpeg bajo demanda, letras sincronizadas, favoritos/historial, exportar/importar JSON/M3U e instalador.

## Compilar

- **App**: `build_exe.bat` → `dist\YMusicDesktop\YMusicDesktop.exe` (usa `YMusicDesktop.spec`, que excluye los módulos de Qt que no se usan: Quick, Qml, Pdf, OpenGL, Svg, Network, traducciones...).
- **Instalador**: `build_installer.bat` → `installer_output\YMusicDesktop-Setup-0.9.1.exe`.

## Limitaciones conocidas

- Necesita **VLC instalado** para reproducir.
- La primera descarga MP3 instala ffmpeg (requiere Python/pip; si no, formato original).
- La letra depende de lrclib.net.
- El **modo vídeo** usa los formatos progresivos de YouTube (hasta 720p); no descarga ni mezcla pistas con ffmpeg.
- La paginación de búsqueda se basa en `ytsearch` de yt-dlp: al pedir páginas muy profundas pueden aparecer duplicados que se filtran automáticamente.
- Depende de `yt-dlp`; usa **Actualizar yt-dlp** si YouTube cambia.

## Código y versiones

- Repositorio: <https://github.com/ErnestoDev98/ymusic-desktop> (los instaladores se publican en *Releases*).
- La app comprueba la última release desde **Ajustes → Buscar actualizaciones** y ofrece descargar el instalador.
