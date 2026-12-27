"""Frames and the scene painter.

A ``Frame`` is an immutable snapshot of everything a view needs: the world,
the agent's tables, statistics and where DOT is. It is built from the live
session or from a history review, so every view (and the keypad) draws
exactly the same data. ``paint_scene`` draws a frame through a geometry: the
continuous World view, or the keypad's key windows with their real gaps.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QPolygonF, QRadialGradient

from ..core.agents import argmax_set, egreedy_probs
from ..core.world import ACTIONS, DELTA, GOAL, LAVA, WALL, World
from . import art
from . import theme as T

MODES = ["world", "values", "policy", "q", "visits", "td", "explore", "paths", "margin", "reward"]
MODE_LABELS = {"world": "World", "values": "Values", "policy": "Policy", "q": "Q-values", "visits": "Visits",
               "td": "TD error", "explore": "Exploration", "paths": "Paths", "margin": "Preference",
               "reward": "Rewards"}
MODE_HELP = {
    "world": "The environment itself: what DOT experiences.",
    "values": "How good each state looks to DOT: the best action value max Q(s,·), or the value of its "
              "current ε-greedy policy. Learned estimates, not rewards.",
    "policy": "The greedy action in each state. Several arrows mean a tie; '?' means DOT has never tried any action there.",
    "q": "Q(s,a) for all four actions: each key is split into four wedges. The outlined wedge is the best action.",
    "visits": "How often DOT has been in each state.",
    "td": "Recent temporal-difference errors: green means a state-action turned out better than expected, coral worse. They fade with time.",
    "explore": "Where DOT explored (amber, random branch of ε-greedy) versus exploited (cyan, greedy branch).",
    "paths": "The current trajectory, the last successful one, the best route found, and well-worn transitions.",
    "margin": "The gap between the best and second-best action value: an action-preference margin, not a probability of being right.",
    "reward": "Immediate reward for entering each cell, as defined by the world. Rewards are given; values are learned.",
}
TD_FADE = 40.0       # events for a TD highlight to fade


@dataclass
class Frame:
    world: World
    q: list                       # n × 4 action values as shown to the user
    v_planner: Optional[list]     # planner state values, else None
    visits: list
    sa: list
    explore: list
    td: list
    td_at: list
    now: int                      # current event index
    edges: dict
    traj: list
    last_success: list
    best: list
    ghost: list                   # route before the latest edit
    pos: int
    epsilon: float
    planner: bool
    review: bool = False
    selected: int = -1
    hl_cells: tuple = ()          # cells highlighted by the Bellman inspector
    hl_pairs: tuple = ()          # (s, a) wedges highlighted
    hl_color: str = T.VIOLET
    value_kind: str = "max"       # "max" or "policy"
    scale: tuple = (-1.0, 1.0)
    log_visits: bool = True
    show_numbers: bool = True
    recent: list = field(default_factory=list)   # [(s, a, s2, explored, age)] for trails
    learning: bool = True
    q_name: str = "Q(s,a)"

    def legal(self, s: int):
        return self.world.legal_actions(s)

    def acted(self, s: int) -> bool:
        return self.planner or any(self.sa[s])

    def state_value(self, s: int) -> float:
        if self.v_planner is not None:
            return self.v_planner[s]
        legal = self.legal(s)
        if not legal:
            return 0.0
        q = self.q[s]
        if self.value_kind == "policy":
            pr = egreedy_probs(q, legal, self.epsilon)
            return sum(pr[a] * q[a] for a in legal)
        return max(q[a] for a in legal)

    def margin(self, s: int) -> Optional[float]:
        legal = self.legal(s)
        if len(legal) < 2:
            return None
        vals = sorted((self.q[s][a] for a in legal), reverse=True)
        return vals[0] - vals[1]


def value_range(frame: Frame) -> tuple:
    w = frame.world
    vals = []
    for s in range(w.n_states):
        if w.is_wall(s) or w.is_terminal(s):
            continue
        vals.append(frame.state_value(s))
    if not vals:
        return (-1.0, 1.0)
    lo, hi = min(vals), max(vals)
    m = max(abs(lo), abs(hi), 1e-6)
    return (-m, m)


# ---------------------------------------------------------------------------
# Geometry
# ---------------------------------------------------------------------------

class Geometry:
    cell: float = 100.0
    lcd: bool = False

    def rect(self, s: int) -> Optional[QRectF]:
        raise NotImplementedError

    def point(self, rf: float, cf: float) -> QPointF:
        raise NotImplementedError

    def cells(self):
        raise NotImplementedError


class WorldGeom(Geometry):
    """A continuous grid: cells of size ``cell`` with ``gap`` between them."""

    def __init__(self, world: World, x: float, y: float, cell: float, gap: float):
        self.w, self.x, self.y, self.cell, self.gap = world, x, y, cell, gap
        self.pitch = cell + gap

    def rect(self, s):
        r, c = self.w.rc(s)
        return QRectF(self.x + c * self.pitch, self.y + r * self.pitch, self.cell, self.cell)

    def point(self, rf, cf):
        return QPointF(self.x + cf * self.pitch + self.cell / 2, self.y + rf * self.pitch + self.cell / 2)

    def cells(self):
        return range(self.w.n_states)

    def bounds(self) -> QRectF:
        return QRectF(self.x, self.y, self.w.cols * self.pitch - self.gap, self.w.rows * self.pitch - self.gap)


class KeypadGeom(Geometry):
    """The keypad's 3×3 key windows (real pitch and gaps) showing a viewport of the world."""

    def __init__(self, world: World, x: float, y: float, key: float, pitch: float, r0: int = 0, c0: int = 0,
                 lcd: bool = False):
        self.w, self.x, self.y, self.cell, self.pitch = world, x, y, key, pitch
        self.r0, self.c0, self.lcd = r0, c0, lcd

    def key_rect(self, k: int) -> QRectF:
        r, c = divmod(k, 3)
        return QRectF(self.x + c * self.pitch, self.y + r * self.pitch, self.cell, self.cell)

    def key_of(self, s: int) -> Optional[int]:
        r, c = self.w.rc(s)
        rr, cc = r - self.r0, c - self.c0
        if 0 <= rr < 3 and 0 <= cc < 3:
            return rr * 3 + cc
        return None

    def cell_at_key(self, k: int) -> Optional[int]:
        r, c = divmod(k, 3)
        r, c = r + self.r0, c + self.c0
        if self.w.inside(r, c):
            return self.w.index(r, c)
        return None

    def rect(self, s):
        k = self.key_of(s)
        return None if k is None else self.key_rect(k)

    def point(self, rf, cf):
        return QPointF(self.x + (cf - self.c0) * self.pitch + self.cell / 2,
                       self.y + (rf - self.r0) * self.pitch + self.cell / 2)

    def cells(self):
        out = []
        for k in range(9):
            s = self.cell_at_key(k)
            if s is not None:
                out.append(s)
        return out

    def clip(self) -> QPainterPath:
        path = QPainterPath()
        for k in range(9):
            path.addRoundedRect(self.key_rect(k), self.cell * 0.08, self.cell * 0.08)
        return path


