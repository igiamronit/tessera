"""Custom-painted controls in DETOUR's visual language."""

from __future__ import annotations

import math
from typing import Callable, Optional

from PyQt6.QtCore import (QEasingCurve, QPointF, QRectF, QSize, Qt, QTimer, QVariantAnimation, pyqtSignal,
                          QPropertyAnimation, pyqtProperty, QEvent)
from PyQt6.QtGui import QColor, QFontMetricsF, QPainter, QPainterPath, QPen, QKeySequence, QMouseEvent
from PyQt6.QtWidgets import (QAbstractButton, QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget,
                             QGraphicsOpacityEffect)

from . import icons
from . import theme as T


class _Fade:
    """A tiny 0..1 animator for hover/press states."""

    def __init__(self, widget: QWidget, ms: int = 140):
        self.value = 0.0
        self.anim = QVariantAnimation(widget)
        self.anim.setDuration(ms)
        self.anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.anim.valueChanged.connect(lambda v: (setattr(self, "value", float(v)), widget.update()))

    def to(self, target: float) -> None:
        self.anim.stop()
        self.anim.setStartValue(self.value)
        self.anim.setEndValue(float(target))
        self.anim.start()


def rr(rect: QRectF, r: float) -> QPainterPath:
    p = QPainterPath()
    p.addRoundedRect(rect, r, r)
    return p


