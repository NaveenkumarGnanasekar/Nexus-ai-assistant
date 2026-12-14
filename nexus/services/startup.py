"""Ubuntu integration: autostart entry and the global Ctrl+Space shortcut (GNOME custom keybinding)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

DESKTOP = """[Desktop Entry]
Type=Application
Name=NEXUS
Comment=Local AI personal assistant
Exec={cmd} --hidden
Icon=utilities-terminal
Terminal=false
X-GNOME-Autostart-enabled=true
X-GNOME-Autostart-Delay=8
"""
KB_PATH = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/nexus/"
KB_SCHEMA = "org.gnome.settings-daemon.plugins.media-keys.custom-keybinding"


def project_root() -> Path:
    """Folder that contains the `nexus` package (works with or without `pip install -e`)."""
    return Path(__file__).resolve().parents[2]


def command() -> str:
    """Command line that starts NEXUS from ANY working directory (menu, autostart, shortcut)."""
    return f"env PYTHONPATH={project_root()} {sys.executable} -m nexus"


def autostart_file() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "autostart" / "nexus.desktop"


def autostart_enabled() -> bool:
    return autostart_file().exists()


def set_autostart(on: bool) -> None:
    f = autostart_file()
    if on:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(DESKTOP.format(cmd=command()), encoding="utf-8")
    else:
        f.unlink(missing_ok=True)


def install_gnome_shortcut(binding: str = "<Control>space") -> tuple[bool, str]:
    """Registers Ctrl+Space -> `python -m nexus --toggle`. Works on Wayland and X11 under GNOME."""
    if not shutil.which("gsettings"):
        return False, "gsettings not found (not a GNOME session). Bind a key to: " + f"{sys.executable} -m nexus --toggle"
    try:
        base = ["gsettings", "get", "org.gnome.settings-daemon.plugins.media-keys", "custom-keybindings"]
        cur = subprocess.run(base, capture_output=True, text=True, timeout=5).stdout.strip()
        if KB_PATH not in cur:
            items = [] if cur in ("@as []", "[]", "") else [x.strip(" '") for x in cur.strip("[]").split(",") if x.strip()]
            items.append(KB_PATH)
            val = "[" + ", ".join(f"'{i}'" for i in items) + "]"
            subprocess.run(["gsettings", "set", "org.gnome.settings-daemon.plugins.media-keys", "custom-keybindings", val], check=True, timeout=5)
        for k, v in (("name", "NEXUS assistant"), ("command", f"{command()} --toggle"), ("binding", binding)):
            subprocess.run(["gsettings", "set", f"{KB_SCHEMA}:{KB_PATH}", k, v], check=True, timeout=5)
        return True, f"Shortcut {binding} registered with GNOME."
    except Exception as e:
        return False, f"Could not register shortcut: {e}"