def viewport_for(world: World, pos: int, current=(0, 0)) -> tuple[int, int]:
    """Keep the agent inside the 3×3 window, scrolling only when it reaches the edge."""
    if world.rows <= 3 and world.cols <= 3:
        return (0, 0)
    r, c = world.rc(pos)
    r0, c0 = current
    if r < r0 + 1 and r0 > 0:
        r0 = max(0, r - 1)
    if r > r0 + 1:
        r0 = min(world.rows - 3, r - 1)
    if c < c0 + 1 and c0 > 0:
        c0 = max(0, c - 1)
    if c > c0 + 1:
        c0 = min(world.cols - 3, c - 1)
    return (max(0, min(r0, max(0, world.rows - 3))), max(0, min(c0, max(0, world.cols - 3))))


# ---------------------------------------------------------------------------
# Painting
# ---------------------------------------------------------------------------

LCD_DECO_HZ = 4.0


def paint_scene(p: QPainter, geom: Geometry, f: Frame, mode: str, t: float, agent=None,
                effects=None, opts: Optional[dict] = None) -> None:
    """Draw one frame. ``agent`` is (row_f, col_f, Pose) from the animator, ``effects`` its extras."""
    opts = opts or {}
    lcd = geom.lcd
    w = f.world
    cells = list(geom.cells())
    lo, hi = f.scale
    pops = opts.get("pops", {})
    # the keypad can redraw only ~30 keys a second: decorations (shimmering goal, lava, pulsing
    # rings) tick a few times a second there, so the bandwidth goes to DOT's movement
    t_deco = math.floor(t * LCD_DECO_HZ) / LCD_DECO_HZ if lcd else t
    for s in cells:
        r = geom.rect(s)
        if r is None:
            continue
        pop = pops.get(s)
        if pop is not None and pop < 1.0:
            k = _ease_back(pop)
            sc = 0.6 + 0.4 * k
            c = r.center()
            r = QRectF(c.x() - r.width() * sc / 2, c.y() - r.height() * sc / 2, r.width() * sc, r.height() * sc)
        if mode in ("world", "paths", "explore") or w.is_wall(s):
            art.draw_cell(p, r, w, s, t_deco, lcd)
        else:
            _data_base(p, r, w, s, f, lcd)
        _overlay(p, r, s, f, mode, t_deco, lcd, lo, hi)
    # trails and paths
    if mode == "paths":
        _paths(p, geom, f, lcd)
    elif mode in ("world", "explore") and f.recent:
        _trails(p, geom, f, lcd)
    if f.ghost and mode in ("world", "paths") and opts.get("ghost", True):
        _polyline(p, geom, f.ghost, T.qc(T.WHITE, 0.16), geom.cell * 0.05, dash=True)
    # highlights
    for s in f.hl_cells:
        r = geom.rect(s)
        if r is not None:
            _ring(p, r, f.hl_color, lcd, t_deco)
    for (s, a) in f.hl_pairs:
        r = geom.rect(s)
        if r is not None and 0 <= a < 4:
            p.setPen(art._pen(f.hl_color, max(1.5, geom.cell * 0.025)))
            p.setBrush(T.qc(f.hl_color, 0.28))
            p.drawPolygon(art.wedge(r.adjusted(4, 4, -4, -4), a, 0.0))
    if 0 <= f.selected < w.n_states:
        r = geom.rect(f.selected)
        if r is not None:
            p.setPen(art._pen(T.qc(T.WHITE, 0.85), max(1.5, geom.cell * 0.018)))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(art.rounded(r.adjusted(-3, -3, 3, 3), geom.cell * 0.13))
    # the agent
    if agent is not None:
        rf, cf, pose = agent
        if mode in ("world", "paths", "explore"):
            pt = geom.point(rf, cf)
            size = geom.cell * (0.62 if mode == "world" else 0.5)
        else:
            # data modes: DOT sits in the cell's corner so the number underneath stays readable
            pt = geom.point(rf - 0.3, cf - 0.3)
            size = geom.cell * 0.3
            pose = art.Pose(**{**pose.__dict__, "alpha": pose.alpha * 0.95})
        art.draw_dot(p, pt, size, pose, t, lcd)
    if effects:
        effects(p, geom)


