"""Tiny thread-safe publish/subscribe bus connecting all services."""
from __future__ import annotations

import logging
import threading
from collections import defaultdict
from typing import Any, Callable

log = logging.getLogger("nexus.bus")


class EventBus:
    def __init__(self) -> None:
        self._subs: dict[str, list[Callable[[str, Any], None]]] = defaultdict(list)
        self._lock = threading.Lock()

    def subscribe(self, topic: str, fn: Callable[[str, Any], None]) -> None:
        with self._lock:
            self._subs[topic].append(fn)

    def publish(self, topic: str, payload: Any = None) -> None:
        with self._lock:
            fns = list(self._subs.get(topic, ())) + list(self._subs.get("*", ()))
        for fn in fns:
            try:
                fn(topic, payload)
            except Exception:  # a broken subscriber must never break a publisher
                log.exception("subscriber failed for %s", topic)
