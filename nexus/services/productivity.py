"""Activity tracking, work sessions, water/break/stretch reminders, focus mode, custom reminders,
deadline alerts and calendar alerts."""
from __future__ import annotations

import logging
import shutil
import subprocess
import threading
from datetime import datetime, timedelta

import psutil

from ..core.db import now_iso, parse_ts
from .dateparse import human

log = logging.getLogger("nexus.productivity")

MESSAGES = {
    "water": ("Hey! You have been working for a while. Time to drink some water.", "Hydration reminder"),
    "break": ("You have been working continuously. Take a short break!", "Time for a break"),
    "stretch": ("Stand up and stretch your neck, shoulders and wrists for a minute.", "Stretch reminder"),
}


def _run(cmd: list[str], timeout=2) -> str | None:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.stdout.strip() if r.returncode == 0 else None
    except Exception:
        return None


class IdleProbe:
    """Seconds since last keyboard/mouse input (X11 xprintidle or GNOME Mutter). None = unsupported."""

    def __init__(self):
        self.mode = None
        if shutil.which("xprintidle") and _run(["xprintidle"]) is not None:
            self.mode = "xprintidle"
        elif shutil.which("gdbus") and self._mutter() is not None:
            self.mode = "mutter"

    @staticmethod
    def _mutter():
        out = _run(["gdbus", "call", "--session", "--dest", "org.gnome.Mutter.IdleMonitor", "--object-path",
                    "/org/gnome/Mutter/IdleMonitor/Core", "--method", "org.gnome.Mutter.IdleMonitor.GetIdletime"])
        try:
            return float(out.strip("(),uint64 ")) / 1000.0 if out else None
        except ValueError:
            return None

    def seconds(self) -> float | None:
        if self.mode == "xprintidle":
            v = _run(["xprintidle"])
            return float(v) / 1000.0 if v else None
        if self.mode == "mutter":
            return self._mutter()
        return None


class WindowProbe:
    """Active application name (X11 via xdotool/xprop). Not possible on pure Wayland sessions."""

    def __init__(self):
        self.ok = bool(shutil.which("xdotool") or shutil.which("xprop"))

    def active_app(self) -> str | None:
        if shutil.which("xdotool"):
            pid = _run(["xdotool", "getactivewindow", "getwindowpid"])
            if pid and pid.isdigit():
                try:
                    return psutil.Process(int(pid)).name()
                except psutil.Error:
                    pass
        if shutil.which("xprop"):
            root = _run(["xprop", "-root", "_NET_ACTIVE_WINDOW"])
            if root and "0x" in root:
                wid = root.split()[-1]
                cls = _run(["xprop", "-id", wid, "WM_CLASS"])
                if cls and "=" in cls:
                    return cls.split("=")[1].split(",")[-1].strip().strip('"')
        return None


