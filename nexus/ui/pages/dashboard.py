"""The interactive dashboard: robot in the middle, live system cards left, projects/reminders right."""
from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLineEdit, QMenu, QScrollArea, QTextBrowser, QVBoxLayout, QWidget)

from ...core.db import parse_ts
from ...services.dateparse import human
from ..dialogs import TaskDialog
from ..robot import RobotWidget
from ..theme import theme
from ..widgets import (BarMeter, Card, LineChart, Pill, RingGauge, StatusDot, button, clear_layout, fmt_bytes, fmt_dur, label)


class ClickRow(QFrame):
    clicked = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("row")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.lay = QHBoxLayout(self); self.lay.setContentsMargins(8, 6, 8, 6); self.lay.setSpacing(10)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.childAt(e.position().toPoint()) is None or e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()


class DashboardPage(QWidget):
    navigate = Signal(str, dict)
    open_detail = Signal(str)

    def __init__(self, ctx, bridge, chat, parent=None):
        super().__init__(parent)
        self.ctx, self.chat, self.bridge = ctx, chat, bridge
        self.mode = None
        outer = QVBoxLayout(self); outer.setContentsMargins(0, 0, 0, 0)
        sc = QScrollArea(); sc.setWidgetResizable(True); sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff); outer.addWidget(sc)
        inner = QWidget(); sc.setWidget(inner)
        self.grid = QGridLayout(inner); self.grid.setContentsMargins(2, 2, 10, 10); self.grid.setSpacing(14)
        self.colL, self.colC, self.colR = (self._col() for _ in range(3))
        self._build_left(); self._build_center(); self._build_right()
        self._arrange(True)
        bridge.event.connect(self._on_event)
        self.t = QTimer(self); self.t.setInterval(20000); self.t.timeout.connect(self.refresh_lists); self.t.start()
        self.refresh_lists()

    def _col(self):
        w = QWidget(); l = QVBoxLayout(w); l.setContentsMargins(0, 0, 0, 0); l.setSpacing(14)
        return w

    def showEvent(self, e):
        self.refresh_lists(); super().showEvent(e)

    def resizeEvent(self, e):
        self._arrange(); super().resizeEvent(e)

    def _arrange(self, force=False):
        w = self.width()
        mode = "wide" if w >= 1060 else "mid" if w >= 740 else "narrow"
        if mode == self.mode and not force:
            return
        self.mode = mode
        for c in (self.colL, self.colC, self.colR):
            self.grid.removeWidget(c)
        for i in range(3):
            self.grid.setColumnStretch(i, 0)
        if mode == "wide":
            self.grid.addWidget(self.colL, 0, 0); self.grid.addWidget(self.colC, 0, 1); self.grid.addWidget(self.colR, 0, 2)
            self.grid.setColumnStretch(0, 4); self.grid.setColumnStretch(1, 5); self.grid.setColumnStretch(2, 4)
        elif mode == "mid":
            self.grid.addWidget(self.colC, 0, 0, 1, 2); self.grid.addWidget(self.colL, 1, 0); self.grid.addWidget(self.colR, 1, 1)
            self.grid.setColumnStretch(0, 1); self.grid.setColumnStretch(1, 1)
        else:
            self.grid.addWidget(self.colC, 0, 0); self.grid.addWidget(self.colL, 1, 0); self.grid.addWidget(self.colR, 2, 0)
            self.grid.setColumnStretch(0, 1)
        for c in (self.colL, self.colC, self.colR):
            c.show()

    def _th(self, k):
        t = self.ctx.cfg.get(f"monitor.thresholds.{k}", {"warn": 80, "crit": 90}); return t["warn"], t["crit"]

    # left column -----------------------------------------------------------
    def _build_left(self):
        L = self.colL.layout()
        c = self.cpu_card = Card("CPU", "cpu", ("primary", "cyan"), clickable=True); c.clicked.connect(lambda: self.open_detail.emit("cpu"))
        row = QHBoxLayout()
        self.cpu_g = RingGauge("", warn=self._th("cpu_usage")[0] - 10, crit=self._th("cpu_usage")[1]); self.cpu_g.setFixedSize(112, 112)
        self.cpu_g.clicked.connect(lambda: self.open_detail.emit("cpu"))
        kv = QVBoxLayout(); self.cpu_freq = label(""); self.cpu_load = label("", "muted"); self.cpu_cores = label("", "muted")
        for w in (self.cpu_freq, self.cpu_load, self.cpu_cores):
            kv.addWidget(w)
        kv.addStretch(1)
        row.addWidget(self.cpu_g); row.addLayout(kv, 1); c.body.addLayout(row)
        self.cpu_spark = LineChart(axes=False, grid=False); self.cpu_spark.setFixedHeight(54); c.body.addWidget(self.cpu_spark)
        L.addWidget(c)
        g = self.gpu_card = Card("GPU", "gpu", ("violet", "magenta"), clickable=True); g.clicked.connect(lambda: self.open_detail.emit("gpu"))
        row = QHBoxLayout()
        self.gpu_g = RingGauge("", warn=85, crit=97); self.gpu_g.setFixedSize(112, 112); self.gpu_g.base = ("violet", "magenta")
        self.gpu_g.clicked.connect(lambda: self.open_detail.emit("gpu"))
        kv = QVBoxLayout(); self.gpu_name = label("", wrap=True); self.gpu_mem = label("", "muted"); self.gpu_note = label("", "muted", True)
        for w in (self.gpu_name, self.gpu_mem, self.gpu_note):
            kv.addWidget(w)
        kv.addStretch(1)
        row.addWidget(self.gpu_g); row.addLayout(kv, 1); g.body.addLayout(row)
        L.addWidget(g)
        t = self.temp_card = Card("Temperatures", "thermo", ("warn", "magenta"), clickable=True); t.clicked.connect(lambda: self.open_detail.emit("temp"))
        row = QHBoxLayout()
        self.t_cpu = RingGauge("CPU", "°C", *self._th("cpu_temp"), maximum=110); self.t_gpu = RingGauge("GPU", "°C", *self._th("gpu_temp"), maximum=110)
        for gg in (self.t_cpu, self.t_gpu):
            gg.setFixedSize(112, 124); gg.base = ("turquoise", "cyan"); gg.clicked.connect(lambda: self.open_detail.emit("temp")); row.addWidget(gg)
        t.body.addLayout(row)
        self.temp_note = label("Click for temperature history", "muted"); t.body.addWidget(self.temp_note)
        L.addWidget(t)
        m = Card("Memory", "ram", ("cyan", "primary"), clickable=True); m.clicked.connect(lambda: self.open_detail.emit("ram"))
        self.ram_bar = BarMeter("RAM", *self._th("ram")); self.swap_bar = BarMeter("Swap", *self._th("swap"))
        m.body.addWidget(self.ram_bar); m.body.addWidget(self.swap_bar); L.addWidget(m)
        s = self.disk_card = Card("Storage", "disk", ("turquoise", "primary"), clickable=True); s.clicked.connect(lambda: self.open_detail.emit("disk"))
        self.disk_box = QVBoxLayout(); s.body.addLayout(self.disk_box); self.disk_bars: dict[str, BarMeter] = {}
        L.addWidget(s); L.addStretch(1)

    # centre -----------------------------------------------------------------
    def _build_center(self):
        C = self.colC.layout()
        card = Card("", None, ("magenta", "cyan"))
        card.body.setContentsMargins(0, 0, 0, 0)
        self.robot = RobotWidget(fps=self.ctx.cfg.get("ui.fps", 30))
        self.robot.setMinimumHeight(380); self.robot.setSizePolicy(self.robot.sizePolicy().horizontalPolicy(), self.robot.sizePolicy().verticalPolicy())
        card.body.addWidget(self.robot, 1)
        st = QHBoxLayout(); self.dot = StatusDot("muted"); self.status = label("Starting…", "muted")
        self.pill = Pill("idle", "primary")
        st.addStretch(1); st.addWidget(self.dot); st.addWidget(self.status); st.addWidget(self.pill); st.addStretch(1)
        card.body.addLayout(st)
        card.setMaximumHeight(540)
        C.addWidget(card)
        self.clip = QFrame(); self.clip.setObjectName("row"); cl = QHBoxLayout(self.clip)
        self.clip_lbl = label("", "muted", True); cl.addWidget(self.clip_lbl, 1)
        self._clip_text = ""
        for text, prompt in (("Explain", "Explain this clearly:\n\n"), ("Summarize", "Summarize this briefly:\n\n")):
            b = button(text, variant="chip"); b.clicked.connect(lambda _=False, p=prompt: self._clip_ask(p)); cl.addWidget(b)
        nb = button("Save note", variant="chip"); nb.clicked.connect(self._clip_note); cl.addWidget(nb)
        xb = button("", "x", "ghost"); xb.clicked.connect(self.clip.hide); cl.addWidget(xb)
        self.clip.hide(); C.addWidget(self.clip)
        q = Card("Ask NEXUS", "chat", ("primary", "violet"))
        row = QHBoxLayout()
        self.quick = QLineEdit(); self.quick.setPlaceholderText("Type a command or question…"); self.quick.returnPressed.connect(self._send)
        mic = button("", "mic", "magic", "Voice interaction"); mic.clicked.connect(self.chat.listen)
        send = button("", "send", "primary", "Send"); send.clicked.connect(self._send)
        row.addWidget(self.quick, 1); row.addWidget(mic); row.addWidget(send); q.body.addLayout(row)
        chips = QHBoxLayout()
        for text, cmd in (("☀ Briefing", "morning briefing"), ("✅ Tasks", "show all my pending tasks"), ("🎯 Attention", "which project needs my attention today"), ("💻 Laptop", "how is my laptop")):
            b = button(text, variant="chip"); b.clicked.connect(lambda _=False, c=cmd: self.chat.send(c)); chips.addWidget(b)
        chips.addStretch(1); q.body.addLayout(chips)
        self.reply = QTextBrowser(); self.reply.setMaximumHeight(140); self.reply.setMinimumHeight(70)
        self.reply.setPlaceholderText("NEXUS's latest reply appears here. Click the robot for the full conversation.")
        self.reply.setOpenExternalLinks(True); q.body.addWidget(self.reply)
        C.addWidget(q); C.addStretch(1)
        self.chat.token.connect(self._stream); self.chat.finished.connect(lambda r: self.reply.setMarkdown(r.text or ""))
        self.chat.started.connect(lambda t: self.reply.setPlainText("…"))
        self._buf = ""
        self.chat.started.connect(lambda t: setattr(self, "_buf", ""))

    def _stream(self, piece):
        self._buf += piece; self.reply.setMarkdown(self._buf)

    def _send(self):
        t = self.quick.text().strip()
        if t:
            self.quick.clear(); self.chat.send(t)

    # clipboard assist -----------------------------------------------------
    def show_clipboard(self, text: str):
        self._clip_text = text
        self.clip_lbl.setText("📋 Clipboard: " + (text[:90].replace("\n", " ") + ("…" if len(text) > 90 else "")))
        self.clip.show()

    def _clip_ask(self, prompt):
        self.chat.send(prompt + self._clip_text[:6000]); self.clip.hide()

    def _clip_note(self):
        self.ctx.automation.create_note("Clipboard " + datetime.now().strftime("%Y-%m-%d %H:%M"), self._clip_text); self.clip.hide()

    # right column ---------------------------------------------------------
    def _build_right(self):
        R = self.colR.layout()
        p = self.proj_card = Card("Projects", "projects", ("primary", "violet"))
        b = button("Open", "folder-open", "ghost"); b.clicked.connect(lambda: self.navigate.emit("projects", {})); p.header.addWidget(b)
        self.proj_box = QVBoxLayout(); p.body.addLayout(self.proj_box); R.addWidget(p)
        d = self.dl_card = Card("Upcoming deadlines", "calendar", ("warn", "magenta"))
        self.dl_box = QVBoxLayout(); d.body.addLayout(self.dl_box); R.addWidget(d)
        r = self.rem_card = Card("Reminders", "reminders", ("magenta", "violet"))
        b = button("Manage", "settings", "ghost"); b.clicked.connect(lambda: self.navigate.emit("reminders", {})); r.header.addWidget(b)
        self.rem_box = QVBoxLayout(); r.body.addLayout(self.rem_box); R.addWidget(r)
        s = self.sys_card = Card("System status", "bolt", ("cyan", "turquoise"))
        self.sys_box = QVBoxLayout(); s.body.addLayout(self.sys_box); R.addWidget(s)
        n = self.note_card = Card("Recent notifications", "notifications", ("violet", "primary"))
        b = button("All", "notifications", "ghost"); b.clicked.connect(lambda: self.navigate.emit("notifications", {})); n.header.addWidget(b)
        self.note_box = QVBoxLayout(); n.body.addLayout(self.note_box); R.addWidget(n); R.addStretch(1)

    def refresh_lists(self):
        if not self.isVisible() and self.mode is not None and self.ctx is None:
            return
        self._projects(); self._deadlines(); self._reminders(); self._system(); self._notes()

    def _projects(self):
        clear_layout(self.proj_box)
        ps = self.ctx.projects.list_projects()[:5]
        if not ps:
            self.proj_box.addWidget(label("No projects yet — say “create project Nav2 tuning” or open Projects.", "muted", True))
        for pr in ps:
            row = ClickRow()
            ring = RingGauge("", warn=101, crit=102, thickness=5); ring.base = ("turquoise", "primary"); ring.setFixedSize(46, 46)
            ring.set_value(pr["progress"] * 100, f"{pr['progress'] * 100:.0f}"); ring.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            col = QVBoxLayout(); col.setSpacing(0)
            nm = label(pr["name"]); nm.setStyleSheet("font-weight:700;")
            col.addWidget(nm); col.addWidget(label(f"{pr['open_tasks']} open · {pr['category']}", "muted"))
            row.lay.addWidget(ring); row.lay.addLayout(col, 1)
            row.clicked.connect(lambda pid=pr["id"]: self.navigate.emit("projects", {"project_id": pid}))
            self.proj_box.addWidget(row)

    def _deadlines(self):
        clear_layout(self.dl_box)
        ds = self.ctx.projects.deadlines(days=14)[:6]
        if not ds:
            self.dl_box.addWidget(label("Nothing due in the next two weeks 🎉", "muted"))
        now = datetime.now()
        for d in ds:
            due = parse_ts(d["due_at"]); left = (due - now).total_seconds() if due else 1e9
            col = "crit" if left < 0 else "warn" if left < 86400 else "primary"
            row = ClickRow(); row.lay.addWidget(StatusDot(col))
            v = QVBoxLayout(); v.setSpacing(0); t = label(d["title"], None, True); t.setStyleSheet("font-weight:600;")
            v.addWidget(t); v.addWidget(label(f"{d['project'] or 'no project'} · {d['type']}", "muted", True))
            row.lay.addLayout(v, 1)
            pill = Pill(human(d["due_at"]) if left >= 0 else "overdue", col); row.lay.addWidget(pill)
            row.clicked.connect(lambda dd=d: self._deadline_clicked(dd))
            self.dl_box.addWidget(row)

    def _deadline_clicked(self, d):
        if d["type"] == "task":
            t = self.ctx.projects.get_task(d["id"])
            dlg = TaskDialog(self.ctx.projects.list_projects(), t, parent=self.window())
            if dlg.exec():
                self.ctx.projects.update_task(t["id"], **dlg.values())
        else:
            self.navigate.emit("projects", {})

    def _reminders(self):
        clear_layout(self.rem_box)
        pr = self.ctx.productivity
        for kind, ic, name in (("water", "droplet", "Drink water"), ("break", "coffee", "Take a break"), ("stretch", "focus", "Stretch")):
            if not self.ctx.cfg.get(f"productivity.{kind}_enabled", True):
                continue
            row = ClickRow(); lbl = QFrameIcon(ic)
            row.lay.addWidget(lbl)
            row.lay.addWidget(label(f"{name} — in {pr.minutes_until(kind)} min", None, True), 1)
            done = button("", "check", "ghost", "Done just now (reset timer)"); done.clicked.connect(lambda _=False, k=kind: (pr.reset(k), self._reminders()))
            snz = button("", "clock", "ghost", "Postpone 10 minutes"); snz.clicked.connect(lambda _=False, k=kind: (pr.snooze(k, 10), self._reminders()))
            row.lay.addWidget(done); row.lay.addWidget(snz); row.clicked.connect(lambda: self.navigate.emit("reminders", {}))
            self.rem_box.addWidget(row)
        for r in [x for x in self.ctx.productivity.list_reminders() if x["enabled"]][:3]:
            row = ClickRow(); row.lay.addWidget(QFrameIcon("reminders"))
            row.lay.addWidget(label(f"{r['title']} — {human(r['due_at'])}", None, True), 1)
            row.clicked.connect(lambda rr=r, w=row: self._reminder_menu(rr, w))
            self.rem_box.addWidget(row)
        f = ClickRow(); f.lay.addWidget(QFrameIcon("focus"))
        on = pr.focus_active
        f.lay.addWidget(label("Focus mode: " + (f"on until {pr.focus_until:%H:%M}" if on else "off"), None, True), 1)
        fb = button("Stop" if on else "Start", None, "danger" if on else "success"); fb.clicked.connect(lambda: (pr.stop_focus() if on else pr.start_focus(), self._reminders()))
        f.lay.addWidget(fb); self.rem_box.addWidget(f)

    def _reminder_menu(self, r, widget):
        from datetime import timedelta
        m = QMenu(self)
        base = lambda mins: datetime.now() + timedelta(minutes=mins)
        for text, mins in (("Postpone 10 minutes", 10), ("Postpone 1 hour", 60), ("Postpone until tomorrow", 24 * 60)):
            m.addAction(text, lambda mm=mins: (self.ctx.productivity.update_reminder(r["id"], due_at=base(mm).isoformat(sep=" ", timespec="seconds")), self._reminders()))
        m.addSeparator()
        m.addAction("Dismiss (disable)", lambda: (self.ctx.productivity.update_reminder(r["id"], enabled=0), self._reminders()))
        m.addAction("Open reminders", lambda: self.navigate.emit("reminders", {}))
        m.exec(widget.mapToGlobal(widget.rect().bottomLeft()))

    def _system(self):
        clear_layout(self.sys_box)
        s = self.ctx.monitor.latest
        if not s:
            self.sys_box.addWidget(label("Reading sensors…", "muted")); return
        rows = [("clock", f"Uptime {fmt_dur(s['uptime'])}", "power"),
                ("battery", (f"Battery {s['battery']['percent']:.0f}% · " + ("charging" if s["battery"]["charging"] else "on battery")) if s["battery"] else "No battery · AC power", "power"),
                ("wifi", "Online" if s["net"]["online"] else "Offline — everything still works locally", "power")]
        st = self.ctx.productivity.today_stats()
        rows.append(("focus", f"Active today {fmt_dur(st['active_seconds'])} · {st['tasks_done']} task(s) done", "reports"))
        v = self.ctx.vault
        rows.append(("vault", "Vault " + ("unlocked" if v.unlocked else "locked 🔒" if v.exists() else "not set up"), "vault"))
        for ic, text, page in rows:
            row = ClickRow(); row.lay.addWidget(QFrameIcon(ic)); row.lay.addWidget(label(text, None, True), 1)
            if page == "vault":
                row.clicked.connect(lambda: self.navigate.emit("vault", {"authenticate": True}))
            elif page == "power":
                row.clicked.connect(lambda: self.open_detail.emit("power"))
            else:
                row.clicked.connect(lambda p=page: self.navigate.emit(p, {}))
            self.sys_box.addWidget(row)

    def _notes(self):
        clear_layout(self.note_box)
        hist = self.ctx.notifier.history(4)
        if not hist:
            self.note_box.addWidget(label("No notifications yet.", "muted"))
        for n in hist:
            row = ClickRow(); row.lay.addWidget(StatusDot({"critical": "crit", "warning": "warn", "reminder": "magenta", "success": "ok"}.get(n["level"], "primary")))
            v = QVBoxLayout(); v.setSpacing(0); t = label(n["title"]); t.setStyleSheet("font-weight:600;" if n["status"] == "new" else "")
            v.addWidget(t); v.addWidget(label(n["ts"][5:16], "muted")); row.lay.addLayout(v, 1)
            row.clicked.connect(lambda: self.navigate.emit("notifications", {}))
            self.note_box.addWidget(row)

    # live data ---------------------------------------------------------------
    def _on_event(self, topic, p):
        if topic == "monitor.sample" and self.isVisible():
            self.on_sample(p)
        elif topic in ("project.changed", "reminder.changed", "notify.changed", "vault.changed", "focus.changed", "calendar.changed") and self.isVisible():
            QTimer.singleShot(0, self.refresh_lists)

    def on_sample(self, s):
        c = s["cpu"]
        self.cpu_g.set_value(c["usage"])
        self.cpu_freq.setText(f"{(c['freq'] or 0) / 1000:.2f} GHz"); self.cpu_load.setText("Load " + " / ".join(f"{x:.1f}" for x in c["load"]))
        self.cpu_cores.setText(f"{c['cores']} cores · {c['threads']} threads")
        self.cpu_spark.set_series([("CPU", "primary", [v for _, v in self.ctx.monitor.series(lambda x: x["cpu"]["usage"], 120)])])
        g = s.get("gpu")
        if g:
            self.gpu_g.set_value(g.get("usage"), None if g.get("usage") is not None else "n/a")
            self.gpu_name.setText(g["name"])
            self.gpu_mem.setText(f"VRAM {fmt_bytes(g['mem_used'])} / {fmt_bytes(g['mem_total'])}" if g.get("mem_total") else "")
            self.gpu_note.setText(self.ctx.monitor.gpu.note)
        else:
            self.gpu_g.set_value(None, "n/a"); self.gpu_name.setText("No GPU telemetry"); self.gpu_mem.setText(""); self.gpu_note.setText(self.ctx.monitor.gpu.note)
        ct = c["temp"]; gt = (g or {}).get("temp")
        self.t_cpu.set_value(ct, None if ct is not None else "n/a"); self.t_gpu.set_value(gt, None if gt is not None else "n/a")
        self.temp_note.setText("Click for temperature history" if ct is not None or gt is not None else "No temperature sensors exposed by this system")
        self.ram_bar.set(s["ram"]["percent"], f"{fmt_bytes(s['ram']['used'])} / {fmt_bytes(s['ram']['total'])}")
        self.swap_bar.set(s["swap"]["percent"], f"{fmt_bytes(s['swap']['used'])} / {fmt_bytes(s['swap']['total'])}" if s["swap"]["total"] else "none")
        keys = [d["mount"] for d in s["disks"]][:3]
        if keys != list(self.disk_bars):
            clear_layout(self.disk_box); self.disk_bars = {}
            for d in s["disks"][:3]:
                b = BarMeter(d["mount"], *self._th("disk")); self.disk_bars[d["mount"]] = b; self.disk_box.addWidget(b)
        for d in s["disks"][:3]:
            self.disk_bars[d["mount"]].set(d["percent"], f"{fmt_bytes(d['free'])} free of {fmt_bytes(d['total'])}")

    def set_status(self, online: bool, model: str | None, state: str, prov: str = "Ollama", nokey: bool = False):
        self.dot.set("ok" if online and model else "warn" if online or nokey else "muted")
        self.status.setText((f"{prov} · {model}" if model else f"{prov} online — no model") if online else
                            (f"{prov}: add your API key in Settings → AI model" if nokey else f"{prov} offline · local commands active"))
        self.pill.set(state, {"thinking": "violet", "speaking": "primary", "listening": "turquoise"}.get(state, "primary"))


def QFrameIcon(name, color="primary", size=20):
    from .. import icons
    l = label()
    l.setPixmap(icons.pixmap(name, theme.p[color], size)); l.setFixedWidth(size + 4)
    return l
