"""Encrypted personal vault.

* AES-256-GCM per entry with a random data-encryption key (DEK).
* DEK is wrapped by a scrypt-derived key from the PIN/password (always available) and, if face
  unlock is enabled, additionally by a device key stored in the OS keyring (released only after
  a successful face + liveness check).
* Lives in its own SQLite file and has NO dependency on the AI/memory layers: the LLM can never
  read a secret; only the UI asks this service to reveal or copy a value after authentication.
"""
from __future__ import annotations

import json
import logging
import os
import secrets
import sqlite3
import threading
import time
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

log = logging.getLogger("nexus.vault")
SERVICE = "nexus-vault"
CATEGORIES = ["Password", "API key", "SSH credential", "Access token", "Project secret", "Private note"]
SCRYPT = {"n": 2 ** 15, "r": 8, "p": 1}


class VaultError(Exception):
    pass


def keyring_available() -> bool:
    try:
        import keyring
        from keyring.backends import fail
        return not isinstance(keyring.get_keyring(), fail.Keyring)
    except Exception:
        return False


def _kdf(secret: str, salt: bytes, n=SCRYPT["n"], r=SCRYPT["r"], p=SCRYPT["p"]) -> bytes:
    return Scrypt(salt=salt, length=32, n=n, r=r, p=p).derive(secret.encode("utf-8"))


