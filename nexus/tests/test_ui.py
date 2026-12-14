"""Offscreen GUI smoke tests (no display needed):  QT_QPA_PLATFORM=offscreen pytest tests/test_ui.py"""
import os
import tempfile
import time

import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["NEXUS_HOME"] = tempfile.mkdtemp()
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from nexus.core.config import Config  # noqa: E402
from nexus.core.context import AppContext  # noqa: E402
from nexus.ui.main_window import NAV, MainWindow  # noqa: E402
from nexus.ui.pages.monitor import DetailDialog  # noqa: E402
from nexus.ui.theme import theme  # noqa: E402


@pytest.fixture(scope="module")
def env():
    app = QApplication.instance() or QApplication([])
    theme.set("bright", app)
    ctx = AppContext(Config())
    ctx.start()
    win = MainWindow(ctx, app)
    win.show()
    yield app, ctx, win


def pump(app, n=10):
    for _ in range(n):
        app.processEvents()
        time.sleep(0.03)


def test_all_pages_open(env):
    app, ctx, win = env
    for key, _, _ in NAV:
        win.go(key)
        pump(app, 3)
        assert win.stack.currentWidget() is win.pages[key]


def test_theme_switch(env):
    app, ctx, win = env
    win._toggle_theme(); pump(app, 3)
    assert theme.name == "dark"
    win._toggle_theme(); pump(app, 3)
    assert theme.name == "bright"


def test_detail_dialogs_and_samples(env):
    app, ctx, win = env
    pump(app, 30)
    for kind in ("cpu", "gpu", "temp", "ram", "disk", "power", "procs"):
        d = DetailDialog(ctx, win.bridge, kind, win)
        d.show(); pump(app, 3); d.close()


def test_chat_command_roundtrip(env):
    app, ctx, win = env
    win.chat.send("create a task to finish SLAM tuning by Friday")
    for _ in range(100):
        pump(app, 1)
        if not win.chat.is_busy:
            break
    assert any("SLAM" in t["title"] for t in ctx.projects.list_tasks("pending"))


def test_notification_toast_and_robot(env):
    app, ctx, win = env
    ctx.notifier.notify("critical", "system", "CPU temperature is critical", "body", key="ui-crit", cooldown=0)
    pump(app, 10)
    assert win.toasts.active
    assert win.dash.robot.mood == "critical"
    for t in list(win.toasts.active):
        t._act("ack")
    pump(app, 20)


def test_reports_and_vault_page(env):
    app, ctx, win = env
    win.go("reports")
    for i in range(5):
        win.reports.run(i)
    ctx.vault.create("test-pin-123")
    win.go("vault"); pump(app, 3)
    assert win.vault_page.stack.currentIndex() == 2
    ctx.vault.lock(); pump(app, 3)
    assert win.vault_page.stack.currentIndex() == 1
