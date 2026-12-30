"""Temas (QSS) e icono de la aplicación para YMusic Desktop."""

from __future__ import annotations

import re

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap

PALETTES = {
    "dark": {
        "bg": "#121212",
        "panel": "#181818",
        "elevated": "#232323",
        "hover": "#2c2c2c",
        "sidebar": "#0b0b0b",
        "border": "#2e2e2e",
        "text": "#f4f4f4",
        "muted": "#a8a8a8",
        "accent": "#ff3b30",
        "accent_hover": "#ff5a52",
        "accent_text": "#ffffff",
        "selection": "#40201e",
        "selection_text": "#ffffff",
        "input": "#1f1f1f",
        "progress_bg": "#3a3a3a",
    },
    "light": {
        "bg": "#f5f5f5",
        "panel": "#ffffff",
        "elevated": "#ffffff",
        "hover": "#f0f0f0",
        "sidebar": "#ebebeb",
        "border": "#d8d8d8",
        "text": "#181818",
        "muted": "#666666",
        "accent": "#e03127",
        "accent_hover": "#c9271e",
        "accent_text": "#ffffff",
        "selection": "#ffe1de",
        "selection_text": "#181818",
        "input": "#ffffff",
        "progress_bg": "#d9d9d9",
    },
}


def _mix(color_a: QColor, color_b: QColor, amount: float) -> QColor:
    """Mezcla dos colores (amount=0 → color_a, amount=1 → color_b)."""
    out = QColor()
    out.setRedF(color_a.redF() * (1 - amount) + color_b.redF() * amount)
    out.setGreenF(color_a.greenF() * (1 - amount) + color_b.greenF() * amount)
    out.setBlueF(color_a.blueF() * (1 - amount) + color_b.blueF() * amount)
    return out


def accent_tokens(theme: str, accent: str = "") -> dict:
    """Deriva hover, selección y texto legible a partir de un color de acento."""
    base = PALETTES.get(theme, PALETTES["dark"])
    tokens = dict(base)
    if not accent or not QColor(accent).isValid():
        return tokens
    col = QColor(accent)
    tokens["accent"] = col.name()
    tokens["accent_hover"] = (
        col.lighter(118) if col.lightness() < 140 else col.darker(115)
    ).name()
    bg = QColor(base["bg"])
    tokens["selection"] = _mix(bg, col, 0.30).name()
    tokens["selection_text"] = base["text"]
    luminance = 0.299 * col.red() + 0.587 * col.green() + 0.114 * col.blue()
    tokens["accent_text"] = "#101010" if luminance > 150 else "#ffffff"
    return tokens


def palette(theme: str, accent: str = "") -> dict:
    return accent_tokens(theme, accent)


def _scale_font_sizes(qss: str, font_pt: int) -> str:
    """Reescala todos los ``font-size: Npt`` del QSS respecto al tamaño base (10 pt)."""
    try:
        factor = max(0.7, min(2.0, float(font_pt) / 10.0))
    except (TypeError, ValueError):
        factor = 1.0
    if abs(factor - 1.0) < 0.01:
        return qss

    def repl(match: "re.Match") -> str:
        try:
            value = float(match.group(1)) * factor
        except ValueError:
            return match.group(0)
        return f"font-size: {max(6.0, round(value, 1)):g}pt"

    return re.sub(r"font-size:\s*(\d+(?:\.\d+)?)pt", repl, qss)


