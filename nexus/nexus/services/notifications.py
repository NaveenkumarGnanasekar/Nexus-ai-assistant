"""Notification centre: de-duplication, cooldowns, hourly budget, focus mode, acknowledge/postpone/dismiss."""
from __future__ import annotations

import json
import threading
import time
from collections import deque

from ..core.db import Database, now_iso

LEVEL_RANK = {"info": 0, "success": 0, "reminder": 1, "warning": 2, "critical": 3}
DEFAULT_COOLDOWN = {"info": 60, "success": 10, "reminder": 120, "warning": 600, "critical": 180}


class NotificationCenter:
    def __init__(self, db: Database, bus, cfg, scheduler):
        self.db, self.bus, self.cfg, self.sched = db, bus, cfg, scheduler
        self.focus = False
        self._last: dict[str, float] = {}
        self._budget: deque[float] = deque()
        self._lock = threading.Lock()

    def notify(self, level: str, kind: str, title: str, body: str = "", key: str | None = None,
               cooldown: float | None = None, data: dict | None = None) -> int | None:
        key = key or f"{kind}:{title}"
        now = time.time()
        cd = DEFAULT_COOLDOWN.get(level, 60) if cooldown is None else cooldown
        with self._lock:
            if now - self._last.get(key, 0) < cd:
                return None
            self._last[key] = now
            silent = False
            rank = LEVEL_RANK.get(level, 0)
            while self._budget and now - self._budget[0] > 3600:
                self._budget.popleft()
            if rank < 3:
                if self.focus and level != "success":
                    silent = True
                elif len(self._budget) >= int(self.cfg.get("notifications.max_per_hour", 14)):
                    silent = True
                else:
                    self._budget.append(now)
        nid = self.db.execute(
            "INSERT INTO notifications(ts,level,kind,title,body,key,status,silent,data) VALUES(?,?,?,?,?,?,?,?,?)",
            (now_iso(), level, kind, title, body, key, "new", int(silent), json.dumps(data or {})))
        self.bus.publish("notify.show" if not silent else "notify.silent", self.get(nid))
        self.bus.publish("notify.changed", {"id": nid})
        return nid

    def get(self, nid: int) -> dict | None:
        r = self.db.one("SELECT * FROM notifications WHERE id=?", (nid,))
        if r:
            try:
                r["data"] = json.loads(r["data"] or "{}")
            except ValueError:
                r["data"] = {}
        return r

    def act(self, nid: int, action: str, minutes: int | None = None) -> None:
        n = self.get(nid)
        if not n:
            return
        if action == "ack":
            self.db.execute("UPDATE notifications SET status='ack' WHERE id=?", (nid,))
            self.bus.publish("notify.acked", n)
        elif action == "dismiss":
            self.db.execute("UPDATE notifications SET status='dismissed' WHERE id=?", (nid,))
            self.bus.publish("notify.dismissed", n)
        elif action == "postpone":
            minutes = minutes or int(self.cfg.get("notifications.snooze_minutes", 10))
            self.db.execute("UPDATE notifications SET status='postponed' WHERE id=?", (nid,))
            n["postpone_minutes"] = minutes
            self.bus.publish("notify.postponed", n)
            self.sched.call_later(minutes * 60, lambda: self._redeliver(nid), "postpone")
        self.bus.publish("notify.changed", {"id": nid})

    def _redeliver(self, nid: int) -> None:
        n = self.get(nid)
        if n and n["status"] == "postponed":
            self.db.execute("UPDATE notifications SET status='new', ts=? WHERE id=?", (now_iso(), nid))
            self.bus.publish("notify.show", self.get(nid))
            self.bus.publish("notify.changed", {"id": nid})

    def history(self, limit=200, level=None, status=None) -> list[dict]:
        q, a = "SELECT * FROM notifications WHERE 1=1", []
        if level:
            q += " AND level=?"; a.append(level)
        if status:
            q += " AND status=?"; a.append(status)
        return self.db.query(q + " ORDER BY id DESC LIMIT ?", a + [limit])

    def unread(self) -> int:
        return self.db.scalar("SELECT COUNT(*) FROM notifications WHERE status='new'", default=0)

    def mark_all_read(self) -> None:
        self.db.execute("UPDATE notifications SET status='ack' WHERE status='new'")
        self.bus.publish("notify.changed", {})

    def clear(self) -> None:
        self.db.execute("DELETE FROM notifications")
        self.bus.publish("notify.changed", {})

    def set_focus(self, on: bool) -> None:
        self.focus = on
        self.bus.publish("focus.changed", {"on": on})
