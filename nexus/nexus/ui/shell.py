"""Desktop shell pieces: animated toast notifications, tray icon, floating assistant window."""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QLinearGradient, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QMenu, QSystemTrayIcon, QVBoxLayout, QWidget)

from . import icons
from .dialogs import TextDialog
from .pages.chat import ChatView
from .robot import RobotWidget
from .theme import QPen, theme
from .widgets import button, label

MOOD = {"critical": "critical", "warning": "warning", "reminder": "reminder", "success": "success", "info": "idle"}
HOLD = {"critical": 25, "warning": 12, "reminder": 10, "success": 4, "info": 3}


class Toast(QWidget):
    action = Signal(int, str, int)
    closed = Signal(object)

    def __init__(self, n: dict, seconds: int, fps: int = 24):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.n = n
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedWidth(480)
        lv = n["level"]
        self.robot = RobotWidget(compact=True, fps=fps); self.robot.setFixedSize(112, 120)
        self.robot.flash(MOOD.get(lv, "idle"), 3600)
        lay = QHBoxLayout(self); lay.setContentsMargins(16, 14, 16, 14); lay.setSpacing(10)
        lay.addWidget(self.robot, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout(); col.setSpacing(5)
        t = label(n["title"], "h2", True); col.addWidget(t)
        body = n["body"] or ""
        self.full = body
        short = body if len(body) < 210 and body.count("\n") < 3 else body.split("\n")[0][:190] + "…"
        b = label(short, "muted", True); b.setMaximumHeight(78); col.addWidget(b)
        row = QHBoxLayout(); row.setSpacing(6)
        ack = button("Got it", "check", "success"); ack.setStyleSheet("padding:6px 12px;"); ack.clicked.connect(lambda: self._act("ack"))
        pp = button("Later", "clock", None); pp.setStyleSheet("padding:6px 12px;"); m = QMenu(pp)
        for mins in (5, 10, 30, 60):
            m.addAction(f"Postpone {mins} min", lambda mm=mins: self._act("postpone", mm))
        pp.setMenu(m)
        dm = button("", "x", "ghost", "Dismiss"); dm.clicked.connect(lambda: self._act("dismiss"))
        row.addWidget(ack); row.addWidget(pp)
        if len(body) >= 210 or body.count("\n") >= 3:
            more = button("Details", variant="ghost"); more.setStyleSheet("padding:6px 8px;"); more.clicked.connect(self._details); row.addWidget(more)
        row.addStretch(1); row.addWidget(dm); col.addLayout(row)
        lay.addLayout(col, 1)
        self.hold = QTimer(self); self.hold.setSingleShot(True)
        self.hold.timeout.connect(lambda: self.close_anim())
        if lv != "critical":
            self.hold.start(seconds * 1000)
        self.adjustSize()
        self.anim = None

    def _details(self):
        TextDialog(self.n["title"], self.full.replace("\n•", "\n- •"), parent=None).exec()

    def _act(self, a, mins=0):
        self.action.emit(self.n["id"], a, mins)
        self.close_anim()

    def enterEvent(self, e):
        self.hold.stop(); super().enterEvent(e)

    def leaveEvent(self, e):
        if self.n["level"] != "critical":
            self.hold.start(4000)
        super().leaveEvent(e)

    def slide_in(self, target: QPoint):
        self.move(target.x() + 70, target.y()); self.setWindowOpacity(0.0); self.show()
        a = QPropertyAnimation(self, b"pos", self); a.setDuration(380); a.setStartValue(QPoint(target.x() + 70, target.y())); a.setEndValue(target)
        a.setEasingCurve(QEasingCurve.Type.OutBack); a.start()
        o = QPropertyAnimation(self, b"windowOpacity", self); o.setDuration(300); o.setStartValue(0.0); o.setEndValue(1.0); o.start()
        self._anims = (a, o)

    def move_to(self, target: QPoint):
        a = QPropertyAnimation(self, b"pos", self); a.setDuration(260); a.setEndValue(target); a.setEasingCurve(QEasingCurve.Type.OutCubic); a.start()
        self._mv = a

    def close_anim(self):
        o = QPropertyAnimation(self, b"windowOpacity", self); o.setDuration(220); o.setStartValue(self.windowOpacity()); o.setEndValue(0.0)
        o.finished.connect(self._done); o.start(); self._cl = o

    def _done(self):
        self.robot.timer.stop(); self.hide(); self.closed.emit(self); self.deleteLater()

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(6, 6, -6, -8)
        accent = theme.level_color(self.n["level"])
        for i in range(8, 0, -2):
            c = QColor(accent); c.setAlpha(14)
            q = QPainterPath(); q.addRoundedRect(r.adjusted(-i, -i, i, i + 2), 24 + i, 24 + i); p.fillPath(q, c)
        path = QPainterPath(); path.addRoundedRect(r, 24, 24)
        fill = QColor(theme.p["surface"]); fill.setAlpha(245); p.fillPath(path, fill)
        g = QLinearGradient(r.topLeft(), r.topRight()); g.setColorAt(0, accent); g.setColorAt(1, theme.c("violet"))
        p.setPen(QPen(g, 2.5)); p.drawPath(path)
        p.save(); p.setClipPath(path); p.fillRect(QRectF(r.left(), r.top(), 6, r.height()), accent); p.restore()


class ToastManager:
    MAX = 3

    def __init__(self, ctx):
        self.ctx, self.active, self.queue = ctx, [], []

    def show(self, n: dict, on_robot=None):
        if len(self.active) >= self.MAX:
            if n["level"] == "critical":
                self.active[0].close_anim()
            else:
                self.queue.append(n); return
        t = Toast(n, int(self.ctx.cfg.get("notifications.toast_seconds", 14)), min(24, int(self.ctx.cfg.get("ui.fps", 30))))
        t.action.connect(lambda nid, a, m: self.ctx.notifier.act(nid, a, m or None))
        t.closed.connect(self._closed)
        self.active.append(t)
        t.slide_in(self._slot(len(self.active) - 1, t))
        if on_robot:
            on_robot(n)

    def _slot(self, idx, t) -> QPoint:
        g = QGuiApplication.primaryScreen().availableGeometry()
        y = g.bottom() - 12
        for w in self.active[:idx + 1]:
            y -= w.sizeHint().height() + 8
        return QPoint(g.right() - t.width() - 16, y)

    def _closed(self, t):
        if t in self.active:
            self.active.remove(t)
        for i, w in enumerate(self.active):
            w.move_to(self._slot(i, w))
        if self.queue and len(self.active) < self.MAX:
            self.show(self.queue.pop(0))


def tray_pixmap(color="#2F6BFF", badge=False) -> QPixmap:
    pm = QPixmap(64, 64); pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm); p.setRenderHint(QPainter.RenderHint.Antialiasing)
    g = QLinearGradient(0, 0, 64, 64); g.setColorAt(0, QColor(color)); g.setColorAt(1, QColor("#7B3FF2"))
    p.setBrush(g); p.setPen(Qt.PenStyle.NoPen); p.drawRoundedRect(QRectF(4, 8, 56, 50), 16, 16)
    p.setBrush(QColor("#0A1440")); p.drawRoundedRect(QRectF(10, 17, 44, 26), 10, 10)
    p.setBrush(QColor("#19D5FF")); p.drawRoundedRect(QRectF(17, 24, 8, 12), 4, 4); p.drawRoundedRect(QRectF(39, 24, 8, 12), 4, 4)
    p.setPen(QPen(QColor("white"), 3, cap=Qt.PenCapStyle.RoundCap)); p.drawLine(32, 8, 32, 2)
    if badge:
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor("#FF2D55")); p.drawEllipse(40, 36, 22, 22)
    p.end()
    return pm


