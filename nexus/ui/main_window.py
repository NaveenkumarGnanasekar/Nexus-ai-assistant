"""Main window: sidebar navigation, top bar, page stack, event routing, robot reactions, clipboard assist."""
from __future__ import annotations

import logging
import time

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QButtonGroup, QFrame, QHBoxLayout, QLabel, QMainWindow, QPushButton, QStackedWidget,
                               QVBoxLayout, QWidget)

from ..core.logsetup import looks_like_secret
from ..services.hotkey import HotkeyService
from . import icons
from .core import ChatController, ConfirmBridge, UiBridge, bg
from .dialogs import ConfirmDialog
from .pages.chat import ChatPage
from .pages.dashboard import DashboardPage
from .pages.memory import MemoryPage
from .pages.monitor import DetailDialog, MonitorPage
from .pages.notifications import NotificationsPage
from .pages.projects import ProjectsPage, TasksPage
from .pages.reminders import RemindersPage
from .pages.reports import ReportsPage
from .pages.settings import SettingsPage
from .pages.vault import VaultPage
from .shell import FloatingAssistant, MOOD, HOLD, ToastManager, Tray, tray_pixmap
from .theme import theme
from .widgets import GradientBackground, Pill, StatusDot, button, label

log = logging.getLogger("nexus.ui")
NAV = [("dashboard", "Dashboard", "dashboard"), ("chat", "Assistant", "chat"), ("projects", "Projects", "projects"), ("tasks", "Tasks", "tasks"),
       ("reminders", "Reminders", "reminders"), ("monitor", "System health", "monitor"), ("vault", "Vault", "vault"),
       ("notifications", "Notifications", "notifications"), ("memory", "Memory", "memory"), ("reports", "Reports", "reports"),
       ("settings", "Settings", "settings")]


