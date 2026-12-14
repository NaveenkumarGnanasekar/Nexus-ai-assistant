"""Capability report: python -m nexus.tools.selftest  (what works on THIS machine, and how to fix what doesn't)."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile


def line(ok, name, detail=""):
    print(f"  {'✅' if ok else '⚠️ '} {name:<28} {detail}")


def main() -> int:
    if "--temp" in sys.argv:
        os.environ["NEXUS_HOME"] = tempfile.mkdtemp()
    from ..core.config import Config
    from ..core.context import AppContext
    print("NEXUS capability report\n")
    ctx = AppContext(Config())
    ai = ctx.ai
    up = ai.is_up()
    line(up, "Ollama server", ai.host if up else "not reachable -> run `ollama serve`")
    models = ai.chat_models() if up else []
    line(bool(models), "Chat models", ", ".join(models) or "none -> `ollama pull qwen2.5:7b`")
    line(True, "Vector store", f"{ctx.vectors.backend_name} + {ctx.embedder.name}")
    gpu = ctx.monitor.gpu
    line(gpu.kind is not None, "GPU telemetry", (gpu.kind or "") + (" " + gpu.note if gpu.note else ""))
    s = ctx.monitor.sample()
    line(s["cpu"]["temp"] is not None, "CPU temperature sensor", s["notes"]["cpu_temp"] or f"{s['cpu']['temp']:.0f}°C")
    line(s["battery"] is not None, "Battery", "present" if s["battery"] else "none (desktop?)")
    from ..services.productivity import IdleProbe, WindowProbe
    ip, wp = IdleProbe(), WindowProbe()
    line(ip.mode is not None, "Idle detection", ip.mode or "install xprintidle (sudo apt install xprintidle)")
    line(wp.ok and os.environ.get("XDG_SESSION_TYPE") != "wayland", "Active-window tracking", f"session={os.environ.get('XDG_SESSION_TYPE', '?')} (needs X11 + xdotool)")
    ok, why = ctx.voice.stt_status(); line(ok, "Speech-to-text", why)
    ok, why = ctx.voice.tts_status(); line(ok, "Text-to-speech", why)
    ok, why = ctx.face.status(); line(ok, "Face recognition", why)
    from ..services.vault import keyring_available
    line(keyring_available(), "System keyring (face unlock)", "ok" if keyring_available() else "unavailable -> PIN-only vault")
    for tool in ("wmctrl", "xdotool", "smartctl", "rg", "gsettings"):
        line(bool(shutil.which(tool)), f"tool: {tool}")
    line(os.path.exists("/dev/video0"), "Camera device", "/dev/video0")
    r = ctx.assistant.router.route("how is my laptop")
    line(bool(r), "Rule engine", "ok")
    ctx.stop()
    print("\nDone. Items marked ⚠️ are optional: NEXUS reports them in the UI and keeps working without them.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
