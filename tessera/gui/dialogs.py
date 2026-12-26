"""Settings, key-combo and Claude Code dialogs."""

from __future__ import annotations

import json
import os
import shutil
import time

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QGuiApplication, QIcon, QPixmap
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                             QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                             QPlainTextEdit, QPushButton, QSlider, QSpinBox, QTabWidget, QVBoxLayout, QWidget)

import subprocess

from .. import lockscreen as LS
from .. import paths, study
from .. import secret as SEC
from ..uinput import char_to_key
from .action_editor import ActionEditor
from .common import hint


class SettingsDialog(QDialog):
    def __init__(self, settings: dict, parent=None, engine=None):
        super().__init__(parent)
        self.setWindowTitle("Tessera settings")
        self.s = dict(settings)
        self.engine = engine
        self.sequence_changed = False
        outer = QVBoxLayout(self)
        tabs = QTabWidget()
        self.tabs = tabs
        outer.addWidget(tabs)
        general = QWidget()
        lay = QVBoxLayout(general)
        tabs.addTab(general, "General")

        g1 = QGroupBox("Keypad")
        f1 = QFormLayout(g1)
        self.bright = QSlider(Qt.Orientation.Horizontal)
        self.bright.setRange(5, 100)
        self.bright.setValue(int(self.s["brightness"]))
        self.bright_lab = QLabel(f"{self.bright.value()} %")
        self.bright.valueChanged.connect(lambda v: self.bright_lab.setText(f"{v} %"))
        f1.addRow("Brightness", _row(self.bright, self.bright_lab))
        self.idle = QSpinBox()
        self.idle.setRange(0, 240)
        self.idle.setSuffix(" min")
        self.idle.setSpecialValueText("Never")
        self.idle.setValue(int(self.s["idle_dim_minutes"]))
        f1.addRow("Dim after no use for", self.idle)
        self.idle_b = QSpinBox()
        self.idle_b.setRange(1, 100)
        self.idle_b.setSuffix(" %")
        self.idle_b.setValue(int(self.s["idle_brightness"]))
        f1.addRow("Dimmed brightness", self.idle_b)
        self.flash = QCheckBox("Flash a key when it is pressed")
        self.flash.setChecked(bool(self.s["press_flash"]))
        f1.addRow(self.flash)
        self.clear = QCheckBox("Blank the keys when Tessera quits")
        self.clear.setChecked(bool(self.s["clear_on_exit"]))
        f1.addRow(self.clear)
        lay.addWidget(g1)

        g2 = QGroupBox("Timing")
        f2 = QFormLayout(g2)
        self.hold = _ms(self.s["hold_ms"], 150, 2000)
        f2.addRow("Hold counts after", self.hold)
        self.double = _ms(self.s["double_ms"], 120, 800)
        f2.addRow("Double-press window", self.double)
        self.repeat = _ms(self.s["repeat_ms"], 40, 1000)
        f2.addRow("Repeat every", self.repeat)
        lay.addWidget(g2)

        g3 = QGroupBox("Behaviour")
        f3 = QVBoxLayout(g3)
        self.follow = QCheckBox("Switch profiles automatically with the active window")
        self.follow.setChecked(bool(self.s["follow_active_window"]))
        f3.addWidget(self.follow)
        self.n_conn = QCheckBox("Notify when the keypad connects")
        self.n_conn.setChecked(bool(self.s["notify_connect"]))
        f3.addWidget(self.n_conn)
        self.n_err = QCheckBox("Notify when an action fails")
        self.n_err.setChecked(bool(self.s["notify_errors"]))
        f3.addWidget(self.n_err)
        self.autostart = QCheckBox("Start Tessera when I log in (in the background)")
        self.autostart.setChecked(paths.autostart_enabled())
        f3.addWidget(self.autostart)
        lay.addWidget(g3)
        lay.addStretch(1)

        lockpage = QWidget()
        ll = QVBoxLayout(lockpage)
        ll.addWidget(self._lock_box())
        ll.addWidget(self._password_box())
        ll.addStretch(1)
        tabs.addTab(lockpage, "Lock screen && password")

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        outer.addWidget(bb)

    # ---- Lock screen ------------------------------------------------------------
    def _lock_box(self) -> QGroupBox:
        g = QGroupBox("Keypad while the screen is locked")
        f = QFormLayout(g)
        top = QHBoxLayout()
        left = QFormLayout()
        self.lock_view = QComboBox()
        self.lock_view.addItem("Show a picture across the keys", "wallpaper")
        self.lock_view.addItem("Keys off", "black")
        self.lock_view.setCurrentIndex(max(0, self.lock_view.findData(self.s.get("lock_view", "wallpaper"))))
        left.addRow("Show", self.lock_view)
        self.wall_path = self.s.get("lock_wallpaper", "") or ""
        self.wall_lab = QLabel()
        self.wall_lab.setWordWrap(True)
        pick = QPushButton(QIcon.fromTheme("document-open"), "Choose picture…")
        pick.clicked.connect(self._pick_wallpaper)
        builtin = QPushButton("Built-in")
        builtin.clicked.connect(lambda: self._set_wallpaper(""))
        left.addRow("Picture", self.wall_lab)
        self.picture_choices = _row(pick, builtin)
        left.addRow("", self.picture_choices)
        self.lock_b = QSpinBox()
        self.lock_b.setRange(5, 100)
        self.lock_b.setSuffix(" %")
        self.lock_b.setValue(int(self.s.get("lock_brightness", 40)))
        left.addRow("Brightness", self.lock_b)
        self.lock_animation = QComboBox()
        self.lock_animation.addItem("Classic", "classic")
        self.lock_animation.addItem("Event Horizon", "horizon")
        self.lock_animation.addItem("Midnight Study", "study")
        style = self.s.get("lock_animation", "classic")
        self.lock_animation.setCurrentIndex(max(0, self.lock_animation.findData(style)))
        self.preview_button = QPushButton("Preview…")
        self.preview_button.clicked.connect(self._preview_animation)
        left.addRow("Animation", _row(self.lock_animation, self.preview_button))
        top.addLayout(left, 1)
        self.wall_preview = QLabel()
        self.wall_preview.setFixedSize(180, 180)
        top.addWidget(self.wall_preview)
        f.addRow(top)

        self.unlock_mode = QComboBox()
        self.unlock_mode.addItem("Secret key sequence (no password needed)", "sequence")
        self.unlock_mode.addItem("An Unlock key that types my saved password", "key")
        self.unlock_mode.addItem("Nothing (keypad can't unlock)", "off")
        self.unlock_mode.setCurrentIndex(max(0, self.unlock_mode.findData(self.s.get("unlock_mode", "sequence"))))
        f.addRow("Unlock with", self.unlock_mode)
        self.seq_status = QLabel()
        self.seq_rec = QPushButton(QIcon.fromTheme("media-record"), "Record sequence…")
        self.seq_rec.clicked.connect(self._record_sequence)
        self.seq_del = QPushButton(QIcon.fromTheme("edit-delete"), "Remove")
        self.seq_del.clicked.connect(self._remove_sequence)
        self.seq_row = _row(self.seq_status, self.seq_rec, self.seq_del)
        f.addRow("Sequence", self.seq_row)
        self.unlock_slot = QSpinBox()
        self.unlock_slot.setRange(1, 9)
        self.unlock_slot.setValue(int(self.s.get("unlock_slot", 4)) + 1)
        f.addRow("Unlock key position", self.unlock_slot)
        self.slot_label = f.labelForField(self.unlock_slot)
        self.seq_label = f.labelForField(self.seq_row)
        f.addRow(hint("The sequence asks the session manager to unlock, the same way “loginctl unlock-session” "
                      "does. If that doesn't work and a password is saved below, it types the password instead. "
                      "A wrong sequence flashes red; after 5 wrong tries the keypad ignores presses for 30 s "
                      "(then 60 s, 120 s…). Anyone who knows the sequence can unlock this computer while the "
                      "keypad is plugged in, so pick one that's hard to guess."))
        self.unlock_mode.currentIndexChanged.connect(self._lock_mode_changed)
        self.lock_view.currentIndexChanged.connect(self._lock_mode_changed)
        self.lock_animation.currentIndexChanged.connect(self._lock_mode_changed)
        self._update_seq_status()
        self._lock_mode_changed()
        return g

    def _lock_mode_changed(self):
        mode = self.unlock_mode.currentData()
        for w in (self.seq_row, self.seq_label):
            w.setVisible(mode == "sequence")
        for w in (self.unlock_slot, self.slot_label):
            w.setVisible(mode == "key")

        enabled = mode == "sequence" and self.lock_view.currentData() == "wallpaper"
        self.lock_animation.setEnabled(enabled)
        self.preview_button.setEnabled(enabled and self.lock_animation.currentData() != "classic")
        self._set_wallpaper(self.wall_path)

    def _preview_animation(self):
        from .horizon_preview import HorizonPreview
        HorizonPreview(self.wall_path, self, self.lock_animation.currentData()).exec()

    def _pick_wallpaper(self):
        start = os.path.dirname(self.wall_path) if self.wall_path else os.path.expanduser("~/Pictures")
        p, _ = QFileDialog.getOpenFileName(self, "Lock screen picture", start,
                                           "Pictures (*.png *.jpg *.jpeg *.webp *.bmp *.gif)")
        if p:
            self._set_wallpaper(p)

    def _set_wallpaper(self, path: str):
        self.wall_path = path
        studying = self.lock_animation.isEnabled() and self.lock_animation.currentData() == "study"
        self.picture_choices.setEnabled(not studying)
        name = os.path.basename(path) if path else "Built-in (aurora)"
        self.wall_lab.setText("Midnight Study (included)" if studying else name)
        self.wall_lab.setToolTip(study.WALLPAPER if studying else path)
        panel = study.wallpaper() if studying else LS.load_wallpaper(path)
        self.wall_preview.setPixmap(QPixmap.fromImage(LS.preview(panel, 180)))

    def _update_seq_status(self):
        seq = self.s.get("unlock_sequence") or {}
        self.seq_status.setText(f"Set ({seq['len']} presses)" if LS.is_set(seq) else "Not set")
        self.seq_del.setEnabled(LS.is_set(seq))

    def _record_sequence(self):
        d = SequenceDialog(self.engine, self)
        if d.exec() and d.result_secret:
            self.s["unlock_sequence"] = d.result_secret
            self.s["unlock_mode"] = "sequence"
            self.sequence_changed = True
            self.unlock_mode.setCurrentIndex(self.unlock_mode.findData("sequence"))
            self._update_seq_status()

    def _remove_sequence(self):
        self.s["unlock_sequence"] = {}
        self.sequence_changed = True
        self._update_seq_status()

    # ---- Password key ---------------------------------------------------------
    def _password_box(self) -> QGroupBox:
        self.password_changed = False
        g = QGroupBox("Password key")
        f = QFormLayout(g)
        self.pw_status = QLabel()
        self.pw_status.setWordWrap(True)
        f.addRow(self.pw_status)
        self.pw1 = QLineEdit()
        self.pw1.setEchoMode(QLineEdit.EchoMode.Password)
        self.pw1.setPlaceholderText("your login password")
        f.addRow("Password", self.pw1)
        self.pw2 = QLineEdit()
        self.pw2.setEchoMode(QLineEdit.EchoMode.Password)
        self.pw2.setPlaceholderText("the same again")
        f.addRow("Again", self.pw2)
        row = QHBoxLayout()
        save = QPushButton(QIcon.fromTheme("document-save"), "Save password")
        save.clicked.connect(self._save_password)
        self.pw_remove = QPushButton(QIcon.fromTheme("edit-delete"), "Forget it")
        self.pw_remove.clicked.connect(self._forget_password)
        row.addWidget(save)
        row.addWidget(self.pw_remove)
        row.addStretch(1)
        f.addRow(row)
        f.addRow(hint("Used by the Password keys (Terminal, VS Code) and as the lock-screen fallback. It is "
                      "typed only on the lock screen, in KDE's “Authentication required” dialog, or at a "
                      "sudo / su prompt in Konsole or VS Code's terminal. Anywhere else it refuses."))
        self._update_pw_status()
        return g

    def _update_pw_status(self):
        store = self.s.get("password_store", "")
        text = {"wallet": "Saved in KDE Wallet.",
                "file": "Saved in a private file (only your account can read it, but it isn't encrypted).",
                }.get(store, "No password saved yet.")
        self.pw_status.setText(text)
        self.pw_remove.setEnabled(bool(store))

    def _save_password(self):
        a, b = self.pw1.text(), self.pw2.text()
        if not a:
            QMessageBox.information(self, "Password key", "Type the password first.")
            return
        if a != b:
            QMessageBox.warning(self, "Password key", "The two passwords don't match.")
            return
        if any(char_to_key(c) is None for c in a):
            QMessageBox.warning(self, "Password key",
                                "Some characters can't be typed by the virtual keyboard (it types US-layout "
                                "characters). It will still work in terminals, but not on the lock screen.")
        if SEC.wallet_available():
            store = "wallet"
        else:
            box = QMessageBox(self)
            box.setWindowTitle("Password key")
            box.setIcon(QMessageBox.Icon.Warning)
            box.setText("KDE Wallet is turned off, so the password can't be stored encrypted.")
            box.setInformativeText(
                "Recommended: turn on KDE Wallet (System Settings ▸ KDE Wallet), then save again.\n\n"
                "Or keep it in a private file that only your account can read. It isn't encrypted, so anyone "
                "who gets your disk (it isn't encrypted either) could read it.")
            open_kw = box.addButton("Open KDE Wallet settings", QMessageBox.ButtonRole.ActionRole)
            use_file = box.addButton("Save in a private file", QMessageBox.ButtonRole.AcceptRole)
            box.addButton(QMessageBox.StandardButton.Cancel)
            box.exec()
            if box.clickedButton() is open_kw:
                subprocess.Popen(["systemsettings", "kcm_kwallet5"], start_new_session=True,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
            if box.clickedButton() is not use_file:
                return
            store = "file"
        try:
            SEC.save(a, store)
        except Exception as e:  # noqa: BLE001  (never echoes the password)
            QMessageBox.warning(self, "Password key", f"Couldn't save it: {e}")
            return
        finally:
            self.pw1.clear()
            self.pw2.clear()
        old = self.s.get("password_store", "")
        if old and old != store:
            SEC.remove(old)
        self.s["password_store"] = store
        self.password_changed = True
        self._update_pw_status()

    def _forget_password(self):
        SEC.remove(self.s.get("password_store", ""))
        self.s["password_store"] = ""
        self.password_changed = True
        self._update_pw_status()

    def values(self) -> dict:
        self.s.update({
            "unlock_mode": self.unlock_mode.currentData(), "unlock_slot": self.unlock_slot.value() - 1,
            "lock_view": self.lock_view.currentData(), "lock_wallpaper": self.wall_path,
            "lock_brightness": self.lock_b.value(), "lock_animation": self.lock_animation.currentData(),
        })
        self.s.update({
            "brightness": self.bright.value(), "idle_dim_minutes": self.idle.value(),
            "idle_brightness": self.idle_b.value(),
            "press_flash": self.flash.isChecked(), "clear_on_exit": self.clear.isChecked(),
            "hold_ms": self.hold.value(), "double_ms": self.double.value(), "repeat_ms": self.repeat.value(),
            "follow_active_window": self.follow.isChecked(), "notify_connect": self.n_conn.isChecked(),
            "notify_errors": self.n_err.isChecked(),
        })
        return self.s


class SequenceDialog(QDialog):
    """Record the lock-screen sequence: on the keypad itself or with the buttons here."""

    def __init__(self, engine=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Unlock sequence")
        self.engine = engine
        self.first: list[int] | None = None
        self.cur: list[int] = []
        self.result_secret: dict | None = None
        lay = QVBoxLayout(self)
        self.step = QLabel()
        self.step.setWordWrap(True)
        lay.addWidget(self.step)
        self.dots = QLabel()
        self.dots.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.dots.setStyleSheet("font-size: 22px; letter-spacing: 4px;")
        lay.addWidget(self.dots)
        self.show_keys = QCheckBox("Show the keys")
        self.show_keys.toggled.connect(self._update)
        lay.addWidget(self.show_keys, alignment=Qt.AlignmentFlag.AlignCenter)
        grid = QGridLayout()
        for i in range(9):
            b = QPushButton(str(i + 1))
            b.setFixedSize(64, 64)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _=False, i=i: self.add(i))
            grid.addWidget(b, i // 3, i % 3)
        box = QWidget()
        box.setLayout(grid)
        lay.addWidget(box, alignment=Qt.AlignmentFlag.AlignCenter)
        live = engine is not None and getattr(engine, "dev", None) is not None
        lay.addWidget(hint(("You can press the keys on the MX Keypad itself (they won't run their actions "
                            "while this window is open) or click the buttons above. " if live else
                            "Click the buttons above (the keypad isn't connected). ") +
                           f"{LS.MIN_LEN}-{LS.MAX_LEN} presses; keys can repeat. "
                           "Key 1 is top-left, 9 is bottom-right."))
        row = QHBoxLayout()
        self.undo_b = QPushButton(QIcon.fromTheme("edit-undo"), "Undo")
        self.undo_b.clicked.connect(self.undo)
        self.next_b = QPushButton(QIcon.fromTheme("go-next"), "Next")
        self.next_b.clicked.connect(self.next)
        restart = QPushButton(QIcon.fromTheme("view-refresh"), "Start over")
        restart.clicked.connect(self.restart)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        for w in (restart, self.undo_b):
            row.addWidget(w)
        row.addStretch(1)
        row.addWidget(cancel)
        row.addWidget(self.next_b)
        lay.addLayout(row)
        if live:
            engine.capture = self.add
        self.finished.connect(self._release)
        self._update()

    def _release(self, *_):
        if self.engine is not None and self.engine.capture == self.add:
            self.engine.capture = None

    def add(self, i: int):
        if len(self.cur) < LS.MAX_LEN:
            self.cur.append(int(i))
            self._update()

    def undo(self):
        if self.cur:
            self.cur.pop()
            self._update()

    def restart(self):
        self.first, self.cur = None, []
        self._update()

    def next(self):
        if self.first is None:
            self.first, self.cur = list(self.cur), []
            self._update()
            return
        if self.cur != self.first:
            QMessageBox.warning(self, "Unlock sequence", "That wasn't the same sequence. Enter it again.")
            self.cur = []
            self._update()
            return
        self.result_secret = LS.make_secret(self.first)
        self.first = self.cur = None
        self.accept()

    def _update(self):
        if self.cur is None:
            return
        n = len(self.cur)
        if self.first is None:
            self.step.setText("<b>Step 1 of 2:</b> press your sequence.")
            self.next_b.setText("Next")
            self.next_b.setEnabled(n >= LS.MIN_LEN)
        else:
            self.step.setText("<b>Step 2 of 2:</b> press it again to confirm.")
            self.next_b.setText("Save")
            self.next_b.setEnabled(n == len(self.first))
        self.undo_b.setEnabled(n > 0)
        if self.show_keys.isChecked():
            self.dots.setText(" ".join(str(i + 1) for i in self.cur) or "–")
        else:
            self.dots.setText("●" * n if n else "–")


def _ms(v, lo, hi) -> QSpinBox:
    s = QSpinBox()
    s.setRange(lo, hi)
    s.setSingleStep(10)
    s.setSuffix(" ms")
    s.setValue(int(v))
    return s


def _row(*ws) -> QWidget:
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    for x in ws:
        h.addWidget(x)
    return w


class ComboDialog(QDialog):
    """Pick 2+ keys pressed together and what they do."""

    def __init__(self, host, combo: dict, labels: list[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Key combo")
        self.resize(520, 520)
        self.combo = {"keys": list(combo.get("keys", [])), "name": combo.get("name", ""),
                      "action": json.loads(json.dumps(combo.get("action", {"type": "none"})))}
        lay = QVBoxLayout(self)
        lay.addWidget(hint("A combo is an extra button: press two or more keys at the same time to run its "
                           "action. The keys still do their own thing when pressed alone."))
        grid = QGridLayout()
        self.boxes = []
        for i in range(9):
            cb = QCheckBox(f"{i + 1}. {labels[i] or '(empty)'}")
            cb.setChecked(i in self.combo["keys"])
            grid.addWidget(cb, i // 3, i % 3)
            self.boxes.append(cb)
        lay.addLayout(grid)
        f = QFormLayout()
        self.name = QLineEdit(self.combo["name"])
        self.name.setPlaceholderText("optional, e.g. Emergency mute")
        f.addRow("Name", self.name)
        lay.addLayout(f)
        self.ed = ActionEditor(host)
        self.ed.load(self.combo["action"])
        lay.addWidget(self.ed)
        lay.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _ok(self):
        keys = [i for i, b in enumerate(self.boxes) if b.isChecked()]
        if len(keys) < 2:
            QMessageBox.information(self, "Key combo", "Pick at least two keys.")
            return
        self.combo["keys"] = keys
        self.combo["name"] = self.name.text().strip()
        self.combo["action"] = self.ed.action
        self.accept()


class CombosDialog(QDialog):
    """The current layout's key combos: press two or more keys together for an extra action."""

    def __init__(self, host, profile: dict, parent=None):
        super().__init__(parent)
        self.host, self.profile = host, profile
        self.changed_any = False
        self.setWindowTitle(f"Key combos · {profile['name']}")
        self.resize(520, 360)
        lay = QVBoxLayout(self)
        lay.addWidget(hint("Press two or more keys at the same time for an extra action. "
                           "Each key still does its own thing when pressed alone."))
        from PyQt6.QtWidgets import QListWidget
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(lambda _: self._edit())
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        for icon, text, fn in (("list-add", "Add…", self._add), ("document-edit", "Edit…", self._edit),
                               ("list-remove", "Remove", self._remove)):
            b = QPushButton(QIcon.fromTheme(icon), text)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        lay.addLayout(row)
        self._fill()

    def _labels(self):
        return [k.get("label") for k in self.profile["pages"][0]["keys"]]

    def _fill(self):
        from .. import actions as A
        self.list.clear()
        for c in self.profile.get("combos", []):
            keys = " + ".join(str(i + 1) for i in c["keys"])
            self.list.addItem(f"Keys {keys}   →   {c.get('name') or A.describe(c['action'])}")
        if not self.profile.get("combos"):
            self.list.addItem("No combos yet. Click Add, e.g. keys 1 + 3 = mute everything.")

    def _add(self):
        d = ComboDialog(self.host, {"keys": [], "action": {"type": "none"}}, self._labels(), self)
        if d.exec():
            self.profile.setdefault("combos", []).append(d.combo)
            self.changed_any = True
            self._fill()

    def _edit(self):
        i = self.list.currentRow()
        combos = self.profile.get("combos", [])
        if 0 <= i < len(combos):
            d = ComboDialog(self.host, combos[i], self._labels(), self)
            if d.exec():
                combos[i] = d.combo
                self.changed_any = True
                self._fill()

    def _remove(self):
        i = self.list.currentRow()
        combos = self.profile.get("combos", [])
        if 0 <= i < len(combos):
            del combos[i]
            self.changed_any = True
            self._fill()


CLAUDE_HOOKS = {
    "UserPromptSubmit": ["set", "claude-status", "--label", "Working", "--bg", "#7a5a1c", "--icon", "chronometer"],
    "Notification": ["set", "claude-status", "--label", "Needs you", "--bg", "#1478c8", "--icon", "dialog-question", "--blink"],
    "Stop": ["set", "claude-status", "--label", "Done", "--bg", "#1f7a4d", "--icon", "dialog-ok-apply"],
    "SessionEnd": ["clear", "claude-status"],
}


def claude_hook_config(tessera_cmd: str) -> dict:
    hooks = {}
    for event, args in CLAUDE_HOOKS.items():
        cmd = " ".join([tessera_cmd, "ctl"] + [f"'{a}'" if (" " in a or "#" in a) else a for a in args])
        hooks[event] = [{"hooks": [{"type": "command", "command": cmd + " >/dev/null 2>&1 || true"}]}]
    return hooks


class ClaudeDialog(QDialog):
    def __init__(self, engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.setWindowTitle("Claude Code status on a key")
        self.resize(680, 560)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("<b>Show what Claude Code is doing on a key</b>"))
        lay.addWidget(hint(
            "Claude Code can run a command when something happens (its “hooks”). These hooks tell Tessera, "
            "and any key with the Key ID <b>claude-status</b> changes: Working… while Claude works, a blinking "
            "Needs you when it waits for your approval, and Done when it finishes. To set up a key, select it and "
            "type claude-status under More options ▸ For scripts ▸ Key ID."))
        self.cmd = paths.launcher_path()
        self.hooks = claude_hook_config(self.cmd)
        self.text = QPlainTextEdit(json.dumps({"hooks": self.hooks}, indent=2))
        self.text.setReadOnly(True)
        lay.addWidget(self.text, 1)
        row = QHBoxLayout()
        copy = QPushButton(QIcon.fromTheme("edit-copy"), "Copy")
        copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.text.toPlainText()))
        row.addWidget(copy)
        add = QPushButton(QIcon.fromTheme("dialog-ok-apply"), "Add to ~/.claude/settings.json")
        add.clicked.connect(self._install)
        row.addWidget(add)
        test = QPushButton("Test the key")
        test.clicked.connect(self._test)
        row.addWidget(test)
        row.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        lay.addLayout(row)
        self.status = hint("A backup of your settings file is made first. Existing hooks are kept.")
        lay.addWidget(self.status)

    def _install(self):
        path = os.path.expanduser("~/.claude/settings.json")
        try:
            data = {}
            if os.path.exists(path):
                with open(path) as f:
                    data = json.load(f)
                shutil.copy2(path, path + time.strftime(".backup-%Y%m%d-%H%M%S"))
            hooks = data.setdefault("hooks", {})
            added = 0
            for event, entries in self.hooks.items():
                cur = hooks.setdefault(event, [])
                cmd = entries[0]["hooks"][0]["command"]
                if any(cmd == h.get("command") for e in cur for h in e.get("hooks", [])):
                    continue
                cur.append(entries[0])
                added += 1
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                json.dump(data, f, indent=2)
            self.status.setText(f"Done: {added} hook(s) added to {path}. Restart running Claude Code sessions.")
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Claude Code", f"Could not update {path}:\n{e}")

    def _test(self):
        from PyQt6.QtCore import QTimer
        self.engine.api_set_key("claude-status", {"label": "Needs you", "bg": "#1478c8",
                                                  "icon": "dialog-question", "blink": True})
        self.status.setText("Any claude-status key on the keypad's current page is blinking now. It clears in 8 seconds.")
        QTimer.singleShot(8000, lambda: self.engine.api_clear_key("claude-status"))