def _ease_back(x: float) -> float:
    c1, c3 = 1.70158, 2.70158
    return 1 + c3 * (x - 1) ** 3 + c1 * (x - 1) ** 2


def _data_base(p, r: QRectF, w: World, s: int, f: Frame, lcd: bool):
    """Plain dark base for data modes (terminals keep a hint of their identity)."""
    rad = r.width() * 0.1
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#121417" if not lcd else "#15181B"))
    p.drawPath(art.rounded(r, rad))
    k = w.kind(s)
    if k == LAVA or (k == GOAL and w.is_terminal(s)):
        col = T.pos_color() if k == GOAL else T.neg_color()
        p.setPen(art._pen(T.qc(col, 0.55), max(1.5, r.width() * 0.02)))
        p.setBrush(T.qc(col, 0.08))
        p.drawPath(art.rounded(r.adjusted(2, 2, -2, -2), rad))


def _ring(p, r, color, lcd, t):
    a = 0.65 + 0.35 * math.sin(t * 6)
    p.setPen(art._pen(T.qc(color, a), max(2.0, r.width() * 0.035)))
    p.setBrush(T.qc(color, 0.10))
    p.drawPath(art.rounded(r.adjusted(2, 2, -2, -2), r.width() * 0.1))


def _overlay(p, r: QRectF, s: int, f: Frame, mode: str, t: float, lcd: bool, lo: float, hi: float):
    w = f.world
    if w.is_wall(s) or mode == "world":
        return
    terminal = w.is_terminal(s)
    size = r.width()
    num_size = max(9.0, size * (0.17 if lcd else 0.15))
    if mode == "values":
        if terminal:
            _terminal_label(p, r, w, s, lcd)
            return
        v = f.state_value(s)
        col = T.value_color(v, lo, hi)
        inner = r.adjusted(size * 0.06, size * 0.06, -size * 0.06, -size * 0.06)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawPath(art.rounded(inner, size * 0.08))
        if not f.acted(s):
            _hatch(p, inner, size)
        ink = T.ink_for(col)
        art.text(p, r, art.fmt(v), num_size * 1.25, ink, 600, shadow=ink == T.WHITE)
        if not lcd and size > 70:
            art.text(p, QRectF(r.left(), r.bottom() - size * 0.27, r.width(), size * 0.2),
                     "V" if f.v_planner is not None else ("max Q" if f.value_kind == "max" else "Vπ"),
                     max(8, size * 0.085), T.qc(T.WHITE, 0.6), 500, mono=False)
    elif mode == "policy":
        if terminal:
            _terminal_label(p, r, w, s, lcd)
            return
        legal = f.legal(s)
        if not legal:
            return
        if not f.acted(s):
            art.text(p, r, "?", size * 0.32, T.qc(T.TEXT3, 0.9), 600, mono=False)
            return
        g = argmax_set(f.q[s], legal)
        n = len(g)
        col = QColor(T.CB["agent"] if T.setting("colorblind") else T.AGENT)
        for a in g:
            art.arrow(p, r.center(), a, size * (0.32 if n == 1 else 0.28), max(2.0, size * (0.05 if n == 1 else 0.035)),
                      col if n == 1 else T.qc(col, 0.75))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawEllipse(r.center(), size * 0.045, size * 0.045)
        if n > 1 and not lcd and size > 60:
            art.text(p, QRectF(r.left(), r.bottom() - size * 0.24, r.width(), size * 0.2), f"{n}-way tie",
                     max(8, size * 0.085), T.TEXT3, 500, mono=False, shadow=False)
    elif mode == "q":
        if terminal:
            _terminal_label(p, r, w, s, lcd)
            return
        legal = f.legal(s)
        inner = r.adjusted(size * 0.05, size * 0.05, -size * 0.05, -size * 0.05)
        best = argmax_set(f.q[s], legal) if legal and f.acted(s) else ()
        fills = {}
        for a in ACTIONS:
            poly = art.wedge(inner, a)
            if a not in legal:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor("#0D0F11"))
                p.drawPolygon(poly)
                continue
            q = f.q[s][a]
            p.setPen(art._pen("#0B0C0E", max(1.5, size * 0.022)))
            fill = T.value_color(q, lo, hi) if f.sa[s][a] or f.planner else T.mix(T.value_color(q, lo, hi), "#121417", 0.55)
            fills[a] = fill
            p.setBrush(fill)
            p.drawPolygon(poly)
        for a in best:
            p.setPen(art._pen(T.qc(T.WHITE, 0.95), max(1.6, size * 0.028)))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPolygon(art.wedge(inner, a, 0.05))
        if f.show_numbers and size >= (100 if lcd else 76):
            fs = max(8.5, size * (0.105 if lcd else 0.092))
            for a in legal:
                pt = art.wedge_label_pos(inner, a)
                box = QRectF(pt.x() - size * 0.22, pt.y() - fs * 0.7, size * 0.44, fs * 1.4)
                ink = T.ink_for(fills[a])
                art.text(p, box, art.fmt_short(f.q[s][a]), fs, ink, 600, shadow=ink == T.WHITE)
    elif mode == "visits":
        n = f.visits[s]
        mx = max(f.visits) if f.visits else 1
        if f.log_visits:
            v = math.log1p(n) / math.log1p(max(1, mx))
        else:
            v = n / max(1, mx)
        inner = r.adjusted(size * 0.06, size * 0.06, -size * 0.06, -size * 0.06)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(T.sequential().at(v))
        p.drawPath(art.rounded(inner, size * 0.08))
        art.text(p, r, _count(n), num_size * 1.2, T.WHITE if v < 0.75 else "#101215", 600, shadow=v < 0.75)
    elif mode == "td":
        inner = r.adjusted(size * 0.05, size * 0.05, -size * 0.05, -size * 0.05)
        if terminal:
            _terminal_label(p, r, w, s, lcd)
            return
        mags = [abs(x) for row in f.td for x in row]
        ref = max(mags) if mags else 1.0
        ref = max(ref, 1e-6)
        best_age, best_val = None, None
        for a in ACTIONS:
            at = f.td_at[s][a]
            if at < 0:
                continue
            age = f.now - at
            fade = math.exp(-age / TD_FADE)
            v = f.td[s][a]
            col = QColor(T.pos_color() if v >= 0 else T.neg_color())
            inten = min(1.0, abs(v) / ref) * fade
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.qc(col, 0.12 + 0.75 * inten))
            p.drawPolygon(art.wedge(inner, a, 0.08))
            if best_age is None or age < best_age:
                best_age, best_val = age, v
        if best_val is not None:
            art.text(p, r, ("δ " if size > 70 else "") + art.fmt_short(best_val), num_size, T.WHITE, 600)
    elif mode == "explore":
        if terminal:
            return
        ex = f.explore[s]
        tot = f.sa[s]
        n = sum(tot)
        if n == 0:
            return
        e = sum(ex)
        g = n - e
        # bar along the bottom: amber share explored, cyan share greedy
        bar = QRectF(r.left() + size * 0.12, r.bottom() - size * 0.16, size * 0.76, size * 0.065)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 140))
        p.drawRoundedRect(bar.adjusted(-2, -2, 2, 2), 4, 4)
        ew = bar.width() * e / n
        p.setBrush(QColor(T.explore_color()))
        p.drawRoundedRect(QRectF(bar.left(), bar.top(), ew, bar.height()), 3, 3)
        p.setBrush(QColor(T.AGENT))
        p.drawRoundedRect(QRectF(bar.left() + ew, bar.top(), bar.width() - ew, bar.height()), 3, 3)
        if size > 60:
            art.text(p, QRectF(r.left(), r.top() + size * 0.05, r.width(), size * 0.2),
                     f"{e / n:.0%} random", max(8, size * 0.095), T.explore_color(), 600, mono=False)
    elif mode == "margin":
        if terminal:
            _terminal_label(p, r, w, s, lcd)
            return
        m = f.margin(s)
        if m is None:
            return
        allm = [f.margin(x) or 0.0 for x in range(w.n_states) if not w.is_wall(x) and not w.is_terminal(x)]
        ref = max(allm) if allm else 1.0
        v = m / ref if ref > 1e-12 else 0.0
        inner = r.adjusted(size * 0.06, size * 0.06, -size * 0.06, -size * 0.06)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(T.sequential().at(v))
        p.drawPath(art.rounded(inner, size * 0.08))
        if not f.acted(s):
            _hatch(p, inner, size)
        art.text(p, r, art.fmt(m, 2).lstrip("+"), num_size * 1.15, T.WHITE if v < 0.75 else "#101215", 600,
                 shadow=v < 0.75)
    elif mode == "reward":
        rw = w.rewards
        if terminal:
            v = w.cell_reward(s)
            if rw.terminal_mode == "include":
                v += rw.step
            lab = "end"
        else:
            v = rw.step + w.cell_reward(s)
            lab = "enter"
        ref = max(abs(rw.goal), abs(rw.lava), abs(rw.bonus), abs(rw.penalty), 1e-6)
        inner = r.adjusted(size * 0.06, size * 0.06, -size * 0.06, -size * 0.06)
        p.setPen(Qt.PenStyle.NoPen)
        fill = T.diverging().at(0.5 + 0.5 * v / ref)
        p.setBrush(fill)
        p.drawPath(art.rounded(inner, size * 0.08))
        ink = T.ink_for(fill)
        art.text(p, r, art.fmt(v), num_size * 1.2, ink, 600, shadow=ink == T.WHITE)
        if size > 70 and not lcd:
            art.text(p, QRectF(r.left(), r.bottom() - size * 0.27, r.width(), size * 0.2), lab,
                     max(8, size * 0.085), T.qc(T.WHITE, 0.6), 500, mono=False)


