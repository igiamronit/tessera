"""Draw one key from a spec (see game.Game.specs) with QPainter.

Everything is laid out on the keypad's 118 x 118 key and scaled for the
bigger copy in the window. Moles use a 100 x 100 design box placed so its
y = 95 line sits on the hole's centre line; the hole's front edge hides the rest.
"""

from __future__ import annotations

import functools
import math

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (QBrush, QColor, QFont, QFontMetricsF, QImage, QLinearGradient, QPainter,
                         QPainterPath, QPen, QPolygonF, QRadialGradient)

K = 118.0
HOLE_X, HOLE_Y = 59.0, 86.0
MOLE_SCALE = .7
FUR = {"mole": ("#8a5634", "#6a3d22", "#dba574", "#b07a52"),
       "gold": ("#f2b318", "#c98a00", "#ffe591", "#ffd660")}
TUFTS = (((14, 20), (98, 30), (22, 108), (98, 104), (60, 12)),
         ((30, 14), (90, 18), (12, 62), (106, 66), (14, 104)),
         ((18, 34), (80, 10), (106, 100), (10, 96), (104, 40)))


def C(hex_or_rgb, alpha=255) -> QColor:
    c = QColor(hex_or_rgb)
    c.setAlpha(alpha)
    return c


def _font(px: float, weight=QFont.Weight.Black) -> QFont:
    f = QFont("Noto Sans")
    f.setPixelSize(max(6, round(px)))
    f.setWeight(weight)
    return f


def _star(cx, cy, r, turn=0.0) -> QPolygonF:
    pts = []
    for k in range(10):
        a = -math.pi / 2 + k * math.pi / 5 + turn
        rr = r if k % 2 == 0 else r * .45
        pts.append(QPointF(cx + rr * math.cos(a), cy + rr * math.sin(a)))
    return QPolygonF(pts)


def _ellipse(p, cx, cy, rx, ry, brush, pen=Qt.PenStyle.NoPen):
    p.setPen(pen)
    p.setBrush(brush)
    p.drawEllipse(QPointF(cx, cy), rx, ry)


# ----------------------------------------------------------------------
# characters (in the 100 x 100 design box)

