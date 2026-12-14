"""Ollama client: model discovery, streaming chat, embeddings, optional auto-start."""
from __future__ import annotations

import json
import logging
import shutil
import subprocess
import threading
import time
from typing import Callable, Iterator

import requests

log = logging.getLogger("nexus.ai")


class OllamaClient:
    def __init__(self, cfg):
        self.cfg = cfg
        self._cancel = threading.Event()
        self._models: list[str] = []
        self._models_ts = 0.0
        self._proc: subprocess.Popen | None = None
        self.last_error = ""

    @property
    def host(self) -> str:
        return self.cfg.get("ai.host", "http://127.0.0.1:11434").rstrip("/")

    def is_up(self, timeout: float = 1.5) -> bool:
        try:
            return requests.get(self.host + "/api/version", timeout=timeout).ok
        except Exception as e:
            self.last_error = str(e)
            return False

    def ensure_server(self) -> bool:
        if self.is_up():
            return True
        if not self.cfg.get("ai.auto_start_ollama") or not shutil.which("ollama"):
            return False
        try:
            self._proc = subprocess.Popen(["ollama", "serve"], stdout=subprocess.DEVNULL,
                                          stderr=subprocess.DEVNULL, start_new_session=True)
        except Exception as e:
            self.last_error = str(e)
            return False
        for _ in range(20):
            time.sleep(0.5)
            if self.is_up():
                return True
        return False

    def list_models(self, force: bool = False) -> list[str]:
        if not force and time.time() - self._models_ts < 20 and self._models:
            return self._models
        try:
            r = requests.get(self.host + "/api/tags", timeout=3)
            self._models = sorted(m["name"] for m in r.json().get("models", []))
            self._models_ts = time.time()
        except Exception:
            self._models = []
        return self._models

    def chat_models(self) -> list[str]:
        return [m for m in self.list_models() if "embed" not in m.lower()]

    def current_model(self) -> str | None:
        models = self.chat_models()
        want = self.cfg.get("ai.model")
        if want and want in models:
            return want
        for pref in self.cfg.get("ai.preferred", []):
            for m in models:
                if m.lower().startswith(pref.lower()):
                    return m
        return models[0] if models else None

    def set_model(self, name: str) -> None:
        self.cfg.set("ai.model", name)

    def cancel(self) -> None:
        self._cancel.set()

    def chat_stream(self, messages: list[dict], model: str | None = None) -> Iterator[str]:
        model = model or self.current_model()
        if not model:
            raise RuntimeError("No local model installed. Run: ollama pull qwen2.5:7b")
        self._cancel.clear()
        body = {"model": model, "messages": messages, "stream": True,
                "keep_alive": self.cfg.get("ai.keep_alive", "10m"),
                "options": {"temperature": self.cfg.get("ai.temperature", 0.6),
                            "num_ctx": int(self.cfg.get("ai.num_ctx", 4096))}}
        with requests.post(self.host + "/api/chat", json=body, stream=True, timeout=(5, 300)) as r:
            if r.status_code != 200:
                raise RuntimeError(f"Ollama error {r.status_code}: {r.text[:200]}")
            for line in r.iter_lines():
                if self._cancel.is_set():
                    break
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if "error" in obj:
                    raise RuntimeError(obj["error"])
                piece = obj.get("message", {}).get("content", "")
                if piece:
                    yield piece
                if obj.get("done"):
                    break

    def complete(self, prompt: str, system: str = "") -> str:
        msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
        return "".join(self.chat_stream(msgs))

    def embed(self, texts: list[str], model: str) -> list[list[float]]:
        r = requests.post(self.host + "/api/embed", json={"model": model, "input": texts}, timeout=60)
        r.raise_for_status()
        return r.json()["embeddings"]

    def unload(self) -> None:
        m = self.current_model()
        if m and self.is_up():
            try:
                requests.post(self.host + "/api/generate", json={"model": m, "keep_alive": 0}, timeout=3)
            except Exception:
                pass

    def stop_started_server(self) -> None:
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
