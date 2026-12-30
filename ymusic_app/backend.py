"""Servicios de YMusic Desktop: yt-dlp (búsqueda/audio/descarga) y VLC."""

from __future__ import annotations

import hashlib
import html
import os
import re
import shutil
import subprocess
import sys
import time

import requests

from . import __version__
from .models import Song
from .store import FFMPEG_DIR, YTDLP_DIR, log_event, prepare_external_packages

prepare_external_packages()

try:
    import yt_dlp
except Exception:  # pragma: no cover
    yt_dlp = None

try:
    import vlc
except Exception:  # pragma: no cover
    vlc = None

VIDEO_ID_RE = re.compile(r"^[0-9A-Za-z_-]{11}$")
AUDIO_EXTENSIONS = (
    ".mp3",
    ".m4a",
    ".webm",
    ".flac",
    ".ogg",
    ".opus",
    ".wav",
    ".aac",
    ".wma",
)
EQ_BAND_LABELS = (
    "31 Hz",
    "62 Hz",
    "125 Hz",
    "250 Hz",
    "500 Hz",
    "1 kHz",
    "2 kHz",
    "4 kHz",
    "8 kHz",
    "16 kHz",
)
EQ_PRESETS = (
    ("Desactivado", "off"),
    ("Normal (plano)", "Flat"),
    ("Rock", "Rock"),
    ("Pop", "Pop"),
    ("Voces (Headphones)", "Headphones"),
    ("Graves (Full bass)", "Full bass"),
    ("Dance", "Dance"),
    ("Party", "Party"),
    ("Clásica", "Classical"),
    ("Reggae", "Reggae"),
    ("Techno", "Techno"),
    ("Personalizado", "custom"),
)
AUDIO_FORMAT = "bestaudio[ext=m4a]/bestaudio[ext=webm]/bestaudio"
STREAM_FORMATS = {
    "low": "worstaudio[ext=webm]/worstaudio[ext=m4a]/worstaudio/bestaudio",
    "normal": AUDIO_FORMAT,
    "high": "bestaudio[abr>=160]/bestaudio[ext=webm]/bestaudio[ext=m4a]/bestaudio",
}
VIDEO_QUALITIES = (
    ("auto", "Automática (mejor disponible)"),
    ("360", "360p"),
    ("480", "480p"),
    ("720", "720p"),
)
YT_URL_RE = re.compile(
    r"(?:youtube\.com/(?:watch\?(?:[^\s]*?&)?v=|shorts/|live/|embed/)|youtu\.be/)"
    r"([0-9A-Za-z_-]{11})"
)


class YtMusicError(Exception):
    """Error con mensaje amigable para el usuario."""


class DownloadCancelled(Exception):
    """La descarga fue cancelada por el usuario."""


class _QuietLogger:
    def debug(self, msg):
        pass

    def warning(self, msg):
        pass

    def error(self, msg):
        pass


def parse_youtube_url(text: str) -> str:
    """Si el texto es una URL de YouTube devuelve el enlace canónico del video; si no, ''."""
    text = (text or "").strip()
    if "youtube.com" not in text and "youtu.be" not in text:
        return ""
    m = YT_URL_RE.search(text)
    if m:
        return f"https://www.youtube.com/watch?v={m.group(1)}"
    return ""


def stream_format_for(config: dict | None) -> str:
    quality = str((config or {}).get("stream_quality", "normal")).lower()
    return STREAM_FORMATS.get(quality, STREAM_FORMATS["normal"])


PLAYLIST_URL_RE = re.compile(r"[?&]list=([0-9A-Za-z_-]{10,50})")


def video_format_for(config: dict | None, height: int = 0) -> str:
    """Formato de vídeo **progresivo** (imagen + sonido en el mismo archivo, sin descargar).

    YouTube solo ofrece así 360p/720p (formatos 18 y 22); para calidades mayores
    haría falta descargar y mezclar con ffmpeg, cosa que aquí no se hace.
    """
    try:
        h = int(height or 0)
    except (TypeError, ValueError):
        h = 0
    if h > 0:
        return (
            f"best[height<=?{h}][vcodec!=none][acodec!=none][ext=mp4]"
            f"/best[height<=?{h}][vcodec!=none][acodec!=none]"
            f"/best[height<=?{h}]/best"
        )
    return "best[vcodec!=none][acodec!=none][ext=mp4]/best[vcodec!=none][acodec!=none]/best"


def stream_input_options(video: bool, start_ms: int = 0) -> list[str]:
    """Opciones de entrada de VLC: `:no-video` en audio y `:start-time` para reanudar."""
    options: list[str] = []
    if not video:
        options.append(":no-video")
    try:
        ms = int(start_ms or 0)
    except (TypeError, ValueError):
        ms = 0
    if ms > 0:
        options.append(f":start-time={ms / 1000:.3f}")
    return options


def parse_youtube_playlist_url(text: str) -> str:
    """Devuelve la URL canónica de una playlist si el texto la contiene; si no, ''."""
    text = (text or "").strip()
    if "youtube.com" not in text and "youtu.be" not in text:
        return ""
    m = PLAYLIST_URL_RE.search(text)
    if m:
        return f"https://www.youtube.com/playlist?list={m.group(1)}"
    return ""


def eq_preset_names() -> list[str]:
    """Nombres de los presets de ecualizador del VLC instalado."""
    if vlc is None:
        return []
    try:
        count = int(vlc.libvlc_audio_equalizer_get_preset_count())
    except Exception:
        return []
    names: list[str] = []
    for i in range(count):
        try:
            raw = vlc.libvlc_audio_equalizer_get_preset_name(i)
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8", "replace")
            names.append(str(raw))
        except Exception:
            continue
    return names


def eq_preset_index(name: str) -> int:
    """Índice del preset de VLC por nombre (sin distinguir mayúsculas); -1 si no existe."""
    target = str(name or "").strip().lower()
    if not target:
        return -1
    for i, preset in enumerate(eq_preset_names()):
        if preset.lower() == target:
            return i
    return -1


def eq_preset_bands(name: str) -> list[float]:
    """Amplificación por banda (dB) de un preset de VLC; lista vacía si no existe."""
    if vlc is None:
        return []
    index = eq_preset_index(name)
    if index < 0:
        return []
    try:
        eq = vlc.libvlc_audio_equalizer_new_from_preset(index)
        count = int(vlc.libvlc_audio_equalizer_get_band_count())
        return [round(float(eq.get_amp_at_index(band)), 1) for band in range(count)]
    except Exception:
        return []


