"""Memory & knowledge: inspect / edit / delete memories, conversations, indexed documents, notes."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QInputDialog, QLineEdit, QListWidget, QMessageBox,
                               QPlainTextEdit, QTabWidget, QTableWidget, QTableWidgetItem, QTextBrowser, QVBoxLayout, QWidget)

from ...core.config import user_dir
from ..core import bg
from ..dialogs import BaseDialog
from ..widgets import Card, button, label
from ...services.memory import KINDS


class EditText(BaseDialog):
    def __init__(self, title, text, kinds=None, kind=None, parent=None):
        super().__init__(title, parent, 560)
        self.kind = None
        if kinds:
            self.kind = QComboBox(); self.kind.addItems(kinds); self.kind.setCurrentText(kind or kinds[0]); self.lay.addWidget(self.kind)
        self.edit = QPlainTextEdit(text); self.edit.setMinimumHeight(220); self.lay.addWidget(self.edit)
        self.buttons()


class MemoryPage(QWidget):
    def __init__(self, ctx, bridge, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget(); lay.addWidget(self.tabs)
        self._memories(); self._convs(); self._kb(); self._notes()
        bridge.event.connect(self._ev)

    def _ev(self, t, p):
        if not self.isVisible():
            return
        if t == "memory.changed":
            self.load_mem()
        elif t in ("rag.done", "note.changed"):
            self.load_kb(); self.load_notes()

    def showEvent(self, e):
        self.load_mem(); self.load_convs(); self.load_kb(); self.load_notes(); super().showEvent(e)

    # memories ------------------------------------------------------------
    def _memories(self):
        w = QWidget(); l = QVBoxLayout(w)
        bar = QHBoxLayout()
        self.q = QLineEdit(); self.q.setPlaceholderText("Semantic search through memories…"); self.q.returnPressed.connect(self.load_mem)
        self.kind = QComboBox(); self.kind.addItem("All kinds", None)
        for k in KINDS:
            self.kind.addItem(k, k)
        self.kind.currentIndexChanged.connect(self.load_mem)
        bar.addWidget(self.q, 1); bar.addWidget(self.kind)
        for text, ic, fn, var in (("Add", "plus", self.add_mem, "primary"), ("Edit", "edit", self.edit_mem, None), ("Pin / unpin", "star", self.pin_mem, None), ("Delete", "trash", self.del_mem, "ghost")):
            b = button(text, ic, var); b.clicked.connect(fn); bar.addWidget(b)
        l.addLayout(bar)
        self.mt = QTableWidget(0, 4); self.mt.setHorizontalHeaderLabels(["Kind", "Memory", "Project", "When"])
        self.mt.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch); self.mt.verticalHeader().setVisible(False)
        self.mt.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows); self.mt.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.mt.setAlternatingRowColors(True); self.mt.setWordWrap(True); self.mt.cellDoubleClicked.connect(lambda *_: self.edit_mem())
        l.addWidget(self.mt, 1)
        l.addWidget(label("Everything NEXUS remembers is listed here — nothing is hidden. Secrets are refused automatically; use the Vault for those.", "muted", True))
        self.tabs.addTab(w, "Memories")

    def load_mem(self):
        q = self.q.text().strip()
        if q:
            self.mrows = self.ctx.memory.recall(q, k=30, min_score=0.0)
        else:
            self.mrows = self.ctx.memory.list(self.kind.currentData())
        if self.kind.currentData() and q:
            self.mrows = [m for m in self.mrows if m["kind"] == self.kind.currentData()]
        self.mt.setRowCount(len(self.mrows))
        for r, m in enumerate(self.mrows):
            for c, v in enumerate((("★ " if m["pinned"] else "") + m["kind"], m["text"], m.get("project") or "", m["ts"][:16])):
                self.mt.setItem(r, c, QTableWidgetItem(v))
        self.mt.resizeRowsToContents()

    def _msel(self):
        r = self.mt.currentRow()
        return self.mrows[r] if 0 <= r < len(self.mrows) else None

    def add_mem(self):
        d = EditText("Add memory", "", KINDS, "fact", self)
        if d.exec():
            if self.ctx.memory.add(d.edit.toPlainText(), d.kind.currentText()) is None:
                QMessageBox.warning(self, "Not stored", "Empty or looks like a secret — not stored.")

    def edit_mem(self):
        m = self._msel()
        if m:
            d = EditText("Edit memory", m["text"], KINDS, m["kind"], self)
            if d.exec():
                self.ctx.memory.update(m["id"], d.edit.toPlainText(), d.kind.currentText())

    def pin_mem(self):
        m = self._msel()
        if m:
            self.ctx.memory.update(m["id"], pinned=not m["pinned"])

    def del_mem(self):
        m = self._msel()
        if m and QMessageBox.question(self, "Forget", "Delete this memory permanently?") == QMessageBox.StandardButton.Yes:
            self.ctx.memory.delete(m["id"])

    # conversations ---------------------------------------------------------
    def _convs(self):
        w = QWidget(); l = QHBoxLayout(w)
        left = QVBoxLayout(); self.cl = QListWidget(); self.cl.currentRowChanged.connect(self._show_conv); left.addWidget(self.cl, 1)
        b = button("Delete conversation", "trash", "ghost"); b.clicked.connect(self.del_conv); left.addWidget(b)
        self.cv = QTextBrowser(); l.addLayout(left, 1); l.addWidget(self.cv, 2)
        self.tabs.addTab(w, "Conversations")

    def load_convs(self):
        self.crows = self.ctx.memory.conversations()
        self.cl.blockSignals(True); self.cl.clear()
        for c in self.crows:
            self.cl.addItem(f"{c['created_at'][5:16]}  ·  {c['title']}  ({c['n']})")
        self.cl.blockSignals(False)

    def _show_conv(self, r):
        if 0 <= r < len(self.crows):
            msgs = self.ctx.memory.messages(self.crows[r]["id"], 200)
            self.cv.setMarkdown("\n\n".join(f"**{'You' if m['role'] == 'user' else 'NEXUS'}** · {m['ts'][11:16]}\n\n{m['content']}" for m in msgs))

    def del_conv(self):
        r = self.cl.currentRow()
        if 0 <= r < len(self.crows) and QMessageBox.question(self, "Delete", "Delete this conversation?") == QMessageBox.StandardButton.Yes:
            self.ctx.memory.delete_conversation(self.crows[r]["id"]); self.load_convs(); self.cv.clear()

    # knowledge base ----------------------------------------------------
    def _kb(self):
        w = QWidget(); l = QVBoxLayout(w)
        info = Card("Local knowledge base (RAG)", "memory", ("cyan", "primary"))
        self.kb_info = label("", "muted", True); info.body.addWidget(self.kb_info)
        bar = QHBoxLayout()
        for text, ic, fn, var in (("Add folder…", "folder-open", self.add_root, "primary"), ("Remove selected", "trash", self.rm_root, None), ("Re-index now", "refresh", self.reindex, None)):
            b = button(text, ic, var); b.clicked.connect(fn); bar.addWidget(b)
        bar.addStretch(1); info.body.addLayout(bar)
        self.roots = QListWidget(); self.roots.setMaximumHeight(110); info.body.addWidget(self.roots)
        sb = QHBoxLayout(); self.kq = QLineEdit(); self.kq.setPlaceholderText("Test semantic search over your docs, code and notes…"); self.kq.returnPressed.connect(self.kb_search)
        g = button("Search", "search", "primary"); g.clicked.connect(self.kb_search); sb.addWidget(self.kq, 1); sb.addWidget(g); info.body.addLayout(sb)
        self.kres = QTextBrowser(); self.kres.setMinimumHeight(160); info.body.addWidget(self.kres)
        l.addWidget(info)
        self.src = QTableWidget(0, 2); self.src.setHorizontalHeaderLabels(["Indexed file", "Chunks"]); self.src.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.src.verticalHeader().setVisible(False); self.src.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers); l.addWidget(self.src, 1)
        self.tabs.addTab(w, "Knowledge base")

    def load_kb(self):
        c = self.ctx
        self.kb_info.setText(f"Vector store: **{c.vectors.backend_name}** · embeddings: **{c.embedder.name}** · {c.vectors.count('doc')} chunks · "
                             f"{c.vectors.count('mem')} memories indexed. Works fully offline.")
        self.kb_info.setTextFormat(Qt.TextFormat.MarkdownText)
        self.roots.clear(); [self.roots.addItem(r) for r in c.cfg.get("workspace.roots", [])]
        src = c.rag.sources()[:500]; self.src.setRowCount(len(src))
        for r, s in enumerate(src):
            self.src.setItem(r, 0, QTableWidgetItem(s["path"])); self.src.setItem(r, 1, QTableWidgetItem(str(s["chunks"])))

    def add_root(self):
        d = QFileDialog.getExistingDirectory(self, "Choose a workspace / docs folder", str(Path.home()))
        if d:
            roots = list(self.ctx.cfg.get("workspace.roots", []))
            if d not in roots:
                roots.append(d); self.ctx.cfg.set("workspace.roots", roots)
            self.reindex()

    def rm_root(self):
        it = self.roots.currentItem()
        if it:
            roots = [r for r in self.ctx.cfg.get("workspace.roots", []) if r != it.text()]; self.ctx.cfg.set("workspace.roots", roots); self.load_kb()

    def reindex(self):
        self.ctx.rag.index_in_background(force=True); self.kb_info.setText("Indexing in the background…")

    def kb_search(self):
        hits = self.ctx.rag.search(self.kq.text(), k=6, min_score=0.0)
        self.kres.setMarkdown("\n\n".join(f"**{h['meta'].get('path', '?')}**  _(score {h['score']:.2f})_\n\n```\n{h['text'][:400]}\n```" for h in hits) or "No results.")

    # notes ---------------------------------------------------------------
    def _notes(self):
        w = QWidget(); l = QHBoxLayout(w)
        left = QVBoxLayout(); self.nl = QListWidget(); self.nl.currentRowChanged.connect(self._open_note); left.addWidget(self.nl, 1)
        row = QHBoxLayout()
        for text, ic, fn, var in (("New note", "plus", self.new_note, "primary"), ("Delete", "trash", self.del_note, "ghost")):
            b = button(text, ic, var); b.clicked.connect(fn); row.addWidget(b)
        left.addLayout(row)
        right = QVBoxLayout(); self.ne = QPlainTextEdit(); right.addWidget(self.ne, 1)
        sv = button("Save note", "check", "success"); sv.clicked.connect(self.save_note); right.addWidget(sv, 0, Qt.AlignmentFlag.AlignRight)
        l.addLayout(left, 1); l.addLayout(right, 3); self.tabs.addTab(w, "Notes"); self.cur_note: Path | None = None

    def load_notes(self):
        self.nrows = self.ctx.automation.list_notes(); self.nl.blockSignals(True); self.nl.clear()
        [self.nl.addItem(p.stem) for p in self.nrows]; self.nl.blockSignals(False)

    def _open_note(self, r):
        if 0 <= r < len(self.nrows):
            self.cur_note = self.nrows[r]; self.ne.setPlainText(self.cur_note.read_text(encoding="utf-8", errors="replace"))

    def new_note(self):
        t, ok = QInputDialog.getText(self, "New note", "Title:")
        if ok and t.strip():
            self.cur_note = self.ctx.automation.create_note(t.strip(), ""); self.load_notes(); self.ne.setPlainText(self.cur_note.read_text())

    def save_note(self):
        if self.cur_note:
            self.cur_note.write_text(self.ne.toPlainText(), encoding="utf-8"); self.ctx.rag.index_in_background()

    def del_note(self):
        if self.cur_note and QMessageBox.question(self, "Delete", f"Delete note “{self.cur_note.stem}”?") == QMessageBox.StandardButton.Yes:
            self.cur_note.unlink(missing_ok=True); self.cur_note = None; self.ne.clear(); self.load_notes()
