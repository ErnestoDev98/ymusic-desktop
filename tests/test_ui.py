"""Pruebas de interfaz de YMusic Desktop (pytest-qt, sin red y sin VLC).

Se ejecutan en modo «offscreen» para no abrir ventanas reales:

    python -m pytest tests/test_ui.py -q
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from PySide6.QtCore import Qt

from ymusic_app import store
from ymusic_app.dialogs import LyricsDialog, SettingsDialog
from ymusic_app.models import Song
from ymusic_app.theme import build_qss, palette
from ymusic_app.ui import DownloadTask, MainWindow, ui_style


@pytest.fixture()
def env(tmp_path, monkeypatch):
    """Aísla los datos (config, playlists, descargas...) en una carpeta temporal."""
    monkeypatch.setattr(store, "APP_DIR", str(tmp_path))
    monkeypatch.setattr(store, "CONFIG_PATH", str(tmp_path / "config.json"))
    monkeypatch.setattr(store, "PLAYLISTS_PATH", str(tmp_path / "playlists.json"))
    monkeypatch.setattr(store, "DOWNLOADS_PATH", str(tmp_path / "downloads.json"))
    monkeypatch.setattr(store, "QUEUE_PATH", str(tmp_path / "queue.json"))
    monkeypatch.setattr(store, "HISTORY_PATH", str(tmp_path / "history.json"))
    monkeypatch.setattr(store, "FAVORITES_PATH", str(tmp_path / "favorites.json"))
    monkeypatch.setattr(store, "LOCAL_LIBRARY_PATH", str(tmp_path / "local.json"))
    monkeypatch.setattr(store, "CACHE_INDEX_PATH", str(tmp_path / "cache.json"))
    return tmp_path


@pytest.fixture()
def window(qtbot, env, monkeypatch):
    # Sin red: no se arrancan descargas reales.
    monkeypatch.setattr(MainWindow, "_pump_downloads", lambda self: None)
    win = MainWindow(store.load_config(), persist=False, enable_tray=False)
    qtbot.addWidget(win)
    yield win
    win.close()


def song(n: int = 1) -> Song:
    return Song(
        id=f"vid{n:04d}",
        title=f"Canción {n}",
        channel="Canal de prueba",
        duration=120 + n,
    )


class _FakePlayer:
    """Sustituto de VlcPlayer para las pruebas del modo vídeo (sin abrir VLC)."""

    def __init__(self, position: int = 0) -> None:
        self.position = position
        self.play_file_calls: list[tuple] = []
        self.play_url_calls: list[tuple] = []
        self.video_outputs: list[int] = []
        self.video_flags: list[bool] = []

    def play_file(self, path, video=None, start_ms=0):
        self.play_file_calls.append((path, video, start_ms))

    def play_url(self, url, headers=None, video=None, start_ms=0):
        self.play_url_calls.append((url, video, start_ms))

    def set_video_output(self, hwnd):
        self.video_outputs.append(hwnd)

    def set_video(self, enabled=True):
        self.video_flags.append(bool(enabled))

    def set_volume(self, volume):
        pass

    def set_time(self, ms):
        self.position = int(ms)

    def get_time(self):
        return self.position

    def get_length(self):
        return 0

    def is_playing(self):
        return False

    def is_paused(self):
        return False

    def has_ended(self):
        return False

    def has_error(self):
        return False

    def stop(self):
        pass

    def release(self):
        pass


# --------------------------------------------------------------------- ventana
def test_main_window_opens(window):
    from ymusic_app import __version__

    assert __version__ in window.windowTitle()
    assert window.table_search is not None
    assert window.dl_tasks == []


def test_search_results_fill_the_table(window):
    songs = [song(i) for i in range(1, 6)]
    window._on_search_done(songs)
    assert window.table_search.rowCount() == 5
    assert window._search_results[0].title == "Canción 1"


def test_search_append_skips_duplicates(window):
    window._on_search_done([song(1), song(2)])
    window._on_search_done(([song(2), song(3)], True))
    assert [s.id for s in window._search_results] == ["vid0001", "vid0002", "vid0003"]


def test_search_results_respect_down_duration_filter(window):
    window.cfg["filter_min_duration"] = 3  # minutos
    window._on_search_done([Song(id="corta", title="Corta", duration=60),
                            Song(id="larga", title="Larga", duration=300)])
    assert window.table_search.rowCount() == 1
    assert window.table_search.item(0, 0).data(Qt.UserRole).id == "larga"


def test_filtering_search_does_not_show_downloaded(window):
    window.cfg["search_hide_downloaded"] = True
    window.downloads = [{"id": "vid0001", "title": "Canción 1", "local_path": ""}]
    window._on_search_done([song(1), song(2)])
    assert window.table_search.rowCount() == 1


def test_load_more_button_lives_below_the_results(window):
    """«Cargar más canciones» está al pie de la tabla, debajo de la última fila."""
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QApplication

    window.resize(1100, 700)
    window.show()
    QApplication.processEvents()
    window._last_search = {"mode": "query", "text": "x", "offset": 0}
    window._on_search_done([song(1), song(2), song(3)])
    QApplication.processEvents()

    btn = window.btn_load_more
    assert not btn.isHidden()
    assert btn.isEnabled()
    btn_top = btn.mapTo(window, QPoint(0, 0)).y()
    table_bottom = window.table_search.mapTo(window, QPoint(0, window.table_search.height())).y()
    assert btn_top >= table_bottom


def test_load_more_button_hidden_when_nothing_more_to_load(window):
    window._last_search = {"mode": "query", "text": "x", "offset": 0}
    window._on_search_done([song(1)])
    assert not window.btn_load_more.isHidden()
    window._last_search = {"mode": "playlist", "url": "https://youtu.be/list", "offset": 0}
    window._on_search_done([song(1)])
    assert window.btn_load_more.isHidden()


def test_video_mode_switches_page_and_config(window):
    window.nav.setCurrentRow(0)
    window.set_video_mode(True)
    assert window.video_mode is True
    assert window.nav.currentRow() == window._video_nav_index
    assert window.cfg["video_mode"] is True
    assert window.btn_video.isChecked()
    window.set_video_mode(False)
    assert window.video_mode is False
    assert window.nav.currentRow() == 0
    assert window.btn_video.isChecked() is False


def test_video_quality_is_saved(window):
    idx = window.cmb_video_quality.findData("480")
    window.cmb_video_quality.setCurrentIndex(idx)
    assert window.cfg["video_quality"] == "480"
    assert window._video_height() == 480
    window.cmb_video_quality.setCurrentIndex(window.cmb_video_quality.findData("auto"))
    assert window._video_height() == 0


def test_video_mode_keeps_page_before_video(window):
    window.nav.setCurrentRow(2)
    window.on_toggle_video()
    assert window.nav.currentRow() == window._video_nav_index
    window.on_toggle_video()
    assert window.nav.currentRow() == 2


def test_video_nav_click_enables_video_mode(window):
    """Pulsar «🎬 Vídeo» en la barra lateral enciende el modo vídeo."""
    window.nav.setCurrentRow(1)
    window.nav.setCurrentRow(window._video_nav_index)
    assert window.video_mode is True
    assert window.cfg["video_mode"] is True
    assert window.btn_video.isChecked()
    assert window.stack.currentIndex() == window._video_nav_index
    # Salir de la página Vídeo no apaga el modo: el vídeo sigue sonando.
    window.nav.setCurrentRow(2)
    assert window.video_mode is True
    assert window.stack.currentIndex() == 2
    window.on_toggle_video()
    assert window.video_mode is False
    assert window.nav.currentRow() == 2


def test_toggle_video_replays_current_song_at_same_position(window):
    window.player = _FakePlayer(position=4200)
    window.current = song(1)
    calls = []
    window.play_song = lambda s, add_to_queue=True, start_ms=0: calls.append(
        (s.id, add_to_queue, start_ms)
    )
    window.set_video_mode(True)
    assert window.video_mode is True
    assert calls == [("vid0001", False, 4200)]
    window.set_video_mode(False)
    assert calls[-1] == ("vid0001", False, 4200)
    assert len(calls) == 2


def test_video_mode_plays_local_file_with_video_flag(window, tmp_path):
    path = tmp_path / "clip.mp4"
    path.write_bytes(b"x")
    local = Song(id="loc01", title="Clip local", local_path=str(path))
    window.player = _FakePlayer()
    window.set_video_mode(True)
    window.play_song(local, add_to_queue=False, start_ms=5000)
    assert window.player.play_file_calls == [(str(path), True, 5000)]
    assert window.nav.currentRow() == window._video_nav_index


def test_video_mode_ignores_audio_cache(window, tmp_path):
    cached = tmp_path / "cache.m4a"
    cached.write_bytes(b"x")
    window.player = _FakePlayer()
    window._cached_file_for = lambda song_id: str(cached)
    resolved = []
    window._start_stream_resolve = lambda s, start_ms=0: resolved.append((s.id, start_ms))
    window.set_video_mode(True)
    window.play_song(song(1), add_to_queue=False, start_ms=3000)
    assert window.player.play_file_calls == []
    assert resolved == [("vid0001", 3000)]


def test_audio_mode_plays_cached_file_with_position(window, tmp_path):
    cached = tmp_path / "cache.m4a"
    cached.write_bytes(b"x")
    window.player = _FakePlayer()
    window._cached_file_for = lambda song_id: str(cached)
    window.play_song(song(1), add_to_queue=False, start_ms=2500)
    assert window.player.play_file_calls == [(str(cached), False, 2500)]


def test_load_more_button_disabled_while_loading(window):
    window._last_search = {"mode": "query", "text": "x", "offset": 0}
    window._on_search_done([song(1)])
    window._loading_search = True
    window._update_load_more_btn()
    assert not window.btn_load_more.isEnabled()
    assert "Cargando" in window.btn_load_more.text()


# ----------------------------------------------------------------------- cola
def test_queue_play_index_and_next(window):
    window.queue = [song(1), song(2), song(3)]
    window.queue_index = 0
    window.repeat = "off"
    window.shuffle = False
    assert window._next_index(auto=True) == 1


def test_queue_ends_and_repeats_all(window):
    window.queue = [song(1), song(2)]
    window.queue_index = 1
    window.repeat = "off"
    assert window._next_index(auto=True) == -1
    window.repeat = "all"
    assert window._next_index(auto=True) == 0


# ------------------------------------------------------------------ playlists
def test_create_playlist_and_add_song(window):
    from ymusic_app.store import create_playlist

    assert create_playlist(window.playlists, "Favoritas del finde")
    window._add_songs_to_playlist("Favoritas del finde", [song(7)])
    pl = next(p for p in window.playlists if p["name"] == "Favoritas del finde")
    assert [s["id"] for s in pl["songs"]] == ["vid0007"]
    window._add_songs_to_playlist("Favoritas del finde", [song(7)])
    pl = next(p for p in window.playlists if p["name"] == "Favoritas del finde")
    assert len(pl["songs"]) == 1  # sin duplicados


# ------------------------------------------------------------------ descargas
def test_download_queue_progress_and_completion(window, tmp_path):
    window.cfg["download_dir"] = str(tmp_path)
    window.enqueue_downloads([song(1)])
    assert len(window.dl_tasks) == 1
    task = window.dl_tasks[0]
    task.status = "downloading"
    window._on_dl_progress(task.task_id, 42, "Descargando")
    assert task.percent == 42
    window._on_dl_done(task.task_id, str(tmp_path / "tema.mp3"))
    assert task.status == "done"
    assert task.filepath.endswith("tema.mp3")


def test_cancelled_download_keeps_partial_message(window, tmp_path):
    window.cfg["download_dir"] = str(tmp_path)
    window.cfg["keep_partial_downloads"] = True
    window.enqueue_downloads([song(2)])
    task = window.dl_tasks[0]
    partial = tmp_path / "Canción 2 [vid0002].mp3.part"
    partial.write_bytes(b"x" * (1024 * 512))
    window._on_dl_cancelled(task.task_id)
    assert task.status == "cancelled"
    assert "Parcial guardado" in task.message


def test_retry_mentions_resume_when_partial_exists(window, tmp_path):
    window.cfg["download_dir"] = str(tmp_path)
    window.cfg["keep_partial_downloads"] = True
    window.enqueue_downloads([song(3)])
    task = window.dl_tasks[0]
    task.status = "cancelled"
    (tmp_path / "Canción 3 [vid0003].mp3.part").write_bytes(b"0" * (1024 * 1024))
    started = []
    window._pump_downloads = lambda: started.append(True)  # type: ignore[assignment]
    window.table_dlq.selectRow(0)
    window.on_retry_download()
    assert task.status == "queued"
    assert "Reanudando" in task.message
    assert started


# -------------------------------------------------------------------- ajustes
def test_settings_dialog_returns_new_values(qtbot, env):
    dlg = SettingsDialog(None, store.default_config())
    qtbot.addWidget(dlg)
    dlg.spn_font.setValue(13)
    dlg.chk_keep_partial.setChecked(False)
    cfg = dlg.result_config()
    assert cfg["font_size_pt"] == 13
    assert cfg["keep_partial_downloads"] is False


def test_settings_dialog_accent_color(qtbot, env):
    dlg = SettingsDialog(None, store.default_config())
    qtbot.addWidget(dlg)
    dlg._accent = "#00aaff"
    dlg._sync_accent_label()
    assert dlg.result_config()["accent_color"] == "#00aaff"
    dlg._reset_accent()
    assert dlg.result_config()["accent_color"] == ""


def test_settings_dialog_fits_screen(qtbot, env):
    """Ajustes no puede ser mas alto que la pantalla: los botones deben verse."""
    from PySide6.QtWidgets import QApplication, QDialogButtonBox

    dlg = SettingsDialog(None, store.default_config())
    qtbot.addWidget(dlg)
    dlg.show()
    QApplication.processEvents()
    screen = QApplication.primaryScreen().availableGeometry()
    assert dlg.height() <= int(screen.height() * 0.9) + 2
    box = dlg.findChild(QDialogButtonBox)
    assert box is not None and box.isVisible()
    assert box.mapTo(dlg, box.rect().bottomLeft()).y() <= dlg.height()


def test_theme_uses_custom_accent_and_font(qtbot, env):
    cfg = store.default_config()
    cfg["accent_color"] = "#00aaff"
    cfg["font_size_pt"] = 14
    qss = ui_style(cfg)
    assert "#00aaff" in qss
    assert "font-size: 14pt" in qss
    assert palette("dark", "#00aaff")["accent"] == "#00aaff"


def test_font_size_scales_relative_sizes(qtbot, env):
    base = build_qss("dark")
    big = build_qss("dark", "", 20)
    assert "font-size: 10pt" in base
    assert "font-size: 20pt" in big


def test_lyrics_dialog_offsets(qtbot, env):
    dlg = LyricsDialog(None, song(1))
    qtbot.addWidget(dlg)
    dlg._shift_offset(0.5)
    assert dlg._offset == pytest.approx(0.5)
    dlg._reset_offset()
    assert dlg._offset == pytest.approx(0.0)


# ------------------------------------------------------------------ utilidades
def test_download_task_defaults():
    task = DownloadTask(task_id=1, song=song(1))
    assert task.status == "queued"
    assert task.pause_event.is_set()
    assert not task.cancel_event.is_set()


# ------------------------------------------------------------------ actualización
def test_update_progress_dialog_counts_cancel_and_close_as_cancel(qtbot):
    from ymusic_app.dialogs import _UpdateProgressDialog

    dlg = _UpdateProgressDialog(None)
    qtbot.addWidget(dlg)
    dlg.show()
    assert dlg.should_cancel() is False
    dlg.cancel()  # botón Cancelar
    assert dlg.should_cancel() is True

    dlg2 = _UpdateProgressDialog(None)
    qtbot.addWidget(dlg2)
    dlg2.show()
    dlg2.reject()  # Esc o la X
    assert dlg2.should_cancel() is True

    dlg3 = _UpdateProgressDialog(None)
    qtbot.addWidget(dlg3)
    dlg3.show()
    dlg3.finish()  # descarga terminada bien: no es cancelación
    assert dlg3.should_cancel() is False


def test_cancelling_update_download_stops_and_does_not_reopen(qtbot, env, monkeypatch):
    """Cancelar la descarga de la actualización no debe abrir nada más ni repetirse."""
    from PySide6.QtWidgets import QApplication
    from ymusic_app import dialogs
    from ymusic_app.backend import DownloadCancelled

    events = []
    checks = []

    class FakeMsgBox:
        Yes = 1
        No = 2
        Ok = 3

        @staticmethod
        def question(parent, title, text, buttons=None):
            events.append(("question", title))
            return FakeMsgBox.Yes

        @staticmethod
        def information(parent, title, text):
            events.append(("information", title, text.splitlines()[0]))
            return FakeMsgBox.Ok

        @staticmethod
        def warning(parent, title, text):
            events.append(("warning", title, text))
            return FakeMsgBox.Ok

    class FakeDesktop:
        @staticmethod
        def openUrl(url):
            events.append(("openUrl", url.toString()))

    def fake_check():
        checks.append(1)
        return {
            "ok": True,
            "version": "9.9.9",
            "url": "https://example.invalid/YMusicDesktop-Setup-9.9.9.exe",
            "page": "https://example.invalid/release",
            "notes": "notas",
            "available": True,
            "error": "",
        }

    def fake_download(url, dest, progress_cb=None, cancel_cb=None):
        progress_cb(10)
        # El usuario pulsa Cancelar en el diálogo de progreso.
        for w in QApplication.topLevelWidgets():
            if isinstance(w, dialogs._UpdateProgressDialog):
                w.cancel()
        assert cancel_cb is not None and cancel_cb() is True
        raise DownloadCancelled("cancelada")

    dialog_settings = SettingsDialog(None, store.default_config())
    qtbot.addWidget(dialog_settings)
    monkeypatch.setattr(dialogs, "QMessageBox", FakeMsgBox)
    monkeypatch.setattr(dialogs, "QDesktopServices", FakeDesktop)
    monkeypatch.setattr(dialogs, "check_app_update", fake_check)
    monkeypatch.setattr(dialogs, "download_update", fake_download)

    dialog_settings._on_check_update()

    assert [e[0] for e in events] == ["question"]  # no se abre el instalador ni más ventanas
    assert len(checks) == 1
    assert dialog_settings.btn_check_update.isEnabled()
    assert dialog_settings.btn_check_update.text() == "Descarga cancelada"

    # Un segundo intento (sin cancelar) sí descarga y abre el instalador una sola vez.
    def fake_download_ok(url, dest, progress_cb=None, cancel_cb=None):
        progress_cb(50)
        progress_cb(100)
        return dest

    monkeypatch.setattr(dialogs, "download_update", fake_download_ok)
    events.clear()
    dialog_settings._on_check_update()
    assert [e[0] for e in events] == ["question", "openUrl", "information"]
    assert len(checks) == 2


def test_check_update_ignores_reentrant_clicks(qtbot, env, monkeypatch):
    """Mientras se busca/descarga no se puede lanzar otra comprobación encima."""
    from ymusic_app import dialogs

    calls = []

    class FakeMsgBox:
        Yes = 1
        No = 2
        Ok = 3

        @staticmethod
        def question(parent, title, text, buttons=None):
            return FakeMsgBox.Yes

        @staticmethod
        def information(parent, title, text):
            return FakeMsgBox.Ok

        @staticmethod
        def warning(parent, title, text):
            return FakeMsgBox.Ok

    class FakeDesktop:
        @staticmethod
        def openUrl(url):
            pass

    state = {"dlg": None}

    def fake_check():
        calls.append(1)
        # Simula un segundo clic mientras la comprobación sigue en curso.
        state["dlg"]._on_check_update()
        return {"ok": True, "version": "0.0.1", "url": "", "page": "", "notes": "", "available": False, "error": ""}

    dlg = SettingsDialog(None, store.default_config())
    qtbot.addWidget(dlg)
    state["dlg"] = dlg
    monkeypatch.setattr(dialogs, "QMessageBox", FakeMsgBox)
    monkeypatch.setattr(dialogs, "QDesktopServices", FakeDesktop)
    monkeypatch.setattr(dialogs, "check_app_update", fake_check)
    dlg._on_check_update()
    assert len(calls) == 1
    assert dlg.btn_check_update.isEnabled()
