"""Vibrant bright theme (default) and dark theme, plus the global Qt style sheet."""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor
from PySide6.QtGui import QPen as _QPen


def QPen(*args, cap=None, join=None, style=None):  # noqa: N802 - keyword-friendly QPen for all PySide6 builds
    pen = _QPen(*args)
    if cap is not None:
        pen.setCapStyle(cap)
    if join is not None:
        pen.setJoinStyle(join)
    if style is not None:
        pen.setStyle(style)
    return pen

PALETTES = {
    "bright": dict(
        bg1="#F4F8FF", bg2="#E4ECFF", surface="#FFFFFF", surface_a=205, border="#CFDBFF", text="#0B1B3F", muted="#5B6C96",
        primary="#2F6BFF", cyan="#00C8FF", violet="#7B3FF2", purple="#9B5CFF", magenta="#FF2FA3", turquoise="#12D8B0",
        navy="#0A1440", warn="#FF8A00", crit="#FF2D55", ok="#12C99B", input="#FFFFFF", hover="#EAF0FF", select="#DCE7FF",
        side1="#1F46FF", side2="#7B3FF2", side_text="#FFFFFF", track="#DCE5FF", shell1="#FFFFFF", shell2="#D8E4FF",
        blob1="#00C8FF", blob2="#FF2FA3", blob3="#7B3FF2", blob_a=70, shadow=40),
    "dark": dict(
        bg1="#070B1F", bg2="#0E1538", surface="#121C47", surface_a=190, border="#26357A", text="#EAF0FF", muted="#93A3D6",
        primary="#4D86FF", cyan="#19D5FF", violet="#8B5CFF", purple="#A97BFF", magenta="#FF4DB8", turquoise="#27E6C0",
        navy="#050A24", warn="#FFA02E", crit="#FF4B6E", ok="#27E6C0", input="#0C1438", hover="#1A2766", select="#243580",
        side1="#0B1245", side2="#2A1670", side_text="#EAF0FF", track="#1E2A6B", shell1="#E8EEFF", shell2="#9DB2F0",
        blob1="#19D5FF", blob2="#FF4DB8", blob3="#8B5CFF", blob_a=55, shadow=90),
}
FONT = "'Inter','Segoe UI','Ubuntu','Noto Sans','DejaVu Sans',sans-serif"