def _terminal_label(p, r, w, s, lcd):
    v = w.cell_reward(s)
    col = T.pos_color() if v >= 0 else T.neg_color()
    size = r.width()
    art.text(p, QRectF(r.left(), r.top() + size * 0.18, r.width(), size * 0.3),
             "GOAL" if w.kind(s) == GOAL else "LAVA", max(8, size * 0.11), col, 700, mono=False, shadow=False)
    art.text(p, QRectF(r.left(), r.top() + size * 0.42, r.width(), size * 0.32), art.fmt(v),
             max(9, size * 0.17), T.TEXT, 600)


def _hatch(p, r, size):
    p.save()
    p.setClipPath(art.rounded(r, size * 0.08))
    p.setPen(art._pen(QColor(0, 0, 0, 70), max(1.0, size * 0.02)))
    step = size * 0.1
    x = r.left() - r.height()
    while x < r.right():
        p.drawLine(QPointF(x, r.bottom()), QPointF(x + r.height(), r.top()))
        x += step
    p.restore()


def _count(n: int) -> str:
    if n >= 10000:
        return f"{n / 1000:.0f}k"
    if n >= 1000:
        return f"{n / 1000:.1f}k"
    return str(n)


def _polyline(p, geom: Geometry, path, color, width, dash=False, offset=0.0):
    if len(path) < 2:
        return
    w = geom.w
    pts = []
    for s in path:
        r, c = w.rc(s)
        pts.append(geom.point(r + offset, c + offset))
    pen = art._pen(color, width)
    if dash:
        pen.setStyle(Qt.PenStyle.DashLine)
        pen.setDashPattern([2.0, 2.2])
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    pp = QPainterPath(pts[0])
    for q in pts[1:]:
        pp.lineTo(q)
    p.drawPath(pp)


