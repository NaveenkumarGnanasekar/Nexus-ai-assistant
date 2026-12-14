"""NEXUS - the animated differential-drive mobile robot (pure QPainter, ~30 fps, auto-throttled)."""
from __future__ import annotations

import math
import random
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QCursor, QFont, QLinearGradient, QPainter, QPainterPath, QRadialGradient)
from PySide6.QtWidgets import QToolTip, QWidget

from . import icons
from .theme import QPen, theme

W, H = 400.0, 440.0
ACCENT = {"idle": "cyan", "listening": "turquoise", "thinking": "violet", "speaking": "primary", "reminder": "magenta",
          "warning": "warn", "critical": "crit", "success": "ok", "sleeping": "primary"}
BUTTONS = [("mic", (46, 112), "mic", "Talk to NEXUS (voice)"), ("chat", (354, 112), "chat", "Open conversation"),
           ("vault", (32, 235), "vault", "Open the secure vault"), ("focus", (368, 235), "focus", "Toggle focus mode"),
           ("sound", (46, 358), "volume", "Mute / unmute voice replies"), ("settings", (354, 358), "settings", "Settings")]


def _mix(a: QColor, b: QColor, t: float) -> QColor:
    return QColor(int(a.red() + (b.red() - a.red()) * t), int(a.green() + (b.green() - a.green()) * t),
                  int(a.blue() + (b.blue() - a.blue()) * t), int(a.alpha() + (b.alpha() - a.alpha()) * t))


