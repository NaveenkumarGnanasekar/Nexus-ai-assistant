"""Briefings and reports (deterministic - no LLM inference needed)."""
from __future__ import annotations

from datetime import datetime, timedelta

from ..core.db import parse_ts
from .dateparse import human


def _dur(sec: float) -> str:
    sec = int(sec)
    return f"{sec // 3600}h {sec % 3600 // 60}m" if sec >= 3600 else f"{sec // 60}m"


class ReportService:
    def __init__(self, db, projects, productivity, calendar, monitor, notifier):
        self.db, self.projects, self.prod, self.cal, self.mon, self.notifier = db, projects, productivity, calendar, monitor, notifier

    def morning_briefing(self) -> str:
        now = datetime.now()
        h = "morning" if now.hour < 12 else "afternoon" if now.hour < 18 else "evening"
        out = [f"## Good {h}! Here's your briefing for {now:%A, %d %B}"]
        att = self.projects.attention_ranking()
        if att:
            out.append("### Needs your attention")
            out += [f"- **{a['project']['name']}** — " + "; ".join(a["reasons"][:2]) for a in att[:3]]
        today_end = now.replace(hour=23, minute=59)
        due = [d for d in self.projects.deadlines(days=7) if d["due_at"] <= today_end.isoformat(sep=" ") or d["due_at"] < now.isoformat(sep=" ")]
        if due:
            out.append("### Due today / overdue")
            out += [f"- {d['title']} ({d['project'] or 'no project'}) — {human(d['due_at'], now)}" for d in due[:8]]
        up = [d for d in self.projects.deadlines(days=7, include_overdue=False) if d not in due]
        if up:
            out.append("### Coming up this week")
            out += [f"- {d['title']} — {human(d['due_at'], now)}" for d in up[:6]]
        ev = self.cal.today()
        if ev:
            out.append("### Calendar today")
            out += [f"- {e['start'][11:16]} {e['title']}" for e in ev]
        y = self.prod.today_stats((now - timedelta(days=1)).strftime("%Y-%m-%d"))
        if y["active_seconds"]:
            out.append(f"### Yesterday\nYou were active for {_dur(y['active_seconds'])} and completed {y['tasks_done']} task(s).")
        out.append("### Laptop\n" + self.mon.summary_text())
        if len(out) == 2:
            out.insert(1, "Nothing urgent. Add projects and tasks to get a richer briefing.")
        return "\n\n".join(out) if len(out) > 1 else out[0]

    def daily_report(self, day: datetime | None = None) -> str:
        day = day or datetime.now()
        start = day.replace(hour=0, minute=0, second=0, microsecond=0)
        w = self.projects.worked_on(start, start + timedelta(days=1))
        st = self.prod.today_stats(start.strftime("%Y-%m-%d"))
        o = [f"# Daily report — {start:%A %d %B %Y}", "## Productivity",
             f"- Active time: **{_dur(st['active_seconds'])}** in {st['sessions']} session(s); longest {_dur(st['longest_session'])}",
             f"- Breaks acknowledged: {st['breaks']} · water reminders: {st['water']} · stretches: {st['stretches']}",
             f"- Tasks completed: **{st['tasks_done']}**"]
        if not st["idle_supported"]:
            o.append("- _Idle detection unavailable (install xprintidle) — active time assumes the app was in use._")
        if st["apps"]:
            o.append("## Application usage")
            o += [f"- {a['app']}: {_dur(a['seconds'])}" for a in st["apps"][:8]]
        elif not st["apps_supported"]:
            o.append("## Application usage\n_Not available on Wayland / without xdotool (sudo apt install xdotool)._")
        if w["completed"]:
            o.append("## Completed")
            o += [f"- ✅ {t['title']} ({t['project'] or '—'})" for t in w["completed"]]
        if w["history"]:
            o.append("## Development history")
            o += [f"- {h['ts'][11:16]} [{h['project'] or '—'}] {h['text']}" for h in w["history"][:15]]
        o.append("## Tomorrow")
        tm = [d for d in self.projects.deadlines(days=2, include_overdue=True)][:6]
        o += [f"- {d['title']} — {human(d['due_at'])}" for d in tm] or ["- Nothing due."]
        return "\n\n".join(o)

    def weekly_report(self) -> str:
        now = datetime.now()
        start = (now - timedelta(days=6)).replace(hour=0, minute=0, second=0, microsecond=0)
        rows, total = [], 0.0
        for i in range(7):
            d = start + timedelta(days=i)
            s = self.prod.today_stats(d.strftime("%Y-%m-%d"))
            total += s["active_seconds"]
            rows.append(f"| {d:%a %d %b} | {_dur(s['active_seconds'])} | {s['tasks_done']} | {s['breaks']} |")
        o = [f"# Weekly report — {start:%d %b} to {now:%d %b %Y}", f"Total active time: **{_dur(total)}**",
             "| Day | Active | Tasks done | Breaks |\n|---|---|---|---|\n" + "\n".join(rows), "## Project progress"]
        for p in self.projects.list_projects():
            o.append(f"- **{p['name']}** — {p['progress'] * 100:.0f}% complete, {p['open_tasks']} open task(s)")
        overdue = self.projects.list_tasks("overdue")
        if overdue:
            o.append("## Overdue\n" + "\n".join(f"- {t['title']} ({t['project'] or '—'}) — {human(t['due_at'])}" for t in overdue[:10]))
        apps = self.db.query("SELECT app, SUM(seconds) s FROM app_usage WHERE day>=? GROUP BY app ORDER BY s DESC LIMIT 8",
                             (start.strftime("%Y-%m-%d"),))
        if apps:
            o.append("## Top applications\n" + "\n".join(f"- {a['app']}: {_dur(a['s'])}" for a in apps))
        return "\n\n".join(o)

    def performance_report(self) -> str:
        r = self.db.one("SELECT AVG(cpu) c, MAX(cpu) cm, AVG(ram) r, MAX(ram) rm, AVG(cpu_temp) t, MAX(cpu_temp) tm, MAX(gpu_temp) gm, "
                        "MAX(disk) d, MIN(battery) b, COUNT(*) n FROM metrics WHERE ts>=datetime('now','localtime','-24 hours')")
        o = ["# System performance report", "## Now", self.mon.summary_text()]
        if r and r["n"]:
            f = lambda v, u="%": "n/a" if v is None else f"{v:.0f}{u}"
            o += ["## Last 24 hours (sampled every minute)",
                  f"- CPU: avg {f(r['c'])}, peak {f(r['cm'])}", f"- RAM: avg {f(r['r'])}, peak {f(r['rm'])}",
                  f"- CPU temperature: avg {f(r['t'], '°C')}, peak {f(r['tm'], '°C')}", f"- GPU temperature peak: {f(r['gm'], '°C')}",
                  f"- Root disk peak usage: {f(r['d'])}", f"- Lowest battery: {f(r['b'])}"]
        else:
            o.append("_History is still being collected (one sample per minute)._")
        alerts = self.db.query("SELECT ts,level,title FROM notifications WHERE kind='system' AND ts>=datetime('now','localtime','-24 hours') ORDER BY id DESC LIMIT 10")
        if alerts:
            o.append("## Alerts\n" + "\n".join(f"- {a['ts'][11:16]} [{a['level']}] {a['title']}" for a in alerts))
        return "\n\n".join(o)

    def app_usage_report(self, days: int = 7) -> str:
        since = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
        apps = self.db.query("SELECT app, SUM(seconds) s FROM app_usage WHERE day>=? GROUP BY app ORDER BY s DESC LIMIT 15", (since,))
        if not apps:
            return "No application usage recorded yet. (Needs an X11 session with xdotool or xprop.)"
        return f"# Application usage — last {days} days\n\n" + "\n".join(f"- **{a['app']}** — {_dur(a['s'])}" for a in apps)
