"""Diálogos de YMusic Desktop: ajustes y letra de la canción."""

from __future__ import annotations

import os
import tempfile
import threading
import time

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QProgressDialog,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from . import __version__
from .backend import (
    EQ_BAND_LABELS,
    EQ_PRESETS,
    DownloadCancelled,
    check_app_update,
    check_cookies_file,
    download_update,
    eq_preset_bands,
    fetch_lyrics_data,
    update_ytdlp,
    ytdlp_version,
)
from .store import APP_DIR, LOG_PATH, export_backup, log_event, restore_backup

COOKIE_MODES = [
    ("Sin cookies (puede fallar si YouTube pide verificación)", "none"),
    ("Cookies de Microsoft Edge (cierra Edge antes)", "edge"),
    ("Cookies de Google Chrome (cierra Chrome antes)", "chrome"),
    ("Cookies de Mozilla Firefox", "firefox"),
    ("Archivo cookies.txt", "file"),
]


class _UpdateProgressDialog(QProgressDialog):
    """Progreso de descarga de la actualización que se puede cancelar de verdad.

    Además del botón «Cancelar», cerrar la ventana (X) o pulsar Esc también
    cuentan como cancelación: así nunca queda una descarga terminando en
    segundo plano que vuelva a abrir el instalador después.
    """

    def __init__(self, parent=None) -> None:
        super().__init__("Descargando la actualización…", "Cancelar", 0, 100, parent)
        self.setWindowTitle("Actualización")
        self.setWindowModality(Qt.WindowModal)
        self.setMinimumDuration(0)
        self.user_cancelled = False
        self._completed = False

    def cancel(self) -> None:
        self.user_cancelled = True
        super().cancel()

    def reject(self) -> None:
        # Esc o la X pasan por aquí.
        self.user_cancelled = True
        super().reject()

    def closeEvent(self, event) -> None:  # noqa: N802 (API de Qt)
        if not self._completed:
            self.user_cancelled = True
        super().closeEvent(event)

    def finish(self) -> None:
        """Cierra el diálogo tras una descarga correcta (no cuenta como cancelar)."""
        self._completed = True
        self.setValue(100)
        self.close()

    def should_cancel(self) -> bool:
        if self._completed:
            return False
        return bool(self.user_cancelled or self.wasCanceled())


