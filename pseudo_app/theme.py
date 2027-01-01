"""Aussehen „Dunkelkammer“: Farben, Schrift, Symbole."""
from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

from . import history

DATA = (Path(__file__).parent / "daten").resolve()

DEEP, BG, PANEL, RAISED = "#0e0f11", "#16181b", "#1f2226", "#2b3036"
LINE, EDGE, SELECT = "#33383e", "#4a5159", "#26303d"
TEXT, MUTED, FAINT = "#eef0f2", "#a9b0b9", "#767e88"
ACCENT, ACCENT_HOVER, ON_ACCENT = "#9cc4ff", "#b9d5ff", "#0d1b2e"
WARN, ERROR, GOOD = "#ffb482", "#ff9d97", "#8fd6a8"
SELECTION_BLUE = "#2f7de1"

# Zustand -> (Farbe, gefüllter Punkt?)
STATES = {history.DONE: (ACCENT, True), history.OPEN: (MUTED, False), history.CHANGED: (WARN, True),
          history.NO_COPY: (WARN, False), history.OUTDATED: (WARN, True), history.NO_SOURCE: (FAINT, False),
          history.LEAK: (ERROR, True), history.FAILED: (ERROR, False)}

_ICONS = {
    "ordner": '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    "schloss": '<rect x="5" y="11" width="14" height="9" rx="1.5"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "runter": '<path d="M6 9l6 6 6-6"/>',
    "minus": '<path d="M5 12h14"/>',
    "links": '<path d="M15 6l-6 6 6 6"/>',
    "rechts": '<path d="M9 6l6 6-6 6"/>',
    "rueckgaengig": '<path d="M9 14L4 9l5-5"/><path d="M4 9h10a6 6 0 0 1 0 12h-3"/>',
    "balken": '<path d="M4 8V4h4M16 4h4v4M20 16v4h-4M8 20H4v-4"/><rect x="8" y="10" width="8" height="4" fill="{c}"/>',
    "zeiger": '<path d="M6 4l12 8-5 1.200L10.500 19z"/>',
    "leute": '<circle cx="9" cy="8" r="3.500"/><path d="M3 20c0-3.500 2.700-6 6-6s6 2.500 6 6M16 5a3.200 3.200 0 0 1 0 6M18 14.500c2 .8 3 2.800 3 5.500"/>',
    "sichern": '<path d="M12 4v11M7.500 11l4.500 4.500L16.500 11M4 20h16"/>',
    "schliessen": '<path d="M6 6l12 12M18 6L6 18"/>',
}


@lru_cache(maxsize=200)
def icon(name: str, color: str = TEXT, size: int = 18) -> QIcon:
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
           f'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">'
           f'{_ICONS[name].replace("{c}", color)}</svg>')
    renderer, result = QSvgRenderer(QByteArray(svg.encode())), QIcon()
    for scale in (1, 2, 3):
        pixmap = QPixmap(size * scale, size * scale)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        renderer.render(painter)
        painter.end()
        pixmap.setDevicePixelRatio(scale)
        result.addPixmap(pixmap)
    return result


@lru_cache(maxsize=20)
def logo_pixmap(size: int, margin: float = 0) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    edge = size * margin
    QSvgRenderer(str(DATA / "symbole" / "logo.svg")).render(painter, QRectF(edge, edge, size - 2 * edge, size - 2 * edge))
    painter.end()
    return pixmap


def logo() -> QIcon:
    """Programmsymbol für Fenster, Taskleiste und Dock. Im Dock haben Symbole ringsum etwas Luft."""
    result = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64, 128, 256, 512):
        result.addPixmap(logo_pixmap(size, 0.09 if sys.platform == "darwin" else 0))
    return result


def verdict_style(level: str) -> str:
    """Ampel: farbiger Rand und Titel. Die Bedeutung steht immer auch im Text."""
    color = {"good": GOOD, "look": WARN, "stop": ERROR}[level]
    return f"QFrame#verdict_{level} {{ background: {PANEL}; border: 1px solid {color}; border-radius: 8px; }} QLabel#subtitle {{ color: {color}; }}"


def dot(state: str) -> QIcon:
    color, filled = STATES[state]
    pixmap = QPixmap(48, 48)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = painter.pen()
    pen.setColor(QColor(color))
    pen.setWidthF(5)
    painter.setPen(pen)
    painter.setBrush(QColor(color) if filled else Qt.BrushStyle.NoBrush)
    painter.drawEllipse(QRectF(10, 10, 28, 28))
    painter.end()
    result = QIcon(pixmap)
    result.addPixmap(pixmap, QIcon.Mode.Selected)       # sonst färbt Qt den Punkt in markierten Zeilen um
    return result