class Button(QAbstractButton):
    """Text button. kind: primary / secondary / ghost / danger / accent."""

    def __init__(self, text: str = "", icon: Optional[str] = None, kind: str = "secondary",
                 parent=None, shortcut: str = "", tip: str = "", height: int = 32):
        super().__init__(parent)
        self.setText(text)
        self._icon = icon
        self.kind = kind
        self._h = height
        self.hover = _Fade(self)
        self.press = _Fade(self, 90)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        if tip or shortcut:
            self.setToolTip(tip + (f"  <span style='color:{T.TEXT3}'>{shortcut}</span>" if shortcut else ""))
        self.setAccessibleName(text or tip or (icon or ""))
        if tip and text:
            self.setAccessibleDescription(tip)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def set_icon(self, name: Optional[str]) -> None:
        self._icon = name
        self.updateGeometry()
        self.update()

    def sizeHint(self) -> QSize:
        fm = QFontMetricsF(T.font(13, 500))
        w = fm.horizontalAdvance(self.text()) if self.text() else 0
        pad = 14 if self.text() else 0
        icon_w = 16 + (7 if self.text() else 0) if self._icon else 0
        total = w + icon_w + pad * 2
        if not self.text():
            total = self._h
        return QSize(int(math.ceil(total)), self._h)

    def enterEvent(self, e):
        self.hover.to(1)

    def leaveEvent(self, e):
        self.hover.to(0)

    def mousePressEvent(self, e):
        self.press.to(1)
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        self.press.to(0)
        super().mouseReleaseEvent(e)

    def colors(self):
        k = self.kind
        on = self.isChecked()
        if k == "primary":
            return QColor(T.TEXT), QColor("#0B0C0E"), None
        if k == "accent":
            return QColor(T.AGENT), QColor("#071214"), None
        if k == "danger":
            return T.qc(T.CORAL, 0.14), QColor(T.CORAL), T.qc(T.CORAL, 0.35)
        if k == "ghost":
            return (QColor(T.BG4) if on else QColor(0, 0, 0, 0)), QColor(T.TEXT if on else T.TEXT2), None
        return QColor(T.BG3 if not on else T.BG4), QColor(T.TEXT), QColor(T.LINE2)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        bg, fg, border = self.colors()
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        h = self.hover.value
        pr = self.press.value
        if not self.isEnabled():
            fg = QColor(T.TEXT4)
            bg = T.qc(T.BG2, 0.6) if bg.alpha() else bg
        if self.kind in ("primary", "accent"):
            bg = bg.lighter(int(100 + 8 * h - 10 * pr))
        elif self.kind == "ghost":
            if h and not self.isChecked():
                bg = T.qc(T.BG4, 0.7 * h)
        else:
            bg = T.mix(bg, T.BG4, 0.6 * h)
        sc = 1 - 0.03 * pr
        p.translate(r.center())
        p.scale(sc, sc)
        p.translate(-r.center())
        p.setPen(Qt.PenStyle.NoPen if border is None else QPen(border, 1))
        p.setBrush(bg)
        p.drawPath(rr(r, 8))
        if self.hasFocus() and self.focusPolicy() != Qt.FocusPolicy.NoFocus and self._focus_visible():
            p.setPen(QPen(T.qc(T.AGENT, 0.7), 1.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(rr(r.adjusted(-1, -1, 1, 1), 9))
        x = r.left() + (14 if self.text() else (r.width() - 16) / 2)
        if self._icon:
            if not self.text():
                x = r.center().x() - 8
            icons.paint(p, self._icon, QRectF(x, r.center().y() - 8, 16, 16), fg)
            x += 23
        if self.text():
            p.setPen(fg)
            p.setFont(T.font(13, 500))
            p.drawText(QRectF(x, r.top(), r.right() - x - 12, r.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())

    def _focus_visible(self) -> bool:
        return self.focusPolicy() == Qt.FocusPolicy.StrongFocus and getattr(self, "_kbd_focus", False)

    def focusInEvent(self, e):
        self._kbd_focus = e.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)
        super().focusInEvent(e)


class IconButton(QAbstractButton):
    def __init__(self, icon: str, tip: str = "", size: int = 32, checkable: bool = False, parent=None,
                 shortcut: str = "", icon_size: int = 18, accent: str = T.AGENT, label: str = ""):
        super().__init__(parent)
        self._icon = icon
        self._size = size
        self._isz = icon_size
        self.accent = accent
        self.label = label
        self.badge = ""
        self.setCheckable(checkable)
        self.hover = _Fade(self)
        self.press = _Fade(self, 90)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        if tip:
            self.setToolTip(f"<b>{tip}</b>" + (f"&nbsp;&nbsp;<span style='color:{T.TEXT3}'>{shortcut}</span>"
                                                if shortcut else ""))
        self.setAccessibleName((label + ": " if label and tip else label) + tip if (tip or label) else icon)
        self._kbd_focus = False
        self.setFixedSize(size, size + (14 if label else 0))

    def focusInEvent(self, e):
        self._kbd_focus = e.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)
        super().focusInEvent(e)
        self.update()

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self.update()

    def set_icon(self, icon: str) -> None:
        self._icon = icon
        self.update()

    def enterEvent(self, e):
        self.hover.to(1)

    def leaveEvent(self, e):
        self.hover.to(0)

    def mousePressEvent(self, e):
        self.press.to(1)
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        self.press.to(0)
        super().mouseReleaseEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        x0 = (self.width() - self._size) / 2
        r = QRectF(x0, 0, self._size, self._size).adjusted(1, 1, -1, -1)
        on = self.isChecked()
        h = self.hover.value
        if on:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.qc(self.accent, 0.14))
            p.drawPath(rr(r, 8))
            p.setPen(QPen(T.qc(self.accent, 0.45), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(rr(r.adjusted(0.5, 0.5, -0.5, -0.5), 8))
        elif h > 0:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.qc(T.BG4, 0.8 * h))
            p.drawPath(rr(r, 8))
        col = QColor(self.accent) if on else T.mix(T.TEXT2, T.TEXT, h)
        if not self.isEnabled():
            col = QColor(T.TEXT4)
        sc = 1 - 0.08 * self.press.value
        isz = self._isz * sc
        icons.paint(p, self._icon, QRectF(r.center().x() - isz / 2, r.center().y() - isz / 2, isz, isz), col)
        if self.label:
            p.setPen(T.qc(col, 0.9) if on else QColor(T.TEXT3))
            p.setFont(T.font(10, 500))
            p.drawText(QRectF(0, self._size + 1, self.width(), 14), Qt.AlignmentFlag.AlignHCenter, self.label)
        if self.badge:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(T.AMBER))
            p.drawEllipse(QPointF(r.right() - 4, r.top() + 4), 3, 3)
        if self.hasFocus() and self._kbd_focus:
            p.setPen(QPen(T.qc(T.AGENT, 0.75), 1.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(rr(r.adjusted(-0.5, -0.5, 0.5, 0.5), 8.5))


class Segmented(QWidget):
    """A row of mutually exclusive options with a sliding highlight."""
    changed = pyqtSignal(str)

    def __init__(self, options: list, current: str = "", parent=None, height: int = 30, small: bool = False,
                 icon_only: bool = False):
        super().__init__(parent)
        self.options = options      # [(key, label, icon or None, tooltip)]
        self.current = current or options[0][0]
        self._h = height
        self.small = small
        self.icon_only = icon_only
        self._x = None
        self._hover = -1
        self.anim = QVariantAnimation(self)
        self.anim.setDuration(220)
        self.anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.anim.valueChanged.connect(self._on_anim)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(height)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._kbd_focus = False
        self._sync_accessible()
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._widths = self._measure()
        self.setFixedWidth(int(sum(self._widths) + 6))

    def _measure(self):
        fm = QFontMetricsF(T.font(12 if self.small else 12.5, 500))
        ws = []
        for o in self.options:
            key, label, icon = o[0], o[1], o[2] if len(o) > 2 else None
            w = 0 if self.icon_only else fm.horizontalAdvance(label)
            if icon:
                w += 15 + (6 if not self.icon_only else 0)
            ws.append(w + (18 if not self.icon_only else 14))
        return ws

    def _rect(self, i) -> QRectF:
        x = 3 + sum(self._widths[:i])
        return QRectF(x, 3, self._widths[i], self._h - 6)

    def _sync_accessible(self) -> None:
        labels = [o[1] or (o[3] if len(o) > 3 else o[0]) for o in self.options]
        cur = next((o[1] or o[0] for o in self.options if o[0] == self.current), self.current)
        self.setAccessibleName(f"{cur} (choices: {', '.join(labels)}; arrow keys change)")

    def keyPressEvent(self, e):
        k = e.key()
        if k in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Home, Qt.Key.Key_End):
            i = self.index(self.current)
            n = len(self.options)
            j = {Qt.Key.Key_Left: max(0, i - 1), Qt.Key.Key_Right: min(n - 1, i + 1),
                 Qt.Key.Key_Home: 0, Qt.Key.Key_End: n - 1}[k]
            if j != i:
                self.set_current(self.options[j][0], emit=True)
            return
        super().keyPressEvent(e)

    def focusInEvent(self, e):
        self._kbd_focus = e.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)
        super().focusInEvent(e)
        self.update()

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self.update()

    def _on_anim(self, v):
        self._x = v
        self.update()

    def index(self, key):
        for i, o in enumerate(self.options):
            if o[0] == key:
                return i
        return 0

    def set_current(self, key: str, animate: bool = True, emit: bool = False) -> None:
        if key == self.current and self._x is not None:
            return
        old = self._rect(self.index(self.current))
        self.current = key
        new = self._rect(self.index(key))
        if animate and self._x is not None:
            self.anim.stop()
            self.anim.setStartValue(old)
            self.anim.setEndValue(new)
            self.anim.start()
        else:
            self._x = new
        self.update()
        self._sync_accessible()
        if emit:
            self.changed.emit(key)

    def mouseMoveEvent(self, e):
        h = -1
        for i in range(len(self.options)):
            if self._rect(i).contains(e.position()):
                h = i
        if h != self._hover:
            self._hover = h
            if 0 <= h and len(self.options[h]) > 3 and self.options[h][3]:
                self.setToolTip(self.options[h][3])
            self.update()

    def leaveEvent(self, e):
        self._hover = -1
        self.update()

    def mousePressEvent(self, e):
        for i, o in enumerate(self.options):
            if self._rect(i).contains(e.position()):
                self.set_current(o[0], emit=True)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor(T.LINE), 1))
        p.setBrush(QColor(T.BG2))
        p.drawPath(rr(r, 9))
        if self.hasFocus() and self._kbd_focus:
            p.setPen(QPen(T.qc(T.AGENT, 0.75), 1.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(rr(r, 9))
        if self._x is None:
            self._x = self._rect(self.index(self.current))
        hl = self._x if isinstance(self._x, QRectF) else self._rect(self.index(self.current))
        if 0 <= self._hover != self.index(self.current):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.qc(T.BG4, 0.5))
            p.drawPath(rr(self._rect(self._hover), 7))
        p.setPen(QPen(QColor(T.LINE2), 1))
        p.setBrush(QColor(T.BG4))
        p.drawPath(rr(hl, 7))
        f = T.font(12 if self.small else 12.5, 500)
        p.setFont(f)
        for i, o in enumerate(self.options):
            key, label = o[0], o[1]
            icon = o[2] if len(o) > 2 else None
            rect = self._rect(i)
            on = key == self.current
            col = QColor(T.TEXT if on else (T.TEXT2 if i == self._hover else T.TEXT3))
            x = rect.left() + (9 if not self.icon_only else (rect.width() - 15) / 2)
            if icon:
                icons.paint(p, icon, QRectF(x, rect.center().y() - 7.5, 15, 15), col, 1.7)
                x += 21
            if not self.icon_only:
                p.setPen(col)
                p.drawText(QRectF(x, rect.top(), rect.right() - x, rect.height()),
                           Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)


class Slider(QWidget):
    """Horizontal slider. ``values`` maps the integer position to a real value."""
    changed = pyqtSignal(float)

    def __init__(self, lo: float, hi: float, value: float, step: float = 0.01, fmt: Callable = None,
                 log: bool = False, parent=None, accent: str = T.AGENT, width: int = 0, show_value: bool = False):
        super().__init__(parent)
        self.lo, self.hi, self.step, self.log = lo, hi, step, log
        self.value = value
        self.fmt = fmt or (lambda v: f"{v:g}")
        self.accent = accent
        self.show_value = show_value
        self._drag = False
        self.hover = _Fade(self)
        self.setFixedHeight(22)
        self.setMinimumWidth(60)
        if width:
            self.setFixedWidth(width)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def _t(self, v):
        if self.log:
            return (math.log(max(v, 1e-12)) - math.log(self.lo)) / (math.log(self.hi) - math.log(self.lo))
        return (v - self.lo) / (self.hi - self.lo)

    def _v(self, t):
        t = max(0.0, min(1.0, t))
        if self.log:
            v = math.exp(math.log(self.lo) + t * (math.log(self.hi) - math.log(self.lo)))
        else:
            v = self.lo + t * (self.hi - self.lo)
        if self.step:
            v = round(v / self.step) * self.step
        return max(self.lo, min(self.hi, v))

    def set_value(self, v: float, emit: bool = False) -> None:
        v = max(self.lo, min(self.hi, v))
        if abs(v - self.value) < 1e-12:
            return
        self.value = v
        self.update()
        if emit:
            self.changed.emit(v)

    def _track(self) -> QRectF:
        extra = 64 if self.show_value else 0
        return QRectF(7, self.height() / 2 - 2, self.width() - 14 - extra, 4)

    def mousePressEvent(self, e):
        self._drag = True
        self._from(e.position().x())

    def mouseMoveEvent(self, e):
        if self._drag:
            self._from(e.position().x())

    def mouseReleaseEvent(self, e):
        self._drag = False

    def _from(self, x):
        tr = self._track()
        self.set_value(self._v((x - tr.left()) / tr.width()), emit=True)

    def wheelEvent(self, e):
        d = 1 if e.angleDelta().y() > 0 else -1
        self._nudge(d)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Right, Qt.Key.Key_Up):
            self._nudge(1)
        elif e.key() in (Qt.Key.Key_Left, Qt.Key.Key_Down):
            self._nudge(-1)
        else:
            super().keyPressEvent(e)

    def _nudge(self, d):
        t = self._t(self.value) + d * 0.02
        self.set_value(self._v(t), emit=True)

    def enterEvent(self, e):
        self.hover.to(1)

    def leaveEvent(self, e):
        self.hover.to(0)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        tr = self._track()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(T.BG4))
        p.drawRoundedRect(tr, 2, 2)
        t = max(0.0, min(1.0, self._t(self.value)))
        fill = QRectF(tr.left(), tr.top(), tr.width() * t, tr.height())
        p.setBrush(T.qc(self.accent, 0.85))
        p.drawRoundedRect(fill, 2, 2)
        x = tr.left() + tr.width() * t
        rad = 6 + 1.5 * self.hover.value
        p.setBrush(QColor(T.TEXT))
        p.setPen(QPen(QColor(T.BG0), 2))
        p.drawEllipse(QPointF(x, tr.center().y()), rad, rad)
        if self.hasFocus():
            p.setPen(QPen(T.qc(self.accent, 0.6), 1.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(x, tr.center().y()), rad + 3, rad + 3)
        if self.show_value:
            p.setPen(QColor(T.TEXT2))
            p.setFont(T.font(12, 500, True))
            p.drawText(QRectF(tr.right() + 14, 0, 56, self.height()),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.fmt(self.value))


class Toggle(QAbstractButton):
    def __init__(self, checked: bool = False, parent=None, accent: str = T.AGENT):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.accent = accent
        self.knob = _Fade(self, 160)
        self.knob.value = 1.0 if checked else 0.0
        self.toggled.connect(lambda on: self.knob.to(1.0 if on else 0.0))
        self.setFixedSize(34, 20)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        k = self.knob.value
        r = QRectF(1, 2, 32, 16)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(T.mix(T.BG4, T.qc(self.accent, 0.85), k))
        p.drawRoundedRect(r, 8, 8)
        p.setBrush(QColor(T.TEXT))
        p.drawEllipse(QPointF(r.left() + 8 + 16 * k, r.center().y()), 6, 6)


def label(text: str, size: float = 13, color: str = T.TEXT, weight: int = 400, mono: bool = False,
          wrap: bool = False, parent=None, selectable: bool = False) -> QLabel:
    lab = QLabel(text, parent)
    lab.setFont(T.font(size, weight, mono))
    lab.setStyleSheet(f"color: {color}; background: transparent;")
    lab.setWordWrap(wrap)
    if selectable:
        lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return lab


class SectionTitle(QWidget):
    def __init__(self, text: str, right: Optional[QWidget] = None, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        lab = label(text.upper(), 10.5, T.TEXT3, 600)
        lab.setFont(T.font(10.5, 600, spacing=0.9))
        lay.addWidget(lab)
        lay.addStretch(1)
        if right is not None:
            lay.addWidget(right)
        self.setFixedHeight(22)


class Divider(QFrame):
    def __init__(self, vertical: bool = False, parent=None):
        super().__init__(parent)
        if vertical:
            self.setFixedWidth(1)
        else:
            self.setFixedHeight(1)
        self.setStyleSheet(f"background: {T.LINE};")


class Card(QFrame):
    def __init__(self, parent=None, padding: int = 14, radius: int = 12, bg: str = T.BG2):
        super().__init__(parent)
        self.bg = bg
        self.radius = radius
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(padding, padding, padding, padding)
        self.lay.setSpacing(8)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor(T.LINE), 1))
        p.setBrush(QColor(self.bg))
        p.drawPath(rr(r, self.radius))


