"""Diálogos de YMusic Desktop: ajustes y letra de la canción."""

from __future__ import annotations

import os
import threading

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from .backend import fetch_lyrics_data, update_ytdlp, ytdlp_version
from .store import APP_DIR, LOG_PATH, log_event

COOKIE_MODES = [
    ("Sin cookies (puede fallar si YouTube pide verificación)", "none"),
    ("Cookies de Microsoft Edge (cierra Edge antes)", "edge"),
    ("Cookies de Google Chrome (cierra Chrome antes)", "chrome"),
    ("Cookies de Mozilla Firefox", "firefox"),
    ("Archivo cookies.txt", "file"),
]


class SettingsDialog(QDialog):
    def __init__(self, parent, config: dict) -> None:
        super().__init__(parent)
        self.setWindowTitle("Ajustes")
        self.setMinimumWidth(600)
        self._config = dict(config)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 14)
        layout.setSpacing(10)

        form = QFormLayout()
        form.setSpacing(10)

        self.cmb_cookies = QComboBox()
        for label, value in COOKIE_MODES:
            self.cmb_cookies.addItem(label, value)
        idx = self.cmb_cookies.findData(self._config.get("cookies_mode", "none"))
        self.cmb_cookies.setCurrentIndex(max(0, idx))

        cookies_row = QHBoxLayout()
        cookies_row.addWidget(self.cmb_cookies, 1)

        self.edt_cookies = QLineEdit(self._config.get("cookies_file", ""))
        self.edt_cookies.setPlaceholderText("Ruta de cookies.txt")
        self.btn_browse_cookies = QPushButton("Examinar…")
        self.btn_browse_cookies.clicked.connect(self._browse_cookies)
        cookies_row.addWidget(self.edt_cookies, 1)
        cookies_row.addWidget(self.btn_browse_cookies)
        form.addRow("Cookies de YouTube", cookies_row)

        dl_row = QHBoxLayout()
        self.edt_download = QLineEdit(self._config.get("download_dir", ""))
        self.btn_browse_dl = QPushButton("Carpeta…")
        self.btn_browse_dl.clicked.connect(self._browse_download)
        dl_row.addWidget(self.edt_download, 1)
        dl_row.addWidget(self.btn_browse_dl)
        form.addRow("Carpeta de descargas", dl_row)

        self.cmb_format = QComboBox()
        self.cmb_format.addItem("MP3 192 kbps (con carátula y etiquetas)", "mp3")
        self.cmb_format.addItem("Original m4a/webm (sin convertir, más rápido)", "original")
        idx = self.cmb_format.findData(self._config.get("download_format", "mp3"))
        self.cmb_format.setCurrentIndex(max(0, idx))
        form.addRow("Formato de descarga", self.cmb_format)

        self.cmb_bitrate = QComboBox()
        self.cmb_bitrate.addItem("128 kbps (menos espacio)", "128")
        self.cmb_bitrate.addItem("192 kbps (recomendado)", "192")
        self.cmb_bitrate.addItem("320 kbps (máxima calidad)", "320")
        idx = self.cmb_bitrate.findData(str(self._config.get("mp3_bitrate", "192")))
        self.cmb_bitrate.setCurrentIndex(max(0, idx))
        form.addRow("Bitrate del MP3", self.cmb_bitrate)

        self.cmb_cache = QComboBox()
        self.cmb_cache.addItem("Desactivada", "0")
        self.cmb_cache.addItem("300 MB", "300")
        self.cmb_cache.addItem("500 MB (recomendado)", "500")
        self.cmb_cache.addItem("1000 MB", "1000")
        idx = self.cmb_cache.findData(str(self._config.get("cache_limit_mb", "500")))
        self.cmb_cache.setCurrentIndex(max(0, idx))
        form.addRow("Caché de reproducción", self.cmb_cache)

        self.cmb_quality = QComboBox()
        self.cmb_quality.addItem("Ahorro de datos (~48-64 kbps)", "low")
        self.cmb_quality.addItem("Normal (~128 kbps)", "normal")
        self.cmb_quality.addItem("Alta (~160-192 kbps)", "high")
        idx = self.cmb_quality.findData(self._config.get("stream_quality", "normal"))
        self.cmb_quality.setCurrentIndex(max(0, idx))
        form.addRow("Calidad de streaming", self.cmb_quality)

        self.cmb_theme = QComboBox()
        self.cmb_theme.addItem("Oscuro", "dark")
        self.cmb_theme.addItem("Claro", "light")
        idx = self.cmb_theme.findData(self._config.get("theme", "dark"))
        self.cmb_theme.setCurrentIndex(max(0, idx))
        form.addRow("Tema", self.cmb_theme)
        layout.addLayout(form)

        self.chk_tray = QCheckBox("Cerrar la ventana a la bandeja del sistema (mini-reproductor)")
        self.chk_tray.setChecked(bool(self._config.get("close_to_tray", True)))
        layout.addWidget(self.chk_tray)

        self.chk_startup = QCheckBox("Iniciar con Windows (minimizado en la bandeja)")
        self.chk_startup.setChecked(bool(self._config.get("start_with_windows", False)))
        layout.addWidget(self.chk_startup)

        self.chk_autofallback = QCheckBox(
            "Si YouTube pide anti-bot, reintentar con cookies de Edge/Chrome/Firefox"
        )
        self.chk_autofallback.setChecked(
            bool(self._config.get("cookies_autofallback", False))
        )
        layout.addWidget(self.chk_autofallback)

        hint = QLabel(
            "Si YouTube muestra «Sign in to confirm you're not a bot», desactiva la VPN "
            "o usa cookies de tu navegador. Para Edge/Chrome, ciérralo antes de "
            "reproducir; como alternativa exporta cookies.txt con una extensión del navegador."
        )
        hint.setWordWrap(True)
        hint.setObjectName("muted")
        layout.addWidget(hint)

        maint_title = QLabel("Mantenimiento")
        maint_title.setObjectName("nowTitle")
        layout.addWidget(maint_title)

        ytdlp_row = QHBoxLayout()
        self.lbl_ytdlp = QLabel(f"yt-dlp: {ytdlp_version()}")
        self.lbl_ytdlp.setObjectName("muted")
        ytdlp_row.addWidget(self.lbl_ytdlp, 1)
        self.btn_update_ytdlp = QPushButton("Actualizar yt-dlp")
        self.btn_update_ytdlp.clicked.connect(self._on_update_ytdlp)
        ytdlp_row.addWidget(self.btn_update_ytdlp)
        layout.addLayout(ytdlp_row)

        data_row = QHBoxLayout()
        btn_log = QPushButton("Abrir registro")
        btn_log.clicked.connect(self._open_log)
        data_row.addWidget(btn_log)
        btn_data = QPushButton("Carpeta de datos")
        btn_data.clicked.connect(self._open_data_folder)
        data_row.addWidget(btn_data)
        data_row.addStretch(1)
        layout.addLayout(data_row)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Guardar")
        buttons.button(QDialogButtonBox.Cancel).setText("Cancelar")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.cmb_cookies.currentIndexChanged.connect(self._sync_cookies)
        self._sync_cookies()

    def _sync_cookies(self) -> None:
        is_file = self.cmb_cookies.currentData() == "file"
        self.edt_cookies.setEnabled(is_file)
        self.btn_browse_cookies.setEnabled(is_file)

    def _browse_cookies(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Selecciona cookies.txt",
            self.edt_cookies.text() or "",
            "Archivos de cookies (*.txt);;Todos los archivos (*.*)",
        )
        if path:
            self.edt_cookies.setText(path)

    def _browse_download(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Carpeta de descargas", self.edt_download.text() or ""
        )
        if folder:
            self.edt_download.setText(folder)

    def _on_update_ytdlp(self) -> None:
        self.btn_update_ytdlp.setEnabled(False)
        self.btn_update_ytdlp.setText("Actualizando…")
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            ok, message = update_ytdlp()
        finally:
            QApplication.restoreOverrideCursor()
            self.btn_update_ytdlp.setEnabled(True)
            self.btn_update_ytdlp.setText("Actualizar yt-dlp")
        if ok:
            self.lbl_ytdlp.setText(f"yt-dlp: {ytdlp_version()} → se aplicará al reiniciar")
            QMessageBox.information(self, "yt-dlp", message)
        else:
            QMessageBox.warning(self, "yt-dlp", message)

    def _open_log(self) -> None:
        if not os.path.isfile(LOG_PATH):
            log_event("Registro abierto desde Ajustes")
        QDesktopServices.openUrl(QUrl.fromLocalFile(LOG_PATH))

    def _open_data_folder(self) -> None:
        os.makedirs(APP_DIR, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(APP_DIR))

    def result_config(self) -> dict:
        cfg = dict(self._config)
        cfg["cookies_mode"] = self.cmb_cookies.currentData()
        cfg["cookies_file"] = self.edt_cookies.text().strip()
        cfg["download_dir"] = self.edt_download.text().strip()
        cfg["download_format"] = self.cmb_format.currentData()
        cfg["mp3_bitrate"] = self.cmb_bitrate.currentData()
        cfg["cache_limit_mb"] = self.cmb_cache.currentData()
        cfg["cookies_autofallback"] = bool(self.chk_autofallback.isChecked())
        cfg["stream_quality"] = self.cmb_quality.currentData()
        cfg["theme"] = self.cmb_theme.currentData()
        cfg["close_to_tray"] = bool(self.chk_tray.isChecked())
        cfg["start_with_windows"] = bool(self.chk_startup.isChecked())
        return cfg


