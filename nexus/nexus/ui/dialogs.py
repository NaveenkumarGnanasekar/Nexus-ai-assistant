"""Dialogs: confirmation, PIN, task/project/reminder editors, vault entry, face scan, text viewer."""
from __future__ import annotations

import secrets
import string
import threading
from datetime import datetime, timedelta

from PySide6.QtCore import QDateTime, Qt, Signal, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDateTimeEdit, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QPlainTextEdit, QPushButton, QSpinBox, QTextBrowser, QVBoxLayout, QWidget)

from ..core.db import parse_ts
from . import icons
from .theme import theme
from .widgets import button, label


class BaseDialog(QDialog):
    def __init__(self, title, parent=None, width=460):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(width)
        self.setModal(True)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(22, 20, 22, 18)
        self.lay.setSpacing(12)
        self.lay.addWidget(label(title, "title"))

    def buttons(self, ok_text="Save", variant="primary"):
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = button("Cancel", variant="ghost")
        ok = button(ok_text, variant=variant)
        cancel.clicked.connect(self.reject)
        ok.clicked.connect(self.accept)
        ok.setDefault(True)
        row.addWidget(cancel); row.addWidget(ok)
        self.lay.addLayout(row)
        return ok


class ConfirmDialog(BaseDialog):
    def __init__(self, title, detail, risk, parent=None):
        super().__init__(title, parent, 520)
        destructive = risk == "destructive"
        if destructive:
            warn = label("⚠  Potentially destructive action", "h2")
            warn.setStyleSheet(f"color:{theme.p['crit']};")
            self.lay.addWidget(warn)
        box = QTextBrowser()
        box.setPlainText(detail)
        box.setMaximumHeight(200)
        box.setStyleSheet("font-family: 'DejaVu Sans Mono','Ubuntu Mono',monospace;")
        self.lay.addWidget(box)
        self.ack = None
        if destructive:
            self.ack = QCheckBox("I understand this may be irreversible and want to run it")
            self.lay.addWidget(self.ack)
        ok = self.buttons("Run" if not destructive else "Run anyway", "danger" if destructive else "primary")
        if self.ack:
            ok.setEnabled(False)
            self.ack.toggled.connect(ok.setEnabled)


class PinDialog(BaseDialog):
    def __init__(self, title="Unlock vault", create=False, parent=None, change=False):
        super().__init__(title, parent, 380)
        self.old = self.pin = self.pin2 = None
        if change:
            self.old = QLineEdit(); self.old.setEchoMode(QLineEdit.EchoMode.Password); self.old.setPlaceholderText("Current PIN / password")
            self.lay.addWidget(self.old)
        self.pin = QLineEdit(); self.pin.setEchoMode(QLineEdit.EchoMode.Password)
        self.pin.setPlaceholderText("New PIN / password (min 6 characters)" if (create or change) else "PIN / password")
        self.lay.addWidget(self.pin)
        if create or change:
            self.pin2 = QLineEdit(); self.pin2.setEchoMode(QLineEdit.EchoMode.Password); self.pin2.setPlaceholderText("Repeat")
            self.lay.addWidget(self.pin2)
            self.lay.addWidget(label("Choose something you will remember — it cannot be recovered. Everything in the vault is encrypted with it.", "muted", True))
        self.err = label("", None, True)
        self.err.setStyleSheet(f"color:{theme.p['crit']};")
        self.lay.addWidget(self.err)
        self.buttons("Create" if create else "Unlock")

    def accept(self):
        if self.pin2 is not None and self.pin.text() != self.pin2.text():
            self.err.setText("The two entries do not match.")
            return
        if self.pin2 is not None and len(self.pin.text()) < 6:
            self.err.setText("Use at least 6 characters.")
            return
        super().accept()


class ProjectDialog(BaseDialog):
    def __init__(self, project=None, parent=None):
        super().__init__("Edit project" if project else "New project", parent, 480)
        f = QFormLayout()
        self.name = QLineEdit(project["name"] if project else "")
        self.cat = QComboBox(); self.cat.setEditable(True)
        self.cat.addItems(["general", "robotics", "software", "research", "personal", "study"])
        self.cat.setCurrentText(project["category"] if project else "robotics")
        self.prio = QComboBox(); self.prio.addItems(["High", "Medium", "Low"]); self.prio.setCurrentIndex((project["priority"] if project else 2) - 1)
        self.desc = QPlainTextEdit(project["description"] if project else ""); self.desc.setFixedHeight(80)
        self.has_dl = QCheckBox("Deadline")
        self.dl = QDateTimeEdit(QDateTime.currentDateTime().addDays(14)); self.dl.setCalendarPopup(True)
        dt = parse_ts(project["deadline"]) if project else None
        if dt:
            self.has_dl.setChecked(True); self.dl.setDateTime(QDateTime(dt))
        self.dl.setEnabled(self.has_dl.isChecked()); self.has_dl.toggled.connect(self.dl.setEnabled)
        for k, w in (("Name", self.name), ("Category", self.cat), ("Priority", self.prio), ("Description", self.desc)):
            f.addRow(k, w)
        f.addRow(self.has_dl, self.dl)
        self.lay.addLayout(f)
        self.buttons()

    def values(self):
        return dict(name=self.name.text().strip(), category=self.cat.currentText().strip().lower() or "general",
                    priority=self.prio.currentIndex() + 1, description=self.desc.toPlainText().strip(),
                    deadline=self.dl.dateTime().toPython() if self.has_dl.isChecked() else None)


