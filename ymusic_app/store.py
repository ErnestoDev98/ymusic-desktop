"""Persistencia local: configuración, playlists, descargas, cola y log."""

from __future__ import annotations

import json
import os
import re
import sys
import time
import zipfile
from pathlib import Path

APP_NAME = "YMusicDesktop"
APPDATA = os.environ.get("APPDATA") or os.path.expanduser("~")
APP_DIR = os.path.join(APPDATA, APP_NAME)
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
PLAYLISTS_PATH = os.path.join(APP_DIR, "playlists.json")
DOWNLOADS_PATH = os.path.join(APP_DIR, "downloads.json")
QUEUE_PATH = os.path.join(APP_DIR, "queue.json")
HISTORY_PATH = os.path.join(APP_DIR, "history.json")
FAVORITES_PATH = os.path.join(APP_DIR, "favorites.json")
FFMPEG_DIR = os.path.join(APP_DIR, "ffmpeg")
CACHE_DIR = os.path.join(APP_DIR, "cache")
CACHE_INDEX_PATH = os.path.join(APP_DIR, "cache.json")
LOG_PATH = os.path.join(APP_DIR, "ymusic.log")
YTDLP_DIR = os.path.join(APP_DIR, "pylibs")
LOCAL_LIBRARY_PATH = os.path.join(APP_DIR, "local.json")
SEARCH_HISTORY_LIMIT = 20


def ensure_dirs() -> None:
    os.makedirs(APP_DIR, exist_ok=True)


def prepare_external_packages() -> None:
    """Permite usar una versión de yt-dlp actualizada en %APPDATA% (sin reconstruir el .exe)."""
    try:
        if os.path.isdir(YTDLP_DIR) and YTDLP_DIR not in sys.path:
            sys.path.insert(0, YTDLP_DIR)
    except Exception:
        pass


def log_event(message: str) -> None:
    """Añade una línea al registro de diagnóstico (rota si supera ~1.5 MB)."""
    try:
        ensure_dirs()
        if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > 1_500_000:
            try:
                os.replace(LOG_PATH, LOG_PATH + ".old")
            except OSError:
                pass
        safe = " ".join(str(message).splitlines())
        with open(LOG_PATH, "a", encoding="utf-8") as fp:
            fp.write(time.strftime("[%Y-%m-%d %H:%M:%S] ") + safe[:3000] + "\n")
    except OSError:
        pass


def default_download_dir() -> str:
    return str(Path.home() / "Music" / "YMusicDesktop")


def default_config() -> dict:
    return {
        "theme": "dark",
        "volume": 80,
        "cookies_mode": "none",  # none | edge | chrome | firefox | file
        "cookies_file": "",
        "download_dir": default_download_dir(),
        "window_geometry": "",
        "shuffle": False,
        "repeat": "off",  # off | all | one
        "close_to_tray": True,
        "download_format": "mp3",  # mp3 | original
        "stream_quality": "normal",  # low | normal | high
        "start_with_windows": False,
        "mp3_bitrate": "192",  # 128 | 192 | 320
        "cache_limit_mb": "500",  # 0 | 300 | 500 | 1000
        "cookies_autofallback": False,
        "search_hide_downloaded": False,
        "search_hide_favorites": False,
        "filter_min_duration": 0,  # minutos (0 = sin filtro)
        "filter_max_duration": 0,  # minutos (0 = sin filtro)
        "auto_update_ytdlp": True,
        "last_ytdlp_update": 0,  # marca de tiempo de la última actualización automática
        "equalizer_preset": "off",  # off | nombre de preset de VLC | custom
        "equalizer_bands": [],  # 10 valores -20..20 cuando el preset es custom
        "max_concurrent_downloads": 1,  # 1..3
        "search_history": [],  # últimas búsquedas (más reciente primero)
        "keep_partial_downloads": True,  # conservar .part para reanudar
        "accent_color": "",  # color de acento personalizado (#rrggbb) o vacío
        "font_size_pt": 10,  # tamaño de fuente de la interfaz (8..16)
        "video_mode": False,  # mostrar el vídeo en lugar de solo el audio
        "video_quality": "auto",  # auto | 360 | 480 | 720
    }


def _read_json(path: str):
    try:
        with open(path, "r", encoding="utf-8") as fp:
            return json.load(fp)
    except (OSError, ValueError):
        return None


def _write_json(path: str, data) -> None:
    ensure_dirs()
    try:
        with open(path, "w", encoding="utf-8") as fp:
            json.dump(data, fp, ensure_ascii=False, indent=2)
    except OSError:
        pass