class MainWindow(QMainWindow):
    def __init__(self, ctx, app: QApplication):
        super().__init__()
        self.ctx, self.app = ctx, app
        ctx.ignore_clipboard_text = ""
        self.setWindowTitle("NEXUS — Neural EXecutive Utility System")
        self.setWindowIcon(__import__("PySide6.QtGui", fromlist=["QIcon"]).QIcon(tray_pixmap()))
        self.resize(1480, 900); self.setMinimumSize(980, 640)
        self.bridge = UiBridge(ctx.bus)
        self.chat = ChatController(ctx)
        self.confirm = ConfirmBridge(); self.confirm.handler = self._confirm_now
        self.confirm.request.connect(self._confirm_slot)
        ctx.automation.confirm = self.confirm.ask
        self.ai_state, self.voice_state, self.sleeping = "idle", "idle", False
        self.last_activity = time.time()
        self._dialogs: list = []
        self.hotkey_status = "inactive"
        self.pages: dict[str, QWidget] = {}
        self._build()
        self.toasts = ToastManager(ctx)
        self.tray = Tray(self)
        self.floating = FloatingAssistant(ctx, self.chat, self)
        self.robots = [self.dash.robot, self.floating.robot]
        self._wire()
        self.hotkey = HotkeyService(lambda: QTimer.singleShot(0, self.toggle_floating))
        self.hotkey_status = self.hotkey.start()
        QShortcut(QKeySequence("Ctrl+Space"), self, activated=self.toggle_floating)
        QShortcut(QKeySequence("Esc"), self, activated=self.chat.stop)
        for i, (key, _t, _i) in enumerate(NAV[:9], 1):
            QShortcut(QKeySequence(f"Alt+{i}"), self, activated=lambda k=key: self.go(k))
        app.installEventFilter(self)
        theme.changed.connect(self._on_theme)
        self.sleep_timer = QTimer(self); self.sleep_timer.setInterval(15000); self.sleep_timer.timeout.connect(self._maybe_sleep); self.sleep_timer.start()
        self.status_timer = QTimer(self); self.status_timer.setInterval(30000); self.status_timer.timeout.connect(self._refresh_ai_status); self.status_timer.start()
        self.apply_robot_buttons(ctx.cfg.get("ui.robot_buttons", True))
        self.apply_wake(ctx.cfg.get("voice.wake_enabled", False))
        self.go("dashboard")
        QTimer.singleShot(1500, self._refresh_ai_status)
        QTimer.singleShot(0, self._update_badge)
        self.app.clipboard().dataChanged.connect(self._clipboard)

    # ------------------------------------------------------------------ UI
    def _build(self):
        bgw = GradientBackground(); self.setCentralWidget(bgw)
        root = QHBoxLayout(bgw); root.setContentsMargins(0, 0, 0, 0); root.setSpacing(0)
        self.side = QFrame(); self.side.setObjectName("sidebar"); self.side.setFixedWidth(224)
        sl = QVBoxLayout(self.side); sl.setContentsMargins(14, 18, 14, 14); sl.setSpacing(4)
        logo = QHBoxLayout(); lg = QLabel(); lg.setPixmap(tray_pixmap("#19D5FF").scaled(42, 42, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        t = QLabel("NEXUS"); t.setStyleSheet("color:white; font-size:22px; font-weight:900; letter-spacing:3px;")
        logo.addWidget(lg); logo.addWidget(t); logo.addStretch(1); sl.addLayout(logo)
        sub = QLabel("Neural EXecutive Utility System"); sub.setStyleSheet("color:rgba(255,255,255,170); font-size:10px;"); sl.addWidget(sub); sl.addSpacing(14)
        self.group = QButtonGroup(self); self.group.setExclusive(True); self.navbtns: dict[str, QPushButton] = {}
        for key, text, ic in NAV:
            b = QPushButton("  " + text); b.setObjectName("nav"); b.setCheckable(True); b.setIcon(icons.icon(ic, "#FFFFFF", 20)); b.setIconSize(__import__("PySide6.QtCore", fromlist=["QSize"]).QSize(20, 20))
            b.setCursor(Qt.CursorShape.PointingHandCursor); b.clicked.connect(lambda _=False, k=key: self.go(k))
            self.group.addButton(b); self.navbtns[key] = b; sl.addWidget(b)
        sl.addStretch(1)
        self.badge_btn = self.navbtns["notifications"]
        self.side_status = QLabel(""); self.side_status.setWordWrap(True); self.side_status.setStyleSheet("color:rgba(255,255,255,190); font-size:11px;")
        sl.addWidget(self.side_status)
        fl = QPushButton("  Floating assistant"); fl.setObjectName("nav"); fl.setIcon(icons.icon("float", "#FFFFFF", 20)); fl.setCursor(Qt.CursorShape.PointingHandCursor)
        fl.clicked.connect(self.toggle_floating); sl.addWidget(fl)
        root.addWidget(self.side)
        right = QVBoxLayout(); right.setContentsMargins(22, 16, 18, 8); right.setSpacing(10)
        top = QHBoxLayout()
        self.title = label("Dashboard", "title"); top.addWidget(self.title); top.addStretch(1)
        self.ai_dot = StatusDot("muted"); self.ai_pill = Pill("starting…", "muted"); top.addWidget(self.ai_dot); top.addWidget(self.ai_pill)
        self.unread = Pill("0", "magenta"); self.unread.hide()
        mic = button("", "mic", "magic", "Voice: talk to NEXUS"); mic.clicked.connect(self.chat.listen)
        bell = button("", "notifications", None, "Notification centre"); bell.clicked.connect(lambda: self.go("notifications"))
        self.theme_btn = button("", "moon", None, "Switch bright / dark theme"); self.theme_btn.clicked.connect(self._toggle_theme)
        for w in (mic, bell, self.unread, self.theme_btn):
            top.addWidget(w)
        right.addLayout(top)
        self.stack = QStackedWidget(); right.addWidget(self.stack, 1)
        root.addLayout(right, 1)
        c, b = self.ctx, self.bridge
        self.dash = DashboardPage(c, b, self.chat)
        self.chatpage = ChatPage(c, b, self.chat)
        self.projects = ProjectsPage(c, b)
        self.vault_page = VaultPage(c, b)
        self.monitor_page = MonitorPage(c, b)
        self.reports = ReportsPage(c, b)
        self.pages = {"dashboard": self.dash, "chat": self.chatpage, "projects": self.projects, "tasks": TasksPage(c, b),
                      "reminders": RemindersPage(c, b), "monitor": self.monitor_page, "vault": self.vault_page,
                      "notifications": NotificationsPage(c, b), "memory": MemoryPage(c, b), "reports": self.reports}
        self.pages["settings"] = SettingsPage(c, b, self)
        for k, _t, _i in NAV:
            self.stack.addWidget(self.pages[k])
        self.statusBar().setSizeGripEnabled(True)

    def _wire(self):
        d, r = self.dash, self.dash.robot
        d.navigate.connect(self.go); d.open_detail.connect(self.open_detail)
        self.chatpage.navigate.connect(self.go); self.vault_page.navigate.connect(self.go)
        for rb in (self.dash.robot, self.floating.robot):
            rb.mic_clicked.connect(self.chat.listen)
        r.clicked.connect(lambda: self.go("chat")); r.chat_clicked.connect(lambda: self.go("chat"))
        r.vault_clicked.connect(lambda: self.go("vault", {"authenticate": True})); r.focus_clicked.connect(self.toggle_focus)
        r.sound_clicked.connect(self.toggle_mute); r.settings_clicked.connect(lambda: self.go("settings"))
        self.floating.robot.clicked.connect(self.floating.chatview_focus)
        self.bridge.event.connect(self.on_event)
        self.chat.finished.connect(self._chat_done)

    # ---------------------------------------------------------- navigation
    def go(self, page: str, params: dict | None = None):
        params = params or {}
        if page not in self.pages:
            return
        self.show_main()
        self.stack.setCurrentWidget(self.pages[page])
        self.navbtns[page].setChecked(True)
        self.title.setText(dict((k, t) for k, t, _ in NAV)[page])
        if page == "projects" and params.get("project_id"):
            self.projects.select_project(params["project_id"])
        if page == "vault" and params.get("authenticate"):
            self.vault_page.refresh(); QTimer.singleShot(150, self.vault_page.authenticate)
        if page == "reports" and "report" in params:
            self.reports.open_report(params["report"])
        if page == "monitor" and params.get("kind"):
            self.monitor_page.show_kind(params["kind"])
        if page == "notifications":
            self.ctx.notifier.mark_all_read()

    def open_detail(self, kind: str):
        dlg = DetailDialog(self.ctx, self.bridge, kind, self)
        dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose); dlg.show(); self._dialogs.append(dlg)

    def show_main(self):
        if self.isMinimized():
            self.showNormal()
        self.show(); self.raise_(); self.activateWindow()
        self.ctx.monitor.set_ui_visible(True)

    def toggle_floating(self):
        self.floating.toggle()
        self._wake()

    def toggle_focus(self):
        p = self.ctx.productivity
        p.stop_focus() if p.focus_active else p.start_focus()

    def toggle_mute(self):
        v = self.ctx.voice
        v.muted = not v.muted
        if v.muted:
            v.stop_speaking()
        self.dash.robot.set_button("sound", not v.muted)
        self.ctx.notifier.notify("info", "voice", "Voice muted" if v.muted else "Voice on", "", key=f"mute:{time.time()}", cooldown=0)

    def _toggle_theme(self):
        name = "dark" if theme.name == "bright" else "bright"
        self.ctx.cfg.set("ui.theme", name); theme.set(name, self.app)

    def _on_theme(self, name):
        self.theme_btn.setIcon(icons.icon("sun" if name == "dark" else "moon", theme.p["primary"], 18))
        self.tray.update(self.ctx.notifier.unread(), False)

    # ------------------------------------------------------------- events
    def on_event(self, topic: str, p):
        c = self.ctx
        if topic == "notify.show":
            self._notify(p)
        elif topic in ("notify.changed", "notify.silent"):
            self._update_badge()
        elif topic == "ai.state":
            self.ai_state = p.get("state", "idle"); self._robot_state(); self._refresh_ai_status(quick=True)
        elif topic == "voice.state":
            self.voice_state = p.get("state", "idle"); self._robot_state()
        elif topic == "voice.level":
            for r in self.robots:
                r.set_level(p["rms"])
        elif topic == "voice.transcript" and p.get("wake"):
            self.chat.send(p["text"], speak=True)
        elif topic == "voice.wake_heard":
            for r in self.robots:
                r.flash("success", 1.5)
        elif topic == "voice.error":
            c.notifier.notify("warning", "voice", "Voice unavailable", p["message"], key="voice:err", cooldown=300)
        elif topic == "focus.changed":
            self.dash.robot.set_button("focus", p["on"])
        elif topic == "monitor.sample":
            s = p
            self.statusBar().showMessage(f"CPU {s['cpu']['usage']:.0f}%  ·  RAM {s['ram']['percent']:.0f}%" +
                                         (f"  ·  {s['cpu']['temp']:.0f}°C" if s['cpu']['temp'] is not None else "") + ("  ·  online" if s["net"]["online"] else "  ·  offline"))
        elif topic == "briefing.ready":
            pass
        elif topic == "backup.done":
            c.notifier.notify("success", "backup", "Backup complete", p["path"], key="backup", cooldown=60)
        elif topic == "rag.done" and p.get("files"):
            c.notifier.notify("info", "rag", "Knowledge base updated", f"Indexed {p['files']} files ({p['chunks']} chunks).", key="rag", cooldown=120)

    def _notify(self, n: dict):
        lv = n["level"]
        self.toasts.show(n, self._robot_react)
        if self.ctx.cfg.get("voice.speak_replies") and lv in ("warning", "critical", "reminder") and not self.ctx.voice.speaking:
            self.ctx.voice.speak(n["title"] + ". " + (n["body"].split("\n")[0] if lv != "critical" else ""))
        self._update_badge()

    def _robot_react(self, n):
        lv = n["level"]
        for r in self.robots:
            r.flash(MOOD.get(lv, "idle"), HOLD.get(lv, 4))
        if lv in ("reminder", "warning", "critical") and self.dash.isVisible():
            self.dash.robot.go_to(110, 14)
        self._wake()

    def _chat_done(self, reply):
        if reply.mood:
            for r in self.robots:
                r.flash(reply.mood, 3.0)

    def _robot_state(self):
        if self.voice_state == "listening":
            s = "listening"
        elif self.ai_state == "thinking" or self.voice_state == "transcribing":
            s = "thinking"
        elif self.ai_state == "speaking" or self.voice_state == "speaking":
            s = "speaking"
        else:
            s = "sleeping" if self.sleeping else "idle"
        for r in self.robots:
            r.set_state(s)
        self.dash.robot.set_button("mic", s == "listening")

    def _update_badge(self):
        n = self.ctx.notifier.unread()
        self.unread.setVisible(n > 0); self.unread.set(str(n))
        self.tray.update(n, any(x["level"] == "critical" and x["status"] == "new" for x in self.ctx.notifier.history(10)))

    def _refresh_ai_status(self, quick=False):
        def work():
            up = self.ctx.ai.is_up()
            return up, self.ctx.ai.current_model() if up else None

        def done(res):
            if isinstance(res, Exception):
                return
            up, model = res
            ai = self.ctx.ai
            prov = ai.provider_name
            state = self.ai_state if self.ai_state != "idle" else ("listening" if self.voice_state == "listening" else "idle")
            nokey = ai.provider == "groq" and not ai.groq.has_key()
            self.dash.set_status(up, model, state, prov, nokey)
            self.ai_dot.set("ok" if up and model else "warn" if up else "crit")
            self.ai_pill.set(f"{prov} · {model or 'no model'} · {state}" if up else (f"{prov}: add API key in Settings" if nokey else f"{prov} offline · local mode"),
                             "primary" if up and model else "warn")
            self.side_status.setText((f"● {prov} online\n" if up else f"○ {prov} offline\n") + ("● voice muted" if self.ctx.voice.muted else ""))
        bg(work, done)

    # ----------------------------------------------------- sleep / activity
    def eventFilter(self, obj, ev):
        if ev.type() in (QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress, QEvent.Type.KeyPress):
            self._wake()
        return False

    def _wake(self):
        self.last_activity = time.time()
        if self.sleeping:
            self.sleeping = False; self._robot_state()
            for r in self.robots:
                r.flash("success", 1.2)

    def _maybe_sleep(self):
        mins = self.ctx.cfg.get("ui.sleep_after_minutes", 10)
        if not self.sleeping and time.time() - self.last_activity > mins * 60 and self.ai_state == "idle" and self.voice_state == "idle":
            self.sleeping = True; self._robot_state()

    # ------------------------------------------------------------- settings hooks
    def set_robot_fps(self, fps):
        for r in self.robots:
            r.set_fps(fps)

    def apply_robot_buttons(self, on):
        self.dash.robot.show_buttons = bool(on); self.dash.robot.update()

    def apply_wake(self, on):
        v = self.ctx.voice
        v.start_wake_loop() if on else v.stop_wake_loop()

    # ----------------------------------------------------------- confirmations
    def _confirm_now(self, req) -> bool:
        d = ConfirmDialog(req.title, req.detail, req.risk, self if self.isVisible() else None)
        d.raise_(); return bool(d.exec())

    def _confirm_slot(self, req):
        req.result = self._confirm_now(req); req.event.set()

    # ------------------------------------------------------------ clipboard
    def _clipboard(self):
        if not self.ctx.cfg.get("privacy.clipboard_assist"):
            return
        text = self.app.clipboard().text()
        if not text or len(text) < 25 or looks_like_secret(text) or text == getattr(self.ctx, "ignore_clipboard_text", ""):
            return
        if self.ctx.cfg.get("privacy.clipboard_history"):
            self.ctx.db.execute("INSERT INTO clipboard(ts,text) VALUES(datetime('now','localtime'),?)", (text[:4000],))
        self.dash.show_clipboard(text)

    # ----------------------------------------------------------- lifecycle
    def closeEvent(self, e):
        if self.ctx.cfg.get("ui.close_to_tray", True) and self.tray.available and not getattr(self, "_quitting", False):
            e.ignore(); self.hide(); self.ctx.monitor.set_ui_visible(False)
            self.tray.icon.showMessage("NEXUS is still running", "Click the tray icon or press Ctrl+Space.", self.tray.icon.icon(), 3000)
        else:
            self.quit_app(); e.accept()

    def changeEvent(self, e):
        if e.type() == QEvent.Type.WindowStateChange:
            self.ctx.monitor.set_ui_visible(not self.isMinimized() and self.isVisible())
        super().changeEvent(e)

    def quit_app(self):
        self._quitting = True
        try:
            self.hotkey.stop(); self.ctx.cfg.save(); self.ctx.stop()
        finally:
            self.app.quit()