class TaskDialog(BaseDialog):
    def __init__(self, projects, task=None, project_id=None, parent=None):
        super().__init__("Task details" if task else "New task", parent, 500)
        f = QFormLayout()
        self.title = QLineEdit(task["title"] if task else "")
        self.proj = QComboBox(); self.proj.addItem("— no project —", None)
        for p in projects:
            self.proj.addItem(p["name"], p["id"])
        want = (task or {}).get("project_id") or project_id
        if want:
            self.proj.setCurrentIndex(max(0, self.proj.findData(want)))
        self.prio = QComboBox(); self.prio.addItems(["High", "Medium", "Low"]); self.prio.setCurrentIndex((task["priority"] if task else 2) - 1)
        self.status = QComboBox(); self.status.addItems(["todo", "doing", "done"]); self.status.setCurrentText(task["status"] if task else "todo")
        self.has_due = QCheckBox("Due")
        self.due = QDateTimeEdit(QDateTime.currentDateTime().addDays(1)); self.due.setCalendarPopup(True)
        dt = parse_ts(task["due_at"]) if task else None
        if dt:
            self.has_due.setChecked(True); self.due.setDateTime(QDateTime(dt))
        self.due.setEnabled(self.has_due.isChecked()); self.has_due.toggled.connect(self.due.setEnabled)
        self.desc = QPlainTextEdit(task["description"] if task else ""); self.desc.setFixedHeight(90)
        for k, w in (("Title", self.title), ("Project", self.proj), ("Priority", self.prio), ("Status", self.status)):
            f.addRow(k, w)
        f.addRow(self.has_due, self.due)
        f.addRow("Notes", self.desc)
        self.lay.addLayout(f)
        self.buttons()

    def values(self):
        return dict(title=self.title.text().strip(), project_id=self.proj.currentData(), priority=self.prio.currentIndex() + 1,
                    status=self.status.currentText(), due_at=self.due.dateTime().toPython() if self.has_due.isChecked() else None,
                    description=self.desc.toPlainText().strip())


class ReminderDialog(BaseDialog):
    def __init__(self, rem=None, parent=None):
        super().__init__("Edit reminder" if rem else "New reminder", parent, 460)
        f = QFormLayout()
        self.title = QLineEdit(rem["title"] if rem else "")
        self.msg = QLineEdit(rem["message"] if rem else "")
        self.due = QDateTimeEdit(QDateTime.currentDateTime().addSecs(1800)); self.due.setCalendarPopup(True)
        dt = parse_ts(rem["due_at"]) if rem else None
        if dt:
            self.due.setDateTime(QDateTime(dt))
        self.rep = QSpinBox(); self.rep.setRange(0, 10080); self.rep.setSuffix(" min"); self.rep.setSpecialValueText("no repeat")
        self.rep.setValue(rem["repeat_minutes"] if rem else 0)
        for k, w in (("Title", self.title), ("Message", self.msg), ("First at", self.due), ("Repeat every", self.rep)):
            f.addRow(k, w)
        self.lay.addLayout(f)
        self.buttons()

    def values(self):
        return dict(title=self.title.text().strip() or "Reminder", message=self.msg.text().strip(), due=self.due.dateTime().toPython(),
                    repeat_minutes=self.rep.value())


class EventDialog(BaseDialog):
    def __init__(self, parent=None):
        super().__init__("New calendar event", parent, 440)
        f = QFormLayout()
        self.title = QLineEdit()
        self.when = QDateTimeEdit(QDateTime.currentDateTime().addSecs(3600)); self.when.setCalendarPopup(True)
        self.notes = QLineEdit()
        f.addRow("Title", self.title); f.addRow("Starts", self.when); f.addRow("Notes", self.notes)
        self.lay.addLayout(f)
        self.buttons("Add")

    def values(self):
        return self.title.text().strip() or "Event", self.when.dateTime().toPython(), self.notes.text().strip()


