"""Interfaz gráfica de YMusic Desktop (PySide6)."""

from __future__ import annotations

import json
import os
import random
import re
import sys
import threading
import time
from dataclasses import dataclass, field

import requests
from PySide6.QtCore import (
    QByteArray,
    QMimeData,
    QObject,
    QSize,
    QStringListModel,
    Qt,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QDesktopServices,
    QIcon,
    QKeySequence,
    QPainter,
    QPixmap,
    QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QCompleter,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QSystemTrayIcon,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import __version__
from .backend import (
    DownloadCancelled,
    VIDEO_QUALITIES,
    VlcPlayer,
    YtMusicError,
    download_audio,
    download_to_cache,
    AUDIO_EXTENSIONS,
    fetch_playlist,
    filter_songs,
    get_song_info,
    needs_ytdlp_update,
    partial_file_for,
    partial_size_mb,
    prune_partial_files,
    read_local_audio,
    scan_audio_files,
    parse_youtube_playlist_url,
    parse_youtube_url,
    resolve_stream,
    search_youtube,
    update_ytdlp,
    ytdlp_version,
)
from .dialogs import LyricsDialog, SettingsDialog
from .models import Song, format_duration, total_duration_text
from .startup import set_startup_enabled
from .store import (
    CACHE_DIR,
    add_history,
    add_song_to_playlist,
    create_playlist,
    default_download_dir,
    delete_playlist,
    load_cache_index,
    load_config,
    load_downloads,
    load_favorites,
    add_local_track,
    load_history,
    load_local_library,
    load_playlists,
    load_queue,
    log_event,
    prune_cache_index,
    push_search_history,
    save_local_library,
    save_cache_index,
    save_config,
    save_downloads,
    save_favorites,
    save_history,
    save_playlists,
    save_queue,
    toggle_favorite,
    upsert_cache_entry,
    upsert_download,
)
from .theme import build_app_icon, build_qss, build_state_icon, palette

THUMB_W, THUMB_H = 48, 36


def ui_style(cfg: dict) -> str:
    """Construye el QSS segun tema, color de acento y tamano de fuente."""
    try:
        font_pt = int(cfg.get("font_size_pt", 10) or 10)
    except (TypeError, ValueError):
        font_pt = 10
    return build_qss(
        str(cfg.get("theme", "dark") or "dark"),
        str(cfg.get("accent_color") or ""),
        font_pt,
    )


def ui_palette(cfg: dict) -> dict:
    return palette(str(cfg.get("theme", "dark") or "dark"), str(cfg.get("accent_color") or ""))


def sleep_remaining(deadline: float, now: float | None = None) -> int:
    """Segundos que quedan del temporizador de apagado (0 si ya venció)."""
    try:
        target = float(deadline or 0)
    except (TypeError, ValueError):
        return 0
    if target <= 0:
        return 0
    current = time.time() if now is None else float(now)
    return max(0, int(round(target - current)))


def download_summary_text(done: int, errors: int = 0, cancelled: int = 0) -> str:
    """Resumen legible de la cola de descargas al terminar."""
    parts: list[str] = []
    if done:
        parts.append(f"{done} descargada(s)")
    if errors:
        parts.append(f"{errors} con error")
    if cancelled:
        parts.append(f"{cancelled} cancelada(s)")
    return ", ".join(parts) if parts else "Sin descargas"


class Bridge(QObject):
    search_done = Signal(object)
    search_error = Signal(str)
    stream_ready = Signal(int, str, dict)
    stream_error = Signal(int, str)
    thumb_ready = Signal(str, bytes)
    dl_progress = Signal(int, int, str)
    dl_done = Signal(int, str)
    dl_failed = Signal(int, str)
    dl_cancelled = Signal(int)
    cache_saved = Signal(str, str, object)
    ytdlp_updated = Signal(bool, str)
    smtc_button = Signal(str)


@dataclass
class DownloadTask:
    task_id: int
    song: Song
    status: str = "queued"  # queued | downloading | paused | cancelling | done | error | cancelled
    percent: int = 0
    message: str = ""
    filepath: str = ""
    error: str = ""
    pause_event: threading.Event = field(default_factory=threading.Event)
    cancel_event: threading.Event = field(default_factory=threading.Event)
    attempts: int = 0
    max_attempts: int = 3

    def __post_init__(self) -> None:
        self.pause_event.set()


class ReorderListWidget(QListWidget):
    """QListWidget interno con arrastrar/soltar para reordenar."""

    order_changed = Signal()

    def dropEvent(self, event) -> None:
        super().dropEvent(event)
        self.order_changed.emit()


SONGS_MIME = "application/x-ymusic-songs"


def songs_to_mime(songs: list[Song]) -> QMimeData:
    """Empaqueta canciones como MIME para arrastrarlas a una playlist."""
    data = QMimeData()
    payload = json.dumps([s.to_dict() for s in songs], ensure_ascii=False)
    data.setData(SONGS_MIME, payload.encode("utf-8"))
    data.setText(", ".join(s.title for s in songs[:3]))
    return data


def songs_from_mime(mime) -> list[Song]:
    """Extrae las canciones de un MIME creado con songs_to_mime."""
    if mime is None or not mime.hasFormat(SONGS_MIME):
        return []
    try:
        raw = bytes(mime.data(SONGS_MIME)).decode("utf-8")
        items = json.loads(raw)
    except Exception:
        return []
    songs: list[Song] = []
    seen: set[str] = set()
    for data in items if isinstance(items, list) else []:
        if isinstance(data, dict) and data.get("id"):
            song = Song.from_dict(data)
            if song.id not in seen:
                seen.add(song.id)
                songs.append(song)
    return songs


class SongTableWidget(QTableWidget):
    """Tabla de resultados que se puede arrastrar a una playlist."""

    def mimeData(self, items):  # noqa: N802 (API de Qt)
        songs: list[Song] = []
        seen: set[str] = set()
        for item in items or []:
            song = item.data(Qt.UserRole) if item is not None else None
            if isinstance(song, Song) and song.id not in seen:
                seen.add(song.id)
                songs.append(song)
        if not songs:
            return super().mimeData(items)
        return songs_to_mime(songs)


class PlaylistDropList(QListWidget):
    """Lista de playlists que acepta canciones arrastradas desde la búsqueda."""

    songs_dropped = Signal(str, object)

    def _has_songs(self, event) -> bool:
        mime = event.mimeData()
        return mime is not None and mime.hasFormat(SONGS_MIME)

    def dragEnterEvent(self, event) -> None:
        if self._has_songs(event):
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:
        if self._has_songs(event):
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:
        songs = songs_from_mime(event.mimeData())
        if not songs:
            super().dropEvent(event)
            return
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        item = self.itemAt(pos)
        if item is None:
            event.ignore()
            return
        name = str(item.data(Qt.UserRole) or item.text())
        self.songs_dropped.emit(name, songs)
        event.acceptProposedAction()


class MainWindow(QMainWindow):
    def __init__(self, config: dict, persist: bool = True, enable_tray: bool = True) -> None:
        super().__init__()
        self.cfg = dict(config)
        self._persist = persist
        self._enable_tray = enable_tray
        self.tray: QSystemTrayIcon | None = None
        self._tray_menu = None
        self.tray_act_play = None
        self._tray_notice_shown = False
        self._force_exit = False
        self.setWindowTitle(f"YMusic Desktop {__version__}")
        self.setMinimumSize(980, 640)
        self.resize(1180, 760)

        self.queue: list[Song] = []
        self.queue_index = -1
        self.current: Song | None = None
        self.shuffle = bool(self.cfg.get("shuffle", False))
        self.repeat = self.cfg.get("repeat", "off")
        if self.repeat not in ("off", "all", "one"):
            self.repeat = "off"
        self._shuffle_used: set[int] = set()
        self.playlists: list[dict] = load_playlists()
        self.downloads: list[dict] = load_downloads()
        self.local_tracks: list[dict] = load_local_library()
        self.favorites: list[dict] = load_favorites()
        self.history: list[dict] = load_history()
        self.cache_index: list[dict] = load_cache_index()
        self._cache_in_progress: set[str] = set()
        self._last_search: dict | None = None
        self._stream_attempts = 0
        self._search_results: list[Song] = []
        self._thumb_cache: dict[str, QPixmap] = {}
        self._art_cache: dict[str, QPixmap] = {}
        self._thumb_requested: set[str] = set()
        self._play_token = 0
        self._end_handled = False
        self._awaiting_start = False
        self._seeking = False
        self.dl_tasks: list[DownloadTask] = []
        self._dl_active: dict[int, DownloadTask] = {}
        self._dl_next_id = 1
        self._dl_rows: dict[int, int] = {}
        self._dl_bars: dict[int, QProgressBar] = {}
        self._loading_search = False
        self._sleep_mode = "off"  # off | time | track | queue
        self._sleep_deadline = 0.0
        self.mini_player = None
        self._dl_summary_reported = None
        self.video_mode = bool(self.cfg.get("video_mode", False))
        self._page_before_video = 0
        self._last_nav_row = 0
        self._resume_after_play = 0

        q_songs, q_index = load_queue()
        if q_songs:
            self.queue = [Song.from_dict(d) for d in q_songs]
            self.queue_index = q_index if 0 <= q_index < len(self.queue) else -1

        self.pal = ui_palette(self.cfg)
        self._placeholder_thumb = self._make_placeholder_thumb()
        if self._persist:
            try:
                removed = prune_partial_files(
                    self.cfg.get("download_dir") or default_download_dir(), 7
                )
                if removed:
                    log_event(f"Descargas parciales antiguas eliminadas: {removed}")
            except Exception:
                pass

        self.player: VlcPlayer | None = None
        try:
            self.player = VlcPlayer()
        except YtMusicError as exc:
            self._player_error = str(exc)
        else:
            self._player_error = ""
        self.player.set_volume(int(self.cfg.get("volume", 80))) if self.player else None

        self.bridge = Bridge(self)
        self.bridge.search_done.connect(self._on_search_done)
        self.bridge.search_error.connect(self._on_search_error)
        self.bridge.stream_ready.connect(self._on_stream_ready)
        self.bridge.stream_error.connect(self._on_stream_error)
        self.bridge.thumb_ready.connect(self._on_thumb_ready)
        self.bridge.dl_progress.connect(self._on_dl_progress)
        self.bridge.dl_done.connect(self._on_dl_done)
        self.bridge.dl_failed.connect(self._on_dl_failed)
        self.bridge.dl_cancelled.connect(self._on_dl_cancelled)
        self.bridge.cache_saved.connect(self._on_cache_saved)
        self.bridge.ytdlp_updated.connect(self._on_ytdlp_updated)
        self.bridge.smtc_button.connect(self._on_smtc_button)
        self._smtc = None
        self._smtc_tried = False

        self._build_ui()
        self._refresh_playlists_ui()
        self._refresh_downloads_ui()
        self._refresh_dlq_table()
        self._refresh_favorites_ui()
        self._refresh_history_ui()
        self._refresh_queue_list()
        self._update_shuffle_repeat_buttons()
        self._setup_tray()
        self._setup_shortcuts()
        self._register_media_keys()
        if self._persist and os.name == "nt" and self.cfg.get("start_with_windows"):
            set_startup_enabled(True)

        self.timer = QTimer(self)
        self.timer.setInterval(400)
        self.timer.timeout.connect(self._on_tick)
        self.timer.start()

        if self._persist:
            QTimer.singleShot(3000, self._maybe_auto_update_ytdlp)

        if self._player_error:
            self.statusBar().showMessage(self._player_error)
        elif self.player:
            self.player.set_volume(int(self.cfg.get("volume", 80)))
            self.slider_volume.setValue(int(self.cfg.get("volume", 80)))
            self._apply_equalizer()
        log_event(
            f"Inicio YMusic Desktop {__version__} | yt-dlp {ytdlp_version()} | "
            f"Python {sys.version.split()[0]} | frozen={getattr(sys, 'frozen', False)} | "
            f"bandeja={'si' if self.tray is not None else 'no'}"
        )

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        central = QWidget(self)
        central.setObjectName("central")
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Barra superior
        top = QWidget()
        top.setObjectName("topBar")
        top_l = QHBoxLayout(top)
        top_l.setContentsMargins(16, 10, 16, 10)
        top_l.setSpacing(10)
        title = QLabel("♫ YMusic Desktop")
        title.setObjectName("appTitle")
        top_l.addWidget(title)

        self.edt_search = QLineEdit()
        self.edt_search.setPlaceholderText("Buscar canciones, artistas o álbumes en YouTube…")
        self.edt_search.setMinimumWidth(280)
        self.edt_search.returnPressed.connect(self.on_search)
        self._search_model = QStringListModel(
            [str(x) for x in (self.cfg.get("search_history") or [])], self
        )
        self._search_completer = QCompleter(self._search_model, self)
        self._search_completer.setCaseSensitivity(Qt.CaseInsensitive)
        self._search_completer.setFilterMode(Qt.MatchContains)
        self.edt_search.setCompleter(self._search_completer)
        top_l.addWidget(self.edt_search, 1)

        self.btn_search = QPushButton("Buscar")
        self.btn_search.setProperty("class", "primary")
        self.btn_search.clicked.connect(self.on_search)
        top_l.addWidget(self.btn_search)

        self.btn_theme = QPushButton("Tema")
        self.btn_theme.setToolTip("Cambiar entre tema oscuro y claro")
        self.btn_theme.clicked.connect(self.on_toggle_theme)
        top_l.addWidget(self.btn_theme)

        self.btn_lyrics = QPushButton("Letra")
        self.btn_lyrics.setToolTip("Ver la letra de la canción actual")
        self.btn_lyrics.clicked.connect(self.on_show_lyrics)
        top_l.addWidget(self.btn_lyrics)

        btn_settings = QPushButton("Ajustes")
        btn_settings.clicked.connect(self.on_settings)
        top_l.addWidget(btn_settings)
        root.addWidget(top)

        # Cuerpo: barra lateral + contenido
        body = QWidget()
        body_l = QHBoxLayout(body)
        body_l.setContentsMargins(0, 0, 0, 0)
        body_l.setSpacing(0)

        side = QFrame()
        side.setObjectName("sidePanel")
        side.setFixedWidth(185)
        side_l = QVBoxLayout(side)
        side_l.setContentsMargins(0, 0, 0, 8)
        side_l.setSpacing(0)

        self.nav = QListWidget()
        self.nav.setObjectName("navList")
        self.nav.setFocusPolicy(Qt.NoFocus)
        for text in (
            "🔎  Buscar",
            "▶  Cola",
            "☰  Playlists",
            "⬇  Descargas",
            "★  Favoritos",
            "🕘  Historial",
            "🎬  Vídeo",
        ):
            self.nav.addItem(QListWidgetItem(text))
        self.nav.setCurrentRow(0)
        side_l.addWidget(self.nav, 1)

        ver = QLabel(f"v{__version__}")
        ver.setObjectName("muted")
        ver.setAlignment(Qt.AlignCenter)
        side_l.addWidget(ver)
        body_l.addWidget(side)

        self.stack = QStackedWidget()
        self.stack.setObjectName("contentArea")
        self.stack.addWidget(self._build_search_page())
        self.stack.addWidget(self._build_queue_page())
        self.stack.addWidget(self._build_playlists_page())
        self.stack.addWidget(self._build_downloads_page())
        self.stack.addWidget(self._build_favorites_page())
        self.stack.addWidget(self._build_history_page())
        self.stack.addWidget(self._build_video_page())
        self._video_nav_index = self.nav.count() - 1
        self.nav.currentRowChanged.connect(self._on_nav_changed)
        body_l.addWidget(self.stack, 1)
        root.addWidget(body, 1)

        # Barra del reproductor
        root.addWidget(self._build_player_bar())

        self.statusBar().showMessage("Listo")
        self.statusBar().setSizeGripEnabled(False)

    def _action_button(self, text: str, slot, primary: bool = False) -> QPushButton:
        btn = QPushButton(text)
        if primary:
            btn.setProperty("class", "primary")
        btn.clicked.connect(slot)
        return btn

    def _build_search_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("searchPage")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(10)

        head = QHBoxLayout()
        lbl = QLabel("Resultados de búsqueda")
        lbl.setObjectName("sectionTitle")
        head.addWidget(lbl)
        head.addStretch(1)
        lbl_sort = QLabel("Ordenar:")
        lbl_sort.setObjectName("muted")
        head.addWidget(lbl_sort)
        self.cmb_sort = QComboBox()
        self.cmb_sort.addItem("Relevancia", "relevance")
        self.cmb_sort.addItem("Duración ↑", "duration")
        self.cmb_sort.addItem("Duración ↓", "duration_desc")
        self.cmb_sort.currentIndexChanged.connect(self._on_sort_changed)
        head.addWidget(self.cmb_sort)
        lay.addLayout(head)

        filters = QHBoxLayout()
        filters.setSpacing(10)
        self.chk_hide_downloaded = QCheckBox("Ocultar descargadas")
        self.chk_hide_downloaded.setChecked(bool(self.cfg.get("search_hide_downloaded", False)))
        self.chk_hide_downloaded.toggled.connect(self._on_filters_changed)
        filters.addWidget(self.chk_hide_downloaded)
        self.chk_hide_favorites = QCheckBox("Ocultar favoritas")
        self.chk_hide_favorites.setChecked(bool(self.cfg.get("search_hide_favorites", False)))
        self.chk_hide_favorites.toggled.connect(self._on_filters_changed)
        filters.addWidget(self.chk_hide_favorites)
        lbl_dur = QLabel("Duración:")
        lbl_dur.setObjectName("muted")
        filters.addWidget(lbl_dur)
        self.spn_min_dur = QSpinBox()
        self.spn_min_dur.setRange(0, 600)
        self.spn_min_dur.setSuffix(" min")
        self.spn_min_dur.setToolTip("Duración mínima en minutos (0 = sin filtro)")
        self.spn_min_dur.setValue(int(self.cfg.get("filter_min_duration", 0) or 0))
        self.spn_min_dur.valueChanged.connect(self._on_filters_changed)
        filters.addWidget(self.spn_min_dur)
        lbl_dash = QLabel("–")
        lbl_dash.setObjectName("muted")
        filters.addWidget(lbl_dash)
        self.spn_max_dur = QSpinBox()
        self.spn_max_dur.setRange(0, 600)
        self.spn_max_dur.setSuffix(" min")
        self.spn_max_dur.setToolTip("Duración máxima en minutos (0 = sin filtro)")
        self.spn_max_dur.setValue(int(self.cfg.get("filter_max_duration", 0) or 0))
        self.spn_max_dur.valueChanged.connect(self._on_filters_changed)
        filters.addWidget(self.spn_max_dur)
        filters.addStretch(1)
        lay.addLayout(filters)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.btn_play_search = self._action_button("▶  Reproducir", self.on_play_selected_search, primary=True)
        actions.addWidget(self.btn_play_search)
        actions.addWidget(self._action_button("＋  Añadir a la cola", self.on_add_search_to_queue))
        actions.addWidget(self._action_button("⬇  Descargar", self.on_download_selected))
        self.btn_add_search_pl = self._action_button("＋  Añadir a playlist", self.on_add_selected_to_playlist)
        actions.addWidget(self.btn_add_search_pl)
        self.btn_fav_search = self._action_button("★  Favorito", self.on_toggle_favorite_selected)
        actions.addWidget(self.btn_fav_search)
        actions.addStretch(1)
        lay.addLayout(actions)

        self.table_search = SongTableWidget(0, 3)
        self.table_search.setDragEnabled(True)
        self.table_search.setDragDropMode(QAbstractItemView.DragOnly)
        self.table_search.setDefaultDropAction(Qt.CopyAction)
        self.table_search.setHorizontalHeaderLabels(["Título", "Canal", "Duración"])
        self.table_search.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table_search.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table_search.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table_search.setShowGrid(False)
        self.table_search.setWordWrap(False)
        self.table_search.setTextElideMode(Qt.ElideRight)
        self.table_search.verticalHeader().setVisible(False)
        self.table_search.setIconSize(QSize(THUMB_W, THUMB_H))
        hdr = self.table_search.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table_search.verticalHeader().setDefaultSectionSize(44)
        self.table_search.cellDoubleClicked.connect(lambda _r, _c: self.on_play_selected_search())
        self.table_search.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table_search.customContextMenuRequested.connect(self._search_context_menu)
        lay.addWidget(self.table_search, 1)

        # «Cargar más canciones» va al pie de la lista, debajo de la última canción cargada.
        more_row = QHBoxLayout()
        more_row.setContentsMargins(0, 2, 0, 0)
        more_row.addStretch(1)
        self.btn_load_more = QPushButton("⟳  Cargar más canciones")
        self.btn_load_more.setEnabled(False)
        self.btn_load_more.setVisible(False)
        self.btn_load_more.setToolTip("Buscar 15 resultados más en YouTube")
        self.btn_load_more.clicked.connect(self.on_load_more)
        more_row.addWidget(self.btn_load_more)
        more_row.addStretch(1)
        lay.addLayout(more_row)

        hint = QLabel(
            "Doble clic para reproducir. Selecciona varias filas con Ctrl/Shift para descargar o añadir a una playlist."
        )
        hint.setObjectName("muted")
        lay.addWidget(hint)
        return page

    def _build_queue_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("queuePage")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(10)
        lbl = QLabel("Cola de reproducción")
        lbl.setObjectName("sectionTitle")
        lay.addWidget(lbl)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addWidget(self._action_button("▶  Reproducir seleccionada", self.on_play_queue_selected, primary=True))
        actions.addWidget(self._action_button("Quitar seleccionada", self.on_remove_queue_selected))
        actions.addWidget(self._action_button("Vaciar cola", self.on_clear_queue))
        actions.addStretch(1)
        lay.addLayout(actions)

        self.lbl_queue_total = QLabel("")
        self.lbl_queue_total.setObjectName("muted")
        lay.addWidget(self.lbl_queue_total)

        self.list_queue = ReorderListWidget()
        self.list_queue.setDragDropMode(QAbstractItemView.InternalMove)
        self.list_queue.setDefaultDropAction(Qt.MoveAction)
        self.list_queue.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list_queue.itemDoubleClicked.connect(lambda _it: self.on_play_queue_selected())
        self.list_queue.order_changed.connect(self._on_queue_reordered)
        lay.addWidget(self.list_queue, 1)
        hint = QLabel("Arrastra las canciones para cambiar el orden de la cola.")
        hint.setObjectName("muted")
        lay.addWidget(hint)
        return page

    def _build_playlists_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("playlistsPage")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(10)
        lbl = QLabel("Playlists")
        lbl.setObjectName("sectionTitle")
        lay.addWidget(lbl)

        cols = QHBoxLayout()
        cols.setSpacing(12)

        left = QVBoxLayout()
        left.setSpacing(8)
        self.list_playlists = PlaylistDropList()
        self.list_playlists.setObjectName("playlistList")
        self.list_playlists.setMaximumWidth(260)
        self.list_playlists.setAcceptDrops(True)
        self.list_playlists.setDragDropMode(QAbstractItemView.DropOnly)
        self.list_playlists.currentRowChanged.connect(self._on_playlist_selected)
        self.list_playlists.songs_dropped.connect(self._on_playlist_songs_dropped)
        left.addWidget(self.list_playlists, 1)
        pl_btns = QHBoxLayout()
        pl_btns.setSpacing(6)
        pl_btns.addWidget(self._action_button("Nueva", self.on_new_playlist, primary=True))
        self.btn_rename_pl = self._action_button("Renombrar", self.on_rename_playlist)
        pl_btns.addWidget(self.btn_rename_pl)
        self.btn_delete_pl = self._action_button("Eliminar", self.on_delete_playlist)
        pl_btns.addWidget(self.btn_delete_pl)
        left.addLayout(pl_btns)
        cols.addLayout(left, 1)

        right = QVBoxLayout()
        right.setSpacing(8)
        header_row = QHBoxLayout()
        header_row.setSpacing(8)
        self.lbl_pl_title = QLabel("Selecciona o crea una playlist")
        self.lbl_pl_title.setObjectName("nowTitle")
        header_row.addWidget(self.lbl_pl_title, 1)
        header_row.addWidget(self._action_button("Exportar…", self.on_export_playlists))
        header_row.addWidget(self._action_button("Importar…", self.on_import_playlists))
        right.addLayout(header_row)
        self.list_pl_tracks = ReorderListWidget()
        self.list_pl_tracks.setDragDropMode(QAbstractItemView.InternalMove)
        self.list_pl_tracks.setDefaultDropAction(Qt.MoveAction)
        self.list_pl_tracks.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list_pl_tracks.itemDoubleClicked.connect(self._on_playlist_track_double_click)
        self.list_pl_tracks.order_changed.connect(self._on_playlist_reordered)
        right.addWidget(self.list_pl_tracks, 1)
        tr_btns = QHBoxLayout()
        tr_btns.setSpacing(8)
        self.btn_play_pl = self._action_button("▶  Reproducir lista", self.on_play_playlist, primary=True)
        tr_btns.addWidget(self.btn_play_pl)
        tr_btns.addWidget(self._action_button("＋  Añadir a la cola", self.on_add_playlist_to_queue))
        self.btn_remove_pl_track = self._action_button("Quitar de la playlist", self.on_remove_playlist_track)
        tr_btns.addWidget(self.btn_remove_pl_track)
        tr_btns.addStretch(1)
        right.addLayout(tr_btns)
        cols.addLayout(right, 3)
        lay.addLayout(cols, 1)
        return page

    def _build_downloads_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("downloadsPage")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(8)
        lbl = QLabel("Descargas")
        lbl.setObjectName("sectionTitle")
        lay.addWidget(lbl)

        sub1 = QLabel("Cola de descargas")
        sub1.setObjectName("nowTitle")
        lay.addWidget(sub1)
        dl_actions = QHBoxLayout()
        dl_actions.setSpacing(8)
        dl_actions.addWidget(
            self._action_button("⏸ Pausar / Reanudar", self.on_toggle_pause_download)
        )
        dl_actions.addWidget(self._action_button("Cancelar", self.on_cancel_download))
        dl_actions.addWidget(self._action_button("Reintentar", self.on_retry_download))
        dl_actions.addWidget(
            self._action_button("Limpiar finalizadas", self.on_clear_finished_downloads)
        )
        dl_actions.addStretch(1)
        lay.addLayout(dl_actions)

        self.table_dlq = QTableWidget(0, 3)
        self.table_dlq.setHorizontalHeaderLabels(["Canción", "Estado", "Progreso"])
        self.table_dlq.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table_dlq.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table_dlq.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table_dlq.setShowGrid(False)
        self.table_dlq.setWordWrap(False)
        self.table_dlq.setTextElideMode(Qt.ElideRight)
        self.table_dlq.verticalHeader().setVisible(False)
        hdr = self.table_dlq.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.Fixed)
        self.table_dlq.setColumnWidth(2, 190)
        self.table_dlq.verticalHeader().setDefaultSectionSize(34)
        lay.addWidget(self.table_dlq, 1)

        sub2 = QLabel("Biblioteca offline")
        sub2.setObjectName("nowTitle")
        lay.addWidget(sub2)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addWidget(
            self._action_button("▶  Reproducir (offline)", self.on_play_download_selected, primary=True)
        )
        actions.addWidget(self._action_button("Abrir carpeta", self.on_open_download_folder))
        actions.addWidget(self._action_button("Añadir archivos…", self.on_add_local_files))
        actions.addWidget(self._action_button("Añadir carpeta…", self.on_add_local_folder))
        actions.addWidget(
            self._action_button("Quitar de la biblioteca", self.on_remove_download_selected)
        )
        actions.addStretch(1)
        lay.addLayout(actions)

        self.list_downloads = QListWidget()
        self.list_downloads.itemDoubleClicked.connect(
            lambda _it: self.on_play_download_selected()
        )
        lay.addWidget(self.list_downloads, 2)
        return page

    def _build_favorites_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("favoritesPage")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(10)
        lbl = QLabel("Favoritos")
        lbl.setObjectName("sectionTitle")
        lay.addWidget(lbl)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addWidget(
            self._action_button("▶  Reproducir", self.on_play_favorite_selected, primary=True)
        )
        actions.addWidget(self._action_button("＋  Añadir a la cola", self.on_add_favorite_to_queue))
        actions.addWidget(self._action_button("Quitar de favoritos", self.on_remove_favorite_selected))
        actions.addStretch(1)
        lay.addLayout(actions)
        self.list_favorites = QListWidget()
        self.list_favorites.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list_favorites.itemDoubleClicked.connect(
            lambda _it: self.on_play_favorite_selected()
        )
        lay.addWidget(self.list_favorites, 1)
        hint = QLabel("Marca canciones con el botón «★ Favorito» en los resultados de búsqueda.")
        hint.setObjectName("muted")
        lay.addWidget(hint)
        return page

    def _build_history_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("historyPage")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(10)
        lbl = QLabel("Historial de reproducción")
        lbl.setObjectName("sectionTitle")
        lay.addWidget(lbl)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addWidget(
            self._action_button("▶  Reproducir", self.on_play_history_selected, primary=True)
        )
        actions.addWidget(self._action_button("＋  Añadir a la cola", self.on_add_history_to_queue))
        actions.addWidget(self._action_button("Limpiar historial", self.on_clear_history))
        actions.addStretch(1)
        lay.addLayout(actions)
        self.list_history = QListWidget()
        self.list_history.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list_history.itemDoubleClicked.connect(
            lambda _it: self.on_play_history_selected()
        )
        lay.addWidget(self.list_history, 1)
        hint = QLabel("Se guardan las últimas 100 canciones reproducidas.")
        hint.setObjectName("muted")
        lay.addWidget(hint)
        return page

    def _build_video_page(self) -> QWidget:
        """Panel donde se ve el vídeo de la canción que está sonando."""
        page = QWidget()
        page.setObjectName("videoPage")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(10)

        head = QHBoxLayout()
        lbl = QLabel("Vídeo")
        lbl.setObjectName("sectionTitle")
        head.addWidget(lbl)
        head.addStretch(1)
        lbl_q = QLabel("Calidad:")
        lbl_q.setObjectName("muted")
        head.addWidget(lbl_q)
        self.cmb_video_quality = QComboBox()
        for key, text in VIDEO_QUALITIES:
            self.cmb_video_quality.addItem(text, key)
        wanted = str(self.cfg.get("video_quality", "auto")).lower()
        idx = self.cmb_video_quality.findData(wanted)
        if idx >= 0:
            self.cmb_video_quality.setCurrentIndex(idx)
        self.cmb_video_quality.setToolTip(
            "Calidad del vídeo. YouTube solo sirve así hasta 720p (imagen y sonido en el mismo archivo)."
        )
        self.cmb_video_quality.currentIndexChanged.connect(self._on_video_quality_changed)
        head.addWidget(self.cmb_video_quality)
        self.btn_back_to_audio = QPushButton("♫  Solo audio")
        self.btn_back_to_audio.setToolTip("Volver al modo audio (no se descarga vídeo)")
        self.btn_back_to_audio.clicked.connect(lambda: self.set_video_mode(False))
        head.addWidget(self.btn_back_to_audio)
        lay.addLayout(head)

        self.video_host = QFrame()
        self.video_host.setObjectName("videoHost")
        self.video_host.setMinimumHeight(260)
        self.video_host.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.video_host.setAttribute(Qt.WA_NativeWindow, True)
        lay.addWidget(self.video_host, 1)

        self.lbl_video_hint = QLabel(
            "El vídeo usa la misma cola y los mismos controles de la barra inferior. "
            "Si no suena nada, reproduce algo desde Buscar, Cola o una playlist."
        )
        self.lbl_video_hint.setObjectName("muted")
        self.lbl_video_hint.setWordWrap(True)
        lay.addWidget(self.lbl_video_hint)
        return page

    # ---------------------------------------------------------- modo vídeo
    def _video_height(self) -> int:
        """Altura máxima pedida en el desplegable de calidad (0 = la mejor progresiva)."""
        try:
            return int(self.cmb_video_quality.currentData())
        except (TypeError, ValueError):
            return 0

    def _attach_video_output(self) -> None:
        if self.player is None:
            return
        try:
            self.video_host.setAttribute(Qt.WA_NativeWindow, True)
            self.player.set_video_output(int(self.video_host.winId()))
            self.player.set_video(True)
        except Exception as exc:  # noqa: BLE001
            log_event("video output: " + repr(exc))

    def _detach_video_output(self) -> None:
        if self.player is None:
            return
        self.player.set_video(False)
        try:
            self.player.set_video_output(0)
        except Exception:
            pass

    def on_toggle_video(self) -> None:
        self.set_video_mode(not self.video_mode)

    def set_video_mode(self, on: bool) -> None:
        """Cambia entre audio (solo sonido) y vídeo, reiniciando la canción en el mismo punto."""
        on = bool(on)
        if on == self.video_mode:
            self.btn_video.setChecked(on)
            return
        position = 0
        try:
            if self.player is not None and self.current is not None:
                position = self.player.get_time()
        except Exception:
            position = 0
        self.video_mode = on
        self.cfg["video_mode"] = on
        if self._persist:
            save_config(self.cfg)
        self.btn_video.setChecked(on)
        if on:
            if self.nav.currentRow() != self._video_nav_index:
                self._page_before_video = self.nav.currentRow()
            self.nav.setCurrentRow(self._video_nav_index)
            self._attach_video_output()
            self._status("Modo vídeo: se verá la imagen de lo que suena.")
        else:
            self._detach_video_output()
            back = self._page_before_video
            if not (0 <= back < self.nav.count()) or back == self._video_nav_index:
                back = 0
            self.nav.setCurrentRow(back)
            self._status("Modo audio: solo sonido.")
        if self.current is not None:
            self._replay_current_at(position)

    def _replay_current_at(self, position_ms: int = 0) -> None:
        """Reinicia la canción actual en el modo activo y la deja en el mismo punto."""
        song = self.current
        if song is None or self.player is None:
            return
        try:
            start = max(0, int(position_ms or 0))
            self.play_song(song, add_to_queue=False, start_ms=start)
        except Exception as exc:  # noqa: BLE001
            log_event("replay mode: " + repr(exc))

    def _on_nav_changed(self, row: int) -> None:
        """Navegación lateral: entrar en «Vídeo» activa el modo vídeo.

        Salir de la página Vídeo no lo desactiva: el botón 🎬 (o «Solo audio»)
        es quien decide, y mientras tanto el vídeo sigue sonando aunque estés
        mirando otra página.
        """
        if row < 0:
            return
        self.stack.setCurrentIndex(row)
        if row == self._video_nav_index:
            if not self.video_mode:
                self._page_before_video = self._last_nav_row
                self.set_video_mode(True)
            return
        self._page_before_video = row
        self._last_nav_row = row

    def _on_video_quality_changed(self, _index) -> None:
        self.cfg["video_quality"] = str(self.cmb_video_quality.currentData() or "auto")
        if self._persist:
            save_config(self.cfg)
        if self.video_mode and self.current is not None:
            position = 0
            try:
                position = self.player.get_time() if self.player is not None else 0
            except Exception:
                position = 0
            self._status("Cambiando la calidad del vídeo…")
            self._replay_current_at(position)

    def _build_player_bar(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName("playerBar")
        bar.setFixedHeight(92)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(14, 8, 16, 10)
        lay.setSpacing(12)

        self.lbl_art = QLabel("♪")
        self.lbl_art.setObjectName("artPlaceholder")
        self.lbl_art.setFixedSize(64, 64)
        self.lbl_art.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.lbl_art)

        info = QVBoxLayout()
        info.setSpacing(2)
        info.addStretch(1)
        self.lbl_now_title = QLabel("Nada en reproducción")
        self.lbl_now_title.setObjectName("nowTitle")
        self.lbl_now_channel = QLabel("")
        self.lbl_now_channel.setObjectName("nowChannel")
        info.addWidget(self.lbl_now_title)
        info.addWidget(self.lbl_now_channel)
        info.addStretch(1)
        info.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(info, 1)

        center = QVBoxLayout()
        center.setSpacing(4)
        controls = QHBoxLayout()
        controls.setSpacing(4)
        controls.addStretch(1)
        self.btn_prev = QPushButton("⏮")
        self.btn_prev.setObjectName("iconButton")
        self.btn_prev.setToolTip("Anterior")
        self.btn_prev.clicked.connect(self.on_prev_track)
        controls.addWidget(self.btn_prev)
        self.btn_play = QPushButton("▶")
        self.btn_play.setObjectName("playButton")
        self.btn_play.setToolTip("Reproducir / Pausa")
        self.btn_play.clicked.connect(self.on_play_pause)
        controls.addWidget(self.btn_play)
        self.btn_next = QPushButton("⏭")
        self.btn_next.setObjectName("iconButton")
        self.btn_next.setToolTip("Siguiente")
        self.btn_next.clicked.connect(self.on_next_track)
        controls.addWidget(self.btn_next)
        controls.addSpacing(10)
        self.btn_shuffle = QPushButton("🔀")
        self.btn_shuffle.setObjectName("iconButton")
        self.btn_shuffle.setCheckable(True)
        self.btn_shuffle.setToolTip("Aleatorio")
        self.btn_shuffle.clicked.connect(self.on_toggle_shuffle)
        controls.addWidget(self.btn_shuffle)
        self.btn_repeat = QPushButton("🔁")
        self.btn_repeat.setObjectName("iconButton")
        self.btn_repeat.setToolTip("Repetir")
        self.btn_repeat.clicked.connect(self.on_cycle_repeat)
        controls.addWidget(self.btn_repeat)
        controls.addSpacing(10)
        self.btn_timer = QPushButton("⏱")
        self.btn_timer.setObjectName("iconButton")
        self.btn_timer.setToolTip("Temporizador de apagado")
        self.btn_timer.clicked.connect(self.on_sleep_timer_menu)
        controls.addWidget(self.btn_timer)
        self.btn_mini = QPushButton("🗗")
        self.btn_mini.setObjectName("iconButton")
        self.btn_mini.setToolTip("Mini-reproductor flotante")
        self.btn_mini.clicked.connect(self.on_toggle_mini_player)
        controls.addWidget(self.btn_mini)
        controls.addSpacing(10)
        self.btn_video = QPushButton("🎬")
        self.btn_video.setObjectName("iconButton")
        self.btn_video.setCheckable(True)
        self.btn_video.setToolTip("Ver el vídeo (activado) o solo escuchar el audio")
        self.btn_video.setChecked(self.video_mode)
        self.btn_video.clicked.connect(self.on_toggle_video)
        controls.addWidget(self.btn_video)
        controls.addStretch(1)
        center.addLayout(controls)

        seek_row = QHBoxLayout()
        seek_row.setSpacing(8)
        self.lbl_time_cur = QLabel("0:00")
        self.lbl_time_total = QLabel("0:00")
        self.lbl_time_cur.setObjectName("muted")
        self.lbl_time_total.setObjectName("muted")
        self.slider_seek = QSlider(Qt.Horizontal)
        self.slider_seek.setRange(0, 1000)
        self.slider_seek.setValue(0)
        self.slider_seek.sliderPressed.connect(self._on_seek_pressed)
        self.slider_seek.sliderReleased.connect(self._on_seek_released)
        seek_row.addWidget(self.lbl_time_cur)
        seek_row.addWidget(self.slider_seek, 1)
        seek_row.addWidget(self.lbl_time_total)
        center.addLayout(seek_row)
        lay.addLayout(center, 2)

        vol = QHBoxLayout()
        vol.setSpacing(6)
        lbl_vol = QLabel("🔊")
        lbl_vol.setObjectName("muted")
        vol.addWidget(lbl_vol)
        self.slider_volume = QSlider(Qt.Horizontal)
        self.slider_volume.setRange(0, 100)
        self.slider_volume.setValue(int(self.cfg.get("volume", 80)))
        self.slider_volume.setFixedWidth(110)
        self.slider_volume.valueChanged.connect(self.on_volume_changed)
        vol.addWidget(self.slider_volume)
        lay.addLayout(vol)
        return bar

    # ------------------------------------------------------------- utilidades
    def _make_placeholder_thumb(self) -> QPixmap:
        pix = QPixmap(THUMB_W, THUMB_H)
        pix.fill(QColor(0, 0, 0, 0))
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setBrush(QColor(self.pal["elevated"]))
        p.setPen(QColor(self.pal["border"]))
        p.drawRoundedRect(0, 0, THUMB_W - 1, THUMB_H - 1, 6, 6)
        p.setPen(QColor(self.pal["muted"]))
        p.drawText(pix.rect(), Qt.AlignCenter, "♪")
        p.end()
        return pix

    def _warn(self, title: str, message: str) -> None:
        QMessageBox.warning(self, title, message)

    def _info(self, title: str, message: str) -> None:
        QMessageBox.information(self, title, message)

    def _status(self, message: str) -> None:
        self.statusBar().showMessage(message)

    # ------------------------------------------------------------- búsqueda
    def on_search(self) -> None:
        if self._loading_search:
            return
        text = self.edt_search.text().strip()
        if not text:
            self._status("Escribe algo para buscar.")
            return
        playlist_url = parse_youtube_playlist_url(text)
        direct = parse_youtube_url(text) if not playlist_url else ""
        if playlist_url:
            self._last_search = {
                "mode": "playlist",
                "url": playlist_url,
                "text": text,
                "offset": 0,
            }
        elif direct:
            self._last_search = {
                "mode": "url",
                "url": direct,
                "text": text,
                "offset": 0,
            }
        else:
            self._last_search = {"mode": "query", "text": text, "offset": 0}
            self._remember_search(text)
        self._start_search(append=False)

    def _remember_search(self, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        history = push_search_history(self.cfg.get("search_history") or [], text)
        self.cfg["search_history"] = history
        try:
            self._search_model.setStringList(history)
        except Exception:
            pass
        if self._persist:
            save_config(self.cfg)

    def on_load_more(self) -> None:
        if self._loading_search or not self._last_search:
            return
        if self._last_search.get("mode") != "query":
            return
        self._last_search["offset"] = len(self._search_results)
        self._start_search(append=True)

    def _on_sort_changed(self, _index) -> None:
        if self._loading_search or not self._last_search:
            return
        if self._last_search.get("mode") == "query":
            self._last_search["offset"] = 0
            self._start_search(append=False)

    def _start_search(self, append: bool) -> None:
        st = self._last_search or {}
        self._loading_search = True
        self.btn_search.setEnabled(False)
        self._update_load_more_btn()
        mode = st.get("mode", "query")
        if mode == "playlist":
            self._status("Leyendo playlist de YouTube…")
        elif mode == "url":
            self._status("Leyendo enlace de YouTube…")
        else:
            self._status(f"Buscando «{st.get('text', '')}»…")
        cfg = dict(self.cfg)
        sort_by = self.cmb_sort.currentData() if mode == "query" else "relevance"
        offset = int(st.get("offset", 0))

        def worker() -> None:
            try:
                if mode == "playlist":
                    songs = fetch_playlist(str(st.get("url")), 50, cfg)
                elif mode == "url":
                    songs = [get_song_info(str(st.get("url")), cfg)]
                else:
                    songs = search_youtube(
                        str(st.get("text")),
                        15,
                        cfg,
                        offset=offset,
                        sort_by=sort_by,
                    )
            except Exception as exc:  # noqa: BLE001
                self.bridge.search_error.emit(str(exc))
                return
            self.bridge.search_done.emit((songs, append))

        threading.Thread(target=worker, daemon=True).start()

    def _on_search_done(self, payload) -> None:
        self._loading_search = False
        self.btn_search.setEnabled(True)
        append = False
        if isinstance(payload, tuple) and len(payload) == 2:
            songs, append = payload
        else:
            songs = payload
        new_songs = list(songs or [])
        if append:
            existing = {s.id for s in self._search_results}
            for song in new_songs:
                if song.id not in existing:
                    self._search_results.append(song)
                    existing.add(song.id)
        else:
            self._search_results = new_songs
        visible = self._refresh_search_table()
        if append and new_songs:
            new_ids = {s.id for s in new_songs}
            for row, song in enumerate(visible):
                if song.id in new_ids:
                    item = self.table_search.item(row, 0)
                    if item is not None:
                        self.table_search.scrollToItem(item, QAbstractItemView.PositionAtTop)
                    break
        mode = (self._last_search or {}).get("mode")
        hidden = len(self._search_results) - len(visible)
        hidden_txt = f" ({hidden} oculta(s) por los filtros)" if hidden else ""
        if self._search_results:
            if not visible:
                self._status(
                    f"{len(self._search_results)} resultado(s), pero todos ocultos por los filtros."
                )
            elif mode == "playlist":
                self._status(f"Playlist cargada: {len(visible)} canción(es){hidden_txt}.")
            else:
                self._status(
                    f"{len(visible)} resultado(s){hidden_txt}. Doble clic para reproducir."
                )
        else:
            self._status("Sin resultados.")
        self._update_load_more_btn()
        self._request_thumbs(visible)

    def _update_load_more_btn(self) -> None:
        """Muestra «Cargar más canciones» al pie de la lista solo si quedan resultados por pedir."""
        mode = (self._last_search or {}).get("mode")
        can = bool(mode == "query" and self._search_results and len(self._search_results) < 100)
        self.btn_load_more.setVisible(can)
        self.btn_load_more.setEnabled(bool(can and not self._loading_search))
        self.btn_load_more.setText(
            "Cargando…" if (can and self._loading_search) else "⟳  Cargar más canciones"
        )

    def _refresh_search_table(self) -> list[Song]:
        """Vuelve a pintar los resultados aplicando los filtros activos."""
        hidden_ids: set[str] = set()
        if bool(self.cfg.get("search_hide_downloaded", False)):
            hidden_ids.update(str(d.get("id")) for d in self.downloads if d.get("id"))
        if bool(self.cfg.get("search_hide_favorites", False)):
            hidden_ids.update(str(f.get("id")) for f in self.favorites if f.get("id"))
        try:
            min_s = int(self.cfg.get("filter_min_duration", 0) or 0) * 60
            max_s = int(self.cfg.get("filter_max_duration", 0) or 0) * 60
        except (TypeError, ValueError):
            min_s = max_s = 0
        visible = filter_songs(self._search_results, hidden_ids, min_s, max_s)
        self.table_search.setRowCount(0)
        for row, song in enumerate(visible):
            self.table_search.insertRow(row)
            title_item = QTableWidgetItem(song.title)
            title_item.setData(Qt.UserRole, song)
            title_item.setIcon(QIcon(self._thumb_cache.get(song.id, self._placeholder_thumb)))
            self.table_search.setItem(row, 0, title_item)
            ch_item = QTableWidgetItem(song.channel or "—")
            ch_item.setData(Qt.UserRole, song)
            self.table_search.setItem(row, 1, ch_item)
            dur_item = QTableWidgetItem(song.duration_text)
            dur_item.setTextAlignment(Qt.AlignCenter)
            self.table_search.setItem(row, 2, dur_item)
        self._refresh_search_marks()
        return visible

    def _on_filters_changed(self, *_args) -> None:
        self.cfg["search_hide_downloaded"] = bool(self.chk_hide_downloaded.isChecked())
        self.cfg["search_hide_favorites"] = bool(self.chk_hide_favorites.isChecked())
        self.cfg["filter_min_duration"] = int(self.spn_min_dur.value())
        self.cfg["filter_max_duration"] = int(self.spn_max_dur.value())
        if self._persist:
            save_config(self.cfg)
        if not self._search_results:
            return
        visible = self._refresh_search_table()
        hidden = len(self._search_results) - len(visible)
        self._status(
            f"Filtros aplicados: {len(visible)} de {len(self._search_results)} resultado(s) visibles."
        )
        if hidden and not visible:
            self._status("Todos los resultados están ocultos por los filtros.")

    def _on_search_error(self, message: str) -> None:
        self._loading_search = False
        self.btn_search.setEnabled(True)
        self._update_load_more_btn()
        log_event("search_error: " + message)
        self._status("Error en la búsqueda.")
        self._warn("Búsqueda", message)

    def selected_search_songs(self) -> list[Song]:
        rows = sorted({idx.row() for idx in self.table_search.selectedIndexes()})
        songs: list[Song] = []
        for row in rows:
            item = self.table_search.item(row, 0)
            if item is not None:
                song = item.data(Qt.UserRole)
                if isinstance(song, Song):
                    songs.append(song)
        return songs

    def _search_context_menu(self, pos) -> None:
        index = self.table_search.indexAt(pos)
        if not index.isValid():
            return
        row = index.row()
        if row not in {i.row() for i in self.table_search.selectedIndexes()}:
            self.table_search.selectRow(row)
        songs = self.selected_search_songs()
        if not songs:
            return
        menu = QMenu(self)
        menu.addAction("▶  Reproducir").triggered.connect(self.on_play_selected_search)
        menu.addAction("＋  Añadir a la cola").triggered.connect(self.on_add_search_to_queue)
        menu.addAction("⬇  Descargar").triggered.connect(self.on_download_selected)
        menu.addAction("★  Favorito").triggered.connect(self.on_toggle_favorite_selected)
        menu.addSeparator()
        menu.addAction("🔗  Copiar enlace").triggered.connect(self.on_copy_link_selected)
        menu.addAction("🌐  Abrir en YouTube").triggered.connect(
            self.on_open_in_youtube_selected
        )
        menu.addSeparator()
        self._populate_playlist_menu(menu, songs)
        menu.exec(self.table_search.viewport().mapToGlobal(pos))

    def on_play_selected_search(self) -> None:
        songs = self.selected_search_songs()
        if not songs:
            self._status("Selecciona una canción primero.")
            return
        self.play_song(songs[0])

    def on_add_search_to_queue(self) -> None:
        songs = self.selected_search_songs()
        if not songs:
            self._status("Selecciona canciones para añadir a la cola.")
            return
        for song in songs:
            self.queue.append(song)
        self._shuffle_used.clear()
        self._refresh_queue_list()
        self._persist_queue()
        self._status(f"{len(songs)} canción(es) añadida(s) a la cola.")

    def on_add_selected_to_playlist(self) -> None:
        songs = self.selected_search_songs()
        if not songs:
            self._status("Selecciona canciones para añadir a una playlist.")
            return
        menu = QMenu(self)
        self._populate_playlist_menu(menu, songs)
        menu.exec(self.btn_add_search_pl.mapToGlobal(self.btn_add_search_pl.rect().bottomLeft()))

    def on_download_selected(self) -> None:
        songs = self.selected_search_songs()
        if not songs:
            self._status("Selecciona canciones para descargar.")
            return
        self.enqueue_downloads(songs)

    # ------------------------------------------------------------- miniaturas
    def _request_thumbs(self, songs: list[Song]) -> None:
        pending = []
        for song in songs:
            if not song.thumbnail or song.id in self._thumb_cache or song.id in self._thumb_requested:
                continue
            self._thumb_requested.add(song.id)
            pending.append((song.id, song.thumbnail))
        if not pending:
            return

        def worker() -> None:
            headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
            for song_id, url in pending:
                try:
                    r = requests.get(url, timeout=8, headers=headers)
                    if r.status_code == 200 and len(r.content) < 3_000_000:
                        self.bridge.thumb_ready.emit(song_id, r.content)
                except Exception:
                    continue

        threading.Thread(target=worker, daemon=True).start()

    def _on_thumb_ready(self, song_id: str, data: bytes) -> None:
        pix = QPixmap()
        if not pix.loadFromData(data):
            return
        scaled = pix.scaled(
            THUMB_W, THUMB_H, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation
        )
        self._thumb_cache[song_id] = scaled
        self._art_cache[song_id] = pix.scaled(
            64, 64, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation
        )
        icon = QIcon(scaled)
        for row in range(self.table_search.rowCount()):
            item = self.table_search.item(row, 0)
            if item is not None:
                song = item.data(Qt.UserRole)
                if isinstance(song, Song) and song.id == song_id:
                    item.setIcon(icon)
        if self.current is not None and self.current.id == song_id:
            self._set_art_from_pixmap(pix)

    # ------------------------------------------------------------- cola
    def _refresh_queue_list(self) -> None:
        self.list_queue.clear()
        for i, song in enumerate(self.queue):
            prefix = "▶  " if i == self.queue_index else f"{i + 1}.  "
            text = f"{prefix}{song.title}"
            if song.channel:
                text += f"  —  {song.channel}"
            text += f"   [{song.duration_text}]"
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, song)
            if i == self.queue_index:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
                item.setForeground(QColor(self.pal["accent"]))
            self.list_queue.addItem(item)
        self._update_queue_total()

    def _update_queue_total(self) -> None:
        count = len(self.queue)
        if not count:
            self.lbl_queue_total.setText("La cola está vacía.")
            return
        total = total_duration_text([s.duration for s in self.queue])
        self.lbl_queue_total.setText(f"{count} canción(es) · duración total {total}")

    def _highlight_current_in(self, widget: QListWidget) -> None:
        """Pinta en acento la canción que suena dentro de una lista."""
        cur_id = str(self.current.id) if self.current is not None else ""
        accent = QColor(self.pal["accent"])
        for i in range(widget.count()):
            item = widget.item(i)
            if item is None:
                continue
            song = item.data(Qt.UserRole)
            is_current = bool(cur_id) and isinstance(song, Song) and str(song.id) == cur_id
            font = item.font()
            if bool(font.bold()) != is_current:
                font.setBold(is_current)
                item.setFont(font)
            item.setForeground(accent if is_current else QBrush())

    def _update_current_highlights(self) -> None:
        for widget in (
            getattr(self, "list_pl_tracks", None),
            getattr(self, "list_favorites", None),
            getattr(self, "list_history", None),
            getattr(self, "list_downloads", None),
        ):
            if widget is not None:
                self._highlight_current_in(widget)

    def play_index(self, index: int) -> None:
        if 0 <= index < len(self.queue):
            self.queue_index = index
            self._refresh_queue_list()
            self._persist_queue()
            self.play_song(self.queue[index], add_to_queue=False)

    def on_play_queue_selected(self) -> None:
        row = self.list_queue.currentRow()
        if row < 0:
            self._status("Selecciona una canción de la cola.")
            return
        self.play_index(row)

    def on_remove_queue_selected(self) -> None:
        row = self.list_queue.currentRow()
        if row < 0 or row >= len(self.queue):
            return
        removing_current = row == self.queue_index
        self.queue.pop(row)
        if row < self.queue_index:
            self.queue_index -= 1
        elif removing_current:
            self.queue_index = -1
            self._stop_and_reset_player()
        self._shuffle_used.clear()
        self._refresh_queue_list()
        self._persist_queue()

    def on_clear_queue(self) -> None:
        if not self.queue:
            return
        if (
            QMessageBox.question(
                self, "Vaciar cola", "¿Vaciar toda la cola de reproducción?"
            )
            != QMessageBox.Yes
        ):
            return
        self.queue.clear()
        self.queue_index = -1
        self._shuffle_used.clear()
        self._stop_and_reset_player()
        self._refresh_queue_list()
        self._persist_queue()
        self._status("Cola vaciada.")

    def _on_queue_reordered(self) -> None:
        old_current = (
            self.queue[self.queue_index] if 0 <= self.queue_index < len(self.queue) else None
        )
        new_queue: list[Song] = []
        for i in range(self.list_queue.count()):
            item = self.list_queue.item(i)
            song = item.data(Qt.UserRole) if item is not None else None
            if isinstance(song, Song):
                new_queue.append(song)
        if len(new_queue) != len(self.queue):
            self._refresh_queue_list()
            return
        self.queue = new_queue
        if old_current is not None:
            idx = next((i for i, s in enumerate(self.queue) if s is old_current), -1)
            if idx < 0:
                idx = next((i for i, s in enumerate(self.queue) if s.id == old_current.id), -1)
            self.queue_index = idx
        self._shuffle_used.clear()
        self._refresh_queue_list()
        self._persist_queue()
        self._status("Orden de la cola actualizado.")

    def _stop_and_reset_player(self) -> None:
        self._play_token += 1
        self._end_handled = True
        self._awaiting_start = False
        if self.player is not None:
            self.player.stop()
        self.current = None
        if self._smtc is not None and getattr(self._smtc, "available", False):
            self._smtc.set_state(False, stopped=True)
            self._smtc.set_track("", "", "", "")
        self.lbl_now_title.setText("Nada en reproducción")
        self.lbl_now_channel.setText("")
        self.lbl_art.setPixmap(QPixmap())
        self.lbl_art.setText("♪")
        self.slider_seek.blockSignals(True)
        self.slider_seek.setRange(0, 1000)
        self.slider_seek.setValue(0)
        self.slider_seek.blockSignals(False)
        self.lbl_time_cur.setText("0:00")
        self.lbl_time_total.setText("0:00")
        self._set_play_icon(False)
        self._update_current_highlights()
        self._update_mini_player()

    # ------------------------------------------------------------- playlists
    def _current_playlist(self) -> dict | None:
        row = self.list_playlists.currentRow()
        if 0 <= row < len(self.playlists):
            return self.playlists[row]
        return None

    def _refresh_playlists_ui(self, select_name: str | None = None) -> None:
        if select_name is None:
            pl = self._current_playlist()
            select_name = pl["name"] if pl else None
        self.list_playlists.blockSignals(True)
        self.list_playlists.clear()
        target = -1
        for i, pl in enumerate(self.playlists):
            item = QListWidgetItem(f"{pl['name']}  ({len(pl.get('songs', []))})")
            item.setData(Qt.UserRole, pl["name"])
            self.list_playlists.addItem(item)
            if pl["name"] == select_name:
                target = i
        self.list_playlists.blockSignals(False)
        if self.playlists:
            if target < 0:
                target = 0
            self.list_playlists.setCurrentRow(target)
        self._on_playlist_selected()

    def _on_playlist_selected(self, _row=None) -> None:
        pl = self._current_playlist()
        self.list_pl_tracks.clear()
        has_pl = pl is not None
        for btn in (self.btn_play_pl, self.btn_remove_pl_track, self.btn_rename_pl, self.btn_delete_pl):
            btn.setEnabled(has_pl)
        if not pl:
            self.lbl_pl_title.setText("Selecciona o crea una playlist")
            return
        pl_songs = [Song.from_dict(d) for d in pl.get("songs", [])]
        total = total_duration_text([s.duration for s in pl_songs])
        self.lbl_pl_title.setText(
            f"{pl['name']}  ·  {len(pl_songs)} canción(es)  ·  duración total {total}"
        )
        for song in pl_songs:
            text = song.title
            if song.channel:
                text += f"  —  {song.channel}"
            text += f"   [{song.duration_text}]"
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, song)
            self.list_pl_tracks.addItem(item)
        self._highlight_current_in(self.list_pl_tracks)

    def _on_playlist_reordered(self) -> None:
        pl = self._current_playlist()
        if not pl:
            return
        songs: list[dict] = []
        for i in range(self.list_pl_tracks.count()):
            item = self.list_pl_tracks.item(i)
            song = item.data(Qt.UserRole) if item is not None else None
            if isinstance(song, Song):
                songs.append(song.to_dict())
        if len(songs) != len(pl.get("songs", [])):
            self._on_playlist_selected()
            return
        pl["songs"] = songs
        save_playlists(self.playlists)
        self._refresh_playlists_ui(select_name=pl["name"])
        self._status("Orden de la playlist actualizado.")

    def _start_playlist(self, pl: dict, start_row: int = 0) -> None:
        songs = [Song.from_dict(s) for s in pl.get("songs", [])]
        if not songs:
            self._status("La playlist está vacía.")
            return
        self.queue = songs
        self.queue_index = max(0, min(start_row, len(songs) - 1))
        self._shuffle_used.clear()
        self._refresh_queue_list()
        self._persist_queue()
        self.play_song(self.queue[self.queue_index], add_to_queue=False)

    def on_play_playlist(self) -> None:
        pl = self._current_playlist()
        if pl:
            self._start_playlist(pl, 0)

    def on_add_playlist_to_queue(self) -> None:
        pl = self._current_playlist()
        if not pl or not pl.get("songs"):
            self._status("La playlist está vacía.")
            return
        songs = [Song.from_dict(s) for s in pl["songs"]]
        self.queue.extend(songs)
        self._shuffle_used.clear()
        self._refresh_queue_list()
        self._persist_queue()
        self._status(f"{len(songs)} canción(es) añadida(s) a la cola.")

    def on_remove_playlist_track(self) -> None:
        pl = self._current_playlist()
        row = self.list_pl_tracks.currentRow()
        if not pl or row < 0 or row >= len(pl.get("songs", [])):
            return
        pl["songs"].pop(row)
        save_playlists(self.playlists)
        self._refresh_playlists_ui(select_name=pl["name"])
        self._status("Canción quitada de la playlist.")

    def _on_playlist_track_double_click(self, item: QListWidgetItem) -> None:
        pl = self._current_playlist()
        if pl:
            self._start_playlist(pl, self.list_pl_tracks.row(item))

    def on_new_playlist(self) -> None:
        self._prompt_new_playlist(None)

    def on_rename_playlist(self) -> None:
        pl = self._current_playlist()
        if not pl:
            return
        new_name, ok = QInputDialog.getText(
            self, "Renombrar playlist", "Nuevo nombre:", text=pl["name"]
        )
        if not ok:
            return
        new_name = new_name.strip()
        if not new_name or new_name == pl["name"]:
            return
        if any(p["name"].lower() == new_name.lower() for p in self.playlists):
            self._info("Playlist", f"Ya existe una playlist llamada «{new_name}».")
            return
        old = pl["name"]
        pl["name"] = new_name
        save_playlists(self.playlists)
        self._refresh_playlists_ui(select_name=new_name)
        self._status(f"Playlist «{old}» renombrada a «{new_name}».")

    def on_delete_playlist(self) -> None:
        pl = self._current_playlist()
        if not pl:
            return
        if (
            QMessageBox.question(
                self, "Eliminar playlist", f"¿Eliminar la playlist «{pl['name']}»?"
            )
            != QMessageBox.Yes
        ):
            return
        delete_playlist(self.playlists, pl["name"])
        save_playlists(self.playlists)
        self._refresh_playlists_ui()
        self._status("Playlist eliminada.")

    def _populate_playlist_menu(self, menu: QMenu, songs: list[Song]) -> None:
        for pl in self.playlists:
            name = pl["name"]
            act = menu.addAction(name)
            act.triggered.connect(
                lambda _checked=False, n=name, ss=list(songs): self._add_songs_to_playlist(n, ss)
            )
        if self.playlists:
            menu.addSeparator()
        act_new = menu.addAction("＋  Nueva playlist…")
        act_new.triggered.connect(
            lambda _checked=False, ss=list(songs): self._prompt_new_playlist(ss)
        )

    def _on_playlist_songs_dropped(self, name: str, songs) -> None:
        if not any(pl.get("name") == name for pl in self.playlists):
            return
        self._add_songs_to_playlist(name, list(songs or []))

    def _add_songs_to_playlist(self, name: str, songs: list[Song]) -> None:
        added = 0
        for song in songs:
            if add_song_to_playlist(self.playlists, name, song.to_dict()):
                added += 1
        save_playlists(self.playlists)
        self._refresh_playlists_ui(select_name=name)
        if added:
            self._status(f"{added} canción(es) añadida(s) a «{name}».")
        else:
            self._status(f"Esas canciones ya estaban en «{name}».")

    def _prompt_new_playlist(self, songs: list[Song] | None) -> None:
        name, ok = QInputDialog.getText(self, "Nueva playlist", "Nombre de la playlist:")
        if not ok:
            return
        name = name.strip()
        if not name:
            return
        if not create_playlist(self.playlists, name):
            self._info("Playlist", f"Ya existe una playlist llamada «{name}».")
            return
        if songs:
            for song in songs:
                add_song_to_playlist(self.playlists, name, song.to_dict())
        save_playlists(self.playlists)
        self._refresh_playlists_ui(select_name=name)
        self._status(f"Playlist «{name}» creada.")

    # ------------------------------------------------------------- descargas
    def _refresh_downloads_ui(self) -> None:
        self.list_downloads.clear()
        for kind, source in (("download", self.downloads), ("local", self.local_tracks)):
            for index, data in enumerate(source):
                song = Song.from_dict(data)
                exists = bool(song.local_path and os.path.isfile(song.local_path))
                text = song.title
                if song.channel:
                    text += f"  —  {song.channel}"
                text += f"   [{song.duration_text}]"
                if kind == "local":
                    text += "   · Archivo local"
                if not exists:
                    text += "   (archivo no encontrado)"
                item = QListWidgetItem(text)
                item.setData(Qt.UserRole, song)
                item.setData(Qt.UserRole + 1, (kind, index))
                self.list_downloads.addItem(item)
        self._highlight_current_in(self.list_downloads)

    def on_add_local_files(self) -> None:
        patterns = " ".join("*" + ext for ext in AUDIO_EXTENSIONS)
        files, _selected = QFileDialog.getOpenFileNames(
            self,
            "Añadir archivos de audio a la biblioteca",
            "",
            f"Audio ({patterns});;Todos los archivos (*.*)",
        )
        if files:
            self.add_local_paths(files)

    def on_add_local_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Añadir carpeta de música", "")
        if not folder:
            return
        self.add_local_paths(scan_audio_files(folder))

    def add_local_paths(self, paths) -> int:
        """Añade archivos de audio locales a la biblioteca (sin duplicados)."""
        added = 0
        skipped = 0
        for path in paths or []:
            entry = read_local_audio(str(path))
            if entry is None:
                skipped += 1
                continue
            if add_local_track(self.local_tracks, entry):
                added += 1
            else:
                skipped += 1
        if added:
            save_local_library(self.local_tracks)
            self._refresh_downloads_ui()
        message = f"{added} archivo(s) local(es) añadido(s) a la biblioteca"
        if skipped:
            message += f" ({skipped} omitido(s))"
        self._status(message + ".")
        return added

    def on_play_download_selected(self) -> None:
        item = self.list_downloads.currentItem()
        if item is None:
            self._status("Selecciona una descarga primero.")
            return
        song = item.data(Qt.UserRole)
        if isinstance(song, Song):
            self.play_song(song)

    def on_open_download_folder(self) -> None:
        folder = self.cfg.get("download_dir") or default_download_dir()
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError:
            pass
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def on_remove_download_selected(self) -> None:
        row = self.list_downloads.currentRow()
        if row < 0:
            return
        item = self.list_downloads.item(row)
        info = item.data(Qt.UserRole + 1) if item is not None else None
        kind, index = info if isinstance(info, tuple) and len(info) == 2 else ("download", row)
        source = self.local_tracks if kind == "local" else self.downloads
        if not isinstance(index, int) or index < 0 or index >= len(source):
            return
        origin = "la biblioteca local" if kind == "local" else "la lista de descargas"
        if (
            QMessageBox.question(
                self,
                "Quitar de la biblioteca" if kind == "local" else "Quitar de descargas",
                f"¿Quitar esta canción de {origin}? El archivo no se borra del disco.",
            )
            != QMessageBox.Yes
        ):
            return
        source.pop(index)
        if kind == "local":
            save_local_library(self.local_tracks)
        else:
            save_downloads(self.downloads)
        self._refresh_downloads_ui()
        self._refresh_search_view()
        self._status("Canción quitada de la biblioteca.")

    def enqueue_downloads(self, songs: list[Song]) -> None:
        added = 0
        skipped = 0
        for song in songs:
            if song.is_local:
                skipped += 1
                continue
            if self._local_song_for(song.id) is not None:
                skipped += 1
                continue
            if any(
                t.song.id == song.id
                and t.status in ("queued", "downloading", "paused", "cancelling")
                for t in self.dl_tasks
            ):
                skipped += 1
                continue
            task = DownloadTask(task_id=self._dl_next_id, song=song)
            self._dl_next_id += 1
            self.dl_tasks.append(task)
            added += 1
        if not added:
            self._status(
                f"{skipped} canción(es) ya descargada(s) o en cola."
                if skipped
                else "No hay canciones para descargar."
            )
            return
        self._refresh_dlq_table()
        self._dl_summary_reported = None
        msg = f"{added} descarga(s) en cola…"
        if skipped:
            msg += f" ({skipped} ya descargada(s))"
        self._status(msg)
        self._pump_downloads()

    def _dl_status_text(self, task: DownloadTask) -> str:
        return {
            "queued": "En cola",
            "downloading": "Descargando",
            "paused": "Pausado",
            "cancelling": "Cancelando…",
            "done": "Completada",
            "error": "Error",
            "cancelled": "Cancelada",
        }.get(task.status, task.status)

    def _refresh_dlq_table(self) -> None:
        self.table_dlq.setRowCount(len(self.dl_tasks))
        self._dl_rows.clear()
        self._dl_bars.clear()
        for row, task in enumerate(self.dl_tasks):
            self._dl_rows[task.task_id] = row
            title = task.song.title
            if task.song.channel:
                title += f" — {task.song.channel}"
            it_title = QTableWidgetItem(title)
            it_title.setToolTip(title)
            self.table_dlq.setItem(row, 0, it_title)
            self.table_dlq.setItem(row, 1, QTableWidgetItem(self._dl_status_text(task)))
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(int(task.percent))
            bar.setTextVisible(True)
            bar.setFixedHeight(18)
            self.table_dlq.setCellWidget(row, 2, bar)
            self._dl_bars[task.task_id] = bar

    def _update_dlq_task(self, task: DownloadTask) -> None:
        row = self._dl_rows.get(task.task_id)
        if row is None or row >= self.table_dlq.rowCount():
            self._refresh_dlq_table()
            return
        status_item = self.table_dlq.item(row, 1)
        if status_item is not None:
            status_item.setText(self._dl_status_text(task))
        bar = self._dl_bars.get(task.task_id)
        if bar is not None:
            bar.setValue(int(max(0, min(100, task.percent))))
        title_item = self.table_dlq.item(row, 0)
        if title_item is not None and task.error:
            title_item.setToolTip(task.song.title + "\n" + task.error)

    def _find_dl_task(self, task_id: int) -> DownloadTask | None:
        return next((t for t in self.dl_tasks if t.task_id == task_id), None)

    def _selected_dl_task(self) -> DownloadTask | None:
        row = self.table_dlq.currentRow()
        if 0 <= row < len(self.dl_tasks):
            return self.dl_tasks[row]
        return None

    def _max_concurrent_downloads(self) -> int:
        try:
            return max(1, min(3, int(self.cfg.get("max_concurrent_downloads", 1))))
        except (TypeError, ValueError):
            return 1

    def _pump_downloads(self) -> None:
        limit = self._max_concurrent_downloads()
        while len(self._dl_active) < limit:
            task = next((t for t in self.dl_tasks if t.status == "queued"), None)
            if task is None:
                return
            self._start_download_task(task)

    def _start_download_task(self, task: DownloadTask) -> None:
        task.status = "downloading"
        task.percent = 0
        task.error = ""
        task.message = ""
        task.cancel_event.clear()
        task.pause_event.set()
        task.attempts += 1
        self._dl_active[task.task_id] = task
        self._update_dlq_task(task)
        self._dl_summary_reported = None
        dest = self.cfg.get("download_dir") or default_download_dir()
        cfg = dict(self.cfg)
        self._status(f"Descargando: {task.song.title} (0%)")

        def worker() -> None:
            def cb(pct: int, st: str) -> None:
                self.bridge.dl_progress.emit(task.task_id, int(pct), st)

            try:
                path = download_audio(
                    task.song,
                    dest,
                    cfg,
                    cb,
                    cancel_event=task.cancel_event,
                    pause_event=task.pause_event,
                    keep_partial=bool(cfg.get("keep_partial_downloads", True)),
                )
            except DownloadCancelled:
                self.bridge.dl_cancelled.emit(task.task_id)
                return
            except Exception as exc:  # noqa: BLE001
                self.bridge.dl_failed.emit(task.task_id, str(exc))
                return
            self.bridge.dl_done.emit(task.task_id, path)

        threading.Thread(target=worker, daemon=True).start()

    def _on_dl_progress(self, task_id: int, pct: int, status_text: str) -> None:
        task = self._find_dl_task(task_id)
        if task is None or task.status != "downloading":
            return
        task.percent = max(0, min(100, int(pct)))
        task.message = status_text
        self._update_dlq_task(task)
        self._status(f"Descargando: {task.song.title} ({task.percent}%) — {status_text}")

    def _on_dl_done(self, task_id: int, path: str) -> None:
        task = self._find_dl_task(task_id)
        self._dl_active.pop(task_id, None)
        if task is not None:
            task.status = "done"
            task.percent = 100
            task.filepath = path
            self._update_dlq_task(task)
            local = Song(
                id=task.song.id,
                title=task.song.title,
                channel=task.song.channel,
                duration=task.song.duration,
                thumbnail=task.song.thumbnail,
                url=task.song.url,
                local_path=path,
            )
            upsert_download(self.downloads, local.to_dict())
            save_downloads(self.downloads)
            self._refresh_downloads_ui()
            self._refresh_search_view()
            self._status(f"Descargado: {task.song.title}")
        self._check_downloads_finished()
        QTimer.singleShot(0, self._pump_downloads)

    def _on_dl_failed(self, task_id: int, message: str) -> None:
        task = self._find_dl_task(task_id)
        self._dl_active.pop(task_id, None)
        if task is not None:
            if task.attempts < task.max_attempts:
                task.status = "queued"
                task.percent = 0
                task.error = ""
                self._update_dlq_task(task)
                log_event(
                    f"download_error (reintento {task.attempts + 1}/{task.max_attempts}): "
                    + str(message)
                )
                self._status(
                    f"Fallo en la descarga; reintentando "
                    f"({task.attempts + 1}/{task.max_attempts}): {task.song.title}"
                )
                QTimer.singleShot(1500, self._pump_downloads)
                return
            task.status = "error"
            task.error = message
            self._update_dlq_task(task)
            log_event("download_error: " + str(message))
            self._status("Error en la descarga.")
            self._warn("Descarga", f"{task.song.title}:\n{message}")
        self._check_downloads_finished()
        QTimer.singleShot(0, self._pump_downloads)

    def _on_dl_cancelled(self, task_id: int) -> None:
        task = self._find_dl_task(task_id)
        self._dl_active.pop(task_id, None)
        if task is not None:
            task.status = "cancelled"
            if bool(self.cfg.get("keep_partial_downloads", True)):
                dest = self.cfg.get("download_dir") or default_download_dir()
                if partial_file_for(task.song.id, dest):
                    mb = partial_size_mb(task.song.id, dest)
                    task.message = (
                        f"Parcial guardado ({mb} MB) · Reintentar para reanudar"
                    )
                else:
                    task.message = "Cancelada"
            else:
                task.message = "Cancelada"
            self._update_dlq_task(task)
            self._status(f"Descarga cancelada: {task.song.title}")
        self._check_downloads_finished()
        QTimer.singleShot(0, self._pump_downloads)

    def on_toggle_pause_download(self) -> None:
        task = self._selected_dl_task()
        if task is None:
            self._status("Selecciona una descarga de la cola.")
            return
        if task.status == "downloading":
            task.pause_event.clear()
            task.status = "paused"
            self._update_dlq_task(task)
            self._status(f"Descarga pausada: {task.song.title}")
        elif task.status == "paused":
            task.pause_event.set()
            task.status = "downloading"
            self._update_dlq_task(task)
            self._status(f"Reanudando descarga: {task.song.title}")

    def on_cancel_download(self) -> None:
        task = self._selected_dl_task()
        if task is None:
            self._status("Selecciona una descarga de la cola.")
            return
        if task.status == "queued":
            task.status = "cancelled"
            self._update_dlq_task(task)
            self._status(f"Descarga cancelada: {task.song.title}")
        elif task.status in ("downloading", "paused"):
            task.cancel_event.set()
            task.pause_event.set()
            task.status = "cancelling"
            self._update_dlq_task(task)
            self._status(f"Cancelando descarga: {task.song.title}…")

    def on_retry_download(self) -> None:
        task = self._selected_dl_task()
        if task is None or task.status not in ("error", "cancelled"):
            self._status("Selecciona una descarga con error o cancelada para reintentar.")
            return
        task.status = "queued"
        task.percent = 0
        task.error = ""
        task.attempts = 0
        task.cancel_event.clear()
        task.pause_event.set()
        dest = self.cfg.get("download_dir") or default_download_dir()
        has_partial = bool(self.cfg.get("keep_partial_downloads", True)) and bool(
            partial_file_for(task.song.id, dest)
        )
        if has_partial:
            mb = partial_size_mb(task.song.id, dest)
            task.message = f"Reanudando desde {mb} MB"
            self._status(f"Reanudando descarga ({mb} MB ya descargados): {task.song.title}")
        else:
            task.message = ""
            self._status(f"Reintentando: {task.song.title}")
        self._update_dlq_task(task)
        self._pump_downloads()

    def on_clear_finished_downloads(self) -> None:
        antes = len(self.dl_tasks)
        self.dl_tasks = [
            t
            for t in self.dl_tasks
            if t.status in ("queued", "downloading", "paused", "cancelling")
        ]
        if len(self.dl_tasks) != antes:
            self._dl_summary_reported = None
            self._refresh_dlq_table()
            self._status("Lista de descargas limpiada.")

    def _check_downloads_finished(self) -> None:
        """Avisa por la bandeja cuando no queda nada activo en la cola de descargas."""
        if self._dl_active:
            return
        if any(
            t.status in ("queued", "downloading", "paused", "cancelling")
            for t in self.dl_tasks
        ):
            return
        done = sum(1 for t in self.dl_tasks if t.status == "done")
        errors = sum(1 for t in self.dl_tasks if t.status == "error")
        cancelled = sum(1 for t in self.dl_tasks if t.status == "cancelled")
        if not (done or errors or cancelled):
            return
        signature = (done, errors, cancelled)
        if signature == self._dl_summary_reported:
            return
        self._dl_summary_reported = signature
        summary = download_summary_text(done, errors, cancelled)
        self._status("Cola de descargas terminada: " + summary + ".")
        self._notify("Descargas terminadas", summary)

    # ------------------------------------------------------------- reproducción
    def play_song(self, song: Song, add_to_queue: bool = True, start_ms: int = 0) -> None:
        if add_to_queue:
            self.queue.append(song)
            self.queue_index = len(self.queue) - 1
            self._shuffle_used.clear()
            self._refresh_queue_list()
            self._persist_queue()
        if self.player is None:
            self._warn("Reproductor", self._player_error or "VLC no está disponible.")
            return
        if not song.is_local:
            local = self._local_song_for(song.id)
            if local is not None:
                song = local
        self.current = song
        self._play_token += 1
        self._end_handled = False
        self._awaiting_start = True
        self._resume_after_play = 0
        self._set_now_playing(song)
        self._set_seek_range(song.duration * 1000 if song.duration else 0)
        self._set_play_icon(False)
        if self.video_mode:
            if self.nav.currentRow() != self._video_nav_index:
                self._page_before_video = self.nav.currentRow()
                self.nav.setCurrentRow(self._video_nav_index)
            self._attach_video_output()
        if song.is_local:
            if not os.path.isfile(song.local_path):
                self._awaiting_start = False
                self._end_handled = True
                self._warn("Archivo no encontrado", f"No se encontró:\n{song.local_path}")
                return
            try:
                self.player.play_file(
                    song.local_path, video=self.video_mode, start_ms=start_ms
                )
            except Exception as exc:  # noqa: BLE001
                self._awaiting_start = False
                self._end_handled = True
                self._warn("Reproducción", str(exc))
                return
            self._set_play_icon(True)
            self._status(f"Reproduciendo (offline): {song.title}")
            self._record_history(song)
            self._notify_track(song)
            return
        # La caché guarda solo audio: en modo vídeo se ignora.
        cached = "" if self.video_mode else self._cached_file_for(song.id)
        if cached:
            try:
                self.player.play_file(cached, video=self.video_mode, start_ms=start_ms)
            except Exception:
                cached = ""
            if cached:
                self._set_play_icon(True)
                self._status(f"Reproduciendo desde caché: {song.title}")
                self._record_history(song)
                self._notify_track(song)
                return
        self._stream_attempts = 0
        self.lbl_now_title.setText(f"{song.title}  ·  cargando…")
        modo = "vídeo" if self.video_mode else "audio"
        self._status(f"Resolviendo {modo} de: {song.title}…")
        self._start_stream_resolve(song, start_ms=start_ms)

    def _on_stream_ready(self, token: int, url: str, headers: dict) -> None:
        if token != self._play_token or self.current is None or self.player is None:
            return
        song = self.current
        if self.video_mode:
            self._attach_video_output()
        resume = int(self._resume_after_play or 0)
        self._resume_after_play = 0
        try:
            self.player.play_url(url, headers, video=self.video_mode, start_ms=resume)
        except Exception as exc:  # noqa: BLE001
            self._awaiting_start = False
            self._end_handled = True
            self._warn("Reproducción", str(exc))
            return
        if resume:
            try:
                self.player.set_time(resume)
            except Exception:
                pass
        self.lbl_now_title.setText(song.title)
        self._set_play_icon(True)
        ch = f" — {song.channel}" if song.channel else ""
        if self.video_mode:
            self._status(f"Vídeo: {song.title}{ch}")
        else:
            self._status(f"Reproduciendo: {song.title}{ch}")
        self._record_history(song)
        self._notify_track(song)
        if not self.video_mode:
            self._cache_song_async(song)

    def _on_stream_error(self, token: int, message: str) -> None:
        if token != self._play_token:
            return
        if self._can_retry_stream(message):
            log_event("stream_error (reintento): " + str(message))
            self._retry_stream()
            return
        log_event("stream_error: " + str(message))
        self._awaiting_start = False
        self._end_handled = True
        self._resume_after_play = 0
        if self.current is not None:
            self.lbl_now_title.setText(self.current.title)
        self._set_play_icon(False)
        self._status("No se pudo reproducir la canción.")
        self._warn("No se pudo reproducir", message)

    def _start_stream_resolve(self, song: Song, start_ms: int = 0) -> None:
        token = self._play_token
        cfg = dict(self.cfg)
        video = bool(self.video_mode)
        height = self._video_height() if video else 0
        try:
            self._resume_after_play = max(0, int(start_ms or 0))
        except (TypeError, ValueError):
            self._resume_after_play = 0

        def worker() -> None:
            try:
                url, headers = resolve_stream(
                    song, cfg, video=video, video_height=height
                )
            except Exception as exc:  # noqa: BLE001
                self.bridge.stream_error.emit(token, str(exc))
                return
            self.bridge.stream_ready.emit(token, url, headers)

        threading.Thread(target=worker, daemon=True).start()

    def _can_retry_stream(self, message: str = "") -> bool:
        if self._stream_attempts >= 1 or self.current is None or self.player is None:
            return False
        if self.current.is_local:
            return False
        low = (message or "").lower()
        permanent = (
            "anti-bot",
            "no está disponible",
            "privado",
            "restricción de edad",
            "no devolvió un enlace",
        )
        return not any(p in low for p in permanent)

    def _retry_stream(self) -> None:
        song = self.current
        if song is None:
            return
        pending = int(self._resume_after_play or 0)
        self._stream_attempts += 1
        self._play_token += 1
        self._awaiting_start = True
        self._end_handled = False
        self._set_play_icon(False)
        self.lbl_now_title.setText(f"{song.title}  ·  reintentando…")
        self._status("Reintentando abrir el audio…")
        self._start_stream_resolve(song, start_ms=pending)

    # --------------------------------------------------- panel multimedia (SMTC)
    def _ensure_smtc(self):
        """Crea el objeto SMTC la primera vez (necesita el HWND de la ventana)."""
        if self._smtc is not None or self._smtc_tried:
            return self._smtc
        self._smtc_tried = True
        if os.name != "nt":
            return None
        try:
            from .smtc import WindowsSmtc, smtc_available

            if not smtc_available():
                return None
            self._smtc = WindowsSmtc(int(self.winId()), self.bridge.smtc_button.emit)
        except Exception:
            self._smtc = None
        return self._smtc

    def _smtc_set_track(self, song: Song | None) -> None:
        smtc = self._ensure_smtc()
        if smtc is None or not getattr(smtc, "available", False):
            return
        if song is None:
            smtc.set_track("", "", "", "")
            return
        smtc.set_track(
            song.title or "",
            song.channel or ("Archivo local" if song.is_local else ""),
            "",
            "" if song.is_local else (song.thumbnail or ""),
        )

    def _on_smtc_button(self, name: str) -> None:
        """Botones del panel multimedia de Windows (play/pausa/siguiente/anterior)."""
        if name == "next":
            self.on_next_track()
        elif name == "previous":
            self.on_prev_track()
        elif name == "stop":
            self._stop_and_reset_player()
        elif name in ("play", "pause"):
            if self.player is None or self.current is None:
                if name == "play":
                    self.on_play_pause()
                return
            playing = self.player.is_playing()
            if (name == "play" and not playing) or (name == "pause" and playing):
                self.on_play_pause()

    def _set_now_playing(self, song: Song) -> None:
        self.lbl_now_title.setText(song.title)
        self.lbl_now_title.setToolTip(song.title)
        self.lbl_now_channel.setText(
            song.channel or ("Archivo local" if song.is_local else "")
        )
        self._smtc_set_track(song)
        self._update_current_highlights()
        self._update_mini_player()
        art = self._art_cache.get(song.id)
        if art is not None:
            self.lbl_art.setPixmap(art)
            self.lbl_art.setText("")
        else:
            self.lbl_art.setPixmap(QPixmap())
            self.lbl_art.setText("♪")
            if not song.is_local:
                self._request_thumbs([song])

    def _set_art_from_pixmap(self, pix: QPixmap) -> None:
        scaled = pix.scaled(
            64, 64, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation
        )
        self.lbl_art.setPixmap(scaled)
        self.lbl_art.setText("")

    def _set_play_icon(self, playing: bool) -> None:
        symbol = "⏸" if playing else "▶"
        if self.btn_play.text() == symbol:
            return
        self.btn_play.setText(symbol)
        self._update_tray()
        if self._smtc is not None and getattr(self._smtc, "available", False):
            self._smtc.set_state(playing)

    def _fmt_ms(self, ms: int) -> str:
        secs = max(0, int(ms) // 1000)
        if secs < 3600:
            return f"{secs // 60}:{secs % 60:02d}"
        return f"{secs // 3600}:{(secs % 3600) // 60:02d}:{secs % 60:02d}"

    def _set_seek_range(self, total_ms: int) -> None:
        self.slider_seek.blockSignals(True)
        self.slider_seek.setRange(0, max(1, int(total_ms)))
        self.slider_seek.setValue(0)
        self.slider_seek.blockSignals(False)
        self.lbl_time_cur.setText("0:00")
        self.lbl_time_total.setText(self._fmt_ms(total_ms) if total_ms > 0 else "0:00")

    def on_play_pause(self) -> None:
        if self.player is None:
            self._warn("Reproductor", self._player_error or "VLC no está disponible.")
            return
        if self.current is None:
            if self.queue:
                idx = self.queue_index if 0 <= self.queue_index < len(self.queue) else 0
                self.play_index(idx)
            return
        if self.player.is_playing() or self.player.is_paused():
            self.player.toggle_pause()
            self._set_play_icon(self.player.is_playing())
        else:
            self._end_handled = False
            self.play_song(self.current, add_to_queue=False)

    def on_next_track(self) -> None:
        idx = self._next_index(auto=False)
        if idx >= 0:
            self.play_index(idx)
        else:
            self._status("Fin de la cola de reproducción.")

    def on_prev_track(self) -> None:
        if self.player is not None and self.current is not None and self.player.get_time() > 3000:
            self.player.set_time(0)
            return
        if self.queue and self.queue_index > 0:
            self.play_index(self.queue_index - 1)
        elif self.queue and self.repeat == "all" and self.queue_index == 0:
            self.play_index(len(self.queue) - 1)

    def _on_track_finished(self) -> None:
        if self._sleep_mode == "track":
            self._stop_and_reset_player()
            self._clear_sleep_timer("Temporizador: reproducción detenida al terminar la canción.")
            self._notify("Temporizador", "Reproducción detenida al terminar la canción.")
            return
        idx = self._next_index(auto=True)
        if idx >= 0:
            self.play_index(idx)
        else:
            self._set_play_icon(False)
            self._status("Fin de la cola de reproducción.")
            if self._sleep_mode == "queue":
                self._clear_sleep_timer("")
                self._status("Temporizador: cola terminada. Cerrando YMusic Desktop…")
                self._notify("Temporizador", "Cola terminada. Cerrando YMusic Desktop.")
                QTimer.singleShot(1200, self.exit_app)

    def _on_seek_pressed(self) -> None:
        self._seeking = True

    def _on_seek_released(self) -> None:
        self._seeking = False
        if self.player is not None and self.current is not None:
            self.player.set_time(self.slider_seek.value())

    def on_volume_changed(self, value: int) -> None:
        self.cfg["volume"] = int(value)
        if self.player is not None:
            self.player.set_volume(int(value))

    def on_volume_step(self, delta: int) -> None:
        """Sube o baja el volumen (Ctrl+↑ / Ctrl+↓) sin pasar de 0..100."""
        new_value = self.volume_step(self.slider_volume.value(), delta)
        if new_value != self.slider_volume.value():
            self.slider_volume.setValue(new_value)
        self._status(f"Volumen: {new_value}%")

    def volume_step(self, current: int, delta: int) -> int:
        """Cálculo puro del nuevo volumen (para pruebas)."""
        return max(0, min(100, int(current) + int(delta)))

    def _on_tick(self) -> None:
        if self._sleep_mode == "time" and self._sleep_deadline:
            remaining = sleep_remaining(self._sleep_deadline)
            if remaining <= 0:
                self._stop_and_reset_player()
                self._clear_sleep_timer("Temporizador: reproducción detenida.")
                self._notify("Temporizador", "Reproducción detenida por el temporizador.")
                return
            self._update_sleep_tooltip(remaining)
        self._update_mini_player()
        if self.player is None or self.current is None:
            return
        playing = self.player.is_playing()
        paused = self.player.is_paused()
        if self._awaiting_start:
            if playing or paused:
                self._awaiting_start = False
                self._end_handled = False
                self.player.reapply_equalizer()
            elif self.player.has_error():
                self._awaiting_start = False
                self._end_handled = True
                if self._can_retry_stream(""):
                    self._retry_stream()
                else:
                    self._set_play_icon(False)
                    self._status("VLC no pudo reproducir esta canción.")
            return
        if self.player.has_ended():
            if not self._end_handled:
                self._end_handled = True
                self._on_track_finished()
            return
        if playing or paused:
            cur_ms = self.player.get_time()
            length = self.player.get_length() or (self.current.duration * 1000)
            if length > 0 and abs(self.slider_seek.maximum() - length) > 1500:
                self.slider_seek.blockSignals(True)
                self.slider_seek.setRange(0, int(length))
                self.slider_seek.blockSignals(False)
            if not self._seeking and length > 0:
                self.slider_seek.setValue(int(max(0, min(cur_ms, length))))
            self.lbl_time_cur.setText(self._fmt_ms(cur_ms))
            if length > 0:
                self.lbl_time_total.setText(self._fmt_ms(length))
            self._set_play_icon(playing)
            if self._smtc is not None and getattr(self._smtc, "available", False):
                self._smtc.set_timeline(int(cur_ms), int(length))

    # ------------------------------------------------------------- utilidades de cola
    def _persist_queue(self) -> None:
        if not self._persist:
            return
        try:
            save_queue([s.to_dict() for s in self.queue], self.queue_index)
        except Exception:
            pass

    def _local_song_for(self, song_id: str) -> Song | None:
        for data in self.downloads:
            if str(data.get("id")) == str(song_id):
                path = data.get("local_path") or ""
                if path and os.path.isfile(path):
                    return Song.from_dict(data)
        return None

    def _refresh_search_view(self) -> None:
        """Repinta la búsqueda respetando los filtros (o solo las marcas si no hay nada)."""
        if self._search_results:
            self._refresh_search_table()
        else:
            self._refresh_search_marks()

    def _refresh_search_marks(self) -> None:
        for row in range(self.table_search.rowCount()):
            item = self.table_search.item(row, 0)
            if item is None:
                continue
            song = item.data(Qt.UserRole)
            if not isinstance(song, Song):
                continue
            downloaded = self._local_song_for(song.id) is not None
            favorite = self._is_favorite(song.id)
            prefix = ("★  " if favorite else "") + ("✔  " if downloaded else "")
            text = prefix + song.title
            if item.text() != text:
                item.setText(text)
            tips = []
            if favorite:
                tips.append("Favorito")
            if downloaded:
                tips.append("Ya descargada (se reproduce offline)")
            item.setToolTip("\n".join(tips))

    # ------------------------------------------------------------- aleatorio / repetir
    def _update_shuffle_repeat_buttons(self) -> None:
        accent = self.pal["accent"]
        active_style = f"background-color: {accent}; color: #ffffff; border-radius: 6px;"
        inactive_style = "background-color: transparent;"
        self.btn_shuffle.setChecked(self.shuffle)
        self.btn_shuffle.setStyleSheet(active_style if self.shuffle else inactive_style)
        self.btn_shuffle.setToolTip(
            "Aleatorio: activado" if self.shuffle else "Aleatorio: desactivado"
        )
        if self.repeat == "one":
            self.btn_repeat.setText("🔂")
            self.btn_repeat.setStyleSheet(active_style)
            self.btn_repeat.setToolTip("Repetir: una canción")
        elif self.repeat == "all":
            self.btn_repeat.setText("🔁")
            self.btn_repeat.setStyleSheet(active_style)
            self.btn_repeat.setToolTip("Repetir: toda la cola")
        else:
            self.btn_repeat.setText("🔁")
            self.btn_repeat.setStyleSheet(inactive_style)
            self.btn_repeat.setToolTip("Repetir: desactivado")

    def on_toggle_shuffle(self) -> None:
        self.shuffle = not self.shuffle
        self.btn_shuffle.setChecked(self.shuffle)
        self._shuffle_used.clear()
        self.cfg["shuffle"] = self.shuffle
        save_config(self.cfg)
        self._update_shuffle_repeat_buttons()
        self._status("Aleatorio activado." if self.shuffle else "Aleatorio desactivado.")

    def on_cycle_repeat(self) -> None:
        order = {"off": "all", "all": "one", "one": "off"}
        self.repeat = order.get(self.repeat, "off")
        self.cfg["repeat"] = self.repeat
        save_config(self.cfg)
        self._update_shuffle_repeat_buttons()
        self._status(
            {
                "off": "Repetir desactivado.",
                "all": "Repetir: toda la cola.",
                "one": "Repetir: una canción.",
            }[self.repeat]
        )

    def _next_index(self, auto: bool) -> int:
        if not self.queue:
            return -1
        if auto and self.repeat == "one" and 0 <= self.queue_index < len(self.queue):
            return self.queue_index
        if self.shuffle:
            if 0 <= self.queue_index < len(self.queue):
                self._shuffle_used.add(self.queue_index)
            candidates = [
                i
                for i in range(len(self.queue))
                if i != self.queue_index and i not in self._shuffle_used
            ]
            if not candidates:
                if auto and self.repeat != "all" and self._shuffle_used:
                    return -1
                self._shuffle_used.clear()
                candidates = [i for i in range(len(self.queue)) if i != self.queue_index]
                if not candidates:
                    candidates = [
                        self.queue_index if 0 <= self.queue_index < len(self.queue) else 0
                    ]
            idx = random.choice(candidates)
            self._shuffle_used.add(idx)
            return idx
        nxt = self.queue_index + 1
        if nxt >= len(self.queue):
            return 0 if self.repeat == "all" else -1
        return nxt

    # ------------------------------------------------------------- temporizador de apagado
    def on_sleep_timer_menu(self) -> None:
        menu = QMenu(self)
        for minutes in (10, 15, 30, 45, 60, 120):
            act = menu.addAction(f"Detener en {minutes} min")
            act.triggered.connect(
                lambda _checked=False, m=minutes: self._set_sleep_timer("time", m * 60)
            )
        menu.addSeparator()
        menu.addAction("Al terminar la canción actual").triggered.connect(
            lambda: self._set_sleep_timer("track")
        )
        menu.addAction("Al terminar la cola (cerrar la app)").triggered.connect(
            lambda: self._set_sleep_timer("queue")
        )
        menu.addSeparator()
        act_off = menu.addAction("Cancelar temporizador")
        act_off.setEnabled(self._sleep_mode != "off")
        act_off.triggered.connect(lambda: self._clear_sleep_timer("Temporizador cancelado."))
        menu.exec(self.btn_timer.mapToGlobal(self.btn_timer.rect().bottomLeft()))

    def _set_sleep_timer(self, mode: str, seconds: int = 0) -> None:
        self._sleep_mode = mode
        self._sleep_deadline = 0.0
        if mode == "time":
            self._sleep_deadline = time.time() + max(1, int(seconds))
            text = f"se detendrá en {format_duration(seconds)}"
        elif mode == "track":
            text = "se detendrá al terminar la canción actual"
        elif mode == "queue":
            text = "se cerrará la app al terminar la cola"
        else:
            text = "desactivado"
        self._update_sleep_tooltip()
        self._status(f"Temporizador: {text}.")
        log_event(f"sleep_timer: {mode} {int(seconds)}s")

    def _clear_sleep_timer(self, message: str = "") -> None:
        self._sleep_mode = "off"
        self._sleep_deadline = 0.0
        self._update_sleep_tooltip()
        if message:
            self._status(message)

    def _update_sleep_tooltip(self, remaining: int | None = None) -> None:
        if self._sleep_mode == "off":
            self.btn_timer.setText("⏱")
            self.btn_timer.setToolTip("Temporizador de apagado")
            return
        if self._sleep_mode == "time":
            left = max(1, sleep_remaining(self._sleep_deadline) if remaining is None else remaining)
            self.btn_timer.setText("⏱ " + format_duration(left))
            self.btn_timer.setToolTip(f"Temporizador: se detiene en {format_duration(left)}")
        elif self._sleep_mode == "track":
            self.btn_timer.setText("⏱ canción")
            self.btn_timer.setToolTip("Temporizador: se detiene al terminar la canción actual")
        else:
            self.btn_timer.setText("⏱ cola")
            self.btn_timer.setToolTip("Temporizador: se cierra la app al terminar la cola")

    def _notify(self, title: str, message: str) -> None:
        if self.tray is not None:
            try:
                self.tray.showMessage(
                    title, message, QSystemTrayIcon.MessageIcon.Information, 4000
                )
            except Exception:
                pass

    # ------------------------------------------------------------- mini-reproductor
    def on_toggle_mini_player(self) -> None:
        if self.mini_player is None:
            from .miniplayer import MiniPlayer

            self.mini_player = MiniPlayer(self)
        if self.mini_player.isVisible():
            self.mini_player.hide()
            self._status("Mini-reproductor oculto.")
            return
        self.mini_player.show()
        self._update_mini_player()
        self._status("Mini-reproductor activado.")

    def _update_mini_player(self) -> None:
        mini = self.mini_player
        if mini is None or not mini.isVisible():
            return
        song = self.current
        if song is None:
            mini.sync("Nada en reproducción", "", False, 0, 0)
            return
        pos = 0
        length = song.duration * 1000 if song.duration else 0
        if self.player is not None:
            try:
                pos = self.player.get_time()
                length = self.player.get_length() or length
            except Exception:
                pass
        playing = bool(self.player is not None and self.player.is_playing())
        mini.sync(song.title, song.channel, playing, pos, length)

    # ------------------------------------------------------------- bandeja del sistema
    def _setup_tray(self) -> None:
        if not self._enable_tray or not self._persist:
            return
        if not QSystemTrayIcon.isSystemTrayAvailable():
            log_event("Bandeja del sistema no disponible")
            return
        self._tray_icon_playing = build_state_icon(True)
        self._tray_icon_idle = build_state_icon(False)
        tray = QSystemTrayIcon(self)
        menu = QMenu(self)
        act_show = menu.addAction("Mostrar YMusic Desktop")
        act_show.triggered.connect(self.show_window)
        act_mini = menu.addAction("🗗  Mini-reproductor")
        act_mini.triggered.connect(self.on_toggle_mini_player)
        menu.addSeparator()
        self.tray_act_play = menu.addAction("▶  Reproducir")
        self.tray_act_play.triggered.connect(self.on_play_pause)
        act_prev = menu.addAction("⏮  Anterior")
        act_prev.triggered.connect(self.on_prev_track)
        act_next = menu.addAction("⏭  Siguiente")
        act_next.triggered.connect(self.on_next_track)
        menu.addSeparator()
        act_exit = menu.addAction("Salir")
        act_exit.triggered.connect(self.exit_app)
        tray.setContextMenu(menu)
        tray.setIcon(self._tray_icon_idle)
        tray.setToolTip("YMusic Desktop")
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        self.tray = tray
        self._tray_menu = menu
        self._update_tray()

    def _on_tray_activated(self, reason) -> None:
        try:
            if reason in (
                QSystemTrayIcon.ActivationReason.Trigger,
                QSystemTrayIcon.ActivationReason.DoubleClick,
            ):
                self.show_window()
        except Exception:
            pass

    def _update_tray(self) -> None:
        if self.tray is None:
            return
        playing = bool(self.player and self.player.is_playing())
        paused = bool(self.player and self.player.is_paused())
        try:
            self.tray.setIcon(self._tray_icon_playing if playing else self._tray_icon_idle)
            if self.current is not None:
                ch = f" — {self.current.channel}" if self.current.channel else ""
                tip = f"YMusic Desktop — {self.current.title}{ch}"
            else:
                tip = "YMusic Desktop — sin reproducción"
            self.tray.setToolTip(tip[:120])
            if self.tray_act_play is not None:
                self.tray_act_play.setText(
                    "⏸  Pausa" if (playing or paused) else "▶  Reproducir"
                )
        except Exception:
            pass

    def _notify_track(self, song: Song) -> None:
        if self.tray is not None and (not self.isVisible() or self.isMinimized()):
            msg = song.title + (f" — {song.channel}" if song.channel else "")
            try:
                self.tray.showMessage(
                    "Reproduciendo",
                    msg,
                    QSystemTrayIcon.MessageIcon.Information,
                    3500,
                )
            except Exception:
                pass

    # ------------------------------------------------------------- autoactualización de yt-dlp
    def _maybe_auto_update_ytdlp(self) -> None:
        """Actualiza yt-dlp en segundo plano si toca (cada 7 días y si está activado)."""
        if not self._persist or not needs_ytdlp_update(self.cfg):
            return
        log_event(f"auto_update_ytdlp: comprobando actualización (actual {ytdlp_version()})")
        self._status("Comprobando actualización de yt-dlp…")

        def worker() -> None:
            try:
                ok, message = update_ytdlp()
            except Exception as exc:  # noqa: BLE001
                ok, message = False, str(exc)
            self.bridge.ytdlp_updated.emit(bool(ok), str(message))

        threading.Thread(target=worker, daemon=True).start()

    def _on_ytdlp_updated(self, ok: bool, message: str) -> None:
        self.cfg["last_ytdlp_update"] = time.time()
        if self._persist:
            save_config(self.cfg)
        first_line = (message or "").splitlines()[0] if message else ""
        log_event(f"auto_update_ytdlp: ok={ok} | {first_line}")
        if ok:
            self._status("yt-dlp actualizado; se aplicará al reiniciar.")
            self._notify("yt-dlp actualizado", "Se usará la nueva versión al reiniciar YMusic Desktop.")
        else:
            self._status("No se pudo actualizar yt-dlp automáticamente.")

    def show_window(self) -> None:
        try:
            self.showNormal()
            self.raise_()
            self.activateWindow()
        except Exception:
            pass

    def exit_app(self) -> None:
        self._force_exit = True
        self._shutdown()
        try:
            self.close()
        except Exception:
            pass
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def _save_state(self) -> None:
        if not self._persist:
            return
        self.cfg["volume"] = int(self.slider_volume.value())
        self.cfg["shuffle"] = bool(self.shuffle)
        self.cfg["repeat"] = self.repeat
        try:
            self.cfg["window_geometry"] = bytes(self.saveGeometry().toBase64()).decode("ascii")
        except Exception:
            pass
        save_config(self.cfg)
        self._persist_queue()

    def _shutdown(self) -> None:
        for task in self.dl_tasks:
            task.cancel_event.set()
            task.pause_event.set()
        self._unregister_media_keys()
        try:
            self.timer.stop()
        except Exception:
            pass
        if self._smtc is not None:
            try:
                self._smtc.close()
            except Exception:
                pass
            self._smtc = None
        self._save_state()
        if self.player is not None:
            try:
                self.player.release()
            except Exception:
                pass
            self.player = None
        if self.mini_player is not None:
            try:
                self.mini_player.hide()
                self.mini_player.close()
            except Exception:
                pass
            self.mini_player = None
        if self.tray is not None:
            try:
                self.tray.hide()
            except Exception:
                pass

    # ------------------------------------------------------------- favoritos e historial
    def _is_favorite(self, song_id: str) -> bool:
        return any(str(f.get("id")) == str(song_id) for f in self.favorites)

    def _refresh_favorites_ui(self) -> None:
        self.list_favorites.clear()
        for data in self.favorites:
            song = Song.from_dict(data)
            text = song.title
            if song.channel:
                text += f"  —  {song.channel}"
            text += f"   [{song.duration_text}]"
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, song)
            self.list_favorites.addItem(item)
        self._highlight_current_in(self.list_favorites)

    def _refresh_history_ui(self) -> None:
        self.list_history.clear()
        for data in self.history:
            song = Song.from_dict(data)
            text = song.title
            if song.channel:
                text += f"  —  {song.channel}"
            text += f"   [{song.duration_text}]"
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, song)
            self.list_history.addItem(item)
        self._highlight_current_in(self.list_history)

    def _record_history(self, song: Song) -> None:
        if not self._persist:
            return
        try:
            add_history(self.history, song.to_dict())
            save_history(self.history)
            self._refresh_history_ui()
        except Exception:
            pass

    def on_toggle_favorite_selected(self) -> None:
        songs = self.selected_search_songs()
        if not songs:
            self._status("Selecciona canciones para marcar como favoritas.")
            return
        added = 0
        removed = 0
        for song in songs:
            if toggle_favorite(self.favorites, song.to_dict()):
                added += 1
            else:
                removed += 1
        save_favorites(self.favorites)
        self._refresh_favorites_ui()
        self._refresh_search_view()
        parts = []
        if added:
            parts.append(f"{added} añadida(s) a favoritos")
        if removed:
            parts.append(f"{removed} quitada(s) de favoritos")
        self._status("; ".join(parts) + ".")

    def _selected_songs_in(self, widget: QListWidget) -> list[Song]:
        """Canciones seleccionadas en una lista (en orden de fila)."""
        items = sorted(widget.selectedItems(), key=lambda it: widget.row(it))
        songs: list[Song] = []
        for item in items:
            song = item.data(Qt.UserRole)
            if isinstance(song, Song):
                songs.append(song)
        return songs

    def _add_songs_to_queue(self, songs: list[Song], label: str = "") -> None:
        if not songs:
            return
        for song in songs:
            self.queue.append(song)
        self._shuffle_used.clear()
        self._refresh_queue_list()
        self._persist_queue()
        if len(songs) == 1:
            self._status("Añadida a la cola: " + songs[0].title)
        else:
            self._status(f"{len(songs)} canción(es) añadida(s) a la cola.")

    def on_play_favorite_selected(self) -> None:
        songs = self._selected_songs_in(self.list_favorites)
        if not songs:
            self._status("Selecciona un favorito primero.")
            return
        self.play_song(songs[0])

    def on_add_favorite_to_queue(self) -> None:
        songs = self._selected_songs_in(self.list_favorites)
        if not songs:
            self._status("Selecciona favoritos primero.")
            return
        self._add_songs_to_queue(songs)

    def on_remove_favorite_selected(self) -> None:
        songs = self._selected_songs_in(self.list_favorites)
        if not songs:
            self._status("Selecciona un favorito primero.")
            return
        ids = {s.id for s in songs}
        before = len(self.favorites)
        self.favorites[:] = [f for f in self.favorites if str(f.get("id")) not in ids]
        if len(self.favorites) == before:
            return
        save_favorites(self.favorites)
        self._refresh_favorites_ui()
        self._refresh_search_view()
        removed = before - len(self.favorites)
        self._status(
            f"Quitada de favoritos: {songs[0].title}"
            if removed == 1
            else f"{removed} canción(es) quitada(s) de favoritos."
        )

    def on_play_history_selected(self) -> None:
        songs = self._selected_songs_in(self.list_history)
        if not songs:
            self._status("Selecciona una canción del historial.")
            return
        self.play_song(songs[0])

    def on_add_history_to_queue(self) -> None:
        songs = self._selected_songs_in(self.list_history)
        if not songs:
            self._status("Selecciona canciones del historial.")
            return
        self._add_songs_to_queue(songs)

    def on_clear_history(self) -> None:
        if not self.history:
            return
        if (
            QMessageBox.question(
                self, "Limpiar historial", "¿Vaciar el historial de reproducción?"
            )
            != QMessageBox.Yes
        ):
            return
        self.history.clear()
        save_history(self.history)
        self._refresh_history_ui()
        self._status("Historial vaciado.")

    # ------------------------------------------------------------- enlaces
    def on_copy_link_selected(self) -> None:
        songs = self.selected_search_songs()
        if not songs:
            self._status("Selecciona canciones primero.")
            return
        links = [s.url or f"https://www.youtube.com/watch?v={s.id}" for s in songs]
        QApplication.clipboard().setText("\n".join(links))
        self._status(
            "Enlace copiado al portapapeles."
            if len(links) == 1
            else f"{len(links)} enlaces copiados al portapapeles."
        )

    def on_open_in_youtube_selected(self) -> None:
        songs = self.selected_search_songs()
        if not songs:
            self._status("Selecciona una canción primero.")
            return
        first = songs[0]
        QDesktopServices.openUrl(QUrl(first.url or f"https://www.youtube.com/watch?v={first.id}"))

    # ------------------------------------------------------------- exportar / importar playlists
    def on_export_playlists(self) -> None:
        if not self.playlists:
            self._status("No hay playlists para exportar.")
            return
        path, _selected = QFileDialog.getSaveFileName(
            self,
            "Exportar playlists",
            "playlists.json",
            "Playlists JSON (*.json);;Lista M3U (*.m3u)",
        )
        if not path:
            return
        try:
            if path.lower().endswith(".m3u"):
                pl = self._current_playlist() or self.playlists[0]
                with open(path, "w", encoding="utf-8") as fp:
                    fp.write("#EXTM3U\n")
                    for data in pl.get("songs", []):
                        song = Song.from_dict(data)
                        fp.write(f"#EXTINF:{song.duration},{song.title} - {song.channel}\n")
                        fp.write(
                            (song.url or f"https://www.youtube.com/watch?v={song.id}") + "\n"
                        )
                self._status(f"Playlist «{pl['name']}» exportada como M3U.")
            else:
                with open(path, "w", encoding="utf-8") as fp:
                    json.dump(self.playlists, fp, ensure_ascii=False, indent=2)
                self._status(f"{len(self.playlists)} playlist(s) exportada(s).")
        except OSError as exc:
            self._warn("Exportar", f"No se pudo guardar: {exc}")

    def on_import_playlists(self) -> None:
        path, _selected = QFileDialog.getOpenFileName(
            self,
            "Importar playlists",
            "",
            "Playlists JSON (*.json);;Lista M3U (*.m3u);;Todos los archivos (*.*)",
        )
        if not path:
            return
        try:
            if path.lower().endswith(".m3u"):
                self._import_m3u(path)
                return
            with open(path, "r", encoding="utf-8") as fp:
                data = json.load(fp)
            if isinstance(data, dict) and isinstance(data.get("playlists"), list):
                data = data["playlists"]
            if not isinstance(data, list):
                raise ValueError("El archivo no contiene playlists.")
            imported = 0
            for item in data:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name", "")).strip()
                songs = [
                    s
                    for s in (item.get("songs") or [])
                    if isinstance(s, dict) and s.get("id")
                ]
                if not name:
                    continue
                existing = next(
                    (p for p in self.playlists if p.get("name", "").lower() == name.lower()),
                    None,
                )
                if existing is None:
                    self.playlists.append({"name": name, "songs": songs})
                    imported += 1
                else:
                    for song in songs:
                        add_song_to_playlist(self.playlists, existing["name"], song)
            save_playlists(self.playlists)
            self._refresh_playlists_ui()
            self._status(f"{imported} playlist(s) importada(s).")
        except Exception as exc:  # noqa: BLE001
            self._warn("Importar", f"No se pudo importar: {exc}")

    def _import_m3u(self, path: str) -> None:
        name = os.path.splitext(os.path.basename(path))[0] or "Importada"
        songs = []
        pending_title = ""
        pending_duration = 0
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fp:
                for raw in fp:
                    line = raw.strip()
                    if not line or line.startswith("#EXTM3U"):
                        continue
                    if line.startswith("#EXTINF:"):
                        try:
                            meta = line[len("#EXTINF:") :]
                            dur_part, _sep, title_part = meta.partition(",")
                            pending_duration = int(float(dur_part.strip() or 0))
                            pending_title = title_part.strip()
                        except Exception:
                            pending_title = ""
                            pending_duration = 0
                        continue
                    if line.startswith("#"):
                        continue
                    vid = ""
                    m = re.search(
                        r"(?:watch\?v=|youtu\.be/|shorts/|embed/)([0-9A-Za-z_-]{11})",
                        line,
                    )
                    if m:
                        vid = m.group(1)
                    elif re.match(r"^[0-9A-Za-z_-]{11}$", line):
                        vid = line
                    if not vid:
                        continue
                    songs.append(
                        Song(
                            id=vid,
                            title=pending_title or vid,
                            duration=pending_duration,
                        ).to_dict()
                    )
                    pending_title = ""
                    pending_duration = 0
        except OSError as exc:
            self._warn("Importar", f"No se pudo leer el M3U: {exc}")
            return
        existing = next(
            (p for p in self.playlists if p.get("name", "").lower() == name.lower()), None
        )
        if existing is None:
            self.playlists.append({"name": name, "songs": songs})
            selected = name
        else:
            for song in songs:
                add_song_to_playlist(self.playlists, existing["name"], song)
            selected = existing["name"]
        save_playlists(self.playlists)
        self._refresh_playlists_ui(select_name=selected)
        self._status(f"Playlist «{selected}» importada ({len(songs)} canciones).")

    # ------------------------------------------------------------- caché de reproducción
    def _cache_limit_mb(self) -> int:
        try:
            return int(self.cfg.get("cache_limit_mb", "500"))
        except (TypeError, ValueError):
            return 0

    def _cached_file_for(self, song_id: str) -> str:
        if self._cache_limit_mb() <= 0:
            return ""
        for entry in list(self.cache_index):
            if str(entry.get("id")) == str(song_id):
                path = str(entry.get("file") or "")
                if path and os.path.isfile(path):
                    entry["ts"] = time.time()
                    save_cache_index(self.cache_index)
                    return path
                self.cache_index[:] = [
                    e for e in self.cache_index if str(e.get("id")) != str(song_id)
                ]
                save_cache_index(self.cache_index)
        return ""

    def _cache_song_async(self, song: Song) -> None:
        if self._cache_limit_mb() <= 0 or song.is_local:
            return
        if self._cached_file_for(song.id) or song.id in self._cache_in_progress:
            return
        self._cache_in_progress.add(song.id)
        cfg = dict(self.cfg)
        cache_dir = CACHE_DIR
        song_data = song.to_dict()

        def worker() -> None:
            try:
                path = download_to_cache(song, cache_dir, cfg)
            except Exception as exc:  # noqa: BLE001
                log_event("cache_audio: " + str(exc)[:200])
                self.bridge.cache_saved.emit(song.id, "", {})
                return
            self.bridge.cache_saved.emit(song.id, path, song_data)

        threading.Thread(target=worker, daemon=True).start()

    def _on_cache_saved(self, song_id: str, path: str, song_data) -> None:
        self._cache_in_progress.discard(song_id)
        if not path or not os.path.isfile(path):
            return
        try:
            size = os.path.getsize(path)
        except OSError:
            size = 0
        entry = dict(song_data or {})
        entry.update({"id": song_id, "file": path, "size": size, "ts": time.time()})
        upsert_cache_entry(self.cache_index, entry)
        self.cache_index = prune_cache_index(self.cache_index, self._cache_limit_mb())
        save_cache_index(self.cache_index)
        log_event(f"cache guardada: {song_id} ({round(size / 1024)} KB)")

    # ------------------------------------------------------------- atajos y teclas multimedia
    def _setup_shortcuts(self) -> None:
        self._shortcuts = []
        try:
            for seq, slot in (
                ("Ctrl+F", self._focus_search),
                ("Ctrl+Right", self.on_next_track),
                ("Ctrl+Left", self.on_prev_track),
                ("Ctrl+Up", lambda: self.on_volume_step(5)),
                ("Ctrl+Down", lambda: self.on_volume_step(-5)),
                ("Space", self._shortcut_space),
            ):
                sc = QShortcut(QKeySequence(seq), self)
                sc.activated.connect(slot)
                self._shortcuts.append(sc)
        except Exception as exc:
            log_event("shortcuts: " + repr(exc))

    def _focus_search(self) -> None:
        self.nav.setCurrentRow(0)
        self.edt_search.setFocus()
        self.edt_search.selectAll()

    def _shortcut_space(self) -> None:
        fw = QApplication.focusWidget()
        if isinstance(fw, QLineEdit):
            fw.insert(" ")
            return
        self.on_play_pause()

    def _register_media_keys(self) -> None:
        self._media_hotkeys: list[int] = []
        self._media_hwnd = 0
        if os.name != "nt":
            return
        try:
            import ctypes

            user32 = ctypes.windll.user32
            user32.RegisterHotKey.argtypes = [
                ctypes.c_void_p,
                ctypes.c_int,
                ctypes.c_uint,
                ctypes.c_uint,
            ]
            user32.RegisterHotKey.restype = ctypes.c_bool
            self._media_hwnd = int(self.winId())
            for ident, mods, vk in (
                (0x4D01, 0x4000, 0xB3),  # ⏯ multimedia
                (0x4D02, 0x4000, 0xB0),  # ⏭ multimedia
                (0x4D03, 0x4000, 0xB1),  # ⏮ multimedia
                (0x4D04, 0x4000 | 0x0002 | 0x0004, 0x20),  # Ctrl+Shift+Espacio (global)
            ):
                if user32.RegisterHotKey(self._media_hwnd, ident, mods, vk):
                    self._media_hotkeys.append(ident)
        except Exception as exc:
            log_event("media_hotkeys: " + repr(exc))

    def _unregister_media_keys(self) -> None:
        if os.name != "nt" or not getattr(self, "_media_hotkeys", None):
            return
        try:
            import ctypes

            user32 = ctypes.windll.user32
            user32.UnregisterHotKey.argtypes = [ctypes.c_void_p, ctypes.c_int]
            for ident in self._media_hotkeys:
                try:
                    user32.UnregisterHotKey(self._media_hwnd, ident)
                except Exception:
                    pass
        except Exception:
            pass
        self._media_hotkeys = []

    def _handle_media_command(self, cmd: int) -> bool:
        """APPCOMMAND de Windows: 11 siguiente, 12 anterior, 14 play/pausa, 46 play, 47 pausa."""
        if cmd == 14:
            self.on_play_pause()
            return True
        if cmd == 46:
            if self.player is not None and not self.player.is_playing():
                self.on_play_pause()
            return True
        if cmd == 47:
            if self.player is not None and self.player.is_playing():
                self.on_play_pause()
            return True
        if cmd == 11:
            self.on_next_track()
            return True
        if cmd == 12:
            self.on_prev_track()
            return True
        return False

    def nativeEvent(self, eventType, message):
        if os.name == "nt":
            try:
                from ctypes import wintypes

                if hasattr(eventType, "data"):
                    etype = bytes(eventType.data())
                elif isinstance(eventType, str):
                    etype = eventType.encode()
                else:
                    etype = bytes(eventType)
                if etype in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
                    msg = wintypes.MSG.from_address(int(message))
                    if msg.message == 0x0319:  # WM_APPCOMMAND
                        cmd = (int(msg.lParam) >> 16) & 0x1FFF
                        if self._handle_media_command(cmd):
                            return True, 0
                    elif msg.message == 0x0312:  # WM_HOTKEY
                        ident = int(msg.wParam) & 0xFFFF
                        action = {
                            0x4D01: "play",
                            0x4D02: "next",
                            0x4D03: "prev",
                            0x4D04: "play",
                        }.get(ident)
                        if action == "play":
                            self.on_play_pause()
                            return True, 0
                        if action == "next":
                            self.on_next_track()
                            return True, 0
                        if action == "prev":
                            self.on_prev_track()
                            return True, 0
            except Exception:
                pass
        return super().nativeEvent(eventType, message)

    # ------------------------------------------------------------- ajustes
    def _apply_equalizer(self) -> None:
        if self.player is None:
            return
        try:
            self.player.set_equalizer(
                str(self.cfg.get("equalizer_preset") or "off"),
                self.cfg.get("equalizer_bands") or [],
            )
        except Exception:
            pass

    def _apply_theme(self, theme: str) -> None:
        self.cfg["theme"] = theme
        self.pal = ui_palette(self.cfg)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(ui_style(self.cfg))
        self._placeholder_thumb = self._make_placeholder_thumb()
        try:
            self._update_shuffle_repeat_buttons()
        except Exception:
            pass

    def _lyrics_time_ms(self) -> int:
        if self.player is not None and self.current is not None:
            return int(self.player.get_time() or 0)
        return 0

    def on_show_lyrics(self) -> None:
        if self.current is None:
            self._status("No hay ninguna canción en reproducción.")
            return
        dlg = LyricsDialog(self, self.current, time_provider=self._lyrics_time_ms)
        dlg.exec()

    def on_toggle_theme(self) -> None:
        new_theme = "light" if self.cfg.get("theme", "dark") == "dark" else "dark"
        self._apply_theme(new_theme)
        save_config(self.cfg)
        self._status("Tema claro aplicado." if new_theme == "light" else "Tema oscuro aplicado.")

    def on_settings(self) -> None:
        dlg = SettingsDialog(self, self.cfg)
        if dlg.exec() != SettingsDialog.Accepted:
            return
        new_cfg = dlg.result_config()
        old_style = (
            self.cfg.get("theme", "dark"),
            self.cfg.get("accent_color", ""),
            self.cfg.get("font_size_pt", 10),
        )
        self.cfg.update(new_cfg)
        new_style = (
            self.cfg.get("theme", "dark"),
            self.cfg.get("accent_color", ""),
            self.cfg.get("font_size_pt", 10),
        )
        if new_style != old_style:
            self._apply_theme(self.cfg["theme"])
        self._apply_equalizer()
        save_config(self.cfg)
        try:
            self.cache_index = prune_cache_index(
                self.cache_index, self.cfg.get("cache_limit_mb", "500")
            )
            save_cache_index(self.cache_index)
        except Exception:
            pass
        if self._persist and os.name == "nt":
            enabled = bool(self.cfg.get("start_with_windows", False))
            ok = set_startup_enabled(enabled)
            log_event(
                f"Inicio con Windows: {'activado' if enabled else 'desactivado'} (ok={ok})"
            )
            if enabled and not ok:
                self._status("No se pudo activar el inicio con Windows.")
                return
        self._status("Ajustes guardados.")

    def closeEvent(self, event) -> None:
        if (
            not self._force_exit
            and self.tray is not None
            and self._persist
            and bool(self.cfg.get("close_to_tray", True))
        ):
            event.ignore()
            self.hide()
            self._save_state()
            if not self._tray_notice_shown:
                self._tray_notice_shown = True
                try:
                    self.tray.showMessage(
                        "YMusic Desktop",
                        "Sigue en la bandeja del sistema. Usa el icono para volver o Salir.",
                        QSystemTrayIcon.MessageIcon.Information,
                        4000,
                    )
                except Exception:
                    pass
            return
        self._shutdown()
        event.accept()
        if self.tray is not None:
            app = QApplication.instance()
            if app is not None:
                app.quit()