def read_local_audio(path: str) -> dict | None:
    """Lee etiquetas y duración de un archivo de audio local con mutagen.

    Devuelve un dict listo para la biblioteca local, o None si no es un audio válido.
    """
    ext = os.path.splitext(path)[1].lower()
    if ext not in AUDIO_EXTENSIONS or not os.path.isfile(path):
        return None
    title = ""
    artist = ""
    duration = 0
    try:
        from mutagen import File as MutagenFile

        audio = MutagenFile(path, easy=True)
        if audio is not None:
            tags = audio.tags or {}
            try:
                value = tags.get("title")
                title = str(value[0]).strip() if value else ""
            except Exception:
                title = ""
            try:
                value = tags.get("artist")
                artist = str(value[0]).strip() if value else ""
            except Exception:
                artist = ""
            info = getattr(audio, "info", None)
            if info is not None:
                duration = int(getattr(info, "length", 0) or 0)
    except Exception:
        pass
    if not title:
        title = os.path.splitext(os.path.basename(path))[0]
    ident = "local:" + hashlib.md5(path.lower().encode("utf-8", "replace")).hexdigest()[:11]
    return {
        "id": ident,
        "title": title,
        "channel": artist,
        "duration": duration,
        "thumbnail": "",
        "url": "",
        "local_path": path,
    }


def scan_audio_files(folder: str, recursive: bool = True) -> list[str]:
    """Devuelve los archivos de audio de una carpeta (o de sus subcarpetas)."""
    found: list[str] = []
    if not folder or not os.path.isdir(folder):
        return found
    try:
        if recursive:
            for root, _dirs, files in os.walk(folder):
                for name in sorted(files):
                    if os.path.splitext(name)[1].lower() in AUDIO_EXTENSIONS:
                        found.append(os.path.join(root, name))
        else:
            for name in sorted(os.listdir(folder)):
                path = os.path.join(folder, name)
                if os.path.isfile(path) and os.path.splitext(name)[1].lower() in AUDIO_EXTENSIONS:
                    found.append(path)
    except OSError:
        pass
    return found


def ytdlp_version() -> str:
    if yt_dlp is None:
        return "no instalado"
    return str(getattr(getattr(yt_dlp, "version", None), "__version__", "desconocida"))


def clean_track_title(title: str) -> str:
    """Quita adornos típicos de YouTube para buscar la letra."""
    text = html.unescape(title or "")
    text = re.sub(r"\((?:official|video|audio|lyrics?|lyric video|visualizer|mv|hd|4k|en vivo|live)[^)]*\)", " ", text, flags=re.I)
    text = re.sub(r"\[[^\]]*\]", " ", text)
    text = text.split("|")[0]
    text = re.sub(r"\s+", " ", text).strip(" -–—")
    return text


def _parse_lrc(text: str) -> list[tuple[float, str]]:
    """Convierte letra sincronizada LRC en [(segundos, línea), ...]."""
    result: list[tuple[float, str]] = []
    if not text:
        return result
    time_re = re.compile(r"\[(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?\]")
    for line in str(text).splitlines():
        matches = time_re.findall(line)
        if not matches:
            continue
        lyric = time_re.sub("", line).strip()
        if not lyric:
            continue
        for mm, ss, frac in matches:
            frac_val = int(frac) / (10 ** len(frac)) if frac else 0.0
            result.append((int(mm) * 60 + int(ss) + frac_val, lyric))
    result.sort(key=lambda item: item[0])
    return result


def fetch_lyrics_data(title: str, channel: str = "", timeout: float = 15.0) -> dict:
    """Busca la letra en lrclib.net. Devuelve {'plain': str, 'synced': [(seg, línea), ...]}."""
    query = (clean_track_title(title) + " " + (channel or "")).strip()
    if not query:
        raise YtMusicError("No hay canción para buscar la letra.")
    headers = {"User-Agent": f"YMusicDesktop/{__version__} (reproductor personal)"}
    try:
        r = requests.get(
            "https://lrclib.net/api/search",
            params={"q": query},
            headers=headers,
            timeout=timeout,
        )
        r.raise_for_status()
        data = r.json()
    except Exception as exc:  # noqa: BLE001
        log_event("fetch_lyrics: " + repr(exc))
        raise YtMusicError("No se pudo consultar la letra: " + str(exc)[:120]) from exc
    if not isinstance(data, list) or not data:
        raise YtMusicError("No se encontró la letra de esta canción.")
    best_plain = ""
    for item in data:
        plain = str(item.get("plainLyrics") or "").strip()
        synced = _parse_lrc(str(item.get("syncedLyrics") or ""))
        if synced:
            if not plain:
                plain = "\n".join(line for _, line in synced if line).strip()
            return {"plain": plain, "synced": synced}
        if plain and not best_plain:
            best_plain = plain
    if best_plain:
        return {"plain": best_plain, "synced": []}
    raise YtMusicError("No se encontró la letra de esta canción.")


def fetch_lyrics(title: str, channel: str = "", timeout: float = 15.0) -> str:
    """Versión simple: devuelve solo el texto de la letra."""
    data = fetch_lyrics_data(title, channel, timeout)
    return str(data.get("plain") or "")

def ffmpeg_location() -> str:
    """ffmpeg del sistema, el instalado por la app o el del entorno de desarrollo."""
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    managed = os.path.join(FFMPEG_DIR, "ffmpeg.exe")
    if os.path.isfile(managed):
        return managed
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return ""


