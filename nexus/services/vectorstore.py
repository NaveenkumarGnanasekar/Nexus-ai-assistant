"""Semantic retrieval: ChromaDB when available, otherwise a built-in SQLite+numpy store.

Embeddings come from Ollama (embed model) when installed; otherwise a deterministic offline
feature-hashing embedder keeps semantic-ish search working with zero downloads.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import sqlite3
import threading
from pathlib import Path

import numpy as np

log = logging.getLogger("nexus.vector")
DIM = 384
_tok = re.compile(r"[A-Za-z0-9_]+")


class HashEmbedder:
    name = "hash384"

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for t in texts:
            v = np.zeros(DIM, dtype=np.float32)
            words = [w.lower() for w in _tok.findall(t)]
            feats = words + [a + "_" + b for a, b in zip(words, words[1:])]
            for w in words:  # char trigrams give fuzzy matches (ros2 / ros_2, navigation / navigate)
                for i in range(max(1, len(w) - 2)):
                    feats.append("#" + w[i:i + 3])
            for f in feats:
                h = int.from_bytes(hashlib.blake2b(f.encode(), digest_size=8).digest(), "little")
                v[h % DIM] += 1.0 if (h >> 40) & 1 else -1.0
            n = float(np.linalg.norm(v)) or 1.0
            out.append((v / n).tolist())
        return out


class OllamaEmbedder:
    def __init__(self, client, model: str):
        self.client, self.model = client, model
        self.name = "ollama-" + re.sub(r"[^A-Za-z0-9]+", "_", model)

    def embed(self, texts: list[str]) -> list[list[float]]:
        return self.client.embed(texts, self.model)


def pick_embedder(ai, cfg):
    model = cfg.get("ai.embed_model")
    ai = getattr(ai, "ollama", ai)  # embeddings are always local (Groq has no embeddings API)
    try:
        if model and ai.is_up() and any(m.split(":")[0] == model.split(":")[0] for m in ai.list_models()):
            emb = OllamaEmbedder(ai, model)
            emb.embed(["probe"])
            return emb
    except Exception:
        log.info("Ollama embedder unavailable; using offline hashing embedder")
    return HashEmbedder()


def _clean_meta(meta: dict) -> dict:
    return {k: (v if isinstance(v, (str, int, float, bool)) else str(v)) for k, v in (meta or {}).items()
            if v is not None}


class _SqliteBackend:
    def __init__(self, path: Path):
        self.conn = sqlite3.connect(str(path / "vectors.sqlite"), check_same_thread=False)
        self.lock = threading.RLock()
        self.conn.execute("CREATE TABLE IF NOT EXISTS vec(coll TEXT, id TEXT, text TEXT, meta TEXT, v BLOB, "
                          "PRIMARY KEY(coll,id))")

    def upsert(self, coll, ids, texts, metas, embs):
        with self.lock:
            self.conn.executemany(
                "INSERT OR REPLACE INTO vec(coll,id,text,meta,v) VALUES(?,?,?,?,?)",
                [(coll, i, t, json.dumps(m), np.asarray(e, dtype=np.float32).tobytes())
                 for i, t, m, e in zip(ids, texts, metas, embs)])
            self.conn.commit()

    def query(self, coll, emb, k, where):
        with self.lock:
            rows = self.conn.execute("SELECT id,text,meta,v FROM vec WHERE coll=?", (coll,)).fetchall()
        if not rows:
            return []
        q = np.asarray(emb, dtype=np.float32)
        qn = np.linalg.norm(q) or 1.0
        res = []
        for i, t, m, b in rows:
            meta = json.loads(m)
            if where and any(meta.get(a) != b2 for a, b2 in where.items()):
                continue
            v = np.frombuffer(b, dtype=np.float32)
            if v.shape != q.shape:
                continue
            s = float(v @ q / ((np.linalg.norm(v) or 1.0) * qn))
            res.append({"id": i, "text": t, "meta": meta, "score": s})
        res.sort(key=lambda r: -r["score"])
        return res[:k]

    def delete(self, coll, ids=None, where=None):
        with self.lock:
            if ids is not None:
                self.conn.executemany("DELETE FROM vec WHERE coll=? AND id=?", [(coll, i) for i in ids])
            elif where:
                for r in self.conn.execute("SELECT id,meta FROM vec WHERE coll=?", (coll,)).fetchall():
                    meta = json.loads(r[1])
                    if all(meta.get(a) == b for a, b in where.items()):
                        self.conn.execute("DELETE FROM vec WHERE coll=? AND id=?", (coll, r[0]))
            else:
                self.conn.execute("DELETE FROM vec WHERE coll=?", (coll,))
            self.conn.commit()

    def count(self, coll):
        with self.lock:
            return self.conn.execute("SELECT COUNT(*) FROM vec WHERE coll=?", (coll,)).fetchone()[0]

    def ids(self, coll):
        with self.lock:
            return {r[0] for r in self.conn.execute("SELECT id FROM vec WHERE coll=?", (coll,))}


class _ChromaBackend:
    def __init__(self, path: Path):
        import chromadb
        from chromadb.config import Settings
        self.client = chromadb.PersistentClient(path=str(path / "chroma"),
                                                settings=Settings(anonymized_telemetry=False))
        self.cols = {}
        self.lock = threading.RLock()

    def _col(self, name):
        if name not in self.cols:
            self.cols[name] = self.client.get_or_create_collection(name, metadata={"hnsw:space": "cosine"})
        return self.cols[name]

    def upsert(self, coll, ids, texts, metas, embs):
        with self.lock:
            self._col(coll).upsert(ids=ids, documents=texts, embeddings=embs,
                                   metadatas=[m or {"_": 1} for m in metas])

    def query(self, coll, emb, k, where):
        with self.lock:
            c = self._col(coll)
            n = c.count()
            if n == 0:
                return []
            kw = {"where": where} if where else {}
            r = c.query(query_embeddings=[emb], n_results=min(k, n), **kw)
        out = []
        for i, t, m, d in zip(r["ids"][0], r["documents"][0], r["metadatas"][0], r["distances"][0]):
            out.append({"id": i, "text": t, "meta": m, "score": 1.0 - float(d)})
        return out

    def delete(self, coll, ids=None, where=None):
        with self.lock:
            c = self._col(coll)
            if ids is not None:
                if ids:
                    c.delete(ids=ids)
            elif where:
                c.delete(where=where)
            else:
                got = c.get()["ids"]
                if got:
                    c.delete(ids=got)

    def count(self, coll):
        with self.lock:
            return self._col(coll).count()

    def ids(self, coll):
        with self.lock:
            return set(self._col(coll).get()["ids"])


class VectorStore:
    def __init__(self, path: Path, embedder):
        path.mkdir(parents=True, exist_ok=True)
        self.embedder = embedder
        try:
            self.backend = _ChromaBackend(path)
            self.backend_name = "chromadb"
        except Exception as e:
            log.info("ChromaDB unavailable (%s); using built-in SQLite vector store", e)
            self.backend = _SqliteBackend(path)
            self.backend_name = "sqlite-fallback"

    def coll(self, kind: str) -> str:
        return f"nexus_{kind}_{self.embedder.name}"[:60]

    def add(self, kind, ids, texts, metas=None):
        if not ids:
            return
        metas = [_clean_meta(m) for m in (metas or [{} for _ in ids])]
        for i in range(0, len(ids), 32):
            sl = slice(i, i + 32)
            embs = self.embedder.embed(texts[sl])
            self.backend.upsert(self.coll(kind), ids[sl], texts[sl], metas[sl], embs)

    def search(self, kind, text, k=4, where=None, min_score=0.0):
        try:
            emb = self.embedder.embed([text])[0]
            res = self.backend.query(self.coll(kind), emb, k, where)
        except Exception:
            log.exception("vector search failed")
            return []
        return [r for r in res if r["score"] >= min_score]

    def delete(self, kind, ids=None, where=None):
        self.backend.delete(self.coll(kind), ids, where)

    def count(self, kind):
        return self.backend.count(self.coll(kind))

    def ids(self, kind):
        return self.backend.ids(self.coll(kind))