class LyricsDialog(QDialog):
    """Ventana con la letra de la canción actual (lrclib.net), sincronizada si hay tiempos."""

    lyrics_ready = Signal(object, str)

    def __init__(self, parent, song, time_provider=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Letra")
        self.resize(600, 640)
        self._time_provider = time_provider or (lambda: 0)
        self._synced: list = []
        self._last_index = -1

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 12)
        layout.setSpacing(8)

        title = getattr(song, "title", "") or ""
        channel = getattr(song, "channel", "") or ""

        lbl_title = QLabel(title)
        lbl_title.setObjectName("nowTitle")
        lbl_title.setWordWrap(True)
        layout.addWidget(lbl_title)

        self.lbl_status = QLabel(
            f"{channel} — buscando letra…" if channel else "Buscando letra…"
        )
        self.lbl_status.setObjectName("muted")
        layout.addWidget(self.lbl_status)

        self.list_synced = QListWidget()
        self.list_synced.setSelectionMode(QAbstractItemView.NoSelection)
        self.list_synced.setFocusPolicy(Qt.NoFocus)
        self.list_synced.hide()
        layout.addWidget(self.list_synced, 1)

        self.txt = QPlainTextEdit()
        self.txt.setReadOnly(True)
        layout.addWidget(self.txt, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.button(QDialogButtonBox.Close).setText("Cerrar")
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.timer = QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self._sync_tick)

        self.lyrics_ready.connect(self._on_ready)
        threading.Thread(
            target=self._worker, args=(title, channel), daemon=True
        ).start()

    def _worker(self, title: str, channel: str) -> None:
        try:
            data = fetch_lyrics_data(title, channel)
        except Exception as exc:  # noqa: BLE001
            error = str(exc)
            try:
                self.lyrics_ready.emit({}, error)
            except RuntimeError:
                pass
            return
        try:
            self.lyrics_ready.emit(data, "")
        except RuntimeError:
            pass

    def _on_ready(self, data, error: str) -> None:
        if error:
            self.lbl_status.setText("Letra no disponible")
            self.txt.setPlainText("No se pudo obtener la letra:\n\n" + error)
            return
        synced = list(data.get("synced") or [])
        plain = str(data.get("plain") or "")
        if synced:
            self._synced = synced
            self.list_synced.clear()
            for _time, line in synced:
                self.list_synced.addItem(line)
            self.txt.hide()
            self.list_synced.show()
            self.lbl_status.setText("Letra sincronizada — lrclib.net")
            self.timer.start()
            self._sync_tick()
        else:
            self.lbl_status.setText("Letra proporcionada por lrclib.net")
            self.txt.setPlainText(plain)

    def _sync_tick(self) -> None:
        if not self._synced:
            return
        try:
            ms = int(self._time_provider() or 0)
        except Exception:
            ms = 0
        if ms <= 0:
            return
        seconds = ms / 1000.0
        idx = -1
        for i, (start, _line) in enumerate(self._synced):
            if start <= seconds + 0.15:
                idx = i
            else:
                break
        if idx != self._last_index and 0 <= idx < self.list_synced.count():
            self.list_synced.setCurrentRow(idx)
            item = self.list_synced.item(idx)
            if item is not None:
                self.list_synced.scrollToItem(item, QAbstractItemView.PositionAtCenter)
            self._last_index = idx

    def closeEvent(self, event) -> None:
        try:
            self.timer.stop()
        except Exception:
            pass
        super().closeEvent(event)
