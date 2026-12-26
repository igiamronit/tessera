"""Edit one action (what a key does)."""

from __future__ import annotations

import os

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtGui import QIcon, QKeySequence
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QCompleter, QDialog, QDialogButtonBox, QFileDialog,
                             QFormLayout, QHBoxLayout, QKeySequenceEdit, QLabel, QLineEdit, QListWidget,
                             QListWidgetItem, QMenu, QPlainTextEdit, QPushButton, QSpinBox,
                             QSizePolicy, QToolButton, QVBoxLayout, QWidget)

import json

from .. import actions as A
from .. import system
from .. import vscode as V
from ..uinput import parse_combo
from .common import hint, icon_for

COMMON_SHORTCUTS = [
    ("Copy", "Ctrl+C"), ("Paste", "Ctrl+V"), ("Cut", "Ctrl+X"), ("Undo", "Ctrl+Z"), ("Redo", "Ctrl+Shift+Z"),
    ("Save", "Ctrl+S"), ("Select all", "Ctrl+A"), ("Find", "Ctrl+F"), ("New tab", "Ctrl+T"),
    ("Close tab", "Ctrl+W"), ("Reopen closed tab", "Ctrl+Shift+T"), ("Next tab", "Ctrl+Tab"),
    ("Previous tab", "Ctrl+Shift+Tab"), ("Refresh", "F5"), ("Full screen", "F11"),
    ("Paste in terminal", "Ctrl+Shift+V"), ("Zoom in", "Ctrl++"), ("Zoom out", "Ctrl+-"),
    ("Switch window", "Alt+Tab"), ("Close window", "Alt+F4"), ("Application menu", "Meta"),
    ("Enter", "Enter"), ("Escape", "Esc"), ("Tab", "Tab"), ("Space", "Space"),
    ("Arrow up", "Up"), ("Arrow down", "Down"), ("Page up", "PgUp"), ("Page down", "PgDown"),
    ("Play / pause (media key)", "Media Play"), ("Next track (media key)", "Media Next"),
    ("Volume up (media key)", "Volume Up"), ("Volume down (media key)", "Volume Down"),
    ("Mute (media key)", "Volume Mute"), ("Microphone mute key", "Microphone Mute"), ("Print Screen", "Print"),
]

# What the "What it does" list shows, grouped (None = separator).
TYPE_MENU = [
    ("none", "Nothing"),
    None,
    ("app", "Open an app"),
    ("shortcut", "Press a keyboard shortcut"),
    ("text", "Type text"),
    ("open", "Open a website, file or folder"),
    ("media", "Music and volume"),
    ("system", "Lock, sleep, screenshot…"),
    ("kde", "Any KDE action"),
    None,
    ("vscode", "VS Code command"),
    ("password", "Type my password (only at password prompts)"),
    None,
    ("page", "Go to another page"),
    ("profile", "Switch keypad layout"),
    ("brightness", "Keypad brightness"),
    ("timer", "Timer"),
    ("folder", "Open this key's folder"),
    None,
    ("command", "Run a command"),
    ("multi", "Several actions in a row"),
    ("delay", "Wait"),
]

_APPS: list[dict] | None = None


def compact_combo(c: QComboBox, chars: int = 12) -> QComboBox:
    """Don't let long item texts make the editor wider than the window."""
    c.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    c.setMinimumContentsLength(chars)
    return c