def build_qss(theme: str, accent: str = "", font_pt: int = 10) -> str:
    c = palette(theme, accent)
    return _scale_font_sizes(f"""
* {{
    font-family: "Segoe UI", "Segoe UI Variable", Arial;
    font-size: 10pt;
    color: {c["text"]};
}}
QMainWindow, QDialog, QMessageBox, QInputDialog {{
    background-color: {c["bg"]};
}}
QWidget#central, QWidget#contentArea, QWidget#searchPage, QWidget#queuePage,
QWidget#playlistsPage, QWidget#downloadsPage, QWidget#videoPage, QStackedWidget {{
    background-color: {c["bg"]};
}}
QFrame#videoHost {{
    background-color: #000000;
    border: 1px solid {c["border"]};
    border-radius: 8px;
}}
QWidget#topBar {{
    background-color: {c["panel"]};
    border-bottom: 1px solid {c["border"]};
}}
QWidget#playerBar {{
    background-color: {c["panel"]};
    border-top: 1px solid {c["border"]};
}}
QWidget#miniPlayer {{
    background-color: {c["panel"]};
    border: 1px solid {c["accent"]};
}}
QFrame#sidePanel {{
    background-color: {c["sidebar"]};
    border-right: 1px solid {c["border"]};
}}
QLabel {{ background: transparent; }}
QLabel#appTitle {{
    font-size: 14pt;
    font-weight: 700;
    color: {c["accent"]};
}}
QLabel#sectionTitle {{
    font-size: 13pt;
    font-weight: 700;
}}
QLabel#muted {{ color: {c["muted"]}; }}
QLabel#nowTitle {{ font-size: 11pt; font-weight: 600; }}
QLabel#nowChannel {{ color: {c["muted"]}; font-size: 9pt; }}
QLabel#artPlaceholder {{
    background-color: {c["elevated"]};
    border-radius: 8px;
    font-size: 22pt;
}}
QLabel#emptyHint {{
    color: {c["muted"]};
    font-size: 11pt;
    padding: 24px;
}}

QLineEdit, QComboBox {{
    background-color: {c["input"]};
    border: 1px solid {c["border"]};
    border-radius: 16px;
    padding: 8px 14px;
    selection-background-color: {c["accent"]};
    selection-color: {c["accent_text"]};
}}
QLineEdit:focus, QComboBox:focus {{ border: 1px solid {c["accent"]}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{
    background-color: {c["panel"]};
    border: 1px solid {c["border"]};
    selection-background-color: {c["selection"]};
    selection-color: {c["selection_text"]};
    outline: none;
}}

QPushButton {{
    background-color: {c["elevated"]};
    border: 1px solid {c["border"]};
    border-radius: 8px;
    padding: 7px 14px;
}}
QPushButton:hover {{ background-color: {c["hover"]}; border-color: {c["accent"]}; }}
QPushButton:pressed {{ background-color: {c["border"]}; }}
QPushButton:disabled {{ color: {c["muted"]}; border-color: {c["border"]}; }}
QPushButton[class="primary"] {{
    background-color: {c["accent"]};
    border: 1px solid {c["accent"]};
    color: {c["accent_text"]};
    font-weight: 700;
}}
QPushButton[class="primary"]:hover {{
    background-color: {c["accent_hover"]};
    border-color: {c["accent_hover"]};
}}
QPushButton#playButton {{
    background-color: {c["accent"]};
    border: none;
    border-radius: 20px;
    color: {c["accent_text"]};
    font-size: 13pt;
    font-weight: 700;
    min-width: 40px;
    max-width: 40px;
    min-height: 40px;
    max-height: 40px;
    padding: 0;
}}
QPushButton#playButton:hover {{ background-color: {c["accent_hover"]}; }}
QPushButton#iconButton {{
    background: transparent;
    border: none;
    padding: 4px 8px;
    font-size: 13pt;
}}
QPushButton#iconButton:hover {{ color: {c["accent"]}; background: transparent; }}
QPushButton#iconButton:checked {{ color: {c["accent"]}; background: transparent; }}
QCheckBox {{ spacing: 8px; }}

QListWidget, QTableWidget, QPlainTextEdit {{
    background-color: {c["panel"]};
    border: 1px solid {c["border"]};
    border-radius: 10px;
    outline: none;
    alternate-background-color: {c["panel"]};
}}
QListWidget::item {{
    padding: 8px 10px;
    border-radius: 6px;
}}
QListWidget::item:hover {{ background-color: {c["hover"]}; }}
QListWidget::item:selected {{
    background-color: {c["selection"]};
    color: {c["selection_text"]};
}}
QTableWidget {{
    gridline-color: transparent;
}}
QTableWidget::item {{
    padding: 6px 8px;
    border: none;
}}
QTableWidget::item:selected {{
    background-color: {c["selection"]};
    color: {c["selection_text"]};
}}
QHeaderView::section {{
    background-color: {c["panel"]};
    color: {c["muted"]};
    border: none;
    border-bottom: 1px solid {c["border"]};
    padding: 7px 8px;
    font-weight: 600;
}}
QTableCornerButton::section {{ background-color: {c["panel"]}; border: none; }}

QListWidget#navList {{
    background-color: {c["sidebar"]};
    border: none;
    border-radius: 0;
    padding: 8px 6px;
}}
QListWidget#navList::item {{
    padding: 11px 12px;
    border-radius: 8px;
    font-size: 10.5pt;
    color: {c["muted"]};
}}
QListWidget#navList::item:selected {{
    background-color: {c["elevated"]};
    color: {c["text"]};
    font-weight: 700;
    border-left: 3px solid {c["accent"]};
}}
QListWidget#playlistList {{ background-color: {c["panel"]}; }}

QSlider::groove:horizontal {{
    height: 4px;
    background: {c["progress_bg"]};
    border-radius: 2px;
}}
QSlider::sub-page:horizontal {{
    background: {c["accent"]};
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    background: {c["text"]};
    width: 12px;
    height: 12px;
    margin: -4px 0;
    border-radius: 6px;
}}
QSlider::handle:horizontal:hover {{ background: {c["accent"]}; }}

QMenu {{
    background-color: {c["panel"]};
    border: 1px solid {c["border"]};
    border-radius: 8px;
    padding: 6px;
}}
QMenu::item {{ padding: 7px 18px; border-radius: 5px; }}
QMenu::item:selected {{ background-color: {c["selection"]}; color: {c["selection_text"]}; }}
QMenu::separator {{ height: 1px; background: {c["border"]}; margin: 5px 8px; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{
    background: {c["progress_bg"]};
    border-radius: 5px;
    min-height: 30px;
}}
QScrollBar::handle:vertical:hover {{ background: {c["accent"]}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{
    background: {c["progress_bg"]};
    border-radius: 5px;
    min-width: 30px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}

QStatusBar {{
    background-color: {c["panel"]};
    color: {c["muted"]};
    border-top: 1px solid {c["border"]};
}}
QStatusBar::item {{ border: none; }}
QTabBar::tab {{ background: transparent; padding: 8px 14px; }}
""", font_pt)


