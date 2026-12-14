"""Secure vault UI: create / unlock (face or PIN) / manage entries."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QMessageBox, QStackedWidget, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from ...services.vault import CATEGORIES, VaultError, keyring_available
from .. import icons
from ..core import bg
from ..dialogs import FaceDialog, PinDialog, VaultEntryDialog
from ..theme import theme
from ..widgets import Card, button, label


class VaultPage(QWidget):
    navigate = Signal(str, dict)

    def __init__(self, ctx, bridge, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget(); lay.addWidget(self.stack)
        # 0: not set up
        w0 = QWidget(); l0 = QVBoxLayout(w0); l0.setAlignment(Qt.AlignmentFlag.AlignCenter)
        c0 = Card("Create your secure vault", "vault", ("violet", "magenta")); c0.setMaximumWidth(520)
        c0.body.addWidget(label("Passwords, API keys, SSH credentials, tokens and private notes are stored in a separate AES-256-GCM encrypted file. "
                                "The AI model never sees them.", "muted", True))
        b = button("Create vault", "key", "magic"); b.clicked.connect(self.create); c0.body.addWidget(b)
        l0.addWidget(c0); self.stack.addWidget(w0)
        # 1: locked
        w1 = QWidget(); l1 = QVBoxLayout(w1); l1.setAlignment(Qt.AlignmentFlag.AlignCenter)
        c1 = Card("", None, ("primary", "violet")); c1.setMaximumWidth(460)
        self.lock_icon = QLabel(); self.lock_icon.setAlignment(Qt.AlignmentFlag.AlignCenter); c1.body.addWidget(self.lock_icon)
        t = label("Vault locked", "title"); t.setAlignment(Qt.AlignmentFlag.AlignCenter); c1.body.addWidget(t)
        self.face_btn = button("Unlock with face", "face", "magic"); self.face_btn.clicked.connect(self.unlock_face); c1.body.addWidget(self.face_btn)
        self.pin = QLineEdit(); self.pin.setEchoMode(QLineEdit.EchoMode.Password); self.pin.setPlaceholderText("PIN / password"); self.pin.returnPressed.connect(self.unlock_pin)
        c1.body.addWidget(self.pin)
        ub = button("Unlock with PIN / password", "vault", "primary"); ub.clicked.connect(self.unlock_pin); c1.body.addWidget(ub)
        self.msg = label("", None, True); self.msg.setStyleSheet(f"color:{theme.p['crit']};"); c1.body.addWidget(self.msg)
        l1.addWidget(c1); self.stack.addWidget(w1)
        # 2: unlocked
        w2 = QWidget(); l2 = QVBoxLayout(w2)
        head = QHBoxLayout(); self.countdown = label("", "muted")
        for text, ic, fn, var in (("Add entry", "plus", self.add, "primary"), ("Copy secret", "copy", self.copy, None), ("Reveal 10 s", "eye", self.reveal, None),
                                  ("Edit", "edit", self.edit, None), ("Delete", "trash", self.delete, "ghost")):
            bb = button(text, ic, var); bb.clicked.connect(fn); head.addWidget(bb)
        head.addStretch(1); head.addWidget(self.countdown)
        sec = button("Security", "settings", "ghost"); sec.clicked.connect(self.security_menu); head.addWidget(sec)
        lk = button("Lock now", "vault", "danger"); lk.clicked.connect(self.ctx.vault.lock); head.addWidget(lk)
        l2.addLayout(head)
        self.revealed = label("", None, True); self.revealed.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.revealed.setStyleSheet(f"background:{theme.p['navy']}; color:#19D5FF; padding:10px; border-radius:10px; font-family:monospace;"); self.revealed.hide()
        l2.addWidget(self.revealed)
        self.tbl = QTableWidget(0, 4); self.tbl.setHorizontalHeaderLabels(["Name", "Category", "Username", "Updated"])
        self.tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch); self.tbl.verticalHeader().setVisible(False)
        self.tbl.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows); self.tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl.setAlternatingRowColors(True); self.tbl.cellDoubleClicked.connect(lambda *_: self.edit())
        l2.addWidget(self.tbl, 1)
        l2.addWidget(label("Secrets are copied to the clipboard and cleared automatically. NEXUS's AI never receives vault contents.", "muted", True))
        self.stack.addWidget(w2)
        self.t = QTimer(self); self.t.setInterval(1000); self.t.timeout.connect(self._tick); self.t.start()
        bridge.event.connect(lambda t, p: self.refresh() if t == "vault.changed" else None)
        self.refresh()

    def showEvent(self, e):
        self.refresh(); super().showEvent(e)

    def refresh(self):
        v = self.ctx.vault
        self.lock_icon.setPixmap(icons.pixmap("vault", theme.p["primary"], 72))
        if not v.exists():
            self.stack.setCurrentIndex(0)
        elif not v.unlocked:
            self.stack.setCurrentIndex(1)
            ok, _ = self.ctx.face.status()
            self.face_btn.setVisible(bool(v.face_unlock_enabled() and ok and self.ctx.face.enrolled()))
        else:
            self.stack.setCurrentIndex(2); self._fill()

    def authenticate(self):
        v = self.ctx.vault
        if not v.exists():
            return
        if not v.unlocked:
            if self.face_btn.isVisible():
                self.unlock_face()
            else:
                self.pin.setFocus()

    def _tick(self):
        if self.ctx.vault.unlocked and self.isVisible():
            self.countdown.setText(f"Auto-locks in {self.ctx.vault.seconds_until_lock()} s")

    # actions -------------------------------------------------------------
    def create(self):
        d = PinDialog("Create vault PIN / password", create=True, parent=self)
        if d.exec():
            try:
                self.ctx.vault.create(d.pin.text())
            except VaultError as e:
                QMessageBox.warning(self, "Vault", str(e))

    def unlock_pin(self):
        try:
            ok = self.ctx.vault.unlock_pin(self.pin.text())
        except VaultError as e:
            self.msg.setText(str(e)); return
        self.pin.clear()
        self.msg.setText("" if ok else "Wrong PIN / password.")

    def unlock_face(self):
        d = FaceDialog(self.ctx, "verify", self)
        d.exec()
        if d.ok:
            if not self.ctx.vault.unlock_with_device_key():
                self.msg.setText("Face matched but the keyring key is missing — use your PIN.")
        else:
            self.msg.setText("Face check failed: " + d.reason + " — use your PIN instead.")

    def _fill(self):
        self.entries = self.ctx.vault.list()
        self.tbl.setRowCount(len(self.entries))
        for r, e in enumerate(self.entries):
            for c, v in enumerate((e["name"], e["category"], e["username"], e["updated"][:16])):
                self.tbl.setItem(r, c, QTableWidgetItem(v))

    def _sel(self):
        r = self.tbl.currentRow()
        if r < 0:
            QMessageBox.information(self, "Vault", "Select an entry first."); return None
        return self.entries[r]

    def add(self):
        d = VaultEntryDialog(CATEGORIES, parent=self)
        if d.exec():
            v = d.values(); self.ctx.vault.add(v["name"], v["category"], v["secret"], v["username"], v["notes"])

    def edit(self):
        e = self._sel()
        if e:
            rec = self.ctx.vault.reveal(e["id"]); d = VaultEntryDialog(CATEGORIES, rec, self)
            if d.exec():
                self.ctx.vault.update(e["id"], **d.values()); self._fill()

    def delete(self):
        e = self._sel()
        if e and QMessageBox.question(self, "Delete", f"Delete “{e['name']}” permanently?") == QMessageBox.StandardButton.Yes:
            self.ctx.vault.delete(e["id"])

    def copy(self):
        e = self._sel()
        if not e:
            return
        secret = self.ctx.vault.reveal(e["id"])["secret"]
        self.ctx.ignore_clipboard_text = secret
        cb = QGuiApplication.clipboard(); cb.setText(secret)
        secs = int(self.ctx.cfg.get("vault.clipboard_clear_seconds", 20))
        QTimer.singleShot(secs * 1000, lambda s=secret: cb.clear() if cb.text() == s else None)
        self.countdown.setText(f"Copied — clipboard clears in {secs}s")

    def reveal(self):
        e = self._sel()
        if e:
            self.revealed.setText(self.ctx.vault.reveal(e["id"])["secret"]); self.revealed.show()
            QTimer.singleShot(10000, lambda: (self.revealed.clear(), self.revealed.hide()))

    def security_menu(self):
        m = QMenu(self)
        m.addAction("Change PIN / password…", self.change_pin)
        if self.ctx.vault.face_unlock_enabled():
            m.addAction("Disable face unlock", self.disable_face)
        else:
            m.addAction("Enroll face & enable face unlock…", self.enable_face)
        m.exec(self.cursor().pos())

    def change_pin(self):
        d = PinDialog("Change PIN / password", parent=self, change=True)
        if d.exec():
            try:
                self.ctx.vault.change_pin(d.old.text(), d.pin.text())
                QMessageBox.information(self, "Vault", "PIN changed.")
            except VaultError as e:
                QMessageBox.warning(self, "Vault", str(e))

    def enable_face(self):
        ok, why = self.ctx.face.status()
        if not ok:
            QMessageBox.warning(self, "Face unlock unavailable", why); return
        if not keyring_available():
            QMessageBox.warning(self, "Face unlock unavailable", "A system keyring (GNOME Keyring / KWallet) is required to protect the face template and vault key. PIN unlock remains available.")
            return
        d = FaceDialog(self.ctx, "enroll", self); d.exec()
        if d.ok:
            try:
                self.ctx.vault.enable_face_unlock()
                self.ctx.cfg.set("vault.face_unlock", True)
                QMessageBox.information(self, "Face unlock", "Face unlock enabled. Your PIN still works as a fallback.")
            except VaultError as e:
                QMessageBox.warning(self, "Face unlock", str(e))
        else:
            QMessageBox.warning(self, "Face enrollment", d.reason)

    def disable_face(self):
        self.ctx.vault.disable_face_unlock(); self.ctx.face.delete_template(); self.ctx.cfg.set("vault.face_unlock", False)
