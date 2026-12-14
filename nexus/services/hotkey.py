"""In-process global hotkey for X11 sessions (pynput). Wayland uses the GNOME shortcut + `nexus --toggle`."""
from __future__ import annotations

import logging
import os

log = logging.getLogger("nexus.hotkey")


class HotkeyService:
    def __init__(self, callback):
        self.callback = callback
        self.listener = None
        self.status = "inactive"

    def start(self, combo: str = "<ctrl>+<space>") -> str:
        if os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland":
            self.status = "Wayland: use the GNOME shortcut (installed by install.sh / Settings) which runs `nexus --toggle`"
            return self.status
        try:
            from pynput import keyboard
            self.listener = keyboard.GlobalHotKeys({combo: self.callback})
            self.listener.daemon = True
            self.listener.start()
            self.status = f"active ({combo})"
        except Exception as e:  # missing pynput / no X display
            self.status = f"unavailable: {e}"
            log.info("global hotkey unavailable: %s", e)
        return self.status

    def stop(self):
        if self.listener:
            self.listener.stop()
