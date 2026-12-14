"""Local RAG over project docs, workspaces and notes + workspace understanding helpers."""
from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path

log = logging.getLogger("nexus.rag")
SKIP_DIRS = {".git", "node_modules", "__pycache__", "build", "install", "log", ".cache", ".venv", "venv", "site-packages",
             ".idea", ".vscode", "dist", ".pytest_cache", ".mypy_cache"}


def chunk_text(text: str, size: int = 900, overlap: int = 120) -> list[str]:
    lines, chunks, cur = text.splitlines(), [], ""
    for ln in lines:
        if len(cur) + len(ln) + 1 > size and cur:
            chunks.append(cur)
            cur = cur[-overlap:] if overlap else ""
        cur += ln + "\n"
    if cur.strip():
        chunks.append(cur)
    return chunks


class RagService:
    def __init__(self, db, vectors, cfg, bus):
        self.db, self.vectors, self.cfg, self.bus = db, vectors, cfg, bus
        self._busy = threading.Lock()
        self.progress = ""

    def roots(self) -> list[Path]:
        from ..core.config import user_dir
        r = [Path(p).expanduser() for p in self.cfg.get("workspace.roots", [])]
        notes = user_dir() / "notes"
        notes.mkdir(exist_ok=True)
        return [p for p in r + [notes] if p.exists()]

    def iter_files(self, root: Path):
        exts = set(self.cfg.get("workspace.extensions", []))
        maxb = int(self.cfg.get("workspace.max_file_kb", 600)) * 1024
        for dp, dn, fn in os.walk(root):
            dn[:] = [d for d in dn if d not in SKIP_DIRS and not d.startswith(".")]
            for f in fn:
                p = Path(dp) / f
                if p.suffix.lower() in exts or f in ("CMakeLists.txt", "package.xml", "Dockerfile"):
                    try:
                        if p.stat().st_size <= maxb:
                            yield p
                    except OSError:
                        pass

    def index_file(self, p: Path) -> int:
        emb = self.vectors.embedder.name
        try:
            mt = p.stat().st_mtime
            row = self.db.one("SELECT mtime FROM indexed_files WHERE path=? AND embedder=?", (str(p), emb))
            if row and abs(row["mtime"] - mt) < 1:
                return 0
            text = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return 0
        chunks = chunk_text(text)
        h = hashlib.md5(str(p).encode()).hexdigest()[:12]
        self.vectors.delete("doc", where={"path": str(p)})
        self.vectors.add("doc", [f"{h}-{i}" for i in range(len(chunks))], chunks,
                         [{"path": str(p), "chunk": i} for i in range(len(chunks))])
        self.db.execute("INSERT OR REPLACE INTO indexed_files VALUES(?,?,?,?)", (str(p), emb, mt, len(chunks)))
        return len(chunks)

    def index_all(self, force: bool = False) -> dict:
        if not self._busy.acquire(blocking=False):
            return {"skipped": True}
        files = chunks = 0
        try:
            if force:
                self.db.execute("DELETE FROM indexed_files WHERE embedder=?", (self.vectors.embedder.name,))
            for root in self.roots():
                for p in self.iter_files(root):
                    n = self.index_file(p)
                    if n:
                        files += 1; chunks += n
                        self.progress = f"Indexed {files} files…"
                        self.bus.publish("rag.progress", {"files": files})
            self.progress = ""
        except Exception:
            log.exception("indexing failed")
        finally:
            self._busy.release()
        self.bus.publish("rag.done", {"files": files, "chunks": chunks})
        return {"files": files, "chunks": chunks}

    def index_in_background(self, force=False):
        threading.Thread(target=self.index_all, args=(force,), daemon=True, name="nexus-index").start()

    def search(self, query: str, k: int = 4, min_score: float = 0.2) -> list[dict]:
        return self.vectors.search("doc", query, k=k, min_score=min_score)

    def sources(self) -> list[dict]:
        return self.db.query("SELECT path, chunks, mtime FROM indexed_files WHERE embedder=? ORDER BY path",
                             (self.vectors.embedder.name,))

    # workspace helpers ---------------------------------------------------
    def grep(self, pattern: str, root: Path | None = None, limit: int = 40) -> list[str]:
        roots = [root] if root else self.roots()
        out = []
        rg = shutil.which("rg")
        for r in roots:
            if rg:
                try:
                    res = subprocess.run([rg, "-n", "--max-count", "3", "-S", "-g", "!build", "-g", "!install", pattern, str(r)],
                                         capture_output=True, text=True, timeout=15)
                    out += res.stdout.splitlines()[:limit]
                    continue
                except Exception:
                    pass
            rx = re.compile(re.escape(pattern), re.I)
            for p in self.iter_files(r):
                try:
                    for i, ln in enumerate(p.read_text(errors="ignore").splitlines(), 1):
                        if rx.search(ln):
                            out.append(f"{p}:{i}:{ln.strip()[:160]}")
                            if len(out) >= limit:
                                return out
                except OSError:
                    pass
        return out[:limit]

    def describe_tree(self, root: str | Path, depth: int = 3, max_entries: int = 120) -> str:
        root = Path(root).expanduser()
        if not root.exists():
            return f"{root} does not exist."
        lines, n = [], 0
        base = len(root.parts)
        for dp, dn, fn in os.walk(root):
            dn[:] = sorted(d for d in dn if d not in SKIP_DIRS and not d.startswith("."))
            d = len(Path(dp).parts) - base
            if d >= depth:
                dn[:] = []
            lines.append("  " * d + (Path(dp).name or str(dp)) + "/")
            for f in sorted(fn)[:12]:
                lines.append("  " * (d + 1) + f)
            n += 1 + len(fn)
            if len(lines) > max_entries:
                lines.append("  … (truncated)")
                break
        info = self.detect_ros(root)
        return "\n".join(lines) + ("\n\n" + info if info else "")

    def detect_ros(self, root: Path) -> str:
        pk = []
        for dp, dn, fn in os.walk(root):
            dn[:] = [d for d in dn if d not in SKIP_DIRS and not d.startswith(".")]
            if "package.xml" in fn:
                try:
                    txt = (Path(dp) / "package.xml").read_text(errors="ignore")
                    name = re.search(r"<name>(.*?)</name>", txt)
                    bt = "ament_cmake" if (Path(dp) / "CMakeLists.txt").exists() else "ament_python" if (Path(dp) / "setup.py").exists() else "?"
                    pk.append(f"{name.group(1) if name else Path(dp).name} ({bt}) at {Path(dp).relative_to(root)}")
                except OSError:
                    pass
        return ("ROS 2 packages detected:\n" + "\n".join("  - " + p for p in pk[:30])) if pk else ""

    def read_file(self, path: str, max_bytes: int = 20000) -> str:
        p = Path(path).expanduser()
        if not p.is_file():
            return f"File not found: {p}"
        return p.read_text(encoding="utf-8", errors="replace")[:max_bytes]
