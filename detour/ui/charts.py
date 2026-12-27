"""Line charts with confidence bands, drawn in the house style."""

from __future__ import annotations

import math
from typing import Optional

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QSizePolicy, QWidget

from . import theme as T


def nice_ticks(lo: float, hi: float, n: int = 4) -> list[float]:
    if hi - lo < 1e-12:
        hi = lo + 1
    raw = (hi - lo) / n
    mag = 10 ** math.floor(math.log10(raw))
    step = min((s * mag for s in (1, 2, 2.5, 5, 10)), key=lambda s: abs(s - raw))
    start = math.ceil(lo / step) * step
    out = []
    v = start
    while v <= hi + 1e-9:
        out.append(round(v, 10))
        v += step
    return out


def _fmt(v: float) -> str:
    a = abs(v)
    if a >= 1000:
        return f"{v / 1000:.1f}k"
    if a >= 100 or v == int(v):
        return f"{v:.0f}"
    if a >= 1:
        return f"{v:.1f}"
    return f"{v:.2f}"


class LineChart(QWidget):
    def __init__(self, title: str = "", parent=None, height: int = 160):
        super().__init__(parent)
        self.title = title
        self.series: list = []        # dicts: name, color, ys, ci (optional), dashed
        self.markers: list = []       # (x, label)
        self.ylim: Optional[tuple] = None
        self.xlabel = "episode"
        self.hline: Optional[tuple] = None   # (y, label)
        self.hover_x: Optional[int] = None
        self.setMouseTracking(True)
        self.setMinimumHeight(height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.empty_text = "No data yet"

    def set_series(self, series: list, markers=None, ylim=None, hline=None) -> None:
        self.series = series
        self.markers = markers or []
        self.ylim = ylim
        self.hline = hline
        self.update()

    def _plot(self) -> QRectF:
        top = 44 if len(self.series) > 1 else 26
        return QRectF(40, top, self.width() - 52, self.height() - top - 22)

    def _range(self):
        xs = max((len(s["ys"]) for s in self.series), default=0)
        if self.ylim:
            lo, hi = self.ylim
        else:
            vals = []
            for s in self.series:
                ci = s.get("ci")
                for i, y in enumerate(s["ys"]):
                    if y != y:
                        continue
                    h = ci[i] if ci else 0.0
                    vals += [y - h, y + h]
            if self.hline:
                vals.append(self.hline[0])
            if not vals:
                return xs, 0.0, 1.0
            lo, hi = min(vals), max(vals)
            pad = (hi - lo) * 0.08 or 0.5
            lo, hi = lo - pad, hi + pad
        return xs, lo, hi

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setFont(T.font(11.5, 600))
        p.setPen(QColor(T.TEXT2))
        p.drawText(QRectF(0, 0, self.width(), 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.title)
        # legend (own row, under the title, only when there is more than one series)
        if len(self.series) > 1:
            x = 0.0
            p.setFont(T.font(10.5, 500))
            for s in self.series:
                w = p.fontMetrics().horizontalAdvance(s["name"])
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(s["color"]))
                p.drawRoundedRect(QRectF(x, 25, 9, 9), 2, 2)
                p.setPen(QColor(T.TEXT3))
                p.drawText(QRectF(x + 13, 19, w + 6, 20), Qt.AlignmentFlag.AlignVCenter, s["name"])
                x += w + 30
        plot = self._plot()
        n, lo, hi = self._range()
        if n < 2:
            p.setPen(QColor(T.TEXT4))
            p.setFont(T.font(12))
            p.drawText(plot, Qt.AlignmentFlag.AlignCenter, self.empty_text)
            return
        def X(i):
            return plot.left() + plot.width() * i / max(1, n - 1)
        def Y(v):
            return plot.bottom() - plot.height() * (v - lo) / (hi - lo)
        p.setFont(T.font(10, 400, True))
        for t in nice_ticks(lo, hi, 3):
            y = Y(t)
            p.setPen(QPen(QColor(T.LINE), 1))
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            p.setPen(QColor(T.TEXT4))
            p.drawText(QRectF(0, y - 8, 34, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, _fmt(t))
        for t in nice_ticks(0, n - 1, 4):
            if t > n - 1:
                continue
            p.setPen(QColor(T.TEXT4))
            p.drawText(QRectF(X(t) - 30, plot.bottom() + 4, 60, 14), Qt.AlignmentFlag.AlignHCenter, _fmt(t))
        if lo < 0 < hi:
            p.setPen(QPen(QColor(T.LINE2), 1))
            p.drawLine(QPointF(plot.left(), Y(0)), QPointF(plot.right(), Y(0)))
        if self.hline:
            yv, lab = self.hline
            pen = QPen(T.qc(T.WHITE, 0.35), 1, Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.drawLine(QPointF(plot.left(), Y(yv)), QPointF(plot.right(), Y(yv)))
            p.setPen(QColor(T.TEXT3))
            p.drawText(QRectF(plot.right() - 160, Y(yv) - 16, 158, 14), Qt.AlignmentFlag.AlignRight, lab)
        for mx, lab in self.markers:
            if 0 <= mx < n:
                p.setPen(QPen(T.qc(T.AMBER, 0.6), 1, Qt.PenStyle.DashLine))
                p.drawLine(QPointF(X(mx), plot.top()), QPointF(X(mx), plot.bottom()))
                p.setPen(QColor(T.AMBER))
                p.setFont(T.font(10, 500))
                p.drawText(QRectF(X(mx) + 4, plot.top() - 2, 120, 14), Qt.AlignmentFlag.AlignLeft, lab)
        p.save()
        p.setClipRect(plot.adjusted(-2, -2, 2, 2))
        step = max(1, n // 900)
        for s in self.series:
            ys = s["ys"]
            col = QColor(s["color"])
            ci = s.get("ci")
            if ci:
                band = QPainterPath()
                idx = list(range(0, len(ys), step))
                band.moveTo(X(idx[0]), Y(ys[idx[0]] + ci[idx[0]]))
                for i in idx[1:]:
                    band.lineTo(X(i), Y(ys[i] + ci[i]))
                for i in reversed(idx):
                    band.lineTo(X(i), Y(ys[i] - ci[i]))
                band.closeSubpath()
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(T.qc(col, 0.16))
                p.drawPath(band)
            path = QPainterPath()
            first = True
            for i in range(0, len(ys), step):
                y = ys[i]
                if y != y:
                    first = True
                    continue
                if first:
                    path.moveTo(X(i), Y(y))
                    first = False
                else:
                    path.lineTo(X(i), Y(y))
            pen = QPen(col, s.get("width", 1.8))
            if s.get("dashed"):
                pen.setStyle(Qt.PenStyle.DashLine)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
        p.restore()
        if self.hover_x is not None and 0 <= self.hover_x < n:
            hx = X(self.hover_x)
            p.setPen(QPen(T.qc(T.WHITE, 0.25), 1))
            p.drawLine(QPointF(hx, plot.top()), QPointF(hx, plot.bottom()))
            lines = [f"{self.xlabel} {self.hover_x}"]
            for s in self.series:
                if self.hover_x < len(s["ys"]):
                    v = s["ys"][self.hover_x]
                    ci = s.get("ci")
                    lines.append(f"{s['name']}: {v:+.3f}" + (f" ± {ci[self.hover_x]:.3f}" if ci else ""))
            p.setFont(T.font(10.5, 500, True))
            w = max(p.fontMetrics().horizontalAdvance(l) for l in lines) + 16
            h = 16 * len(lines) + 8
            bx = hx + 10 if hx + 10 + w < self.width() else hx - 10 - w
            box = QRectF(bx, plot.top() + 4, w, h)
            p.setPen(QPen(QColor(T.LINE2), 1))
            p.setBrush(QColor(T.BG3))
            p.drawRoundedRect(box, 6, 6)
            for i, l in enumerate(lines):
                p.setPen(QColor(T.TEXT if i == 0 else (self.series[i - 1]["color"] if i - 1 < len(self.series) else T.TEXT2)))
                p.drawText(QRectF(box.left() + 8, box.top() + 4 + 16 * i, w - 12, 16), Qt.AlignmentFlag.AlignVCenter, l)

    def mouseMoveEvent(self, e):
        plot = self._plot()
        n, _, _ = self._range()
        if n < 2 or not plot.adjusted(-4, -4, 4, 4).contains(e.position()):
            if self.hover_x is not None:
                self.hover_x = None
                self.update()
            return
        i = int(round((e.position().x() - plot.left()) / plot.width() * (n - 1)))
        if i != self.hover_x:
            self.hover_x = max(0, min(n - 1, i))
            self.update()

    def leaveEvent(self, e):
        self.hover_x = None
        self.update()