class Vault:
    def __init__(self, path: Path, cfg, bus):
        self.path, self.cfg, self.bus = Path(path), cfg, bus
        self._dek: bytearray | None = None
        self._lock = threading.RLock()
        self._last_activity = time.time()
        self._fails = 0
        self._locked_until = 0.0
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self.conn.executescript("CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);"
                                "CREATE TABLE IF NOT EXISTS entries(id TEXT PRIMARY KEY, blob BLOB, updated TEXT);")
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    # meta helpers --------------------------------------------------------
    def _meta(self, k, default=None):
        r = self.conn.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
        return json.loads(r[0]) if r else default

    def _set_meta(self, k, v):
        self.conn.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (k, json.dumps(v)))
        self.conn.commit()

    def exists(self) -> bool:
        return self._meta("wrapped_pin") is not None

    @property
    def unlocked(self) -> bool:
        return self._dek is not None

    def seconds_until_lock(self) -> int:
        if not self.unlocked:
            return 0
        return max(0, int(self.cfg.get("vault.auto_lock_seconds", 120) - (time.time() - self._last_activity)))

    # crypto --------------------------------------------------------------
    @staticmethod
    def _wrap(key: bytes, dek: bytes) -> dict:
        nonce = secrets.token_bytes(12)
        return {"n": nonce.hex(), "c": AESGCM(key).encrypt(nonce, dek, b"nexus-dek").hex()}

    @staticmethod
    def _unwrap(key: bytes, w: dict) -> bytes:
        return AESGCM(key).decrypt(bytes.fromhex(w["n"]), bytes.fromhex(w["c"]), b"nexus-dek")

    def create(self, pin: str) -> None:
        if self.exists():
            raise VaultError("Vault already exists")
        if len(pin) < 6:
            raise VaultError("Use at least 6 characters for the vault PIN/password.")
        salt = secrets.token_bytes(16)
        dek = secrets.token_bytes(32)
        self._set_meta("salt", salt.hex())
        self._set_meta("kdf", SCRYPT)
        self._set_meta("wrapped_pin", self._wrap(_kdf(pin, salt), dek))
        self._dek = bytearray(dek)
        self._touch()
        self.bus.publish("vault.changed", {"locked": False})

    def _throttle(self):
        if time.time() < self._locked_until:
            raise VaultError(f"Too many failed attempts. Try again in {int(self._locked_until - time.time())}s.")

    def unlock_pin(self, pin: str) -> bool:
        self._throttle()
        try:
            k = self._meta("kdf", SCRYPT)
            key = _kdf(pin, bytes.fromhex(self._meta("salt")), k["n"], k["r"], k["p"])
            dek = self._unwrap(key, self._meta("wrapped_pin"))
        except (InvalidTag, TypeError, ValueError):
            self._fails += 1
            if self._fails >= 5:
                self._locked_until = time.time() + min(900, 15 * 2 ** (self._fails - 5))
            return False
        self._fails = 0
        self._dek = bytearray(dek)
        self._touch()
        self.bus.publish("vault.changed", {"locked": False})
        return True

    def unlock_with_device_key(self) -> bool:
        """Call ONLY after FaceAuth.verify() succeeded."""
        w = self._meta("wrapped_dev")
        if not w:
            return False
        try:
            import keyring
            hexkey = keyring.get_password(SERVICE, "device-key")
            if not hexkey:
                return False
            self._dek = bytearray(self._unwrap(bytes.fromhex(hexkey), w))
        except Exception:
            return False
        self._touch()
        self.bus.publish("vault.changed", {"locked": False})
        return True

    def face_unlock_enabled(self) -> bool:
        return self._meta("wrapped_dev") is not None

    def enable_face_unlock(self) -> None:
        self._need()
        if not keyring_available():
            raise VaultError("Face unlock needs a system keyring (GNOME Keyring / KWallet). Not available - PIN only.")
        import keyring
        devkey = secrets.token_bytes(32)
        keyring.set_password(SERVICE, "device-key", devkey.hex())
        self._set_meta("wrapped_dev", self._wrap(devkey, bytes(self._dek)))

    def disable_face_unlock(self) -> None:
        self.conn.execute("DELETE FROM meta WHERE k='wrapped_dev'")
        self.conn.commit()
        try:
            import keyring
            keyring.delete_password(SERVICE, "device-key")
        except Exception:
            pass

    def change_pin(self, old: str, new: str) -> None:
        self._need()
        if len(new) < 6:
            raise VaultError("Use at least 6 characters.")
        was_face = self.face_unlock_enabled()
        self._dek, keep = None, self._dek
        if not self.unlock_pin(old):
            self._dek = keep
            raise VaultError("Current PIN is incorrect.")
        salt = secrets.token_bytes(16)
        self._set_meta("salt", salt.hex())
        self._set_meta("wrapped_pin", self._wrap(_kdf(new, salt), bytes(self._dek)))
        if was_face:
            self.enable_face_unlock()

    def lock(self) -> None:
        with self._lock:
            if self._dek is not None:
                for i in range(len(self._dek)):
                    self._dek[i] = 0
            was = self._dek is not None
            self._dek = None
        if was:
            self.bus.publish("vault.changed", {"locked": True})

    def _touch(self):
        self._last_activity = time.time()

    def touch(self):
        if self.unlocked:
            self._touch()

    def tick(self):
        """Scheduler hook: auto-lock after inactivity."""
        if self.unlocked and time.time() - self._last_activity > self.cfg.get("vault.auto_lock_seconds", 120):
            self.lock()

    def _need(self):
        if self._dek is None:
            raise VaultError("Vault is locked.")
        self._touch()

    # entries -------------------------------------------------------------
    def _enc(self, eid: str, rec: dict) -> bytes:
        nonce = secrets.token_bytes(12)
        return nonce + AESGCM(bytes(self._dek)).encrypt(nonce, json.dumps(rec).encode(), eid.encode())

    def _dec(self, eid: str, blob: bytes) -> dict:
        return json.loads(AESGCM(bytes(self._dek)).decrypt(blob[:12], blob[12:], eid.encode()))

    def add(self, name: str, category: str, secret: str, username: str = "", notes: str = "") -> str:
        self._need()
        eid = secrets.token_hex(8)
        rec = {"name": name, "category": category, "username": username, "secret": secret, "notes": notes}
        self.conn.execute("INSERT INTO entries VALUES(?,?,datetime('now','localtime'))", (eid, self._enc(eid, rec)))
        self.conn.commit()
        self.bus.publish("vault.changed", {"locked": False})
        return eid

    def update(self, eid: str, **fields) -> None:
        self._need()
        rec = self.reveal(eid)
        rec.update({k: v for k, v in fields.items() if k in rec})
        self.conn.execute("UPDATE entries SET blob=?, updated=datetime('now','localtime') WHERE id=?", (self._enc(eid, rec), eid))
        self.conn.commit()

    def delete(self, eid: str) -> None:
        self._need()
        self.conn.execute("DELETE FROM entries WHERE id=?", (eid,))
        self.conn.commit()
        self.bus.publish("vault.changed", {"locked": False})

    def list(self) -> list[dict]:
        """Metadata only - never includes the secret."""
        self._need()
        out = []
        for eid, blob, upd in self.conn.execute("SELECT id,blob,updated FROM entries ORDER BY updated DESC"):
            r = self._dec(eid, blob)
            out.append({"id": eid, "name": r["name"], "category": r["category"], "username": r.get("username", ""),
                        "updated": upd, "has_notes": bool(r.get("notes"))})
        return out

    def reveal(self, eid: str) -> dict:
        """Full record including the secret. Only the UI may call this (never the assistant/LLM)."""
        self._need()
        row = self.conn.execute("SELECT blob FROM entries WHERE id=?", (eid,)).fetchone()
        if not row:
            raise VaultError("Entry not found")
        return self._dec(eid, row[0])

    def find_by_name(self, text: str) -> list[dict]:
        low = text.lower()
        return [e for e in self.list() if e["name"].lower() in low or any(w in e["name"].lower() for w in low.split() if len(w) > 3)]

    def count(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