def _mole(p: QPainter, kind: str, face: str):
    fur, fur2, belly, hi = (C(c) for c in FUR["gold" if kind == "gold" else "mole"])
    if face == "squash":
        p.translate(50, 95)
        p.scale(1.2, .72)
        p.translate(-50, -95)
    for x in (22, 78):
        _ellipse(p, x, 34, 9, 9, fur2)
        _ellipse(p, x, 34, 4.5, 4.5, C("#f29bb0"))
    body = QPainterPath(QPointF(12, 106))
    body.cubicTo(12, 46, 28, 14, 50, 14)
    body.cubicTo(72, 14, 88, 46, 88, 106)
    body.closeSubpath()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(fur)
    p.drawPath(body)
    shade = QPainterPath(QPointF(64, 18))
    shade.cubicTo(80, 28, 88, 56, 88, 106)
    shade.lineTo(72, 106)
    shade.cubicTo(76, 64, 72, 34, 64, 18)
    p.setBrush(C(fur2.name(), 140))
    p.drawPath(shade)
    edge = QPainterPath(QPointF(22, 70))
    edge.cubicTo(22, 46, 30, 28, 42, 20)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(C(hi.name(), 190), 4, cap=Qt.PenCapStyle.RoundCap))
    p.drawPath(edge)
    _ellipse(p, 50, 86, 24, 22, belly)
    if kind == "gold":
        crown = QPolygonF([QPointF(*xy) for xy in ((35, 17), (37, 1), (44.5, 9.5), (50, -1), (55.5, 9.5), (63, 1), (65, 17))])
        p.setPen(QPen(C("#b07800"), 2, join=Qt.PenJoinStyle.RoundJoin))
        p.setBrush(C("#ffd23f"))
        p.drawPolygon(crown)
        _ellipse(p, 50, 11, 3, 3, C("#ff5a36"))
    ink = C("#1d0f06")
    pen = QPen(ink, 3.6, cap=Qt.PenCapStyle.RoundCap, join=Qt.PenJoinStyle.RoundJoin)
    if face == "dizzy":
        p.setPen(pen)
        for x in (39, 61):
            p.drawLine(QPointF(x - 5, 35), QPointF(x + 5, 45))
            p.drawLine(QPointF(x + 5, 35), QPointF(x - 5, 45))
    elif face == "squash":
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPolyline(QPolygonF([QPointF(34, 35), QPointF(43, 40), QPointF(34, 45)]))
        p.drawPolyline(QPolygonF([QPointF(66, 35), QPointF(57, 40), QPointF(66, 45)]))
    elif face == "taunt":
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for x in (39, 61):
            arc = QPainterPath(QPointF(x - 6, 43))
            arc.quadTo(x, 33, x + 6, 43)
            p.drawPath(arc)
    else:
        dx = -1.6 if face == "look0" else 1.6
        for x in (39, 61):
            _ellipse(p, x + dx, 40, 5.5, 7, ink)
            _ellipse(p, x + dx + 2, 37, 2, 2, C("#ffffff"))
    for x in (28, 72):
        _ellipse(p, x, 54, 5, 5, C("#ff8fa8", 130))
    _ellipse(p, 50, 57, 15, 11, C("#f1cfa8"))
    _ellipse(p, 50, 51, 7, 5.5, C("#ff7aa0"))
    _ellipse(p, 48, 49.5, 2.4, 1.5, C("#ffffff", 180))
    p.setPen(QPen(C("#d8c3a8"), 1))
    p.setBrush(C("#ffffff"))
    p.drawRoundedRect(QRectF(45.5, 60, 9, 8), 2, 2)
    p.drawLine(QPointF(50, 60), QPointF(50, 68))
    if face == "taunt":
        _ellipse(p, 50, 72, 5, 6, C("#ff5f87"))
    p.setPen(QPen(C("#3a2212", 150), 1.4, cap=Qt.PenCapStyle.RoundCap))
    for a, b in (((36, 55), (21, 52)), ((36, 59), (21, 61)), ((64, 55), (79, 52)), ((64, 59), (79, 61))):
        p.drawLine(QPointF(*a), QPointF(*b))
    for x in (32, 68):
        _ellipse(p, x, 92, 10, 7, C("#f6b3c2"))
    p.setPen(QPen(C("#d98aa0"), 1.6, cap=Qt.PenCapStyle.RoundCap))
    for x in (-5, 0, 5):
        p.drawLine(QPointF(32 + x, 88), QPointF(32 + x, 93))
        p.drawLine(QPointF(68 + x, 88), QPointF(68 + x, 93))


