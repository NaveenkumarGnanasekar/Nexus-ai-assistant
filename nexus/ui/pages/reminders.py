"""Reminder centre: water/break/stretch, focus mode, work session, custom reminders and calendar."""
from __future__ import annotations

from datetime import datetime, timedelta

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QFileDialog, QGridLayout, QHBoxLayout, QHeaderView, QListWidget, QMessageBox, QSpinBox, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget, QScrollArea)

from ...core.db import parse_ts
from ...services.dateparse import human
from ..dialogs import EventDialog, ReminderDialog
from ..widgets import Card, RingGauge, Switch, button, fmt_dur, label

BUILTIN = [("water", "droplet", "Water", ("cyan", "primary")), ("break", "coffee", "Break", ("magenta", "violet")),
           ("stretch", "focus", "Stretch", ("turquoise", "primary"))]


class RemindersPage(QWidget):
    def __init__(self, ctx, bridge, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        outer = QVBoxLayout(self); outer.setContentsMargins(0, 0, 0, 0)
        sc = QScrollArea(); sc.setWidgetResizable(True); outer.addWidget(sc)
        inner = QWidget(); sc.setWidget(inner)
        lay = QVBoxLayout(inner); lay.setContentsMargins(2, 2, 10, 10); lay.setSpacing(14)
        row = QHBoxLayout(); row.setSpacing(14); self.rings = {}; self.spins = {}
        for kind, ic, name, acc in BUILTIN:
            c = Card(f"{name} reminders", ic, acc)
            sw = Switch(ctx.cfg.get(f"productivity.{kind}_enabled", True)); sw.toggled.connect(lambda v, k=kind: ctx.cfg.set(f"productivity.{k}_enabled", v))
            c.header.addWidget(sw)
            ring = RingGauge("until next", warn=101, crit=102); ring.base = acc; ring.setFixedSize(130, 140); self.rings[kind] = ring
            sp = QSpinBox(); sp.setRange(5, 480); sp.setSuffix(" min"); sp.setValue(ctx.cfg.get(f"productivity.{kind}_minutes", 60))
            sp.valueChanged.connect(lambda v, k=kind: ctx.cfg.set(f"productivity.{k}_minutes", v)); self.spins[kind] = sp
            hl = QHBoxLayout(); hl.addWidget(ring); v = QVBoxLayout(); v.addWidget(label("Remind every (active time)", "muted")); v.addWidget(sp)
            b1 = button("Remind me now", "bolt", "primary"); b1.clicked.connect(lambda _=False, k=kind: ctx.productivity.remind_now(k))
            b2 = button("I just did it", "check", None); b2.clicked.connect(lambda _=False, k=kind: (ctx.productivity.reset(k), self.tick()))
            v.addWidget(b1); v.addWidget(b2); hl.addLayout(v, 1); c.body.addLayout(hl)
            row.addWidget(c)
        lay.addLayout(row)
        row2 = QHBoxLayout(); row2.setSpacing(14)
        fc = Card("Focus mode", "focus", ("violet", "magenta"))
        self.focus_lbl = label("", wrap=True)
        self.focus_min = QSpinBox(); self.focus_min.setRange(5, 240); self.focus_min.setSuffix(" min"); self.focus_min.setValue(ctx.cfg.get("productivity.focus_minutes", 50))
        self.focus_min.valueChanged.connect(lambda v: ctx.cfg.set("productivity.focus_minutes", v))
        self.focus_btn = button("Start focus", "focus", "magic"); self.focus_btn.clicked.connect(self._toggle_focus)
        fc.body.addWidget(label("Mutes non-critical notifications so you can concentrate. Critical system alerts still appear.", "muted", True))
        fr = QHBoxLayout(); fr.addWidget(self.focus_min); fr.addWidget(self.focus_btn); fc.body.addLayout(fr); fc.body.addWidget(self.focus_lbl)
        row2.addWidget(fc)
        sc2 = Card("Today's work session", "clock", ("primary", "cyan"))
        self.session = label("", wrap=True); sc2.body.addWidget(self.session); row2.addWidget(sc2)
        lay.addLayout(row2)
        cc = Card("Custom reminders", "reminders", ("magenta", "warn"))
        bar = QHBoxLayout()
        for text, ic, fn, var in (("New", "plus", self.add, "primary"), ("Edit", "edit", self.edit, None), ("Delete", "trash", self.delete, "ghost")):
            b = button(text, ic, var); b.clicked.connect(fn); bar.addWidget(b)
        bar.addStretch(1); cc.body.addLayout(bar)
        self.tbl = QTableWidget(0, 4); self.tbl.setHorizontalHeaderLabels(["On", "Reminder", "Next", "Repeat"])
        self.tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch); self.tbl.verticalHeader().setVisible(False)
        self.tbl.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows); self.tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl.setMinimumHeight(180); self.tbl.itemChanged.connect(self._toggled); self.tbl.cellDoubleClicked.connect(lambda *_: self.edit())
        cc.body.addWidget(self.tbl); lay.addWidget(cc)
        cal = Card("Calendar (offline)", "calendar", ("cyan", "violet"))
        bar = QHBoxLayout()
        for text, ic, fn, var in (("Add event", "plus", self.add_event, "primary"), ("Import .ics", "download", self.import_ics, None), ("Delete", "trash", self.del_event, "ghost")):
            b = button(text, ic, var); b.clicked.connect(fn); bar.addWidget(b)
        bar.addStretch(1); cal.body.addLayout(bar)
        self.events = QListWidget(); self.events.setMinimumHeight(140); cal.body.addWidget(self.events); lay.addWidget(cal)
        lay.addStretch(1)
        self.t = QTimer(self); self.t.setInterval(5000); self.t.timeout.connect(self.tick); self.t.start()
        bridge.event.connect(lambda t, p: self.reload() if t in ("reminder.changed", "calendar.changed", "focus.changed") and self.isVisible() else None)
        self.reload()

    def showEvent(self, e):
        self.reload(); super().showEvent(e)

    def tick(self):
        pr = self.ctx.productivity
        for kind in self.rings:
            interval = self.ctx.cfg.get(f"productivity.{kind}_minutes", 60) * 60
            self.rings[kind].set_value(100 * (1 - min(1, pr.since[kind] / interval)), f"{pr.minutes_until(kind)}m")
        st = pr.today_stats()
        idle = "" if st["idle_supported"] else "\n(Idle detection unavailable — install xprintidle; active time assumes you are at the keyboard.)"
        self.session.setText(f"Active today: **{fmt_dur(st['active_seconds'])}** · sessions {st['sessions']} · longest {fmt_dur(st['longest_session'])}\n\n"
                             f"💧 water {st['water']} · ☕ breaks {st['breaks']} · 🧘 stretches {st['stretches']} · ✅ tasks done {st['tasks_done']}" + idle)
        self.session.setTextFormat(Qt.TextFormat.MarkdownText)
        on = pr.focus_active
        self.focus_btn.setText("Stop focus" if on else "Start focus")
        self.focus_lbl.setText(f"Focus active until {pr.focus_until:%H:%M}" if on else "Focus mode is off.")

    def _toggle_focus(self):
        pr = self.ctx.productivity
        pr.stop_focus() if pr.focus_active else pr.start_focus(self.focus_min.value())
        self.tick()

    def reload(self):
        self.tick()
        self._rem = self.ctx.productivity.list_reminders()
        self.tbl.blockSignals(True); self.tbl.setRowCount(len(self._rem))
        for r, x in enumerate(self._rem):
            c = QTableWidgetItem(); c.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            c.setCheckState(Qt.CheckState.Checked if x["enabled"] else Qt.CheckState.Unchecked); self.tbl.setItem(r, 0, c)
            rep = f"every {x['repeat_minutes']} min" if x["repeat_minutes"] else (f"daily at {x['at_time']}" if x["at_time"] else "once")
            for i, v in enumerate((x["title"], human(x["due_at"]) if x["due_at"] else "—", rep), 1):
                self.tbl.setItem(r, i, QTableWidgetItem(v))
        self.tbl.blockSignals(False)
        self._ev = self.ctx.calendar.next_days(30)
        self.events.clear()
        for e in self._ev:
            self.events.addItem(f"{e['start'][:16]}   {e['title']}" + (f"  —  {e['notes']}" if e["notes"] else ""))

    def _toggled(self, item):
        if item.column() == 0:
            self.ctx.productivity.update_reminder(self._rem[item.row()]["id"], enabled=int(item.checkState() == Qt.CheckState.Checked))

    def add(self):
        d = ReminderDialog(parent=self)
        if d.exec():
            v = d.values(); self.ctx.productivity.add_reminder(v["title"], v["due"], v["message"], v["repeat_minutes"])

    def edit(self):
        r = self.tbl.currentRow()
        if r < 0:
            return
        x = self._rem[r]; d = ReminderDialog(x, self)
        if d.exec():
            v = d.values()
            self.ctx.productivity.update_reminder(x["id"], title=v["title"], message=v["message"], repeat_minutes=v["repeat_minutes"],
                                                  due_at=v["due"].isoformat(sep=" ", timespec="seconds"), enabled=1)

    def delete(self):
        r = self.tbl.currentRow()
        if r >= 0:
            self.ctx.productivity.delete_reminder(self._rem[r]["id"])

    def add_event(self):
        d = EventDialog(self)
        if d.exec():
            t, w, n = d.values(); self.ctx.calendar.add(t, w, None, n)

    def del_event(self):
        r = self.events.currentRow()
        if r >= 0:
            self.ctx.calendar.delete(self._ev[r]["id"])

    def import_ics(self):
        f, _ = QFileDialog.getOpenFileName(self, "Import calendar", "", "Calendar (*.ics)")
        if f:
            n = self.ctx.calendar.import_ics(f); QMessageBox.information(self, "Calendar", f"Imported {n} event(s).")