def _paths(p, geom: Geometry, f: Frame, lcd: bool):
    w = f.world
    cell = geom.cell
    # well-worn transitions, width by log count
    if f.edges:
        mx = max(f.edges.values())
        for (a, b), n in f.edges.items():
            if a == b:
                continue
            ra, ca = w.rc(a)
            rb, cb = w.rc(b)
            k = math.log1p(n) / math.log1p(mx)
            p.setPen(art._pen(T.qc(T.VIOLET, 0.12 + 0.35 * k), max(1.0, cell * 0.08 * k)))
            p.drawLine(geom.point(ra, ca), geom.point(rb, cb))
    if f.best:
        _polyline(p, geom, f.best, T.qc(T.WHITE, 0.8), max(1.2, cell * 0.02), offset=-0.06)
    if f.last_success:
        _polyline(p, geom, f.last_success, T.qc(T.pos_color(), 0.85), max(1.5, cell * 0.03), dash=True, offset=0.06)
    if f.traj:
        _polyline(p, geom, f.traj, T.qc(T.AGENT, 0.9), max(2.0, cell * 0.04))


def _trails(p, geom: Geometry, f: Frame, lcd: bool):
    w = f.world
    for (s, a, s2, explored, age) in f.recent:
        if s == s2:
            continue
        fade = max(0.0, 1 - age / 10.0)
        if fade <= 0:
            continue
        col = T.explore_color() if explored else (T.CB["agent"] if T.setting("colorblind") else T.AGENT)
        ra, ca = w.rc(s)
        rb, cb = w.rc(s2)
        pa, pb = geom.point(ra, ca), geom.point(rb, cb)
        p.setPen(art._pen(T.qc(col, 0.15 * fade), geom.cell * 0.16))
        p.drawLine(pa, pb)
        p.setPen(art._pen(T.qc(col, 0.75 * fade), max(1.5, geom.cell * 0.03)))
        p.drawLine(pa, pb)