class FitStack(QWidget):
    """Shows one page at a time and is exactly as tall as that page. (QStackedWidget
    sizes word-wrapped pages by its tallest page, which left big gaps.)"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._pages: list[QWidget] = []
        self._cur: QWidget | None = None

    def addWidget(self, w: QWidget) -> int:
        self._pages.append(w)
        self._lay.addWidget(w)
        if self._cur is None:
            self._cur = w
        else:
            w.hide()
        return len(self._pages) - 1

    def setCurrentWidget(self, w: QWidget) -> None:
        if w is self._cur:
            return
        if self._cur is not None:
            self._cur.hide()
        self._cur = w
        w.show()

    def currentWidget(self):
        return self._cur


def apps() -> list[dict]:
    global _APPS
    if _APPS is None:
        _APPS = A.list_apps()
    return _APPS


class KdeActionDialog(QDialog):
    """Search every KDE global action (the same list as System Settings › Shortcuts)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Choose a KDE action")
        self.resize(620, 560)
        self.choice = None
        lay = QVBoxLayout(self)
        lay.addWidget(hint("Every action you could give a global shortcut in System Settings › Shortcuts. "
                           "The key runs it directly, no shortcut needed."))
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search, e.g. overview, tile, desktop 2, screenshot, night…")
        self.search.setClearButtonEnabled(True)
        lay.addWidget(self.search)
        self.list = QListWidget()
        lay.addWidget(self.list)
        self.rows = system.list_global_actions()
        self.search.textChanged.connect(self._fill)
        self.list.itemDoubleClicked.connect(self._pick)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(lambda: self._pick(self.list.currentItem()))
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._fill()

    def _fill(self) -> None:
        q = self.search.text().lower().split()
        self.list.clear()
        for comp, comp_name, sc, sc_name in self.rows:
            text = f"{sc_name}    —    {comp_name}"
            if all(w in text.lower() or w in sc.lower() for w in q):
                it = QListWidgetItem(text)
                it.setData(Qt.ItemDataRole.UserRole, (comp, sc, sc_name))
                self.list.addItem(it)
        if not self.rows:
            self.list.addItem("Could not read KDE's action list (is Plasma running?)")

    def _pick(self, item) -> None:
        if item and item.data(Qt.ItemDataRole.UserRole):
            self.choice = item.data(Qt.ItemDataRole.UserRole)
            self.accept()


class ShortcutField(QWidget):
    changed = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.text = QLineEdit()
        self.text.setPlaceholderText("e.g. Ctrl+Shift+P")
        lay.addWidget(self.text)
        top = QHBoxLayout()
        self.rec = QPushButton(QIcon.fromTheme("media-record"), "Record")
        self.rec.setToolTip("Click, then press the keys")
        self.rec.setCheckable(True)
        top.addWidget(self.rec)
        common = QToolButton()
        common.setText("Common shortcuts")
        common.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        m = QMenu(common)
        for label, keys in COMMON_SHORTCUTS:
            m.addAction(f"{label}    {keys}", lambda k=keys: self.set_value(k, emit=True))
        common.setMenu(m)
        top.addWidget(common)
        top.addStretch(1)
        lay.addLayout(top)
        self.recorder = QKeySequenceEdit()
        self.recorder.setMaximumSequenceLength(1)
        self.recorder.hide()
        lay.addWidget(self.recorder)
        self.status = hint("")
        lay.addWidget(self.status)
        self.text.textChanged.connect(self._text_changed)
        self.rec.toggled.connect(self._toggle_rec)
        self.recorder.editingFinished.connect(self._recorded)

    def _toggle_rec(self, on: bool) -> None:
        self.recorder.setVisible(on)
        if on:
            self.recorder.clear()
            self.recorder.setFocus()
            self.status.setText("Press the shortcut now…")

    def _recorded(self) -> None:
        seq = self.recorder.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
        self.rec.setChecked(False)
        if seq:
            self.set_value(seq, emit=True)

    def _text_changed(self, t: str) -> None:
        try:
            if t.strip():
                parse_combo(t)
            self.status.setText("" if t.strip() else "Type a shortcut, record it, or pick a common one.")
            self.status.setStyleSheet("color: palette(placeholder-text);")
        except ValueError as e:
            self.status.setText(str(e).capitalize() + ". Use names like Ctrl, Shift, Alt, Meta, F1, Enter, Esc, Up.")
            self.status.setStyleSheet("color: #d9534f;")
        self.changed.emit(t.strip())

    def set_value(self, v: str, emit: bool = False) -> None:
        self.text.blockSignals(True)
        self.text.setText(v)
        self.text.blockSignals(False)
        self._text_changed(v) if emit else None

    def value(self) -> str:
        return self.text.text().strip()