def load_config() -> dict:
    cfg = default_config()
    data = _read_json(CONFIG_PATH)
    if isinstance(data, dict):
        for key in cfg:
            if key in data:
                cfg[key] = data[key]
    if cfg.get("theme") not in ("dark", "light"):
        cfg["theme"] = "dark"
    if cfg.get("cookies_mode") not in ("none", "edge", "chrome", "firefox", "file"):
        cfg["cookies_mode"] = "none"
    if cfg.get("repeat") not in ("off", "all", "one"):
        cfg["repeat"] = "off"
    if cfg.get("download_format") not in ("mp3", "original"):
        cfg["download_format"] = "mp3"
    if cfg.get("stream_quality") not in ("low", "normal", "high"):
        cfg["stream_quality"] = "normal"
    cfg["mp3_bitrate"] = str(cfg.get("mp3_bitrate", "192"))
    if cfg["mp3_bitrate"] not in ("128", "192", "320"):
        cfg["mp3_bitrate"] = "192"
    cfg["cache_limit_mb"] = str(cfg.get("cache_limit_mb", "500"))
    if cfg["cache_limit_mb"] not in ("0", "300", "500", "1000"):
        cfg["cache_limit_mb"] = "500"
    cfg["cookies_autofallback"] = bool(cfg.get("cookies_autofallback", False))
    cfg["search_hide_downloaded"] = bool(cfg.get("search_hide_downloaded", False))
    cfg["search_hide_favorites"] = bool(cfg.get("search_hide_favorites", False))
    cfg["auto_update_ytdlp"] = bool(cfg.get("auto_update_ytdlp", True))
    for key in ("filter_min_duration", "filter_max_duration"):
        try:
            cfg[key] = max(0, int(cfg.get(key, 0) or 0))
        except (TypeError, ValueError):
            cfg[key] = 0
    try:
        cfg["last_ytdlp_update"] = float(cfg.get("last_ytdlp_update", 0) or 0)
    except (TypeError, ValueError):
        cfg["last_ytdlp_update"] = 0.0
    cfg["equalizer_preset"] = str(cfg.get("equalizer_preset") or "off")
    try:
        bands = [max(-20.0, min(20.0, float(v))) for v in (cfg.get("equalizer_bands") or [])]
    except (TypeError, ValueError):
        bands = []
    cfg["equalizer_bands"] = bands[:10]
    try:
        cfg["max_concurrent_downloads"] = max(1, min(3, int(cfg.get("max_concurrent_downloads", 1))))
    except (TypeError, ValueError):
        cfg["max_concurrent_downloads"] = 1
    history = cfg.get("search_history")
    if isinstance(history, list):
        cfg["search_history"] = [str(x) for x in history if str(x).strip()][:SEARCH_HISTORY_LIMIT]
    else:
        cfg["search_history"] = []
    cfg["keep_partial_downloads"] = bool(cfg.get("keep_partial_downloads", True))
    accent = str(cfg.get("accent_color") or "").strip()
    if accent and not re.fullmatch(r"#[0-9a-fA-F]{6}", accent):
        accent = ""
    cfg["accent_color"] = accent.lower()
    try:
        cfg["font_size_pt"] = max(8, min(16, int(cfg.get("font_size_pt", 10))))
    except (TypeError, ValueError):
        cfg["font_size_pt"] = 10
    cfg["video_mode"] = bool(cfg.get("video_mode", False))
    quality = str(cfg.get("video_quality") or "auto").lower()
    cfg["video_quality"] = quality if quality in ("auto", "360", "480", "720") else "auto"
    cfg["start_with_windows"] = bool(cfg.get("start_with_windows", False))
    cfg["shuffle"] = bool(cfg.get("shuffle", False))
    cfg["close_to_tray"] = bool(cfg.get("close_to_tray", True))
    try:
        cfg["volume"] = max(0, min(100, int(cfg.get("volume", 80))))
    except (TypeError, ValueError):
        cfg["volume"] = 80
    if not isinstance(cfg.get("download_dir"), str) or not cfg["download_dir"].strip():
        cfg["download_dir"] = default_download_dir()
    return cfg


def save_config(cfg: dict) -> None:
    _write_json(CONFIG_PATH, cfg)


def load_playlists() -> list[dict]:
    """Devuelve [{'name': str, 'songs': [song_dict, ...]}]."""
    data = _read_json(PLAYLISTS_PATH)
    if isinstance(data, list):
        return load_playlists_from(data)
    if isinstance(data, dict) and isinstance(data.get("playlists"), list):
        return load_playlists_from(data["playlists"])
    return []


