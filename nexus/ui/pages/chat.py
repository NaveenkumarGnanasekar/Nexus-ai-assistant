"""Chat: streaming conversation view (shared by the chat page, dashboard and floating assistant)."""
from __future__ import annotations

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QScrollArea, QSizePolicy, QVBoxLayout,
                               QWidget)

from ..theme import theme
from ..widgets import Pill, StatusDot, button, clear_layout, label

CHIPS = [("☀ Morning briefing", "morning briefing"), ("✅ Pending tasks", "show all my pending tasks"),
         ("🎯 What needs attention?", "which project needs my attention today"), ("💻 How is my laptop?", "how is my laptop"),
         ("❓ What can you do?", "help")]


class Bubble(QFrame):
    def __init__(self, role: str, text: str = ""):
        super().__init__()
        self.role = role
        self.setObjectName("bubble_user" if role == "user" else "bubble_bot")
        lay = QVBoxLayout(self); lay.setContentsMargins(14, 10, 14, 10)
        self.lbl = QLabel(); self.lbl.setWordWrap(True); self.lbl.setTextFormat(Qt.TextFormat.MarkdownText)
        self.lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.LinksAccessibleByMouse)
        self.lbl.setOpenExternalLinks(True)
        self.lbl.setStyleSheet("color:white;" if role == "user" else "")
        lay.addWidget(self.lbl)
        self.setMaximumWidth(760)
        self.set_text(text)

    def set_text(self, t: str):
        self.text = t
        self.lbl.setText(t or "…")


