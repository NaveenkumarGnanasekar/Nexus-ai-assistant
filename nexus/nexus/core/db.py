"""SQLite structured memory: projects, tasks, notes, conversations, notifications, metrics..."""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects(
  id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, description TEXT DEFAULT '',
  category TEXT DEFAULT 'general', priority INTEGER DEFAULT 2, status TEXT DEFAULT 'active',
  deadline TEXT, color TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS tasks(
  id INTEGER PRIMARY KEY, project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
  title TEXT NOT NULL, description TEXT DEFAULT '', status TEXT DEFAULT 'todo',
  priority INTEGER DEFAULT 2, due_at TEXT, tags TEXT DEFAULT '', created_at TEXT, updated_at TEXT,
  completed_at TEXT);
CREATE INDEX IF NOT EXISTS idx_tasks_due ON tasks(due_at);
CREATE TABLE IF NOT EXISTS milestones(
  id INTEGER PRIMARY KEY, project_id INTEGER REFERENCES projects(id) ON DELETE CASCADE,
  title TEXT NOT NULL, due_at TEXT, done INTEGER DEFAULT 0, completed_at TEXT);
CREATE TABLE IF NOT EXISTS dev_history(
  id INTEGER PRIMARY KEY, project_id INTEGER REFERENCES projects(id) ON DELETE CASCADE,
  ts TEXT, kind TEXT, text TEXT);
CREATE INDEX IF NOT EXISTS idx_hist_ts ON dev_history(ts);
CREATE TABLE IF NOT EXISTS memories(
  id INTEGER PRIMARY KEY, ts TEXT, kind TEXT DEFAULT 'fact',
  project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL, text TEXT NOT NULL, pinned INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS conversations(id INTEGER PRIMARY KEY, title TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS messages(
  id INTEGER PRIMARY KEY, conv_id INTEGER REFERENCES conversations(id) ON DELETE CASCADE,
  ts TEXT, role TEXT, content TEXT);
CREATE TABLE IF NOT EXISTS reminders(
  id INTEGER PRIMARY KEY, title TEXT NOT NULL, message TEXT DEFAULT '', kind TEXT DEFAULT 'custom',
  due_at TEXT, repeat_minutes INTEGER DEFAULT 0, at_time TEXT DEFAULT '', days TEXT DEFAULT '',
  enabled INTEGER DEFAULT 1, last_fired TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS notifications(
  id INTEGER PRIMARY KEY, ts TEXT, level TEXT, kind TEXT, title TEXT, body TEXT, key TEXT,
  status TEXT DEFAULT 'new', silent INTEGER DEFAULT 0, data TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY, title TEXT NOT NULL, start TEXT NOT NULL, end TEXT, notes TEXT DEFAULT '',
  source TEXT DEFAULT 'local', uid TEXT);
CREATE TABLE IF NOT EXISTS app_usage(day TEXT, app TEXT, seconds REAL DEFAULT 0, PRIMARY KEY(day, app));
CREATE TABLE IF NOT EXISTS work_sessions(id INTEGER PRIMARY KEY, start TEXT, end TEXT, active_seconds REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS metrics(ts TEXT PRIMARY KEY, cpu REAL, ram REAL, gpu REAL, cpu_temp REAL,
  gpu_temp REAL, disk REAL, battery REAL);
CREATE TABLE IF NOT EXISTS clipboard(id INTEGER PRIMARY KEY, ts TEXT, text TEXT);
CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS indexed_files(path TEXT, embedder TEXT, mtime REAL, chunks INTEGER, PRIMARY KEY(path, embedder));
"""


def now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat(sep=" ")


def parse_ts(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None


class Database:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.lock = threading.RLock()
        try:
            self._open()
        except sqlite3.DatabaseError:
            # An incompatible / foreign / corrupt file is sitting at this path: keep it aside, start fresh.
            try:
                self.conn.close()
            except Exception:
                pass
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            for suffix in ("", "-wal", "-shm"):
                f = Path(str(self.path) + suffix)
                if f.exists():
                    f.rename(f.with_name(f.name + f".incompatible-{stamp}"))
            self._open()

    def _open(self):
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        with self.lock:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA foreign_keys=ON")
            self.conn.execute("PRAGMA synchronous=NORMAL")
            self.conn.executescript(SCHEMA)

    def execute(self, sql: str, params: Iterable[Any] = ()) -> int:
        with self.lock:
            cur = self.conn.execute(sql, tuple(params))
            return cur.lastrowid or 0

    def executemany(self, sql: str, rows: Iterable[Iterable[Any]]) -> None:
        with self.lock:
            self.conn.executemany(sql, rows)

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, tuple(params)).fetchall()]

    def one(self, sql: str, params: Iterable[Any] = ()) -> dict | None:
        with self.lock:
            r = self.conn.execute(sql, tuple(params)).fetchone()
            return dict(r) if r else None

    def scalar(self, sql: str, params: Iterable[Any] = (), default: Any = None) -> Any:
        r = self.one(sql, params)
        if not r:
            return default
        v = next(iter(r.values()))
        return default if v is None else v

    @contextmanager
    def tx(self):
        with self.lock:
            self.conn.execute("BEGIN")
            try:
                yield
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise

    # key/value preferences ------------------------------------------------
    def kv_get(self, key: str, default: str | None = None) -> str | None:
        r = self.one("SELECT value FROM kv WHERE key=?", (key,))
        return r["value"] if r else default

    def kv_set(self, key: str, value: str) -> None:
        self.execute("INSERT INTO kv(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (key, value))

    def backup_to(self, dest: str | Path) -> None:
        with self.lock:
            out = sqlite3.connect(str(dest))
            try:
                self.conn.backup(out)
            finally:
                out.close()

    def close(self) -> None:
        with self.lock:
            try:
                self.conn.close()
            except Exception:
                pass
