"""Configuration, paths and persistent user preferences."""
from __future__ import annotations

import copy
import json
import os
import threading
from pathlib import Path
from typing import Any


def _override() -> Path | None:
    v = os.environ.get("NEXUS_HOME")
    return Path(v).expanduser() if v else None


def data_dir() -> Path:
    o = _override()
    p = (o / "data") if o else Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "nexus-assistant"
    p.mkdir(parents=True, exist_ok=True)
    return p


def config_dir() -> Path:
    o = _override()
    p = (o / "config") if o else Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "nexus-assistant"
    p.mkdir(parents=True, exist_ok=True)
    return p


def user_dir() -> Path:
    """Visible folder for notes and backups."""
    o = _override()
    p = (o / "user") if o else Path.home() / "NEXUS"
    p.mkdir(parents=True, exist_ok=True)
    return p


DEFAULTS: dict[str, Any] = {
    "ui": {"theme": "bright", "fps": 30, "start_hidden": False, "close_to_tray": True,
           "robot_buttons": True, "sleep_after_minutes": 10},
    "ai": {"provider": "groq", "groq_model": "", "groq_base": "https://api.groq.com/openai/v1",
           "groq_preferred": ["llama-3.3-70b-versatile", "qwen/qwen3-32b", "openai/gpt-oss-20b", "llama-3.1-8b-instant"],
           "fallback_ollama": True, "cloud_share_context": True, "max_tokens": 2048,
           "host": "http://127.0.0.1:11434", "model": "",
           "preferred": ["qwen3", "qwen2.5", "llama3.2", "llama3.1", "llama3", "mistral", "gemma"],
           "temperature": 0.6, "num_ctx": 4096, "keep_alive": "10m", "history_turns": 12,
           "embed_model": "nomic-embed-text", "auto_start_ollama": True,
           "auto_extract_memories": False, "rag_top_k": 3, "memory_top_k": 4},
    "voice": {"enabled": True, "wake_enabled": False, "wake_word": "hey nexus",
              "stt_model": "base.en", "wake_stt_model": "tiny.en", "language": "en",
              "tts_engine": "auto", "piper_model": "", "speak_replies": False,
              "voice_barge_in": False, "vad_threshold": 0.012, "max_record_seconds": 15,
              "input_device": None},
    "monitor": {"interval": 2.0, "background_interval": 5.0, "history_seconds": 1800,
                "thresholds": {
                    "cpu_temp": {"warn": 80, "crit": 90, "sustain": 6},
                    "cpu_usage": {"warn": 90, "crit": 98, "sustain": 30},
                    "gpu_temp": {"warn": 80, "crit": 90, "sustain": 6},
                    "gpu_mem": {"warn": 90, "crit": 97, "sustain": 10},
                    "ram": {"warn": 85, "crit": 95, "sustain": 10},
                    "swap": {"warn": 50, "crit": 80, "sustain": 10},
                    "disk": {"warn": 85, "crit": 95, "sustain": 0},
                    "battery": {"warn": 20, "crit": 10, "sustain": 0}},
                "renotify_warn_seconds": 900, "renotify_crit_seconds": 300},
    "notifications": {"max_per_hour": 14, "toast_seconds": 14, "snooze_minutes": 10, "sound": False},
    "productivity": {"water_enabled": True, "water_minutes": 45,
                     "break_enabled": True, "break_minutes": 60,
                     "stretch_enabled": True, "stretch_minutes": 90,
                     "idle_seconds": 180, "natural_break_minutes": 5,
                     "focus_minutes": 50, "track_apps": True},
    "briefing": {"enabled": True, "time": "08:30", "use_llm_polish": False, "speak": False},
    "vault": {"auto_lock_seconds": 120, "face_unlock": False, "clipboard_clear_seconds": 20,
              "camera_index": 0, "face_threshold": 0.363},
    "privacy": {"clipboard_assist": False, "clipboard_history": False},
    "backup": {"enabled": True, "interval_hours": 24, "keep": 7},
    "workspace": {"roots": [], "extensions": [".md", ".txt", ".py", ".cpp", ".hpp", ".h", ".c", ".xml",
                                             ".launch", ".yaml", ".yml", ".urdf", ".xacro", ".sdf", ".json",
                                             ".cmake", ".rst", ".toml", ".cfg", ".sh", ".js", ".ts", ".tex"],
                  "max_file_kb": 600, "auto_index": True},
    "automation": {"auto_run_safe": True, "shell_init": "", "command_timeout": 60,
                   "routines": {
                       "ROS 2 topic overview": ["ros2 topic list", "ros2 node list"],
                       "System update check": ["apt list --upgradable 2>/dev/null | head -n 30"],
                       "Largest folders in home": ["du -xh --max-depth=1 ~ 2>/dev/null | sort -h | tail -n 15"]}},
}


def deep_merge(base: dict, over: dict) -> dict:
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            deep_merge(base[k], v)
        else:
            base[k] = v
    return base


class Config:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else config_dir() / "config.json"
        self._lock = threading.RLock()
        self.data: dict[str, Any] = copy.deepcopy(DEFAULTS)
        self._listeners: list = []
        self.load()

    def load(self) -> None:
        with self._lock:
            if self.path.exists():
                try:
                    deep_merge(self.data, json.loads(self.path.read_text(encoding="utf-8")))
                except Exception:
                    # Corrupt config: keep a copy and fall back to defaults.
                    try:
                        self.path.rename(self.path.with_suffix(".corrupt.json"))
                    except OSError:
                        pass

    def save(self) -> None:
        with self._lock:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
            os.replace(tmp, self.path)

    def get(self, dotted: str, default: Any = None) -> Any:
        with self._lock:
            cur: Any = self.data
            for part in dotted.split("."):
                if not isinstance(cur, dict) or part not in cur:
                    return default
                cur = cur[part]
            return cur

    def set(self, dotted: str, value: Any, save: bool = True) -> None:
        with self._lock:
            parts = dotted.split(".")
            cur = self.data
            for part in parts[:-1]:
                cur = cur.setdefault(part, {})
            cur[parts[-1]] = value
            if save:
                self.save()
        for fn in list(self._listeners):
            try:
                fn(dotted, value)
            except Exception:
                pass

    def on_change(self, fn) -> None:
        self._listeners.append(fn)
