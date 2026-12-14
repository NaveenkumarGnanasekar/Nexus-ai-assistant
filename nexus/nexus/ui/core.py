"""UI plumbing: thread-safe event bridge, chat controller, background-job helper, confirmation bridge."""
from __future__ import annotations

import threading

from PySide6.QtCore import QObject, QThread, Signal
from PySide6.QtWidgets import QApplication


class UiBridge(QObject):
    """Re-emits bus events as a Qt signal so slots always run on the GUI thread."""
    event = Signal(str, object)

    def __init__(self, bus):
        super().__init__()
        bus.subscribe("*", lambda t, p: self.event.emit(t, p))


class ChatController(QObject):
    token = Signal(str)
    started = Signal(str)
    finished = Signal(object)
    busy = Signal(bool)

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self._busy = False

    @property
    def is_busy(self) -> bool:
        return self._busy

    def send(self, text: str, speak: bool = False) -> None:
        text = text.strip()
        if not text or self._busy:
            return
        self._busy = True
        self.busy.emit(True)
        self.started.emit(text)
        threading.Thread(target=self._run, args=(text, speak), daemon=True, name="nexus-chat").start()

    def _run(self, text: str, speak: bool) -> None:
        try:
            reply = self.ctx.assistant.respond(text, on_token=self.token.emit)
            if reply.text and reply.speak and (speak or self.ctx.cfg.get("voice.speak_replies")):
                self.ctx.voice.speak(reply.text)
        finally:
            self._busy = False
            self.busy.emit(False)
        self.finished.emit(reply)

    def listen(self) -> None:
        if self._busy or self.ctx.voice.state in ("listening", "transcribing"):
            self.ctx.voice.cancel_listen()
            return

        def run():
            text = self.ctx.voice.listen_once()
            if text:
                self.send(text, speak=True)
        threading.Thread(target=run, daemon=True, name="nexus-listen").start()

    def stop(self) -> None:
        self.ctx.assistant.cancel()
        self.ctx.voice.stop_speaking()
        self.ctx.voice.cancel_listen()


class _Bg(QObject):
    done = Signal(object, object)

    def __init__(self):
        super().__init__()
        self.done.connect(lambda cb, res: cb(res) if cb else None)


_bg: _Bg | None = None


def bg(fn, cb=None) -> None:
    """Run fn() on a worker thread; call cb(result_or_exception) on the GUI thread."""
    global _bg
    if _bg is None:
        _bg = _Bg()

    def run():
        try:
            r = fn()
        except Exception as e:  # noqa: BLE001
            r = e
        _bg.done.emit(cb, r)
    threading.Thread(target=run, daemon=True, name="nexus-bg").start()


class ConfirmBridge(QObject):
    """Lets worker threads ask the user for confirmation (blocks the worker, never the GUI)."""
    request = Signal(object)

    class Req:
        def __init__(self, title, detail, risk):
            self.title, self.detail, self.risk = title, detail, risk
            self.event, self.result = threading.Event(), False

    def __init__(self):
        super().__init__()
        self.handler = None  # set by MainWindow: fn(Req) -> bool (runs on GUI thread)

    def ask(self, title: str, detail: str, risk: str) -> bool:
        req = self.Req(title, detail, risk)
        app = QApplication.instance()
        if app and QThread.currentThread() == app.thread():
            return bool(self.handler(req)) if self.handler else False
        self.request.emit(req)
        req.event.wait(180)
        return req.result
