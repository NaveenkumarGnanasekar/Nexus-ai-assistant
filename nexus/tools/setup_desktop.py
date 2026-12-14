"""(Re)create the launcher, app-menu entry, autostart and Ctrl+Space shortcut:  python -m nexus.tools.setup_desktop"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from ..services import startup

MENU = """[Desktop Entry]
Type=Application
Name=NEXUS
GenericName=AI Assistant
Comment=Local AI personal assistant
Exec={launcher}
Icon={icon}
Terminal=false
Categories=Utility;Development;
StartupNotify=false
StartupWMClass=nexus
"""


def main() -> int:
    no_auto = "--no-autostart" in sys.argv
    home = Path.home()
    bindir = home / ".local/bin"; bindir.mkdir(parents=True, exist_ok=True)
    launcher = bindir / "nexus"
    # the launcher logs start-up failures so a menu launch never fails silently
    launcher.write_text(
        '#!/usr/bin/env bash\n'
        f'export PYTHONPATH="{startup.project_root()}${{PYTHONPATH:+:$PYTHONPATH}}"\n'
        'LOG="${XDG_DATA_HOME:-$HOME/.local/share}/nexus-assistant"; mkdir -p "$LOG"\n'
        f'exec "{sys.executable}" -m nexus "$@" 2>>"$LOG/launcher.log"\n')
    launcher.chmod(0o755)
    icon = home / ".local/share/icons/nexus.png"
    icon.parent.mkdir(parents=True, exist_ok=True)
    try:  # generate the tray/app icon without needing a display
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtGui import QGuiApplication
        app = QGuiApplication.instance() or QGuiApplication([])
        from ..ui.shell import tray_pixmap
        tray_pixmap("#2F6BFF").scaled(256, 256).save(str(icon), "PNG")
    except Exception as e:  # noqa: BLE001
        print("icon skipped:", e); icon = Path("utilities-terminal")
    apps = home / ".local/share/applications"; apps.mkdir(parents=True, exist_ok=True)
    (apps / "nexus.desktop").write_text(MENU.format(launcher=launcher, icon=icon))
    (apps / "nexus.desktop").chmod(0o755)
    if shutil.which("update-desktop-database"):
        subprocess.run(["update-desktop-database", str(apps)], capture_output=True)
    print("launcher :", launcher)
    print("menu     :", apps / "nexus.desktop")
    if not no_auto:
        startup.set_autostart(True); print("autostart:", startup.autostart_file())
    ok, msg = startup.install_gnome_shortcut(); print("shortcut :", msg)
    print("\nTest from ANY folder:  cd ~ && ~/.local/bin/nexus")
    return 0


if __name__ == "__main__":
    sys.exit(main())
