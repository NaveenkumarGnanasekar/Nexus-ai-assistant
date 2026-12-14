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


# ====================================================================================
# Groq (OpenAI-compatible cloud API) + provider router
# ====================================================================================
from . import secrets_store  # noqa: E402

NON_CHAT = ("whisper", "tts", "guard", "playai", "orpheus", "embed", "distil-whisper")


class TagStripper:
    """Removes <think>…</think> reasoning blocks (Qwen3 / DeepSeek style) from a token stream."""

    def __init__(self, open_tag="<think>", close_tag="</think>"):
        self.o, self.c, self.buf, self.hidden = open_tag, close_tag, "", False

    def feed(self, chunk: str) -> str:
        self.buf += chunk
        out = ""
        while True:
            if self.hidden:
                i = self.buf.find(self.c)
                if i < 0:
                    self.buf = self.buf[-len(self.c):]
                    return out
                self.buf = self.buf[i + len(self.c):].lstrip("\n")
                self.hidden = False
            i = self.buf.find(self.o)
            if i >= 0:
                out += self.buf[:i]
                self.buf = self.buf[i + len(self.o):]
                self.hidden = True
                continue
            keep = next((n for n in range(min(len(self.o) - 1, len(self.buf)), 0, -1) if self.o.startswith(self.buf[-n:])), 0)
            out += self.buf[:len(self.buf) - keep]
            self.buf = self.buf[len(self.buf) - keep:]
            return out

    def flush(self) -> str:
        out = "" if self.hidden else self.buf
        self.buf = ""
        return out


