import sys
import traceback


def _run() -> int:
    from .app import main
    return main()


try:
    code = _run()
except SystemExit as e:
    raise
except BaseException:  # noqa: BLE001 - make menu/shortcut start-up failures visible
    tb = traceback.format_exc()
    try:
        from .core.config import data_dir
        (data_dir() / "startup-error.log").write_text(tb)
    except Exception:
        pass
    sys.stderr.write(tb)
    try:
        import subprocess
        subprocess.run(["notify-send", "-u", "critical", "NEXUS failed to start", tb.strip().splitlines()[-1][:200]], timeout=3)
    except Exception:
        pass
    sys.exit(1)
sys.exit(code)
