"""Automatic, rotated backups of the database, vault (still encrypted), config and notes."""
from __future__ import annotations

import logging
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from ..core.config import config_dir, data_dir, user_dir

log = logging.getLogger("nexus.backup")


class BackupService:
    def __init__(self, db, cfg, bus):
        self.db, self.cfg, self.bus = db, cfg, bus

    @property
    def folder(self) -> Path:
        p = user_dir() / "backups"
        p.mkdir(exist_ok=True)
        return p

    def run(self) -> Path | None:
        name = self.folder / f"nexus-backup-{datetime.now():%Y%m%d-%H%M%S}.zip"
        try:
            with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(name, "w", zipfile.ZIP_DEFLATED) as z:
                snap = Path(tmp) / "nexus.db"
                self.db.backup_to(snap)  # consistent snapshot even while running
                z.write(snap, "data/nexus.db")
                for f in ("vault.db", "face.template", "audit.log"):
                    p = data_dir() / f
                    if p.exists():
                        z.write(p, f"data/{f}")
                cfg = config_dir() / "config.json"
                if cfg.exists():
                    z.write(cfg, "config/config.json")
                for n in (user_dir() / "notes").glob("*.md"):
                    z.write(n, f"notes/{n.name}")
            self._rotate()
            self.db.kv_set("last_backup", datetime.now().isoformat(timespec="seconds"))
            self.bus.publish("backup.done", {"path": str(name)})
            return name
        except Exception:
            log.exception("backup failed")
            name.unlink(missing_ok=True)
            return None

    def _rotate(self):
        keep = int(self.cfg.get("backup.keep", 7))
        files = sorted(self.folder.glob("nexus-backup-*.zip"))
        for f in files[:-keep]:
            f.unlink(missing_ok=True)

    def list(self) -> list[Path]:
        return sorted(self.folder.glob("nexus-backup-*.zip"), reverse=True)

    def due(self) -> bool:
        last = self.db.kv_get("last_backup")
        if not last:
            return True
        return (datetime.now() - datetime.fromisoformat(last)).total_seconds() > self.cfg.get("backup.interval_hours", 24) * 3600