class GroqClient:
    name, cloud = "Groq", True

    def __init__(self, cfg):
        self.cfg = cfg
        self._cancel = threading.Event()
        self._models: list[str] = []
        self._models_ts = 0.0
        self._ok_ts = 0.0
        self.last_error = ""

    @property
    def host(self) -> str:
        return self.cfg.get("ai.groq_base", "https://api.groq.com/openai/v1").rstrip("/")

    def key(self) -> str:
        return secrets_store.get_key("groq")

    def has_key(self) -> bool:
        return bool(self.key())

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.key()}", "Content-Type": "application/json", "User-Agent": "nexus-assistant/1.0"}

    def _explain(self, r) -> str:
        try:
            msg = r.json().get("error", {}).get("message", "")
        except Exception:
            msg = r.text[:200]
        if r.status_code in (401, 403):
            return "Groq rejected the API key. Check or re-enter it in Settings → AI model."
        if r.status_code == 429:
            return f"Groq rate limit reached — try again in {r.headers.get('retry-after', 'a few')} s. ({msg[:120]})"
        if r.status_code == 404:
            return f"That model is not available on Groq: {msg[:120]}"
        return f"Groq error {r.status_code}: {msg[:200]}"

    def is_up(self, timeout: float = 4.0) -> bool:
        if not self.has_key():
            self.last_error = "No Groq API key set"
            return False
        if time.time() - self._ok_ts < 90:
            return True
        try:
            r = requests.get(self.host + "/models", headers=self._headers(), timeout=timeout)
            if not r.ok:
                self.last_error = self._explain(r)
                return False
            self._models = sorted(m["id"] for m in r.json().get("data", []) if m.get("active", True))
            self._models_ts = self._ok_ts = time.time()
            return True
        except Exception as e:
            self.last_error = f"Cannot reach Groq ({type(e).__name__}) — offline?"
            return False

    def ensure_server(self) -> bool:
        return self.is_up()

    def list_models(self, force: bool = False) -> list[str]:
        if force or not self._models:
            self._ok_ts = 0
            self.is_up()
        return self._models

    def chat_models(self) -> list[str]:
        return [m for m in self.list_models() if not any(x in m.lower() for x in NON_CHAT)]

    def current_model(self) -> str | None:
        models = self.chat_models()
        want = self.cfg.get("ai.groq_model")
        if want and (not models or want in models):
            return want
        for pref in self.cfg.get("ai.groq_preferred", []):
            if pref in models:
                return pref
        return models[0] if models else (want or "llama-3.3-70b-versatile")

    def set_model(self, name: str) -> None:
        self.cfg.set("ai.groq_model", name)

    def cancel(self) -> None:
        self._cancel.set()

    def chat_stream(self, messages: list[dict], model: str | None = None) -> Iterator[str]:
        if not self.has_key():
            raise RuntimeError("No Groq API key set. Open Settings → AI model and paste it there.")
        self._cancel.clear()
        body = {"model": model or self.current_model(), "messages": messages, "stream": True,
                "temperature": self.cfg.get("ai.temperature", 0.6),
                "max_completion_tokens": int(self.cfg.get("ai.max_tokens", 2048))}
        try:
            r = requests.post(self.host + "/chat/completions", headers=self._headers(), json=body, stream=True, timeout=(8, 120))
        except requests.RequestException as e:
            self.last_error = f"Cannot reach Groq ({type(e).__name__})"
            raise RuntimeError(self.last_error) from e
        with r:
            if r.status_code != 200:
                self.last_error = self._explain(r)
                raise RuntimeError(self.last_error)
            r.encoding = "utf-8"
            strip = TagStripper()
            for raw in r.iter_lines(decode_unicode=True):
                if self._cancel.is_set():
                    break
                if not raw or not raw.startswith("data:"):
                    continue
                data = raw[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    obj = json.loads(data)
                except ValueError:
                    continue
                if "error" in obj:
                    raise RuntimeError(str(obj["error"].get("message", "Groq error"))[:200])
                piece = ((obj.get("choices") or [{}])[0].get("delta") or {}).get("content") or ""
                piece = strip.feed(piece) if piece else ""
                if piece:
                    yield piece
            tail = strip.flush()
            if tail:
                yield tail

    def complete(self, prompt: str, system: str = "") -> str:
        msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
        return "".join(self.chat_stream(msgs))

    def embed(self, texts, model):  # Groq has no embeddings endpoint
        raise NotImplementedError("Groq does not provide embeddings")

    def unload(self) -> None:
        pass

    def stop_started_server(self) -> None:
        pass


class AIService:
    """Single entry point used by the whole app. Provider = 'groq' (cloud) or 'ollama' (local)."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.ollama = OllamaClient(cfg)
        self.groq = GroqClient(cfg)
        self._notice = ""

    @property
    def provider(self) -> str:
        p = self.cfg.get("ai.provider", "groq")
        return p if p in ("groq", "ollama") else "groq"

    @property
    def active(self):
        return self.groq if self.provider == "groq" else self.ollama

    @property
    def provider_name(self) -> str:
        return "Groq" if self.provider == "groq" else "Ollama"

    @property
    def cloud(self) -> bool:
        return self.provider == "groq"

    @property
    def host(self) -> str:
        return self.active.host

    @property
    def last_error(self) -> str:
        return self.active.last_error

    def is_up(self, *a, **k) -> bool:
        return self.active.is_up(*a, **k)

    def ensure_server(self) -> bool:
        if self.active.ensure_server():
            return True
        # Groq unreachable -> is a local fallback possible?
        return bool(self.provider == "groq" and self.cfg.get("ai.fallback_ollama", True) and self.ollama.is_up()
                    and self.ollama.current_model())

    def list_models(self, force: bool = False):
        return self.active.list_models(force)

    def chat_models(self):
        return self.active.chat_models()

    def current_model(self):
        m = self.active.current_model()
        if m is None and self.provider == "groq" and self.cfg.get("ai.fallback_ollama", True):
            return self.ollama.current_model()
        return m

    def set_model(self, name: str) -> None:
        self.active.set_model(name)

    def cancel(self) -> None:
        self.ollama.cancel(); self.groq.cancel()

    def consume_notice(self) -> str:
        n, self._notice = self._notice, ""
        return n

    def chat_stream(self, messages, model=None):
        if self.provider != "groq":
            yield from self.ollama.chat_stream(messages, model)
            return
        started = False
        try:
            for piece in self.groq.chat_stream(messages, model):
                started = True
                yield piece
            return
        except Exception:
            if started or not self.cfg.get("ai.fallback_ollama", True) or not (self.ollama.is_up() and self.ollama.current_model()):
                raise
        self._notice = f"_Groq was unavailable ({self.groq.last_error}) — this answer came from local Ollama._"
        yield from self.ollama.chat_stream(messages, None)

    def complete(self, prompt: str, system: str = "") -> str:
        msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
        return "".join(self.chat_stream(msgs))

    def embed(self, texts, model):
        return self.ollama.embed(texts, model)

    def unload(self) -> None:
        self.ollama.unload()

    def stop_started_server(self) -> None:
        self.ollama.stop_started_server()
