"""Desktop automation with a strict safety classifier. Destructive actions always need confirmation."""
from __future__ import annotations

import configparser
import logging
import os
import re
import shlex
import shutil
import subprocess
import threading
from datetime import datetime
from pathlib import Path
from typing import Callable

import psutil

from ..core.config import data_dir, user_dir
from ..core.logsetup import redact
from .rag import SKIP_DIRS

log = logging.getLogger("nexus.automation")
ConfirmFn = Callable[[str, str, str], bool]  # (title, detail, risk) -> allowed

SAFE_CMDS = {"ls", "pwd", "cat", "head", "tail", "echo", "whoami", "date", "uname", "df", "du", "free", "uptime", "ps",
             "which", "env", "printenv", "lsb_release", "nvidia-smi", "sensors", "lscpu", "lsusb", "lspci", "lsblk",
             "wc", "grep", "rg", "find", "tree", "stat", "file", "hostname", "id", "sort", "uniq", "ip", "ping", "nproc",
             "colcon-list", "rosdep"}
SAFE_PAIRS = {("git", "status"), ("git", "log"), ("git", "diff"), ("git", "branch"), ("git", "remote"), ("git", "show"),
              ("apt", "list"), ("pip", "list"), ("pip", "show"), ("ros2", "topic"), ("ros2", "node"), ("ros2", "service"),
              ("ros2", "pkg"), ("ros2", "interface"), ("ros2", "param"), ("ros2", "doctor"), ("ros2", "action"),
              ("docker", "ps"), ("docker", "images"), ("systemctl", "status"), ("snap", "list")}
BLOCKED = [r"\brm\s+(-\w*\s+)*-\w*[rf]\w*\s+(/|/\*|~|~/|\$HOME)\s*($|[;&|])", r":\(\)\s*\{", r"\bmkfs(\.\w+)?\b",
           r"\bdd\b[^|;]*\bof=/dev/", r">\s*/dev/sd", r"chmod\s+-R\s+0?777\s+/\s*($|[;&|])", r"\bshred\b[^|;]*/dev/"]
DESTRUCTIVE = [r"\brm\b", r"\brmdir\b", r"\bmv\b", r"\bdd\b", r"\bshutdown\b", r"\breboot\b", r"\bpoweroff\b", r"\bhalt\b",
               r"\bkill(all)?\b", r"\bpkill\b", r"\bchmod\b", r"\bchown\b", r"\bsudo\b", r"\bapt(-get)?\s+(remove|purge|autoremove|install|upgrade|dist-upgrade)",
               r"\bpip3?\s+(uninstall|install)", r"\bgit\s+(reset\s+--hard|clean|push\s+(-f|--force)|checkout\s+--|rebase|stash\s+drop|branch\s+-D)",
               r"(?<![>])>(?![>&])\s*[^\s&|]", r"\btruncate\b", r"\bcrontab\s+-r", r"\bsystemctl\s+(stop|disable|mask|restart|kill)",
               r"\bdocker\s+(rm|rmi|system\s+prune|volume\s+rm|kill|stop)", r"\bsnap\s+remove", r"\buserdel\b", r"\bpasswd\b",
               r"\bcolcon\s+build\b.*--cmake-clean", r"\|\s*(ba)?sh\b", r"\bsed\s+-i", r"\bfind\b.*(-delete|-exec)"]


def classify(cmd: str) -> str:
    """Return 'safe' | 'normal' | 'destructive' | 'blocked'."""
    for p in BLOCKED:
        if re.search(p, cmd):
            return "blocked"
    for p in DESTRUCTIVE:
        if re.search(p, cmd):
            return "destructive"
    segs = [s.strip() for s in re.split(r"\|\||&&|;|\|", cmd) if s.strip()]
    if "`" in cmd or "$(" in cmd or not segs:
        return "normal"
    for seg in segs:
        try:
            toks = shlex.split(seg)
        except ValueError:
            return "normal"
        toks = [t for t in toks if "=" not in t.split("/")[0] or t.startswith("-")] or toks
        if not toks:
            return "normal"
        if toks[0] in SAFE_CMDS or (len(toks) > 1 and (toks[0], toks[1]) in SAFE_PAIRS):
            continue
        return "normal"
    return "safe"


ALIASES = {"browser": ["firefox", "google-chrome", "chromium", "chromium-browser"], "files": ["nautilus", "thunar", "dolphin"],
           "file manager": ["nautilus", "thunar", "dolphin"], "calculator": ["gnome-calculator", "kcalc"],
           "code": ["code", "codium"], "vscode": ["code"], "settings": ["gnome-control-center"],
           "text editor": ["gedit", "gnome-text-editor", "kate"], "system monitor": ["gnome-system-monitor"],
           "rviz": ["rviz2"], "gazebo": ["gazebo", "gz"], "solidworks": [], "terminal": []}


