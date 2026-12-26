"""Left panel: the list of keypad layouts, and the dialog that sets when one shows."""

from __future__ import annotations

import re

from PyQt6.QtCore import QRect, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter
from PyQt6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QInputDialog, QLabel,
                             QLineEdit, QListWidget, QListWidgetItem, QMenu, QPushButton, QRadioButton,
                             QStyle, QStyledItemDelegate, QToolButton, QVBoxLayout, QWidget)

from .. import config as C
from .. import vscode as V
from .common import hint, icon_for

OWN_WINDOW_CLASSES = {"tessera", "python3", "python"}

FRIENDLY = {
    "org.kde.konsole": "Konsole", "konsole": "Konsole", "org.kde.dolphin": "Dolphin", "chatgpt": "ChatGPT",
    "org.kde.polkit-kde-authentication-agent-1": "KDE password dialog",
    "polkit-kde-authentication-agent-1": "KDE password dialog",
}

_app_names: dict | None = None


def _apps_by_class() -> dict:
    global _app_names
    if _app_names is None:
        from .action_editor import apps
        _app_names = {}
        for a in apps():
            stem = a["id"].removesuffix(".desktop").lower()
            _app_names.setdefault(stem, a["name"])
            _app_names.setdefault(stem.split(".")[-1], a["name"])
    return _app_names


def app_name(wclass: str) -> str:
    c = (wclass or "").strip()
    low = c.lower()
    if low in FRIENDLY:
        return FRIENDLY[low]
    if low in {w.lower() for w in C.VSCODE_WINDOWS}:
        return "VS Code"
    names = _apps_by_class()
    return names.get(low) or names.get(low.split(".")[-1]) or c


def _apps_text(wins: list[str]) -> str:
    low = {w.lower() for w in wins}
    if len(low & {w.lower() for w in C.BROWSER_WINDOWS}) >= 3:
        rest = [w for w in wins if w.lower() not in {b.lower() for b in C.BROWSER_WINDOWS}]
        return "a web browser" + (", " + ", ".join(app_name(w) for w in rest) if rest else "")
    names = []
    for w in wins:
        n = app_name(w)
        if n not in names:
            names.append(n)
    if len(names) > 2:
        return ", ".join(names[:2]) + f" or {len(names) - 2} more"
    return " or ".join(names)


def plain_title(t: str) -> str:
    """Show a title rule without regex noise."""
    return re.sub(r"\\b|\\s\*|\^|\$", "", t or "").replace("|", " or ")


def rule_text(p: dict, default_id: str) -> str:
    if p["id"] == default_id:
        return "Main layout: shows when no other one fits"
    if not p.get("enabled", True):
        return "Turned off"
    m = p.get("match") or {}
    wins, title = m.get("windows") or [], (m.get("title") or "").strip()
    if m.get("claude_chat"):
        return "When the Claude chat is open in VS Code"
    if wins and title:
        return f"When {_apps_text(wins)} shows “{plain_title(title)}”"
    if wins:
        return f"When you're in {_apps_text(wins)}"
    if title:
        return f"When a window title contains “{plain_title(title)}”"
    return "Never by itself (only from a key)"


class _LayoutDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(200, 50)

    def paint(self, p: QPainter, option, index):
        self.initStyleOption(option, index)
        style = option.widget.style() if option.widget else None
        if style:
            option.text = ""
            option.icon = QIcon()
            style.drawControl(QStyle.ControlElement.CE_ItemViewItem, option, p, option.widget)
        r = option.rect
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        if isinstance(icon, QIcon):
            icon.paint(p, QRect(r.left() + 8, r.top() + 11, 26, 26))
        name, rule, live = index.data(Qt.ItemDataRole.UserRole + 1)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        pal = option.palette
        fg = pal.highlightedText().color() if selected else pal.text().color()
        f = QFont(option.font)
        f.setBold(True)
        p.setFont(f)
        p.setPen(fg)
        x = r.left() + 42
        p.drawText(QRect(x, r.top() + 6, r.width() - 50, 20), Qt.AlignmentFlag.AlignVCenter, name)
        if live:
            nw = p.fontMetrics().horizontalAdvance(name)
            f2 = QFont(option.font)
            f2.setPointSizeF(f2.pointSizeF() * 0.85)
            p.setFont(f2)
            pill = "● on keypad"
            pw = p.fontMetrics().horizontalAdvance(pill) + 12
            pr = QRect(x + nw + 8, r.top() + 8, pw, 17)
            if pr.right() < r.right() - 4:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor("#1f7a4d"))
                p.drawRoundedRect(pr, 8, 8)
                p.setPen(QColor("#ffffff"))
                p.drawText(pr, Qt.AlignmentFlag.AlignCenter, pill)
        f3 = QFont(option.font)
        f3.setPointSizeF(f3.pointSizeF() * 0.88)
        p.setFont(f3)
        c = QColor(fg)
        c.setAlpha(150)
        p.setPen(c)
        el = p.fontMetrics().elidedText(rule, Qt.TextElideMode.ElideRight, r.width() - 50)
        p.drawText(QRect(x, r.top() + 26, r.width() - 50, 18), Qt.AlignmentFlag.AlignVCenter, el)