def ensure_ffmpeg(progress_cb=None) -> str:
    """Devuelve ffmpeg; si falta, lo instala una sola vez con pip (imageio-ffmpeg)."""
    exe = ffmpeg_location()
    if exe:
        return exe
    if progress_cb is not None:
        try:
            progress_cb(0, "Instalando ffmpeg (solo la primera vez)")
        except Exception:
            pass
    candidates = _find_pip_python()
    if not candidates:
        raise YtMusicError(
            "No se encontró ffmpeg ni Python/pip para instalarlo. Instala ffmpeg o elige "
            "formato original en Ajustes."
        )
    temp_dir = FFMPEG_DIR + "_tmp"
    shutil.rmtree(temp_dir, ignore_errors=True)
    os.makedirs(temp_dir, exist_ok=True)
    last_error = ""
    for base in candidates:
        cmd = base + [
            "install",
            "--upgrade",
            "--disable-pip-version-check",
            "--target",
            temp_dir,
            "imageio-ffmpeg",
        ]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=300,
                errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception as exc:  # noqa: BLE001
            last_error = str(exc)
            continue
        if proc.returncode != 0:
            last_error = ((proc.stdout or "") + "\n" + (proc.stderr or ""))[-400:]
            continue
        found = ""
        for root, _dirs, files in os.walk(temp_dir):
            for fname in files:
                if fname.lower().startswith("ffmpeg") and fname.lower().endswith(".exe"):
                    found = os.path.join(root, fname)
                    break
            if found:
                break
        if found:
            os.makedirs(FFMPEG_DIR, exist_ok=True)
            target = os.path.join(FFMPEG_DIR, "ffmpeg.exe")
            try:
                shutil.copy2(found, target)
            except OSError as exc:
                last_error = str(exc)
                break
            shutil.rmtree(temp_dir, ignore_errors=True)
            log_event("ffmpeg instalado en " + target)
            return target
        last_error = "no se encontró ffmpeg.exe dentro del paquete descargado"
    shutil.rmtree(temp_dir, ignore_errors=True)
    log_event("ensure_ffmpeg falló: " + str(last_error)[-300:])
    raise YtMusicError("No se pudo instalar ffmpeg para MP3: " + str(last_error)[:200])

def friendly_error(exc) -> str:
    """Traduce los errores típicos de yt-dlp a mensajes claros en español."""
    text = str(exc) or exc.__class__.__name__
    low = text.lower()

    if "sign in to confirm" in low or "not a bot" in low:
        return (
            "YouTube pide verificación anti-bot en esta conexión. "
            "Prueba: 1) desactiva la VPN y reintenta; 2) en Ajustes elige cookies "
            "de tu navegador (ciérralo antes) o un archivo cookies.txt."
        )
    if "could not copy" in low and "cookie" in low:
        return (
            "No se pudo leer la base de cookies del navegador. Ciérralo por completo "
            "y vuelve a intentar, o exporta un cookies.txt y selecciónalo en Ajustes."
        )
    if "failed to decrypt" in low and ("dpapi" in low or "cookie" in low):
        return (
            "Windows no permitió descifrar las cookies de ese navegador. "
            "Usa un archivo cookies.txt en Ajustes."
        )
    if "cookies" in low and ("could not find" in low or "no such file" in low):
        return "No se encontraron las cookies indicadas en Ajustes."
    if "video unavailable" in low:
        return "El video no está disponible en YouTube."
    if "private video" in low or "members-only" in low or "join this channel" in low:
        return "El video es privado o solo para miembros del canal."
    if "confirm your age" in low or "age-restricted" in low:
        return "El video tiene restricción de edad; necesita cookies de una cuenta."
    if "timed out" in low or "timeout" in low:
        return "Tiempo de espera agotado. Revisa tu conexión e inténtalo de nuevo."
    if (
        "unable to download webpage" in low
        or "failed to resolve" in low
        or "network" in low
        or "connection" in low
    ):
        return "No se pudo conectar con YouTube. Revisa tu conexión."
    if "unsupported url" in low:
        return "La URL no es válida para YouTube."
    clean = re.sub(r"^ERROR:\s*", "", text.strip())
    clean = clean.splitlines()[0] if clean else text
    return clean[:300]


def apply_cookies(opts: dict, config: dict | None) -> None:
    """Añade a las opciones de yt-dlp la fuente de cookies configurada."""
    cfg = config or {}
    mode = str(cfg.get("cookies_mode") or "none").lower()
    if mode in ("edge", "chrome", "firefox"):
        opts["cookiesfrombrowser"] = (mode,)
    elif mode == "file":
        cookies_file = str(cfg.get("cookies_file") or "").strip()
        if cookies_file and os.path.isfile(cookies_file):
            opts["cookiefile"] = cookies_file


def check_cookies_file(path: str) -> tuple[bool, str]:
    """Comprueba un cookies.txt en formato Netscape. Devuelve (ok, mensaje amigable)."""
    path = (path or "").strip()
    if not path:
        return False, "No se indicó ningún archivo de cookies."
    if not os.path.isfile(path):
        return False, "El archivo no existe: " + path
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fp:
            lines = fp.read(400_000).splitlines()
    except OSError as exc:
        return False, "No se pudo leer el archivo: " + str(exc)[:120]
    header_ok = any(
        "# netscape http cookie file" in line.lower() or "# http cookie file" in line.lower()
        for line in lines[:5]
    )
    total = 0
    youtube = 0
    expired = 0
    now = time.time()
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 7:
            continue
        total += 1
        domain = parts[0].lower()
        if "youtube.com" in domain or "google.com" in domain:
            youtube += 1
            try:
                expiry = int(float(parts[4]))
                if expiry and expiry < now:
                    expired += 1
            except (TypeError, ValueError):
                pass
    if total == 0:
        return (
            False,
            "El archivo no contiene cookies en formato Netscape "
            "(cabecera «# Netscape HTTP Cookie File» y columnas separadas por tabuladores).",
        )
    if youtube == 0:
        return (
            False,
            f"El archivo tiene {total} cookie(s), pero ninguna de youtube.com/google.com. "
            "Abre youtube.com en el navegador iniciando sesión y vuelve a exportarlas.",
        )
    message = f"{total} cookie(s), {youtube} de YouTube"
    if expired:
        message += f" ({expired} caducadas)"
    if not header_ok:
        message += ". Aviso: falta la cabecera Netscape; yt-dlp podría rechazarlo."
        return True, message
    return True, message + ". El archivo parece correcto."


def _base_opts(config: dict | None) -> dict:
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "logger": _QuietLogger(),
        "socket_timeout": 20,
    }
    apply_cookies(opts, config)
    return opts


def _browser_has_profile(browser: str) -> bool:
    local = os.environ.get("LOCALAPPDATA", "")
    appdata = os.environ.get("APPDATA", "")
    paths = {
        "edge": os.path.join(local, "Microsoft", "Edge", "User Data"),
        "chrome": os.path.join(local, "Google", "Chrome", "User Data"),
        "firefox": os.path.join(appdata, "Mozilla", "Firefox", "Profiles"),
    }
    path = paths.get(browser, "")
    return bool(path and os.path.isdir(path))