class Tray:
    def __init__(self, win):
        self.win = win
        self.available = QSystemTrayIcon.isSystemTrayAvailable()
        self.icon = QSystemTrayIcon(QIcon(tray_pixmap()), win)
        self.icon.setToolTip("NEXUS — local AI assistant")
        m = QMenu()
        m.addAction("Open dashboard", win.show_main)
        m.addAction("Floating assistant  (Ctrl+Space)", win.toggle_floating)
        m.addAction("Morning briefing", lambda: (win.show_main(), win.go("reports", {"report": 0})))
        self.focus_act = m.addAction("Toggle focus mode", win.toggle_focus)
        self.mute_act = m.addAction("Mute / unmute voice", win.toggle_mute)
        m.addSeparator()
        m.addAction("Quit NEXUS", win.quit_app)
        self.menu = m; self.icon.setContextMenu(m)
        self.icon.activated.connect(lambda r: win.show_main() if r in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick) else None)
        if self.available:
            self.icon.show()

    def update(self, unread: int, critical: bool):
        self.icon.setIcon(QIcon(tray_pixmap("#FF2D55" if critical else "#2F6BFF", unread > 0)))
        self.icon.setToolTip(f"NEXUS — {unread} unread notification(s)" if unread else "NEXUS — local AI assistant")


