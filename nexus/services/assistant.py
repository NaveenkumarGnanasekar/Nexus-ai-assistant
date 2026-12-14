"""The brain: guard -> rule router -> LLM with memory + RAG context, streaming and safe action execution."""
from __future__ import annotations

import json
import logging
import re
import threading
from datetime import datetime, time

from ..core.logsetup import looks_like_secret
from .dateparse import human, parse_when
from .intents import IntentRouter, Reply

log = logging.getLogger("nexus.assistant")

SYSTEM_PROMPT = """You are NEXUS, a private AI assistant running 100% locally on the user's Ubuntu laptop.
You are also an expert robotics and software engineering companion: ROS 2 (Humble and newer), Nav2, SLAM, TF2, URDF/Xacro, Gazebo, LiDAR, RealSense, OpenCV, Python, C++, Ubuntu, SolidWorks and mobile robotics.
Style: concise, friendly, accurate. Use Markdown; put code in fenced blocks. Prefer step-by-step debugging: ask for the exact error/log when it is missing, explain the likely cause, then give a fix.
Security: you never see or reveal passwords, API keys or tokens - those live in a separate encrypted vault. If asked for one, tell the user to open the Vault. Never suggest destructive commands without clearly warning about them.
You may perform actions by appending lines of the exact form <action>{"name":"...","args":{...}}</action> at the END of your reply. Allowed actions:
 create_task {title, project?, due?, priority?(1-3)} | complete_task {title} | create_reminder {title, when} | remember {text}
 open_app {name} | search_files {query} | run_command {command} (the user must approve) | create_note {title, text} | search_docs {query} | start_focus {minutes?}
Only emit an action when the user clearly asks for it, and never claim something was done unless you emitted the action."""

TAG_OPEN, TAG_CLOSE = "<action>", "</action>"
ACTION_RE = re.compile(r"<action>\s*(\{.*?\})\s*</action>", re.S)
DEBUG_HINT = re.compile(r"traceback|error:|exception|segfault|undefined reference|cannot find|failed to|\[ERROR\]|CMake Error|colcon|ament|rclpy|not found", re.I)


class StreamFilter:
    """Hides <action>…</action> blocks from streamed text."""

    def __init__(self):
        self.buf, self.hidden = "", False

    def feed(self, chunk: str) -> str:
        self.buf += chunk
        out = ""
        while True:
            if self.hidden:
                i = self.buf.find(TAG_CLOSE)
                if i < 0:
                    self.buf = self.buf[-len(TAG_CLOSE):]
                    return out
                self.buf = self.buf[i + len(TAG_CLOSE):]
                self.hidden = False
            i = self.buf.find(TAG_OPEN)
            if i >= 0:
                out += self.buf[:i]
                self.buf = self.buf[i + len(TAG_OPEN):]
                self.hidden = True
                continue
            keep = 0
            for n in range(min(len(TAG_OPEN) - 1, len(self.buf)), 0, -1):
                if TAG_OPEN.startswith(self.buf[-n:]):
                    keep = n
                    break
            out += self.buf[:len(self.buf) - keep]
            self.buf = self.buf[len(self.buf) - keep:]
            return out

    def flush(self) -> str:
        out = "" if self.hidden else self.buf
        self.buf = ""
        return out