def load_playlists_from(items: list) -> list[dict]:
    result: list[dict] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()
        songs = [s for s in (item.get("songs") or []) if isinstance(s, dict) and s.get("id")]
        if name:
            result.append({"name": name, "songs": songs})
    return result


def save_playlists(playlists: list[dict]) -> None:
    _write_json(PLAYLISTS_PATH, playlists)


def load_downloads() -> list[dict]:
    data = _read_json(DOWNLOADS_PATH)
    if isinstance(data, list):
        return [d for d in data if isinstance(d, dict) and d.get("id")]
    return []


def save_downloads(downloads: list[dict]) -> None:
    _write_json(DOWNLOADS_PATH, downloads)


def add_song_to_playlist(playlists: list[dict], playlist_name: str, song: dict) -> bool:
    """Añade una canción a la playlist (sin duplicar). Devuelve True si se añadió."""
    for pl in playlists:
        if pl.get("name") == playlist_name:
            songs = pl.setdefault("songs", [])
            if any(str(s.get("id")) == str(song.get("id")) for s in songs):
                return False
            songs.append(dict(song))
            return True
    return False


def create_playlist(playlists: list[dict], name: str) -> bool:
    name = (name or "").strip()
    if not name or any(pl.get("name", "").lower() == name.lower() for pl in playlists):
        return False
    playlists.append({"name": name, "songs": []})
    return True


def delete_playlist(playlists: list[dict], name: str) -> bool:
    before = len(playlists)
    playlists[:] = [pl for pl in playlists if pl.get("name") != name]
    return len(playlists) != before


def upsert_download(downloads: list[dict], song: dict) -> bool:
    """Registra una descarga; devuelve True si era nueva."""
    song_id = str(song.get("id", ""))
    for item in downloads:
        if str(item.get("id")) == song_id:
            item.update(song)
            return False
    downloads.insert(0, dict(song))
    return True


# ---------------------------------------------------------------------------
# Cola de reproducción persistente
# ---------------------------------------------------------------------------

def load_queue() -> tuple[list[dict], int]:
    data = _read_json(QUEUE_PATH)
    songs: list[dict] = []
    index = -1
    if isinstance(data, dict):
        songs = [
            s
            for s in (data.get("songs") or [])
            if isinstance(s, dict) and s.get("id")
        ]
        try:
            index = int(data.get("index", -1))
        except (TypeError, ValueError):
            index = -1
    if not songs:
        return [], -1
    if index >= len(songs):
        index = len(songs) - 1
    if index < 0:
        index = -1
    return songs, index


def save_queue(songs: list[dict], index: int) -> None:
    _write_json(
        QUEUE_PATH,
        {
            "songs": [dict(s) for s in songs],
            "index": int(index),
            "saved_at": time.time(),
        },
    )


# ---------------------------------------------------------------------------
# Historial y favoritos
# ---------------------------------------------------------------------------

def load_history() -> list[dict]:
    data = _read_json(HISTORY_PATH)
    if isinstance(data, list):
        return [d for d in data if isinstance(d, dict) and d.get("id")]
    return []


def save_history(history: list[dict]) -> None:
    _write_json(HISTORY_PATH, history)


def add_history(history: list[dict], song: dict, limit: int = 100) -> None:
    song_id = str(song.get("id", ""))
    if not song_id:
        return
    history[:] = [h for h in history if str(h.get("id")) != song_id]
    entry = dict(song)
    entry.pop("local_path", None)
    history.insert(0, entry)
    del history[limit:]


def load_favorites() -> list[dict]:
    data = _read_json(FAVORITES_PATH)
    if isinstance(data, list):
        return [d for d in data if isinstance(d, dict) and d.get("id")]
    return []


def save_favorites(favorites: list[dict]) -> None:
    _write_json(FAVORITES_PATH, favorites)


def toggle_favorite(favorites: list[dict], song: dict) -> bool:
    """Añade o quita un favorito. Devuelve True si quedó añadido."""
    song_id = str(song.get("id", ""))
    for i, item in enumerate(favorites):
        if str(item.get("id")) == song_id:
            favorites.pop(i)
            return False
    entry = dict(song)
    entry.pop("local_path", None)
    favorites.insert(0, entry)
    return True


# ---------------------------------------------------------------------------
# Caché de reproducción (archivos de audio temporales)
# ---------------------------------------------------------------------------