class FloatingAssistant(QWidget):
    def __init__(self, ctx, chat, win):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(420, 580)
        self.drag = None
        lay = QVBoxLayout(self); lay.setContentsMargins(18, 14, 18, 16); lay.setSpacing(8)
        top = QHBoxLayout()
        self.robot = RobotWidget(compact=True, fps=min(24, ctx.cfg.get("ui.fps", 30))); self.robot.setFixedSize(110, 116)
        self.robot.clicked.connect(self.chatview_focus)
        top.addWidget(self.robot)
        v = QVBoxLayout(); v.addWidget(label("NEXUS", "title")); self.sub = label("Floating assistant · Ctrl+Space", "muted"); v.addWidget(self.sub); top.addLayout(v, 1)
        col = QVBoxLayout()
        ex = button("", "dashboard", "ghost", "Open full dashboard"); ex.clicked.connect(lambda: (self.hide(), win.show_main()))
        cl = button("", "x", "ghost", "Hide"); cl.clicked.connect(self.hide)
        col.addWidget(ex); col.addWidget(cl); top.addLayout(col)
        lay.addLayout(top)
        self.view = ChatView(ctx, chat, compact=True)
        self.view.navigate.connect(win.go)
        lay.addWidget(self.view, 1)

    def chatview_focus(self):
        self.view.input.setFocus()

    def toggle(self):
        if self.isVisible():
            self.hide(); return
        g = QGuiApplication.primaryScreen().availableGeometry()
        if self.drag is None and not getattr(self, "_placed", False):
            self.move(g.right() - self.width() - 24, g.bottom() - self.height() - 24); self._placed = True
        self.show(); self.raise_(); self.activateWindow(); self.view.input.setFocus()

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(8, 8, -8, -10)
        for i in range(10, 0, -2):
            c = QColor(theme.p["violet"]); c.setAlpha(12)
            q = QPainterPath(); q.addRoundedRect(r.adjusted(-i, -i, i, i + 3), 28 + i, 28 + i); p.fillPath(q, c)
        path = QPainterPath(); path.addRoundedRect(r, 28, 28)
        f = QColor(theme.p["bg1"]); f.setAlpha(248); p.fillPath(path, f)
        g = QLinearGradient(r.topLeft(), r.bottomRight()); g.setColorAt(0, theme.c("cyan")); g.setColorAt(.5, theme.c("violet")); g.setColorAt(1, theme.c("magenta"))
        p.setPen(QPen(g, 2.5)); p.drawPath(path)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and e.position().y() < 130:
            self.drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self.drag is not None and e.buttons() & Qt.MouseButton.LeftButton:
            self.move(e.globalPosition().toPoint() - self.drag)

    def mouseReleaseEvent(self, e):
        self.drag = None

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.hide()
        else:
            super().keyPressEvent(e)
