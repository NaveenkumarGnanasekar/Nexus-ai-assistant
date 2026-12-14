"""Custom-painted widgets: cards, ring gauges, live charts, switches... (no costly graphics effects)."""
from __future__ import annotations

import math

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QVariantAnimation, Signal, QSize
from PySide6.QtGui import (QBrush, QColor, QConicalGradient, QFont, QLinearGradient, QPainter, QPainterPath,
                           QRadialGradient)
from PySide6.QtWidgets import (QAbstractButton, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout,
                               QWidget)

from . import icons
from .theme import QPen, theme


def fmt_bytes(n: float) -> str:
    for u in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or u == "TB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024
    return f"{n:.1f} TB"


def fmt_dur(sec: float) -> str:
    sec = int(sec)
    d, h, m = sec // 86400, sec % 86400 // 3600, sec % 3600 // 60
    return (f"{d}d " if d else "") + f"{h}h {m:02d}m"


def clear_layout(lay):
    while lay.count():
        it = lay.takeAt(0)
        w = it.widget()
        if w:
            w.deleteLater()
        elif it.layout():
            clear_layout(it.layout())


def button(text="", icon_name=None, variant=None, tip=None, size=18) -> QPushButton:
    b = QPushButton(text)
    if variant:
        b.setProperty("variant", variant)
    if icon_name:
        white = variant in ("primary", "magic", "success", "danger")
        col = "#FFFFFF" if white else theme.p["primary"]
        b.setIcon(icons.icon(icon_name, col, size))
        b.setIconSize(QSize(size, size))
    if tip:
        b.setToolTip(tip)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def label(text="", role=None, wrap=False) -> QLabel:
    l = QLabel(text)
    if role:
        l.setProperty("role", role)
    l.setWordWrap(wrap)
    return l


def level_for(value: float, warn: float, crit: float, low=False) -> str:
    if low:
        return "crit" if value <= crit else "warn" if value <= warn else "ok"
    return "crit" if value >= crit else "warn" if value >= warn else "ok"


class Card(QFrame):
    """Glass card with a colourful accent strip. Emits `clicked` if clickable."""
    clicked = Signal()

    def __init__(self, title="", icon_name=None, accent=("primary", "violet"), clickable=False, parent=None):
        super().__init__(parent)
        self.accent, self.clickable, self._hover = accent, clickable, 0.0
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 14)
        lay.setSpacing(8)
        self.header = QHBoxLayout()
        self.icon_lbl = QLabel()
        self.icon_name = icon_name
        self.title_lbl = label(title, "h2")
        if icon_name:
            self.header.addWidget(self.icon_lbl)
        self.header.addWidget(self.title_lbl)
        self.header.addStretch(1)
        lay.addLayout(self.header)
        self.body = QVBoxLayout()
        self.body.setSpacing(8)
        lay.addLayout(self.body)
        if clickable:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._anim = QVariantAnimation(self, duration=180, startValue=0.0, endValue=1.0)
        self._anim.valueChanged.connect(self._set_hover)
        theme.changed.connect(self._on_theme)
        self._refresh_icon()

    def _on_theme(self, *_):
        self._refresh_icon()

    def _refresh_icon(self):
        if self.icon_name:
            self.icon_lbl.setPixmap(icons.pixmap(self.icon_name, theme.p[self.accent[0]], 22))
        self.update()

    def set_title(self, t):
        self.title_lbl.setText(t)

    def _set_hover(self, v):
        self._hover = float(v)
        self.update()

    def enterEvent(self, e):
        if self.clickable:
            self._anim.setDirection(QVariantAnimation.Direction.Forward); self._anim.start()
        super().enterEvent(e)

    def leaveEvent(self, e):
        if self.clickable:
            self._anim.setDirection(QVariantAnimation.Direction.Backward); self._anim.start()
        super().leaveEvent(e)

    def mouseReleaseEvent(self, e):
        if self.clickable and e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -4 + 0)
        path = QPainterPath()
        path.addRoundedRect(r, 20, 20)
        # soft shadow
        sh = QColor(theme.p["primary"]); sh.setAlpha(int(theme.p["shadow"] * (0.5 + 0.5 * self._hover)))
        for i, a in ((5, 0.18), (3, 0.28), (1, 0.4)):
            q = QPainterPath(); q.addRoundedRect(r.translated(0, i + 1).adjusted(-i * .4, -i * .4, i * .4, i * .4), 20 + i, 20 + i)
            c = QColor(sh); c.setAlpha(int(sh.alpha() * a)); p.fillPath(q, c)
        fill = QColor(theme.p["surface"]); fill.setAlpha(theme.p["surface_a"])
        p.fillPath(path, fill)
        grad = QLinearGradient(r.topLeft(), r.bottomRight())
        grad.setColorAt(0, QColor(255, 255, 255, 70 if theme.name == "bright" else 12)); grad.setColorAt(1, QColor(255, 255, 255, 0))
        p.fillPath(path, grad)
        bc = QColor(theme.p["border"])
        if self._hover:
            ac = QColor(theme.p[self.accent[0]])
            bc = QColor(int(bc.red() + (ac.red() - bc.red()) * self._hover), int(bc.green() + (ac.green() - bc.green()) * self._hover),
                        int(bc.blue() + (ac.blue() - bc.blue()) * self._hover))
        p.setPen(QPen(bc, 1.5))
        p.drawPath(path)
        # accent strip
        p.save(); p.setClipPath(path)
        g = QLinearGradient(r.left(), 0, r.right(), 0)
        g.setColorAt(0, theme.c(self.accent[0])); g.setColorAt(1, theme.c(self.accent[1]))
        p.fillRect(QRectF(r.left(), r.top(), r.width(), 4.5), g)
        p.restore()