def _is_antibot_error(exc) -> bool:
    low = str(exc).lower()
    return (
        "sign in to confirm" in low
        or "not a bot" in low
        or ("could not copy" in low and "cookie" in low)
        or ("failed to decrypt" in low and ("dpapi" in low or "cookie" in low))
    )


def _cookie_configs(config: dict | None) -> list[dict]:
    """Configuración original + alternativas de navegador si el auto-fallback está activo."""
    base = dict(config or {})
    configs = [base]
    if str(base.get("cookies_mode") or "none").lower() != "none":
        return configs
    if not bool(base.get("cookies_autofallback", False)):
        return configs
    for browser in ("edge", "chrome", "firefox"):
        if _browser_has_profile(browser):
            alt = dict(base)
            alt["cookies_mode"] = browser
            configs.append(alt)
    return configs


def sort_songs(songs: list[Song], sort_by: str) -> list[Song]:
    if sort_by == "duration":
        return sorted(songs, key=lambda x: (x.duration <= 0, x.duration))
    if sort_by == "duration_desc":
        return sorted(songs, key=lambda x: -int(x.duration or 0))
    return list(songs)


def filter_songs(
    songs: list[Song],
    hidden_ids=(),
    min_duration: int = 0,
    max_duration: int = 0,
) -> list[Song]:
    """Filtra resultados: oculta los ids indicados y aplica límites de duración (segundos).

    Un límite en 0 significa «sin límite». Si hay algún filtro de duración activo, las
    canciones con duración desconocida (0) se descartan.
    """
    hidden = {str(x) for x in (hidden_ids or ())}
    min_s = max(0, int(min_duration or 0))
    max_s = max(0, int(max_duration or 0))
    result: list[Song] = []
    for song in songs:
        if str(song.id) in hidden:
            continue
        duration = int(song.duration or 0)
        if min_s or max_s:
            if duration <= 0 or duration < min_s or (max_s and duration > max_s):
                continue
        result.append(song)
    return result


def _require_ytdlp() -> None:
    if yt_dlp is None:
        raise YtMusicError(
            "yt-dlp no está instalado. Ejecuta: python -m pip install -r requirements.txt"
        )


def search_youtube(
    query: str,
    limit: int = 15,
    config: dict | None = None,
    offset: int = 0,
    sort_by: str = "relevance",
) -> list[Song]:
    """Busca en YouTube; admite paginación (offset/limit) y orden por duración."""
    _require_ytdlp()
    query = (query or "").strip()
    if not query:
        return []
    limit = max(1, int(limit))
    offset = max(0, int(offset))
    fetch_n = min(100, max(limit + offset, 30))
    info = None
    last_exc = None
    for cfg in _cookie_configs(config):
        opts = _base_opts(cfg)
        opts.update(
            {
                "skip_download": True,
                "extract_flat": "in_playlist",
                "default_search": "ytsearch",
            }
        )
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(f"ytsearch{fetch_n}:{query}", download=False)
            last_exc = None
            break
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if _is_antibot_error(exc):
                log_event("search_youtube anti-bot; probando siguiente fuente de cookies")
                continue
            log_event("search_youtube: " + repr(exc))
            raise YtMusicError(friendly_error(exc)) from exc
    if info is None:
        log_event("search_youtube: " + repr(last_exc))
        raise YtMusicError(friendly_error(last_exc)) from last_exc

    all_songs: list[Song] = []
    seen: set[str] = set()
    for entry in (info or {}).get("entries") or []:
        if not entry:
            continue
        vid = str(entry.get("id") or "")
        if not VIDEO_ID_RE.match(vid) or vid in seen:
            continue
        if entry.get("duration") is None and entry.get("live_status") is None:
            continue
        seen.add(vid)
        duration = 0
        try:
            duration = int(entry.get("duration") or 0)
        except (TypeError, ValueError):
            duration = 0
        thumbs = entry.get("thumbnails") or []
        thumb = str(thumbs[-1].get("url") or "") if thumbs else ""
        all_songs.append(
            Song(
                id=vid,
                title=str(entry.get("title") or vid).strip(),
                channel=str(entry.get("uploader") or entry.get("channel") or "").strip(),
                duration=duration,
                thumbnail=thumb,
            )
        )
    all_songs = sort_songs(all_songs, sort_by)
    return all_songs[offset : offset + limit]


def fetch_playlist(url: str, limit: int = 50, config: dict | None = None) -> list[Song]:
    """Carga las canciones de una playlist de YouTube (hasta `limit`)."""
    _require_ytdlp()
    info = None
    last_exc = None
    for cfg in _cookie_configs(config):
        opts = _base_opts(cfg)
        opts.update(
            {
                "skip_download": True,
                "extract_flat": "in_playlist",
                "noplaylist": False,
                "playlistend": int(limit),
                "ignoreerrors": True,
            }
        )
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
            last_exc = None
            break
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if _is_antibot_error(exc):
                log_event("fetch_playlist anti-bot; probando siguiente fuente de cookies")
                continue
            log_event("fetch_playlist: " + repr(exc))
            raise YtMusicError(friendly_error(exc)) from exc
    if info is None:
        log_event("fetch_playlist: " + repr(last_exc))
        raise YtMusicError(friendly_error(last_exc)) from last_exc

    songs: list[Song] = []
    seen: set[str] = set()
    for entry in (info or {}).get("entries") or []:
        if not entry:
            continue
        vid = str(entry.get("id") or "")
        if not VIDEO_ID_RE.match(vid) or vid in seen:
            continue
        seen.add(vid)
        duration = 0
        try:
            duration = int(entry.get("duration") or 0)
        except (TypeError, ValueError):
            duration = 0
        thumbs = entry.get("thumbnails") or []
        thumb = str(thumbs[-1].get("url") or "") if thumbs else ""
        songs.append(
            Song(
                id=vid,
                title=str(entry.get("title") or vid).strip(),
                channel=str(entry.get("uploader") or entry.get("channel") or "").strip(),
                duration=duration,
                thumbnail=thumb,
            )
        )
        if len(songs) >= int(limit):
            break
    return songs