class LayoutList(QWidget):
    """The layouts, one row each: name, when it shows, and which one is on the keypad."""
    selected = pyqtSignal(str)
    request = pyqtSignal(str, str)     # (what, layout id): edit, rename, icon, duplicate, delete, up, down,
                                       # default, enable; or ("new", "")

    def __init__(self, parent=None):
        super().__init__(parent)
        self._loading = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 6, 10)
        t = QLabel("Keypad layouts")
        f = t.font()
        f.setBold(True)
        f.setPointSizeF(f.pointSizeF() * 1.15)
        t.setFont(f)
        lay.addWidget(t)
        lay.addWidget(hint("The keypad switches to the layout that fits the app you're using."))
        self.list = QListWidget()
        self.list.setItemDelegate(_LayoutDelegate(self.list))
        self.list.setIconSize(QSize(26, 26))
        self.list.currentRowChanged.connect(self._row_changed)
        self.list.itemDoubleClicked.connect(lambda it: self.request.emit("edit", self._pid(it)))
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        lay.addWidget(self.list, 1)
        new = QPushButton(QIcon.fromTheme("list-add"), "New layout for an app…")
        new.clicked.connect(lambda: self.request.emit("new", ""))
        lay.addWidget(new)
        self.default_id = ""
        self.profiles: list[dict] = []

    @staticmethod
    def _pid(item) -> str:
        return item.data(Qt.ItemDataRole.UserRole) if item else ""

    def load(self, profiles: list[dict], current_id: str, default_id: str, active_id: str) -> None:
        self._loading = True
        self.default_id, self.profiles = default_id, profiles
        self.list.clear()
        row = 0
        for i, p in enumerate(profiles):
            it = QListWidgetItem(icon_for(p.get("icon") or "input-keyboard", 26), p["name"])
            it.setData(Qt.ItemDataRole.UserRole, p["id"])
            it.setData(Qt.ItemDataRole.UserRole + 1, (p["name"], rule_text(p, default_id), p["id"] == active_id))
            it.setToolTip(rule_text(p, default_id) + "\nDouble-click to change when it shows. Right-click for more.")
            self.list.addItem(it)
            if p["id"] == current_id:
                row = i
        self.list.setCurrentRow(row)
        self._loading = False

    def _row_changed(self, row: int) -> None:
        if self._loading or row < 0:
            return
        self.selected.emit(self._pid(self.list.item(row)))

    def _menu(self, pos):
        it = self.list.itemAt(pos)
        if not it:
            return
        pid = self._pid(it)
        p = next(x for x in self.profiles if x["id"] == pid)
        is_default = pid == self.default_id
        m = QMenu(self)
        m.addAction(QIcon.fromTheme("document-edit"), "Name, icon and when it shows…",
                    lambda: self.request.emit("edit", pid))
        m.addAction(QIcon.fromTheme("edit-copy"), "Duplicate", lambda: self.request.emit("duplicate", pid))
        m.addSeparator()
        m.addAction(QIcon.fromTheme("go-up"), "Move up (wins when two layouts fit)",
                    lambda: self.request.emit("up", pid))
        m.addAction(QIcon.fromTheme("go-down"), "Move down", lambda: self.request.emit("down", pid))
        if not is_default:
            m.addAction(QIcon.fromTheme("go-home"), "Make this the main layout",
                        lambda: self.request.emit("default", pid))
            m.addAction(QIcon.fromTheme("system-suspend" if p.get("enabled", True) else "system-run"),
                        "Turn off" if p.get("enabled", True) else "Turn on",
                        lambda: self.request.emit("enable", pid))
            m.addSeparator()
            m.addAction(QIcon.fromTheme("edit-delete"), "Delete…", lambda: self.request.emit("delete", pid))
        m.exec(self.list.mapToGlobal(pos))


