"""Persistent memory: SQLite rows mirrored into the vector store for semantic recall."""
from __future__ import annotations

import logging

from ..core.db import Database, now_iso
from ..core.logsetup import looks_like_secret
from .vectorstore import VectorStore

log = logging.getLogger("nexus.memory")
KINDS = ["fact", "preference", "decision", "note", "debug", "progress"]


class MemoryService:
    def __init__(self, db: Database, vectors: VectorStore, bus):
        self.db, self.vectors, self.bus = db, vectors, bus

    # memories -------------------------------------------------------------
    def add(self, text: str, kind: str = "fact", project_id: int | None = None, pinned: bool = False) -> int | None:
        text = text.strip()
        if not text:
            return None
        if looks_like_secret(text):  # secrets never enter LLM-visible memory
            log.warning("refused to store text that looks like a secret")
            return None
        mid = self.db.execute("INSERT INTO memories(ts,kind,project_id,text,pinned) VALUES(?,?,?,?,?)",
                              (now_iso(), kind, project_id, text, int(pinned)))
        self._index(mid, text, kind, project_id)
        self.bus.publish("memory.changed", {"id": mid})
        return mid

    def _index(self, mid, text, kind, project_id):
        try:
            self.vectors.add("mem", [f"m{mid}"], [text], [{"kind": kind, "project_id": project_id or 0}])
        except Exception:
            log.exception("memory indexing failed")

    def update(self, mid: int, text: str | None = None, kind: str | None = None, pinned: bool | None = None):
        row = self.db.one("SELECT * FROM memories WHERE id=?", (mid,))
        if not row:
            return
        text = row["text"] if text is None else text
        if looks_like_secret(text):
            return
        kind = kind or row["kind"]
        pinned = row["pinned"] if pinned is None else int(pinned)
        self.db.execute("UPDATE memories SET text=?, kind=?, pinned=? WHERE id=?", (text, kind, pinned, mid))
        self._index(mid, text, kind, row["project_id"])
        self.bus.publish("memory.changed", {"id": mid})

    def delete(self, mid: int):
        self.db.execute("DELETE FROM memories WHERE id=?", (mid,))
        try:
            self.vectors.delete("mem", ids=[f"m{mid}"])
        except Exception:
            pass
        self.bus.publish("memory.changed", {"id": mid})

    def list(self, kind: str | None = None, project_id: int | None = None, limit: int = 500) -> list[dict]:
        q, p = "SELECT m.*, pr.name AS project FROM memories m LEFT JOIN projects pr ON pr.id=m.project_id WHERE 1=1", []
        if kind:
            q += " AND m.kind=?"; p.append(kind)
        if project_id:
            q += " AND m.project_id=?"; p.append(project_id)
        return self.db.query(q + " ORDER BY m.pinned DESC, m.ts DESC LIMIT ?", p + [limit])

    def recall(self, query: str, k: int = 4, min_score: float = 0.25, project_id: int | None = None) -> list[dict]:
        hits = self.vectors.search("mem", query, k=k, min_score=min_score,
                                   where={"project_id": project_id} if project_id else None)
        rows = []
        for h in hits:
            try:
                r = self.db.one("SELECT * FROM memories WHERE id=?", (int(h["id"][1:]),))
            except ValueError:
                r = None
            if r:
                r["score"] = h["score"]
                rows.append(r)
        pinned = self.db.query("SELECT * FROM memories WHERE pinned=1 ORDER BY ts DESC LIMIT 5")
        seen = {r["id"] for r in rows}
        return rows + [p for p in pinned if p["id"] not in seen]

    def reindex(self) -> int:
        have = self.vectors.ids("mem")
        rows = self.db.query("SELECT * FROM memories")
        missing = [r for r in rows if f"m{r['id']}" not in have]
        if missing:
            self.vectors.add("mem", [f"m{r['id']}" for r in missing], [r["text"] for r in missing],
                             [{"kind": r["kind"], "project_id": r["project_id"] or 0} for r in missing])
        return len(missing)

    # conversations -------------------------------------------------------
    def new_conversation(self, title: str = "New conversation") -> int:
        return self.db.execute("INSERT INTO conversations(title,created_at) VALUES(?,?)", (title, now_iso()))

    def current_conversation(self) -> int:
        cid = self.db.kv_get("current_conv")
        if cid and self.db.one("SELECT id FROM conversations WHERE id=?", (int(cid),)):
            return int(cid)
        cid = self.new_conversation()
        self.db.kv_set("current_conv", str(cid))
        return cid

    def start_new_conversation(self) -> int:
        cid = self.new_conversation()
        self.db.kv_set("current_conv", str(cid))
        return cid

    def add_message(self, conv_id: int, role: str, content: str) -> int:
        return self.db.execute("INSERT INTO messages(conv_id,ts,role,content) VALUES(?,?,?,?)",
                               (conv_id, now_iso(), role, content))

    def messages(self, conv_id: int, limit: int = 40) -> list[dict]:
        rows = self.db.query("SELECT * FROM messages WHERE conv_id=? ORDER BY id DESC LIMIT ?", (conv_id, limit))
        return rows[::-1]

    def conversations(self, limit: int = 100) -> list[dict]:
        return self.db.query("SELECT c.*, (SELECT COUNT(*) FROM messages m WHERE m.conv_id=c.id) AS n "
                             "FROM conversations c ORDER BY c.id DESC LIMIT ?", (limit,))

    def delete_conversation(self, cid: int):
        self.db.execute("DELETE FROM conversations WHERE id=?", (cid,))

    def set_title(self, cid: int, title: str):
        self.db.execute("UPDATE conversations SET title=? WHERE id=?", (title[:60], cid))

    # preferences ---------------------------------------------------------
    def pref_get(self, key, default=None):
        return self.db.kv_get("pref." + key, default)

    def pref_set(self, key, value):
        self.db.kv_set("pref." + key, str(value))
