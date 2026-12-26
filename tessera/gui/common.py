"""Small shared widgets."""

from __future__ import annotations

from PyQt6.QtCore import QEvent, QObject, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import (QAbstractScrollArea, QAbstractSpinBox, QApplication, QColorDialog, QComboBox, QFrame,
                             QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QSlider, QToolButton,
                             QVBoxLayout, QWidget)

from .. import render

SWATCHES = ["#1c1d21", "#30343b", "#2c3038", "#2f5f8a", "#243552", "#1478c8", "#16774b", "#1f7a4d",
            "#a8691f", "#b8862a", "#b04a2b", "#a5532f", "#9b3434", "#b3261e", "#8a2f2f", "#6b3fae",
            "#5a3fae", "#c2185b", "#00897b", "#ffffff", "#000000"]


class WheelGuard(QObject):
    """Scrolling the mouse over a list box or number field must scroll the page,
    not silently change the value. Only a focused field takes wheel input."""

    _types = (QComboBox, QAbstractSpinBox, QSlider)

    def eventFilter(self, obj, ev):
        t = ev.type()
        if t == QEvent.Type.Polish and isinstance(obj, self._types):
            obj.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        elif t == QEvent.Type.Wheel and isinstance(obj, self._types) and not obj.hasFocus():
            p = obj.parentWidget()
            while p is not None and not isinstance(p, QAbstractScrollArea):
                p = p.parentWidget()
            if p is not None:
                QApplication.sendEvent(p.verticalScrollBar(), ev)
            return True
        return False


def app_icon() -> QIcon:
    ic = QIcon.fromTheme("tessera")
    if not ic.isNull():
        return ic
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    for i in range(9):
        r, c = divmod(i, 3)
        p.setBrush(QColor("#3daee9") if (r + c) % 2 == 0 else QColor("#5d6470"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(4 + c * 20, 4 + r * 20, 16, 16, 4, 4)
    p.end()
    return QIcon(pm)


def icon_for(name: str, size: int = 20) -> QIcon:
    if not name:
        return QIcon()
    if name.startswith("char:"):
        return QIcon(render.face_pixmap({"bg": "#00000000", "icon": name, "label_pos": "hidden"}, size))
    if name.startswith("app:"):   # an installed app's own icon
        name = render.app_icon(name) or "applications-development"
    if name.startswith("/") or name.startswith("~"):
        return QIcon(name)
    icon = QIcon.fromTheme(name)
    if icon.isNull():   # e.g. an app icon that only lives in /usr/share/pixmaps
        path = render._icon_index().get(name)
        if path:
            icon = QIcon(path)
    return icon


class ColorButton(QPushButton):
    changed = pyqtSignal(str)

    def __init__(self, color: str = "#000000", allow_empty: bool = False, parent=None):
        super().__init__(parent)
        self.allow_empty = allow_empty
        self._color = color
        self.setFixedSize(QSize(64, 30))
        self.clicked.connect(self.pick)
        self._paint()

    def color(self) -> str:
        return self._color

    def set_color(self, c: str) -> None:
        self._color = c or ""
        self._paint()

    def _paint(self) -> None:
        pm = QPixmap(48, 18)
        if self._color:
            pm.fill(QColor(self._color))
            self.setText("")
            self.setToolTip(self._color)
        else:
            pm.fill(Qt.GlobalColor.transparent)
            self.setText("auto")
            self.setToolTip("Use the key's normal colour")
        self.setIcon(QIcon(pm))
        self.setIconSize(QSize(48, 18))

    def pick(self) -> None:
        c = QColorDialog.getColor(QColor(self._color or "#30343b"), self, "Choose a colour")
        if c.isValid():
            self.set_color(c.name())
            self.changed.emit(self._color)


class SwatchRow(QWidget):
    picked = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QGridLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        for n, c in enumerate(SWATCHES):
            b = QToolButton()
            b.setFixedSize(18, 18)
            b.setStyleSheet(f"QToolButton{{background:{c};border:1px solid rgba(110,110,110,0.55);border-radius:3px}}"
                            f"QToolButton:hover{{border:2px solid #3daee9}}")
            b.setToolTip(c)
            b.clicked.connect(lambda _=False, col=c: self.picked.emit(col))
            lay.addWidget(b, n // 11, n % 11)
        lay.setColumnStretch(11, 1)


class Section(QFrame):
    """A titled block in the inspector."""

    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.NoFrame)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 4)
        lay.setSpacing(6)
        t = QLabel(title)
        f = t.font()
        f.setBold(True)
        f.setPointSizeF(f.pointSizeF() * 1.08)
        t.setFont(f)
        lay.addWidget(t)
        self.body = QVBoxLayout()
        self.body.setSpacing(6)
        lay.addLayout(self.body)


def hint(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setWordWrap(True)
    lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    lab.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
    f = lab.font()
    f.setPointSizeF(f.pointSizeF() * 0.92)
    lab.setFont(f)
    lab.setStyleSheet("color: palette(placeholder-text);")
    return lab


def row(*widgets, stretch_last: bool = False) -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(6)
    for x in widgets:
        if x is None:
            lay.addStretch(1)
        else:
            lay.addWidget(x)
    if stretch_last:
        lay.addStretch(1)
    return w
