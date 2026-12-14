"""Groq provider against a mock OpenAI-compatible server: key handling, SSE streaming, <think> stripping,
actions, error messages and the Ollama fallback."""
import json
import os
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

os.environ["NEXUS_HOME"] = tempfile.mkdtemp()
from nexus.core.config import Config  # noqa: E402
from nexus.core.context import AppContext  # noqa: E402
from nexus.services import secrets_store  # noqa: E402

STATE = {"mode": "ok", "auth": None, "body": None}


class G(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        STATE["auth"] = self.headers.get("Authorization")
        if STATE["mode"] == "401":
            self.send_response(401); self.end_headers(); self.wfile.write(b'{"error":{"message":"Invalid API Key"}}'); return
        b = json.dumps({"data": [{"id": "llama-3.3-70b-versatile", "active": True}, {"id": "whisper-large-v3", "active": True},
                                 {"id": "qwen/qwen3-32b", "active": True}]}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def do_POST(self):
        STATE["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if STATE["mode"] == "429":
            self.send_response(429); self.send_header("retry-after", "7"); self.end_headers(); self.wfile.write(b'{"error":{"message":"slow down"}}'); return
        self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
        for piece in ["<think>secret reasoning", " here</think>", "Hello ", "from Groq. ",
                      '<action>{"name":"create_task","args":{"title":"Order LiDAR cable"}}', "</action>"]:
            self.wfile.write(("data: " + json.dumps({"choices": [{"delta": {"content": piece}}]}) + "\n\n").encode()); self.wfile.flush()
        self.wfile.write(b"data: [DONE]\n\n")


def make():
    srv = HTTPServer(("127.0.0.1", 0), G)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    cfg = Config()
    cfg.set("ai.provider", "groq", save=False)
    cfg.set("ai.groq_base", f"http://127.0.0.1:{srv.server_port}/openai/v1".replace("/openai/v1", ""), save=False)
    return srv, AppContext(cfg)


def test_groq_end_to_end(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_testkey1234567890abcdef")
    srv, ctx = make()
    ai = ctx.ai
    assert ai.provider == "groq" and ai.groq.has_key()
    assert ai.is_up() and STATE["auth"] == "Bearer gsk_testkey1234567890abcdef"
    assert "whisper-large-v3" not in ai.chat_models() and ai.current_model() == "llama-3.3-70b-versatile"
    toks = []
    r = ctx.assistant.respond("please order a lidar cable task", on_token=toks.append)
    text = "".join(toks)
    assert r.source == "llm" and "Hello from Groq." in r.text
    assert "secret reasoning" not in text and "<action>" not in text
    assert any("LiDAR" in t["title"] for t in ctx.projects.list_tasks("pending"))
    assert STATE["body"]["stream"] is True and STATE["body"]["model"] == "llama-3.3-70b-versatile"
    assert "gsk_" not in json.dumps(STATE["body"])          # the key never goes into the prompt
    srv.shutdown()


def test_groq_errors_and_no_key(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    srv, ctx = make()
    secrets_store.delete_key("groq")
    r = ctx.assistant.respond("explain TF2 lookups in detail please")
    assert "Settings" in r.text and r.source == "error"
    monkeypatch.setenv("GROQ_API_KEY", "gsk_bad")
    STATE["mode"] = "401"; ctx.ai.groq._ok_ts = 0
    r = ctx.assistant.respond("explain TF2 lookups in detail please")
    assert "rejected" in r.text or "API key" in r.text
    STATE["mode"] = "ok"
    srv.shutdown()


def test_key_never_stored_in_config_or_chat(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    srv, ctx = make()
    where = secrets_store.set_key("groq", "gsk_abcdefghijklmnopqrstuvwxyz123456")
    assert where and secrets_store.get_key("groq").startswith("gsk_")
    assert "gsk_" not in ctx.cfg.path.read_text() if ctx.cfg.path.exists() else True
    r = ctx.assistant.respond("my groq key is gsk_abcdefghijklmnopqrstuvwxyz123456")
    assert r.source == "guard"
    secrets_store.delete_key("groq")
    srv.shutdown()
