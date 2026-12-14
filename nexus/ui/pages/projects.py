"""Projects, tasks, milestones, history and project memory."""
from __future__ import annotations

import re
from datetime import datetime, time

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QLineEdit, QListWidget, QListWidgetItem,
                               QMenu, QMessageBox, QSplitter, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from ...core.db import parse_ts
from ...services.dateparse import human, parse_when
from ..dialogs import ProjectDialog, TaskDialog
from ..theme import theme
from ..widgets import Card, Pill, RingGauge, button, label

PRIO = {1: "High", 2: "Medium", 3: "Low"}


class TaskTable(QWidget):
    changed = Signal()

    def __init__(self, ctx, bridge, project_id=None, parent=None):
        super().__init__(parent)
        self.ctx, self.project_id = ctx, project_id
        self._loading = False
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(10)
        row = QHBoxLayout()
        self.quick = QLineEdit(); self.quick.setPlaceholderText("Quick add — e.g. “finish SLAM tuning by Friday, urgent”")
        self.quick.returnPressed.connect(self.quick_add)
        add = button("Add", "plus", "primary"); add.clicked.connect(self.quick_add)
        full = button("New task…", "edit", None); full.clicked.connect(self.new_task)
        row.addWidget(self.quick, 1); row.addWidget(add); row.addWidget(full)
        lay.addLayout(row)
        f = QHBoxLayout()
        self.status = QComboBox(); self.status.addItem("Pending", "pending"); self.status.addItem("Overdue", "overdue")
        self.status.addItem("Done", "done"); self.status.addItem("All", "all")
        self.search = QLineEdit(); self.search.setPlaceholderText("Search tasks…")
        self.status.currentIndexChanged.connect(self.reload); self.search.textChanged.connect(self.reload)
        f.addWidget(label("Show:", "muted")); f.addWidget(self.status); f.addWidget(self.search, 1)
        self.count = label("", "muted"); f.addWidget(self.count)
        lay.addLayout(f)
        self.tbl = QTableWidget(0, 6)
        self.tbl.setHorizontalHeaderLabels(["✓", "Task", "Project", "Priority", "Due", "Status"])
        h = self.tbl.horizontalHeader(); h.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl.verticalHeader().setVisible(False); self.tbl.setAlternatingRowColors(True)
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tbl.customContextMenuRequested.connect(self.menu)
        self.tbl.itemChanged.connect(self.item_changed)
        self.tbl.cellDoubleClicked.connect(lambda r, c: self.edit(r))
        lay.addWidget(self.tbl, 1)
        bridge.event.connect(lambda t, p: self.reload() if t == "project.changed" and self.isVisible() else None)
        self.reload()

    def showEvent(self, e):
        self.reload(); super().showEvent(e)

    def set_project(self, pid):
        self.project_id = pid
        self.reload()

    def reload(self, *_):
        self._loading = True
        rows = self.ctx.projects.list_tasks(self.status.currentData(), project_id=self.project_id, text=self.search.text() or None)
        if self.status.currentData() == "all":
            rows = self.ctx.projects.list_tasks("all", project_id=self.project_id, text=self.search.text() or None)
        self.rows = rows
        self.tbl.setRowCount(len(rows))
        now = datetime.now()
        for r, t in enumerate(rows):
            chk = QTableWidgetItem(); chk.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            chk.setCheckState(Qt.CheckState.Checked if t["status"] == "done" else Qt.CheckState.Unchecked)
            self.tbl.setItem(r, 0, chk)
            due = parse_ts(t["due_at"])
            overdue = bool(due and due < now and t["status"] != "done")
            cells = [t["title"], t["project"] or "—", PRIO.get(t["priority"], "?"), human(t["due_at"]) if t["due_at"] else "—", t["status"]]
            for c, v in enumerate(cells, 1):
                it = QTableWidgetItem(v)
                if overdue and c in (1, 4):
                    it.setForeground(QColor(theme.p["crit"]))
                if t["status"] == "done":
                    f = it.font(); f.setStrikeOut(c == 1); it.setFont(f); it.setForeground(QColor(theme.p["muted"]))
                if c == 3 and t["priority"] == 1:
                    it.setForeground(QColor(theme.p["magenta"]))
                self.tbl.setItem(r, c, it)
        self.count.setText(f"{len(rows)} task(s)")
        self._loading = False

    def item_changed(self, item):
        if self._loading or item.column() != 0:
            return
        t = self.rows[item.row()]
        self.ctx.projects.set_status(t["id"], "done" if item.checkState() == Qt.CheckState.Checked else "todo")

    def quick_add(self):
        text = self.quick.text().strip()
        if not text:
            return
        due, title = parse_when(text, default_time=time(23, 59))
        prio = 1 if re.search(r"\b(urgent|high priority|important|asap)\b", title, re.I) else 3 if re.search(r"\blow priority\b", title, re.I) else 2
        title = re.sub(r"\b(urgent|high priority|important|asap|low priority)\b", "", title, flags=re.I).strip(" ,.")
        pid = self.project_id or (self.ctx.projects.find_project(text) or {}).get("id")
        self.ctx.projects.add_task(title or text, pid, due, prio)
        self.quick.clear()

    def new_task(self):
        d = TaskDialog(self.ctx.projects.list_projects(), project_id=self.project_id, parent=self)
        if d.exec():
            v = d.values()
            if v["title"]:
                tid = self.ctx.projects.add_task(v["title"], v["project_id"], v["due_at"], v["priority"], v["description"])
                if v["status"] != "todo":
                    self.ctx.projects.set_status(tid, v["status"])

    def edit(self, row=None, task_id=None):
        t = self.rows[row] if row is not None else self.ctx.projects.get_task(task_id)
        if not t:
            return
        d = TaskDialog(self.ctx.projects.list_projects(), t, parent=self)
        if d.exec():
            v = d.values()
            self.ctx.projects.update_task(t["id"], **v)

    def menu(self, pos):
        r = self.tbl.rowAt(pos.y())
        if r < 0:
            return
        t = self.rows[r]
        m = QMenu(self)
        for label_, fn in (("Edit…", lambda: self.edit(r)), ("Mark in progress", lambda: self.ctx.projects.set_status(t["id"], "doing")),
                           ("Mark done", lambda: self.ctx.projects.set_status(t["id"], "done")),
                           ("Postpone one day", lambda: self.postpone(t)), ("Delete", lambda: self.delete(t))):
            m.addAction(label_, fn)
        m.exec(self.tbl.viewport().mapToGlobal(pos))

    def postpone(self, t):
        from datetime import timedelta
        base = parse_ts(t["due_at"]) or datetime.now()
        self.ctx.projects.update_task(t["id"], due_at=base + timedelta(days=1))

    def delete(self, t):
        if QMessageBox.question(self, "Delete task", f"Delete “{t['title']}”?") == QMessageBox.StandardButton.Yes:
            self.ctx.projects.delete_task(t["id"])


