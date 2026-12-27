"""The Apps panel: a small popup under the toolbar's Apps button.

One card per keypad app (icon, name, what it is, whether it is open or has the
keys). Clicking a card opens the app, or brings it to the front if it is open.
"""

from __future__ import annotations

from PyQt6.QtCore import QPoint, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QFont, QFontMetrics, QIcon, QPalette
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from .. import apps as KA


def _font(w: QWidget, delta_pt: float, weight) -> QFont:
    """The widget's font, a little bigger or smaller, at a weight (follows the user's font settings)."""
    f = QFont(w.font())
    if f.pointSizeF() > 0:
        f.setPointSizeF(max(6.0, f.pointSizeF() + delta_pt))
    f.setWeight(weight)
    return f


class AppCard(QFrame):
    activated = pyqtSignal(str)

    def __init__(self, app: KA.KeypadApp, state: str, width: int, parent=None):
        super().__init__(parent)
        self.key = app.key
        self.setObjectName("card")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(f"{app.name}: {app.blurb}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(14)
        icon = QLabel()
        icon.setPixmap(QIcon(app.icon_path).pixmap(QSize(52, 52), self.devicePixelRatioF()))
        icon.setFixedSize(52, 52)
        lay.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)

        text = QVBoxLayout()
        text.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(8)
        name = QLabel(app.name)
        name.setObjectName("name")
        name.setFont(_font(self, 2, QFont.Weight.Bold))
        top.addWidget(name)
        if state:
            badge = QLabel({"keys": "● Using the keys", "open": "Open"}[state])
            badge.setObjectName("badge_keys" if state == "keys" else "badge_open")
            badge.setFont(_font(self, -1, QFont.Weight.Bold if state == "keys" else QFont.Weight.DemiBold))
            top.addWidget(badge)
        top.addStretch(1)
        text.addLayout(top)
        blurb = QLabel(app.blurb)
        blurb.setObjectName("blurb")
        blurb.setFont(_font(self, 0, QFont.Weight.DemiBold))
        text.addWidget(blurb)
        about = QLabel(app.about)
        about.setObjectName("about")
        about.setWordWrap(True)
        text.addWidget(about)
        lay.addLayout(text, 1)

        go = QLabel("Show  ›" if state else "Open  ›")
        go.setObjectName("go")
        go.setFont(_font(self, 0, QFont.Weight.Bold))
        lay.addWidget(go, 0, Qt.AlignmentFlag.AlignVCenter)

        # Wrapped labels in a popup don't get their height-for-width reliably, so give the text column
        # a fixed width and each label the height its text needs (any font size, any scale).
        go_w = QFontMetrics(go.font()).horizontalAdvance("Show  ›") + 6
        go.setFixedWidth(go_w)
        text_w = width - 2 * 14 - 52 - 2 * 14 - go_w
        for lab in (name, blurb, about):
            lab.setWordWrap(True)
            lab.setFixedWidth(text_w if lab is not name else lab.sizeHint().width())
        for lab in (blurb, about):
            lab.setMinimumHeight(lab.heightForWidth(text_w))

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.activated.emit(self.key)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.activated.emit(self.key)
        else:
            super().keyPressEvent(e)


class AppsPanel(QFrame):
    """Popup listing the keypad apps. ``launched(key)`` is emitted after a card is chosen."""
    launched = pyqtSignal(str)

    def __init__(self, engine, parent: QWidget):
        super().__init__(parent, Qt.WindowType.Popup)
        self.engine = engine
        self.setObjectName("panel")
        self.setFixedWidth(460)
        pal = self.palette()
        base = pal.color(QPalette.ColorRole.Window)
        dark = base.lightness() < 128
        hi = pal.color(QPalette.ColorRole.Highlight).name()
        line = "rgba(255,255,255,0.10)" if dark else "rgba(0,0,0,0.12)"
        card = "rgba(255,255,255,0.04)" if dark else "rgba(0,0,0,0.03)"
        hover = "rgba(61,174,233,0.16)"
        dim = pal.color(QPalette.ColorRole.PlaceholderText).name()
        self.setStyleSheet(f"""
            #panel {{ background: {base.name()}; border: 1px solid {line}; border-radius: 10px; }}
            #sub, #foot {{ color: {dim}; }}
            #card {{ background: {card}; border: 1px solid {line}; border-radius: 10px; }}
            #card:hover, #card:focus {{ background: {hover}; border-color: {hi}; }}
            #about {{ color: {dim}; }}
            #go {{ color: {hi}; }}
            #badge_keys {{ color: #2e9e5b; }}
            #badge_open {{ color: {dim}; border: 1px solid {line}; border-radius: 8px; padding: 0 6px; }}
        """)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 12)
        lay.setSpacing(10)
        title = QLabel("Keypad apps")
        title.setObjectName("title")
        title.setFont(_font(self, 2, QFont.Weight.Bold))
        lay.addWidget(title)
        sub = QLabel("Play on the keys. Your layouts come back when you close the app.")
        sub.setObjectName("sub")
        sub.setWordWrap(True)
        sub.setFixedWidth(460 - 28)
        sub.setMinimumHeight(sub.heightForWidth(460 - 28))
        lay.addWidget(sub)
        lent = engine.dev_detail if engine.dev_state == "lent" else ""
        for app in KA.APPS:
            state = "keys" if lent == app.name else ("open" if KA.is_open(app) else "")
            c = AppCard(app, state, 460 - 28, self)
            c.activated.connect(self._choose)
            lay.addWidget(c)
        foot = QLabel("Locking the screen always gives the keys back to Tessera first.")
        foot.setObjectName("foot")
        foot.setWordWrap(True)
        foot.setFixedWidth(460 - 28)
        foot.setMinimumHeight(foot.heightForWidth(460 - 28))
        lay.addWidget(foot)

    def _choose(self, key: str) -> None:
        self.close()
        self.launched.emit(key)

    def popup_under(self, w: QWidget) -> None:
        self.adjustSize()
        self.move(w.mapToGlobal(QPoint(0, w.height() + 4)))
        self.show()
        first = self.findChild(AppCard)
        if first is not None:
            first.setFocus()