def get_song_info(url: str, config: dict | None = None) -> Song:
    """Obtiene los metadatos de un video a partir de su URL de YouTube."""
    _require_ytdlp()
    info = None
    last_exc = None
    for cfg in _cookie_configs(config):
        opts = _base_opts(cfg)
        opts.update({"skip_download": True})
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
            last_exc = None
            break
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if _is_antibot_error(exc):
                log_event("get_song_info anti-bot; probando siguiente fuente de cookies")
                continue
            log_event("get_song_info: " + repr(exc))
            raise YtMusicError(friendly_error(exc)) from exc
    if info is None:
        log_event("get_song_info: " + repr(last_exc))
        raise YtMusicError(friendly_error(last_exc)) from last_exc
    if not info:
        raise YtMusicError("No se obtuvo información del video.")
    if info.get("entries"):
        entries = [e for e in info["entries"] if e]
        if entries:
            info = entries[0]
    vid = str(info.get("id") or "")
    if not vid:
        raise YtMusicError("La URL no parece ser de un video de YouTube.")
    duration = 0
    try:
        duration = int(info.get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0
    thumb = str(info.get("thumbnail") or "")
    if not thumb:
        thumbs = info.get("thumbnails") or []
        if thumbs:
            thumb = str(thumbs[-1].get("url") or "")
    return Song(
        id=vid,
        title=str(info.get("title") or vid).strip(),
        channel=str(info.get("uploader") or info.get("channel") or "").strip(),
        duration=duration,
        thumbnail=thumb,
    )


def resolve_stream(
    song: Song,
    config: dict | None = None,
    video: bool = False,
    video_height: int = 0,
) -> tuple[str, dict]:
    """Obtiene la URL directa del audio (o del vídeo) y cabeceras HTTP para VLC."""
    _require_ytdlp()
    url = song.url or f"https://www.youtube.com/watch?v={song.id}"
    info = None
    last_exc = None
    for cfg in _cookie_configs(config):
        opts = _base_opts(cfg)
        fmt = video_format_for(cfg, video_height) if video else stream_format_for(cfg)
        opts.update({"skip_download": True, "format": fmt})
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
            last_exc = None
            break
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if _is_antibot_error(exc):
                log_event("resolve_stream anti-bot; probando siguiente fuente de cookies")
                continue
            log_event("resolve_stream: " + repr(exc))
            raise YtMusicError(friendly_error(exc)) from exc
    if info is None:
        log_event("resolve_stream: " + repr(last_exc))
        raise YtMusicError(friendly_error(last_exc)) from last_exc
    direct = (info or {}).get("url")
    if not direct:
        que = "vídeo" if video else "audio"
        raise YtMusicError(f"YouTube no devolvió un enlace de {que} para esta canción.")
    headers = info.get("http_headers") or {}
    return str(direct), dict(headers)


PARTIAL_SUFFIXES = (".part", ".ytdl", ".temp", ".part-frag")
THUMB_SUFFIXES = (".jpg", ".webp", ".png", ".jpeg")


def _cleanup_partial(song_id: str, dest_dir: str, keep_partial: bool = False) -> None:
    """Limpia los temporales de una descarga cancelada.

    Con ``keep_partial`` se conserva el ``.part`` (y su ``.ytdl``) para poder
    reanudar la descarga más tarde; solo se borran las miniaturas descargadas.
    """
    try:
        for name in os.listdir(dest_dir):
            if f"[{song_id}]" not in name:
                continue
            low = name.lower()
            is_image = low.endswith(THUMB_SUFFIXES)
            is_partial = low.endswith(PARTIAL_SUFFIXES) or ".part-frag" in low
            if keep_partial and not is_image:
                continue
            if not (is_image or is_partial):
                continue
            try:
                os.remove(os.path.join(dest_dir, name))
            except OSError:
                pass
    except OSError:
        pass


def partial_file_for(song_id: str, dest_dir: str) -> str:
    """Devuelve la ruta del ``.part`` de una canción si quedó a medias."""
    try:
        for name in os.listdir(dest_dir):
            if f"[{song_id}]" in name and name.lower().endswith(".part"):
                return os.path.join(dest_dir, name)
    except OSError:
        pass
    return ""


def partial_size_mb(song_id: str, dest_dir: str) -> float:
    """Tamaño en MB de la descarga parcial conservada (0 si no hay)."""
    path = partial_file_for(song_id, dest_dir)
    if not path:
        return 0.0
    try:
        return round(os.path.getsize(path) / (1024 * 1024), 1)
    except OSError:
        return 0.0


def discard_partial(song_id: str, dest_dir: str) -> bool:
    """Borra la descarga parcial de una canción. Devuelve True si borró algo."""
    if not partial_file_for(song_id, dest_dir):
        return False
    _cleanup_partial(song_id, dest_dir, keep_partial=False)
    return True


def prune_partial_files(dest_dir: str, max_age_days: int = 7) -> int:
    """Borra los ``.part`` huérfanos con más de ``max_age_days`` días."""
    removed = 0
    try:
        limit = time.time() - max_age_days * 86400
        for name in os.listdir(dest_dir):
            low = name.lower()
            if not (low.endswith(PARTIAL_SUFFIXES) or ".part-frag" in low):
                continue
            path = os.path.join(dest_dir, name)
            try:
                if os.path.getmtime(path) < limit:
                    os.remove(path)
                    removed += 1
            except OSError:
                pass
    except OSError:
        pass
    return removed


def download_audio(
    song: Song,
    dest_dir: str,
    config: dict | None = None,
    progress_cb=None,
    cancel_event=None,
    pause_event=None,
    keep_partial: bool = True,
) -> str:
    """Descarga el audio (MP3 con carátula o m4a/webm) y devuelve la ruta del archivo.

    Si se cancela y ``keep_partial`` es True, el ``.part`` se conserva para
    reanudar la descarga en el siguiente intento.
    """
    _require_ytdlp()
    os.makedirs(dest_dir, exist_ok=True)
    url = song.url or f"https://www.youtube.com/watch?v={song.id}"

    def hook(data: dict) -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise DownloadCancelled()
        if pause_event is not None:
            while not pause_event.is_set():
                if cancel_event is not None and cancel_event.is_set():
                    raise DownloadCancelled()
                time.sleep(0.15)
        if progress_cb is None:
            return
        try:
            status = data.get("status")
            if status == "downloading":
                total = data.get("total_bytes") or data.get("total_bytes_estimate") or 0
                done = data.get("downloaded_bytes") or 0
                percent = int(done * 100 / total) if total else 0
                progress_cb(max(0, min(99, percent)), "Descargando")
            elif status == "finished":
                progress_cb(100, "Procesando")
        except DownloadCancelled:
            raise
        except Exception:
            pass

    use_mp3 = str((config or {}).get("download_format", "mp3")).lower() == "mp3"
    ffmpeg = ""
    if use_mp3:
        ffmpeg = ensure_ffmpeg(progress_cb)
    bitrate = str((config or {}).get("mp3_bitrate", "192"))
    if bitrate not in ("128", "192", "320"):
        bitrate = "192"
    info = None
    last_exc = None
    filepath = ""
    for cfg in _cookie_configs(config):
        opts = _base_opts(cfg)
        opts.update(
            {
                "skip_download": False,
                "format": "bestaudio/best" if use_mp3 else AUDIO_FORMAT,
                "outtmpl": os.path.join(dest_dir, "%(title)s [%(id)s].%(ext)s"),
                "windowsfilenames": True,
                "progress_hooks": [hook],
                # No forzar sobreescritura: así yt-dlp reanuda el .part pendiente.
                "overwrites": False,
                "continuedl": True,
            }
        )
        if use_mp3:
            opts.update(
                {
                    "writethumbnail": True,
                    "ffmpeg_location": ffmpeg,
                    "postprocessors": [
                        {
                            "key": "FFmpegExtractAudio",
                            "preferredcodec": "mp3",
                            "preferredquality": bitrate,
                        },
                        {"key": "FFmpegMetadata", "add_metadata": True},
                        {"key": "EmbedThumbnail", "already_have_thumbnail": False},
                    ],
                }
            )
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
                filepath = ""
                requested = (info or {}).get("requested_downloads") or []
                if requested and requested[0].get("filepath"):
                    filepath = requested[0]["filepath"]
                if not filepath:
                    try:
                        filepath = ydl.prepare_filename(info)
                    except Exception:
                        filepath = ""
            last_exc = None
            break
        except DownloadCancelled:
            _cleanup_partial(song.id, dest_dir, keep_partial=keep_partial)
            raise
        except Exception as exc:  # noqa: BLE001
            if (cancel_event is not None and cancel_event.is_set()) or "DownloadCancelled" in repr(exc):
                _cleanup_partial(song.id, dest_dir, keep_partial=keep_partial)
                raise DownloadCancelled("Descarga cancelada") from exc
            last_exc = exc
            if _is_antibot_error(exc):
                log_event("download_audio anti-bot; probando siguiente fuente de cookies")
                continue
            log_event("download_audio: " + repr(exc))
            raise YtMusicError(friendly_error(exc)) from exc
    if info is None:
        log_event("download_audio: " + repr(last_exc))
        raise YtMusicError(friendly_error(last_exc)) from last_exc

    if use_mp3:
        candidates = []
        try:
            for name in os.listdir(dest_dir):
                if f"[{song.id}]" in name and name.lower().endswith(".mp3"):
                    path = os.path.join(dest_dir, name)
                    candidates.append((os.path.getmtime(path), path))
        except OSError:
            pass
        if candidates:
            filepath = max(candidates)[1]

    if filepath and os.path.isfile(filepath):
        if progress_cb:
            progress_cb(100, "Listo")
        return filepath
    raise YtMusicError("La descarga terminó pero no se encontró el archivo de audio.")


def download_to_cache(song: Song, cache_dir: str, config: dict | None = None) -> str:
    """Descarga solo el audio a la carpeta de caché para reproducirlo después sin datos."""
    _require_ytdlp()
    os.makedirs(cache_dir, exist_ok=True)
    url = song.url or f"https://www.youtube.com/watch?v={song.id}"
    last_exc = None
    for cfg in _cookie_configs(config):
        opts = _base_opts(cfg)
        opts.update(
            {
                "skip_download": False,
                "format": AUDIO_FORMAT,
                "outtmpl": os.path.join(cache_dir, "%(id)s.%(ext)s"),
                "windowsfilenames": True,
                "overwrites": True,
            }
        )
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
                filepath = ""
                requested = (info or {}).get("requested_downloads") or []
                if requested and requested[0].get("filepath"):
                    filepath = requested[0]["filepath"]
                if not filepath:
                    try:
                        filepath = ydl.prepare_filename(info)
                    except Exception:
                        filepath = ""
            if filepath and os.path.isfile(filepath):
                return filepath
            last_exc = Exception("No se encontró el archivo de caché")
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if _is_antibot_error(exc):
                log_event("download_to_cache anti-bot; probando siguiente fuente de cookies")
                continue
            log_event("download_to_cache: " + repr(exc))
            raise YtMusicError(friendly_error(exc)) from exc
    log_event("download_to_cache falló: " + repr(last_exc))
    if last_exc is not None:
        raise YtMusicError(friendly_error(last_exc)) from last_exc
    raise YtMusicError("No se pudo guardar la canción en la caché.")


# ---------------------------------------------------------------------------
# Actualización de yt-dlp (sin reconstruir el .exe)
# ---------------------------------------------------------------------------

def _find_pip_python() -> list[list[str]]:
    candidates: list[list[str]] = []
    if not getattr(sys, "frozen", False):
        if sys.executable:
            candidates.append([sys.executable, "-m", "pip"])
        return candidates
    for name in ("python", "python3"):
        exe = shutil.which(name)
        if exe:
            candidates.append([exe, "-m", "pip"])
    py_launcher = shutil.which("py")
    if py_launcher:
        candidates.append([py_launcher, "-3", "-m", "pip"])
    return candidates


def _py_version_file(dir_path: str) -> str:
    try:
        path = os.path.join(dir_path, "yt_dlp", "version.py")
        with open(path, "r", encoding="utf-8") as fp:
            text = fp.read()
        m = re.search(r"__version__\s*=\s*['\"]([^'\"]+)", text)
        return m.group(1) if m else ""
    except OSError:
        return ""


YTDLP_UPDATE_INTERVAL_DAYS = 7


def needs_ytdlp_update(config: dict | None, now: float | None = None) -> bool:
    """True si toca actualizar yt-dlp: está activado y nunca se hizo o pasaron 7 días."""
    cfg = config or {}
    if not bool(cfg.get("auto_update_ytdlp", True)):
        return False
    try:
        last = float(cfg.get("last_ytdlp_update", 0) or 0)
    except (TypeError, ValueError):
        last = 0.0
    current = time.time() if now is None else float(now)
    if last <= 0:
        return True
    return (current - last) >= YTDLP_UPDATE_INTERVAL_DAYS * 86400


def update_ytdlp() -> tuple[bool, str]:
    """Instala la última versión de yt-dlp en %APPDATA%\\YMusicDesktop\\pylibs."""
    candidates = _find_pip_python()
    if not candidates:
        return (
            False,
            "No se encontró Python con pip en el sistema para actualizar yt-dlp. "
            "Instala Python o actualiza YMusic Desktop a una versión más reciente.",
        )
    new_dir = YTDLP_DIR + "_new"
    old_dir = YTDLP_DIR + "_old"
    shutil.rmtree(new_dir, ignore_errors=True)
    os.makedirs(new_dir, exist_ok=True)
    last_output = ""
    for base in candidates:
        cmd = base + [
            "install",
            "--upgrade",
            "--disable-pip-version-check",
            "--target",
            new_dir,
            "yt-dlp",
        ]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=240,
                errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception as exc:  # noqa: BLE001
            last_output = str(exc)
            continue
        output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        last_output = output[-600:]
        if proc.returncode == 0 and os.path.isdir(os.path.join(new_dir, "yt_dlp")):
            version = _py_version_file(new_dir)
            try:
                shutil.rmtree(old_dir, ignore_errors=True)
                if os.path.isdir(YTDLP_DIR):
                    try:
                        os.rename(YTDLP_DIR, old_dir)
                    except OSError:
                        shutil.rmtree(YTDLP_DIR, ignore_errors=True)
                try:
                    os.rename(new_dir, YTDLP_DIR)
                except OSError:
                    shutil.copytree(new_dir, YTDLP_DIR, dirs_exist_ok=True)
                    shutil.rmtree(new_dir, ignore_errors=True)
                shutil.rmtree(old_dir, ignore_errors=True)
            except OSError as exc:
                log_event("update_ytdlp swap error: " + repr(exc))
                return False, "yt-dlp se descargó pero no se pudo guardar: " + str(exc)
            log_event(f"yt-dlp actualizado a {version or '?'} en {YTDLP_DIR}")
            detail = f" (versión {version})" if version else ""
            return (
                True,
                "yt-dlp se actualizó correctamente" + detail + ".\n"
                "Cierra y vuelve a abrir YMusic Desktop para usar la nueva versión.",
            )
    log_event("update_ytdlp falló: " + " ".join(last_output.split()))
    return False, "No se pudo actualizar yt-dlp:\n" + (last_output or "error desconocido")


# ---------------------------------------------------------------------------
# Actualizaciones de la propia aplicación (GitHub Releases)
# ---------------------------------------------------------------------------

APP_REPO = "ErnestoDev98/ymusic-desktop"
APP_RELEASES_URL = f"https://api.github.com/repos/{APP_REPO}/releases/latest"


def parse_version(text: str) -> tuple[int, ...]:
    """Convierte "v0.8.0" o "0.8" en (0, 8, 0) para comparar versiones."""
    nums: list[int] = []
    for part in re.findall(r"\d+", str(text or "")):
        try:
            nums.append(int(part))
        except ValueError:
            nums.append(0)
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums[:3])