class LayoutDialog(QDialog):
    """Name, icon and "when does it show" for one layout (also used for new layouts)."""

    def __init__(self, profile: dict, is_default: bool, host, new: bool = False, copy_from: str = "",
                 parent=None):
        super().__init__(parent)
        self.host = host
        self.p = C.clone(profile)
        self.p.setdefault("match", {"windows": [], "title": ""})
        self.setWindowTitle("New layout" if new else f"Layout: {profile['name']}")
        self.resize(520, 0)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        top = QHBoxLayout()
        self.icon_btn = QToolButton()
        self.icon_btn.setIconSize(QSize(28, 28))
        self.icon_btn.setToolTip("Choose an icon")
        self.icon_btn.setIcon(icon_for(self.p.get("icon") or "input-keyboard", 28))
        self.icon_btn.clicked.connect(self._pick_icon)
        top.addWidget(self.icon_btn)
        self.name = QLineEdit(self.p.get("name", ""))
        self.name.setPlaceholderText("Name, e.g. Firefox or Photo editing")
        top.addWidget(self.name, 1)
        form.addRow("Name", top)
        lay.addLayout(form)

        self.rule_box = QWidget()
        rl = QVBoxLayout(self.rule_box)
        rl.setContentsMargins(0, 8, 0, 0)
        rl.addWidget(QLabel("<b>Show it when I'm using</b>"))
        self.wins = QListWidget()
        self.wins.setMaximumHeight(110)
        rl.addWidget(self.wins)
        row = QHBoxLayout()
        self.pick = QPushButton(QIcon.fromTheme("crosshairs"), "Pick a window on screen")
        self.pick.setToolTip("Click this, then click the app's window")
        self.pick.clicked.connect(self._start_pick)
        row.addWidget(self.pick)
        recent = QPushButton(QIcon.fromTheme("view-history"), "Recent apps")
        rm = QMenu(recent)
        rm.aboutToShow.connect(lambda: self._fill_recent(rm))
        recent.setMenu(rm)
        row.addWidget(recent)
        row.addStretch(1)
        rmv = QToolButton()
        rmv.setIcon(QIcon.fromTheme("list-remove"))
        rmv.setToolTip("Remove the selected app")
        rmv.clicked.connect(self._remove_win)
        row.addWidget(rmv)
        rl.addLayout(row)
        self.pick_status = hint("")
        self.pick_status.hide()
        rl.addWidget(self.pick_status)
        tf = QFormLayout()
        self.title = QLineEdit(plain_title(self.p["match"].get("title", "")) if not self._is_regex() else
                               self.p["match"].get("title", ""))
        self.title.setPlaceholderText("optional, e.g. YouTube Music")
        tf.addRow("Only if the window title has", self.title)
        rl.addLayout(tf)
        self.claude = QCheckBox("Only while the Claude Code chat is the active tab")
        self.claude.setChecked(bool(self.p["match"].get("claude_chat")))
        rl.addWidget(self.claude)
        self.append = QCheckBox("The page buttons also lead to the main layout")
        self.append.setChecked(bool(self.p.get("append_default_pages", True)))
        rl.addWidget(self.append)
        lay.addWidget(self.rule_box)
        if is_default:
            self.rule_box.hide()
            lay.addWidget(hint("This is the main layout: the keypad shows it whenever no other layout fits "
                               "the app you're using."))

        self.start_empty = self.start_copy = None
        if new:
            lay.addWidget(QLabel("<b>Start with</b>"))
            self.start_empty = QRadioButton("Empty keys")
            self.start_copy = QRadioButton(f"A copy of “{copy_from}”" if copy_from else "A copy")
            self.start_empty.setChecked(True)
            lay.addWidget(self.start_empty)
            lay.addWidget(self.start_copy)

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText("Create" if new else "OK")
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._fill_wins()
        self._picking = False
        self._left = 0
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        host.engine.windowSeen.connect(self._window_seen)
        self.finished.connect(lambda _: self._disconnect())
        self.name.setFocus()

    def _is_regex(self) -> bool:
        t = self.p["match"].get("title", "")
        return bool(re.search(r"[|\\^$()\[\]*+?]", t)) and plain_title(t) != t and "|" in t

    def _disconnect(self):
        try:
            self.host.engine.windowSeen.disconnect(self._window_seen)
        except TypeError:
            pass

    def _fill_wins(self):
        self.wins.clear()
        for w in self.p["match"]["windows"]:
            it = QListWidgetItem(f"{app_name(w)}" + (f"   ({w})" if app_name(w) != w else ""))
            it.setData(Qt.ItemDataRole.UserRole, w)
            self.wins.addItem(it)
        is_code = any(V.is_vscode_window(w, "") for w in self.p["match"]["windows"])
        self.claude.setVisible(is_code or self.claude.isChecked())
        if not self.p["match"]["windows"]:
            it = QListWidgetItem("No app yet: pick one below")
            it.setFlags(Qt.ItemFlag.NoItemFlags)
            self.wins.addItem(it)

    def add_window(self, cls: str):
        cls = (cls or "").strip()
        if cls and cls not in self.p["match"]["windows"]:
            self.p["match"]["windows"].append(cls)
            if not self.name.text().strip():
                self.name.setText(app_name(cls))
            self._fill_wins()

    def _remove_win(self):
        it = self.wins.currentItem()
        w = it.data(Qt.ItemDataRole.UserRole) if it else None
        if w in self.p["match"]["windows"]:
            self.p["match"]["windows"].remove(w)
            self._fill_wins()

    def _fill_recent(self, menu: QMenu):
        menu.clear()
        rec = self.host.recent_windows()
        if not rec:
            menu.addAction("Use some apps first; they show up here").setEnabled(False)
        for cls, caption in rec:
            menu.addAction(icon_for(cls.lower()), f"{app_name(cls)}    —    {caption[:40]}",
                           lambda c=cls: self.add_window(c))
        menu.addSeparator()
        menu.addAction("Type a window class…", self._type_class)

    def _type_class(self):
        t, ok = QInputDialog.getText(self, "Window class", "Window class (as KDE reports it):")
        if ok:
            self.add_window(t)

    def _start_pick(self):
        self._picking, self._left = True, 15
        self.pick.setEnabled(False)
        self.pick_status.show()
        self._tick()
        self._timer.start()

    def _tick(self):
        if self._left <= 0:
            self._stop_pick("No window picked. Try again.")
            return
        self.pick_status.setText(f"Now click the app's window…  ({self._left} s)")
        self._left -= 1

    def _stop_pick(self, msg: str):
        self._picking = False
        self._timer.stop()
        self.pick.setEnabled(True)
        self.pick_status.setText(msg)

    def _window_seen(self, cls, caption, desktop):
        if not self._picking or cls.lower() in OWN_WINDOW_CLASSES:
            return
        self.add_window(cls)
        self._stop_pick(f"Added {app_name(cls)}.")
        QTimer.singleShot(300, lambda: (self.raise_(), self.activateWindow()))

    def _pick_icon(self):
        from .icon_picker import IconPicker
        d = IconPicker(self.p.get("icon", ""), self)
        if d.exec() and not d.result_picture:
            self.p["icon"] = d.result_icon
            self.icon_btn.setIcon(icon_for(d.result_icon or "input-keyboard", 28))

    def _ok(self):
        self.p["name"] = self.name.text().strip() or "New layout"
        t = self.title.text().strip()
        if t and not self._is_regex() and t == self.title.text().strip():
            # plain text: match it literally
            t = t if t == self.p["match"].get("title") else re.escape(t).replace(r"\ ", " ")
        self.p["match"]["title"] = t
        self.p["match"]["claude_chat"] = self.claude.isChecked() and self.claude.isVisible()
        self.p["append_default_pages"] = self.append.isChecked()
        self.accept()

    def start_with_copy(self) -> bool:
        return bool(self.start_copy and self.start_copy.isChecked())