def mono(size: int = 13) -> QFont:
    font = QFont("IBM Plex Mono")
    font.setPixelSize(size)
    return font


_CHECK, _DOWN = ((DATA / "symbole" / f"{n}.svg").as_posix() for n in ("haken", "runter"))

STYLE = f"""
* {{ font-family: "IBM Plex Sans", "Segoe UI", sans-serif; font-size: 14px; color: {TEXT}; }}
QMainWindow, QDialog, QMessageBox, QProgressDialog, #page {{ background: {BG}; }}
QLabel {{ background: transparent; }}
QToolTip {{ background: {RAISED}; color: {TEXT}; border: 1px solid {EDGE}; padding: 5px; }}

#sidebar {{ background: {BG}; border-right: 1px solid {LINE}; }}
#brand {{ font-size: 17px; font-weight: 600; }}
#aside {{ background: {PANEL}; }}
#footer {{ border-top: 1px solid {LINE}; background: {BG}; }}
#topbar {{ border-bottom: 1px solid {LINE}; background: {BG}; }}
#toolbar {{ border-right: 1px solid {LINE}; background: {BG}; }}
#desk, #desk > QWidget {{ background: {DEEP}; }}

#title {{ font-size: 26px; font-weight: 600; }}
#subtitle {{ font-size: 17px; font-weight: 600; }}
#strong {{ font-weight: 500; }}
#info {{ color: {MUTED}; }}
#small {{ color: {MUTED}; font-size: 13px; }}
#warntext {{ color: {WARN}; }}
#warn {{ background: #33281f; border: 1px solid #6b4a31; border-radius: 6px; padding: 11px 13px; color: {WARN}; }}
#code {{ color: {ACCENT}; font-family: "IBM Plex Mono", Consolas, monospace; font-size: 13px; }}

QPushButton {{ min-height: 24px; padding: 9px 16px; border: 1px solid {EDGE}; border-radius: 6px;
    background: {PANEL}; font-weight: 500; }}
QPushButton:hover {{ background: {RAISED}; }}
QPushButton:focus {{ border-color: {ACCENT}; }}
QPushButton:disabled {{ color: {FAINT}; border-color: {LINE}; background: transparent; }}
QPushButton::menu-indicator {{ width: 0; }}
QPushButton#primary {{ background: {ACCENT}; border-color: {ACCENT}; color: {ON_ACCENT}; font-weight: 600; }}
QPushButton#primary:hover {{ background: {ACCENT_HOVER}; }}
QPushButton#primary:focus {{ border-color: {TEXT}; }}
QPushButton#primary:disabled {{ background: #3b4654; border-color: #3b4654; color: #9aa3ae; }}
QPushButton#quiet {{ border: 1px solid transparent; background: transparent; color: {ACCENT}; padding: 9px 8px; }}
QPushButton#quiet:hover {{ color: {ACCENT_HOVER}; }}
QPushButton#quiet:focus {{ border-color: {ACCENT}; }}
QPushButton#quiet:disabled {{ color: {FAINT}; }}
QPushButton#project {{ border: 1px solid transparent; background: transparent; text-align: left; padding: 9px 12px; }}
QPushButton#project:hover {{ background: {PANEL}; }}
QPushButton#project:checked {{ background: {RAISED}; }}
QPushButton#project:focus {{ border-color: {ACCENT}; }}
QPushButton#folder {{ background: {PANEL}; border: 1px solid {LINE}; padding: 0; min-height: 56px; }}
QPushButton#folder:hover {{ background: {RAISED}; }}
QPushButton#folder:focus {{ border-color: {ACCENT}; }}
QToolButton {{ border: 1px solid transparent; border-radius: 6px; background: transparent; font-size: 13px;
    font-weight: 500; padding: 8px 2px; }}
QToolButton:hover {{ background: {PANEL}; }}
QToolButton:focus {{ border-color: {ACCENT}; }}
QToolButton:checked {{ background: {ACCENT}; color: {ON_ACCENT}; }}
QToolButton:disabled {{ color: {FAINT}; }}

QLineEdit, QComboBox {{ min-height: 24px; padding: 8px 11px; border: 1px solid {EDGE}; border-radius: 6px;
    background: {PANEL}; selection-background-color: {SELECTION_BLUE}; }}
QLineEdit:focus, QComboBox:focus {{ border-color: {ACCENT}; }}
QComboBox::drop-down {{ border: 0; width: 30px; }}
QComboBox::down-arrow {{ image: url("{_DOWN}"); width: 16px; height: 16px; }}
QLineEdit#compact, QComboBox#compact {{ min-height: 20px; padding: 7px 11px; }}
QComboBox#cell {{ min-height: 20px; padding: 4px 10px; background: {BG}; }}
QComboBox QAbstractItemView, QMenu {{ background: {RAISED}; border: 1px solid {EDGE}; outline: 0; padding: 4px;
    selection-background-color: {SELECT}; }}
QMenu::item {{ padding: 9px 22px 9px 14px; border-radius: 4px; }}
QMenu::separator {{ height: 1px; background: {EDGE}; margin: 4px 8px; }}
QMenu::item:disabled {{ color: {FAINT}; }}
QMenu::item:selected {{ background: #3a424b; }}

QCheckBox {{ spacing: 11px; padding: 6px 0; font-weight: 500; }}
QCheckBox::indicator {{ width: 18px; height: 18px; border: 1.5px solid {MUTED}; border-radius: 4px; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url("{_CHECK}"); }}
QCheckBox:focus {{ color: {ACCENT}; }}
QRadioButton {{ padding: 12px 14px; border: 1px solid {LINE}; border-radius: 6px; spacing: 12px; background: {PANEL}; }}
QRadioButton:hover {{ border-color: {EDGE}; }}
QRadioButton:checked, QRadioButton:focus {{ border-color: {ACCENT}; }}
QRadioButton:checked {{ background: {SELECT}; }}
QRadioButton::indicator {{ width: 14px; height: 14px; border: 2px solid {MUTED}; border-radius: 9px; }}
QRadioButton::indicator:checked {{ border: 5px solid {ACCENT}; width: 8px; height: 8px; background: {ON_ACCENT}; }}

QTableWidget, QTreeWidget, QListWidget {{ background: {BG}; border: 0; outline: 0; }}
QTableWidget::item {{ border-bottom: 1px solid {LINE}; padding: 0 8px; }}
QTableWidget::item:selected, QTreeWidget::item:selected {{ background: {SELECT}; color: {TEXT}; }}
QTreeWidget::item {{ border-bottom: 1px solid {LINE}; min-height: 42px; padding: 0 6px; }}
QTreeWidget::branch {{ background: {BG}; }}
#aside QListWidget {{ background: {PANEL}; }}
QListWidget::item {{ border-bottom: 1px solid {LINE}; }}
QListWidget::item:selected {{ background: {SELECT}; }}
QListWidget#plain::item {{ padding: 10px 6px; }}
QHeaderView {{ background: {BG}; }}
QHeaderView::section {{ background: {BG}; color: {MUTED}; border: 0; border-top: 1px solid {LINE};
    border-bottom: 1px solid {LINE}; padding: 9px 8px; font-size: 13px; font-weight: 400; }}
QAbstractItemView::indicator {{ width: 16px; height: 16px; border: 1.5px solid {MUTED}; border-radius: 4px; }}
QAbstractItemView::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url("{_CHECK}"); }}
QAbstractItemView::indicator:disabled {{ border-color: {EDGE}; background: transparent; }}
QAbstractItemView::indicator:checked:disabled {{ background: {EDGE}; }}

#drop {{ border: 1px dashed #59616a; border-radius: 8px; background: transparent; }}
#drop[active="true"] {{ border-color: {ACCENT}; background: {SELECT}; }}
QScrollArea {{ border: 0; background: transparent; }}
#clear {{ background: transparent; }}
QScrollBar {{ background: transparent; border: 0; }}
QScrollBar:vertical {{ width: 12px; }}
QScrollBar:horizontal {{ height: 12px; }}
QScrollBar::handle {{ background: #454c54; border-radius: 4px; margin: 2px; min-height: 30px; min-width: 30px; }}
QScrollBar::handle:hover {{ background: #5b636c; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent;
    width: 0; height: 0; }}
QProgressBar {{ border: 0; border-radius: 3px; background: {LINE}; max-height: 6px; min-height: 6px; color: transparent; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}
"""


def apply(app: QApplication) -> None:
    for path in sorted((DATA / "schriften").glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(path))
    app.setStyle("Fusion")
    app.styleHints().setColorScheme(Qt.ColorScheme.Dark)        # dunkle Titelleiste unter Windows 11
    palette = QPalette()
    role = QPalette.ColorRole
    for which, color in ((role.Window, BG), (role.Base, PANEL), (role.AlternateBase, BG), (role.Text, TEXT),
                         (role.WindowText, TEXT), (role.Button, PANEL), (role.ButtonText, TEXT),
                         (role.ToolTipBase, RAISED), (role.ToolTipText, TEXT), (role.PlaceholderText, FAINT),
                         (role.Highlight, SELECT), (role.HighlightedText, TEXT), (role.Link, ACCENT)):
        palette.setColor(which, QColor(color))
    app.setPalette(palette)
    app.setStyleSheet(STYLE)