class ProductivityService:
    TICK = 5.0

    def __init__(self, db, bus, cfg, notifier, scheduler):
        self.db, self.bus, self.cfg, self.notifier, self.sched = db, bus, cfg, notifier, scheduler
        self.idle_probe, self.win_probe = IdleProbe(), WindowProbe()
        self.since = {"water": 0.0, "break": 0.0, "stretch": 0.0}
        self.session_id: int | None = None
        self.session_active = 0.0
        self.session_start: datetime | None = None
        self.idle_seconds = 0.0
        self.focus_until: datetime | None = None
        self._focus_tok = None
        self._pending: dict[str, bool] = {}
        self._lock = threading.Lock()
        bus.subscribe("notify.acked", self._on_ack)
        bus.subscribe("notify.dismissed", self._on_dismiss)
        bus.subscribe("notify.postponed", self._on_postpone)

    def start(self):
        self.sched.every(self.TICK, self.tick, "productivity")

    # core tick -----------------------------------------------------------
    def tick(self):
        idle = self.idle_probe.seconds()
        self.idle_seconds = idle or 0.0
        threshold = self.cfg.get("productivity.idle_seconds", 180)
        active = idle is None or idle < threshold
        nat = self.cfg.get("productivity.natural_break_minutes", 5) * 60
        with self._lock:
            if idle is not None and idle >= nat:  # long idle = a natural break
                self.since["break"] = 0.0
                self.since["stretch"] = 0.0
                self._end_session()
            if active:
                self._begin_session()
                self.session_active += self.TICK
                for k in self.since:
                    self.since[k] += self.TICK
                if self.cfg.get("productivity.track_apps", True):
                    app = self.win_probe.active_app()
                    if app:
                        self.db.execute("INSERT INTO app_usage(day,app,seconds) VALUES(date('now','localtime'),?,?) "
                                        "ON CONFLICT(day,app) DO UPDATE SET seconds=seconds+?", (app, self.TICK, self.TICK))
                if int(self.session_active) % 60 < self.TICK and self.session_id:
                    self.db.execute("UPDATE work_sessions SET end=?, active_seconds=? WHERE id=?",
                                    (now_iso(), self.session_active, self.session_id))
        for kind in ("water", "break", "stretch"):
            if self.cfg.get(f"productivity.{kind}_enabled", True) and \
                    self.since[kind] >= self.cfg.get(f"productivity.{kind}_minutes", 60) * 60:
                self._fire(kind)
        if self.focus_until and datetime.now() >= self.focus_until:
            self.stop_focus(completed=True)

    def _begin_session(self):
        if self.session_id is None:
            self.session_start = datetime.now()
            self.session_active = 0.0
            self.session_id = self.db.execute("INSERT INTO work_sessions(start,end,active_seconds) VALUES(?,?,0)",
                                              (now_iso(), now_iso()))

    def _end_session(self):
        if self.session_id is not None:
            self.db.execute("UPDATE work_sessions SET end=?, active_seconds=? WHERE id=?",
                            (now_iso(), self.session_active, self.session_id))
            self.session_id = None
            self.session_active = 0.0

    def _fire(self, kind: str):
        text, title = MESSAGES[kind]
        mins = int(self.since[kind] // 60)
        extra = f" (active for {mins} min)" if kind != "water" else ""
        self.notifier.notify("reminder", kind, title, text + extra, key=f"prod:{kind}", cooldown=900,
                             data={"reminder": kind})

    # notification reactions ----------------------------------------------
    def _kind(self, n):
        return n.get("kind") if n and n.get("kind") in self.since else None

    def _on_ack(self, _t, n):
        k = self._kind(n)
        if k:
            self.since[k] = 0.0
            if k == "break":
                self.since["stretch"] = 0.0

    def _on_dismiss(self, _t, n):
        k = self._kind(n)
        if k:
            self.since[k] = 0.0

    def _on_postpone(self, _t, n):
        k = self._kind(n)
        if k:
            interval = self.cfg.get(f"productivity.{k}_minutes", 60) * 60
            self.since[k] = max(0.0, interval - n.get("postpone_minutes", 10) * 60)

    def remind_now(self, kind: str):
        self.notifier.notify("reminder", kind, MESSAGES[kind][1], MESSAGES[kind][0], key=f"test:{kind}:{datetime.now().timestamp()}",
                             cooldown=0, data={"reminder": kind})

    def reset(self, kind: str):
        self.since[kind] = 0.0

    def snooze(self, kind: str, minutes: int = 10):
        interval = self.cfg.get(f"productivity.{kind}_minutes", 60) * 60
        self.since[kind] = max(0.0, interval - minutes * 60)

    def minutes_until(self, kind: str) -> int:
        interval = self.cfg.get(f"productivity.{kind}_minutes", 60) * 60
        return max(0, int((interval - self.since[kind]) // 60))

    # focus ---------------------------------------------------------------
    def start_focus(self, minutes: int | None = None):
        minutes = minutes or self.cfg.get("productivity.focus_minutes", 50)
        self.focus_until = datetime.now() + timedelta(minutes=minutes)
        self.notifier.set_focus(True)
        self.notifier.notify("info", "focus", "Focus mode on",
                             f"Non-critical notifications are muted for {minutes} minutes. Critical alerts still get through.",
                             key="focus:on", cooldown=0)
        self.bus.publish("focus.started", {"until": self.focus_until.isoformat()})

    def stop_focus(self, completed: bool = False):
        was = self.focus_until is not None
        self.focus_until = None
        self.notifier.set_focus(False)
        if was:
            self.notifier.notify("success" if completed else "info", "focus",
                                 "Focus session complete!" if completed else "Focus mode off",
                                 "Great work - time for a short break." if completed else "Notifications are back on.",
                                 key="focus:off", cooldown=0)
        self.bus.publish("focus.stopped", {"completed": completed})

    @property
    def focus_active(self) -> bool:
        return self.focus_until is not None

    # reports -------------------------------------------------------------
    def today_stats(self, day: str | None = None) -> dict:
        day = day or datetime.now().strftime("%Y-%m-%d")
        sessions = self.db.query("SELECT * FROM work_sessions WHERE start>=? AND start<date(?, '+1 day')", (day, day))
        active = sum(s["active_seconds"] or 0 for s in sessions)
        apps = self.db.query("SELECT app, seconds FROM app_usage WHERE day=? ORDER BY seconds DESC LIMIT 10", (day,))
        acks = lambda k: self.db.scalar("SELECT COUNT(*) FROM notifications WHERE kind=? AND status='ack' AND ts>=? AND ts<date(?, '+1 day')",
                                        (k, day, day), 0)
        done = self.db.scalar("SELECT COUNT(*) FROM tasks WHERE completed_at>=? AND completed_at<date(?, '+1 day')", (day, day), 0)
        return {"day": day, "active_seconds": active, "sessions": len(sessions),
                "longest_session": max([s["active_seconds"] or 0 for s in sessions], default=0),
                "water": acks("water"), "breaks": acks("break"), "stretches": acks("stretch"),
                "apps": apps, "tasks_done": done,
                "idle_supported": self.idle_probe.mode is not None, "apps_supported": self.win_probe.ok}

    # custom reminders -----------------------------------------------------
    def add_reminder(self, title: str, due: datetime | None, message: str = "", repeat_minutes: int = 0,
                     at_time: str = "", days: str = "") -> int:
        rid = self.db.execute("INSERT INTO reminders(title,message,kind,due_at,repeat_minutes,at_time,days,enabled,created_at) "
                              "VALUES(?,?,?,?,?,?,?,1,?)",
                              (title, message, "custom", due.isoformat(sep=" ", timespec="seconds") if due else None,
                               repeat_minutes, at_time, days, now_iso()))
        if at_time and not due:
            self._advance(rid)
        self.bus.publish("reminder.changed", {})
        return rid

    def list_reminders(self) -> list[dict]:
        return self.db.query("SELECT * FROM reminders ORDER BY enabled DESC, due_at IS NULL, due_at")

    def update_reminder(self, rid: int, **f):
        allowed = {"title", "message", "due_at", "repeat_minutes", "at_time", "days", "enabled"}
        f = {k: v for k, v in f.items() if k in allowed}
        if f:
            self.db.execute(f"UPDATE reminders SET {', '.join(k + '=?' for k in f)} WHERE id=?", [*f.values(), rid])
            self.bus.publish("reminder.changed", {})

    def delete_reminder(self, rid: int):
        self.db.execute("DELETE FROM reminders WHERE id=?", (rid,))
        self.bus.publish("reminder.changed", {})

    def _advance(self, rid: int):
        r = self.db.one("SELECT * FROM reminders WHERE id=?", (rid,))
        if not r:
            return
        nxt = None
        now = datetime.now()
        if r["repeat_minutes"]:
            base = parse_ts(r["due_at"]) or now
            nxt = base
            while nxt <= now:
                nxt += timedelta(minutes=r["repeat_minutes"])
        elif r["at_time"]:
            hh, mm = [int(x) for x in r["at_time"].split(":")]
            names = [d for d in r["days"].lower().split(",") if d]
            for i in range(0, 8):
                d = now + timedelta(days=i)
                cand = d.replace(hour=hh, minute=mm, second=0, microsecond=0)
                if cand > now and (not names or d.strftime("%a").lower()[:3] in [n[:3] for n in names]):
                    nxt = cand
                    break
        if nxt:
            self.db.execute("UPDATE reminders SET due_at=? WHERE id=?", (nxt.isoformat(sep=" ", timespec="seconds"), rid))
        else:
            self.db.execute("UPDATE reminders SET enabled=0 WHERE id=?", (rid,))

    def check_reminders(self):
        for r in self.db.query("SELECT * FROM reminders WHERE enabled=1 AND due_at IS NOT NULL AND due_at<=?", (now_iso(),)):
            self.notifier.notify("reminder", "custom", r["title"], r["message"] or "Reminder", key=f"rem:{r['id']}:{r['due_at']}",
                                 cooldown=0, data={"reminder_id": r["id"]})
            self.db.execute("UPDATE reminders SET last_fired=? WHERE id=?", (now_iso(), r["id"]))
            self._advance(r["id"])
            self.bus.publish("reminder.changed", {})

    # deadlines/calendar --------------------------------------------------
    def check_deadlines(self, projects):
        now = datetime.now()
        for d in projects.deadlines(days=2):
            due = parse_ts(d["due_at"])
            if not due:
                continue
            left = due - now
            if left < timedelta(0):
                lvl, bucket, text = "warning", f"over-{now:%Y%m%d}", "is overdue"
            elif left < timedelta(hours=3):
                lvl, bucket, text = "warning", "3h", "is due within 3 hours"
            elif left < timedelta(hours=24):
                lvl, bucket, text = "reminder", "24h", f"is due {human(due, now)}"
            else:
                continue
            label = d["title"] + (f" ({d['project']})" if d.get("project") and d["type"] != "project" else "")
            self.notifier.notify(lvl, "deadline", "Deadline approaching!" if left > timedelta(0) else "Overdue!",
                                 f"“{label}” {text}.", key=f"dl:{d['type']}:{d['id']}:{bucket}", cooldown=3600 * 6,
                                 data={"type": d["type"], "id": d["id"]})

    def check_calendar(self, calendar):
        for e in calendar.upcoming(minutes=15):
            self.notifier.notify("reminder", "calendar", f"Starting soon: {e['title']}",
                                 f"At {e['start'][11:16]}" + (f" - {e['notes']}" if e["notes"] else ""),
                                 key=f"cal:{e['id']}:{e['start']}", cooldown=3600)