def is_newer_version(latest: str, current: str) -> bool:
    """True si la versión remota es más reciente que la local."""
    return parse_version(latest) > parse_version(current)


def check_app_update(timeout: float = 8.0) -> dict:
    """Consulta la última release de GitHub.

    Devuelve {'ok', 'version', 'url', 'page', 'notes', 'available', 'error'}.
    """
    result = {
        "ok": False,
        "version": "",
        "url": "",
        "page": "",
        "notes": "",
        "available": False,
        "error": "",
    }
    try:
        resp = requests.get(
            APP_RELEASES_URL,
            timeout=timeout,
            headers={
                "User-Agent": f"YMusicDesktop/{__version__}",
                "Accept": "application/vnd.github+json",
            },
        )
    except Exception as exc:  # noqa: BLE001
        result["error"] = f"No se pudo conectar con GitHub: {exc}"
        return result
    if resp.status_code == 404:
        result["error"] = "El repositorio aún no tiene ninguna versión publicada."
        return result
    if resp.status_code == 403:
        result["error"] = "GitHub limitó las peticiones. Inténtalo más tarde."
        return result
    if resp.status_code >= 400:
        result["error"] = f"GitHub respondió con un error ({resp.status_code})."
        return result
    try:
        data = resp.json()
    except ValueError:
        result["error"] = "GitHub devolvió una respuesta que no se pudo leer."
        return result
    tag = str(data.get("tag_name") or "").lstrip("vV")
    result["version"] = tag
    result["page"] = str(data.get("html_url") or "")
    result["notes"] = str(data.get("body") or "")[:1500]
    for asset in data.get("assets") or []:
        name = str(asset.get("name") or "")
        if name.lower().endswith((".exe", ".msi")):
            result["url"] = str(asset.get("browser_download_url") or "")
            break
    result["available"] = is_newer_version(tag, __version__)
    result["ok"] = True
    return result