class AppField(QWidget):
    changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.combo = QComboBox()
        self.combo.setEditable(True)
        self.combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.combo.setIconSize(QSize(20, 20))
        self.combo.setMaxVisibleItems(18)
        compact_combo(self.combo)
        self.combo.addItem("", "")
        for a in apps():
            self.combo.addItem(icon_for(a["icon"]), a["name"], a["id"])
        comp = QCompleter([a["name"] for a in apps()], self)
        comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        comp.setFilterMode(Qt.MatchFlag.MatchContains)
        self.combo.setCompleter(comp)
        self.combo.lineEdit().setPlaceholderText("Start typing an app name, or a command")
        lay.addWidget(self.combo, 1)
        self.combo.currentIndexChanged.connect(lambda _: self.changed.emit())
        self.combo.lineEdit().editingFinished.connect(self.changed.emit)

    def set_value(self, app_id: str, name: str = "") -> None:
        self.combo.blockSignals(True)
        i = self.combo.findData(app_id)
        if i >= 0:
            self.combo.setCurrentIndex(i)
        else:
            self.combo.setCurrentIndex(0)
            self.combo.setEditText(app_id)
        self.combo.blockSignals(False)

    def value(self) -> tuple[str, str, str]:
        """(app id or command, display name, icon)"""
        text = self.combo.currentText().strip()
        i = self.combo.currentIndex()
        if i > 0 and self.combo.itemText(i) == text:
            a = apps()[i - 1]
            return a["id"], a["name"], a["icon"]
        for a in apps():
            if a["name"].lower() == text.lower():
                return a["id"], a["name"], a["icon"]
        return text, text, ""


