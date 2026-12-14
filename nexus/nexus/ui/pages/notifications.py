"""Notification history with acknowledge / postpone / dismiss."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QHeaderView, QMenu, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..dialogs import TextDialog
from ..theme import theme
from ..widgets import Card, button, label

ICON = {"critical": "🔴", "warning": "🟠", "reminder": "🔔", "success": "🟢", "info": "🔵"}


class NotificationsPage(QWidget):
    def __init__(self, ctx, bridge, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0)
        card = Card("Notification history", "notifications", ("violet", "primary"))
        bar = QHBoxLayout()
        self.level = QComboBox(); self.level.addItem("All levels", None)
        for lv in ("critical", "warning", "reminder", "success", "info"):
            self.level.addItem(lv.capitalize(), lv)
        self.status = QComboBox(); self.status.addItem("Any status", None)
        for st in ("new", "ack", "postponed", "dismissed"):
            self.status.addItem(st, st)
        for c in (self.level, self.status):
            c.currentIndexChanged.connect(self.reload); bar.addWidget(c)
        bar.addStretch(1)
        for text, ic, fn, var in (("Acknowledge", "check", lambda: self.act("ack"), "success"), ("Postpone 10 min", "clock", lambda: self.act("postpone"), None),
                                  ("Dismiss", "x", lambda: self.act("dismiss"), None), ("Mark all read", "check", self.read_all, "ghost"),
                                  ("Clear history", "trash", self.clear, "ghost")):
            b = button(text, ic, var); b.clicked.connect(fn); bar.addWidget(b)
        card.body.addLayout(bar)
        self.tbl = QTableWidget(0, 5); self.tbl.setHorizontalHeaderLabels(["", "Time", "Notification", "Kind", "Status"])
        self.tbl.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl.verticalHeader().setVisible(False); self.tbl.setAlternatingRowColors(True)
        self.tbl.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows); self.tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl.cellDoubleClicked.connect(self.details)
        card.body.addWidget(self.tbl, 1)
        lay.addWidget(card)
        bridge.event.connect(lambda t, p: self.reload() if t == "notify.changed" and self.isVisible() else None)
        self.reload()

    def showEvent(self, e):
        self.reload(); super().showEvent(e)

    def reload(self, *_):
        self.rows = self.ctx.notifier.history(300, self.level.currentData(), self.status.currentData())
        self.tbl.setRowCount(len(self.rows))
        for r, n in enumerate(self.rows):
            vals = (ICON.get(n["level"], "•"), n["ts"][5:16], n["title"], n["kind"], n["status"] + (" (muted)" if n["silent"] else ""))
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if n["status"] == "new" and c == 2:
                    f = it.font(); f.setBold(True); it.setFont(f)
                if n["level"] == "critical" and c == 2:
                    it.setForeground(QColor(theme.p["crit"]))
                self.tbl.setItem(r, c, it)

    def _sel(self):
        r = self.tbl.currentRow()
        return self.rows[r] if 0 <= r < len(self.rows) else None

    def act(self, action):
        n = self._sel()
        if n:
            self.ctx.notifier.act(n["id"], action, 10 if action == "postpone" else None)

    def details(self, row, _col):
        n = self.rows[row]
        TextDialog(n["title"], f"**{n['level'].upper()}** · {n['ts']}\n\n{n['body']}".replace("\n•", "\n- •"), parent=self).exec()

    def read_all(self):
        self.ctx.notifier.mark_all_read()

    def clear(self):
        self.ctx.notifier.clear()
