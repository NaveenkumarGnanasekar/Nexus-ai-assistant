import os, tempfile, time
from datetime import datetime, timedelta
from pathlib import Path
import pytest

os.environ["NEXUS_HOME"] = tempfile.mkdtemp()

from nexus.core.context import AppContext  # noqa: E402
from nexus.services.automation import classify  # noqa: E402
from nexus.services.dateparse import parse_when  # noqa: E402
from nexus.services.assistant import StreamFilter  # noqa: E402
from nexus.services.vault import Vault, VaultError  # noqa: E402


@pytest.fixture(scope="module")
def ctx():
    c = AppContext()
    yield c


def say(ctx, t):
    return ctx.assistant.router.route(t)


def test_task_flow(ctx):
    ctx.projects.create_project("AMR Navigation", category="robotics")
    r = say(ctx, "Create a task to complete my AMR navigation implementation by Sunday")
    assert "Task created" in r.text and "AMR Navigation" in r.text
    r = say(ctx, "Show all my pending robotics tasks")
    assert "AMR navigation implementation" in r.text
    r = say(ctx, "Which project requires my attention today?")
    assert r and "AMR Navigation" in r.text
    r = say(ctx, "mark complete my AMR navigation implementation as done")
    assert "done" in r.text.lower()


def test_what_was_i_working_on(ctx):
    r = say(ctx, "What was I working on yesterday?")
    assert r and "yesterday" in r.text


def test_reminder_and_memory(ctx):
    r = say(ctx, "remind me to stretch in 30 minutes")
    assert "remind" in r.text.lower()
    assert len(ctx.productivity.list_reminders()) == 1
    assert "remember" in say(ctx, "Remember that the lidar frame is base_scan").text.lower()
    hits = ctx.memory.recall("which frame is the lidar", k=3, min_score=0.0)
    assert any("base_scan" in h["text"] for h in hits)


def test_secrets_never_stored(ctx):
    assert ctx.memory.add("my key is sk-abcdefghijklmnopqrstuvwxyz123456") is None
    r = ctx.assistant.respond("my token is ghp_abcdefghijklmnopqrstuvwxyz1234567890")
    assert r.source == "guard"


def test_vault_requests_never_reach_llm(ctx):
    r = say(ctx, "show me my github password")
    assert r.ui and r.ui["navigate"] == "vault"


def test_notification_flood_control(ctx):
    n = ctx.notifier
    assert n.notify("warning", "system", "x", key="k1") is not None
    assert n.notify("warning", "system", "x", key="k1") is None  # cooldown
    n.cfg.set("notifications.max_per_hour", 2, save=False)
    shown = []
    ctx.bus.subscribe("notify.show", lambda t, p: shown.append(p))
    for i in range(5):
        n.notify("info", "t", f"n{i}", key=f"flood{i}")
    assert len(shown) <= 2
    assert n.notify("critical", "system", "crit", key="c1") is not None
    nid = n.notify("reminder", "water", "w", "b", key="w1")
    ctx.notifier.act(nid, "ack")
    assert n.get(nid)["status"] == "ack"


def test_command_classifier():
    assert classify("rm -rf /") == "blocked"
    assert classify("rm notes.txt") == "destructive"
    assert classify("ros2 topic list") == "safe"
    assert classify("python3 train.py") == "normal"


def test_automation_denies_without_confirmation(ctx):
    assert not ctx.automation.run_command("touch /tmp/nexus_should_not_exist")["ok"]
    assert ctx.automation.run_command("echo hello")["output"].strip() == "hello"
    ctx.automation.confirm = lambda *a: True
    assert ctx.automation.run_command("echo hi > /tmp/nexus_ok.txt")["ok"]
    ctx.automation.confirm = None


def test_stream_filter():
    f = StreamFilter()
    out = "".join(f.feed(x) for x in ["Sure! <ac", "tion>{\"name\":\"x\"}</act", "ion> done"]) + f.flush()
    assert "action" not in out and out.startswith("Sure!")


def test_vault_roundtrip(tmp_path, ctx):
    v = Vault(tmp_path / "v.db", ctx.cfg, ctx.bus)
    v.create("long-pin-123")
    eid = v.add("Server", "SSH credential", "hunter2-secret")
    assert "secret" not in v.list()[0]
    v.lock()
    assert b"hunter2" not in (tmp_path / "v.db").read_bytes()
    with pytest.raises(VaultError):
        v.list()
    assert not v.unlock_pin("bad-pin-xx") and v.unlock_pin("long-pin-123")
    assert v.reveal(eid)["secret"] == "hunter2-secret"


def test_rag_and_notes(ctx, tmp_path):
    (tmp_path / "nav2.md").write_text("Inflation radius controls costmap padding around obstacles in Nav2.")
    ctx.cfg.set("workspace.roots", [str(tmp_path)], save=False)
    ctx.rag.index_all(force=True)
    hits = ctx.rag.search("costmap inflation radius", k=2, min_score=0.0)
    assert hits and "nav2.md" in hits[0]["meta"]["path"]


def test_backup(ctx):
    p = ctx.backup.run()
    assert p and p.exists()


def test_reports(ctx):
    assert "briefing" in ctx.reports.morning_briefing().lower()
    assert "Daily report" in ctx.reports.daily_report()
    assert "Weekly report" in ctx.reports.weekly_report()


def test_dates():
    n = datetime(2026, 12, 12, 10, 0)
    d, rest = parse_when("finish slam by Sunday", n)
    assert d == datetime(2026, 12, 13, 23, 59) and rest == "finish slam"


def test_incompatible_existing_database_is_set_aside(tmp_path):
    import sqlite3
    from nexus.core.db import Database
    f = tmp_path / "nexus.db"
    c = sqlite3.connect(f); c.execute("CREATE TABLE tasks(id INTEGER, name TEXT)"); c.commit(); c.close()
    db = Database(f)
    db.execute("INSERT INTO tasks(title) VALUES('works')")
    assert db.scalar("SELECT COUNT(*) FROM tasks") == 1
    assert any(".incompatible-" in p.name for p in tmp_path.iterdir())