def download_update(url: str, dest_path: str, progress_cb=None, cancel_cb=None) -> str:
    """Descarga el instalador de la nueva versión y devuelve su ruta.

    `cancel_cb` (opcional) se consulta entre bloques; si devuelve True se
    cancela la descarga: se borra el archivo a medias y se lanza
    `DownloadCancelled` (no es un error de red).
    """
    if not url:
        raise YtMusicError("La última versión no tiene un instalador para descargar.")
    os.makedirs(os.path.dirname(dest_path) or ".", exist_ok=True)
    try:
        with requests.get(url, stream=True, timeout=60) as resp:
            resp.raise_for_status()
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            with open(dest_path, "wb") as fp:
                for chunk in resp.iter_content(chunk_size=65536):
                    if cancel_cb and cancel_cb():
                        raise DownloadCancelled("Descarga de la actualización cancelada.")
                    if not chunk:
                        continue
                    fp.write(chunk)
                    done += len(chunk)
                    if progress_cb and total:
                        progress_cb(min(99, int(done * 100 / total)))
    except DownloadCancelled:
        try:
            os.remove(dest_path)
        except OSError:
            pass
        log_event("download_update cancelado por el usuario")
        raise
    except Exception as exc:  # noqa: BLE001
        log_event("download_update error: " + repr(exc))
        raise YtMusicError(f"No se pudo descargar la actualización: {exc}") from exc
    if progress_cb:
        progress_cb(100)
    return dest_path