class SettingsDialog(QDialog):
    def __init__(self, parent, config: dict) -> None:
        super().__init__(parent)
        self.setWindowTitle("Ajustes")
        self.setMinimumWidth(600)
        self._config = dict(config)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 18, 18, 14)
        outer.setSpacing(10)

        # El contenido va dentro de un área con scroll para que la ventana nunca
        # sea más alta que la pantalla (los botones quedan siempre visibles).
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget()
        scroll.setWidget(content)
        self._scroll = scroll
        outer.addWidget(scroll, 1)

        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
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
        self.btn_cookies_wizard = QPushButton("Asistente…")
        self.btn_cookies_wizard.setToolTip("Guía paso a paso para exportar cookies.txt")
        self.btn_cookies_wizard.clicked.connect(self._open_cookies_wizard)
        cookies_row.addWidget(self.btn_cookies_wizard)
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

        self.spn_font = QSpinBox()
        self.spn_font.setRange(8, 16)
        self.spn_font.setSuffix(" pt")
        try:
            self.spn_font.setValue(int(self._config.get("font_size_pt", 10) or 10))
        except (TypeError, ValueError):
            self.spn_font.setValue(10)
        self.spn_font.setToolTip("Tamaño de la fuente de la interfaz (8-16 pt)")
        form.addRow("Tamaño de fuente", self.spn_font)

        self._accent = str(self._config.get("accent_color") or "")
        accent_row = QHBoxLayout()
        self.btn_accent = QPushButton()
        self.btn_accent.setMinimumWidth(120)
        self.btn_accent.setToolTip("Elige el color de acento de la interfaz")
        self.btn_accent.clicked.connect(self._pick_accent)
        accent_row.addWidget(self.btn_accent)
        self.btn_accent_reset = QPushButton("Predeterminado")
        self.btn_accent_reset.setToolTip("Usar el color de acento del tema")
        self.btn_accent_reset.clicked.connect(self._reset_accent)
        accent_row.addWidget(self.btn_accent_reset)
        accent_row.addStretch(1)
        form.addRow("Color de acento", accent_row)
        self._sync_accent_label()

        eq_row = QHBoxLayout()
        self.cmb_eq = QComboBox()
        for label, value in EQ_PRESETS:
            self.cmb_eq.addItem(label, value)
        idx = self.cmb_eq.findData(str(self._config.get("equalizer_preset", "off")))
        self.cmb_eq.setCurrentIndex(max(0, idx))
        eq_row.addWidget(self.cmb_eq, 1)
        self.btn_eq_bands = QPushButton("Editar bandas…")
        self.btn_eq_bands.setToolTip("Ajustar manualmente las 10 bandas del ecualizador")
        self.btn_eq_bands.clicked.connect(self._edit_equalizer)
        eq_row.addWidget(self.btn_eq_bands)
        form.addRow("Ecualizador", eq_row)

        self.cmb_parallel = QComboBox()
        for n in (1, 2, 3):
            self.cmb_parallel.addItem(
                f"{n} descarga(s) a la vez" + (" (recomendado)" if n == 1 else ""), n
            )
        idx = self.cmb_parallel.findData(int(self._config.get("max_concurrent_downloads", 1)))
        self.cmb_parallel.setCurrentIndex(max(0, idx))
        form.addRow("Descargas simultáneas", self.cmb_parallel)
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

        self.chk_autoupdate = QCheckBox(
            "Actualizar yt-dlp automáticamente cada 7 días (al iniciar)"
        )
        self.chk_autoupdate.setChecked(bool(self._config.get("auto_update_ytdlp", True)))
        layout.addWidget(self.chk_autoupdate)

        self.chk_keep_partial = QCheckBox(
            "Conservar descargas a medias para reanudarlas (en vez de borrarlas)"
        )
        self.chk_keep_partial.setChecked(
            bool(self._config.get("keep_partial_downloads", True))
        )
        layout.addWidget(self.chk_keep_partial)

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

        app_row = QHBoxLayout()
        lbl_app = QLabel(f"YMusic Desktop: v{__version__}")
        lbl_app.setObjectName("muted")
        app_row.addWidget(lbl_app, 1)
        self.btn_check_update = QPushButton("Buscar actualizaciones")
        self.btn_check_update.setToolTip("Comprobar si hay una versión nueva en GitHub")
        self.btn_check_update.clicked.connect(self._on_check_update)
        app_row.addWidget(self.btn_check_update)
        layout.addLayout(app_row)

        data_row = QHBoxLayout()
        btn_log = QPushButton("Abrir registro")
        btn_log.clicked.connect(self._open_log)
        data_row.addWidget(btn_log)
        btn_data = QPushButton("Carpeta de datos")
        btn_data.clicked.connect(self._open_data_folder)
        data_row.addWidget(btn_data)
        data_row.addStretch(1)
        layout.addLayout(data_row)

        backup_row = QHBoxLayout()
        btn_export = QPushButton("Exportar copia (ZIP)…")
        btn_export.setToolTip(
            "Guarda ajustes, playlists, favoritos, historial y cola en un solo archivo"
        )
        btn_export.clicked.connect(self._export_backup)
        backup_row.addWidget(btn_export)
        btn_restore = QPushButton("Restaurar copia (ZIP)…")
        btn_restore.setToolTip("Reemplaza tus datos actuales con los de una copia")
        btn_restore.clicked.connect(self._restore_backup)
        backup_row.addWidget(btn_restore)
        backup_row.addStretch(1)
        layout.addLayout(backup_row)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Guardar")
        buttons.button(QDialogButtonBox.Cancel).setText("Cancelar")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)

        self.cmb_cookies.currentIndexChanged.connect(self._sync_cookies)
        self._sync_cookies()
        self._fit_to_screen()

    def _fit_to_screen(self) -> None:
        """Limita el alto/ancho del diálogo al tamaño disponible de la pantalla."""
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        max_h = max(320, int(avail.height() * 0.88))
        max_w = max(420, int(avail.width() * 0.92))
        self.setMaximumHeight(max_h)
        self.setMaximumWidth(max_w)
        hint = self.sizeHint()
        # Alto deseado = el del contenido completo + márgenes y botones.
        content_h = 0
        try:
            content_h = self._scroll.widget().sizeHint().height() + 120
        except Exception:
            content_h = hint.height()
        self.resize(min(max(hint.width(), 600), max_w), min(max(content_h, 320), max_h))

    def _sync_cookies(self) -> None:
        is_file = self.cmb_cookies.currentData() == "file"
        self.edt_cookies.setEnabled(is_file)
        self.btn_browse_cookies.setEnabled(is_file)

    def _sync_accent_label(self) -> None:
        if self._accent:
            self.btn_accent.setText(self._accent.upper())
            self.btn_accent.setStyleSheet(
                f"background-color: {self._accent}; color: #ffffff;"
                " border: 1px solid #00000055; padding: 4px 10px;"
            )
        else:
            self.btn_accent.setText("Del tema")
            self.btn_accent.setStyleSheet("")

    def _pick_accent(self) -> None:
        current = QColor(self._accent or "#ff3b30")
        color = QColorDialog.getColor(current, self, "Color de acento")
        if not color.isValid():
            return
        self._accent = color.name().lower()
        self._sync_accent_label()

    def _reset_accent(self) -> None:
        self._accent = ""
        self._sync_accent_label()

    def _browse_cookies(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Selecciona cookies.txt",
            self.edt_cookies.text() or "",
            "Archivos de cookies (*.txt);;Todos los archivos (*.*)",
        )
        if path:
            self.edt_cookies.setText(path)

    def _edit_equalizer(self) -> None:
        dlg = EqualizerDialog(
            self,
            str(self.cmb_eq.currentData() or "off"),
            list(self._config.get("equalizer_bands") or []),
        )
        if dlg.exec() != QDialog.Accepted:
            return
        preset, bands = dlg.result_values()
        self._config["equalizer_preset"] = preset
        self._config["equalizer_bands"] = bands
        idx = self.cmb_eq.findData(preset)
        if idx >= 0:
            self.cmb_eq.setCurrentIndex(idx)

    def _open_cookies_wizard(self) -> None:
        dlg = CookiesWizardDialog(self, self.edt_cookies.text().strip())
        if dlg.exec() != QDialog.Accepted:
            return
        path = dlg.selected_path()
        if path:
            self.edt_cookies.setText(path)
            idx = self.cmb_cookies.findData("file")
            if idx >= 0:
                self.cmb_cookies.setCurrentIndex(idx)
        self._sync_cookies()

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

    def _on_check_update(self) -> None:
        if getattr(self, "_update_busy", False):
            return
        self._update_busy = True
        self.btn_check_update.setEnabled(False)
        self.btn_check_update.setText("Buscando…")
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self._do_check_update()
        finally:
            QApplication.restoreOverrideCursor()
            self._update_busy = False
            self.btn_check_update.setEnabled(True)
            if self.btn_check_update.text() == "Buscando…":
                self.btn_check_update.setText("Buscar actualizaciones")

    def _do_check_update(self) -> None:
        info = check_app_update()
        if not info.get("ok"):
            self.btn_check_update.setText("Buscar actualizaciones")
            QMessageBox.warning(
                self, "Actualizaciones", info.get("error") or "No se pudo comprobar."
            )
            return
        self.btn_check_update.setText("Buscar actualizaciones")
        if not info.get("available"):
            QMessageBox.information(
                self,
                "Actualizaciones",
                f"Ya tienes la última versión (v{__version__})."
                + (f"\nPublicada: v{info['version']}." if info.get("version") else ""),
            )
            return
        notas = (info.get("notes") or "").strip()
        texto = f"Hay una versión nueva: v{info['version']} (tienes v{__version__})."
        if notas:
            texto += "\n\n" + notas[:600]
        if not info.get("url"):
            texto += "\n\nAbriré la página de la release en el navegador."
            QMessageBox.information(self, "Actualización disponible", texto)
            if info.get("page"):
                QDesktopServices.openUrl(QUrl(info["page"]))
            return
        texto += "\n\n¿Descargar el instalador ahora?"
        if (
            QMessageBox.question(
                self, "Actualización disponible", texto, QMessageBox.Yes | QMessageBox.No
            )
            != QMessageBox.Yes
        ):
            if info.get("page"):
                QDesktopServices.openUrl(QUrl(info["page"]))
            return
        nombre = os.path.basename(info["url"].split("?")[0]) or "YMusicDesktop-Setup.exe"
        destino = os.path.join(tempfile.gettempdir(), nombre)
        self.btn_check_update.setText("Descargando…")
        dlg = _UpdateProgressDialog(self)
        dlg.show()
        try:
            download_update(
                info["url"],
                destino,
                lambda pct: dlg.setValue(int(pct)),
                cancel_cb=dlg.should_cancel,
            )
        except DownloadCancelled:
            dlg.close()
            log_event("Actualización: descarga cancelada por el usuario")
            # Aviso discreto en el propio botón, sin abrir otra ventana.
            self.btn_check_update.setText("Descarga cancelada")
            QTimer.singleShot(4000, self._restore_check_button_text)
            return
        except Exception as exc:  # noqa: BLE001
            dlg.close()
            QMessageBox.warning(self, "Actualizaciones", str(exc))
            return
        dlg.finish()
        QDesktopServices.openUrl(QUrl.fromLocalFile(destino))
        QMessageBox.information(
            self,
            "Actualización",
            "Instalador descargado en:\n" + destino + "\n\nSe ha abierto para instalarlo.",
        )

    def _restore_check_button_text(self) -> None:
        """Devuelve el texto del botón tras el aviso temporal de «Descarga cancelada»."""
        try:
            self.btn_check_update.setText("Buscar actualizaciones")
        except RuntimeError:
            pass  # el diálogo ya se cerró

    def _export_backup(self) -> None:
        default_name = "ymusic-backup-" + time.strftime("%Y%m%d") + ".zip"
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Exportar copia de seguridad",
            default_name,
            "Copia ZIP (*.zip)",
        )
        if not path:
            return
        if not path.lower().endswith(".zip"):
            path += ".zip"
        try:
            count = export_backup(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Copia de seguridad", f"No se pudo crear la copia: {exc}")
            return
        QMessageBox.information(
            self,
            "Copia de seguridad",
            f"Copia creada con {count} archivo(s):\n{path}",
        )

    def _restore_backup(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Restaurar copia de seguridad",
            "",
            "Copia ZIP (*.zip)",
        )
        if not path:
            return
        if (
            QMessageBox.question(
                self,
                "Restaurar copia",
                "Se reemplazarán tus ajustes, playlists, favoritos, historial y cola actuales.\n"
                "¿Continuar?",
            )
            != QMessageBox.Yes
        ):
            return
        try:
            restored = restore_backup(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Restaurar copia", f"No se pudo restaurar: {exc}")
            return
        QMessageBox.information(
            self,
            "Restaurar copia",
            "Restaurado: "
            + ", ".join(restored)
            + ".\n\nReinicia YMusic Desktop para aplicar los cambios.",
        )
        self.done(0)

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
        cfg["auto_update_ytdlp"] = bool(self.chk_autoupdate.isChecked())
        cfg["equalizer_preset"] = str(self.cmb_eq.currentData() or "off")
        cfg["equalizer_bands"] = list(self._config.get("equalizer_bands") or [])
        cfg["max_concurrent_downloads"] = int(self.cmb_parallel.currentData() or 1)
        cfg["stream_quality"] = self.cmb_quality.currentData()
        cfg["theme"] = self.cmb_theme.currentData()
        cfg["accent_color"] = self._accent
        cfg["font_size_pt"] = int(self.spn_font.value())
        cfg["keep_partial_downloads"] = bool(self.chk_keep_partial.isChecked())
        cfg["close_to_tray"] = bool(self.chk_tray.isChecked())
        cfg["start_with_windows"] = bool(self.chk_startup.isChecked())
        return cfg


class EqualizerDialog(QDialog):
    """Ecualizador: presets de VLC y 10 bandas ajustables a mano (dB de −20 a +20)."""

    BAND_COUNT = 10

    def __init__(self, parent, preset: str = "off", bands=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Ecualizador")
        self.setMinimumWidth(560)
        self._values = [float(v) for v in (bands or [])][: self.BAND_COUNT]
        while len(self._values) < self.BAND_COUNT:
            self._values.append(0.0)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 12)
        layout.setSpacing(10)

        top = QHBoxLayout()
        lbl = QLabel("Preset:")
        top.addWidget(lbl)
        self.cmb_preset = QComboBox()
        for label, value in EQ_PRESETS:
            self.cmb_preset.addItem(label, value)
        top.addWidget(self.cmb_preset, 1)
        layout.addLayout(top)

        grid = QGridLayout()
        grid.setSpacing(6)
        self.sliders: list[QSlider] = []
        self._lbl_values: list[QLabel] = []
        for i in range(self.BAND_COUNT):
            slider = QSlider(Qt.Vertical)
            slider.setRange(-20, 20)
            slider.setValue(int(round(self._values[i])))
            slider.setFixedHeight(140)
            slider.setToolTip(EQ_BAND_LABELS[i] + ": %+d dB" % slider.value())
            slider.valueChanged.connect(self._on_slider_changed)
            self.sliders.append(slider)
            grid.addWidget(slider, 0, i)
            lbl_val = QLabel(f"{int(round(self._values[i])):+d}")
            lbl_val.setObjectName("muted")
            lbl_val.setAlignment(Qt.AlignCenter)
            self._lbl_values.append(lbl_val)
            grid.addWidget(lbl_val, 1, i)
            lbl_freq = QLabel(EQ_BAND_LABELS[i])
            lbl_freq.setObjectName("muted")
            lbl_freq.setAlignment(Qt.AlignCenter)
            grid.addWidget(lbl_freq, 2, i)
        layout.addLayout(grid)

        hint = QLabel(
            "Mueve las bandas para crear tu propio ajuste (se guarda como «Personalizado»). "
            "El ecualizador depende del motor de VLC y se aplica al instante."
        )
        hint.setWordWrap(True)
        hint.setObjectName("muted")
        layout.addWidget(hint)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Aplicar")
        buttons.button(QDialogButtonBox.Cancel).setText("Cancelar")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        idx = self.cmb_preset.findData(preset or "off")
        self.cmb_preset.setCurrentIndex(max(0, idx))
        self.cmb_preset.currentIndexChanged.connect(self._on_preset_changed)
        self._load_preset(str(self.cmb_preset.currentData()))

    def _load_preset(self, preset: str) -> None:
        bands = eq_preset_bands(preset) if preset not in ("off", "custom") else []
        if preset == "off":
            bands = [0.0] * self.BAND_COUNT
        if bands:
            self._values = (bands + [0.0] * self.BAND_COUNT)[: self.BAND_COUNT]
            self._update_sliders()

    def _update_sliders(self) -> None:
        for i, slider in enumerate(self.sliders):
            slider.blockSignals(True)
            slider.setValue(int(round(self._values[i])))
            slider.blockSignals(False)
            self._lbl_values[i].setText(f"{int(round(self._values[i])):+d}")

    def _on_preset_changed(self, _index) -> None:
        self._load_preset(str(self.cmb_preset.currentData()))

    def _on_slider_changed(self, value: int) -> None:
        self._values = [float(s.value()) for s in self.sliders]
        for i, lbl in enumerate(self._lbl_values):
            lbl.setText(f"{int(self.sliders[i].value()):+d}")
        if str(self.cmb_preset.currentData()) != "custom":
            idx = self.cmb_preset.findData("custom")
            if idx >= 0:
                self.cmb_preset.blockSignals(True)
                self.cmb_preset.setCurrentIndex(idx)
                self.cmb_preset.blockSignals(False)

    def result_values(self) -> tuple[str, list[float]]:
        preset = str(self.cmb_preset.currentData() or "off")
        bands = [float(s.value()) for s in self.sliders]
        return preset, bands


class CookiesWizardDialog(QDialog):
    """Guía paso a paso para exportar cookies.txt y comprobación del archivo."""

    def __init__(self, parent, current_path: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle("Asistente de cookies de YouTube")
        self.setMinimumWidth(620)
        self._path = current_path or ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 14)
        layout.setSpacing(10)

        title = QLabel("Cómo obtener un cookies.txt")
        title.setObjectName("nowTitle")
        layout.addWidget(title)

        steps = QLabel(
            "1. Abre tu navegador (Chrome, Edge o Firefox) e inicia sesión en youtube.com.\n"
            "   Si ya no te pide verificación, no necesitas cookies: déjalo en «Sin cookies».\n"
            "2. Instala una extensión exportadora de cookies en formato Netscape, por ejemplo\n"
            "   «Get cookies.txt LOCALLY» (Chrome/Edge) o «cookies.txt» (Firefox).\n"
            "3. Entra en https://www.youtube.com y pulsa el icono de la extensión → Exportar.\n"
            "4. Guarda el archivo (cookies.txt) en una carpeta que no borres, por ejemplo\n"
            "   C:\\Users\\<tu usuario>\\Documents\\cookies.txt\n"
            "5. Púlsa «Comprobar archivo…» aquí abajo y, si es correcto, «Usar este archivo»."
        )
        steps.setWordWrap(True)
        steps.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(steps)

        note = QLabel(
            "Las cookies son como tu contraseña: no las compartas ni las subas a Internet. "
            "Caducan cada cierto tiempo; si vuelve a fallar, expórtalas de nuevo."
        )
        note.setWordWrap(True)
        note.setObjectName("muted")
        layout.addWidget(note)

        path_row = QHBoxLayout()
        self.edt_path = QLineEdit(self._path)
        self.edt_path.setPlaceholderText("Ruta de cookies.txt")
        path_row.addWidget(self.edt_path, 1)
        self.btn_browse = QPushButton("Elegir archivo…")
        self.btn_browse.clicked.connect(self._browse)
        path_row.addWidget(self.btn_browse)
        self.btn_check = QPushButton("Comprobar archivo…")
        self.btn_check.clicked.connect(self._check)
        path_row.addWidget(self.btn_check)
        layout.addLayout(path_row)

        self.lbl_result = QLabel("")
        self.lbl_result.setWordWrap(True)
        self.lbl_result.setObjectName("muted")
        layout.addWidget(self.lbl_result)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Usar este archivo")
        buttons.button(QDialogButtonBox.Cancel).setText("Cancelar")
        buttons.accepted.connect(self._accept_if_valid)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Selecciona cookies.txt",
            self.edt_path.text() or "",
            "Archivos de cookies (*.txt);;Todos los archivos (*.*)",
        )
        if path:
            self.edt_path.setText(path)
            self._check()

    def _check(self) -> bool:
        ok, message = check_cookies_file(self.edt_path.text())
        self.lbl_result.setText(("✔ " if ok else "✖ ") + message)
        return ok

    def _accept_if_valid(self) -> None:
        ok, message = check_cookies_file(self.edt_path.text())
        self.lbl_result.setText(("✔ " if ok else "✖ ") + message)
        if not ok:
            QMessageBox.warning(
                self,
                "Cookies",
                "Ese archivo no sirve como cookies.txt:\n\n" + message,
            )
            return
        self._path = self.edt_path.text().strip()
        self.accept()

    def selected_path(self) -> str:
        return self._path


class LyricsDialog(QDialog):
    """Ventana con la letra de la canción actual (lrclib.net), sincronizada si hay tiempos."""

    lyrics_ready = Signal(object, str)

    def __init__(self, parent, song, time_provider=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Letra")
        self.resize(620, 680)
        self._time_provider = time_provider or (lambda: 0)
        self._synced: list = []
        self._plain = ""
        self._last_index = -1
        self._offset = 0.0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 12)
        layout.setSpacing(8)

        title = getattr(song, "title", "") or ""
        channel = getattr(song, "channel", "") or ""
        self._song_title = title
        self._song_channel = channel

        lbl_title = QLabel(title)
        lbl_title.setObjectName("nowTitle")
        lbl_title.setWordWrap(True)
        layout.addWidget(lbl_title)

        self.lbl_status = QLabel(
            f"{channel} — buscando letra…" if channel else "Buscando letra…"
        )
        self.lbl_status.setObjectName("muted")
        layout.addWidget(self.lbl_status)

        tools = QHBoxLayout()
        tools.setSpacing(6)
        self.btn_offset_minus = QPushButton("− 0.5 s")
        self.btn_offset_minus.setToolTip("Adelantar la letra medio segundo")
        self.btn_offset_minus.clicked.connect(lambda: self._shift_offset(-0.5))
        tools.addWidget(self.btn_offset_minus)
        self.btn_offset_plus = QPushButton("+ 0.5 s")
        self.btn_offset_plus.setToolTip("Retrasar la letra medio segundo")
        self.btn_offset_plus.clicked.connect(lambda: self._shift_offset(0.5))
        tools.addWidget(self.btn_offset_plus)
        self.btn_reset_offset = QPushButton("0 s")
        self.btn_reset_offset.setToolTip("Quitar el desfase")
        self.btn_reset_offset.clicked.connect(self._reset_offset)
        tools.addWidget(self.btn_reset_offset)
        tools.addStretch(1)
        self.btn_copy = QPushButton("Copiar letra")
        self.btn_copy.clicked.connect(self._copy_lyrics)
        tools.addWidget(self.btn_copy)
        layout.addLayout(tools)
        self._sync_tool_state()

        search_row = QHBoxLayout()
        search_row.setSpacing(6)
        self.edt_query = QLineEdit()
        self.edt_query.setPlaceholderText("¿Otra letra? Escribe «artista - título» y pulsa Buscar")
        self.edt_query.returnPressed.connect(self._manual_search)
        search_row.addWidget(self.edt_query, 1)
        self.btn_search = QPushButton("Buscar")
        self.btn_search.clicked.connect(self._manual_search)
        search_row.addWidget(self.btn_search)
        layout.addLayout(search_row)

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
        self._start_search(title, channel)

    def _start_search(self, title: str, channel: str) -> None:
        self.btn_search.setEnabled(False)
        if self.btn_search.text() != "Buscando…":
            self.btn_search.setText("Buscando…")
        threading.Thread(
            target=self._worker, args=(title, channel), daemon=True
        ).start()

    def _manual_search(self) -> None:
        query = self.edt_query.text().strip()
        if not query:
            self.lbl_status.setText("Escribe «artista - título» para buscar otra letra.")
            return
        self.lbl_status.setText(f"Buscando «{query}»…")
        self._start_search(query, "")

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
        self.btn_search.setEnabled(True)
        self.btn_search.setText("Buscar")
        if error:
            self.lbl_status.setText("Letra no disponible")
            self.txt.setPlainText(
                "No se pudo obtener la letra:\n\n"
                + error
                + "\n\nPrueba a escribir «artista - título» arriba y pulsa Buscar."
            )
            self.txt.show()
            self.list_synced.hide()
            self._sync_tool_state()
            return
        synced = list(data.get("synced") or [])
        plain = str(data.get("plain") or "")
        self._plain = plain
        self._last_index = -1
        if synced:
            self._synced = synced
            self.list_synced.clear()
            for _time, line in synced:
                self.list_synced.addItem(line)
            self.txt.hide()
            self.list_synced.show()
            self.timer.start()
            self._sync_tick()
        else:
            self._synced = []
            self.timer.stop()
            self.txt.setPlainText(plain)
            self.txt.show()
            self.list_synced.hide()
        self._sync_tool_state()

    def _sync_tool_state(self) -> None:
        has_synced = bool(self._synced)
        for btn in (self.btn_offset_minus, self.btn_offset_plus, self.btn_reset_offset):
            btn.setEnabled(has_synced)
        self.btn_offset_minus.setVisible(has_synced)
        self.btn_offset_plus.setVisible(has_synced)
        self.btn_reset_offset.setVisible(has_synced)
        if has_synced:
            offset_txt = f"{self._offset:+.1f} s".replace("+0.0", "0.0")
            self.lbl_status.setText(
                f"Letra sincronizada — lrclib.net · desfase {offset_txt}"
            )
        elif self._plain:
            self.lbl_status.setText("Letra proporcionada por lrclib.net")

    def _shift_offset(self, delta: float) -> None:
        self._offset = round(self._offset + delta, 1)
        self._last_index = -1
        self._sync_tool_state()
        self._sync_tick()

    def _reset_offset(self) -> None:
        self._offset = 0.0
        self._last_index = -1
        self._sync_tool_state()
        self._sync_tick()

    def _copy_lyrics(self) -> None:
        text = self._plain or "\n".join(line for _t, line in self._synced if line)
        if not text.strip():
            self.lbl_status.setText("No hay letra para copiar.")
            return
        QApplication.clipboard().setText(text)
        self.lbl_status.setText("Letra copiada al portapapeles.")

    def _sync_tick(self) -> None:
        if not self._synced:
            return
        try:
            ms = int(self._time_provider() or 0)
        except Exception:
            ms = 0
        if ms <= 0:
            return
        seconds = ms / 1000.0 - self._offset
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