class AutomationService:
    def __init__(self, cfg, bus):
        self.cfg, self.bus = cfg, bus
        self.confirm: ConfirmFn | None = None
        self.notes_dir = user_dir() / "notes"
        self.notes_dir.mkdir(exist_ok=True)
        self.audit_path = data_dir() / "audit.log"
        self.wayland = os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"
        self._apps: list[dict] | None = None

    def _audit(self, what: str):
        try:
            with open(self.audit_path, "a", encoding="utf-8") as f:
                f.write(f"{datetime.now().isoformat(timespec='seconds')} {redact(what)}\n")
        except OSError:
            pass

    def ask(self, title: str, detail: str, risk: str) -> bool:
        if not self.confirm:
            return False  # headless default: deny
        try:
            return bool(self.confirm(title, detail, risk))
        except Exception:
            return False

    # applications --------------------------------------------------------
    def installed_apps(self) -> list[dict]:
        if self._apps is not None:
            return self._apps
        apps = []
        dirs = ["/usr/share/applications", "/usr/local/share/applications", str(Path.home() / ".local/share/applications"),
                "/var/lib/flatpak/exports/share/applications", str(Path.home() / ".local/share/flatpak/exports/share/applications"),
                "/var/lib/snapd/desktop/applications"]
        for d in dirs:
            for f in Path(d).glob("*.desktop") if Path(d).exists() else []:
                cp = configparser.ConfigParser(interpolation=None, strict=False)
                try:
                    cp.read(f, encoding="utf-8")
                    e = cp["Desktop Entry"]
                    if e.get("NoDisplay", "false").lower() == "true" or e.get("Type") != "Application":
                        continue
                    apps.append({"name": e.get("Name", f.stem), "exec": re.sub(r"%[a-zA-Z]", "", e.get("Exec", "")).strip(),
                                 "id": f.name, "generic": e.get("GenericName", ""), "keywords": e.get("Keywords", "")})
                except Exception:
                    continue
        self._apps = apps
        return apps

    def open_app(self, name: str) -> str:
        name = name.strip().lower()
        if name in ("terminal", "a terminal", "console"):
            return self.launch_terminal()
        cands = ALIASES.get(name, [name])
        for c in cands:
            if shutil.which(c):
                self._spawn([c]); self._audit(f"open_app {c}")
                return f"Opening {c}."
        best = None
        for a in self.installed_apps():
            hay = f"{a['name']} {a['generic']} {a['keywords']}".lower()
            if a["name"].lower() == name:
                best = a; break
            if name in hay and best is None:
                best = a
        if best:
            try:
                self._spawn(shlex.split(best["exec"])); self._audit(f"open_app {best['name']}")
                return f"Opening {best['name']}."
            except Exception as e:
                return f"Could not start {best['name']}: {e}"
        return f"I couldn't find an application called “{name}”."

    def _spawn(self, argv: list[str], cwd: str | None = None):
        subprocess.Popen(argv, cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

    def launch_terminal(self, cwd: str | None = None) -> str:
        cwd = str(Path(cwd).expanduser()) if cwd else str(Path.home())
        for t, arg in (("x-terminal-emulator", None), ("gnome-terminal", "--working-directory"), ("konsole", "--workdir"),
                       ("xfce4-terminal", "--working-directory"), ("terminator", "--working-directory"), ("xterm", None)):
            if shutil.which(t):
                self._spawn([t] + ([f"{arg}={cwd}"] if arg else []), cwd=cwd)
                self._audit(f"terminal {cwd}")
                return f"Opened a terminal in {cwd}."
        return "No terminal emulator found (install gnome-terminal or xterm)."

    def open_path(self, path: str) -> str:
        p = Path(path).expanduser()
        if not p.exists():
            return f"{p} does not exist."
        if shutil.which("xdg-open"):
            self._spawn(["xdg-open", str(p)])
            return f"Opening {p}."
        return "xdg-open is not available."

    # files ---------------------------------------------------------------
    def list_dir(self, path: str = "~", limit: int = 80) -> str:
        p = Path(path).expanduser()
        if not p.is_dir():
            return f"{p} is not a directory."
        rows = []
        for e in sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))[:limit]:
            rows.append(("📁 " if e.is_dir() else "📄 ") + e.name)
        return f"{p}\n" + "\n".join(rows)

    def search_files(self, query: str, roots: list[str] | None = None, limit: int = 40) -> list[str]:
        q = query.lower().strip()
        rs = [Path(r).expanduser() for r in (roots or [str(Path.home())])]
        out = []
        for r in rs:
            for dp, dn, fn in os.walk(r):
                dn[:] = [d for d in dn if d not in SKIP_DIRS and not d.startswith(".")]
                for f in fn + dn:
                    if q in f.lower():
                        out.append(str(Path(dp) / f))
                        if len(out) >= limit:
                            return out
        return out

    # notes ---------------------------------------------------------------
    def create_note(self, title: str, text: str, append: bool = False) -> Path:
        slug = re.sub(r"[^A-Za-z0-9_-]+", "-", title.strip())[:60].strip("-") or datetime.now().strftime("note-%Y%m%d-%H%M%S")
        p = self.notes_dir / f"{slug}.md"
        with open(p, "a" if append and p.exists() else "w", encoding="utf-8") as f:
            f.write(("" if append and p.exists() else f"# {title}\n\n") + text.strip() + "\n\n")
        self.bus.publish("note.changed", {"path": str(p)})
        return p

    def list_notes(self) -> list[Path]:
        return sorted(self.notes_dir.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)

    # windows -------------------------------------------------------------
    def windows(self) -> list[str]:
        if shutil.which("wmctrl"):
            try:
                out = subprocess.run(["wmctrl", "-l"], capture_output=True, text=True, timeout=3).stdout
                return [ln.split(None, 3)[-1] for ln in out.splitlines() if ln.strip()]
            except Exception:
                pass
        return []

    def window_action(self, action: str, title: str) -> str:
        if self.wayland or not shutil.which("wmctrl"):
            return "Window management needs an X11 session and wmctrl (sudo apt install wmctrl). Wayland blocks this by design."
        flags = {"focus": ["-a", title], "close": ["-c", title], "maximize": ["-r", title, "-b", "add,maximized_vert,maximized_horz"],
                 "minimize": ["-r", title, "-b", "add,hidden"]}
        if action not in flags:
            return "Unknown window action."
        if action == "close" and not self.ask("Close window?", f"Close the window matching “{title}”. Unsaved work may be lost.", "normal"):
            return "Cancelled."
        r = subprocess.run(["wmctrl"] + flags[action], capture_output=True, text=True)
        self._audit(f"window {action} {title}")
        return "Done." if r.returncode == 0 else f"wmctrl failed: {r.stderr.strip()}"

    def background_apps(self, limit: int = 15) -> list[dict]:
        rows = []
        for p in psutil.process_iter(["pid", "name", "memory_percent", "cpu_percent", "username"]):
            try:
                if p.info["username"] == os.environ.get("USER") or p.info["username"] is None:
                    rows.append({"pid": p.pid, "name": p.info["name"], "mem": p.info["memory_percent"] or 0})
            except psutil.Error:
                pass
        return sorted(rows, key=lambda r: -r["mem"])[:limit]

    # commands ------------------------------------------------------------
    def run_command(self, cmd: str, cwd: str | None = None, timeout: int | None = None) -> dict:
        cmd = cmd.strip()
        risk = classify(cmd)
        if risk == "blocked":
            self._audit(f"BLOCKED {cmd}")
            return {"ok": False, "output": "Refused: this command is catastrophically destructive and is blocked by NEXUS safety rules.", "risk": risk}
        need = not (risk == "safe" and self.cfg.get("automation.auto_run_safe", True))
        if need:
            detail = f"Command:\n{cmd}\n\nWorking directory: {cwd or '~'}"
            if risk == "destructive":
                detail = "⚠ This command can delete, overwrite or change things and may not be reversible.\n\n" + detail
            if not self.ask("Run this command?", detail, risk):
                self._audit(f"DENIED {risk} {cmd}")
                return {"ok": False, "output": "Command not run (no confirmation).", "risk": risk}
        init = self.cfg.get("automation.shell_init", "").strip()
        full = (init + "; " if init else "") + cmd
        self._audit(f"RUN {risk} {cmd}")
        try:
            r = subprocess.run(["bash", "-lc", full], cwd=str(Path(cwd).expanduser()) if cwd else None, capture_output=True,
                               text=True, timeout=timeout or self.cfg.get("automation.command_timeout", 60))
            out = (r.stdout + (("\n[stderr]\n" + r.stderr) if r.stderr.strip() else ""))[:8000]
            return {"ok": r.returncode == 0, "output": out.strip() or f"(exit code {r.returncode}, no output)", "risk": risk,
                    "code": r.returncode}
        except subprocess.TimeoutExpired:
            return {"ok": False, "output": "Command timed out.", "risk": risk}
        except Exception as e:
            return {"ok": False, "output": f"Failed: {e}", "risk": risk}

    def routines(self) -> dict[str, list[str]]:
        return self.cfg.get("automation.routines", {})

    def run_routine(self, name: str) -> str:
        cmds = self.routines().get(name)
        if not cmds:
            return f"No routine named “{name}”."
        return "\n\n".join(f"$ {c}\n{self.run_command(c)['output']}" for c in cmds)