class ThemeManager(QObject):
    changed = Signal(str)

    def __init__(self):
        super().__init__()
        self.name = "bright"

    @property
    def p(self) -> dict:
        return PALETTES[self.name]

    def c(self, key: str, alpha: int | None = None) -> QColor:
        col = QColor(self.p[key])
        if alpha is not None:
            col.setAlpha(alpha)
        return col

    def level_color(self, level: str) -> QColor:
        return self.c({"critical": "crit", "warning": "warn", "success": "ok", "reminder": "magenta"}.get(level, "primary"))

    def set(self, name: str, app=None) -> None:
        if name not in PALETTES:
            name = "bright"
        self.name = name
        if app is not None:
            app.setStyleSheet(self.qss())
        self.changed.emit(name)

    def qss(self) -> str:
        p = self.p
        return f"""
* {{ font-family: {FONT}; font-size: 13px; }}
QWidget {{ color: {p['text']}; }}
QMainWindow, QDialog {{ background: {p['bg1']}; }}
QLabel {{ background: transparent; }}
QLabel[role="title"] {{ font-size: 22px; font-weight: 800; }}
QLabel[role="h2"] {{ font-size: 15px; font-weight: 700; }}
QLabel[role="muted"] {{ color: {p['muted']}; }}
QLabel[role="big"] {{ font-size: 30px; font-weight: 800; }}
QFrame#row {{ border-radius: 12px; background: transparent; }}
QFrame#row:hover {{ background: {p['hover']}; }}
QFrame#bubble_user {{ border-radius: 18px; background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {p['primary']}, stop:1 {p['violet']}); }}
QFrame#bubble_bot {{ border-radius: 18px; background: {p['surface']}; border: 1.5px solid {p['border']}; }}
QToolTip {{ background: {p['navy']}; color: white; border: 1px solid {p['cyan']}; border-radius: 8px; padding: 6px 8px; }}
QLineEdit, QPlainTextEdit, QTextEdit, QTextBrowser, QSpinBox, QDoubleSpinBox, QComboBox, QDateTimeEdit, QTimeEdit {{
  background: {p['input']}; border: 1.5px solid {p['border']}; border-radius: 11px; padding: 7px 10px;
  selection-background-color: {p['primary']}; selection-color: white; }}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QComboBox:focus, QDateTimeEdit:focus {{ border: 1.5px solid {p['primary']}; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox QAbstractItemView {{ background: {p['input']}; border: 1px solid {p['border']}; selection-background-color: {p['primary']}; selection-color: white; outline: none; }}
QPushButton {{ background: {p['surface']}; border: 1.5px solid {p['border']}; border-radius: 12px; padding: 8px 16px; font-weight: 600; }}
QPushButton:hover {{ background: {p['hover']}; border-color: {p['primary']}; }}
QPushButton:pressed {{ background: {p['select']}; }}
QPushButton:disabled {{ color: {p['muted']}; background: {p['track']}; }}
QPushButton[variant="primary"] {{ color: white; border: none; background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {p['primary']}, stop:1 {p['violet']}); }}
QPushButton[variant="primary"]:hover {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {p['cyan']}, stop:1 {p['primary']}); }}
QPushButton[variant="magic"] {{ color: white; border: none; background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {p['magenta']}, stop:1 {p['violet']}); }}
QPushButton[variant="magic"]:hover {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {p['violet']}, stop:1 {p['magenta']}); }}
QPushButton[variant="success"] {{ color: white; border: none; background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {p['turquoise']}, stop:1 {p['primary']}); }}
QPushButton[variant="danger"] {{ color: white; border: none; background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {p['crit']}, stop:1 {p['warn']}); }}
QPushButton[variant="ghost"] {{ background: transparent; border: 1.5px solid transparent; }}
QPushButton[variant="ghost"]:hover {{ background: {p['hover']}; }}
QPushButton[variant="chip"] {{ background: {p['surface']}; border: 1.5px solid {p['border']}; border-radius: 15px; padding: 5px 13px; font-weight: 600; color: {p['primary']}; }}
QPushButton[variant="chip"]:hover {{ background: {p['primary']}; color: white; }}
QPushButton#nav {{ background: transparent; border: none; color: {p['side_text']}; text-align: left; padding: 11px 14px; border-radius: 14px; font-weight: 600; }}
QPushButton#nav:hover {{ background: rgba(255,255,255,45); }}
QPushButton#nav:checked {{ background: rgba(255,255,255,80); }}
QFrame#sidebar {{ background: qlineargradient(x1:0,y1:0,x2:0.6,y2:1, stop:0 {p['side1']}, stop:1 {p['side2']}); border: none; }}
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ background: transparent; padding: 8px 16px; margin-right: 4px; border-radius: 10px; font-weight: 600; color: {p['muted']}; }}
QTabBar::tab:selected {{ background: {p['primary']}; color: white; }}
QTabBar::tab:hover:!selected {{ background: {p['hover']}; }}
QTableWidget, QListWidget, QTreeWidget, QTableView {{ background: transparent; alternate-background-color: {p['hover']}; border: 1px solid {p['border']}; border-radius: 12px; gridline-color: transparent; outline: none; }}
QTableWidget::item, QListWidget::item {{ padding: 6px; border-radius: 6px; }}
QTableWidget::item:selected, QListWidget::item:selected {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {p['primary']}, stop:1 {p['violet']}); color: white; }}
QHeaderView::section {{ background: {p['hover']}; border: none; padding: 7px; font-weight: 700; color: {p['muted']}; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QTableWidget::indicator, QListWidget::indicator {{ width: 18px; height: 18px; border-radius: 6px; border: 2px solid {p['border']}; background: {p['input']}; }}
QTableWidget::indicator:checked, QListWidget::indicator:checked {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {p['turquoise']}, stop:1 {p['primary']}); border-color: {p['primary']}; }}
QScrollBar:vertical {{ width: 10px; background: transparent; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {p['border']}; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {p['primary']}; }}
QScrollBar:horizontal {{ height: 10px; background: transparent; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {p['border']}; border-radius: 4px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QMenu {{ background: {p['surface']}; border: 1px solid {p['border']}; border-radius: 10px; padding: 6px; }}
QMenu::item {{ padding: 7px 22px; border-radius: 6px; }}
QMenu::item:selected {{ background: {p['primary']}; color: white; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 18px; height: 18px; border-radius: 6px; border: 2px solid {p['border']}; background: {p['input']}; }}
QCheckBox::indicator:checked {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {p['primary']}, stop:1 {p['violet']}); border-color: {p['primary']}; }}
QSlider::groove:horizontal {{ height: 6px; background: {p['track']}; border-radius: 3px; }}
QSlider::handle:horizontal {{ background: {p['primary']}; width: 18px; margin: -6px 0; border-radius: 9px; }}
QSlider::sub-page:horizontal {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {p['cyan']}, stop:1 {p['primary']}); border-radius: 3px; }}
QProgressBar {{ background: {p['track']}; border: none; border-radius: 6px; height: 12px; text-align: center; color: transparent; }}
QProgressBar::chunk {{ border-radius: 6px; background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {p['cyan']}, stop:1 {p['violet']}); }}
QSplitter::handle {{ background: transparent; }}
QStatusBar {{ background: transparent; color: {p['muted']}; }}
QGroupBox {{ border: 1.5px solid {p['border']}; border-radius: 14px; margin-top: 14px; padding: 14px 10px 10px 10px; font-weight: 700; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 14px; padding: 0 6px; color: {p['primary']}; }}
"""


theme = ThemeManager()
