"""Where API keys live. Never in config.json, never in logs, never sent to the LLM.

Order of lookup: environment variable (GROQ_API_KEY) -> system keyring -> 0600 file in the data folder.
"""
from __future__ import annotations

import os
from pathlib import Path

from ..core.config import data_dir

SERVICE = "nexus-assistant"


def _keyring():
    try:
        import keyring
        from keyring.backends import fail
        return None if isinstance(keyring.get_keyring(), fail.Keyring) else keyring
    except Exception:
        return None


def _file(name: str) -> Path:
    d = data_dir() / "secrets"
    d.mkdir(exist_ok=True)
    try:
        d.chmod(0o700)
    except OSError:
        pass
    return d / f"{name}.key"


def get_key(name: str) -> str:
    env = os.environ.get(f"{name.upper()}_API_KEY", "").strip()
    if env:
        return env
    kr = _keyring()
    if kr:
        try:
            v = kr.get_password(SERVICE, name)
            if v:
                return v.strip()
        except Exception:
            pass
    f = _file(name)
    return f.read_text().strip() if f.exists() else ""


def key_source(name: str) -> str:
    if os.environ.get(f"{name.upper()}_API_KEY", "").strip():
        return f"environment variable {name.upper()}_API_KEY"
    kr = _keyring()
    if kr:
        try:
            if kr.get_password(SERVICE, name):
                return "system keyring"
        except Exception:
            pass
    return "protected file (mode 600)" if _file(name).exists() else ""


def set_key(name: str, value: str) -> str:
    value = value.strip()
    delete_key(name)
    kr = _keyring()
    if kr:
        try:
            kr.set_password(SERVICE, name, value)
            return "system keyring"
        except Exception:
            pass
    f = _file(name)
    f.write_text(value)
    f.chmod(0o600)
    return "protected file (mode 600)"


def delete_key(name: str) -> None:
    kr = _keyring()
    if kr:
        try:
            kr.delete_password(SERVICE, name)
        except Exception:
            pass
    _file(name).unlink(missing_ok=True)