def _bomb(p: QPainter, face: str):
    fuse = QPainterPath(QPointF(56, 30))
    fuse.cubicTo(60, 14, 70, 8, 74, 14)
    p.setPen(QPen(C("#8a6a44"), 4, cap=Qt.PenCapStyle.RoundCap))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(fuse)
    p.save()
    p.translate(50, 30)
    p.rotate(20)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(C("#4a4f59"))
    p.drawRoundedRect(QRectF(-9, -6, 18, 12), 3, 3)
    p.restore()
    g = QRadialGradient(QPointF(38, 50), 48)
    g.setColorAt(0, C("#5a616e"))
    g.setColorAt(.55, C("#2b2f37"))
    g.setColorAt(1, C("#15171c"))
    _ellipse(p, 50, 64, 34, 34, QBrush(g))
    p.save()
    p.translate(36, 48)
    p.rotate(-35)
    _ellipse(p, 0, 0, 9, 5.5, C("#8a92a0", 150))
    p.restore()
    red = C("#ff5a36")
    p.setPen(QPen(red, 3.5, cap=Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(36, 61), QPointF(45, 66))
    p.drawLine(QPointF(64, 61), QPointF(55, 66))
    _ellipse(p, 41, 71, 3.5, 3.5, red)
    _ellipse(p, 59, 71, 3.5, 3.5, red)
    frown = QPainterPath(QPointF(41, 84))
    frown.quadTo(50, 78, 59, 84)
    p.setPen(QPen(red, 3, cap=Qt.PenCapStyle.RoundCap))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(frown)
    big = face == "spark1"
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(C("#ffc21a"))
    p.drawPolygon(_star(74, 13, 11 if big else 8, .4 if big else 0))
    _ellipse(p, 74, 13, 3.2, 3.2, C("#ffffff"))


# ----------------------------------------------------------------------
# effects and overlays (key coordinates)

def _fx(p: QPainter, fx: str):
    if fx == "burst":
        p.setPen(QPen(C("#ffffff"), 4, cap=Qt.PenCapStyle.RoundCap))
        for k in range(8):
            a = k * math.pi / 4 + .2
            p.drawLine(QPointF(59 + 34 * math.cos(a), 46 + 30 * math.sin(a)),
                       QPointF(59 + 52 * math.cos(a), 46 + 46 * math.sin(a)))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(C("#ffd84a"))
        for k in range(4):
            a = k * math.pi / 2 + .9
            p.drawPolygon(_star(59 + 44 * math.cos(a), 46 + 38 * math.sin(a), 6))
    elif fx.startswith("stars"):
        turn = .55 if fx == "stars1" else 0
        p.setPen(QPen(C("#b07800"), 1.2))
        p.setBrush(C("#ffd23f"))
        for k in range(3):
            a = turn + k * math.tau / 3
            p.drawPolygon(_star(59 + 30 * math.cos(a), 24 + 7 * math.sin(a), 7.5, a))
    elif fx == "boom0":
        g = QRadialGradient(QPointF(59, 62), 54)
        g.setColorAt(0, C("#ffffff"))
        g.setColorAt(.45, C("#fff2a8"))
        g.setColorAt(1, C("#ffb020", 0))
        _ellipse(p, 59, 62, 54, 54, QBrush(g))
    elif fx == "boom1":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(C("#ff5a36"))
        p.drawPolygon(_star(59, 60, 56, .3))
        p.setBrush(C("#ffb020"))
        p.drawPolygon(_star(59, 60, 40, .9))
        _ellipse(p, 59, 60, 18, 18, C("#fff2a8"))
    elif fx == "boom2":
        for x, y, r in ((44, 62, 20), (70, 56, 22), (58, 40, 17), (60, 72, 18)):
            _ellipse(p, x, y, r, r, C("#5d626c", 215))
        for x, y in ((32, 40), (88, 36), (92, 80), (26, 84)):
            _ellipse(p, x, y, 4, 4, C("#ff8a3d"))
    elif fx.startswith("dust"):
        big = fx == "dust1"
        a = 150 if big else 220
        for x, y, r in ((40, 78, 8), (59, 72, 10), (78, 78, 8), (50, 66, 6), (70, 66, 6)):
            rr = r * (1.4 if big else 1)
            _ellipse(p, x + (x - 59) * (.4 if big else 0), y - (6 if big else 0), rr, rr, C("#a5845b", a))


def _outlined(p: QPainter, text: str, rect: QRectF, font: QFont, fill: QColor, line: QColor, width: float):
    fm = QFontMetricsF(font)
    w = fm.horizontalAdvance(text)
    x = rect.center().x() - w / 2
    y = rect.center().y() + (fm.ascent() - fm.descent()) / 2
    path = QPainterPath()
    path.addText(QPointF(x, y), font, text)
    if width > 0:
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(line, width, join=Qt.PenJoinStyle.RoundJoin))
        p.drawPath(path)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(fill)
    p.drawPath(path)


def _ground(p: QPainter, var: int):
    g = QLinearGradient(0, 0, 0, K)
    g.setColorAt(0, C("#6cc44c"))
    g.setColorAt(1, C("#3f9530"))
    p.fillRect(QRectF(0, 0, K, K), g)
    _tufts(p, var)


def _tufts(p: QPainter, var: int):
    p.setPen(QPen(C("#93df66"), 2, cap=Qt.PenCapStyle.RoundCap))
    for x, y in TUFTS[var % 3]:
        p.drawLine(QPointF(x, y), QPointF(x - 4, y - 7))
        p.drawLine(QPointF(x, y), QPointF(x, y - 9))
        p.drawLine(QPointF(x, y), QPointF(x + 4, y - 7))


def _hole(p: QPainter):
    _ellipse(p, HOLE_X, HOLE_Y + 3, 50, 19, C("#5e351b"))
    _ellipse(p, HOLE_X, HOLE_Y, 50, 19, C("#7a4a28"))
    g = QRadialGradient(QPointF(HOLE_X, HOLE_Y - 5), 46)
    g.setColorAt(0, C("#0d0602"))
    g.setColorAt(.7, C("#26150a"))
    g.setColorAt(1, C("#4a2b15"))
    _ellipse(p, HOLE_X, HOLE_Y, 43, 14, QBrush(g))