class Assistant:
    def __init__(self, ctx):
        self.c = ctx
        self.router = IntentRouter(ctx)
        self._lock = threading.Lock()
        self._cancel = threading.Event()

    def cancel(self):
        self._cancel.set()
        self.c.ai.cancel()

    # public --------------------------------------------------------------
    def respond(self, text: str, on_token=None) -> Reply:
        """Blocking; call from a worker thread. on_token(str) receives visible streamed text."""
        bus = self.c.bus
        self._cancel.clear()
        text = text.strip()
        if not text:
            return Reply("")
        conv = self.c.memory.current_conversation()
        if looks_like_secret(text):
            bus.publish("chat.reply", {"text": "", "source": "guard"})
            return Reply("⚠ That looks like a password or API key. I didn't store it or send it to the model. "
                         "Please keep secrets in the **Vault**.", source="guard", mood="warning", speak=False)
        self.c.memory.add_message(conv, "user", text)
        bus.publish("ai.state", {"state": "thinking"})
        try:
            reply = self.router.route(text)
            if reply is None:
                reply = self._llm(text, conv, on_token)
            elif on_token:
                on_token(reply.text)
        except Exception as e:
            log.exception("assistant failure")
            reply = Reply(f"Something went wrong: {e}", source="error", mood="warning", speak=False)
        if reply.text:
            self.c.memory.add_message(conv, "assistant", reply.text)
        self._after(text, reply, conv)
        bus.publish("ai.state", {"state": "idle"})
        bus.publish("chat.reply", {"text": reply.text, "source": reply.source, "mood": reply.mood, "ui": reply.ui})
        return reply

    # LLM path -----------------------------------------------------------
    def _context(self, text: str) -> str:
        c = self.c
        now = datetime.now()
        parts = [f"Current time: {now:%A %d %B %Y, %H:%M}."]
        projs = c.projects.list_projects()[:6]
        if projs:
            parts.append("Active projects: " + "; ".join(f"{p['name']} ({p['open_tasks']} open, {p['progress'] * 100:.0f}%)" for p in projs))
        if c.ai.cloud and not c.cfg.get("ai.cloud_share_context", True):
            return "\n\n".join(parts)  # privacy switch: keep memories/documents local when using a cloud model
        prefs = [m["text"] for m in c.memory.list("preference", limit=5)]
        if prefs:
            parts.append("User preferences: " + " | ".join(prefs))
        k = int(c.cfg.get("ai.memory_top_k", 4))
        mem = c.memory.recall(text, k=k)
        if mem:
            parts.append("Relevant memories:\n" + "\n".join(f"- [{m['kind']}] {m['text'][:300]}" for m in mem[:k + 3]))
        if len(text) > 12 and c.vectors.count("doc") > 0:
            docs = c.rag.search(text, k=int(c.cfg.get("ai.rag_top_k", 3)), min_score=0.18)
            if docs:
                parts.append("Relevant local documents:\n" + "\n".join(
                    f"[{h['meta'].get('path', '?')}]\n{h['text'][:700]}" for h in docs))
        if c.productivity.focus_active:
            parts.append("The user is in focus mode; keep answers brief.")
        return "\n\n".join(parts)

    def _history(self, conv: int) -> list[dict]:
        turns = int(self.c.cfg.get("ai.history_turns", 12))
        budget = int(self.c.cfg.get("ai.num_ctx", 4096) * 2.2)  # chars
        rows = self.c.memory.messages(conv, limit=turns * 2)[:-1]  # exclude the new user msg (added below)
        out, used = [], 0
        for r in reversed(rows):
            used += len(r["content"])
            if used > budget:
                break
            out.append({"role": r["role"], "content": r["content"]})
        return list(reversed(out))

    def _llm(self, text: str, conv: int, on_token) -> Reply:
        c = self.c
        if not c.ai.ensure_server():
            if c.ai.provider == "groq":
                why = ("No Groq API key is set. Open **Settings → AI model**, paste your key (never paste it in chat) and press *Save key*."
                       if not c.ai.groq.has_key() else f"I can't reach Groq right now: {c.ai.groq.last_error}.")
                return Reply(why + " Rule-based commands (tasks, reminders, notes, system status, reports) still work offline — type **help**. "
                             "You can also switch to local Ollama in Settings.", source="error", mood="warning", speak=False)
            return Reply(f"I can't reach Ollama at `{c.ai.host}`. Start it with `ollama serve` (or `systemctl start ollama`). "
                         "Rule-based commands such as tasks, reminders, notes, system status and reports still work offline — type **help**.",
                         source="error", mood="warning", speak=False)
        model = c.ai.current_model()
        if not model:
            return Reply("No chat model is available. Pick one in Settings → AI model (for Ollama: `ollama pull qwen2.5:7b`).",
                         source="error", mood="warning", speak=False)
        sys_msg = SYSTEM_PROMPT + "\n\n" + self._context(text)
        msgs = [{"role": "system", "content": sys_msg}] + self._history(conv) + [{"role": "user", "content": text}]
        filt, visible, raw = StreamFilter(), [], []
        c.bus.publish("ai.state", {"state": "thinking", "model": model})
        first = True
        for piece in c.ai.chat_stream(msgs, model):
            raw.append(piece)
            vis = filt.feed(piece)
            if vis:
                if first:
                    c.bus.publish("ai.state", {"state": "speaking", "model": model})
                    first = False
                visible.append(vis)
                if on_token:
                    on_token(vis)
            if self._cancel.is_set():
                break
        tail = filt.flush()
        if tail:
            visible.append(tail)
            if on_token:
                on_token(tail)
        note = c.ai.consume_notice()
        if note:
            visible.append("\n\n" + note)
            if on_token:
                on_token("\n\n" + note)
        full, shown = "".join(raw), "".join(visible).strip()
        notes = self._run_actions(full)
        if notes:
            shown += "\n\n" + "\n".join(notes)
        return Reply(shown or "(no response)", source="llm", extra={"model": model})

    # actions ------------------------------------------------------------
    def _run_actions(self, full: str) -> list[str]:
        notes = []
        for m in ACTION_RE.finditer(full):
            try:
                a = json.loads(m.group(1))
                notes.append(self.execute_action(a.get("name", ""), a.get("args", {}) or {}))
            except Exception as e:
                notes.append(f"⚠ Could not run an action: {e}")
        return [n for n in notes if n]

    def execute_action(self, name: str, a: dict) -> str:
        c = self.c
        s = lambda k: str(a.get(k, "")).strip()
        if name == "create_task":
            due = None
            if s("due"):
                due, _ = parse_when(s("due"))
            proj = c.projects.find_project(s("project")) if s("project") else None
            pr = int(a.get("priority", 2)) if str(a.get("priority", "2")).isdigit() else 2
            c.projects.add_task(s("title"), proj["id"] if proj else None, due, min(3, max(1, pr)))
            return f"✅ Task created: {s('title')}" + (f" (due {human(due)})" if due else "")
        if name == "complete_task":
            t = c.projects.find_task(s("title"))
            if t:
                c.projects.set_status(t["id"], "done")
                return f"✅ Completed: {t['title']}"
            return f"⚠ No pending task matches “{s('title')}”."
        if name == "create_reminder":
            due, _ = parse_when(s("when"), default_time=time(9, 0))
            if not due:
                return "⚠ I couldn't understand when to remind you."
            c.productivity.add_reminder(s("title") or "Reminder", due)
            return f"⏰ Reminder set for {human(due)}: {s('title')}"
        if name == "remember":
            return "🧠 Remembered." if c.memory.add(s("text")) else "⚠ Not stored (looks like a secret)."
        if name == "open_app":
            return c.automation.open_app(s("name"))
        if name == "search_files":
            res = c.automation.search_files(s("query"))
            return "Files:\n" + "\n".join(f"- `{p}`" for p in res[:15]) if res else "No files found."
        if name == "run_command":
            r = c.automation.run_command(s("command"))
            return f"```\n{r['output'][:3000]}\n```"
        if name == "create_note":
            p = c.automation.create_note(s("title") or "Note", s("text"))
            c.rag.index_in_background()
            return f"📝 Note saved: `{p}`"
        if name == "search_docs":
            hits = c.rag.search(s("query"), k=4, min_score=0.05)
            return "\n".join(f"- `{h['meta'].get('path')}`" for h in hits) or "No matching documents."
        if name == "start_focus":
            c.productivity.start_focus(int(a["minutes"]) if str(a.get("minutes", "")).isdigit() else None)
            return "🎯 Focus mode started."
        return f"⚠ Unknown action “{name}” ignored."

    # bookkeeping ---------------------------------------------------------
    def _after(self, text: str, reply: Reply, conv: int):
        c = self.c
        try:
            msgs = c.memory.messages(conv, limit=3)
            if len(msgs) <= 2:
                c.memory.set_title(conv, text[:50])
            proj = c.projects.find_project(text)
            if proj:
                c.projects.log(proj["id"], "chat", f"Discussed: {text[:140]}")
            if reply.source == "llm" and (DEBUG_HINT.search(text) or text.lower().startswith("/debug")):
                c.memory.add(f"Debugging session — Q: {text[:350]} | A: {reply.text[:450]}", "debug", proj["id"] if proj else None)
            if reply.source == "llm" and c.cfg.get("ai.auto_extract_memories") and len(text) > 40:
                pass  # opt-in extraction kept conservative: handled by explicit "remember" and debug logging
        except Exception:
            log.exception("post-reply bookkeeping failed")