def load_cache_index() -> list[dict]:
    data = _read_json(CACHE_INDEX_PATH)
    if isinstance(data, list):
        return [d for d in data if isinstance(d, dict) and d.get("id") and d.get("file")]
    return []


def save_cache_index(entries: list[dict]) -> None:
    _write_json(CACHE_INDEX_PATH, entries)


def upsert_cache_entry(entries: list[dict], entry: dict) -> None:
    song_id = str(entry.get("id", ""))
    entries[:] = [e for e in entries if str(e.get("id")) != song_id]
    entries.append(dict(entry))


BACKUP_FILES = (
    "config.json",
    "playlists.json",
    "downloads.json",
    "queue.json",
    "favorites.json",
    "history.json",
)


def export_backup(zip_path: str, app_dir: str | None = None) -> int:
    """Guarda una copia ZIP de los datos (ajustes, playlists, favoritos, historial, cola).

    Devuelve cuántos archivos se incluyeron.
    """
    base = app_dir or APP_DIR
    ensure_dirs()
    count = 0
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in BACKUP_FILES:
            path = os.path.join(base, name)
            if os.path.isfile(path):
                zf.write(path, name)
                count += 1
        zf.writestr("backup_info.txt", f"YMusic Desktop backup v1\n{time.strftime('%Y-%m-%d %H:%M:%S')}\n")
    return count


def restore_backup(zip_path: str, app_dir: str | None = None) -> list[str]:
    """Restaura una copia ZIP creada con export_backup. Devuelve los archivos restaurados."""
    base = app_dir or APP_DIR
    os.makedirs(base, exist_ok=True)
    payload: dict[str, bytes] = {}
    with zipfile.ZipFile(zip_path, "r") as zf:
        for name in BACKUP_FILES:
            try:
                data = zf.read(name)
            except KeyError:
                continue
            try:
                json.loads(data.decode("utf-8"))
            except (ValueError, UnicodeDecodeError) as exc:
                raise ValueError(f"El archivo {name} no tiene un JSON válido: {exc}") from exc
            payload[name] = data
    if not payload:
        raise ValueError("El ZIP no contiene datos de YMusic Desktop.")
    for name, data in payload.items():
        with open(os.path.join(base, name), "wb") as fp:
            fp.write(data)
    return sorted(payload)


def push_search_history(history: list[str], query: str, limit: int = SEARCH_HISTORY_LIMIT) -> list[str]:
    """Devuelve el historial de búsquedas con `query` al principio, sin duplicados."""
    text = (query or "").strip()
    if not text:
        return list(history or [])
    rest = [h for h in (history or []) if str(h).strip().lower() != text.lower()]
    return ([text] + [str(h) for h in rest])[: max(1, int(limit))]


def load_local_library() -> list[dict]:
    data = _read_json(LOCAL_LIBRARY_PATH)
    if isinstance(data, list):
        return [d for d in data if isinstance(d, dict) and d.get("local_path")]
    return []


def save_local_library(tracks: list[dict]) -> None:
    _write_json(LOCAL_LIBRARY_PATH, tracks)


def add_local_track(tracks: list[dict], track: dict) -> bool:
    """Aañade una pista local a la biblioteca (sin duplicar por ruta). Devuelve True si era nueva."""
    path = str(track.get("local_path") or "").strip()
    if not path:
        return False
    normalized = os.path.normcase(os.path.abspath(path))
    for item in tracks:
        existing = str(item.get("local_path") or "")
        if existing and os.path.normcase(os.path.abspath(existing)) == normalized:
            return False
    tracks.append(dict(track))
    return True


def prune_cache_index(entries: list[dict], limit_mb) -> list[dict]:
    """Elimina archivos inexistentes y los más antiguos hasta respetar el límite."""
    try:
        limit = int(limit_mb) * 1024 * 1024
    except (TypeError, ValueError):
        limit = 0
    cleaned: list[dict] = []
    for entry in entries:
        path = str(entry.get("file", ""))
        if path and os.path.isfile(path):
            try:
                entry["size"] = os.path.getsize(path)
            except OSError:
                pass
            cleaned.append(entry)
    cleaned.sort(key=lambda e: float(e.get("ts") or 0))
    total = sum(int(e.get("size") or 0) for e in cleaned)
    while cleaned and total > limit:
        old = cleaned.pop(0)
        total -= int(old.get("size") or 0)
        try:
            os.remove(str(old.get("file", "")))
        except OSError:
            pass
    return cleaned
