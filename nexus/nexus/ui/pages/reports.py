"""Reports: briefing, daily, weekly, performance, application usage, routines."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QListWidget, QTextBrowser, QVBoxLayout, QWidget

from ...core.config import user_dir
from ..core import bg
from ..widgets import Card, button, label

REPORTS = [("☀ Morning briefing", "morning_briefing"), ("📅 Daily report", "daily_report"), ("🗓 Weekly report", "weekly_report"),
           ("💻 System performance", "performance_report"), ("🖥 Application usage", "app_usage_report")]


class ReportsPage(QWidget):
    def __init__(self, ctx, bridge, parent=None):
        super().__init__(parent)
        self.ctx, self.text = ctx, ""
        lay = QHBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0)
        left = QVBoxLayout(); left.addWidget(label("Reports", "h2"))
        self.list = QListWidget(); self.list.setMaximumWidth(260)
        for t, _ in REPORTS:
            self.list.addItem(t)
        for name in ctx.automation.routines():
            self.list.addItem("▶ Routine: " + name)
        self.list.currentRowChanged.connect(self.run); left.addWidget(self.list, 1); lay.addLayout(left)
        right = QVBoxLayout()
        card = Card("", "reports", ("primary", "magenta"))
        bar = QHBoxLayout(); self.title = label("Pick a report", "h2"); bar.addWidget(self.title); bar.addStretch(1)
        for text, ic, fn in (("Refresh", "refresh", lambda: self.run(self.list.currentRow())), ("Read aloud", "volume", self.speak),
                             ("Save as note", "edit", self.save_note), ("Export .md", "download", self.export)):
            b = button(text, ic, None); b.clicked.connect(fn); bar.addWidget(b)
        card.body.addLayout(bar)
        self.view = QTextBrowser(); self.view.setOpenExternalLinks(True); card.body.addWidget(self.view, 1)
        right.addWidget(card, 1); lay.addLayout(right, 1)
        bridge.event.connect(lambda t, p: self.show_text("☀ Morning briefing", p["text"]) if t == "briefing.ready" else None)

    def show_text(self, title, text):
        self.title.setText(title); self.text = text; self.view.setMarkdown(text)

    def open_report(self, idx=0):
        self.list.setCurrentRow(idx)

    def run(self, i):
        if i < 0:
            return
        if i < len(REPORTS):
            name = REPORTS[i][1]
            self.show_text(REPORTS[i][0], getattr(self.ctx.reports, name)())
        else:
            rn = list(self.ctx.automation.routines())[i - len(REPORTS)]
            self.show_text("Routine: " + rn, "_Running…_ (you may be asked to approve commands)")
            bg(lambda: self.ctx.automation.run_routine(rn), lambda r: self.show_text("Routine: " + rn, "```\n" + str(r) + "\n```"))

    def speak(self):
        self.ctx.voice.speak(self.text)

    def save_note(self):
        if self.text:
            self.ctx.automation.create_note(self.title.text(), self.text); self.ctx.rag.index_in_background()

    def export(self):
        f, _ = QFileDialog.getSaveFileName(self, "Export report", str(user_dir() / "report.md"), "Markdown (*.md)")
        if f:
            open(f, "w", encoding="utf-8").write(self.text)