def build_app_icon() -> QIcon:
    """Genera el icono (círculo rojo con nota musical) sin archivos externos."""
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        pix = QPixmap(size, size)
        pix.fill(QColor(0, 0, 0, 0))
        painter = QPainter(pix)
        painter.setRenderHint(QPainter.Antialiasing, True)
        if size <= 24:
            painter.setBrush(QColor("#ff3b30"))
            painter.setPen(QColor(0, 0, 0, 0))
            painter.drawEllipse(QRectF(1, 1, size - 2, size - 2))
            painter.end()
            icon.addPixmap(pix)
            continue
        painter.setBrush(QColor("#ff3b30"))
        painter.setPen(QColor(255, 255, 255, 220))
        painter.drawEllipse(QRectF(2, 2, size - 4, size - 4))
        font = QFont("Segoe UI Symbol", int(size * 0.50))
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor("#ffffff"))
        painter.drawText(pix.rect(), Qt.AlignCenter, "♫")
        painter.end()
        icon.addPixmap(pix)
    return icon


def make_ico(path: str) -> None:
    """Genera el archivo .ico para el ejecutable usando Pillow."""
    from PIL import Image, ImageDraw, ImageFont

    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((4, 4, size - 4, size - 4), fill="#ff3b30", outline=(220, 255, 255, 255), width=2)
    draw.ellipse((4, 4, size - 4, size - 4), fill="#ff3b30", outline="#ffffff", width=10)
    font = None
    for name in ("seguisym.ttf", "segoeuib.ttf", "arialbd.ttf", "arial.ttf"):
        try:
            font = ImageFont.truetype(name, int(size * 0.50))
            break
        except Exception:
            continue
    if font is None:
        font = ImageFont.load_default()
    text = "♪"
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.text(((size - tw) / 2 - bbox[0], (size - th) / 2 - bbox[1]), text, fill="#ffffff", font=font)
    img.save(path, format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


def build_state_icon(playing: bool = True) -> QIcon:
    """Icono para la bandeja: rojo cuando suena, gris cuando está en pausa."""
    color = "#ff3b30" if playing else "#6f6f6f"
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128):
        pix = QPixmap(size, size)
        pix.fill(QColor(0, 0, 0, 0))
        painter = QPainter(pix)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setBrush(QColor(color))
        painter.setPen(QColor(255, 255, 255, 220))
        painter.drawEllipse(QRectF(2, 2, size - 4, size - 4))
        if size > 24:
            font = QFont("Segoe UI Symbol", int(size * 0.50))
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QColor("#ffffff"))
            painter.drawText(pix.rect(), Qt.AlignCenter, "♫")
        painter.end()
        icon.addPixmap(pix)
    return icon
