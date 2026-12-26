"""Choose a key icon: any theme icon, an emoji / text glyph, or an image file."""

from __future__ import annotations

import os

from PyQt6.QtCore import QSize, Qt, QTimer
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
                             QListView, QListWidget, QListWidgetItem, QPushButton, QTabWidget, QVBoxLayout,
                             QWidget)

from .common import hint

_ICON_NAMES: list[str] | None = None
CATEGORIES = ("actions", "apps", "devices", "places", "status", "categories", "mimetypes", "emblems",
              "preferences", "emotes")

POPULAR = ["utilities-terminal", "system-file-manager", "internet-web-browser", "code", "spectacle",
           "audio-input-microphone", "microphone-sensitivity-muted", "audio-volume-high", "audio-volume-muted",
           "media-playback-start", "media-playback-pause", "media-skip-forward", "media-skip-backward",
           "camera-web", "call-stop", "system-lock-screen", "system-shutdown", "system-suspend",
           "notifications", "notifications-disabled", "view-grid", "user-desktop", "folder", "folder-open",
           "document-save", "edit-copy", "edit-paste", "edit-undo", "edit-redo", "edit-find", "go-previous",
           "go-next", "go-home", "debug-run", "debug-step-over", "run-build", "vcs-commit", "git",
           "mail-message-new", "chronometer", "weather-clear", "brightness-high", "brightness-low",
           "dialog-ok-apply", "dialog-cancel", "process-stop", "settings-configure", "help-about",
           "starred", "emblem-favorite", "klipper", "kdeconnect", "preferences-desktop-display"]


def icon_names() -> list[str]:
    global _ICON_NAMES
    if _ICON_NAMES is not None:
        return _ICON_NAMES
    names = set()
    roots = []
    for d in [os.path.expanduser("~/.local/share/icons")] + \
            [os.path.join(x, "icons") for x in os.environ.get("XDG_DATA_DIRS", "/usr/share").split(":")]:
        for theme in ("breeze", "breeze-dark", "hicolor"):
            p = os.path.join(d, theme)
            if os.path.isdir(p):
                roots.append(p)
    for root in roots:
        for cat in CATEGORIES:
            base = os.path.join(root, cat)
            if not os.path.isdir(base):
                # hicolor uses size/category layout
                continue
            for size in os.listdir(base):
                d = os.path.join(base, size)
                if os.path.isdir(d):
                    for f in os.listdir(d):
                        if f.endswith((".svg", ".png")):
                            names.add(f.rsplit(".", 1)[0])
        if root.endswith("hicolor"):
            for size in os.listdir(root):
                d = os.path.join(root, size, "apps")
                if os.path.isdir(d):
                    for f in os.listdir(d):
                        if f.endswith((".svg", ".png")):
                            names.add(f.rsplit(".", 1)[0])
    _ICON_NAMES = sorted(names)
    return _ICON_NAMES


class IconPicker(QDialog):
    def __init__(self, current: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Choose an icon")
        self.resize(720, 560)
        self.result_icon = current
        self.result_picture = None      # set when "fill the whole key" was chosen
        lay = QVBoxLayout(self)
        tabs = QTabWidget()
        lay.addWidget(tabs)

        # theme icons
        w = QWidget()
        v = QVBoxLayout(w)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search icons, e.g. terminal, play, folder, mic…")
        self.search.setClearButtonEnabled(True)
        v.addWidget(self.search)
        self.list = QListWidget()
        self.list.setViewMode(QListView.ViewMode.IconMode)
        self.list.setIconSize(QSize(40, 40))
        self.list.setGridSize(QSize(104, 84))
        self.list.setResizeMode(QListView.ResizeMode.Adjust)
        self.list.setUniformItemSizes(True)
        self.list.setWordWrap(True)
        self.list.itemClicked.connect(lambda it: self._choose(it.data(Qt.ItemDataRole.UserRole)))
        v.addWidget(self.list)
        self.count = hint("")
        v.addWidget(self.count)
        tabs.addTab(w, "Icons")
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._fill)
        self.search.textChanged.connect(lambda: self._timer.start(180))

        # text / emoji
        w2 = QWidget()
        v2 = QVBoxLayout(w2)
        v2.addWidget(QLabel("Type an emoji, a symbol or a few letters to show big on the key:"))
        self.glyph = QLineEdit()
        self.glyph.setMaxLength(6)
        f = self.glyph.font()
        f.setPointSize(f.pointSize() * 2)
        self.glyph.setFont(f)
        if current.startswith("char:"):
            self.glyph.setText(current[5:])
        v2.addWidget(self.glyph)
        quick = QHBoxLayout()
        for g in ["☕", "🎵", "🚀", "✅", "❌", "⚡", "🔥", "💡", "📌", "⭐", "🐞", "🤖", "λ", "∑", "⌘", "AI"]:
            b = QPushButton(g)
            b.setFixedWidth(40)
            b.clicked.connect(lambda _=False, x=g: self.glyph.setText(x))
            quick.addWidget(b)
        quick.addStretch(1)
        v2.addLayout(quick)
        use = QPushButton("Use this")
        use.clicked.connect(lambda: self._choose("char:" + self.glyph.text()) if self.glyph.text() else None)
        v2.addWidget(use, alignment=Qt.AlignmentFlag.AlignLeft)
        v2.addStretch(1)
        tabs.addTab(w2, "Emoji or text")

        # file
        w3 = QWidget()
        v3 = QVBoxLayout(w3)
        v3.addWidget(QLabel("Use your own picture (SVG, PNG or JPG)."))
        b = QPushButton(QIcon.fromTheme("document-open"), "As the icon (in the middle of the key)…")
        b.clicked.connect(self._file)
        v3.addWidget(b, alignment=Qt.AlignmentFlag.AlignLeft)
        b2 = QPushButton(QIcon.fromTheme("insert-image"), "Fill the whole key…")
        b2.clicked.connect(self._picture)
        v3.addWidget(b2, alignment=Qt.AlignmentFlag.AlignLeft)
        v3.addStretch(1)
        tabs.addTab(w3, "Your picture")

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        none = bb.addButton("No icon", QDialogButtonBox.ButtonRole.ResetRole)
        none.clicked.connect(lambda: self._choose(""))
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._fill()

    def _fill(self) -> None:
        q = self.search.text().strip().lower()
        self.list.clear()
        names = icon_names()
        if not q:
            shown = [n for n in POPULAR if not QIcon.fromTheme(n).isNull()]
            self.count.setText("Click an icon to use it. Type to search all of them.")
        else:
            words = q.split()
            shown = [n for n in names if all(w in n for w in words)]
            shown.sort(key=lambda n: (not n.startswith(words[0]), "symbolic" in n, len(n)))
            self.count.setText(f"{len(shown)} icons" + (" (showing 400)" if len(shown) > 400 else ""))
            shown = shown[:400]
        for n in shown:
            it = QListWidgetItem(QIcon.fromTheme(n), n)
            it.setData(Qt.ItemDataRole.UserRole, n)
            it.setToolTip(n)
            self.list.addItem(it)

    def _file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choose an image", os.path.expanduser("~"),
                                              "Images (*.svg *.png *.jpg *.jpeg *.webp)")
        if path:
            self._choose(path)

    def _picture(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choose a picture", os.path.expanduser("~/Pictures"),
                                              "Images (*.png *.jpg *.jpeg *.webp *.gif *.svg)")
        if path:
            self.result_picture = path
            self.accept()

    def _choose(self, name: str) -> None:
        self.result_icon = name
        self.accept()
