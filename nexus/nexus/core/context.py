"""Service container wiring every module together."""
from __future__ import annotations

import logging
import threading
from datetime import datetime

from ..services.ai import OllamaClient
from ..services.assistant import Assistant
from ..services.automation import AutomationService
from ..services.backup import BackupService
from ..services.calendar import CalendarService
from ..services.face_auth import FaceAuth
from ..services.memory import MemoryService
from ..services.monitor import SystemMonitor
from ..services.notifications import NotificationCenter
from ..services.productivity import ProductivityService
from ..services.projects import ProjectService
from ..services.rag import RagService
from ..services.reports import ReportService
from ..services.vault import Vault
from ..services.vectorstore import VectorStore, pick_embedder
from ..services.voice import VoiceService
from .config import Config, data_dir
from .db import Database
from .events import EventBus
from .scheduler import Scheduler

log = logging.getLogger("nexus.ctx")


class AppContext:
    def __init__(self, cfg: Config | None = None):
        self.cfg = cfg or Config()
        self.bus = EventBus()
        d = data_dir()
        self.db = Database(d / "nexus.db")
        self.scheduler = Scheduler()
        self.ai = OllamaClient(self.cfg)
        self.embedder = pick_embedder(self.ai, self.cfg)
        self.vectors = VectorStore(d / "vectors", self.embedder)
        self.memory = MemoryService(self.db, self.vectors, self.bus)
        self.projects = ProjectService(self.db, self.bus)
        self.calendar = CalendarService(self.db, self.bus)
        self.notifier = NotificationCenter(self.db, self.bus, self.cfg, self.scheduler)
        self.monitor = SystemMonitor(self.db, self.bus, self.cfg, self.notifier)
        self.productivity = ProductivityService(self.db, self.bus, self.cfg, self.notifier, self.scheduler)
        self.vault = Vault(d / "vault.db", self.cfg, self.bus)      # no reference to ai/memory
        self.face = FaceAuth(d, self.cfg)
        self.voice = VoiceService(self.cfg, self.bus)
        self.automation = AutomationService(self.cfg, self.bus)
        self.rag = RagService(self.db, self.vectors, self.cfg, self.bus)
        self.reports = ReportService(self.db, self.projects, self.productivity, self.calendar, self.monitor, self.notifier)
        self.backup = BackupService(self.db, self.cfg, self.bus)
        self.assistant = Assistant(self)
        self._started = False

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        self.scheduler.start()
        self.monitor.start()
        self.productivity.start()
        s = self.scheduler
        s.every(10, self.productivity.check_reminders, "reminders", first_delay=3)
        s.every(600, lambda: self.productivity.check_deadlines(self.projects), "deadlines", first_delay=20)
        s.every(60, lambda: self.productivity.check_calendar(self.calendar), "calendar", first_delay=15)
        s.every(5, self.vault.tick, "vault-autolock")
        s.every(1800, self._maybe_backup, "backup", first_delay=120)
        s.every(60, self._maybe_briefing, "briefing", first_delay=30)
        threading.Thread(target=self._warmup, daemon=True, name="nexus-warmup").start()

    def _warmup(self):
        try:
            self.memory.reindex()
            if self.cfg.get("workspace.auto_index", True):
                self.rag.index_all()
        except Exception:
            log.exception("warmup failed")

    def _maybe_backup(self):
        if self.cfg.get("backup.enabled", True) and self.backup.due():
            self.backup.run()

    def _maybe_briefing(self):
        if not self.cfg.get("briefing.enabled", True):
            return
        now = datetime.now()
        if now.strftime("%H:%M") < self.cfg.get("briefing.time", "08:30"):
            return
        key = "briefing_day"
        if self.db.kv_get(key) == now.strftime("%Y-%m-%d"):
            return
        self.db.kv_set(key, now.strftime("%Y-%m-%d"))
        text = self.reports.morning_briefing()
        self.notifier.notify("info", "briefing", "Your morning briefing is ready",
                             "Click to read it in Reports.", key="briefing:" + now.strftime("%Y%m%d"), cooldown=0, data={"navigate": "reports"})
        self.bus.publish("briefing.ready", {"text": text})

    def stop(self) -> None:
        try:
            self.monitor.stop()
            self.voice.stop_speaking(); self.voice.stop_wake_loop()
            self.vault.lock()
            self.scheduler.stop()
            self.ai.stop_started_server()
        finally:
            self.db.close()