class Stat(QWidget):
    """A label above a monospace value, with optional colour and sub-text."""

    def __init__(self, title: str, value: str = "–", tip: str = "", parent=None, big: bool = False):
        super().__init__(parent)
        self.title = title
        self.value = value
        self.sub = ""
        self.color = T.TEXT
        self.big = big
        self.bar: Optional[float] = None
        self.bar_color = T.AGENT
        if tip:
            self.setToolTip(tip)
        self.setMinimumHeight(48 if big else 40)

    def set(self, value: str, color: str = T.TEXT, sub: str = "", bar: Optional[float] = None,
            bar_color: Optional[str] = None) -> None:
        if (value, color, sub, bar) == (self.value, self.color, self.sub, self.bar):
            return
        self.value, self.color, self.sub, self.bar = value, color, sub, bar
        if bar_color:
            self.bar_color = bar_color
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setFont(T.font(11, 500))
        p.setPen(QColor(T.TEXT3))
        p.drawText(QRectF(0, 0, self.width(), 16), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self.title)
        p.setFont(T.font(17 if self.big else 14.5, 500, mono=True))
        p.setPen(QColor(self.color))
        vr = QRectF(0, 16, self.width(), 24 if self.big else 21)
        p.drawText(vr, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.value)
        if self.sub:
            fm = QFontMetricsF(T.font(17 if self.big else 14.5, 500, mono=True))
            x = fm.horizontalAdvance(self.value) + 6
            p.setFont(T.font(11, 400))
            p.setPen(QColor(T.TEXT3))
            p.drawText(QRectF(x, 16, self.width() - x, vr.height()),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.sub)
        if self.bar is not None:
            y = self.height() - 4
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(T.BG4))
            p.drawRoundedRect(QRectF(0, y, self.width(), 3), 1.5, 1.5)
            p.setBrush(QColor(self.bar_color))
            p.drawRoundedRect(QRectF(0, y, self.width() * max(0.0, min(1.0, self.bar)), 3), 1.5, 1.5)