class Composer(QPlainTextEdit):
    submit = Signal()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (e.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            self.submit.emit()
            return
        super().keyPressEvent(e)


class ChatView(QWidget):
    navigate = Signal(str, dict)

    def __init__(self, ctx, chat, compact=False, parent=None):
        super().__init__(parent)
        self.ctx, self.chat, self.compact = ctx, chat, compact
        self.cur: Bubble | None = None
        self.buf = ""
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(8)
        self.scroll = QScrollArea(); self.scroll.setWidgetResizable(True)
        self.box = QWidget(); self.vb = QVBoxLayout(self.box); self.vb.setContentsMargins(4, 4, 8, 4); self.vb.setSpacing(10); self.vb.addStretch(1)
        self.scroll.setWidget(self.box)
        lay.addWidget(self.scroll, 1)
        if not compact:
            chips = QHBoxLayout()
            for text, cmd in CHIPS:
                b = button(text, variant="chip"); b.clicked.connect(lambda _=False, c=cmd: self.chat.send(c)); chips.addWidget(b)
            chips.addStretch(1)
            lay.addLayout(chips)
        row = QHBoxLayout()
        self.input = Composer(); self.input.setPlaceholderText("Ask NEXUS anything, or give a command…  (Enter = send, Shift+Enter = new line)")
        self.input.setFixedHeight(54 if not compact else 44); self.input.submit.connect(self.send)
        self.mic = button("", "mic", "magic", "Speak (click again to cancel)"); self.mic.setFixedSize(46, 46); self.mic.clicked.connect(self.chat.listen)
        self.sendb = button("", "send", "primary", "Send"); self.sendb.setFixedSize(46, 46); self.sendb.clicked.connect(self._send_or_stop)
        row.addWidget(self.input, 1); row.addWidget(self.mic); row.addWidget(self.sendb)
        lay.addLayout(row)
        self.timer = QTimer(self); self.timer.setInterval(60); self.timer.timeout.connect(self._flush)
        chat.started.connect(self.on_started); chat.token.connect(self.on_token); chat.finished.connect(self.on_finished)
        chat.busy.connect(self.on_busy)
        self.load_history()

    # history -------------------------------------------------------------
    def load_history(self):
        self._clear()
        msgs = self.ctx.memory.messages(self.ctx.memory.current_conversation(), 30)
        if not msgs:
            self.add("assistant", "👋 Hi, I'm **NEXUS** — your local assistant. I run entirely on this laptop.\n\n"
                                  "Try: *“Create a task to finish my Nav2 tuning by Friday”*, *“How is my laptop?”* or ask a ROS 2 question. Type **help** for more.")
        for m in msgs:
            self.add(m["role"], m["content"])
        self._bottom()

    def _clear(self):
        while self.vb.count() > 1:
            it = self.vb.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

    def new_conversation(self):
        self.ctx.memory.start_new_conversation(); self.load_history()

    def add(self, role, text) -> Bubble:
        b = Bubble(role, text)
        row = QHBoxLayout()
        if role == "user":
            row.addStretch(1); row.addWidget(b)
        else:
            row.addWidget(b); row.addStretch(1)
        self.vb.insertLayout(self.vb.count() - 1, row)
        QTimer.singleShot(30, self._bottom)
        return b

    def _bottom(self):
        sb = self.scroll.verticalScrollBar(); sb.setValue(sb.maximum())

    # events --------------------------------------------------------------
    def send(self):
        t = self.input.toPlainText().strip()
        if t and not self.chat.is_busy:
            self.input.clear(); self.chat.send(t)

    def _send_or_stop(self):
        self.chat.stop() if self.chat.is_busy else self.send()

    def on_started(self, text):
        self.add("user", text)
        self.cur = self.add("assistant", "")
        self.buf = ""
        self.timer.start()

    def on_token(self, piece):
        self.buf += piece

    def _flush(self):
        if self.cur and self.buf:
            self.cur.set_text(self.buf); self._bottom()

    def on_finished(self, reply):
        self.timer.stop()
        if self.cur:
            self.cur.set_text(reply.text or self.buf or "(no response)")
            self.cur = None
        self._bottom()
        if reply.ui:
            self.navigate.emit(reply.ui.get("navigate", ""), reply.ui)

    def on_busy(self, busy):
        from .. import icons
        self.sendb.setIcon(icons.icon("stop" if busy else "send", "#FFFFFF", 20))
        self.sendb.setToolTip("Stop" if busy else "Send")
        self.input.setEnabled(not busy)
        if not busy:
            self.input.setFocus()


class ChatPage(QWidget):
    navigate = Signal(str, dict)

    def __init__(self, ctx, bridge, chat, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0)
        head = QHBoxLayout()
        self.dot = StatusDot("muted"); self.status = label("Checking Ollama…", "muted")
        self.model = QComboBox(); self.model.setMinimumWidth(220); self.model.activated.connect(self._pick)
        refresh = button("", "refresh", "ghost", "Detect installed models"); refresh.clicked.connect(self.refresh_models)
        newc = button("New chat", "plus", None); stop = button("Stop", "stop", "danger", "Stop generating / speaking")
        head.addWidget(self.dot); head.addWidget(self.status); head.addStretch(1)
        head.addWidget(label("Model:", "muted")); head.addWidget(self.model); head.addWidget(refresh); head.addWidget(newc); head.addWidget(stop)
        lay.addLayout(head)
        self.view = ChatView(ctx, chat)
        self.view.navigate.connect(self.navigate)
        lay.addWidget(self.view, 1)
        newc.clicked.connect(self.view.new_conversation); stop.clicked.connect(chat.stop)
        self.refresh_models()

    def showEvent(self, e):
        self.refresh_models(); self.view.input.setFocus(); super().showEvent(e)

    def refresh_models(self):
        from ..core import bg

        def work():
            up = self.ctx.ai.is_up()
            return up, (self.ctx.ai.list_models(True) if up else []), self.ctx.ai.current_model()

        def done(res):
            if isinstance(res, Exception):
                return
            up, models, cur = res
            chat_models = [m for m in models if "embed" not in m.lower()]
            self.model.blockSignals(True); self.model.clear(); self.model.addItems(chat_models)
            if cur in chat_models:
                self.model.setCurrentText(cur)
            self.model.blockSignals(False)
            self.dot.set("ok" if up and cur else "warn" if up else "crit")
            ai = self.ctx.ai
            prov = ai.provider_name
            self.status.setText(f"{prov} online · {len(chat_models)} model(s)" if up and cur else
                                f"{prov} online but no chat model available" if up else
                                ("Groq: no API key — add it in Settings → AI model" if ai.provider == "groq" and not ai.groq.has_key() else
                                 f"{prov} unreachable — rule-based commands still work" + (f" ({ai.last_error})" if ai.last_error else "")))
        bg(work, done)

    def _pick(self, i):
        self.ctx.ai.set_model(self.model.itemText(i))
