# YMusic Desktop — Lista de mejoras (backlog)

Versión actual: **0.9.1** · Actualizado: 2026-12-30

Estados: `[ ]` pendiente · `[~]` en curso · `[x]` hecho
Prioridad: **P1** (próxima tanda) · **P2** (media) · **P3** (cuando se pueda)
Esfuerzo: **B** (baja, < 1 h) · **M** (media, unas horas) · **A** (alta, día o más)

---

## A. Búsqueda y descubrimiento

- [x] **M01 · Soporte de URLs de playlist de YouTube** — pegar enlace con `list=…` y añadir toda la lista a la cola o a una playlist (hoy solo carga el video). P1 · Esfuerzo M
- [x] **M02 · Paginación y orden de búsqueda** — botón «Cargar más resultados» (15 → 30 → …) y ordenar por duración o relevancia. P1 · Esfuerzo B-M
- [x] **M03 · Filtros de resultados** — ocultar ya descargadas / favoritas; filtrar por duración mínima/máxima. P2 · Esfuerzo B
- [x] **M04 · Historial de búsquedas** — últimas búsquedas y sugerencias al escribir en el buscador. P3 · Esfuerzo B

## B. Reproducción

- [x] **M05 · Reintento automático de streaming** — si VLC falla al abrir el audio (enlace caducado, fallo de red), resolver de nuevo la URL y reintentar una vez. P1 · Esfuerzo B
- [x] **M06 · Caché temporal de reproducción** — guardar las últimas canciones escuchadas (límite configurable, p. ej. 500 MB) y reproducirlas desde disco si vuelven a sonar. Ahorra datos con conexión inestable. P1 · Esfuerzo M
- [x] **M07 · Mini-reproductor flotante** — ventana compacta siempre visible (título, controles, progreso) además de la bandeja. P2 · Esfuerzo M
- [x] **M08 · Panel multimedia de Windows 11 (SMTC)** — título, carátula y controles en el overlay del sistema; se mantienen los atajos globales actuales. P2 · Esfuerzo M
- [x] **M09 · Ecualizador** — presets de VLC (Normal, Rock, Pop, Voces, Graves) y ajuste manual. P2 · Esfuerzo M
- [x] **M10 · Temporizador de apagado** — detener tras X minutos, al terminar la canción o la cola. P2 · Esfuerzo B
- [x] **M11 · Ajuste fino de letra** — botones −/+ 0.5 s para desfasar la letra, copiar letra y búsqueda manual si lrclib no la encuentra. P2 · Esfuerzo B
- [x] **M29 · Modo vídeo** — página Vídeo y botón 🎬: VLC dibuja el vídeo de la canción actual dentro de la app, con calidad Automática/360p/480p/720p (progresiva), «Solo audio» para volver y reanudación en el mismo punto al cambiar de modo o de calidad. P2 · Esfuerzo M

## C. Biblioteca y organización

- [x] **M12 · Importar música local** — añadir archivos/carpetas propias a una biblioteca local mezclada con las descargas. P2 · Esfuerzo M
- [x] **M13 · Multi-selección y arrastrar a playlist** — selección múltiple en Favoritos/Historial/Playlists y arrastrar canciones desde los resultados a una playlist. P2 · Esfuerzo B-M
- [x] **M14 · Resaltar la canción actual** en cola, playlists y favoritos; mostrar duración total de cola/playlist. P2 · Esfuerzo B
- [x] **M15 · Backup y restauración** — exportar/importar Favoritos e Historial y copia completa de tus datos (playlists, favoritos, historial, ajustes) en un ZIP. P2 · Esfuerzo B

## D. Descargas

- [x] **M16 · Descargas concurrentes configurables** — 1 a 3 descargas a la vez (ajuste). P2 · Esfuerzo M
- [x] **M17 · Reanudar descargas canceladas** — conservar `.part` y continuar en lugar de borrarlo, con opción de descartar. P2 · Esfuerzo M
- [x] **M18 · Aviso al terminar toda la cola de descargas** — notificación de bandeja con el resumen. P3 · Esfuerzo B

## E. Red, cookies y yt-dlp

- [x] **M19 · Auto-fallback de cookies** — si YouTube pide anti-bot y hay cookies configuradas (navegador o archivo), reintentar automáticamente. P1 · Esfuerzo M
- [x] **M20 · Asistente de cookies** — guía paso a paso para exportar `cookies.txt` y comprobación del archivo. P2 · Esfuerzo B
- [x] **M21 · Autoactualización de yt-dlp** — comprobar al iniciar si pasaron X días y actualizar (con opción de desactivar). P2 · Esfuerzo B
- [x] **M22 · Comprobar actualizaciones de la app** — botón «Buscar actualizaciones» contra GitHub Releases (requiere publicar el proyecto). P3 · Esfuerzo M