class Chip(QWidget):
    def __init__(self, text: str, color: str = T.TEXT2, parent=None, dot: bool = False, bg_alpha: float = 0.1):
        super().__init__(parent)
        self.text = text
        self.color = color
        self.dot = dot
        self.bg_alpha = bg_alpha
        self.pulse = 0.0
        self._fit()

    def set(self, text: str, color: Optional[str] = None) -> None:
        self.text = text
        if color:
            self.color = color
        self._fit()
        self.update()

    def _fit(self):
        fm = QFontMetricsF(T.font(11.5, 500))
        self.setFixedSize(int(fm.horizontalAdvance(self.text) + (26 if self.dot else 16)), 22)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(T.qc(self.color, 0.28), 1))
        p.setBrush(T.qc(self.color, self.bg_alpha))
        p.drawPath(rr(r, 11))
        x = 8
        if self.dot:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(self.color))
            p.drawEllipse(QPointF(12, r.center().y()), 3.2, 3.2)
            x = 20
        p.setPen(QColor(self.color))
        p.setFont(T.font(11.5, 500))
        p.drawText(QRectF(x, 0, r.width() - x, r.height()), Qt.AlignmentFlag.AlignVCenter, self.text)


class Toast(QWidget):
    """Transient message at the top of the window."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.text = ""
        self.level = "info"
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.eff = QGraphicsOpacityEffect(self)
        self.eff.setOpacity(0.0)
        self.setGraphicsEffect(self.eff)
        self.anim = QPropertyAnimation(self.eff, b"opacity", self)
        self.anim.setDuration(220)
        self.hide_timer = QTimer(self)
        self.hide_timer.setSingleShot(True)
        self.hide_timer.timeout.connect(self._fade_out)
        self.hide()

    def show_message(self, level: str, text: str, ms: int = 3800) -> None:
        self.text, self.level = text, level
        fm = QFontMetricsF(T.font(13, 500))
        w = min(self.parent().width() - 80, fm.horizontalAdvance(text) + 56)
        lines = 1 if fm.horizontalAdvance(text) + 56 <= w else 2
        self.resize(int(w), 40 if lines == 1 else 58)
        self.move(int((self.parent().width() - w) / 2), 58)
        self.show()
        self.raise_()
        self.anim.stop()
        self.anim.setStartValue(self.eff.opacity())
        self.anim.setEndValue(1.0)
        self.anim.start()
        self.hide_timer.start(ms + len(text) * 20)

    def _fade_out(self):
        self.anim.stop()
        self.anim.setStartValue(self.eff.opacity())
        self.anim.setEndValue(0.0)
        self.anim.start()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        col = {"warn": T.AMBER, "error": T.CORAL, "ok": T.MINT}.get(self.level, T.AGENT)
        p.setPen(QPen(QColor(T.LINE2), 1))
        p.setBrush(QColor(T.BG3))
        p.drawPath(rr(r, 10))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(col))
        p.drawEllipse(QPointF(20, r.center().y()), 4, 4)
        p.setPen(QColor(T.TEXT))
        p.setFont(T.font(13, 500))
        p.drawText(QRectF(34, 0, r.width() - 46, r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap, self.text)


def hbox(*widgets, spacing: int = 8, margins=(0, 0, 0, 0), stretch_at: Optional[int] = None) -> QHBoxLayout:
    lay = QHBoxLayout()
    lay.setContentsMargins(*margins)
    lay.setSpacing(spacing)
    for i, w in enumerate(widgets):
        if w is None:
            lay.addStretch(1)
        elif isinstance(w, int):
            lay.addSpacing(w)
        else:
            lay.addWidget(w)
    return lay


def vbox(*widgets, spacing: int = 8, margins=(0, 0, 0, 0)) -> QVBoxLayout:
    lay = QVBoxLayout()
    lay.setContentsMargins(*margins)
    lay.setSpacing(spacing)
    for w in widgets:
        if w is None:
            lay.addStretch(1)
        elif isinstance(w, int):
            lay.addSpacing(w)
        elif isinstance(w, (QHBoxLayout, QVBoxLayout)):
            lay.addLayout(w)
        else:
            lay.addWidget(w)
    return lay
