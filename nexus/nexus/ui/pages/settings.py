"""Settings: every option is persisted to config.json and applied live where possible."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QComboBox, QDoubleSpinBox, QFormLayout, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QScrollArea, QSlider, QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from ...services import startup
from ..theme import theme
from ..widgets import Card, Switch, button, label


class SettingsPage(QWidget):
    def __init__(self, ctx, bridge, win, parent=None):
        super().__init__(parent)
        self.ctx, self.win, self.cfg = ctx, win, ctx.cfg
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget(); lay.addWidget(self.tabs)
        self._general(); self._ai(); self._voice(); self._monitoring(); self._prod(); self._privacy(); self._workspace(); self._backup(); self._automation()

    # builders ------------------------------------------------------------
    def _tab(self, name):
        sc = QScrollArea(); sc.setWidgetResizable(True)
        w = QWidget(); sc.setWidget(w)
        v = QVBoxLayout(w); v.setContentsMargins(4, 8, 14, 14)
        card = Card(name, None, ("primary", "violet")); form = QFormLayout(); form.setVerticalSpacing(12); form.setHorizontalSpacing(24)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        card.body.addLayout(form); v.addWidget(card); v.addStretch(1)
        self.tabs.addTab(sc, name)
        return form, card

    def sw(self, form, text, key, tip="", cb=None):
        s = Switch(bool(self.cfg.get(key)))
        s.toggled.connect(lambda v: (self.cfg.set(key, v), cb(v) if cb else None)); s.setToolTip(tip)
        form.addRow(text, s); return s

    def spin(self, form, text, key, lo, hi, suffix="", step=1, dbl=False, cb=None):
        w = QDoubleSpinBox() if dbl else QSpinBox()
        w.setRange(lo, hi); w.setSingleStep(step); w.setSuffix(suffix); w.setValue(self.cfg.get(key, lo))
        w.valueChanged.connect(lambda v: (self.cfg.set(key, v), cb(v) if cb else None)); form.addRow(text, w); return w

    def txt(self, form, text, key, ph=""):
        w = QLineEdit(str(self.cfg.get(key) or "")); w.setPlaceholderText(ph)
        w.editingFinished.connect(lambda: self.cfg.set(key, w.text().strip())); form.addRow(text, w); return w

    def combo(self, form, text, key, items):
        w = QComboBox(); w.addItems(items); w.setCurrentText(str(self.cfg.get(key))); w.activated.connect(lambda i: self.cfg.set(key, w.itemText(i)))
        form.addRow(text, w); return w

    def btn(self, form, text, fn, variant=None, ic=None, caption=""):
        b = button(text, ic, variant); b.clicked.connect(fn); form.addRow(caption, b); return b

    # tabs ------------------------------------------------------------------
    def _general(self):
        f, _ = self._tab("General")
        self.theme_combo = QComboBox(); self.theme_combo.addItem("Bright & vibrant (default)", "bright"); self.theme_combo.addItem("Dark", "dark")
        self.theme_combo.setCurrentIndex(0 if self.cfg.get("ui.theme") == "bright" else 1)
        self.theme_combo.activated.connect(lambda i: self.set_theme(self.theme_combo.itemData(i))); f.addRow("Theme", self.theme_combo)
        fps = QSlider(Qt.Orientation.Horizontal); fps.setRange(10, 60); fps.setValue(self.cfg.get("ui.fps", 30))
        fl = QLabel(f"{fps.value()} fps"); fps.valueChanged.connect(lambda v: (fl.setText(f"{v} fps"), self.cfg.set("ui.fps", v), self.win.set_robot_fps(v)))
        r = QHBoxLayout(); r.addWidget(fps); r.addWidget(fl); f.addRow("Robot animation rate", r)
        self.sw(f, "Show buttons around the robot", "ui.robot_buttons", cb=lambda v: self.win.apply_robot_buttons(v))
        self.sw(f, "Close button minimises to the system tray", "ui.close_to_tray")
        self.sw(f, "Start hidden in the tray", "ui.start_hidden")
        self.spin(f, "Robot falls asleep after", "ui.sleep_after_minutes", 1, 120, " min")
        a = Switch(startup.autostart_enabled()); a.toggled.connect(startup.set_autostart); f.addRow("Start automatically with Ubuntu", a)
        self.btn(f, "Register Ctrl+Space shortcut (GNOME)", self._shortcut, "primary", "bolt", "Global shortcut")
        self.hk = label(f"In-app / X11 hotkey: {self.win.hotkey_status}", "muted", True); f.addRow("", self.hk)

    def set_theme(self, name):
        self.cfg.set("ui.theme", name); theme.set(name, QApplication.instance())

    def _shortcut(self):
        ok, msg = startup.install_gnome_shortcut()
        QMessageBox.information(self, "Shortcut", msg)

    def _ai(self):
        f, _ = self._tab("AI model")
        self.txt(f, "Ollama address", "ai.host")
        self.model = QComboBox(); self.model.setEditable(True); f.addRow("Chat model", self.model)
        self.model.activated.connect(lambda i: self.ctx.ai.set_model(self.model.itemText(i)))
        self.btn(f, "Detect installed models", self.detect, None, "refresh")
        self.ai_status = label("", "muted", True); f.addRow("", self.ai_status)
        self.spin(f, "Temperature", "ai.temperature", 0.0, 1.5, "", 0.1, True)
        self.spin(f, "Context window (tokens)", "ai.num_ctx", 1024, 32768, "", 512)
        self.spin(f, "Conversation turns remembered", "ai.history_turns", 2, 40)
        self.spin(f, "Docs retrieved per question", "ai.rag_top_k", 0, 8)
        self.spin(f, "Memories retrieved per question", "ai.memory_top_k", 0, 10)
        self.txt(f, "Keep model loaded for", "ai.keep_alive", "10m")
        self.txt(f, "Embedding model (optional)", "ai.embed_model", "nomic-embed-text")
        self.sw(f, "Start Ollama automatically when needed", "ai.auto_start_ollama")
        self.btn(f, "Unload model from RAM now", lambda: self.ctx.ai.unload(), None, "refresh")
        self.detect()

    def detect(self):
        from ..core import bg

        def done(res):
            if isinstance(res, Exception):
                return
            up, models, cur = res
            self.model.clear(); self.model.addItems(models)
            if cur:
                self.model.setCurrentText(cur)
            self.ai_status.setText(f"Online · {len(models)} model(s) found" if up else "Ollama is not running. Start it with: ollama serve")
        bg(lambda: (self.ctx.ai.is_up(), self.ctx.ai.chat_models() if self.ctx.ai.is_up() else [], self.ctx.ai.current_model()), done)

    def _voice(self):
        f, _ = self._tab("Voice")
        stt = self.ctx.voice.stt_status(); tts = self.ctx.voice.tts_status()
        f.addRow("Speech-to-text", label(("✅ " if stt[0] else "⚠ ") + stt[1], None, True))
        f.addRow("Text-to-speech", label(("✅ engine: " if tts[0] else "⚠ ") + tts[1], None, True))
        self.sw(f, "Speak every reply aloud", "voice.speak_replies")
        self.sw(f, "Wake word listening", "voice.wake_enabled", "Continuously listens locally; audio never leaves the laptop", cb=self.win.apply_wake)
        self.txt(f, "Wake word", "voice.wake_word", "hey nexus")
        self.combo(f, "Speech recognition model", "voice.stt_model", ["tiny.en", "base.en", "small.en", "tiny", "base", "small"])
        self.combo(f, "Speech engine", "voice.tts_engine", ["auto", "piper", "espeak", "spd"])
        self.txt(f, "Piper voice model (.onnx)", "voice.piper_model", "~/.local/share/nexus-assistant/voices/en_US-lessac-medium.onnx")
        self.spin(f, "Voice-activity threshold", "voice.vad_threshold", 0.002, 0.1, "", 0.002, True)
        self.spin(f, "Max recording length", "voice.max_record_seconds", 3, 60, " s")
        self.btn(f, "Test voice", lambda: self.ctx.voice.speak("Hello! NEXUS voice output is working."), None, "volume")

    def _monitoring(self):
        f, card = self._tab("Monitoring")
        self.spin(f, "Sampling interval (window visible)", "monitor.interval", 0.5, 30, " s", 0.5, True)
        self.spin(f, "Sampling interval (in background)", "monitor.background_interval", 1, 60, " s", 1, True)
        self.spin(f, "Re-notify warnings every", "monitor.renotify_warn_seconds", 60, 7200, " s", 60)
        self.spin(f, "Re-notify critical every", "monitor.renotify_crit_seconds", 30, 3600, " s", 30)
        g = QGridLayout(); g.setHorizontalSpacing(14)
        for i, h in enumerate(("Metric", "Warning", "Critical", "Sustained (s)")):
            g.addWidget(label(h, "muted"), 0, i)
        names = {"cpu_temp": "CPU temperature °C", "cpu_usage": "CPU usage %", "gpu_temp": "GPU temperature °C", "gpu_mem": "GPU memory %",
                 "ram": "RAM %", "swap": "Swap %", "disk": "Disk used %", "battery": "Battery % (low)"}
        for r, (k, n) in enumerate(names.items(), 1):
            g.addWidget(label(n), r, 0)
            for c, fld in enumerate(("warn", "crit", "sustain"), 1):
                s = QSpinBox(); s.setRange(0, 200); s.setValue(self.cfg.get(f"monitor.thresholds.{k}.{fld}", 0))
                s.valueChanged.connect(lambda v, kk=k, ff=fld: self.cfg.set(f"monitor.thresholds.{kk}.{ff}", v)); g.addWidget(s, r, c)
        card.body.addWidget(label("Thresholds — when crossed NEXUS shows an animated warning with readings and corrective actions", "h2")); card.body.addLayout(g)
        self.spin(f, "Max notifications per hour", "notifications.max_per_hour", 2, 60)
        self.spin(f, "Toast stays on screen", "notifications.toast_seconds", 4, 60, " s")
        self.spin(f, "Default postpone", "notifications.snooze_minutes", 1, 120, " min")

    def _prod(self):
        f, _ = self._tab("Productivity and briefing")
        for k, n in (("water", "Water"), ("break", "Break"), ("stretch", "Stretch")):
            self.sw(f, f"{n} reminders", f"productivity.{k}_enabled")
            self.spin(f, f"   every", f"productivity.{k}_minutes", 5, 480, " min")
        self.spin(f, "Consider idle after", "productivity.idle_seconds", 30, 1800, " s")
        self.spin(f, "Natural break counts after", "productivity.natural_break_minutes", 1, 30, " min")
        self.spin(f, "Default focus session", "productivity.focus_minutes", 5, 240, " min")
        self.sw(f, "Track application usage", "productivity.track_apps", "Active window name only (X11)")
        self.sw(f, "Daily morning briefing", "briefing.enabled")
        self.txt(f, "Briefing time (HH:MM)", "briefing.time", "08:30")

    def _privacy(self):
        f, _ = self._tab("Vault and privacy")
        self.spin(f, "Vault auto-lock after", "vault.auto_lock_seconds", 15, 3600, " s", 15)
        self.spin(f, "Clear copied secrets after", "vault.clipboard_clear_seconds", 5, 300, " s")
        self.spin(f, "Camera index", "vault.camera_index", 0, 8)
        self.spin(f, "Face match threshold", "vault.face_threshold", 0.2, 0.8, "", 0.01, True)
        ok, why = self.ctx.face.status()
        f.addRow("Face recognition", label(("✅ ready" if ok else "⚠ " + why), None, True))
        self.btn(f, "Vault & face unlock options…", lambda: self.win.go("vault", {}), "primary", "vault")
        self.sw(f, "Clipboard assistant (offer help for copied text)", "privacy.clipboard_assist", "Never reads text that looks like a secret")
        self.sw(f, "Keep clipboard history", "privacy.clipboard_history")

    def _workspace(self):
        f, _ = self._tab("Workspace")
        f.addRow("", label("Folders NEXUS indexes for local RAG (ROS 2 workspaces, docs, notes). Manage them in Memory → Knowledge base.", "muted", True))
        self.sw(f, "Index automatically at start-up", "workspace.auto_index")
        self.spin(f, "Skip files larger than", "workspace.max_file_kb", 50, 5000, " KB", 50)
        self.btn(f, "Open Knowledge base", lambda: self.win.go("memory", {}), None, "memory")

    def _backup(self):
        f, _ = self._tab("Backups")
        self.sw(f, "Automatic backups", "backup.enabled")
        self.spin(f, "Every", "backup.interval_hours", 1, 168, " h")
        self.spin(f, "Keep last", "backup.keep", 1, 60)
        self.lastb = label("", "muted", True); f.addRow("Last backup", self.lastb)
        def run():
            p = self.ctx.backup.run(); self.lastb.setText(str(p) if p else "failed")
        self.btn(f, "Back up now", run, "primary", "download")
        self.btn(f, "Open backups folder", lambda: self.ctx.automation.open_path(str(self.ctx.backup.folder)), None, "folder-open")
        self.lastb.setText(self.ctx.db.kv_get("last_backup") or "never")

    def _automation(self):
        f, _ = self._tab("Automation")
        self.sw(f, "Run read-only commands without asking", "automation.auto_run_safe", "ls, git status, ros2 topic list … Everything else always asks.")
        self.txt(f, "Shell init for commands", "automation.shell_init", "source /opt/ros/humble/setup.bash")
        self.spin(f, "Command timeout", "automation.command_timeout", 5, 600, " s")
        f.addRow("", label("Destructive commands (rm, mv, sudo, apt remove, git reset --hard, …) always need explicit confirmation; catastrophic ones are blocked.", "muted", True))
