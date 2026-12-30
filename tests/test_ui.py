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
