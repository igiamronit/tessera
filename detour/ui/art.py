"""Original artwork: the cells, DOT the cat, and the data overlays.

Everything is drawn with QPainter at any size, so the same code renders
the desktop World view, the desktop Hardware view and the keypad's
118×118 LCD tiles. ``lcd=True`` raises contrast and drops detail that would
turn to mush at that resolution.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Optional

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (QBrush, QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen,
                         QPolygonF, QRadialGradient)

from ..core.world import (ACTIONS, BONUS, CONVEYOR, DELTA, DOWN, FLOOR, GOAL, ICE, LAVA, LEFT, MUD,
                          PENALTY, RIGHT, UP, WALL)
from . import theme as T

TAU = math.tau


def _pen(color, w=1.0, cap=Qt.PenCapStyle.RoundCap):
    return QPen(QColor(color), w, Qt.PenStyle.SolidLine, cap, Qt.PenJoinStyle.RoundJoin)


def rounded(rect: QRectF, r: float) -> QPainterPath:
    p = QPainterPath()
    p.addRoundedRect(rect, r, r)
    return p


def fmt(v: float, digits: int = 2) -> str:
    if v != v:
        return "–"
    s = f"{v:+.{digits}f}"
    if s in (f"+{0:.{digits}f}", f"-{0:.{digits}f}"):
        return f"{0:.{digits}f}"
    return s.replace("-", "−")


def fmt_short(v: float) -> str:
    """Compact signed number for tiny spaces: +.43, −1.2, 12."""
    if v != v:
        return "–"
    a = abs(v)
    if round(a, 2) >= 10:
        s = f"{a:.0f}"
    elif round(a, 2) >= 1:
        s = f"{a:.1f}"
    else:
        s = f"{a:.2f}"[1:]
        if s == ".00":
            return "0"
    return ("−" if v < 0 else "+") + s


# ---------------------------------------------------------------------------
# Procedural textures (seeded per cell so they never flicker)
# ---------------------------------------------------------------------------

@lru_cache(maxsize=256)
def _cracks(seed: int) -> tuple:
    rng = random.Random(seed * 7919 + 3)
    lines = []
    for _ in range(4):
        x, y = rng.uniform(0.15, 0.85), rng.uniform(0.15, 0.85)
        pts = [(x, y)]
        ang = rng.uniform(0, TAU)
        for _ in range(rng.randint(3, 5)):
            ang += rng.uniform(-0.9, 0.9)
            step = rng.uniform(0.08, 0.17)
            x = min(0.97, max(0.03, x + math.cos(ang) * step))
            y = min(0.97, max(0.03, y + math.sin(ang) * step))
            pts.append((x, y))
        lines.append(tuple(pts))
    return tuple(lines)


@lru_cache(maxsize=256)
def _speckles(seed: int, n: int = 14) -> tuple:
    rng = random.Random(seed * 104729 + 11)
    return tuple((rng.random(), rng.random(), rng.random()) for _ in range(n))


# ---------------------------------------------------------------------------
# Cells
# ---------------------------------------------------------------------------

def draw_floor(p: QPainter, r: QRectF, s: int, lcd: bool, tint: Optional[QColor] = None) -> None:
    rad = r.width() * 0.1
    base = QColor("#171A1E" if lcd else "#13161A")
    if tint is not None:
        base = T.mix(base, tint, 0.18)
    g = QLinearGradient(r.topLeft(), r.bottomRight())
    g.setColorAt(0, base.lighter(118))
    g.setColorAt(1, base)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(g))
    p.drawPath(rounded(r, rad))
    # bevel
    p.setPen(_pen("#22272D" if not lcd else "#262B31", max(1.0, r.width() * 0.012)))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(rounded(r.adjusted(0.5, 0.5, -0.5, -0.5), rad))
    # micro grid dots
    if r.width() > 40:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 10 if not lcd else 14))
        d = r.width() / 5
        dot = max(0.8, r.width() * 0.008)
        for i in range(1, 5):
            for j in range(1, 5):
                p.drawEllipse(QPointF(r.left() + i * d, r.top() + j * d), dot, dot)


def draw_start(p, r: QRectF, t: float, lcd: bool) -> None:
    c = r.center()
    w = r.width()
    pulse = 0.5 + 0.5 * math.sin(t * 1.6)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(_pen("#2A3037", max(1.2, w * 0.022)))
    p.drawEllipse(c, w * 0.34, w * 0.34)
    col = T.qc(T.AGENT, 0.28 + 0.18 * pulse if not lcd else 0.5)
    p.setPen(_pen(col, max(1.0, w * 0.014)))
    p.drawEllipse(c, w * 0.26, w * 0.26)
    # ticks
    p.setPen(_pen(T.qc(T.AGENT, 0.55), max(1.2, w * 0.02)))
    for k in range(4):
        a = k * TAU / 4 + TAU / 8
        p.drawLine(QPointF(c.x() + math.cos(a) * w * 0.37, c.y() + math.sin(a) * w * 0.37),
                   QPointF(c.x() + math.cos(a) * w * 0.42, c.y() + math.sin(a) * w * 0.42))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(T.qc(T.AGENT, 0.10 + 0.05 * pulse))
    p.drawEllipse(c, w * 0.22, w * 0.22)


def draw_wall(p, r: QRectF, lcd: bool) -> None:
    w = r.width()
    rad = w * 0.1
    # drop shadow
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(0, 0, 0, 110))
    p.drawPath(rounded(r.adjusted(w * 0.03, w * 0.06, w * 0.02, w * 0.04), rad))
    body = r.adjusted(w * 0.02, w * 0.0, -w * 0.02, -w * 0.04)
    g = QLinearGradient(body.topLeft(), body.bottomLeft())
    g.setColorAt(0, QColor("#3A4048" if lcd else "#323840"))
    g.setColorAt(0.5, QColor("#2A2F36" if lcd else "#262B31"))
    g.setColorAt(1, QColor("#1F2328" if lcd else "#1C2025"))
    p.setBrush(QBrush(g))
    p.drawPath(rounded(body, rad))
    # top face highlight
    p.setPen(_pen(QColor(255, 255, 255, 38 if not lcd else 60), max(1.0, w * 0.012)))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawLine(QPointF(body.left() + rad, body.top() + 1), QPointF(body.right() - rad, body.top() + 1))
    # panel grooves
    inner = body.adjusted(w * 0.14, w * 0.14, -w * 0.14, -w * 0.14)
    p.setPen(_pen(QColor(0, 0, 0, 120), max(1.0, w * 0.016)))
    p.drawPath(rounded(inner, w * 0.05))
    p.setPen(_pen(QColor(255, 255, 255, 16), max(1.0, w * 0.01)))
    p.drawPath(rounded(inner.translated(0, max(1, w * 0.012)), w * 0.05))
    # bolts
    p.setPen(Qt.PenStyle.NoPen)
    for dx, dy in ((0.07, 0.07), (0.93, 0.07), (0.07, 0.89), (0.93, 0.89)):
        x, y = body.left() + body.width() * dx, body.top() + body.height() * dy
        p.setBrush(QColor(0, 0, 0, 130))
        p.drawEllipse(QPointF(x, y + w * 0.006), w * 0.022, w * 0.022)
        p.setBrush(QColor("#59606A"))
        p.drawEllipse(QPointF(x, y), w * 0.018, w * 0.018)
    # diagonal hatch in the panel, very faint
    if w > 50:
        p.save()
        p.setClipPath(rounded(inner, w * 0.05))
        p.setPen(_pen(QColor(255, 255, 255, 9), max(1.0, w * 0.01)))
        step = w * 0.09
        x = inner.left() - inner.height()
        while x < inner.right():
            p.drawLine(QPointF(x, inner.bottom()), QPointF(x + inner.height(), inner.top()))
            x += step
        p.restore()


def draw_lava(p, r: QRectF, s: int, t: float, lcd: bool) -> None:
    w = r.width()
    rad = w * 0.1
    g = QRadialGradient(r.center(), w * 0.75)
    g.setColorAt(0, QColor("#2A1310"))
    g.setColorAt(1, QColor("#150B0A"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(g))
    p.drawPath(rounded(r, rad))
    p.save()
    p.setClipPath(rounded(r, rad))
    glow = 0.65 + 0.35 * math.sin(t * 2.2 + s)
    for k, line in enumerate(_cracks(s)):
        path = QPainterPath(QPointF(r.left() + line[0][0] * w, r.top() + line[0][1] * w))
        for x, y in line[1:]:
            path.lineTo(r.left() + x * w, r.top() + y * w)
        flick = 0.75 + 0.25 * math.sin(t * 3.1 + k * 1.7 + s)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(_pen(T.qc("#FF4B2B", 0.22 * glow * flick), w * 0.09))
        p.drawPath(path)
        p.setPen(_pen(T.qc("#FF7A45", 0.85 * flick), max(1.2, w * 0.028)))
        p.drawPath(path)
        p.setPen(_pen(T.qc("#FFD27A", 0.75 * flick * glow), max(0.8, w * 0.01)))
        p.drawPath(path)
    # rising embers
    if not lcd:
        for (x, y, z) in _speckles(s, 6):
            ph = (t * (0.18 + 0.12 * z) + z) % 1.0
            ex = r.left() + (x + 0.04 * math.sin(t * 2 + z * 9)) * w
            ey = r.bottom() - ph * w
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.qc("#FFB066", (1 - ph) * 0.8))
            p.drawEllipse(QPointF(ex, ey), w * 0.012, w * 0.012)
    p.restore()
    p.setPen(_pen(T.qc(T.CORAL, 0.35), max(1.0, w * 0.012)))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(rounded(r.adjusted(0.5, 0.5, -0.5, -0.5), rad))


def draw_crystal(p, c: QPointF, size: float, t: float, color=None, lcd: bool = False, value: float = 1.0) -> None:
    color = QColor(color or T.pos_color())
    bob = math.sin(t * 1.8) * size * 0.05
    cy = c.y() + bob - size * 0.04
    h = size * 0.5 * (0.75 + 0.25 * min(1.0, abs(value)))
    wd = h * 0.62
    # glow
    g = QRadialGradient(QPointF(c.x(), cy), size * 0.55)
    g.setColorAt(0, T.qc(color, 0.35 + 0.1 * math.sin(t * 2.4)))
    g.setColorAt(1, T.qc(color, 0.0))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(g))
    p.drawEllipse(QPointF(c.x(), cy), size * 0.55, size * 0.55)
    # ground shadow
    p.setBrush(QColor(0, 0, 0, 90))
    p.drawEllipse(QPointF(c.x(), c.y() + size * 0.36), wd * 0.55 * (1 - bob / size), size * 0.05)
    top = QPointF(c.x(), cy - h * 0.55)
    bot = QPointF(c.x(), cy + h * 0.45)
    left = QPointF(c.x() - wd / 2, cy - h * 0.12)
    right = QPointF(c.x() + wd / 2, cy - h * 0.12)
    mid = QPointF(c.x() + wd * 0.08 * math.sin(t * 0.9), cy - h * 0.12)
    facets = [((top, left, mid), color.lighter(135)), ((top, mid, right), color.lighter(105)),
              ((left, bot, mid), color.darker(125)), ((mid, bot, right), color.darker(160))]
    for pts, col in facets:
        p.setBrush(col)
        p.drawPolygon(QPolygonF(list(pts)))
    p.setPen(_pen(QColor(255, 255, 255, 120 if not lcd else 160), max(0.8, size * 0.012)))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPolygon(QPolygonF([top, right, bot, left]))
    # sparkle
    if not lcd:
        ph = (t * 0.7) % 1.0
        if ph < 0.25:
            k = math.sin(ph / 0.25 * math.pi)
            sx, sy = c.x() + wd * 0.35, cy - h * 0.4
            p.setPen(_pen(QColor(255, 255, 255, int(220 * k)), max(1, size * 0.01)))
            p.drawLine(QPointF(sx - size * 0.05 * k, sy), QPointF(sx + size * 0.05 * k, sy))
            p.drawLine(QPointF(sx, sy - size * 0.05 * k), QPointF(sx, sy + size * 0.05 * k))


def draw_goal(p, r: QRectF, s: int, t: float, lcd: bool, value: float) -> None:
    w = r.width()
    tint = QColor(T.pos_color()) if value >= 0 else QColor(T.neg_color())
    draw_floor(p, r, s, lcd, tint)
    # landing ring
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(_pen(T.qc(tint, 0.25), max(1.0, w * 0.012)))
    p.drawEllipse(QPointF(r.center().x(), r.center().y() + w * 0.3), w * 0.26, w * 0.06)
    draw_crystal(p, r.center(), w, t, tint, lcd, value)


def draw_shards(p, r: QRectF, s: int, t: float, lcd: bool, color) -> None:
    w = r.width()
    c = r.center()
    color = QColor(color)
    for k in range(3):
        a = t * 0.9 + k * TAU / 3
        x = c.x() + math.cos(a) * w * 0.17
        y = c.y() + math.sin(a) * w * 0.1 - w * 0.03 + math.sin(t * 2 + k) * w * 0.02
        sz = w * (0.085 + 0.02 * (k == 0))
        g = QRadialGradient(QPointF(x, y), sz * 2.2)
        g.setColorAt(0, T.qc(color, 0.35))
        g.setColorAt(1, T.qc(color, 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g))
        p.drawEllipse(QPointF(x, y), sz * 2.2, sz * 2.2)
        poly = QPolygonF([QPointF(x, y - sz), QPointF(x + sz * 0.55, y), QPointF(x, y + sz), QPointF(x - sz * 0.55, y)])
        p.setBrush(color.lighter(120))
        p.drawPolygon(poly)
        p.setBrush(color.darker(130))
        p.drawPolygon(QPolygonF([QPointF(x, y - sz), QPointF(x + sz * 0.55, y), QPointF(x, y + sz)]))


def draw_bonus(p, r, s, t, lcd, value):
    draw_floor(p, r, s, lcd, QColor(T.pos_color() if value >= 0 else T.neg_color()))
    draw_shards(p, r, s, t, lcd, T.pos_color() if value >= 0 else T.neg_color())


def draw_penalty(p, r, s, t, lcd, value):
    w = r.width()
    col = QColor(T.neg_color() if value <= 0 else T.pos_color())
    draw_floor(p, r, s, lcd, col)
    p.save()
    p.setClipPath(rounded(r, w * 0.1))
    # hazard chevrons
    p.setPen(_pen(T.qc(col, 0.22 if not lcd else 0.35), w * 0.06, Qt.PenCapStyle.FlatCap))
    off = (t * 0.06 * w) % (w * 0.22)
    y = r.top() - w * 0.22 + off
    while y < r.bottom() + w * 0.2:
        p.drawLine(QPointF(r.left(), y + w * 0.2), QPointF(r.center().x(), y))
        p.drawLine(QPointF(r.center().x(), y), QPointF(r.right(), y + w * 0.2))
        y += w * 0.22
    p.restore()
    # spike marker
    c = r.center()
    tri = QPolygonF([QPointF(c.x(), c.y() - w * 0.17), QPointF(c.x() + w * 0.16, c.y() + w * 0.12),
                     QPointF(c.x() - w * 0.16, c.y() + w * 0.12)])
    p.setPen(_pen(col, max(1.4, w * 0.025)))
    p.setBrush(T.qc("#1A1012", 0.92))
    p.drawPolygon(tri)
    p.setPen(_pen(col, max(1.4, w * 0.026)))
    p.drawLine(QPointF(c.x(), c.y() - w * 0.06), QPointF(c.x(), c.y() + w * 0.03))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(col)
    p.drawEllipse(QPointF(c.x(), c.y() + w * 0.075), w * 0.014, w * 0.014)


def draw_mud(p, r, s, t, lcd):
    w = r.width()
    rad = w * 0.1
    g = QLinearGradient(r.topLeft(), r.bottomRight())
    g.setColorAt(0, QColor("#2A2219"))
    g.setColorAt(1, QColor("#1C1712"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(g))
    p.drawPath(rounded(r, rad))
    p.save()
    p.setClipPath(rounded(r, rad))
    p.setBrush(Qt.BrushStyle.NoBrush)
    for k in range(6):
        y = r.top() + w * (0.14 + k * 0.15)
        path = QPainterPath(QPointF(r.left(), y))
        n = 4
        for i in range(n):
            x0 = r.left() + w * i / n
            path.cubicTo(x0 + w / n * 0.33, y - w * 0.035, x0 + w / n * 0.66, y + w * 0.035, x0 + w / n, y)
        p.setPen(_pen(T.qc("#B9874D", 0.20 if not lcd else 0.32), max(1.0, w * 0.014)))
        p.drawPath(path)
    for (x, y, z) in _speckles(s, 10):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(T.qc("#C99A5E", 0.18 + 0.2 * z))
        p.drawEllipse(QPointF(r.left() + x * w, r.top() + y * w), w * 0.012 * (1 + z), w * 0.012 * (1 + z))
    p.restore()
    p.setPen(_pen(T.qc("#B9874D", 0.25), max(1.0, w * 0.012)))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(rounded(r.adjusted(0.5, 0.5, -0.5, -0.5), rad))


def draw_ice(p, r, s, t, lcd):
    w = r.width()
    rad = w * 0.1
    g = QLinearGradient(r.topLeft(), r.bottomRight())
    g.setColorAt(0, QColor("#1E3340"))
    g.setColorAt(1, QColor("#14222B"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(g))
    p.drawPath(rounded(r, rad))
    p.save()
    p.setClipPath(rounded(r, rad))
    p.setPen(_pen(T.qc("#9FE6FF", 0.18 if not lcd else 0.3), max(1.0, w * 0.012)))
    for (a, b) in (((0.1, 0.3), (0.45, 0.55)), ((0.45, 0.55), (0.9, 0.2)), ((0.45, 0.55), (0.6, 0.95)),
                   ((0.2, 0.9), (0.45, 0.55))):
        p.drawLine(QPointF(r.left() + a[0] * w, r.top() + a[1] * w), QPointF(r.left() + b[0] * w, r.top() + b[1] * w))
    # moving glint
    ph = (t * 0.25 + s * 0.13) % 1.6 - 0.3
    gl = QLinearGradient(QPointF(r.left() + ph * w, r.top()), QPointF(r.left() + (ph + 0.25) * w, r.bottom()))
    gl.setColorAt(0, QColor(255, 255, 255, 0))
    gl.setColorAt(0.5, QColor(255, 255, 255, 28))
    gl.setColorAt(1, QColor(255, 255, 255, 0))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(gl))
    p.drawRect(r)
    p.restore()
    p.setPen(_pen(T.qc("#9FE6FF", 0.3), max(1.0, w * 0.012)))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(rounded(r.adjusted(0.5, 0.5, -0.5, -0.5), rad))


def draw_conveyor(p, r, s, t, lcd, direction):
    w = r.width()
    draw_floor(p, r, s, lcd)
    p.save()
    p.setClipPath(rounded(r.adjusted(w * 0.1, w * 0.1, -w * 0.1, -w * 0.1), w * 0.06))
    c = r.center()
    p.translate(c)
    p.rotate({RIGHT: 0, DOWN: 90, LEFT: 180, UP: 270}[direction])
    p.setPen(_pen(T.qc(T.explore_color(), 0.55 if not lcd else 0.8), max(1.4, w * 0.035)))
    off = (t * 0.25 * w) % (w * 0.2)
    x = -w * 0.6 + off
    while x < w * 0.6:
        p.drawLine(QPointF(x - w * 0.07, -w * 0.12), QPointF(x + w * 0.02, 0))
        p.drawLine(QPointF(x + w * 0.02, 0), QPointF(x - w * 0.07, w * 0.12))
        x += w * 0.2
    p.restore()


def draw_cell(p: QPainter, r: QRectF, world, s: int, t: float, lcd: bool = False) -> None:
    cell = world.cells[s]
    k = cell.kind
    val = world.cell_reward(s)
    if k == WALL:
        draw_wall(p, r, lcd)
    elif k == LAVA:
        draw_lava(p, r, s, t, lcd)
    elif k == GOAL:
        draw_goal(p, r, s, t, lcd, val)
    elif k == BONUS:
        draw_bonus(p, r, s, t, lcd, val)
    elif k == PENALTY:
        draw_penalty(p, r, s, t, lcd, val)
    elif k == MUD:
        draw_mud(p, r, s, t, lcd)
    elif k == ICE:
        draw_ice(p, r, s, t, lcd)
    elif k == CONVEYOR:
        draw_conveyor(p, r, s, t, lcd, cell.direction)
    else:
        draw_floor(p, r, s, lcd)
    if s == world.start and k not in (WALL, GOAL, LAVA):
        draw_start(p, r, t, lcd)


# ---------------------------------------------------------------------------
# DOT
# ---------------------------------------------------------------------------

@dataclass
class Pose:
    look: tuple = (0.0, 0.0)      # eye offset, -1..1
    blink: float = 0.0            # 0 open .. 1 closed
    mood: str = "neutral"         # neutral happy dead surprised confused sleep think
    squash: float = 0.0           # -0.2 stretch .. 0.3 squash
    tilt: float = 0.0             # degrees
    bob: float = 0.0              # vertical offset in body heights
    antenna: str = ""             # collar colour: "", "greedy", "explore" (name kept from the robot days)
    glow: float = 0.0             # extra eye sparkle
    alpha: float = 1.0
    sink: float = 0.0             # 0..1 sinking into lava
    scale: float = 1.0
    tail: Optional[float] = None  # tail sway -1..1 (None: a slow idle sway from t)
    ear: float = 0.0              # ear twitch: -1 left ear .. +1 right ear
    walk: float = -1.0            # 0..1 phase of a step (paws lift in turn); < 0 standing
    puff: float = 0.0             # 0..1 fur standing on end (bumps)


# a silver tabby: light fur keeps the amber (exploring) and cyan (greedy) collar colours apart
FUR = "#E4E9EE"
FUR_TOP = "#FBFCFD"
FUR_DARK = "#8D99A6"
FUR_LINE = "#36404A"
CREAM = "#FFFFFF"
PINK = "#FF9DB0"
EYE = "#1C2228"
BELL = "#F6C94C"


def _ear(p, sx: float, S: float, angle: float, line, lcd: bool) -> None:
    """One triangular ear, rotated about its base by ``angle`` degrees (outward is positive)."""
    p.save()
    p.translate(sx * S * 0.2, -S * 0.3)
    p.rotate(sx * angle)
    outer = QPolygonF([QPointF(-sx * S * 0.13, S * 0.04), QPointF(sx * S * 0.11, -S * 0.25),
                       QPointF(sx * S * 0.17, S * 0.1)])
    p.setPen(line)
    p.setBrush(QColor(FUR))
    p.drawPolygon(outer)
    inner = QPolygonF([QPointF(-sx * S * 0.06, S * 0.03), QPointF(sx * S * 0.095, -S * 0.17),
                       QPointF(sx * S * 0.12, S * 0.06)])
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(PINK if not lcd else "#FF8FA6"))
    p.drawPolygon(inner)
    p.restore()


def draw_dot(p: QPainter, c: QPointF, size: float, pose: Pose, t: float = 0.0, lcd: bool = False) -> None:
    """DOT the cat. Same size envelope and pose API the robot had, so every caller still fits."""
    S = size * pose.scale
    if S < 4:
        return
    p.save()
    p.setOpacity(p.opacity() * pose.alpha)
    agent = QColor(T.CB["agent"] if T.setting("colorblind") else T.AGENT)
    mood = pose.mood
    base_y = c.y() + S * 0.36
    # shadow
    p.setPen(Qt.PenStyle.NoPen)
    sh = max(0.2, 1 - abs(pose.bob) * 2)
    p.setBrush(QColor(0, 0, 0, int(95 * sh)))
    p.drawEllipse(QPointF(c.x(), base_y + S * 0.03), S * 0.34 * sh, S * 0.07 * sh)
    if pose.sink > 0:
        clip = QPainterPath()
        clip.addRect(QRectF(c.x() - S, c.y() - S * 2, S * 2, S * 2.36))
        p.setClipPath(clip)
        p.translate(0, pose.sink * S * 0.6)
    p.translate(c.x(), base_y - pose.bob * S)
    p.rotate(pose.tilt)
    sq = pose.squash
    p.scale(1 + sq * 0.55, 1 - sq)
    p.translate(0, -S * 0.36)

    lw = max(0.9, S * (0.022 if lcd else 0.016))
    line = _pen(FUR_LINE if not lcd else "#28313A", lw)
    sway = pose.tail if pose.tail is not None else math.sin(t * 1.7) * 0.6
    collar_col = {"explore": QColor(T.explore_color()), "greedy": agent}.get(pose.antenna, QColor("#E0566B"))

    # ---- tail (behind, except when curled up asleep) ----
    def tail_path():
        path = QPainterPath()
        if mood == "sleep":
            path.moveTo(S * 0.16, S * 0.3)
            path.cubicTo(S * 0.42, S * 0.42, S * 0.2, S * 0.47, -S * 0.08 + sway * S * 0.03, S * 0.4)
        elif mood == "dead":
            path.moveTo(S * 0.18, S * 0.28)
            path.cubicTo(S * 0.42, S * 0.3, S * 0.5, S * 0.36, S * 0.6, S * 0.37)
        else:
            lift = {"happy": 0.18, "surprised": 0.12, "think": 0.02}.get(mood, 0.0)
            path.moveTo(S * 0.18, S * 0.27)
            path.cubicTo(S * 0.44, S * 0.3, S * (0.47 + 0.06 * sway), S * (0.02 - lift),
                         S * (0.36 + 0.17 * sway), S * (-0.17 - lift))
        return path

    tw = S * (0.085 + 0.06 * pose.puff)

    def draw_tail(path):
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(_pen(FUR_LINE if not lcd else "#28313A", tw + lw * 2))
        p.drawPath(path)
        p.setPen(_pen(FUR, tw))
        p.drawPath(path)
        stripes = QPen(QColor(FUR_DARK), tw, Qt.PenStyle.CustomDashLine, Qt.PenCapStyle.FlatCap)
        stripes.setDashPattern([0.45, 0.9])
        stripes.setDashOffset(-0.6)
        p.setPen(stripes)
        p.drawPath(path)

    if mood != "sleep":
        draw_tail(tail_path())

    # ---- body and paws ----
    p.setPen(line)
    bg = QLinearGradient(QPointF(0, 0), QPointF(0, S * 0.38))
    bg.setColorAt(0, QColor(FUR))
    bg.setColorAt(1, QColor(FUR_DARK))
    p.setBrush(QBrush(bg))
    p.drawEllipse(QPointF(0, S * 0.19), S * 0.24, S * 0.17)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(CREAM))
    p.drawEllipse(QPointF(0, S * 0.23), S * 0.12, S * 0.11)
    for side in (-1, 1):
        lift = 0.0
        if pose.walk >= 0:
            ph = math.sin(pose.walk * TAU)
            lift = max(0.0, ph if side < 0 else -ph) * S * 0.07
        pc = QPointF(side * S * 0.11, S * 0.335 - lift)
        p.setPen(line)
        p.setBrush(QColor(CREAM))
        p.drawEllipse(pc, S * 0.075, S * 0.05)
        if S > 40:
            p.setPen(_pen(T.qc(FUR_LINE, 0.6), lw * 0.8))
            for dx in (-0.025, 0.025):
                p.drawLine(QPointF(pc.x() + dx * S, pc.y() + S * 0.012), QPointF(pc.x() + dx * S, pc.y() + S * 0.045))
    if mood == "sleep":
        draw_tail(tail_path())

    # ---- ears, then head ----
    base_ear = {"surprised": -10, "dead": 38, "confused": 16, "sleep": 22, "think": 6, "happy": -4}.get(mood, 0)
    for sx in (-1, 1):
        tw_ = 22 * pose.ear if (pose.ear * sx) > 0 else 0.0
        _ear(p, sx, S, base_ear + abs(tw_), line, lcd)
    head = QPainterPath()
    head.addEllipse(QPointF(0, -S * 0.1), S * 0.37, S * 0.27)
    # cheek fluff: two small points that make the face read "cat" at any size
    for sx in (-1, 1):
        tuft = QPainterPath()
        tuft.moveTo(sx * S * 0.3, -S * 0.04)
        tuft.lineTo(sx * S * 0.42, S * 0.04)
        tuft.lineTo(sx * S * 0.28, S * 0.08)
        tuft.closeSubpath()
        head = head.united(tuft)
    hg = QLinearGradient(QPointF(0, -S * 0.37), QPointF(0, S * 0.17))
    hg.setColorAt(0, QColor(FUR_TOP))
    hg.setColorAt(1, QColor(FUR))
    p.setPen(line)
    p.setBrush(QBrush(hg))
    p.drawPath(head)
    # muzzle and tabby stripes
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(CREAM))
    p.drawEllipse(QPointF(0, S * 0.045), S * 0.15, S * 0.095)
    p.setPen(_pen(FUR_DARK, max(1.0, S * 0.028)))
    for dx, h in ((-0.075, 0.07), (0.0, 0.09), (0.075, 0.07)):
        p.drawLine(QPointF(dx * S, -S * 0.36), QPointF(dx * S, -S * (0.36 - h)))
    if not lcd and S > 30:
        for sx in (-1, 1):
            for k in (0, 1):
                y = -S * (0.12 - k * 0.06)
                p.drawLine(QPointF(sx * S * 0.36, y), QPointF(sx * S * 0.29, y + S * 0.01))

    # ---- eyes ----
    lx, ly = pose.look
    ex0 = lx * S * 0.04
    ey0 = -S * 0.1 + ly * S * 0.03
    ew = 2 * max(1.4, S * 0.034)
    for side in (-1, 1):
        ex = side * S * 0.135 + ex0
        ey = ey0
        if mood == "happy":
            p.setPen(_pen(EYE, ew * 0.55))
            p.setBrush(Qt.BrushStyle.NoBrush)
            arc = QPainterPath()
            arc.moveTo(ex - S * 0.06, ey + S * 0.025)
            arc.quadTo(ex, ey - S * 0.07, ex + S * 0.06, ey + S * 0.025)
            p.drawPath(arc)
        elif mood == "dead":
            p.setPen(_pen(EYE, ew * 0.5))
            d = S * 0.045
            p.drawLine(QPointF(ex - d, ey - d), QPointF(ex + d, ey + d))
            p.drawLine(QPointF(ex + d, ey - d), QPointF(ex - d, ey + d))
        elif mood == "sleep":
            p.setPen(_pen(EYE, ew * 0.45))
            p.setBrush(Qt.BrushStyle.NoBrush)
            arc = QPainterPath()
            arc.moveTo(ex - S * 0.055, ey)
            arc.quadTo(ex, ey + S * 0.04, ex + S * 0.055, ey)
            p.drawPath(arc)
        else:
            w, h = S * 0.11, S * 0.135
            if mood == "surprised":
                w, h = S * 0.13, S * 0.15
            if mood == "confused" and side == 1:
                h *= 0.4
            if mood == "think":
                h *= 0.8
            h *= max(0.1, 1 - pose.blink)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(EYE))
            p.drawEllipse(QPointF(ex, ey), w / 2, h / 2)
            if h > S * 0.06:
                # iris tint in DOT's colour, then a big catchlight (the "alive" look)
                ig = QRadialGradient(QPointF(ex, ey + h * 0.2), w * 0.5)
                ig.setColorAt(0, T.qc(agent, 0.55 + 0.3 * pose.glow))
                ig.setColorAt(1, T.qc(agent, 0.0))
                p.setBrush(QBrush(ig))
                p.drawEllipse(QPointF(ex, ey), w / 2, h / 2)
                if mood == "surprised":
                    p.setBrush(QColor(EYE))
                    p.drawEllipse(QPointF(ex, ey), w * 0.18, h * 0.18)
                p.setBrush(QColor(255, 255, 255, 235))
                p.drawEllipse(QPointF(ex - w * 0.17, ey - h * 0.2), w * 0.17, w * 0.17)
                if not lcd:
                    p.drawEllipse(QPointF(ex + w * 0.16, ey + h * 0.18), w * 0.07, w * 0.07)
    # blush
    if mood in ("happy", "neutral", "think", "sleep") and S > 24:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(T.qc(PINK, 0.55 if mood == "happy" else 0.3))
        for sx in (-1, 1):
            p.drawEllipse(QPointF(sx * S * 0.22, S * 0.0), S * 0.05, S * 0.03)

    # ---- nose, mouth, whiskers ----
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(PINK))
    p.drawPolygon(QPolygonF([QPointF(-S * 0.035, -S * 0.005), QPointF(S * 0.035, -S * 0.005),
                             QPointF(0, S * 0.025)]))
    mw = max(1.0, S * 0.02)
    p.setPen(_pen(FUR_LINE, mw))
    p.setBrush(Qt.BrushStyle.NoBrush)
    my = S * 0.03
    if mood == "happy":
        p.setBrush(QColor("#D9506A"))
        m = QPainterPath()
        m.moveTo(-S * 0.05, my)
        m.quadTo(0, my + S * 0.09, S * 0.05, my)
        m.closeSubpath()
        p.drawPath(m)
    elif mood == "surprised":
        p.setBrush(QColor("#D9506A"))
        p.drawEllipse(QPointF(0, my + S * 0.035), S * 0.025, S * 0.03)
    elif mood == "dead":
        m = QPainterPath()
        m.moveTo(-S * 0.05, my + S * 0.03)
        m.quadTo(-S * 0.025, my, 0, my + S * 0.03)
        m.quadTo(S * 0.025, my + S * 0.06, S * 0.05, my + S * 0.03)
        p.drawPath(m)
    else:
        m = QPainterPath()   # the little "ω"
        m.moveTo(-S * 0.05, my + S * 0.01)
        m.quadTo(-S * 0.025, my + S * 0.045, 0, my)
        m.quadTo(S * 0.025, my + S * 0.045, S * 0.05, my + S * 0.01)
        p.drawPath(m)
    if S > 22:
        p.setPen(_pen(T.qc(FUR_LINE, 0.55 if not lcd else 0.8), max(0.8, S * 0.011)))
        twitch = math.sin(t * 3.1) * S * 0.006 if mood != "sleep" else 0.0
        for sx in (-1, 1):
            for k, dy in enumerate((-0.03, 0.03)):
                p.drawLine(QPointF(sx * S * 0.17, S * (0.03 + dy * 0.3)),
                           QPointF(sx * S * 0.45, S * (0.0 + dy * 1.4) + twitch * (1 if k else -1)))

    # ---- collar (the old antenna: its colour says explore or greedy) ----
    band = QPainterPath()
    band.moveTo(-S * 0.16, S * 0.135)
    band.quadTo(0, S * 0.22, S * 0.16, S * 0.135)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(_pen(FUR_LINE if not lcd else "#28313A", max(2.0, S * 0.055) + lw * 2))
    p.drawPath(band)
    p.setPen(_pen(collar_col, max(1.5, S * 0.055)))
    p.drawPath(band)

    # ---- the bell on the collar ----
    bx = math.sin(sway * 0.8) * S * 0.012
    bc = QPointF(bx, S * 0.205)
    br = max(1.6, S * 0.042)
    if pose.antenna:
        g = QRadialGradient(bc, br * 2.6)
        g.setColorAt(0, T.qc(collar_col, 0.45))
        g.setColorAt(1, T.qc(collar_col, 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g))
        p.drawEllipse(bc, br * 2.6, br * 2.6)
    p.setPen(_pen("#8A6510", max(0.8, lw * 0.9)))
    p.setBrush(QColor(BELL))
    p.drawEllipse(bc, br, br)
    if S > 30:
        p.drawLine(QPointF(bc.x() - br * 0.6, bc.y() + br * 0.15), QPointF(bc.x() + br * 0.6, bc.y() + br * 0.15))

    if mood == "confused":
        p.setPen(_pen(T.explore_color(), max(1.4, S * 0.035)))
        f = T.font(max(6, S * 0.3), 700)
        p.setFont(f)
        p.drawText(QRectF(S * 0.22, -S * 0.82, S * 0.4, S * 0.35), Qt.AlignmentFlag.AlignCenter, "?")
    p.restore()


# ---------------------------------------------------------------------------
# Data overlays
# ---------------------------------------------------------------------------

def wedge(r: QRectF, a: int, inset: float = 0.0) -> QPolygonF:
    c = r.center()
    tl, tr, br, bl = r.topLeft(), r.topRight(), r.bottomRight(), r.bottomLeft()
    pts = {UP: (tl, tr), RIGHT: (tr, br), DOWN: (br, bl), LEFT: (bl, tl)}[a]
    if inset:
        def towards(pt, k):
            return QPointF(pt.x() + (c.x() - pt.x()) * k, pt.y() + (c.y() - pt.y()) * k)
        return QPolygonF([towards(pts[0], inset), towards(pts[1], inset), c])
    return QPolygonF([pts[0], pts[1], c])


def wedge_label_pos(r: QRectF, a: int) -> QPointF:
    c = r.center()
    dr, dc = DELTA[a]
    return QPointF(c.x() + dc * r.width() * 0.31, c.y() + dr * r.height() * 0.31)


def arrow(p: QPainter, c: QPointF, a: int, length: float, width: float, color, head: float = 0.42) -> None:
    dr, dc = DELTA[a]
    ux, uy = dc, dr
    start = QPointF(c.x() - ux * length * 0.15, c.y() - uy * length * 0.15)
    tip = QPointF(c.x() + ux * length, c.y() + uy * length)
    hl = length * head
    base = QPointF(tip.x() - ux * hl, tip.y() - uy * hl)
    px, py = -uy, ux
    p.setPen(_pen(color, width, Qt.PenCapStyle.RoundCap))
    p.drawLine(start, base)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    p.drawPolygon(QPolygonF([tip, QPointF(base.x() + px * hl * 0.62, base.y() + py * hl * 0.62),
                             QPointF(base.x() - px * hl * 0.62, base.y() - py * hl * 0.62)]))


def text(p: QPainter, rect: QRectF, s: str, size: float, color, weight: int = 600, mono: bool = True,
         align=Qt.AlignmentFlag.AlignCenter, shadow: bool = True) -> None:
    p.setFont(T.font(size, weight, mono))
    if shadow:
        p.setPen(QColor(0, 0, 0, 170))
        p.drawText(rect.translated(0, max(1.0, size * 0.07)), align, s)
    p.setPen(QColor(color))
    p.drawText(rect, align, s)


def dim_cell(p: QPainter, r: QRectF, alpha: float) -> None:
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(8, 9, 11, int(255 * alpha)))
    p.drawPath(rounded(r, r.width() * 0.1))
