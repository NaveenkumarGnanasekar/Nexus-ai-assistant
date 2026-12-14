"""Application entry point: single instance, theme, services, window."""
from __future__ import annotations

import argparse
import getpass
import os
import sys

from . import __version__


def parse(argv):
    p = argparse.ArgumentParser(prog="nexus", description="NEXUS - local AI personal assistant")
    p.add_argument("--hidden", action="store_true", help="start minimised to the system tray")
    p.add_argument("--toggle", action="store_true", help="toggle the floating assistant of the running instance")
    p.add_argument("--show", action="store_true", help="show the dashboard of the running instance")
    p.add_argument("--debug", action="store_true")
    p.add_argument("--version", action="store_true")
    return p.parse_args(argv)


def main(argv=None) -> int:
    args = parse(argv if argv is not None else sys.argv[1:])
    if args.version:
        print("NEXUS", __version__); return 0
    from PySide6.QtCore import QTimer
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    from PySide6.QtWidgets import QApplication

    name = f"nexus-assistant-{getpass.getuser()}"
    sock = QLocalSocket(); sock.connectToServer(name)
    if sock.waitForConnected(300):  # an instance is already running -> forward the command
        sock.write(b"toggle" if args.toggle else b"show"); sock.flush(); sock.waitForBytesWritten(500)
        return 0
    if args.toggle:
        pass  # nothing running: start normally below and open the floating assistant

    from .core.config import Config
    from .core.context import AppContext
    from .core.logsetup import setup_logging
    from .ui.main_window import MainWindow
    from .ui.theme import theme

    setup_logging(args.debug)
    app = QApplication(sys.argv[:1])
    app.setApplicationName("NEXUS"); app.setOrganizationName("nexus"); app.setQuitOnLastWindowClosed(False)
    cfg = Config()
    theme.set(cfg.get("ui.theme", "bright"), app)
    ctx = AppContext(cfg)
    ctx.start()
    win = MainWindow(ctx, app)
    QLocalServer.removeServer(name)
    server = QLocalServer(); server.listen(name)

    def on_conn():
        c = server.nextPendingConnection()
        c.waitForReadyRead(300)
        cmd = bytes(c.readAll()).decode(errors="ignore")
        win.toggle_floating() if cmd == "toggle" else win.show_main()
    server.newConnection.connect(on_conn)
    app._nexus_keep = (server, win, ctx)  # keep references alive

    hidden = args.hidden or cfg.get("ui.start_hidden", False)
    if hidden and win.tray.available:
        ctx.monitor.set_ui_visible(False)
    else:
        win.show()
    if args.toggle:
        QTimer.singleShot(300, win.toggle_floating)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