def create_app(argv: list[str] | None = None):
    try:
        from .smtc import set_app_user_model_id

        set_app_user_model_id()
    except Exception:
        pass
    app = QApplication.instance() or QApplication(argv or sys.argv)
    app.setApplicationName("YMusic Desktop")
    app.setStyle("Fusion")
    app.setWindowIcon(build_app_icon())
    cfg = load_config()
    app.setStyleSheet(ui_style(cfg))
    win = MainWindow(cfg)
    app.setQuitOnLastWindowClosed(win.tray is None)
    geom = cfg.get("window_geometry")
    if geom:
        try:
            win.restoreGeometry(QByteArray.fromBase64(str(geom).encode("ascii")))
        except Exception:
            pass
    return app, win


def main() -> None:
    minimized = "--minimized" in sys.argv
    app, win = create_app()
    if minimized and win.tray is not None:
        log_event("Inicio minimizado en la bandeja")
    else:
        win.show()
    sys.exit(app.exec())


def smoke_test() -> None:
    """Prueba interna (sin mostrar ventana) para el ejecutable."""
    cfg = load_config()
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    app.setStyleSheet(ui_style(cfg))
    win = MainWindow(cfg, persist=False, enable_tray=False)
    win.show()
    app.processEvents()
    win.close()
    app.processEvents()
