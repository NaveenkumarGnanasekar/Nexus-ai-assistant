"""Single background scheduler thread; jobs run on a small worker pool so nothing blocks."""
from __future__ import annotations

import heapq
import itertools
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

log = logging.getLogger("nexus.scheduler")


class Scheduler:
    def __init__(self, workers: int = 4):
        self._heap: list = []
        self._cv = threading.Condition()
        self._ids = itertools.count(1)
        self._cancelled: set[int] = set()
        self._periodic: dict[int, float] = {}
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="nexus-job")
        self._running = False
        self._thread: threading.Thread | None = None
        self._running_jobs: set[int] = set()

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, name="nexus-scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        with self._cv:
            self._running = False
            self._cv.notify_all()
        self._pool.shutdown(wait=False, cancel_futures=True)

    def call_later(self, delay: float, fn: Callable[[], None], name: str = "") -> int:
        tok = next(self._ids)
        with self._cv:
            heapq.heappush(self._heap, (time.monotonic() + max(0.0, delay), tok, fn, name))
            self._cv.notify()
        return tok

    def every(self, interval: float, fn: Callable[[], None], name: str = "", first_delay: float | None = None) -> int:
        tok = next(self._ids)
        self._periodic[tok] = interval
        with self._cv:
            d = interval if first_delay is None else first_delay
            heapq.heappush(self._heap, (time.monotonic() + d, tok, fn, name))
            self._cv.notify()
        return tok

    def cancel(self, tok: int) -> None:
        self._cancelled.add(tok)
        self._periodic.pop(tok, None)

    def _loop(self) -> None:
        while self._running:
            with self._cv:
                if not self._heap:
                    self._cv.wait(timeout=5)
                    continue
                when, tok, fn, name = self._heap[0]
                delay = when - time.monotonic()
                if delay > 0:
                    self._cv.wait(timeout=min(delay, 5))
                    continue
                heapq.heappop(self._heap)
            if tok in self._cancelled:
                continue
            if tok in self._periodic:  # reschedule before running; skip overlap
                with self._cv:
                    heapq.heappush(self._heap, (time.monotonic() + self._periodic[tok], tok, fn, name))
                if tok in self._running_jobs:
                    continue
            self._running_jobs.add(tok)
            try:
                self._pool.submit(self._run, tok, fn, name)
            except RuntimeError:
                return

    def _run(self, tok: int, fn: Callable[[], None], name: str) -> None:
        try:
            fn()
        except Exception:
            log.exception("job %s failed", name or fn)
        finally:
            self._running_jobs.discard(tok)