def legend_for(mode: str, frame: Frame) -> dict:
    """What the legend should show for a mode."""
    lo, hi = frame.scale
    if mode in ("values", "q"):
        return {"kind": "diverging", "lo": lo, "hi": hi,
                "title": {"values": "max Q(s,·)" if frame.value_kind == "max" and frame.v_planner is None else
                          ("V(s)" if frame.v_planner is not None else "Vπ(s)"), "q": frame.q_name}[mode]}
    if mode == "visits":
        return {"kind": "sequential", "lo": 0, "hi": max(frame.visits or [1]),
                "title": "visits" + (" (log)" if frame.log_visits else "")}
    if mode == "margin":
        return {"kind": "sequential", "lo": 0, "hi": None, "title": "best − second-best Q"}
    if mode == "td":
        return {"kind": "swatches", "items": [("better than expected", T.pos_color()),
                                               ("worse than expected", T.neg_color())], "title": "TD error δ"}
    if mode == "explore":
        return {"kind": "swatches", "items": [("explored (random)", T.explore_color()), ("greedy", T.AGENT)],
                "title": "action choice"}
    if mode == "paths":
        return {"kind": "swatches", "items": [("this episode", T.AGENT), ("last success", T.pos_color()),
                                               ("best route", T.WHITE), ("frequent", T.VIOLET)],
                "title": "paths"}
    if mode == "reward":
        return {"kind": "diverging", "lo": -1, "hi": 1, "title": "reward r(s′)"}
    if mode == "policy":
        return {"kind": "swatches", "items": [("greedy action", T.AGENT)], "title": "policy"}
    return {"kind": "none"}


def session_frame(sess, fixed_scale: bool = False) -> Frame:
    """A live frame for any session (Arena lanes, thumbnails). The Playground uses Controller.frame()."""
    w = sess.world
    ag = sess.agent
    planner = ag.model_based
    q = [list(ag.q(s)) for s in range(w.n_states)]
    v = [ag.v(s) for s in range(w.n_states)] if (planner or ag.has_v) else None
    st = sess.stats
    f = Frame(w, q, v, st.visits, st.sa, st.explore, st.td, st.td_at, sess.events, st.edges,
              sess.traj if sess.pos is not None else st.last_path, st.last_success, st.best[1], [],
              sess.shown_pos, ag.epsilon, planner, learning=not sess.evaluate_only)
    f.q_name = ag.q_name
    if fixed_scale:
        m = max(abs(w.rewards.goal), abs(w.rewards.lava), 1e-6)
        f.scale = (-m, m)
    else:
        f.scale = value_range(f)
    return f
