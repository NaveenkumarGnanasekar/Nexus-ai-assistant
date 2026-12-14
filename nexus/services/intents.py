"""Rule-based natural-language command router.

Handles the common commands instantly with no LLM inference (saves CPU/RAM). Anything it does not
understand falls through to the LLM. Vault-related requests are ALWAYS handled here so secrets and
even entry names never reach the model.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta

from .dateparse import human, parse_when


@dataclass
class Reply:
    text: str
    source: str = "rule"
    ui: dict | None = None          # e.g. {"navigate": "vault"}
    mood: str | None = None         # success / warning ...
    speak: bool = True
    extra: dict = field(default_factory=dict)


PRIORITY_WORDS = {"urgent": 1, "high priority": 1, "important": 1, "critical": 1, "low priority": 3, "whenever": 3}


class IntentRouter:
    def __init__(self, ctx):
        self.c = ctx

    def route(self, text: str) -> Reply | None:
        t = text.strip()
        low = t.lower().rstrip(".!? ")
        for fn in (self._vault, self._create_task, self._complete_task, self._show_tasks, self._worked_on, self._attention,
                   self._reminder, self._remember, self._note, self._system, self._reports, self._focus, self._apps,
                   self._files, self._command, self._model, self._calendar, self._docs, self._backup, self._help,
                   self._project_create, self._workspace):
            r = fn(t, low)
            if r:
                return r
        return None

    # vault ---------------------------------------------------------------
    def _vault(self, t, low):
        if re.search(r"\b(vault|password|passwords|api key|api keys|ssh key|ssh credential|access token|secret|credentials?)\b", low) or \
                re.search(r"\b(github|openai|aws|ssh)\b.*\b(token|key|password)\b", low):
            if re.search(r"\block (the |my )?vault\b", low):
                self.c.vault.lock()
                return Reply("Vault locked.", mood="success")
            return Reply("Secrets are handled by the separate encrypted vault - I never see them. I've opened the vault: "
                         "authenticate there and use **Copy** or **Reveal** on the entry you need.",
                         ui={"navigate": "vault", "authenticate": True})
        return None

    # tasks ---------------------------------------------------------------
    def _create_task(self, t, low):
        m = re.match(r"^(?:please\s+)?(?:create|add|make|new)\s+(?:a\s+|an\s+)?(?:new\s+)?task\s*(?:to|for|:|-)?\s*(.+)$", t, re.I)
        if not m:
            m = re.match(r"^(?:please\s+)?(?:remind me to|i need to|todo:?)\s+(.+)$", t, re.I) if re.match(r"^todo", low) else None
        if not m:
            return None
        body = m.group(1).strip()
        due, body = parse_when(body, default_time=time(23, 59))
        prio = 2
        for w, v in PRIORITY_WORDS.items():
            if w in body.lower():
                prio = v
                body = re.sub(w, "", body, flags=re.I).strip(" ,.")
        proj = self.c.projects.find_project(t)
        pid = proj["id"] if proj else None
        mm = re.search(r"\b(?:in|for|under)\s+(?:the\s+)?(?:project\s+)?[“\"']?([\w\- ]{3,40}?)[”\"']?\s*(?:project)?$", body, re.I)
        if not pid and mm:
            cand = self.c.projects.find_project(mm.group(1))
            if cand:
                pid = cand["id"]; body = body[:mm.start()].strip(" ,.")
        body = re.sub(r"^(?:to\s+)", "", body).strip()
        if not body:
            return Reply("What should the task be called?")
        tid = self.c.projects.add_task(body, pid, due, prio)
        where = f" in **{proj['name']}**" if proj else (f" in project #{pid}" if pid else "")
        return Reply(f"✅ Task created{where}: “{body}”" + (f" — due {human(due)}." if due else "."), mood="success",
                     extra={"task_id": tid})

    def _complete_task(self, t, low):
        m = re.match(r"^(?:mark|set)?\s*(?:task\s+)?(.+?)\s+(?:as\s+)?(?:done|complete|completed|finished)$", t, re.I) or \
            re.match(r"^(?:complete|finish|finished|done with|completed)\s+(?:task\s+)?(.+)$", t, re.I)
        if not m:
            return None
        name = m.group(1).strip(" “”\"'")
        task = self.c.projects.get_task(int(name)) if name.isdigit() else self.c.projects.find_task(name)
        if not task:
            return Reply(f"I couldn't find a pending task matching “{name}”.")
        self.c.projects.set_status(task["id"], "done")
        return Reply(f"🎉 Marked “{task['title']}” as done. Nice work!", mood="success")

    def _show_tasks(self, t, low):
        m = re.search(r"\b(?:show|list|what are|display|see|view)\b.*\btasks?\b", low) or re.match(r"^(?:my\s+)?tasks$", low) or \
            re.search(r"\bwhat(?:'s| is)? (?:left|pending|overdue)\b", low)
        if not m:
            return None
        status = "pending"
        for w, s in (("overdue", "overdue"), ("done", "done"), ("completed", "done"), ("finished", "done"), ("doing", "doing")):
            if w in low:
                status = s
        cat = None
        for c in self.c.projects.categories():
            if c.lower() in low and c.lower() not in ("general",):
                cat = c
        proj = self.c.projects.find_project(low)
        word = re.search(r"\b(?:all my|my|all)\s+(?:pending\s+|open\s+|overdue\s+)?(\w+)\s+tasks", low)
        if word and not cat and not proj and word.group(1) not in ("pending", "open", "overdue", "done", "tasks", "the"):
            cat = word.group(1)
        rows = self.c.projects.list_tasks(status, project_id=proj["id"] if proj else None, category=cat)
        if not rows:
            return Reply("You have no matching tasks. 🎉" if status == "pending" else "No matching tasks found.")
        lines = [f"- [{t['status']}] **{t['title']}** — {t['project'] or 'no project'} · {human(t['due_at'])} · P{t['priority']}" for t in rows[:25]]
        return Reply(f"**{len(rows)} {status} task(s)**" + (f" (filter: {cat or proj['name']})" if (cat or proj) else "") + ":\n" + "\n".join(lines),
                     ui={"navigate": "projects"}, speak=False)

    def _worked_on(self, t, low):
        if not re.search(r"what (?:was|were|have) i (?:working on|doing|worked on|done)|what did i (?:do|work on)", low):
            return None
        now = datetime.now()
        today = now.replace(hour=0, minute=0, second=0, microsecond=0)
        if "yesterday" in low:
            s, e, label = today - timedelta(days=1), today, "yesterday"
        elif "last week" in low or "this week" in low:
            s, e, label = today - timedelta(days=7), now, "in the last 7 days"
        else:
            s, e, label = today, now, "today"
        w = self.c.projects.worked_on(s, e)
        out = [f"**Here's what you worked on {label}:**"]
        if w["completed"]:
            out += ["Completed:"] + [f"- ✅ {x['title']} ({x['project'] or '—'})" for x in w["completed"][:10]]
        if w["touched"]:
            out += ["In progress / touched:"] + [f"- 🔧 {x['title']} ({x['project'] or '—'})" for x in w["touched"][:8]]
        if w["history"]:
            out += ["Log:"] + [f"- {h['ts'][5:16]} [{h['project'] or '—'}] {h['text']}" for h in w["history"][:10]]
        if len(out) == 1:
            out.append("I have no recorded activity for that period.")
        return Reply("\n".join(out), speak=False)

    def _attention(self, t, low):
        if not re.search(r"which project.*(attention|need|require|focus)|what (?:needs|requires) my attention|what should i (?:work on|focus on)", low):
            return None
        att = self.c.projects.attention_ranking()
        if not att:
            return Reply("All projects look healthy — nothing urgent today.")
        top = att[0]
        out = [f"**{top['project']['name']}** needs your attention most: " + "; ".join(top["reasons"]) + "."]
        out += [f"- Next: **{a['project']['name']}** — " + "; ".join(a["reasons"][:1]) for a in att[1:3]]
        return Reply("\n".join(out), ui={"navigate": "projects", "project_id": top["project"]["id"]})

    def _project_create(self, t, low):
        m = re.match(r"^(?:create|add|start|new)\s+(?:a\s+)?(?:new\s+)?project\s+(?:called\s+|named\s+)?[“\"']?(.+?)[”\"']?(?:\s+(?:in|for)\s+(?:category\s+)?(\w+))?$", t, re.I)
        if not m:
            return None
        name = m.group(1).strip()
        due, name = parse_when(name)
        pid = self.c.projects.create_project(name, category=(m.group(2) or "general").lower(), deadline=due)
        return Reply(f"📁 Project **{name}** is ready.", mood="success", ui={"navigate": "projects", "project_id": pid})

    # reminders / memory / notes -------------------------------------------
    def _reminder(self, t, low):
        m = re.match(r"^(?:please\s+)?remind me\s+(?:to\s+)?(.+)$", t, re.I) or re.match(r"^set (?:a )?reminder\s+(?:to\s+|for\s+)?(.+)$", t, re.I)
        if not m:
            return None
        body = m.group(1)
        due, what = parse_when(body, default_time=time(9, 0))
        rep = 0
        r = re.search(r"\bevery\s+(\d+)?\s*(minutes?|hours?|days?)\b", what, re.I)
        if r:
            n = int(r.group(1) or 1)
            rep = n * {"m": 1, "h": 60, "d": 1440}[r.group(2)[0].lower()]
            what = (what[:r.start()] + what[r.end():]).strip(" ,.")
            due = due or datetime.now() + timedelta(minutes=rep)
        if not due:
            return Reply("When should I remind you? Try “remind me to stretch in 30 minutes”.")
        self.c.productivity.add_reminder(what or "Reminder", due, repeat_minutes=rep)
        return Reply(f"⏰ I'll remind you to “{what}” {human(due)}" + (f", repeating every {rep} min." if rep else "."), mood="success")

    def _remember(self, t, low):
        m = re.match(r"^(?:please\s+)?(?:remember|keep in mind|note to self)(?:\s+that)?[:,]?\s+(.+)$", t, re.I)
        if not m:
            return None
        proj = self.c.projects.find_project(t)
        mid = self.c.memory.add(m.group(1), "fact", proj["id"] if proj else None)
        if mid is None:
            return Reply("I won't store that — it looks like a secret. Please use the Vault for passwords and keys.", mood="warning")
        return Reply("🧠 Got it, I'll remember that.", mood="success")

    def _note(self, t, low):
        m = re.match(r"^(?:take|create|write|make|add)\s+(?:a\s+)?note(?:\s+(?:titled|called|named)\s+[“\"']?(.+?)[”\"']?)?\s*[:\-]\s*(.+)$", t, re.I | re.S)
        if not m:
            return None
        title = m.group(1) or m.group(2)[:40]
        p = self.c.automation.create_note(title, m.group(2))
        self.c.rag.index_in_background()
        return Reply(f"📝 Note saved to `{p}`.", mood="success")

    # system / reports / focus ----------------------------------------------
    def _system(self, t, low):
        if re.search(r"(how is|how's|check|status of|show).*(laptop|computer|system|pc|machine|cpu|gpu|ram|memory|battery|disk|storage|temperature|temp)\b", low) or \
                re.search(r"^(system|laptop) (status|health)$", low) or re.search(r"\b(cpu|gpu) temp", low):
            return Reply(self.c.monitor.summary_text(), ui={"navigate": "monitor"})
        return None

    def _reports(self, t, low):
        r = self.c.reports
        if re.search(r"morning briefing|brief me|daily briefing|good morning nexus", low):
            return Reply(r.morning_briefing(), speak=False, ui={"navigate": "reports"})
        if re.search(r"(daily|today'?s?) (report|summary)|summar(y|ise|ize) my day", low):
            return Reply(r.daily_report(), speak=False)
        if re.search(r"weekly (report|summary)", low):
            return Reply(r.weekly_report(), speak=False)
        if re.search(r"performance report|system report", low):
            return Reply(r.performance_report(), speak=False)
        if re.search(r"app(lication)? usage|screen time", low):
            return Reply(r.app_usage_report(), speak=False)
        return None

    def _focus(self, t, low):
        if re.search(r"^(start|enable|begin|turn on)\s+(a\s+)?focus( mode| session)?", low):
            m = re.search(r"(\d+)\s*min", low)
            self.c.productivity.start_focus(int(m.group(1)) if m else None)
            return Reply("🎯 Focus mode on. I'll keep non-critical notifications quiet.", mood="success")
        if re.search(r"^(stop|end|disable|turn off)\s+focus", low):
            self.c.productivity.stop_focus()
            return Reply("Focus mode ended.")
        if re.search(r"i (drank|had) (some )?water|drank water", low):
            self.c.productivity.reset("water")
            return Reply("💧 Nice — water timer reset.", mood="success")
        if re.search(r"i took a break|taking a break done", low):
            self.c.productivity.reset("break")
            return Reply("☕ Break logged. Timer reset.", mood="success")
        return None

    # automation ---------------------------------------------------------
    def _apps(self, t, low):
        m = re.match(r"^(?:please\s+)?(?:open|launch|start|run)\s+(?:the\s+|a\s+|my\s+)?(.+?)(?:\s+(?:app|application))?$", low)
        if not m or low.startswith(("open file", "open folder", "open directory")):
            return None
        name = m.group(1)
        if re.match(r"^(project|task|vault|settings|dashboard|chat|notifications?)\b", name):
            pages = {"project": "projects", "task": "projects", "notification": "notifications"}
            key = re.match(r"^(\w+?)s?\b", name).group(1)
            return Reply(f"Opening {name}.", ui={"navigate": pages.get(key, key)}, speak=False)
        if name.startswith("terminal") or name == "a terminal":
            mm = re.search(r"(?:in|at)\s+(\S+)$", name)
            return Reply(self.c.automation.launch_terminal(mm.group(1) if mm else None))
        return Reply(self.c.automation.open_app(name))

    def _files(self, t, low):
        m = re.match(r"^(?:find|search for|locate|search)\s+(?:the\s+)?(?:file|files|folder)s?\s+(?:named\s+|called\s+|for\s+)?[“\"']?(.+?)[”\"']?$", t, re.I)
        if m:
            res = self.c.automation.search_files(m.group(1))
            return Reply("\n".join(f"- `{p}`" for p in res) if res else "No matching files found.", speak=False)
        m = re.match(r"^(?:list|ls|show)\s+(?:the\s+)?(?:files|contents)\s+(?:in|of)\s+(\S+)$", t, re.I)
        if m:
            return Reply(self.c.automation.list_dir(m.group(1)), speak=False)
        return None

    def _command(self, t, low):
        m = re.match(r"^(?:run|execute)\s+(?:the\s+)?(?:command\s*)?[:`]?\s*(.+?)`?$", t, re.I) if re.match(r"^(run|execute)\s+(the\s+)?command|^(run|execute)\s*[:`]", low) else None
        if not m:
            return None
        res = self.c.automation.run_command(m.group(1))
        return Reply(f"```\n{res['output']}\n```", mood="success" if res["ok"] else "warning", speak=False)

    def _workspace(self, t, low):
        m = re.match(r"^(?:show|describe|explain|map)\s+(?:the\s+)?(?:structure|tree|layout)\s+(?:of\s+)?(\S+)$", t, re.I)
        if m:
            return Reply("```\n" + self.c.rag.describe_tree(m.group(1)) + "\n```", speak=False)
        m = re.match(r"^(?:grep|search code for|find in (?:code|workspace))\s+(.+)$", t, re.I)
        if m:
            res = self.c.rag.grep(m.group(1))
            return Reply("```\n" + "\n".join(res) + "\n```" if res else "No matches in your workspaces.", speak=False)
        return None

    def _model(self, t, low):
        m = re.match(r"^(?:switch|change|use)\s+(?:the\s+)?model\s+(?:to\s+)?(\S+)$", low)
        if not m:
            return None
        want = m.group(1)
        hit = [x for x in self.c.ai.chat_models() if want in x.lower()]
        if not hit:
            return Reply(f"No installed model matches “{want}”. Installed: {', '.join(self.c.ai.chat_models()) or 'none'}")
        self.c.ai.set_model(hit[0])
        return Reply(f"Switched to **{hit[0]}**.", mood="success")

    def _calendar(self, t, low):
        if re.search(r"(what'?s|what is|show).*(calendar|schedule|agenda)|my (schedule|agenda)", low):
            ev = self.c.calendar.next_days(7 if "week" in low else 1)
            if "today" in low or "week" not in low:
                ev = self.c.calendar.today() or ev
            return Reply("\n".join(f"- {e['start'][5:16]} {e['title']}" for e in ev) or "Your calendar is clear.", speak=False)
        m = re.match(r"^(?:add|schedule|create)\s+(?:a\s+)?(?:calendar\s+)?(?:event|meeting)\s+(.+)$", t, re.I)
        if m:
            when, title = parse_when(m.group(1), default_time=time(9, 0))
            if not when:
                return Reply("When is it? Try “schedule a meeting with Sam tomorrow at 3pm”.")
            self.c.calendar.add(title or "Event", when)
            return Reply(f"📅 Added “{title}” for {human(when)}.", mood="success")
        return None

    def _docs(self, t, low):
        m = re.match(r"^(?:search|look up|find)\s+(?:my\s+)?(?:docs?|documentation|notes|knowledge)\s+(?:for|about)\s+(.+)$", t, re.I)
        if not m:
            return None
        hits = self.c.rag.search(m.group(1), k=5, min_score=0.05)
        if not hits:
            return Reply("Nothing relevant indexed yet. Add workspace folders in Settings → Workspace and press “Reindex”.")
        return Reply("\n\n".join(f"**{h['meta'].get('path', '?')}**\n> {h['text'][:260].strip()}…" for h in hits), speak=False)

    def _backup(self, t, low):
        if re.search(r"^(back ?up|run (a )?backup)( now| everything)?$", low):
            p = self.c.backup.run()
            return Reply(f"💾 Backup saved: `{p}`" if p else "Backup failed — see the log.", mood="success" if p else "warning")
        return None

    def _help(self, t, low):
        if low in ("help", "what can you do", "commands", "/help"):
            return Reply("""**Things you can say**
- *Create a task to finish my AMR navigation implementation by Sunday*
- *Show all my pending robotics tasks* · *Which project needs my attention today?*
- *What was I working on yesterday?* · *Morning briefing* · *Daily report*
- *Remind me to stretch in 30 minutes* · *Start focus mode 50 minutes*
- *Remember that the lidar frame is base_scan* · *Take a note: …*
- *How is my laptop?* · *Open terminal* · *Open firefox* · *Find file nav2_params*
- *Run command: ros2 topic list* (anything risky asks you first)
- *Search docs for costmap inflation* · *Back up now* · *Switch model to qwen*
Anything else goes to your local LLM.""", speak=False)
        return None
