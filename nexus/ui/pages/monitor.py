"""Live hardware detail panels (CPU / GPU / temperature / memory / storage / power / processes)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QTableWidget,
                               QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from ..core import bg
from ..theme import theme
from ..widgets import BarMeter, LineChart, RingGauge, button, clear_layout, fmt_bytes, fmt_dur, label

TITLES = {"cpu": "CPU", "gpu": "GPU", "temp": "Temperatures", "ram": "Memory", "disk": "Storage", "power": "Power and network",
          "procs": "Processes"}


def table(headers, stretch=0):
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().setVisible(False)
    t.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    t.setAlternatingRowColors(True)
    t.horizontalHeader().setSectionResizeMode(stretch, QHeaderView.ResizeMode.Stretch)
    return t


def fill(t: QTableWidget, rows):
    t.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            it = QTableWidgetItem(str(v))
            if c > 0 and isinstance(v, str) and v.replace(".", "").replace("%", "").strip().isdigit():
                it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            t.setItem(r, c, it)


class DetailPanel(QWidget):
    def __init__(self, ctx, bridge, kind, parent=None):
        super().__init__(parent)
        self.ctx, self.kind = ctx, kind
        self.v: dict[str, QLabel] = {}
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(6, 6, 6, 6)
        self.lay.setSpacing(10)
        getattr(self, f"_build_{kind}")()
        bridge.event.connect(lambda t, p: self.refresh(p) if t == "monitor.sample" and self.isVisible() else None)

    def showEvent(self, e):
        self.refresh()
        super().showEvent(e)

    def refresh(self, s=None):
        s = s or self.ctx.monitor.latest
        if s:
            getattr(self, f"_upd_{self.kind}")(s)

    # helpers -------------------------------------------------------------
    def _kv(self, keys, cols=2) -> QGridLayout:
        g = QGridLayout(); g.setHorizontalSpacing(24); g.setVerticalSpacing(6)
        for i, k in enumerate(keys):
            cap = label(k, "muted"); val = label("—"); val.setStyleSheet("font-weight:700;")
            self.v[k] = val
            g.addWidget(cap, i // cols, (i % cols) * 2); g.addWidget(val, i // cols, (i % cols) * 2 + 1)
        return g

    def _frame_combo(self, extra=()):
        c = QComboBox()
        for name, sec in (("Last minute", 60), ("Last 5 minutes", 300), ("Last 30 minutes", 1800), *extra):
            c.addItem(name, sec)
        c.setCurrentIndex(1)
        c.currentIndexChanged.connect(lambda *_: self.refresh())
        return c

    def _secs(self):
        return self.frame.currentData()

    def _th(self, key):
        t = self.ctx.cfg.get(f"monitor.thresholds.{key}", {"warn": 80, "crit": 90})
        return t["warn"], t["crit"]

    # CPU -----------------------------------------------------------------
    def _build_cpu(self):
        top = QHBoxLayout()
        self.g = RingGauge("Usage", warn=self._th("cpu_usage")[0] - 10, crit=self._th("cpu_usage")[1]); self.g.setFixedSize(150, 160)
        top.addWidget(self.g)
        top.addLayout(self._kv(["Frequency", "Load 1 / 5 / 15 min", "Cores / threads", "Temperature", "Processes"]), 1)
        self.frame = self._frame_combo()
        top.addWidget(self.frame, 0, Qt.AlignmentFlag.AlignTop)
        self.lay.addLayout(top)
        self.chart = LineChart("%"); self.chart.setMinimumHeight(170); self.lay.addWidget(self.chart, 1)
        self.lay.addWidget(label("Per-core usage", "h2"))
        self.cores = QGridLayout(); self.core_bars: list[BarMeter] = []
        self.lay.addLayout(self.cores)

    def _upd_cpu(self, s):
        c = s["cpu"]
        self.g.set_value(c["usage"])
        self.v["Frequency"].setText(f"{(c['freq'] or 0) / 1000:.2f} GHz" + (f" (max {(c['freq_max'] or 0) / 1000:.2f})" if c["freq_max"] else ""))
        self.v["Load 1 / 5 / 15 min"].setText(" / ".join(f"{x:.2f}" for x in c["load"]))
        self.v["Cores / threads"].setText(f"{c['cores']} / {c['threads']}")
        self.v["Temperature"].setText(f"{c['temp']:.0f} °C" if c["temp"] is not None else "sensor unavailable")
        self.v["Processes"].setText(str(s["proc_count"]))
        self.chart.set_series([("CPU", "primary", [v for _, v in self.ctx.monitor.series(lambda x: x["cpu"]["usage"], self._secs())])])
        if len(self.core_bars) != len(c["per_core"]):
            clear_layout(self.cores); self.core_bars = []
            for i in range(len(c["per_core"])):
                b = BarMeter(f"Core {i}", 80, 95); self.core_bars.append(b); self.cores.addWidget(b, i // 2, i % 2)
        for b, v in zip(self.core_bars, c["per_core"]):
            b.set(v, f"{v:.0f}%")

    # GPU -----------------------------------------------------------------
    def _build_gpu(self):
        self.note = label("", "muted", True); self.lay.addWidget(self.note)
        top = QHBoxLayout()
        self.g = RingGauge("Usage", warn=85, crit=97); self.g.setFixedSize(150, 160)
        self.gt = RingGauge("Temp", "°C", *self._th("gpu_temp"), maximum=110); self.gt.setFixedSize(150, 160)
        top.addWidget(self.g); top.addWidget(self.gt)
        top.addLayout(self._kv(["Model", "Memory", "Power draw", "Clock", "Vendor"], 1), 1)
        self.lay.addLayout(top)
        self.frame = self._frame_combo(); self.lay.addWidget(self.frame, 0, Qt.AlignmentFlag.AlignRight)
        self.chart = LineChart("%"); self.chart.setMinimumHeight(170); self.lay.addWidget(self.chart, 1)
        self.mem = BarMeter("GPU memory", *self._th("gpu_mem")); self.lay.addWidget(self.mem)

    def _upd_gpu(self, s):
        g = s.get("gpu")
        self.note.setText("" if g else (self.ctx.monitor.gpu.note or "No GPU detected."))
        self.note.setVisible(bool(self.note.text()) or not g)
        if not g:
            return
        if self.ctx.monitor.gpu.note:
            self.note.setText(self.ctx.monitor.gpu.note); self.note.setVisible(True)
        self.g.set_value(g.get("usage"), None if g.get("usage") is not None else "n/a")
        self.gt.set_value(g.get("temp"), None if g.get("temp") is not None else "n/a")
        self.v["Model"].setText(g["name"]); self.v["Vendor"].setText(g["vendor"])
        mt = g.get("mem_total") or 0
        self.v["Memory"].setText(f"{fmt_bytes(g['mem_used'])} / {fmt_bytes(mt)}" if mt else "n/a")
        self.v["Power draw"].setText(f"{g['power']:.0f} W" if g.get("power") else "n/a")
        self.v["Clock"].setText(f"{g['clock']:.0f} MHz" if g.get("clock") else "n/a")
        if mt:
            self.mem.set(100 * g["mem_used"] / mt, f"{fmt_bytes(g['mem_used'])} / {fmt_bytes(mt)}")
        self.chart.set_series([("GPU", "violet", [v for _, v in self.ctx.monitor.series(lambda x: (x["gpu"] or {}).get("usage"), self._secs())]),
                               ("Temp", "magenta", [v for _, v in self.ctx.monitor.series(lambda x: (x["gpu"] or {}).get("temp"), self._secs())])])

    # temperatures -----------------------------------------------------------
    def _build_temp(self):
        top = QHBoxLayout()
        self.gc = RingGauge("CPU", "°C", *self._th("cpu_temp"), maximum=110); self.gc.setFixedSize(150, 160)
        self.gg = RingGauge("GPU", "°C", *self._th("gpu_temp"), maximum=110); self.gg.setFixedSize(150, 160)
        top.addWidget(self.gc); top.addWidget(self.gg)
        top.addLayout(self._kv(["CPU now", "CPU peak (window)", "GPU now", "GPU peak (window)", "Warn / critical (CPU)"], 1), 1)
        self.frame = self._frame_combo((("Last 24 hours (stored)", -24),))
        top.addWidget(self.frame, 0, Qt.AlignmentFlag.AlignTop)
        self.lay.addLayout(top)
        self.chart = LineChart("°C", auto=True); self.chart.setMinimumHeight(200); self.lay.addWidget(self.chart, 1)
        self.lay.addWidget(label("Dotted lines show your configured warning (orange) and critical (red) limits.", "muted"))

    def _upd_temp(self, s):
        c, g = s["cpu"]["temp"], (s.get("gpu") or {}).get("temp")
        self.gc.set_value(c, None if c is not None else "n/a"); self.gg.set_value(g, None if g is not None else "n/a")
        sec = self._secs()
        if sec < 0:
            cs = [v for _, v in self.ctx.monitor.persisted("cpu_temp", -sec)]
            gs = [v for _, v in self.ctx.monitor.persisted("gpu_temp", -sec)]
        else:
            cs = [v for _, v in self.ctx.monitor.series(lambda x: x["cpu"]["temp"], sec)]
            gs = [v for _, v in self.ctx.monitor.series(lambda x: (x["gpu"] or {}).get("temp"), sec)]
        w, cr = self._th("cpu_temp")
        self.chart.thresholds = [(w, "warn"), (cr, "crit")]
        self.chart.set_series([("CPU", "primary", cs), ("GPU", "magenta", gs)])
        self.v["CPU now"].setText(f"{c:.0f} °C" if c is not None else "sensor unavailable")
        self.v["CPU peak (window)"].setText(f"{max(cs):.0f} °C" if cs else "—")
        self.v["GPU now"].setText(f"{g:.0f} °C" if g is not None else "n/a")
        self.v["GPU peak (window)"].setText(f"{max(gs):.0f} °C" if gs else "—")
        self.v["Warn / critical (CPU)"].setText(f"{w} / {cr} °C")

    # memory -------------------------------------------------------------
    def _build_ram(self):
        top = QHBoxLayout()
        self.g = RingGauge("RAM", *self._th("ram")); self.g.setFixedSize(150, 160); top.addWidget(self.g)
        self.gs = RingGauge("Swap", *self._th("swap")); self.gs.setFixedSize(150, 160); top.addWidget(self.gs)
        top.addLayout(self._kv(["Used", "Available", "Total", "Swap used"], 1), 1)
        self.frame = self._frame_combo(); top.addWidget(self.frame, 0, Qt.AlignmentFlag.AlignTop)
        self.lay.addLayout(top)
        self.chart = LineChart("%"); self.chart.setMinimumHeight(150); self.lay.addWidget(self.chart, 1)
        self.lay.addWidget(label("Top memory consumers", "h2"))
        self.tbl = table(["Process", "PID", "Memory %", "CPU %"]); self.tbl.setMaximumHeight(210); self.lay.addWidget(self.tbl)

    def _upd_ram(self, s):
        r, w = s["ram"], s["swap"]
        self.g.set_value(r["percent"]); self.gs.set_value(w["percent"] if w["total"] else None, None if w["total"] else "no swap")
        self.v["Used"].setText(fmt_bytes(r["used"])); self.v["Available"].setText(fmt_bytes(r["available"])); self.v["Total"].setText(fmt_bytes(r["total"]))
        self.v["Swap used"].setText(f"{fmt_bytes(w['used'])} / {fmt_bytes(w['total'])}" if w["total"] else "none")
        self.chart.set_series([("RAM", "primary", [v for _, v in self.ctx.monitor.series(lambda x: x["ram"]["percent"], self._secs())]),
                               ("Swap", "magenta", [v for _, v in self.ctx.monitor.series(lambda x: x["swap"]["percent"], self._secs())])])
        top = sorted(s["procs"], key=lambda p: -p["mem"])[:7]
        fill(self.tbl, [(p["name"], p["pid"], f"{p['mem']:.1f}", f"{p['cpu']:.0f}") for p in top])

    # storage ------------------------------------------------------------
    def _build_disk(self):
        self.bars_box = QVBoxLayout(); self.lay.addLayout(self.bars_box); self.bars: dict[str, BarMeter] = {}
        row = QHBoxLayout()
        self.hbtn = button("Check drive health", "disk", "primary"); self.hbtn.clicked.connect(self._health)
        row.addWidget(self.hbtn); row.addStretch(1); self.lay.addLayout(row)
        self.htbl = table(["Drive", "Status", "Details"], 2); self.htbl.setMaximumHeight(160); self.lay.addWidget(self.htbl)
        self.lay.addWidget(label("Drive health uses SMART via smartctl (sudo apt install smartmontools). Without permission NEXUS reports it as unsupported rather than guessing.", "muted", True))
        self.lay.addStretch(1)

    def _upd_disk(self, s):
        keys = [d["mount"] for d in s["disks"]]
        if keys != list(self.bars):
            clear_layout(self.bars_box); self.bars = {}
            for d in s["disks"]:
                b = BarMeter(d["mount"], *self._th("disk")); self.bars[d["mount"]] = b; self.bars_box.addWidget(b)
        for d in s["disks"]:
            self.bars[d["mount"]].set(d["percent"], f"{fmt_bytes(d['used'])} of {fmt_bytes(d['total'])} · {fmt_bytes(d['free'])} free · {d['fstype']}",
                                      f"{d['mount']}  ({d['device']})")

    def _health(self):
        self.hbtn.setEnabled(False); self.hbtn.setText("Checking…")
        def done(rows):
            self.hbtn.setEnabled(True); self.hbtn.setText("Check drive health")
            if isinstance(rows, Exception):
                rows = [{"device": "-", "status": "error", "detail": str(rows)}]
            fill(self.htbl, [(r["device"], r["status"], r["detail"]) for r in rows] or [("-", "none", "No block devices found")])
        bg(self.ctx.monitor.drive_health, done)

    # power / network -------------------------------------------------------
    def _build_power(self):
        top = QHBoxLayout()
        self.g = RingGauge("Battery", warn=20, crit=10, low=True); self.g.setFixedSize(150, 160); top.addWidget(self.g)
        top.addLayout(self._kv(["Status", "Time remaining", "Uptime", "Internet", "Download", "Upload"], 1), 1)
        self.lay.addLayout(top)
        self.chart = LineChart("KB/s", auto=True); self.chart.setMinimumHeight(170); self.lay.addWidget(self.chart, 1)

    def _upd_power(self, s):
        b = s["battery"]
        self.g.set_value(b["percent"] if b else None, None if b else "AC")
        self.v["Status"].setText(("Charging" if b["charging"] else "On battery") if b else "No battery (desktop / AC)")
        self.v["Time remaining"].setText(fmt_dur(b["secs_left"]) if b and b["secs_left"] else "—")
        self.v["Uptime"].setText(fmt_dur(s["uptime"]))
        self.v["Internet"].setText("online ✓" if s["net"]["online"] else "offline — NEXUS works fully offline")
        self.v["Download"].setText(fmt_bytes(s["net"]["down_bps"]) + "/s"); self.v["Upload"].setText(fmt_bytes(s["net"]["up_bps"]) + "/s")
        self.chart.set_series([("Down", "cyan", [v / 1024 for _, v in self.ctx.monitor.series(lambda x: x["net"]["down_bps"], 300)]),
                               ("Up", "magenta", [v / 1024 for _, v in self.ctx.monitor.series(lambda x: x["net"]["up_bps"], 300)])])

    # processes ----------------------------------------------------------
    def _build_procs(self):
        self.lay.addWidget(label("Busiest processes", "h2"))
        self.tbl = table(["Process", "PID", "CPU %", "Memory %"]); self.lay.addWidget(self.tbl, 1)
        row = QHBoxLayout(); row.addWidget(label("Your background applications", "h2")); row.addStretch(1)
        b = button("Refresh", "refresh", "ghost"); b.clicked.connect(self._bgapps); row.addWidget(b)
        self.lay.addLayout(row)
        self.tbl2 = table(["Application", "PID", "Memory %"]); self.lay.addWidget(self.tbl2, 1)

    def _upd_procs(self, s):
        fill(self.tbl, [(p["name"], p["pid"], f"{p['cpu']:.0f}", f"{p['mem']:.1f}") for p in s["procs"]])
        if self.tbl2.rowCount() == 0:
            self._bgapps()

    def _bgapps(self):
        bg(self.ctx.automation.background_apps,
           lambda rows: fill(self.tbl2, [(r["name"], r["pid"], f"{r['mem']:.1f}") for r in rows]) if not isinstance(rows, Exception) else None)


class DetailDialog(QDialog):
    def __init__(self, ctx, bridge, kind, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"{TITLES.get(kind, kind)} — live details")
        self.resize(780, 640)
        lay = QVBoxLayout(self); lay.setContentsMargins(18, 16, 18, 14)
        lay.addWidget(label(TITLES.get(kind, kind), "title"))
        lay.addWidget(DetailPanel(ctx, bridge, kind), 1)


class MonitorPage(QWidget):
    def __init__(self, ctx, bridge, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        for k in ("cpu", "gpu", "temp", "ram", "disk", "power", "procs"):
            self.tabs.addTab(DetailPanel(ctx, bridge, k), TITLES[k])
        lay.addWidget(self.tabs)

    def show_kind(self, kind):
        keys = ["cpu", "gpu", "temp", "ram", "disk", "power", "procs"]
        if kind in keys:
            self.tabs.setCurrentIndex(keys.index(kind))