class ProjectsPage(QWidget):
    def __init__(self, ctx, bridge, parent=None):
        super().__init__(parent)
        self.ctx, self.pid = ctx, None
        root = QHBoxLayout(self); root.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(); root.addWidget(split)
        left = QWidget(); ll = QVBoxLayout(left); ll.setContentsMargins(0, 0, 8, 0)
        top = QHBoxLayout(); top.addWidget(label("Projects", "h2")); top.addStretch(1)
        nb = button("New", "plus", "primary"); nb.clicked.connect(self.new_project); top.addWidget(nb)
        ll.addLayout(top)
        self.list = QListWidget(); self.list.currentRowChanged.connect(self._select); ll.addWidget(self.list, 1)
        self.show_archived = button("Show archived", variant="ghost"); self.show_archived.setCheckable(True)
        self.show_archived.toggled.connect(self.reload); ll.addWidget(self.show_archived)
        split.addWidget(left)
        right = QWidget(); rl = QVBoxLayout(right); rl.setContentsMargins(8, 0, 0, 0)
        self.head = Card("", accent=("primary", "magenta"))
        hrow = QHBoxLayout()
        self.ring = RingGauge("", warn=101, crit=102, thickness=8); self.ring.base = ("turquoise", "primary"); self.ring.setFixedSize(84, 84)
        hrow.addWidget(self.ring)
        info = QVBoxLayout()
        self.name = label("Select a project", "title"); self.meta = label("", "muted", True)
        pills = QHBoxLayout(); self.cat_pill = Pill("", "violet"); self.prio_pill = Pill("", "magenta"); self.dl_pill = Pill("", "primary")
        for w in (self.cat_pill, self.prio_pill, self.dl_pill):
            pills.addWidget(w)
        pills.addStretch(1)
        info.addWidget(self.name); info.addWidget(self.meta); info.addLayout(pills)
        hrow.addLayout(info, 1)
        btns = QVBoxLayout()
        for text, ic, fn in (("Edit", "edit", self.edit_project), ("Archive", "folder-open", self.archive), ("Delete", "trash", self.delete_project)):
            b = button(text, ic, "ghost"); b.clicked.connect(fn); btns.addWidget(b)
        hrow.addLayout(btns)
        self.head.body.addLayout(hrow)
        rl.addWidget(self.head)
        self.tabs = QTabWidget(); rl.addWidget(self.tabs, 1)
        self.tasks = TaskTable(ctx, bridge, None); self.tabs.addTab(self.tasks, "Tasks")
        # milestones
        mw = QWidget(); ml = QVBoxLayout(mw)
        mr = QHBoxLayout(); self.m_in = QLineEdit(); self.m_in.setPlaceholderText("New milestone — e.g. “Nav2 stack running in sim by Dec 20”")
        self.m_in.returnPressed.connect(self.add_milestone)
        mb = button("Add", "plus", "primary"); mb.clicked.connect(self.add_milestone); mr.addWidget(self.m_in, 1); mr.addWidget(mb); ml.addLayout(mr)
        self.m_list = QListWidget(); self.m_list.itemChanged.connect(self._m_toggled); ml.addWidget(self.m_list, 1)
        md = button("Delete selected", "trash", "ghost"); md.clicked.connect(self.del_milestone); ml.addWidget(md, 0, Qt.AlignmentFlag.AlignRight)
        self.tabs.addTab(mw, "Milestones")
        # history
        hw = QWidget(); hl = QVBoxLayout(hw)
        hr = QHBoxLayout(); self.h_in = QLineEdit(); self.h_in.setPlaceholderText("Log progress — what did you just do or decide?")
        self.h_in.returnPressed.connect(self.add_log)
        hb = button("Log", "plus", "primary"); hb.clicked.connect(self.add_log); hr.addWidget(self.h_in, 1); hr.addWidget(hb); hl.addLayout(hr)
        self.h_list = QListWidget(); hl.addWidget(self.h_list, 1); self.tabs.addTab(hw, "Development history")
        # memory
        pw = QWidget(); pl = QVBoxLayout(pw)
        pr = QHBoxLayout(); self.p_in = QLineEdit(); self.p_in.setPlaceholderText("Remember something about this project (decisions, parameters, gotchas)…")
        self.p_in.returnPressed.connect(self.add_mem)
        pb = button("Remember", "plus", "primary"); pb.clicked.connect(self.add_mem); pr.addWidget(self.p_in, 1); pr.addWidget(pb); pl.addLayout(pr)
        self.p_list = QListWidget(); pl.addWidget(self.p_list, 1)
        pd = button("Forget selected", "trash", "ghost"); pd.clicked.connect(self.del_mem); pl.addWidget(pd, 0, Qt.AlignmentFlag.AlignRight)
        self.tabs.addTab(pw, "Project memory")
        split.addWidget(right); split.setStretchFactor(1, 1); split.setSizes([280, 900])
        bridge.event.connect(lambda t, p: self.reload() if t in ("project.changed", "memory.changed") and self.isVisible() else None)
        self.reload()

    def showEvent(self, e):
        self.reload(); super().showEvent(e)

    def reload(self, *_):
        cur = self.pid
        self.list.blockSignals(True); self.list.clear()
        projects = self.ctx.projects.list_projects(None if self.show_archived.isChecked() else "active")
        for p in projects:
            it = QListWidgetItem(f"●  {p['name']}\n     {p['progress'] * 100:.0f}% · {p['open_tasks']} open" + (" · archived" if p["status"] != "active" else ""))
            it.setData(Qt.ItemDataRole.UserRole, p["id"]); it.setForeground(QColor(p["color"] or theme.p["primary"]))
            self.list.addItem(it)
        self.list.blockSignals(False)
        row = next((i for i, p in enumerate(projects) if p["id"] == cur), 0 if projects else -1)
        self.list.setCurrentRow(row)
        self._select(row)

    def select_project(self, pid):
        self.pid = pid
        self.reload()

    def _select(self, row):
        it = self.list.item(row) if row >= 0 else None
        self.pid = it.data(Qt.ItemDataRole.UserRole) if it else None
        p = self.ctx.projects.get_project(self.pid) if self.pid else None
        self.head.setVisible(True)
        self.tabs.setEnabled(bool(p))
        self.tasks.set_project(self.pid)
        if not p:
            self.name.setText("No projects yet"); self.meta.setText("Create your first project with “New”."); self.ring.set_value(0, "0%")
            for w in (self.cat_pill, self.prio_pill, self.dl_pill):
                w.hide()
            for l in (self.m_list, self.h_list, self.p_list):
                l.clear()
            return
        self.name.setText(p["name"]); self.meta.setText(p["description"] or "No description yet.")
        prog = self.ctx.projects.progress(p["id"])
        self.ring.set_value(prog * 100, f"{prog * 100:.0f}%")
        self.cat_pill.set(p["category"]); self.cat_pill.show()
        self.prio_pill.set(PRIO[p["priority"]] + " priority", {1: "magenta", 2: "primary", 3: "turquoise"}[p["priority"]]); self.prio_pill.show()
        self.dl_pill.setVisible(bool(p["deadline"])); self.dl_pill.set("Deadline " + human(p["deadline"]), "warn")
        self.m_list.blockSignals(True); self.m_list.clear()
        for m in self.ctx.projects.milestones(p["id"]):
            it = QListWidgetItem(f"{m['title']}  ·  {human(m['due_at'])}" if m["due_at"] else m["title"])
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if m["done"] else Qt.CheckState.Unchecked); it.setData(Qt.ItemDataRole.UserRole, m["id"])
            self.m_list.addItem(it)
        self.m_list.blockSignals(False)
        self.h_list.clear()
        for h in self.ctx.projects.history(p["id"], limit=150):
            self.h_list.addItem(f"{h['ts'][:16]}   [{h['kind']}]   {h['text']}")
        self.p_list.clear()
        for m in self.ctx.memory.list(project_id=p["id"]):
            it = QListWidgetItem(f"[{m['kind']}] {m['text']}"); it.setData(Qt.ItemDataRole.UserRole, m["id"]); self.p_list.addItem(it)

    # actions -------------------------------------------------------------
    def new_project(self):
        d = ProjectDialog(parent=self)
        if d.exec() and d.values()["name"]:
            v = d.values()
            self.pid = self.ctx.projects.create_project(v["name"], v["description"], v["category"], v["priority"], v["deadline"])

    def edit_project(self):
        p = self.ctx.projects.get_project(self.pid) if self.pid else None
        if p:
            d = ProjectDialog(p, self)
            if d.exec():
                self.ctx.projects.update_project(p["id"], **d.values())

    def archive(self):
        p = self.ctx.projects.get_project(self.pid) if self.pid else None
        if p:
            self.ctx.projects.update_project(p["id"], status="archived" if p["status"] == "active" else "active")

    def delete_project(self):
        p = self.ctx.projects.get_project(self.pid) if self.pid else None
        if p and QMessageBox.question(self, "Delete project", f"Delete “{p['name']}” with its milestones and history? Tasks stay but lose their project.") == QMessageBox.StandardButton.Yes:
            self.ctx.projects.delete_project(p["id"]); self.pid = None

    def add_milestone(self):
        t = self.m_in.text().strip()
        if t and self.pid:
            due, title = parse_when(t)
            self.ctx.projects.add_milestone(self.pid, title or t, due); self.m_in.clear()

    def _m_toggled(self, it):
        self.ctx.projects.toggle_milestone(it.data(Qt.ItemDataRole.UserRole), it.checkState() == Qt.CheckState.Checked)

    def del_milestone(self):
        it = self.m_list.currentItem()
        if it:
            self.ctx.projects.delete_milestone(it.data(Qt.ItemDataRole.UserRole))

    def add_log(self):
        t = self.h_in.text().strip()
        if t and self.pid:
            self.ctx.projects.log(self.pid, "note", t); self.h_in.clear(); self._select(self.list.currentRow())

    def add_mem(self):
        t = self.p_in.text().strip()
        if t and self.pid:
            if self.ctx.memory.add(t, "decision", self.pid) is None:
                QMessageBox.warning(self, "Not stored", "That looks like a secret. Please keep secrets in the Vault, not in memory.")
            self.p_in.clear()

    def del_mem(self):
        it = self.p_list.currentItem()
        if it:
            self.ctx.memory.delete(it.data(Qt.ItemDataRole.UserRole))


class TasksPage(QWidget):
    def __init__(self, ctx, bridge, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0)
        card = Card("All tasks", "tasks", ("turquoise", "primary"))
        self.table = TaskTable(ctx, bridge, None)
        card.body.addWidget(self.table)
        lay.addWidget(card)