class VaultEntryDialog(BaseDialog):
    def __init__(self, categories, rec=None, parent=None):
        super().__init__("Edit entry" if rec else "New vault entry", parent, 500)
        f = QFormLayout()
        self.name = QLineEdit(rec["name"] if rec else "")
        self.cat = QComboBox(); self.cat.addItems(categories)
        if rec:
            self.cat.setCurrentText(rec["category"])
        self.user = QLineEdit(rec.get("username", "") if rec else "")
        self.secret = QLineEdit(rec["secret"] if rec else ""); self.secret.setEchoMode(QLineEdit.EchoMode.Password)
        row = QHBoxLayout(); row.addWidget(self.secret, 1)
        eye = button("", "eye", "ghost", "Show / hide"); gen = button("", "bolt", "ghost", "Generate a strong password")
        eye.clicked.connect(lambda: self.secret.setEchoMode(QLineEdit.EchoMode.Normal if self.secret.echoMode() == QLineEdit.EchoMode.Password else QLineEdit.EchoMode.Password))
        gen.clicked.connect(lambda: (self.secret.setText("".join(secrets.choice(string.ascii_letters + string.digits + "!@#$%^&*-_") for _ in range(24))),
                                     self.secret.setEchoMode(QLineEdit.EchoMode.Normal)))
        row.addWidget(eye); row.addWidget(gen)
        self.notes = QPlainTextEdit(rec.get("notes", "") if rec else ""); self.notes.setFixedHeight(90)
        f.addRow("Name", self.name); f.addRow("Category", self.cat); f.addRow("Username", self.user)
        f.addRow("Secret", row); f.addRow("Notes", self.notes)
        self.lay.addLayout(f)
        self.buttons()

    def values(self):
        return dict(name=self.name.text().strip() or "Untitled", category=self.cat.currentText(), username=self.user.text().strip(),
                    secret=self.secret.text(), notes=self.notes.toPlainText())


class FaceDialog(QDialog):
    """Live camera preview + prompts while FaceAuth runs on a worker thread."""
    frame = Signal(object, str)
    done = Signal(bool, str)

    def __init__(self, ctx, mode="verify", parent=None):
        super().__init__(parent)
        self.ctx, self.mode = ctx, mode
        self.setWindowTitle("Face authentication" if mode == "verify" else "Enroll your face")
        self.setModal(True)
        lay = QVBoxLayout(self); lay.setContentsMargins(20, 18, 20, 16)
        self.view = QLabel(); self.view.setFixedSize(480, 360); self.view.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.view.setStyleSheet(f"background:#050A24; border-radius:18px; border:3px solid {theme.p['cyan']}; color:white;")
        self.view.setText("Starting camera…")
        self.msg = label("", "h2", True); self.msg.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cancel = button("Cancel", variant="ghost")
        cancel.clicked.connect(self._cancel)
        lay.addWidget(self.view); lay.addWidget(self.msg); lay.addWidget(cancel)
        self.ok, self.reason = False, ""
        self.frame.connect(self._on_frame)
        self.done.connect(self._on_done)
        threading.Thread(target=self._run, daemon=True, name="nexus-face").start()

    def _run(self):
        fn = self.ctx.face.verify if self.mode == "verify" else self.ctx.face.enroll
        ok, why = fn(lambda f, t: self.frame.emit(f, t))
        self.done.emit(ok, why)

    def _on_frame(self, frame, text):
        import cv2
        rgb = cv2.cvtColor(cv2.flip(frame, 1), cv2.COLOR_BGR2RGB)  # mirrored selfie view
        h, w, _ = rgb.shape
        img = QImage(rgb.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy()
        self.view.setPixmap(QPixmap.fromImage(img).scaled(self.view.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                                          Qt.TransformationMode.SmoothTransformation))
        self.msg.setText(text)

    def _on_done(self, ok, why):
        self.ok, self.reason = ok, why
        self.msg.setText(("✅ " if ok else "❌ ") + why)
        self.view.setStyleSheet(self.view.styleSheet().replace(theme.p["cyan"], theme.p["ok"] if ok else theme.p["crit"]))
        QTimer.singleShot(700 if ok else 1600, self.accept if ok else self.reject)

    def _cancel(self):
        self.ctx.face.cancel()
        self.reject()

    def closeEvent(self, e):
        self.ctx.face.cancel()
        super().closeEvent(e)


class TextDialog(BaseDialog):
    def __init__(self, title, text, markdown=True, parent=None):
        super().__init__(title, parent, 640)
        v = QTextBrowser(); v.setMinimumHeight(360)
        v.setMarkdown(text) if markdown else v.setPlainText(text)
        self.lay.addWidget(v)
        row = QHBoxLayout(); row.addStretch(1)
        ok = button("Close", variant="primary"); ok.clicked.connect(self.accept); row.addWidget(ok)
        self.lay.addLayout(row)