class ActionEditor(QWidget):
    """Edits an action dict in place and emits `changed`."""
    changed = pyqtSignal()
    suggest = pyqtSignal(dict)   # {"label":..,"icon":..} for blank keys

    def __init__(self, host, allow_delay: bool = False, parent=None):
        super().__init__(parent)
        self.host = host       # provides profiles() and test_action(action)
        self.action: dict = {"type": "none"}
        self._by_type: dict[str, dict] = {}    # earlier settings per type, restored when switching back
        self._loading = False
        # only as tall as its contents: its inner stretch must not make it soak up spare space
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        self.type = compact_combo(QComboBox())
        self.type.setMaxVisibleItems(30)
        types = []
        for entry in TYPE_MENU:
            if entry is None:
                self.type.insertSeparator(self.type.count())
                continue
            t, label = entry
            if t == "delay" and not allow_delay:
                continue
            self.type.addItem(label, t)
            types.append(t)
        top.addWidget(self.type, 1)
        self.test = QPushButton(QIcon.fromTheme("media-playback-start"), "Try it")
        self.test.setToolTip("Run this action now")
        self.test.clicked.connect(lambda: self.host.test_action(self.action))
        top.addWidget(self.test)
        lay.addLayout(top)
        self.stack = FitStack()
        lay.addWidget(self.stack)
        self.pages: dict[str, QWidget] = {}
        for t in types:
            w = QWidget()
            form = QFormLayout(w)
            form.setContentsMargins(0, 4, 0, 0)
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            getattr(self, f"_build_{t}")(form)
            self.pages[t] = w
            self.stack.addWidget(w)
        self.type.currentIndexChanged.connect(self._type_changed)

    # ---- builders ---------------------------------------------------------
    def _build_none(self, f):
        pass

    def _build_shortcut(self, f):
        self.sc = ShortcutField()
        self.sc.changed.connect(lambda v: self._set("keys", v))
        f.addRow(self.sc)
        f.addRow(hint("Sent to whichever window is focused, as if typed on a keyboard."))

    def _build_text(self, f):
        self.txt = QPlainTextEdit()
        self.txt.setPlaceholderText("Text to type. Can be several lines, e.g. a prompt for Claude Code.")
        self.txt.setMaximumHeight(110)
        self.txt.textChanged.connect(self._text_changed)
        f.addRow(self.txt)
        self.txt_enter = QCheckBox("Press Enter at the end")
        self.txt_enter.toggled.connect(lambda _: self._text_changed())
        f.addRow(self.txt_enter)
        self.txt_method = compact_combo(QComboBox())
        self.txt_method.addItem("Type it key by key", "type")
        self.txt_method.addItem("Paste it (any language and emoji)", "paste")
        self.txt_method.currentIndexChanged.connect(lambda _: self._set("method", self.txt_method.currentData()))
        f.addRow("How", self.txt_method)
        self.txt_paste = compact_combo(QComboBox())
        self.txt_paste.addItem("Ctrl+V (most apps)", "Ctrl+V")
        self.txt_paste.addItem("Ctrl+Shift+V (terminals)", "Ctrl+Shift+V")
        self.txt_paste.currentIndexChanged.connect(lambda _: self._set("paste_keys", self.txt_paste.currentData()))
        f.addRow("Paste with", self.txt_paste)
        f.addRow(hint("Typing assumes an English (US) keyboard layout. Text with other characters is pasted."))

    def _text_changed(self):
        if self._loading:
            return
        t = self.txt.toPlainText()
        t = t.rstrip("\n")
        if self.txt_enter.isChecked():
            t += "\n"
        self._set("text", t)

    def _build_command(self, f):
        self.cmd = QLineEdit()
        self.cmd.setPlaceholderText("e.g. notify-send hi   or   git pull && npm test")
        self.cmd.textChanged.connect(lambda v: self._set("command", v))
        f.addRow("Command", self.cmd)
        self.cmd_cwd = QLineEdit()
        self.cmd_cwd.setPlaceholderText("~ (home folder)")
        self.cmd_cwd.textChanged.connect(lambda v: self._set("cwd", v))
        browse = QToolButton()
        browse.setIcon(QIcon.fromTheme("document-open-folder"))
        browse.clicked.connect(self._pick_cwd)
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(self.cmd_cwd)
        h.addWidget(browse)
        f.addRow("Run in", w)
        self.cmd_term = QCheckBox("Open in a terminal window (Konsole)")
        self.cmd_term.toggled.connect(lambda v: self._set("terminal", v))
        f.addRow(self.cmd_term)
        self.cmd_keep = QCheckBox("Keep the terminal open when it finishes")
        self.cmd_keep.toggled.connect(lambda v: self._set("keep_open", v))
        f.addRow(self.cmd_keep)
        self.cmd_out = QCheckBox("Show the output as a notification")
        self.cmd_out.toggled.connect(lambda v: self._set("show_output", v))
        f.addRow(self.cmd_out)

    def _pick_cwd(self):
        d = QFileDialog.getExistingDirectory(self, "Run in folder", os.path.expanduser("~"))
        if d:
            self.cmd_cwd.setText(d)

    def _build_app(self, f):
        self.app = AppField()
        self.app.changed.connect(self._app_changed)
        f.addRow("App", self.app)

    def _app_changed(self):
        if self._loading:
            return
        app_id, name, icon = self.app.value()
        self.action["app"] = app_id
        self.action["name"] = name
        self.changed.emit()
        if name:
            self.suggest.emit({"label": name, "icon": icon})

    def _build_open(self, f):
        self.open = QLineEdit()
        self.open.setPlaceholderText("https://…, ~/Documents/notes.md, ~/Projects")
        self.open.textChanged.connect(lambda v: self._set("target", v))
        f.addRow("Open", self.open)
        b1 = QPushButton(QIcon.fromTheme("document-open"), "File…")
        b1.clicked.connect(lambda: self._pick_open(False))
        b2 = QPushButton(QIcon.fromTheme("folder-open"), "Folder…")
        b2.clicked.connect(lambda: self._pick_open(True))
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(b1)
        h.addWidget(b2)
        h.addStretch(1)
        f.addRow("", w)

    def _pick_open(self, folder):
        if folder:
            p = QFileDialog.getExistingDirectory(self, "Choose a folder", os.path.expanduser("~"))
        else:
            p, _ = QFileDialog.getOpenFileName(self, "Choose a file", os.path.expanduser("~"))
        if p:
            self.open.setText(p.replace(os.path.expanduser("~"), "~", 1))

    def _build_media(self, f):
        self.media = compact_combo(QComboBox())
        for op, (label, *_rest) in system.MEDIA_ACTIONS.items():
            self.media.addItem(label, op)
        self.media.currentIndexChanged.connect(self._media_changed)
        f.addRow("Do", self.media)
        self.media_url = QLineEdit()
        self.media_url.setPlaceholderText("https://music.youtube.com")
        self.media_url.textChanged.connect(lambda v: self._set("url", v))
        f.addRow("Site to open", self.media_url)
        self.media_form = f
        f.addRow(hint("Volume keys show Plasma's usual on-screen volume popup. Play/pause works on "
                      "whatever is playing, including YouTube Music in the browser."))

    def _media_changed(self):
        op = self.media.currentData()
        self.media_form.setRowVisible(self.media_url, op == "play_or_open")
        self._set("op", op)

    def _build_vscode(self, f):
        self.vsc = compact_combo(QComboBox())
        self.vsc.setEditable(True)
        self.vsc.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        for cid, label in A.VSCODE_COMMANDS.items():
            self.vsc.addItem(f"{label}  —  {cid}", cid)
        self.vsc.lineEdit().setPlaceholderText("Pick one, or type any command ID (e.g. workbench.view.scm)")
        self.vsc.currentIndexChanged.connect(self._vsc_picked)
        self.vsc.lineEdit().editingFinished.connect(self._vsc_typed)
        f.addRow("Command", self.vsc)
        self.vsc_args = QLineEdit()
        self.vsc_args.setPlaceholderText('Optional arguments as JSON, e.g. ["tessera"]')
        self.vsc_args.textChanged.connect(self._vsc_args_changed)
        f.addRow("Arguments", self.vsc_args)
        self.vsc_keys = ShortcutField()
        self.vsc_keys.changed.connect(lambda v: self._set("keys", v))
        f.addRow("Fallback keys", self.vsc_keys)
        self.vsc_status = QLabel()
        self.vsc_status.setWordWrap(True)
        b = QPushButton(QIcon.fromTheme("run-build-install"), "Install / update VS Code helper")
        b.clicked.connect(self._vsc_install)
        f.addRow(self.vsc_status)
        f.addRow(b)
        f.addRow(hint("Runs in the VS Code window you used last, through Tessera's small VS Code helper. "
                      "Find command IDs in VS Code: Keyboard Shortcuts ▸ right-click ▸ Copy Command ID. "
                      "Fallback keys are pressed if the helper isn't running."))

    def _vsc_picked(self, i):
        cid = self.vsc.itemData(i)
        if cid and not self._loading:
            self.vsc.setEditText(cid)
            self._set("command", cid)
            self.suggest.emit({"label": A.VSCODE_COMMANDS.get(cid, "").split(" (")[0].rstrip("…"), "icon": ""})

    def _vsc_typed(self):
        text = self.vsc.currentText().strip()
        if "  —  " in text:
            text = text.rsplit("  —  ", 1)[1]
        if text != self.action.get("command"):
            self._set("command", text)

    def _vsc_args_changed(self, v):
        v = v.strip()
        if not v:
            self._set("args", None)
            self.vsc_args.setStyleSheet("")
            return
        try:
            self._set("args", json.loads(v))
            self.vsc_args.setStyleSheet("")
        except ValueError:
            self.vsc_args.setStyleSheet("color: #e5484d;")

    def _vsc_update_status(self):
        v = V.installed_version()
        if V.code_cli() is None:
            msg = "VS Code's `code` command wasn't found."
        elif v is None:
            msg = "The VS Code helper isn't installed yet."
        elif V.BRIDGE.available():
            msg = f"VS Code helper {v} is running."
        else:
            msg = f"VS Code helper {v} is installed. Open VS Code to use it."
        self.vsc_status.setText(msg)

    def _vsc_install(self):
        try:
            msg = V.install_extension()
        except Exception as e:  # noqa: BLE001
            msg = f"Couldn't install: {e}"
        self.vsc_status.setText(msg)

    def _build_system(self, f):
        self.sys = compact_combo(QComboBox())
        for op, (label, *_rest) in system.SYSTEM_ACTIONS.items():
            self.sys.addItem(label, op)
        self.sys.currentIndexChanged.connect(lambda _: self._set("op", self.sys.currentData()))
        f.addRow("Do", self.sys)

    def _build_password(self, f):
        f.addRow(hint("Types your saved password and presses Enter, but only where one is being asked for: "
                      "the lock screen, KDE's password dialog, or a sudo / su prompt in Konsole or VS Code's "
                      "terminal. Anywhere else nothing is typed. Set the password in Settings ▸ Password key."))

    def _build_kde(self, f):
        self.kde_label = QLabel("Nothing chosen")
        self.kde_label.setWordWrap(True)
        b = QPushButton(QIcon.fromTheme("search"), "Choose…")
        b.clicked.connect(self._pick_kde)
        f.addRow(self.kde_label)
        f.addRow(b)

    def _pick_kde(self):
        d = KdeActionDialog(self)
        if d.exec() and d.choice:
            comp, sc, name = d.choice
            self.action.update({"component": comp, "shortcut": sc, "label": name})
            self.kde_label.setText(name)
            self.changed.emit()
            self.suggest.emit({"label": name, "icon": ""})

    def _build_page(self, f):
        self.page_op = compact_combo(QComboBox())
        for op, label in A.PAGE_OPS.items():
            self.page_op.addItem(label, op)
        self.page_op.currentIndexChanged.connect(self._page_changed)
        f.addRow("Go", self.page_op)
        self.page_n = QSpinBox()
        self.page_n.setRange(1, 99)
        self.page_n.valueChanged.connect(lambda v: self._set("page", v - 1))
        f.addRow("Page number", self.page_n)
        self.page_form = f

    def _page_changed(self):
        self.page_form.setRowVisible(self.page_n, self.page_op.currentData() == "goto")
        self._set("op", self.page_op.currentData())

    def _build_folder(self, f):
        f.addRow(hint("Opens this key's folder: another set of 9 keys. Set it up under “Folder” below. "
                      "The first key of a new folder is a Back key."))

    def _build_profile(self, f):
        self.prof = compact_combo(QComboBox())
        self.prof.currentIndexChanged.connect(self._profile_changed)
        f.addRow("Switch to", self.prof)
        f.addRow(hint("The keypad stays on that layout until a key switches back to automatic."))

    def _profile_changed(self):
        if self._loading:
            return
        self.action["profile"] = self.prof.currentData() or ""
        self.action["name"] = self.prof.currentText() if self.prof.currentData() else ""
        self.changed.emit()

    def _build_brightness(self, f):
        self.br_op = compact_combo(QComboBox())
        for op, label in A.BRIGHTNESS_OPS.items():
            self.br_op.addItem(label, op)
        self.br_op.currentIndexChanged.connect(
            lambda _: (f.setRowVisible(self.br_val, self.br_op.currentData() == "set"),
                       self._set("op", self.br_op.currentData())))
        f.addRow("Make it", self.br_op)
        self.br_val = QSpinBox()
        self.br_val.setRange(1, 100)
        self.br_val.setSuffix(" %")
        self.br_val.valueChanged.connect(lambda v: self._set("value", v))
        f.addRow("Level", self.br_val)
        self.br_form = f

    def _build_timer(self, f):
        self.tm = QSpinBox()
        self.tm.setRange(0, 600)
        self.tm.setSuffix(" min")
        self.tm.setSpecialValueText("Stopwatch (counts up)")
        self.tm.valueChanged.connect(lambda v: self._set("minutes", v))
        f.addRow("Length", self.tm)
        f.addRow(hint("Press to start, press again to stop. Set the key's live display to “Timer” to "
                      "see the countdown on the key; it blinks and notifies you when time is up."))

    def _build_multi(self, f):
        self.steps = QListWidget()
        self.steps.setMaximumHeight(130)
        self.steps.itemDoubleClicked.connect(lambda _: self._edit_step())
        f.addRow(self.steps)
        bar = QHBoxLayout()
        for icon, tip, fn in [("list-add", "Add a step", self._add_step), ("document-edit", "Edit step", self._edit_step),
                              ("list-remove", "Remove step", self._remove_step), ("go-up", "Move up", lambda: self._move_step(-1)),
                              ("go-down", "Move down", lambda: self._move_step(1))]:
            b = QToolButton()
            b.setIcon(QIcon.fromTheme(icon))
            b.setToolTip(tip)
            b.clicked.connect(fn)
            bar.addWidget(b)
        bar.addStretch(1)
        w = QWidget()
        w.setLayout(bar)
        f.addRow(w)
        f.addRow(hint("Steps run one after another. Add “Wait” between steps if an app needs a moment."))

    def _build_delay(self, f):
        self.delay = QSpinBox()
        self.delay.setRange(10, 60000)
        self.delay.setSingleStep(50)
        self.delay.setSuffix(" ms")
        self.delay.valueChanged.connect(lambda v: self._set("ms", v))
        f.addRow("Wait", self.delay)

    # ---- multi helpers ------------------------------------------------------
    def _refresh_steps(self):
        self.steps.clear()
        for s in self.action.get("steps", []):
            self.steps.addItem(A.describe(s))

    def _step_dialog(self, step: dict) -> dict | None:
        d = QDialog(self)
        d.setWindowTitle("Step")
        d.resize(520, 360)
        lay = QVBoxLayout(d)
        ed = ActionEditor(self.host, allow_delay=True)
        ed.load(dict(step))
        lay.addWidget(ed)
        lay.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        lay.addWidget(bb)
        return ed.action if d.exec() else None

    def _add_step(self):
        s = self._step_dialog({"type": "shortcut", "keys": ""})
        if s:
            self.action.setdefault("steps", []).append(s)
            self._refresh_steps()
            self.changed.emit()

    def _edit_step(self):
        i = self.steps.currentRow()
        if i < 0:
            return
        s = self._step_dialog(self.action["steps"][i])
        if s:
            self.action["steps"][i] = s
            self._refresh_steps()
            self.changed.emit()

    def _remove_step(self):
        i = self.steps.currentRow()
        if i >= 0:
            del self.action["steps"][i]
            self._refresh_steps()
            self.changed.emit()

    def _move_step(self, d):
        i = self.steps.currentRow()
        st = self.action.get("steps", [])
        j = i + d
        if 0 <= i < len(st) and 0 <= j < len(st):
            st[i], st[j] = st[j], st[i]
            self._refresh_steps()
            self.steps.setCurrentRow(j)
            self.changed.emit()

    # ---- state ------------------------------------------------------------
    def _set(self, field, value):
        if self._loading:
            return
        self.action[field] = value
        self.changed.emit()

    def _type_changed(self):
        if self._loading:
            return
        t = self.type.currentData()
        old = self.action.get("type", "none")
        if old != "none":
            self._by_type[old] = json.loads(json.dumps(self.action))
        defaults = {"none": {}, "shortcut": {"keys": ""}, "text": {"text": "", "method": "type", "paste_keys": "Ctrl+V"},
                    "command": {"command": "", "terminal": False, "keep_open": True, "show_output": False},
                    "app": {"app": "", "name": ""}, "open": {"target": ""}, "media": {"op": "play_pause"},
                    "system": {"op": "lock"}, "vscode": {"command": "", "keys": ""}, "kde": {"component": "", "shortcut": "", "label": ""},
                    "page": {"op": "next", "page": 0}, "folder": {}, "profile": {"profile": "", "name": ""},
                    "brightness": {"op": "up", "value": 60}, "timer": {"minutes": 25}, "multi": {"steps": []},
                    "delay": {"ms": 200}}
        self.action.clear()
        self.action.update(self._by_type.get(t) or {"type": t, **defaults.get(t, {})})
        self._load_fields()
        self.changed.emit()

    def load(self, action: dict) -> None:
        """Edit `action` in place."""
        if action is not self.action:
            self._by_type = {}
        self.action = action
        self._loading = True
        i = self.type.findData(action.get("type", "none"))
        self.type.setCurrentIndex(max(0, i))
        self._loading = False
        self._load_fields()

    def _load_fields(self):
        self._loading = True
        a = self.action
        t = a.get("type", "none")
        cur = self.pages.get(t, self.pages["none"])
        self.stack.setCurrentWidget(cur)
        for w in self.pages.values():
            w.setVisible(w is cur)
        self.stack.updateGeometry()
        self.test.setEnabled(t not in ("none", "delay", "folder"))
        if t == "shortcut":
            self.sc.set_value(a.get("keys", ""))
        elif t == "text":
            text = a.get("text", "")
            self.txt_enter.setChecked(text.endswith("\n"))
            self.txt.setPlainText(text.rstrip("\n") if text.endswith("\n") else text)
            self.txt_method.setCurrentIndex(max(0, self.txt_method.findData(a.get("method", "type"))))
            self.txt_paste.setCurrentIndex(max(0, self.txt_paste.findData(a.get("paste_keys", "Ctrl+V"))))
        elif t == "command":
            self.cmd.setText(a.get("command", ""))
            self.cmd_cwd.setText(a.get("cwd", ""))
            self.cmd_term.setChecked(bool(a.get("terminal")))
            self.cmd_keep.setChecked(bool(a.get("keep_open", True)))
            self.cmd_out.setChecked(bool(a.get("show_output")))
        elif t == "app":
            self.app.set_value(a.get("app", ""), a.get("name", ""))
        elif t == "open":
            self.open.setText(a.get("target", ""))
        elif t == "media":
            self.media.setCurrentIndex(max(0, self.media.findData(a.get("op", "play_pause"))))
            self.media_url.setText(a.get("url", ""))
            self.media_form.setRowVisible(self.media_url, a.get("op") == "play_or_open")
        elif t == "vscode":
            cid = a.get("command", "")
            i = self.vsc.findData(cid)
            self.vsc.setCurrentIndex(i)
            self.vsc.setEditText(cid)
            args = a.get("args")
            self.vsc_args.setText("" if args in (None, "") else json.dumps(args))
            self.vsc_keys.set_value(a.get("keys", ""))
            self._vsc_update_status()
        elif t == "system":
            self.sys.setCurrentIndex(max(0, self.sys.findData(a.get("op", "lock"))))
        elif t == "kde":
            self.kde_label.setText(a.get("label") or (f"{a.get('component')}: {a.get('shortcut')}" if a.get("shortcut") else "Nothing chosen"))
        elif t == "page":
            self.page_op.setCurrentIndex(max(0, self.page_op.findData(a.get("op", "next"))))
            self.page_n.setValue(int(a.get("page", 0)) + 1)
            self.page_form.setRowVisible(self.page_n, a.get("op") == "goto")
        elif t == "profile":
            self.prof.clear()
            self.prof.addItem("Automatic (follow the active window)", "")
            for pid, name in self.host.profiles():
                self.prof.addItem(name, pid)
            self.prof.setCurrentIndex(max(0, self.prof.findData(a.get("profile", ""))))
        elif t == "brightness":
            self.br_op.setCurrentIndex(max(0, self.br_op.findData(a.get("op", "up"))))
            self.br_val.setValue(int(a.get("value", 60)))
            self.br_form.setRowVisible(self.br_val, a.get("op") == "set")
        elif t == "timer":
            self.tm.setValue(int(a.get("minutes", 25)))
        elif t == "multi":
            self._refresh_steps()
        elif t == "delay":
            self.delay.setValue(int(a.get("ms", 200)))
        self._loading = False