def _character(p: QPainter, kind: str, vis: int, face: str):
    if not kind or not vis:
        return
    p.save()
    p.setClipRect(QRectF(0, 0, K, HOLE_Y))
    p.translate(HOLE_X - 50 * MOLE_SCALE, HOLE_Y - 95 * MOLE_SCALE + (1 - vis / 100) * 72)
    p.scale(MOLE_SCALE, MOLE_SCALE)
    if kind == "bomb":
        _bomb(p, face)
    else:
        _mole(p, kind, face)
    p.restore()


def _field(p, kind, vis, face, fx, text, bar, low, tint, var):
    _ground(p, var)
    _hole(p)
    if fx.startswith("dust"):
        _fx(p, fx)
    _character(p, kind, vis, face)
    if fx and not fx.startswith("dust"):
        _fx(p, fx)
    if text:
        bad = text.startswith("-")
        fill = C("#ffffff") if bad else C("#ffd23f") if kind == "gold" else C("#ffffff")
        line = C("#b0200b") if bad else C("#3a2212")
        _outlined(p, text, QRectF(0, 0, K, 30), _font(26 if len(text) < 5 else 22), fill, line, 5)
    if bar < 24 or low:
        p.fillRect(QRectF(0, K - 6, K, 6), C("#000000", 90))
        p.fillRect(QRectF(0, K - 6, K * bar / 24, 6), C("#ff5a36" if low else "#a6f07a"))
    if tint:
        p.fillRect(QRectF(0, 0, K, K), C("#ff2814", 110) if tint == "red" else C("#000000", 140))


def _fit(text: str, width: float, start: float, least: float = 12) -> QFont:
    px = start
    while px > least:
        f = _font(px)
        if QFontMetricsF(f).horizontalAdvance(text) <= width:
            return f
        px -= 2
    return _font(least)


def _card(p, top, big, bottom, bg, fg):
    p.fillRect(QRectF(0, 0, K, K), C(bg))
    ink = C(fg)
    soft = C(fg, 205)
    shadow = C("#6b3d1f") if C(bg).lightness() > 140 and C(fg).lightness() > 200 else None
    if top:
        p.setFont(_font(16, QFont.Weight.Bold))
        p.setPen(soft)
        p.drawText(QRectF(4, 6, K - 8, 24), Qt.AlignmentFlag.AlignCenter, top)
    if big:
        f = _fit(big, K - 24, 46 if len(big) <= 3 else 36)
        rect = QRectF(0, 18 if top else 10, K, K - (40 if top or bottom else 20))
        if not top and bottom:
            rect = QRectF(0, 8, K, K - 40)
        if shadow is not None:
            _outlined(p, big, rect.translated(0, 3), f, shadow, shadow, 0)
        _outlined(p, big, rect, f, ink, ink, 0)
    if bottom:
        p.setFont(_font(15, QFont.Weight.Bold))
        p.setPen(soft)
        p.drawText(QRectF(4, K - 32, K - 8, 24), Qt.AlignmentFlag.AlignCenter, bottom)


def _mascot(p, face):
    g = QLinearGradient(0, 0, 0, K)
    g.setColorAt(0, C("#5fb8ea"))
    g.setColorAt(1, C("#c9ecff"))
    p.fillRect(QRectF(0, 0, K, K), g)
    _ellipse(p, 98, 18, 10, 10, C("#ffd84a"))
    _ellipse(p, 98, 18, 15, 15, C("#ffe680", 70))
    hill = QLinearGradient(0, 58, 0, K)
    hill.setColorAt(0, C("#6cc44c"))
    hill.setColorAt(1, C("#3f9530"))
    _ellipse(p, 59, 150, 112, 92, QBrush(hill))
    _hole(p)
    _character(p, "gold", 100, face)


@functools.lru_cache(maxsize=600)
def render(spec: tuple, size: int = 118) -> QImage:
    img = QImage(size, size, QImage.Format.Format_RGB32)
    img.fill(QColor("#000000"))
    p = QPainter(img)
    try:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.scale(size / K, size / K)
        kind = spec[0]
        if kind == "field":
            _field(p, *spec[1:])
        elif kind == "card":
            _card(p, *spec[1:])
        elif kind == "mascot":
            _mascot(p, *spec[1:])
    finally:
        p.end()
    return img