class RobotWidget(QWidget):
    clicked = Signal()
    mic_clicked = Signal()
    chat_clicked = Signal()
    vault_clicked = Signal()
    focus_clicked = Signal()
    sound_clicked = Signal()
    settings_clicked = Signal()

    def __init__(self, parent=None, compact=False, fps=30):
        super().__init__(parent)
        self.compact = compact
        self.show_buttons = not compact
        self.setMouseTracking(True)
        self.setMinimumSize(120 if compact else 260, 130 if compact else 280)
        self.state = "idle"
        self.overlay: str | None = None
        self.overlay_until = 0.0
        self._fps = fps
        self.t0 = time.monotonic()
        self.last = self.t0
        self.t = 0.0
        self.rx = self.ry = 0.0          # drive offset (design units)
        self.tx = self.ty = 0.0
        self.vx = 0.0
        self.wheel = 0.0
        self.lookx = self.looky = 0.0
        self.blink_next = self.t0 + 2.5
        self.blink_t = -1.0
        self.hover_btn: str | None = None
        self.near = False
        self.level = 0.0
        self.particles: list[dict] = []
        self.rings: list[float] = []
        self.btn_state = {"mic": False, "focus": False, "sound": True}
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        theme.changed.connect(self._on_theme)

    def _on_theme(self, *_):
        self.update()

    # control API ---------------------------------------------------------
    def set_state(self, state: str):
        if state != self.state:
            self.state = state
            if state == "listening":
                self.rings = [0.0]
            self._retime()
            self.update()

    PRIORITY = {"success": 1, "reminder": 2, "warning": 3, "critical": 4}

    def flash(self, mood: str, seconds: float = 4.0):
        """Transient animation. A lower-priority mood never replaces an active higher-priority one."""
        now = time.monotonic()
        if self.overlay and now < self.overlay_until and self.PRIORITY.get(mood, 0) < self.PRIORITY.get(self.overlay, 0):
            return
        self.overlay = mood
        self.overlay_until = time.monotonic() + seconds
        if mood == "success":
            self._confetti()
        self._retime()

    def clear_flash(self):
        self.overlay = None
        self.tx = self.ty = 0.0

    def go_to(self, dx: float | None, dy: float | None = 0.0):
        """Drive toward a direction (design-unit offset). None returns home."""
        if dx is None:
            self.tx = self.ty = 0.0
        else:
            self.tx, self.ty = max(-110.0, min(110.0, dx)), max(-18.0, min(26.0, dy or 0.0))

    def set_level(self, rms: float):
        self.level = min(1.0, rms * 14)

    def set_button(self, name: str, active: bool):
        self.btn_state[name] = active
        self.update()

    def set_fps(self, fps: int):
        self._fps = max(5, min(60, int(fps)))
        self._retime()

    @property
    def mood(self) -> str:
        if self.overlay and time.monotonic() < self.overlay_until:
            return self.overlay
        return self.state

    def _retime(self):
        if not self.isVisible():
            self.timer.stop()
            return
        fps = self._fps
        if self.mood == "sleeping":
            fps = 8
        elif self.mood == "idle" and not self.near:
            fps = min(fps, 24)
        self.timer.start(int(1000 / fps))

    def showEvent(self, e):
        self.last = time.monotonic()
        self._retime()
        super().showEvent(e)

    def hideEvent(self, e):
        self.timer.stop()
        super().hideEvent(e)

    # geometry ------------------------------------------------------------
    def _scale(self):
        s = min(self.width() / W, self.height() / H)
        return s, (self.width() - W * s) / 2, (self.height() - H * s) / 2

    def _to_design(self, pt) -> QPointF:
        s, ox, oy = self._scale()
        return QPointF((pt.x() - ox) / s, (pt.y() - oy) / s)

    def _btn_at(self, d: QPointF) -> str | None:
        if not self.show_buttons:
            return None
        for name, (x, y), _i, _t in BUTTONS:
            if (d.x() - x) ** 2 + (d.y() - y) ** 2 <= 26 ** 2:
                return name
        return None

    # input ---------------------------------------------------------------
    def mouseMoveEvent(self, e):
        d = self._to_design(e.position())
        b = self._btn_at(d)
        if b != self.hover_btn:
            self.hover_btn = b
            if b:
                tip = next(t for n, _p, _i, t in BUTTONS if n == b)
                QToolTip.showText(e.globalPosition().toPoint(), tip, self)
            self.update()
        super().mouseMoveEvent(e)

    def leaveEvent(self, e):
        self.hover_btn = None
        self.update()

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        b = self._btn_at(self._to_design(e.position()))
        if b:
            getattr(self, {"mic": "mic_clicked", "chat": "chat_clicked", "vault": "vault_clicked", "focus": "focus_clicked",
                           "sound": "sound_clicked", "settings": "settings_clicked"}[b]).emit()
        else:
            self.flash("success", 1.2) if self.state == "sleeping" else None
            self.clicked.emit()

    # animation -----------------------------------------------------------
    def _confetti(self):
        cols = [theme.c(k) for k in ("cyan", "magenta", "violet", "turquoise", "warn", "primary")]
        for _ in range(46):
            a = random.uniform(-math.pi * .95, -math.pi * .05)
            sp = random.uniform(120, 300)
            self.particles.append({"x": 200 + random.uniform(-30, 30), "y": 150, "vx": math.cos(a) * sp, "vy": math.sin(a) * sp,
                                   "c": random.choice(cols), "life": random.uniform(1.0, 1.9), "r": random.uniform(2.5, 5)})

    def _tick(self):
        now = time.monotonic()
        dt = min(0.1, now - self.last)
        self.last = now
        self.t = now - self.t0
        if self.overlay and now >= self.overlay_until:
            self.overlay = None
            self.tx = self.ty = 0.0
            self._retime()
        mood = self.mood
        # drive
        if mood == "idle" and not self.overlay and abs(self.tx) < 1:
            target = math.sin(self.t * 0.45) * 22
        else:
            target = self.tx
        k = min(1.0, dt * 2.6)
        nx = self.rx + (target - self.rx) * k
        self.vx = (nx - self.rx) / max(dt, 1e-3)
        self.rx = nx
        self.ry += (self.ty - self.ry) * k
        self.wheel += self.vx * dt / 30.0
        # eyes follow cursor
        loc = self.mapFromGlobal(QCursor.pos())
        d = self._to_design(QPointF(loc))
        vx, vy = d.x() - (200 + self.rx), d.y() - 170
        dist = math.hypot(vx, vy)
        inside = self.rect().adjusted(-60, -60, 60, 60).contains(loc)
        near = inside and dist < 190
        if near != self.near:
            self.near = near
            self._retime()
        tgt_x = tgt_y = 0.0
        if mood in ("idle", "success", "reminder", "speaking") and inside:
            tgt_x, tgt_y = max(-1, min(1, vx / 160)) * 6, max(-1, min(1, vy / 160)) * 4
        elif mood == "thinking":
            tgt_x, tgt_y = 7 * math.sin(self.t * 1.3), -5
        self.lookx += (tgt_x - self.lookx) * min(1, dt * 8)
        self.looky += (tgt_y - self.looky) * min(1, dt * 8)
        # blink
        if self.blink_t < 0 and now > self.blink_next and mood not in ("sleeping", "success"):
            self.blink_t = 0.0
        if self.blink_t >= 0:
            self.blink_t += dt
            if self.blink_t > 0.18:
                self.blink_t = -1.0
                self.blink_next = now + random.uniform(2.2, 5.5)
        # fx
        self.rings = [r + dt * 0.9 for r in self.rings if r < 1.0]
        if mood == "listening" and (not self.rings or self.rings[-1] > 0.4):
            self.rings.append(0.0)
        for pt in self.particles:
            pt["life"] -= dt; pt["vy"] += 520 * dt; pt["x"] += pt["vx"] * dt; pt["y"] += pt["vy"] * dt
        self.particles = [p for p in self.particles if p["life"] > 0]
        if mood != "speaking":
            self.level *= 0.9
        self.update()

    # painting ------------------------------------------------------------
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        s, ox, oy = self._scale()
        p.translate(ox, oy)
        p.scale(s, s)
        mood = self.mood
        accent = theme.c(ACCENT.get(mood, "cyan"))
        sleepy = mood == "sleeping"
        self._aura(p, accent, mood)
        if self.show_buttons:
            self._buttons(p)
        jump = -abs(math.sin(self.t * 6.5)) * 30 if mood == "success" else 0.0
        bob = math.sin(self.t * (0.9 if sleepy else 1.7)) * (1.5 if sleepy else 3.0)
        shake = math.sin(self.t * 70) * 2.2 if mood == "critical" else 0.0
        # ground shadow
        sh = QColor(10, 20, 60, 50 if theme.name == "bright" else 110)
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(sh)
        k = 1.0 + jump / 120
        p.drawEllipse(QPointF(200 + self.rx, 398 + self.ry), 108 * k, 11 * k)
        p.save()
        p.translate(self.rx + shake, self.ry + bob + jump)
        if mood == "listening":
            p.translate(200, 230); p.rotate(math.sin(self.t * 2) * 1.6); p.translate(-200, -230)
        self._wheels(p, accent)
        self._body(p, accent, mood)
        self._head(p, accent, mood)
        p.restore()
        # particles & overlays
        for pt in self.particles:
            c = QColor(pt["c"]); c.setAlpha(int(255 * min(1, pt["life"])))
            p.setBrush(c); p.setPen(Qt.PenStyle.NoPen)
            p.save(); p.translate(pt["x"], pt["y"]); p.rotate(pt["life"] * 400)
            p.drawRect(QRectF(-pt["r"], -pt["r"] / 2, pt["r"] * 2, pt["r"]))
            p.restore()
        if sleepy:
            f = QFont(self.font()); f.setBold(True)
            for i in range(3):
                ph = (self.t * 0.5 + i / 3) % 1
                f.setPixelSize(int(16 + i * 8)); p.setFont(f)
                c = theme.c("muted"); c.setAlpha(int(220 * (1 - ph)))
                p.setPen(c)
                p.drawText(QPointF(290 + ph * 40 + i * 6, 110 - ph * 60), "z")

    def _aura(self, p, accent, mood):
        pulse = 0.5 + 0.5 * math.sin(self.t * (5 if mood in ("critical", "warning") else 1.6))
        rad = 215 + (14 * pulse if mood != "sleeping" else 0)
        g = QRadialGradient(200 + self.rx * 0.5, 225, rad)
        a = 80 if theme.name == "bright" else 90
        if mood == "sleeping":
            a = 28
        c = QColor(accent); c.setAlpha(a)
        g.setColorAt(0, c); g.setColorAt(.55, QColor(accent.red(), accent.green(), accent.blue(), a // 3)); g.setColorAt(1, QColor(accent.red(), accent.green(), accent.blue(), 0))
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(g)
        p.drawEllipse(QPointF(200 + self.rx * 0.5, 225), rad, rad)
        for r in self.rings:  # listening sound rings
            c = QColor(accent); c.setAlpha(int(170 * (1 - r)))
            p.setPen(QPen(c, 3)); p.setBrush(Qt.BrushStyle.NoBrush)
            rr = 95 + r * 105 * (1 + self.level * 0.3)
            p.drawEllipse(QPointF(200 + self.rx, 170), rr, rr * 0.85)

    def _buttons(self, p):
        for name, (x, y), ic, _t in BUTTONS:
            active = (name in ("mic", "focus") and self.btn_state.get(name, False)) or (name == "mic" and self.state == "listening")
            hover = self.hover_btn == name
            r = 22 + (3 if hover else 0)
            g = QLinearGradient(x - r, y - r, x + r, y + r)
            if active:
                g.setColorAt(0, theme.c("magenta")); g.setColorAt(1, theme.c("violet"))
            else:
                base = theme.c("surface", 235)
                g.setColorAt(0, base); g.setColorAt(1, theme.c("hover"))
            p.setBrush(g)
            p.setPen(QPen(theme.c("primary" if hover or active else "border"), 2))
            p.drawEllipse(QPointF(x, y), r, r)
            icon_name = ic
            if name == "sound" and not self.btn_state.get("sound", True):
                icon_name = "mute"
            col = "#FFFFFF" if active else theme.p["primary"]
            pm = icons.pixmap(icon_name, col, 22)
            p.drawPixmap(QRectF(x - 11, y - 11, 22, 22), pm, QRectF(0, 0, pm.width(), pm.height()))

    def _wheels(self, p, accent):
        for cx in (116, 284):
            cy, r = 366, 31
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#0A1440" if theme.name == "bright" else "#02051A"))
            p.drawEllipse(QPointF(cx, cy), r, r)
            p.setPen(QPen(accent, 3.5)); p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(cx, cy), r - 5, r - 5)
            p.save(); p.translate(cx, cy); p.rotate(math.degrees(self.wheel))
            p.setPen(QPen(QColor(255, 255, 255, 190), 2.5, cap=Qt.PenCapStyle.RoundCap))
            for i in range(6):
                p.drawLine(QPointF(0, 5), QPointF(0, r - 9)); p.rotate(60)
            p.restore()
            hub = QRadialGradient(cx - 3, cy - 3, 10); hub.setColorAt(0, QColor("white")); hub.setColorAt(1, accent)
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(hub); p.drawEllipse(QPointF(cx, cy), 7, 7)

    def _body(self, p, accent, mood):
        body = QRectF(80, 262, 240, 92)
        g = QLinearGradient(body.topLeft(), body.bottomLeft())
        g.setColorAt(0, theme.c("primary")); g.setColorAt(1, theme.c("violet"))
        if mood == "sleeping":
            g.setColorAt(0, _mix(theme.c("primary"), QColor(90, 100, 140), .6)); g.setColorAt(1, _mix(theme.c("violet"), QColor(70, 80, 120), .6))
        path = QPainterPath(); path.addRoundedRect(body, 34, 34)
        p.setPen(QPen(QColor(255, 255, 255, 130), 2)); p.setBrush(g); p.drawPath(path)
        hl = QPainterPath(); hl.addRoundedRect(QRectF(96, 268, 208, 16), 8, 8)
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(255, 255, 255, 55)); p.drawPath(hl)
        # chest panel
        panel = QRectF(128, 288, 144, 52)
        p.setBrush(QColor("#0A1440")); p.setPen(QPen(accent, 2)); p.drawRoundedRect(panel, 15, 15)
        if mood in ("warning", "critical"):
            on = int(self.t * 4) % 2 == 0
            c = accent if on else _mix(accent, QColor("#0A1440"), .6)
            p.setBrush(c); p.setPen(Qt.PenStyle.NoPen)
            tri = QPainterPath(QPointF(200, 292)); tri.lineTo(222, 332); tri.lineTo(178, 332); tri.closeSubpath()
            p.drawPath(tri)
            p.setPen(QPen(QColor("#0A1440"), 3, cap=Qt.PenCapStyle.RoundCap)); p.drawLine(200, 305, 200, 319); p.drawPoint(200, 326)
        else:
            n = 11
            for i in range(n):
                if mood == "speaking":
                    hgt = 6 + 20 * abs(math.sin(self.t * 9 + i * 0.9)) * (0.35 + self.level * .65 + .3)
                elif mood == "thinking":
                    hgt = 6 + 18 * (0.5 + 0.5 * math.sin(self.t * 6 - i * 0.7))
                elif mood == "sleeping":
                    hgt = 4
                else:
                    hgt = 6 + 8 * (0.5 + 0.5 * math.sin(self.t * 2.2 + i * 0.6))
                c = _mix(theme.c("cyan"), theme.c("magenta"), i / (n - 1)) if mood != "sleeping" else QColor(120, 140, 200)
                p.setBrush(c); p.setPen(Qt.PenStyle.NoPen)
                p.drawRoundedRect(QRectF(138 + i * 11.8, 314 - hgt / 2, 6.5, hgt), 3, 3)
        # side lights
        for x in (88, 306):
            p.setBrush(accent); p.setPen(Qt.PenStyle.NoPen); p.drawRoundedRect(QRectF(x, 300, 6, 30), 3, 3)

    def _head(self, p, accent, mood):
        # neck
        ng = QLinearGradient(185, 0, 215, 0); ng.setColorAt(0, QColor("#7C8DB8")); ng.setColorAt(.5, QColor("#E6ECFF")); ng.setColorAt(1, QColor("#7C8DB8"))
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(ng); p.drawRoundedRect(QRectF(184, 236, 32, 32), 6, 6)
        # sensor puck on top (rotating "lidar window")
        spin = {"thinking": 14.0, "listening": 4.0, "sleeping": 0.4}.get(mood, 2.0)
        p.setBrush(QColor("#0A1440")); p.setPen(QPen(accent, 2))
        p.drawRoundedRect(QRectF(196, 78, 8, 26), 3, 3)
        p.drawEllipse(QPointF(200, 72), 30, 10)
        wx = math.cos(self.t * spin) * 20
        front = math.sin(self.t * spin) > -0.2
        c = QColor(accent); c.setAlpha(255 if front else 70)
        p.setBrush(c); p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(200 + wx - 5, 67, 10, 8), 3, 3)
        if mood == "critical":  # siren dome
            fl = 0.5 + 0.5 * math.sin(self.t * 14)
            rg = QRadialGradient(200, 50, 46); rg.setColorAt(0, QColor(255, 60, 90, int(230 * fl))); rg.setColorAt(1, QColor(255, 60, 90, 0))
            p.setBrush(rg); p.drawEllipse(QPointF(200, 50), 46, 46)
            p.setBrush(QColor(255, 45, 85)); p.drawChord(QRectF(184, 36, 32, 30), 0, 180 * 16)
        else:
            wig = math.sin(self.t * 9) * 4 if self.near and mood == "idle" else math.sin(self.t * 1.4) * 1.5
            p.setPen(QPen(QColor("#9AA9D6"), 3, cap=Qt.PenCapStyle.RoundCap)); p.drawLine(QPointF(200, 62), QPointF(200 + wig, 40))
            rg = QRadialGradient(200 + wig, 36, 9); rg.setColorAt(0, QColor("white")); rg.setColorAt(.5, accent); rg.setColorAt(1, QColor(accent.red(), accent.green(), accent.blue(), 0))
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(rg); p.drawEllipse(QPointF(200 + wig, 36), 10, 10)
        # ears
        for x in (92, 308):
            eg = QRadialGradient(x - 3, 168, 16); eg.setColorAt(0, QColor("white")); eg.setColorAt(.5, accent); eg.setColorAt(1, theme.c("violet"))
            p.setBrush(eg); p.setPen(QPen(QColor(255, 255, 255, 160), 2)); p.drawEllipse(QPointF(x, 170), 14, 20)
        # shell
        shell = QRectF(98, 100, 204, 142)
        sg = QLinearGradient(shell.topLeft(), shell.bottomRight()); sg.setColorAt(0, theme.c("shell1")); sg.setColorAt(1, theme.c("shell2"))
        if mood == "sleeping":
            sg.setColorAt(0, _mix(theme.c("shell1"), QColor(110, 120, 160), .45)); sg.setColorAt(1, _mix(theme.c("shell2"), QColor(90, 100, 150), .45))
        path = QPainterPath(); path.addRoundedRect(shell, 46, 46)
        p.setPen(QPen(accent, 3)); p.setBrush(sg); p.drawPath(path)
        gl = QPainterPath(); gl.addRoundedRect(QRectF(118, 106, 90, 12), 6, 6)
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(255, 255, 255, 140)); p.drawPath(gl)
        # face display
        face = QRectF(116, 120, 168, 104)
        fg = QLinearGradient(face.topLeft(), face.bottomLeft()); fg.setColorAt(0, QColor("#0B1750")); fg.setColorAt(1, QColor("#050A2A"))
        if mood == "critical":
            f = 0.5 + 0.5 * math.sin(self.t * 12)
            fg.setColorAt(0, _mix(QColor("#2A0812"), QColor("#7A0A25"), f)); fg.setColorAt(1, QColor("#1A0508"))
        elif mood == "warning":
            fg.setColorAt(0, QColor("#2B1A05"))
        p.setPen(QPen(accent, 2.5)); p.setBrush(fg); p.drawRoundedRect(face, 30, 30)
        p.save()
        clip = QPainterPath(); clip.addRoundedRect(face, 30, 30); p.setClipPath(clip)
        self._face_fx(p, face, accent, mood)
        self._eyes(p, accent, mood)
        self._mouth(p, accent, mood)
        p.restore()
        # reminder bubble
        if mood == "reminder":
            bounce = abs(math.sin(self.t * 5)) * 6
            p.setPen(QPen(theme.c("magenta"), 2.5)); p.setBrush(theme.c("surface"))
            p.drawRoundedRect(QRectF(262, 52 - bounce, 56, 44), 16, 16)
            pm = icons.pixmap("reminders", theme.p["magenta"], 28)
            p.drawPixmap(QRectF(276, 60 - bounce, 28, 28), pm, QRectF(0, 0, pm.width(), pm.height()))
        if mood in ("warning", "critical"):
            pulse = 1 + 0.12 * math.sin(self.t * 9)
            p.save(); p.translate(290, 98); p.scale(pulse, pulse)
            tri = QPainterPath(QPointF(0, -22)); tri.lineTo(24, 20); tri.lineTo(-24, 20); tri.closeSubpath()
            p.setPen(QPen(QColor("white"), 3, join=Qt.PenJoinStyle.RoundJoin)); p.setBrush(accent); p.drawPath(tri)
            p.setPen(QPen(QColor("white"), 4, cap=Qt.PenCapStyle.RoundCap)); p.drawLine(0, -6, 0, 6); p.drawPoint(0, 13)
            p.restore()

    def _face_fx(self, p, face, accent, mood):
        if mood == "thinking":
            y = face.top() + ((self.t * 0.9) % 1.0) * face.height()
            g = QLinearGradient(0, y - 18, 0, y + 18)
            g.setColorAt(0, QColor(accent.red(), accent.green(), accent.blue(), 0)); g.setColorAt(.5, QColor(accent.red(), accent.green(), accent.blue(), 160))
            g.setColorAt(1, QColor(accent.red(), accent.green(), accent.blue(), 0))
            p.fillRect(QRectF(face.left(), y - 18, face.width(), 36), g)
            for i in range(3):
                a = 255 if int(self.t * 3) % 3 == i else 90
                p.setBrush(QColor(255, 255, 255, a)); p.setPen(Qt.PenStyle.NoPen); p.drawEllipse(QPointF(184 + i * 16, 210), 3.5, 3.5)
        elif mood in ("idle", "speaking", "success", "reminder"):
            p.setPen(QPen(QColor(255, 255, 255, 14), 1))
            for yy in range(int(face.top()) + 6, int(face.bottom()), 7):
                p.drawLine(QPointF(face.left(), yy), QPointF(face.right(), yy))
        elif mood == "critical":
            p.setPen(QPen(QColor(255, 60, 90, 90), 2))
            for i in range(-2, 8):
                p.drawLine(QPointF(face.left() + i * 30 + (self.t * 90) % 30, face.bottom()), QPointF(face.left() + i * 30 + 40 + (self.t * 90) % 30, face.top()))

    def _eye_shape(self, p, cx, cy, mood, sx, accent, blink):
        g = QRadialGradient(cx - 4, cy - 6, 26)
        g.setColorAt(0, QColor(255, 255, 255, 235)); g.setColorAt(.35, accent.lighter(125)); g.setColorAt(1, accent)
        p.setBrush(g); p.setPen(Qt.PenStyle.NoPen)
        if mood in ("sleeping",):
            p.setPen(QPen(accent, 5, cap=Qt.PenCapStyle.RoundCap)); p.setBrush(Qt.BrushStyle.NoBrush)
            pth = QPainterPath(QPointF(cx - 14, cy - 2)); pth.quadTo(cx, cy + 10, cx + 14, cy - 2); p.drawPath(pth); return
        if mood == "success":
            p.setPen(QPen(accent, 7, cap=Qt.PenCapStyle.RoundCap)); p.setBrush(Qt.BrushStyle.NoBrush)
            pth = QPainterPath(QPointF(cx - 15, cy + 8)); pth.quadTo(cx, cy - 20, cx + 15, cy + 8); p.drawPath(pth); return
        if mood in ("warning", "critical"):
            slant = 14 if mood == "critical" else 8
            pts = [QPointF(cx - 16 * -sx * -1 if False else cx - 16, cy - 18), QPointF(cx + 16, cy - 18), QPointF(cx + 16, cy + 17), QPointF(cx - 16, cy + 17)]
            inner = 1 if sx < 0 else -1   # inner side = toward face centre
            if inner == 1:
                pts[1].setY(cy - 18 + slant)
            else:
                pts[0].setY(cy - 18 + slant)
            poly = QPainterPath(pts[0]); [poly.lineTo(q) for q in pts[1:]]; poly.closeSubpath()
            p.drawPath(poly); return
        w, h, r = 30, 40, 13
        if mood == "listening":
            w, h = 34, 46
        elif mood == "thinking":
            w, h = 32, 24
        elif mood == "idle" and self.near:
            w, h = 33, 44
        elif mood == "speaking":
            h = 36
        h = max(3.0, h * (1 - 0.92 * blink))
        p.drawRoundedRect(QRectF(cx - w / 2, cy - h / 2, w, h), r, r)

    def _eyes(self, p, accent, mood):
        blink = 0.0
        if self.blink_t >= 0:
            blink = 1 - abs(self.blink_t - 0.09) / 0.09
        cx, cy = 200 + self.lookx, 168 + self.looky - (4 if mood == "thinking" else 0)
        if mood == "listening":
            cx, cy = 200, 166
        sep = 40 if mood != "critical" else 36
        for sx in (-1, 1):
            self._eye_shape(p, cx + sx * sep, cy, mood, sx, accent, blink)
        if mood == "idle" and self.near:  # sparkle
            p.setBrush(QColor(255, 255, 255, 220)); p.setPen(Qt.PenStyle.NoPen)
            for sx in (-1, 1):
                p.drawEllipse(QPointF(cx + sx * sep - 7, cy - 10), 3.4, 3.4)

    def _mouth(self, p, accent, mood):
        if mood == "speaking":
            n = 9
            for i in range(n):
                amp = 3 + (5 + 9 * self.level) * abs(math.sin(self.t * 13 + i * 1.1))
                p.setBrush(accent); p.setPen(Qt.PenStyle.NoPen)
                p.drawRoundedRect(QRectF(167 + i * 8.2, 203 - amp / 2, 4.6, amp), 2.3, 2.3)
        elif mood in ("success", "reminder", "idle", "listening") and mood != "sleeping":
            p.setPen(QPen(accent, 3.5, cap=Qt.PenCapStyle.RoundCap)); p.setBrush(Qt.BrushStyle.NoBrush)
            wide = 22 if mood == "success" else 12
            pth = QPainterPath(QPointF(200 - wide, 200)); pth.quadTo(200, 200 + (14 if mood == "success" else 7), 200 + wide, 200)
            p.drawPath(pth)
        elif mood in ("warning", "critical"):
            p.setPen(QPen(accent, 3.5, cap=Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(184, 205), QPointF(216, 205))