## F. Interfaz y atajos

- [x] **M23 · Atajos extra** — volumen con `Ctrl+↑/↓` y play/pausa global con `Ctrl+Shift+Space`. P3 · Esfuerzo B
- [x] **M24 · Personalización de interfaz** — tamaño de fuente ajustable y color de acento configurable. P3 · Esfuerzo B-M

## G. Distribución y calidad

- [x] **M25 · Publicar el proyecto en GitHub** — repositorio con historial y releases del instalador (habilita M22 y el respaldo). P2 · Esfuerzo B
- [ ] **M26 · Firmar el instalador y el ejecutable** — reducir avisos de SmartScreen/antivirus (requiere certificado de firma de código, de pago). P3 · Esfuerzo B (coste económico)
- [x] **M27 · Reducir aún más el tamaño** — revisar módulos/plugins de Qt no usados o probar Nuitka. P3 · Esfuerzo A
- [x] **M28 · Pruebas de interfaz automatizadas** — añadir pruebas con `pytest-qt` para búsqueda, cola, playlists, descargas y letras. P3 · Esfuerzo M

---

## Ya implementado (referencia)

- 0.1.0: búsqueda, streaming VLC, cola, playlists, descargas m4a, temas.
- 0.2.0: multi-cuenta no aplica aquí; MP3 con carátula/etiquetas, letras, bandeja, aleatorio/repetir, cola persistente, URL directa, marcas ✔, actualizar yt-dlp, log, atajos y teclas multimedia, reordenar arrastrando, calidad de streaming, cola de descargas con pausa/cancelar/reintentar, instalador e inicio con Windows.
- 0.3.0: letras sincronizadas, Favoritos, Historial, copiar enlace/abrir en YouTube, exportar/importar playlists JSON y M3U, bitrate MP3, reintento automático de descargas, ffmpeg bajo demanda (app más ligera).
- 0.4.0: URLs de playlist, paginación/orden de búsqueda, reintento automático de streaming, caché de reproducción y auto-fallback de cookies.
- 0.5.0: filtros de resultados (ocultar descargadas/favoritas y rango de duración), temporizador de apagado (minutos / fin de canción / fin de cola), ajuste fino de letra (−/+0.5 s, copiar, búsqueda manual), asistente de cookies con comprobación de `cookies.txt` y autoactualización de yt-dlp cada 7 días.
- 0.6.0: mini-reproductor flotante, resaltado de la canción actual y duración total de cola/playlist, copia de seguridad ZIP (exportar/restaurar), aviso al terminar la cola de descargas, `Ctrl+↑/↓` volumen y `Ctrl+Shift+Espacio` global.
- 0.7.0: historial de búsquedas con sugerencias, ecualizador (presets de VLC + 10 bandas manuales), música local en la biblioteca offline, selección múltiple en Favoritos/Historial y arrastrar canciones a una playlist, y 1–3 descargas simultáneas.
- 0.8.0: panel multimedia de Windows (SMTC: título, artista, carátula, tiempo y botones en el overlay del sistema), reanudar descargas canceladas conservando el `.part` (ajuste + limpieza de parciales viejos), color de acento y tamaño de fuente configurables, «Buscar actualizaciones» contra GitHub Releases, instalador más ligero (se excluyen los módulos de Qt que no se usan) y pruebas de interfaz con pytest-qt.
- 0.8.1: el diálogo de Ajustes ahora tiene scroll y se limita al alto de la pantalla, así los botones Guardar/Cancelar siempre quedan visibles; nueva prueba de interfaz que lo comprueba.
- 0.9.0: «Cargar más canciones» al pie de la lista (se oculta si no hay más, con scroll a la primera canción nueva) y modo vídeo (página Vídeo, botón 🎬, calidad progresiva 360p/480p/720p o automática, «Solo audio» y reanudación en el mismo punto). 29 pruebas de interfaz y 79 de lógica.
- 0.9.1: cancelar la descarga de la actualización (botón Cancelar, Esc o cerrar la ventana) la detiene de verdad, borra el archivo a medias y no vuelve a abrir el instalador ni repite el aviso; botón de comprobar bloqueado mientras busca/descarga. 32 pruebas de interfaz y 82 de lógica.

## Próxima tanda sugerida

M26 (firma, requiere certificado) · mejoras nuevas de la lista

