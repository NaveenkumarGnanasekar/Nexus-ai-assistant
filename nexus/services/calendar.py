"""Offline calendar: local events + .ics import."""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path

from ..core.db import Database, now_iso


def _parse_ics_dt(v: str) -> datetime | None:
    v = v.strip().rstrip("Z")
    for fmt in ("%Y%m%dT%H%M%S", "%Y%m%d"):
        try:
            return datetime.strptime(v, fmt)
        except ValueError:
            pass
    return None


class CalendarService:
    def __init__(self, db: Database, bus):
        self.db, self.bus = db, bus

    def add(self, title: str, start: datetime, end: datetime | None = None, notes: str = "", source="local", uid=None) -> int:
        eid = self.db.execute("INSERT INTO events(title,start,end,notes,source,uid) VALUES(?,?,?,?,?,?)",
                              (title, start.isoformat(sep=" ", timespec="seconds"),
                               end.isoformat(sep=" ", timespec="seconds") if end else None, notes, source, uid))
        self.bus.publish("calendar.changed", {})
        return eid

    def delete(self, eid: int):
        self.db.execute("DELETE FROM events WHERE id=?", (eid,))
        self.bus.publish("calendar.changed", {})

    def between(self, start: datetime, end: datetime) -> list[dict]:
        return self.db.query("SELECT * FROM events WHERE start>=? AND start<? ORDER BY start",
                             (start.isoformat(sep=" ", timespec="seconds"), end.isoformat(sep=" ", timespec="seconds")))

    def today(self) -> list[dict]:
        d = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        return self.between(d, d + timedelta(days=1))

    def upcoming(self, minutes: int = 15) -> list[dict]:
        n = datetime.now()
        return self.between(n, n + timedelta(minutes=minutes))

    def next_days(self, days: int = 7) -> list[dict]:
        n = datetime.now()
        return self.between(n, n + timedelta(days=days))

    def import_ics(self, path: str | Path) -> int:
        text = Path(path).read_text(encoding="utf-8", errors="ignore")
        text = re.sub(r"\r?\n[ \t]", "", text)  # unfold
        n = 0
        for block in re.findall(r"BEGIN:VEVENT(.*?)END:VEVENT", text, re.S):
            def f(name):
                m = re.search(rf"^{name}[^:\n]*:(.*)$", block, re.M)
                return m.group(1).strip() if m else ""
            start, end = _parse_ics_dt(f("DTSTART")), _parse_ics_dt(f("DTEND"))
            uid = f("UID") or None
            if not start or (uid and self.db.one("SELECT id FROM events WHERE uid=?", (uid,))):
                continue
            self.add(f("SUMMARY").replace("\\,", ",") or "Event", start, end, f("DESCRIPTION").replace("\\n", " "), "ics", uid)
            n += 1
        return n