class RingGauge(QWidget):
    """Animated circular gauge with value-based colour."""
    clicked = Signal()

    def __init__(self, caption="", unit="%", warn=75, crit=90, low=False, maximum=100.0, thickness=11, parent=None):
        super().__init__(parent)
        self.caption, self.unit, self.warn, self.crit, self.low = caption, unit, warn, crit, low
        self.maximum, self.thickness = maximum, thickness
        self.value, self._shown = 0.0, 0.0
        self.text, self.sub = "", ""
        self.base = ("cyan", "primary")
        self.setMinimumSize(96, 96)
        self._anim = QVariantAnimation(self, duration=450, easingCurve=QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._tick)

    def _tick(self, v):
        self._shown = float(v)
        self.update()

    def set_value(self, v: float | None, text: str | None = None, sub: str = ""):
        if v is None:
            self.value, self.text, self.sub = 0.0, text or "n/a", sub
            self._anim.stop(); self._shown = 0; self.update(); return
        self.value = max(0.0, min(float(v), self.maximum))
        self.text = text if text is not None else f"{v:.0f}{self.unit}"
        self.sub = sub
        self._anim.stop()
        self._anim.setStartValue(self._shown); self._anim.setEndValue(self.value)
        self._anim.start()

    def _colors(self):
        lv = level_for(self.value, self.warn, self.crit, self.low)
        if lv == "crit":
            return theme.c("crit"), theme.c("magenta")
        if lv == "warn":
            return theme.c("warn"), theme.c("crit")
        return theme.c(self.base[0]), theme.c(self.base[1])

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        s = min(self.width(), self.height() - (16 if self.caption else 0))
        t = self.thickness
        r = QRectF((self.width() - s) / 2 + t / 2, t / 2 + 1, s - t, s - t)
        p.setPen(QPen(theme.c("track"), t, cap=Qt.PenCapStyle.RoundCap))
        p.drawArc(r, 0, 360 * 16)
        frac = self._shown / self.maximum if self.maximum else 0
        if frac > 0.002:
            c1, c2 = self._colors()
            g = QConicalGradient(r.center(), 90)
            g.setColorAt(0, c1); g.setColorAt(1, c2)
            pen = QPen(QBrush(g), t, cap=Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawArc(r, 90 * 16, int(-frac * 360 * 16))
        p.setPen(theme.c("text"))
        f = QFont(self.font()); f.setBold(True); f.setPixelSize(max(11, int(s * (0.22 if len(self.text) < 7 else 0.17))))
        p.setFont(f)
        cy = r.center().y() - (s * 0.06 if self.sub else 0)
        p.drawText(QRectF(r.left(), cy - s * .2, r.width(), s * .4), Qt.AlignmentFlag.AlignCenter, self.text)
        if self.sub:
            f2 = QFont(self.font()); f2.setPixelSize(max(9, int(s * .1))); p.setFont(f2); p.setPen(theme.c("muted"))
            p.drawText(QRectF(r.left(), cy + s * .12, r.width(), s * .2), Qt.AlignmentFlag.AlignCenter, self.sub)
        if self.caption:
            f3 = QFont(self.font()); f3.setPixelSize(12); f3.setBold(True); p.setFont(f3); p.setPen(theme.c("muted"))
            p.drawText(QRectF(0, self.height() - 17, self.width(), 16), Qt.AlignmentFlag.AlignCenter, self.caption)


class LineChart(QWidget):
    """Live multi-series area chart."""

    def __init__(self, unit="%", y_min=0.0, y_max=100.0, auto=False, grid=True, axes=True, parent=None):
        super().__init__(parent)
        self.unit, self.y_min, self.y_max, self.auto, self.grid, self.axes = unit, y_min, y_max, auto, grid, axes
        self.series: list[tuple[str, str, list[float]]] = []
        self.setMinimumHeight(70)
        self.thresholds: list[tuple[float, str]] = []

    def set_series(self, series: list[tuple[str, str, list[float]]]):
        self.series = series
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        left = 38 if self.axes else 4
        bottom = 4
        plot = QRectF(left, 6, w - left - 8, h - 6 - bottom)
        lo, hi = self.y_min, self.y_max
        allv = [v for _, _, d in self.series for v in d]
        if self.auto and allv:
            lo, hi = min(allv), max(allv)
            pad = max(1.0, (hi - lo) * 0.2); lo, hi = max(0, lo - pad), hi + pad
        if hi <= lo:
            hi = lo + 1
        p.setFont(QFont(self.font().family(), 8))
        if self.grid:
            for i in range(5):
                y = plot.top() + plot.height() * i / 4
                p.setPen(QPen(theme.c("border", 140), 1, Qt.PenStyle.DashLine))
                p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
                if self.axes:
                    p.setPen(theme.c("muted"))
                    p.drawText(QRectF(0, y - 8, left - 4, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                               f"{hi - (hi - lo) * i / 4:.0f}")
        for val, colkey in self.thresholds:
            if lo <= val <= hi:
                y = plot.bottom() - (val - lo) / (hi - lo) * plot.height()
                pen = QPen(theme.c(colkey, 190), 1.2, Qt.PenStyle.DotLine); p.setPen(pen)
                p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
        for name, colkey, data in self.series:
            if len(data) < 2:
                continue
            n = len(data)
            pts = [QPointF(plot.left() + plot.width() * i / (n - 1), plot.bottom() - (max(lo, min(hi, v)) - lo) / (hi - lo) * plot.height())
                   for i, v in enumerate(data)]
            path = QPainterPath(pts[0])
            for a, b in zip(pts, pts[1:]):  # smooth curve
                mx = (a.x() + b.x()) / 2
                path.cubicTo(QPointF(mx, a.y()), QPointF(mx, b.y()), b)
            area = QPainterPath(path)
            area.lineTo(pts[-1].x(), plot.bottom()); area.lineTo(pts[0].x(), plot.bottom()); area.closeSubpath()
            col = theme.c(colkey)
            g = QLinearGradient(0, plot.top(), 0, plot.bottom())
            top = QColor(col); top.setAlpha(110); bot = QColor(col); bot.setAlpha(6)
            g.setColorAt(0, top); g.setColorAt(1, bot)
            p.fillPath(area, g)
            p.setPen(QPen(col, 2.2, cap=Qt.PenCapStyle.RoundCap, join=Qt.PenJoinStyle.RoundJoin))
            p.drawPath(path)
            last = pts[-1]
            p.setBrush(QColor("white")); p.setPen(QPen(col, 2.4)); p.drawEllipse(last, 4, 4)
        if not any(len(d) > 1 for _, _, d in self.series):
            p.setPen(theme.c("muted")); p.drawText(plot, Qt.AlignmentFlag.AlignCenter, "collecting data…")


class BarMeter(QWidget):
    def __init__(self, label_text="", warn=85, crit=95, parent=None):
        super().__init__(parent)
        self.label_text, self.warn, self.crit, self.value, self.right = label_text, warn, crit, 0.0, ""
        self.setFixedHeight(34)
        self._shown = 0.0
        self._anim = QVariantAnimation(self, duration=350, easingCurve=QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(lambda v: (setattr(self, "_shown", float(v)), self.update()))

    def set(self, value: float, right: str = "", label_text: str | None = None):
        if label_text is not None:
            self.label_text = label_text
        self.value, self.right = value, right
        self._anim.stop(); self._anim.setStartValue(self._shown); self._anim.setEndValue(value); self._anim.start()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = self.width()
        f = QFont(self.font()); f.setPixelSize(11); f.setBold(True); p.setFont(f)
        p.setPen(theme.c("text")); p.drawText(QRectF(0, 0, w * 0.6, 14), Qt.AlignmentFlag.AlignLeft, self.label_text)
        p.setPen(theme.c("muted")); p.drawText(QRectF(w * 0.4, 0, w * 0.6, 14), Qt.AlignmentFlag.AlignRight, self.right)
        bar = QRectF(0, 19, w, 9)
        pp = QPainterPath(); pp.addRoundedRect(bar, 4.5, 4.5)
        p.fillPath(pp, theme.c("track"))
        lv = level_for(self.value, self.warn, self.crit)
        c1, c2 = {"ok": ("turquoise", "primary"), "warn": ("warn", "magenta"), "crit": ("crit", "magenta")}[lv]
        g = QLinearGradient(bar.left(), 0, bar.right(), 0); g.setColorAt(0, theme.c(c1)); g.setColorAt(1, theme.c(c2))
        fw = max(9.0, bar.width() * self._shown / 100.0) if self._shown > 0 else 0
        if fw:
            q = QPainterPath(); q.addRoundedRect(QRectF(bar.left(), bar.top(), min(fw, bar.width()), bar.height()), 4.5, 4.5)
            p.fillPath(q, g)


class Switch(QAbstractButton):
    def __init__(self, checked=False, parent=None):
        super().__init__(parent)
        self.setCheckable(True); self.setChecked(checked)
        self.setFixedSize(46, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._pos = 1.0 if checked else 0.0
        self._anim = QVariantAnimation(self, duration=160)
        self._anim.valueChanged.connect(lambda v: (setattr(self, "_pos", float(v)), self.update()))
        self.toggled.connect(self._go)

    def _go(self, on):
        self._anim.stop(); self._anim.setStartValue(self._pos); self._anim.setEndValue(1.0 if on else 0.0); self._anim.start()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(1, 1, self.width() - 2, self.height() - 2)
        g = QLinearGradient(r.left(), 0, r.right(), 0)
        if self._pos > 0.5:
            g.setColorAt(0, theme.c("primary")); g.setColorAt(1, theme.c("violet"))
        else:
            g.setColorAt(0, theme.c("border")); g.setColorAt(1, theme.c("border"))
        path = QPainterPath(); path.addRoundedRect(r, r.height() / 2, r.height() / 2)
        p.fillPath(path, g)
        x = r.left() + 3 + (r.width() - r.height()) * self._pos
        p.setBrush(QColor("white")); p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(x, r.top() + 3, r.height() - 6, r.height() - 6))


class Pill(QLabel):
    def __init__(self, text="", color="primary", parent=None):
        super().__init__(text, parent)
        self.color = color
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.restyle()
        theme.changed.connect(self._on_theme)

    def _on_theme(self, *_):
        self.restyle()

    def set(self, text, color=None):
        self.setText(text)
        if color:
            self.color = color
        self.restyle()

    def restyle(self):
        c = theme.p.get(self.color, self.color)
        self.setStyleSheet(f"background:{c}; color:white; border-radius:11px; padding:3px 11px; font-weight:700; font-size:11px;")


class StatusDot(QWidget):
    def __init__(self, color="ok", parent=None):
        super().__init__(parent)
        self.color = color
        self.setFixedSize(12, 12)

    def set(self, color):
        self.color = color; self.update()

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = theme.c(self.color)
        g = QRadialGradient(6, 6, 6); g.setColorAt(0, c.lighter(130)); g.setColorAt(.6, c); g.setColorAt(1, QColor(c.red(), c.green(), c.blue(), 60))
        p.setBrush(g); p.setPen(Qt.PenStyle.NoPen); p.drawEllipse(0, 0, 12, 12)


class GradientBackground(QWidget):
    """Window backdrop: gradient + soft colour blobs, cached per size/theme (cheap to repaint)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cache = None
        self._key = None

    def paintEvent(self, e):
        key = (self.size().width(), self.size().height(), theme.name)
        if key != self._key:
            from PySide6.QtGui import QPixmap
            pm = QPixmap(self.size()); p = QPainter(pm); p.setRenderHint(QPainter.RenderHint.Antialiasing)
            w, h = self.width(), self.height()
            g = QLinearGradient(0, 0, w, h); g.setColorAt(0, theme.c("bg1")); g.setColorAt(1, theme.c("bg2"))
            p.fillRect(self.rect(), g)
            for (cx, cy, rad, key2) in ((0.12, 0.1, 0.45, "blob1"), (0.95, 0.2, 0.4, "blob2"), (0.55, 1.05, 0.5, "blob3")):
                rg = QRadialGradient(w * cx, h * cy, max(w, h) * rad)
                c = theme.c(key2, theme.p["blob_a"]); rg.setColorAt(0, c); rg.setColorAt(1, QColor(c.red(), c.green(), c.blue(), 0))
                p.fillRect(self.rect(), rg)
            p.end()
            self._cache, self._key = pm, key
        QPainter(self).drawPixmap(0, 0, self._cache)
