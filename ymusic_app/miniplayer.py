"""Mini-reproductor flotante de YMusic Desktop."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout, QWidget

def _clock(seconds: float) -> str:
    """Devuelve 'm:ss' o 'h:mm:ss' (nunca '—', también para 0)."""
    total = max(0, int(seconds or 0))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


class MiniPlayer(QWidget):
    """Ventana compacta siempre visible con título, controles y progreso."""

    def __init__(self, main_window) -> None:
        super().__init__(
            None,
            Qt.Window
            | Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool,
        )
        self.main = main_window
        self._drag_offset = None
        self.setObjectName("miniPlayer")
        self.setWindowTitle("YMusic Desktop — mini-reproductor")
        self.setFixedWidth(380)
        self.setMinimumHeight(100)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(4)

        head = QHBoxLayout()
        head.setSpacing(6)
        self.lbl_title = QLabel("Nada en reproducción")
        self.lbl_title.setObjectName("nowTitle")
        self.lbl_title.setWordWrap(False)
        head.addWidget(self.lbl_title, 1)
        self.btn_open = QPushButton("⤢")
        self.btn_open.setObjectName("iconButton")
        self.btn_open.setToolTip("Abrir la ventana principal")
        self.btn_open.clicked.connect(self._open_main)
        head.addWidget(self.btn_open)
        self.btn_hide = QPushButton("✕")
        self.btn_hide.setObjectName("iconButton")
        self.btn_hide.setToolTip("Cerrar el mini-reproductor")
        self.btn_hide.clicked.connect(self.hide)
        head.addWidget(self.btn_hide)
        lay.addLayout(head)

        self.lbl_channel = QLabel("")
        self.lbl_channel.setObjectName("nowChannel")
        lay.addWidget(self.lbl_channel)

        row = QHBoxLayout()
        row.setSpacing(4)
        row.addStretch(1)
        self.btn_prev = QPushButton("⏮")
        self.btn_prev.setObjectName("iconButton")
        self.btn_prev.setToolTip("Anterior")
        self.btn_prev.clicked.connect(lambda: self.main.on_prev_track())
        row.addWidget(self.btn_prev)
        self.btn_play = QPushButton("▶")
        self.btn_play.setObjectName("playButton")
        self.btn_play.setToolTip("Reproducir / Pausa")
        self.btn_play.clicked.connect(lambda: self.main.on_play_pause())
        row.addWidget(self.btn_play)
        self.btn_next = QPushButton("⏭")
        self.btn_next.setObjectName("iconButton")
        self.btn_next.setToolTip("Siguiente")
        self.btn_next.clicked.connect(lambda: self.main.on_next_track())
        row.addWidget(self.btn_next)
        row.addSpacing(8)
        self.lbl_time = QLabel("0:00 / 0:00")
        self.lbl_time.setObjectName("muted")
        row.addWidget(self.lbl_time)
        row.addStretch(1)
        lay.addLayout(row)

        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, 1000)
        self.slider.setValue(0)
        self.slider.sliderReleased.connect(self._seek_released)
        lay.addWidget(self.slider)

    # -------- acciones
    def _open_main(self) -> None:
        try:
            self.main.show_window()
        except Exception:
            pass

    def _seek_released(self) -> None:
        player = getattr(self.main, "player", None)
        if player is None:
            return
        try:
            player.set_time(int(self.slider.value()))
        except Exception:
            pass

    # -------- sincronización con el reproductor principal
    def sync(self, title: str, channel: str, playing: bool, pos_ms: int, length_ms: int) -> None:
        title = title or "Nada en reproducción"
        self.lbl_title.setText(title)
        self.lbl_title.setToolTip(title)
        self.lbl_channel.setText(channel or "")
        symbol = "⏸" if playing else "▶"
        if self.btn_play.text() != symbol:
            self.btn_play.setText(symbol)
        total = max(0, int(length_ms or 0))
        cur = max(0, min(int(pos_ms or 0), total)) if total else max(0, int(pos_ms or 0))
        self.slider.blockSignals(True)
        self.slider.setRange(0, max(1, total))
        if not self.slider.isSliderDown():
            self.slider.setValue(cur)
        self.slider.blockSignals(False)
        self.lbl_time.setText(f"{_clock(cur / 1000)} / {_clock(total / 1000)}")

    # -------- arrastrar la ventana sin marco
    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_offset is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    def closeEvent(self, event) -> None:
        event.ignore()
        self.hide()