# ---------------------------------------------------------------------------
# Reproductor VLC
# ---------------------------------------------------------------------------

class VlcPlayer:
    """Envoltorio sencillo de python-vlc para audio y vídeo."""

    def __init__(self) -> None:
        if vlc is None:
            raise YtMusicError(
                "VLC no está disponible. Instala VLC (videolan.org) y python-vlc."
            )
        try:
            # Sin --no-video: el vídeo se pide por canción con la opción :no-video
            # cuando solo se quiere sonido (así no se abre ninguna ventana de VLC).
            self.instance = vlc.Instance("--quiet")
            self.player = self.instance.media_player_new()
        except Exception as exc:  # noqa: BLE001
            raise YtMusicError(f"No se pudo iniciar VLC: {exc}") from exc
        self.current_url = ""
        self._eq_preset = "off"
        self._eq_bands: list[float] = []
        self._eq = None
        self.video = False

    @staticmethod
    def _add_headers(media, headers: dict | None) -> None:
        if not headers:
            return
        for key, value in headers.items():
            lk = str(key).lower()
            if not value:
                continue
            if lk == "user-agent":
                media.add_option(":http-user-agent=" + str(value))
            elif lk == "referer":
                media.add_option(":http-referrer=" + str(value))
            elif lk == "cookie":
                media.add_option(":http-cookie=" + str(value))

    def set_video_output(self, hwnd: int) -> None:
        """Dibuja el vídeo dentro del widget cuyo HWND se pasa (0 = desacoplar)."""
        try:
            hwnd = int(hwnd or 0)
        except (TypeError, ValueError):
            hwnd = 0
        try:
            if os.name == "nt":
                self.player.set_hwnd(hwnd)
            else:
                self.player.set_xwindow(hwnd)
        except Exception as exc:  # noqa: BLE001
            log_event("set_video_output: " + repr(exc))

    def set_video(self, enabled: bool = True) -> None:
        """Activa o desactiva la salida de vídeo (afecta a la siguiente reproducción)."""
        self.video = bool(enabled)

    def _add_input_options(self, media, video: bool, start_ms: int = 0) -> None:
        for option in stream_input_options(video, start_ms):
            media.add_option(option)

    def play_url(
        self,
        url: str,
        headers: dict | None = None,
        video: bool | None = None,
        start_ms: int = 0,
    ) -> None:
        if video is None:
            video = self.video
        media = self.instance.media_new(url)
        self._add_headers(media, headers)
        self._add_input_options(media, bool(video), start_ms)
        self.current_url = url
        self.player.set_media(media)
        self.player.play()
        self._apply_equalizer()

    def play_file(self, path: str, video: bool | None = None, start_ms: int = 0) -> None:
        if video is None:
            video = self.video
        self.current_url = ""
        media = self.instance.media_new_path(path)
        self._add_input_options(media, bool(video), start_ms)
        self.player.set_media(media)
        self.player.play()
        self._apply_equalizer()

    # -------- ecualizador
    def set_equalizer(self, preset: str = "off", bands=None) -> bool:
        """Aplica un preset de VLC ('Flat', 'Rock', …), 'custom' con 10 bandas, o 'off'."""
        self._eq_preset = str(preset or "off")
        try:
            self._eq_bands = [float(v) for v in (bands or [])][:10]
        except (TypeError, ValueError):
            self._eq_bands = []
        return self._apply_equalizer()

    def reapply_equalizer(self) -> None:
        if self._eq_preset and self._eq_preset != "off":
            self._apply_equalizer()

    def _apply_equalizer(self) -> bool:
        if vlc is None:
            return False
        try:
            if self._eq_preset in ("", "off"):
                self.player.set_equalizer(None)
                self._eq = None
                return True
            if self._eq_preset == "custom":
                eq = vlc.AudioEqualizer()
                for index, value in enumerate(self._eq_bands):
                    try:
                        eq.set_amp_at_index(float(value), index)
                    except Exception:
                        break
            else:
                index = eq_preset_index(self._eq_preset)
                if index < 0:
                    return False
                eq = vlc.libvlc_audio_equalizer_new_from_preset(index)
            self.player.set_equalizer(eq)
            self._eq = eq
            return True
        except Exception as exc:  # noqa: BLE001
            log_event("set_equalizer: " + repr(exc))
            return False

    def toggle_pause(self) -> None:
        if vlc is None:
            return
        state = self.player.get_state()
        if state in (vlc.State.Playing, vlc.State.Buffering):
            self.player.set_pause(1)
        elif state == vlc.State.Paused:
            self.player.set_pause(0)

    def stop(self) -> None:
        try:
            self.player.stop()
        except Exception:
            pass

    def is_paused(self) -> bool:
        return vlc is not None and self.player.get_state() == vlc.State.Paused

    def is_playing(self) -> bool:
        if vlc is None:
            return False
        return self.player.get_state() in (vlc.State.Playing, vlc.State.Buffering)

    def has_ended(self) -> bool:
        if vlc is None:
            return False
        return self.player.get_state() == vlc.State.Ended

    def has_error(self) -> bool:
        if vlc is None:
            return False
        return self.player.get_state() == vlc.State.Error

    def get_time(self) -> int:
        try:
            return max(0, int(self.player.get_time()))
        except Exception:
            return 0

    def get_length(self) -> int:
        try:
            return max(0, int(self.player.get_length()))
        except Exception:
            return 0

    def set_time(self, ms: int) -> None:
        try:
            self.player.set_time(int(max(0, ms)))
        except Exception:
            pass

    def set_volume(self, volume: int) -> None:
        try:
            self.player.audio_set_volume(int(max(0, min(100, volume))))
        except Exception:
            pass

    def release(self) -> None:
        try:
            self.player.stop()
            self.player.release()
            self.instance.release()
        except Exception:
            pass
