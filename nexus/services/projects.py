"""Project, task, milestone and development-history management."""
from __future__ import annotations

from datetime import datetime, timedelta

from ..core.db import Database, now_iso, parse_ts
from .dateparse import human

PRIORITY = {1: "high", 2: "medium", 3: "low"}
COLORS = ["#2F6BFF", "#00C2FF", "#7B3FF2", "#FF2FA3", "#1DE9B6", "#FF8A00"]


def _iso(d) -> str | None:
    if d is None or d == "":
        return None
    return d.isoformat(sep=" ", timespec="seconds") if isinstance(d, datetime) else str(d)


class ProjectService:
    def __init__(self, db: Database, bus):
        self.db, self.bus = db, bus

    def _changed(self, what="project"):
        self.bus.publish("project.changed", {"what": what})

    # projects ------------------------------------------------------------
    def create_project(self, name, description="", category="general", priority=2, deadline=None, color=None) -> int:
        name = name.strip()
        ex = self.db.one("SELECT id FROM projects WHERE lower(name)=lower(?)", (name,))
        if ex:
            return ex["id"]
        n = self.db.scalar("SELECT COUNT(*) FROM projects", default=0)
        pid = self.db.execute(
            "INSERT INTO projects(name,description,category,priority,deadline,color,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (name, description, category, priority, _iso(deadline), color or COLORS[n % len(COLORS)], now_iso(), now_iso()))
        self.log(pid, "project", f"Project created: {name}")
        self._changed()
        return pid

    def get_project(self, pid: int) -> dict | None:
        return self.db.one("SELECT * FROM projects WHERE id=?", (pid,))

    def list_projects(self, status: str | None = "active") -> list[dict]:
        rows = self.db.query("SELECT * FROM projects" + (" WHERE status=?" if status else "") +
                             " ORDER BY priority, name", (status,) if status else ())
        for r in rows:
            r["progress"] = self.progress(r["id"])
            r["open_tasks"] = self.db.scalar("SELECT COUNT(*) FROM tasks WHERE project_id=? AND status!='done'", (r["id"],), 0)
        return rows

    def update_project(self, pid: int, **f):
        allowed = {"name", "description", "category", "priority", "status", "deadline", "color"}
        f = {k: (_iso(v) if k == "deadline" else v) for k, v in f.items() if k in allowed}
        if not f:
            return
        sets = ", ".join(f"{k}=?" for k in f)
        self.db.execute(f"UPDATE projects SET {sets}, updated_at=? WHERE id=?", [*f.values(), now_iso(), pid])
        self._changed()

    def delete_project(self, pid: int):
        self.db.execute("DELETE FROM projects WHERE id=?", (pid,))
        self._changed()

    def find_project(self, text: str) -> dict | None:
        low = text.lower()
        best = None
        for p in self.db.query("SELECT * FROM projects WHERE status='active'"):
            n = p["name"].lower()
            if n in low and (best is None or len(n) > len(best["name"])):
                best = p
        if best:
            return best
        for p in self.db.query("SELECT * FROM projects WHERE status='active'"):  # acronym / partial words
            words = [w for w in p["name"].lower().split() if len(w) > 2]
            if words and all(w in low for w in words[:2]):
                return p
        return None

    def categories(self) -> list[str]:
        return [r["category"] for r in self.db.query("SELECT DISTINCT category FROM projects")]

    # tasks ---------------------------------------------------------------
    def add_task(self, title, project_id=None, due_at=None, priority=2, description="", tags="") -> int:
        tid = self.db.execute(
            "INSERT INTO tasks(project_id,title,description,priority,due_at,tags,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (project_id, title.strip(), description, priority, _iso(due_at), tags, now_iso(), now_iso()))
        if project_id:
            self.log(project_id, "task", f"Task added: {title}")
            self.db.execute("UPDATE projects SET updated_at=? WHERE id=?", (now_iso(), project_id))
        self._changed("task")
        return tid

    def get_task(self, tid: int) -> dict | None:
        return self.db.one("SELECT t.*, p.name AS project, p.category AS category FROM tasks t "
                           "LEFT JOIN projects p ON p.id=t.project_id WHERE t.id=?", (tid,))

    def list_tasks(self, status="pending", project_id=None, category=None, text=None, limit=300) -> list[dict]:
        q = ("SELECT t.*, p.name AS project, p.category AS category, p.color AS color FROM tasks t "
             "LEFT JOIN projects p ON p.id=t.project_id WHERE 1=1")
        a: list = []
        now = now_iso()
        if status == "pending":
            q += " AND t.status!='done'"
        elif status == "done":
            q += " AND t.status='done'"
        elif status == "overdue":
            q += " AND t.status!='done' AND t.due_at IS NOT NULL AND t.due_at<?"; a.append(now)
        elif status in ("todo", "doing"):
            q += " AND t.status=?"; a.append(status)
        if project_id:
            q += " AND t.project_id=?"; a.append(project_id)
        if category:
            q += " AND (lower(p.category) LIKE ? OR lower(p.name) LIKE ? OR lower(t.tags) LIKE ?)"
            a += [f"%{category.lower()}%"] * 3
        if text:
            q += " AND (lower(t.title) LIKE ? OR lower(t.description) LIKE ?)"; a += [f"%{text.lower()}%"] * 2
        q += " ORDER BY t.status='done', t.due_at IS NULL, t.due_at, t.priority LIMIT ?"
        return self.db.query(q, a + [limit])

    def update_task(self, tid: int, **f):
        allowed = {"title", "description", "status", "priority", "due_at", "tags", "project_id"}
        f = {k: (_iso(v) if k == "due_at" else v) for k, v in f.items() if k in allowed}
        if not f:
            return
        if f.get("status") == "done":
            f["completed_at"] = now_iso()
        elif "status" in f:
            f["completed_at"] = None
        sets = ", ".join(f"{k}=?" for k in f)
        self.db.execute(f"UPDATE tasks SET {sets}, updated_at=? WHERE id=?", [*f.values(), now_iso(), tid])
        t = self.get_task(tid)
        if t and t["project_id"]:
            if f.get("status") == "done":
                self.log(t["project_id"], "done", f"Completed: {t['title']}")
            self.db.execute("UPDATE projects SET updated_at=? WHERE id=?", (now_iso(), t["project_id"]))
        self._changed("task")

    def set_status(self, tid: int, status: str):
        self.update_task(tid, status=status)

    def delete_task(self, tid: int):
        self.db.execute("DELETE FROM tasks WHERE id=?", (tid,))
        self._changed("task")

    def find_task(self, text: str) -> dict | None:
        text = text.lower().strip()
        rows = self.list_tasks("pending")
        for t in rows:
            if t["title"].lower() == text:
                return t
        for t in rows:
            if text in t["title"].lower() or t["title"].lower() in text:
                return t
        return None

    # milestones ----------------------------------------------------------
    def add_milestone(self, project_id, title, due_at=None) -> int:
        mid = self.db.execute("INSERT INTO milestones(project_id,title,due_at) VALUES(?,?,?)",
                              (project_id, title, _iso(due_at)))
        self.log(project_id, "milestone", f"Milestone added: {title}")
        self._changed("milestone")
        return mid

    def milestones(self, project_id=None) -> list[dict]:
        q = "SELECT m.*, p.name AS project FROM milestones m JOIN projects p ON p.id=m.project_id"
        if project_id:
            return self.db.query(q + " WHERE m.project_id=? ORDER BY m.done, m.due_at", (project_id,))
        return self.db.query(q + " ORDER BY m.done, m.due_at")

    def toggle_milestone(self, mid: int, done: bool):
        self.db.execute("UPDATE milestones SET done=?, completed_at=? WHERE id=?",
                        (int(done), now_iso() if done else None, mid))
        m = self.db.one("SELECT * FROM milestones WHERE id=?", (mid,))
        if m and done:
            self.log(m["project_id"], "milestone", f"Milestone reached: {m['title']}")
        self._changed("milestone")

    def delete_milestone(self, mid: int):
        self.db.execute("DELETE FROM milestones WHERE id=?", (mid,))
        self._changed("milestone")

    # progress & history --------------------------------------------------
    def progress(self, pid: int) -> float:
        t = self.db.one("SELECT COUNT(*) n, SUM(status='done') d FROM tasks WHERE project_id=?", (pid,))
        m = self.db.one("SELECT COUNT(*) n, SUM(done) d FROM milestones WHERE project_id=?", (pid,))
        n = (t["n"] or 0) + (m["n"] or 0)
        return 0.0 if n == 0 else ((t["d"] or 0) + (m["d"] or 0)) / n

    def log(self, project_id, kind, text):
        if project_id:
            self.db.execute("INSERT INTO dev_history(project_id,ts,kind,text) VALUES(?,?,?,?)",
                            (project_id, now_iso(), kind, text[:500]))

    def history(self, project_id=None, since=None, until=None, limit=200) -> list[dict]:
        q = ("SELECT h.*, p.name AS project FROM dev_history h LEFT JOIN projects p ON p.id=h.project_id WHERE 1=1")
        a: list = []
        if project_id:
            q += " AND h.project_id=?"; a.append(project_id)
        if since:
            q += " AND h.ts>=?"; a.append(_iso(since))
        if until:
            q += " AND h.ts<?"; a.append(_iso(until))
        return self.db.query(q + " ORDER BY h.ts DESC LIMIT ?", a + [limit])

    def worked_on(self, start: datetime, end: datetime) -> dict:
        s, e = _iso(start), _iso(end)
        return {"history": self.history(since=start, until=end),
                "completed": self.db.query("SELECT t.*, p.name AS project FROM tasks t LEFT JOIN projects p ON p.id=t.project_id "
                                           "WHERE t.completed_at>=? AND t.completed_at<?", (s, e)),
                "touched": self.db.query("SELECT t.*, p.name AS project FROM tasks t LEFT JOIN projects p ON p.id=t.project_id "
                                         "WHERE t.updated_at>=? AND t.updated_at<? AND t.status!='done'", (s, e))}

    # deadlines & attention ----------------------------------------------
    def deadlines(self, days: int = 21, include_overdue=True) -> list[dict]:
        end = _iso(datetime.now() + timedelta(days=days))
        rows = self.db.query(
            "SELECT 'task' AS type, t.id, t.title, t.due_at, t.priority, p.name AS project, p.color AS color "
            "FROM tasks t LEFT JOIN projects p ON p.id=t.project_id WHERE t.status!='done' AND t.due_at IS NOT NULL AND t.due_at<=? "
            "UNION ALL SELECT 'milestone', m.id, m.title, m.due_at, 2, p.name, p.color FROM milestones m "
            "JOIN projects p ON p.id=m.project_id WHERE m.done=0 AND m.due_at IS NOT NULL AND m.due_at<=? "
            "UNION ALL SELECT 'project', p.id, p.name, p.deadline, p.priority, p.name, p.color FROM projects p "
            "WHERE p.status='active' AND p.deadline IS NOT NULL AND p.deadline<=? ORDER BY 4", (end, end, end))
        if not include_overdue:
            rows = [r for r in rows if r["due_at"] >= now_iso()]
        return rows

    def attention_ranking(self, now: datetime | None = None) -> list[dict]:
        now = now or datetime.now()
        out = []
        for p in self.list_projects():
            score, reasons = 0.0, []
            tasks = self.list_tasks("pending", project_id=p["id"])
            overdue = [t for t in tasks if t["due_at"] and parse_ts(t["due_at"]) < now]
            soon = [t for t in tasks if t["due_at"] and now <= parse_ts(t["due_at"]) <= now + timedelta(hours=48)]
            if overdue:
                score += 5 * len(overdue); reasons.append(f"{len(overdue)} overdue task(s), e.g. “{overdue[0]['title']}”")
            if soon:
                score += 3 * len(soon); reasons.append(f"{len(soon)} due within 48h, next “{soon[0]['title']}” {human(soon[0]['due_at'], now)}")
            if tasks:
                score += {1: 3, 2: 1.5, 3: .5}.get(p["priority"], 1)
                last = parse_ts(p["updated_at"]) or now
                idle = (now - last).days
                if idle >= 3:
                    score += 2; reasons.append(f"no activity for {idle} days")
            dl = parse_ts(p["deadline"])
            if dl and dl - now < timedelta(days=7):
                score += 4 if dl > now else 8
                reasons.append(f"project deadline {human(dl, now)}")
            if score > 0:
                out.append({"project": p, "score": score, "reasons": reasons})
        return sorted(out, key=lambda r: -r["score"])
