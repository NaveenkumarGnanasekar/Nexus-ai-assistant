"""End-to-end LLM path against a mock Ollama server (streaming, context, action execution, debug memory)."""
import json
import os
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

os.environ["NEXUS_HOME"] = tempfile.mkdtemp()
from nexus.core.config import Config  # noqa: E402
from nexus.core.context import AppContext  # noqa: E402

SEEN = {}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _j(self, obj):
        b = json.dumps(obj).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        self._j({"version": "0"} if self.path == "/api/version" else {"models": [{"name": "qwen2.5:7b"}, {"name": "nomic-embed-text:latest"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/api/embed":
            return self._j({"embeddings": [[0.1] * 8 for _ in body["input"]]})
        SEEN["messages"] = body["messages"]
        self.send_response(200); self.end_headers()
        for piece in ["Sure! ", "Done. ", '<action>{"name":"create_task","args":{"title":"Calibrate LiDAR","due":"tomorrow"}}', "</action>"]:
            self.wfile.write((json.dumps({"message": {"content": piece}, "done": False}) + "\n").encode()); self.wfile.flush()
        self.wfile.write((json.dumps({"message": {"content": ""}, "done": True}) + "\n").encode())


def test_llm_pipeline():
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    cfg = Config(); cfg.set("ai.provider", "ollama", save=False); cfg.set("ai.host", f"http://127.0.0.1:{srv.server_port}", save=False)
    ctx = AppContext(cfg)
    assert ctx.ai.current_model() == "qwen2.5:7b" and ctx.ai.provider == "ollama"          # picks a chat model, ignores the embedding model
    ctx.memory.add("The robot uses the frame base_link", "fact")
    toks = []
    r = ctx.assistant.respond("Traceback error: why does my Nav2 costmap fail? please also add a calibrate lidar task", on_token=toks.append)
    assert r.source == "llm" and "<action>" not in "".join(toks) and "Sure!" in r.text
    assert any("Calibrate LiDAR" in t["title"] for t in ctx.projects.list_tasks("pending"))       # action executed
    system = SEEN["messages"][0]["content"]
    assert "NEXUS" in system and "Relevant memories" in system                                   # memory injected
    assert any(m["kind"] == "debug" for m in ctx.memory.list())                                    # debugging session remembered
    srv.shutdown()
