"""DOT's motion and the visual effects.

Everything here reacts to real events from the session: a recorded bump
makes DOT squash, an outcome different from what it saw before in a
deterministic world (the world changed) makes it confused, a first visit
surprises it, and so on. Nothing is scripted or faked. When the simulation
runs faster than animations can show, motion snaps instead of queueing.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QPainter, QPainterPath, QRadialGradient

from ..core.world import DELTA, World
from . import art
from . import theme as T


@dataclass
class Particle:
    r: float
    c: float
    vr: float
    vc: float
    life: float
    max_life: float
    color: str
    size: float
    kind: str = "dot"      # dot ring spark z heart paw
    grav: float = 0.0
    angle: float = 0.0     # paw prints: direction of travel (radians)


class Animator:
    def __init__(self):
        self.t = 0.0
        self.pos = (0.0, 0.0)
        self.frm = (0.0, 0.0)
        self.to = (0.0, 0.0)
        self.prog = 1.0
        self.dur = 0.25
        self.think = 0.0          # fraction of the move spent "thinking" first
        self.look_dir = (0.0, 0.0)
        self.bump_dir = None
        self.mood = "neutral"
        self.mood_until = 0.0
        self.antenna = ""
        self.squash = 0.0
        self.tilt = 0.0
        self.sink = 0.0
        self.alpha = 1.0
        self.scale_in = 1.0
        self.next_blink = 2.0
        self.blink_t = -1.0
        self.next_ear = 3.0
        self.ear_t = -1.0
        self.ear_side = 1
        self.puff = 0.0
        self.last_event_t = 0.0
        self.particles: list[Particle] = []
        self.pops: dict = {}          # cell -> 0..1 progress of a placement pop
        self.pulses: list = []        # (cell, action, color, t0, dur)
        self.rng = random.Random(7)
        self.paused = True
        self.reduced = False

    # ---- input from the controller -------------------------------------
    def place(self, world: World, s: int) -> None:
        r, c = world.rc(s)
        self.pos = self.frm = self.to = (float(r), float(c))
        self.prog = 1.0
        self.sink = 0.0
        self.alpha = 1.0

    def spawn(self, world: World, s: int) -> None:
        self.place(world, s)
        self.scale_in = 0.0
        self.mood = "neutral"
        if not self.reduced:
            r, c = world.rc(s)
            self._ring(r, c, T.AGENT, 0.5, 0.9)

    def event(self, rec, world: World, step_dur: float, visits=None) -> None:
        """React to one recorded transition."""
        self.last_event_t = self.t
        if rec.kind != "step":
            return
        fast = step_dur < 0.05
        r1, c1 = world.rc(rec.s2)
        r0, c0 = world.rc(rec.s)
        cur = self._current()
        self.frm = cur if not fast else (float(r1), float(c1))
        self.to = (float(r1), float(c1))
        self.dur = max(0.0, step_dur * 0.85)
        self.prog = 0.0 if not fast else 1.0
        # a short "thinking" pause before each move; kept brief at keypad pace so the move itself gets the frames
        self.think = 0.0 if step_dur < 0.35 or self.reduced else (0.3 if step_dur >= 0.6 else 0.15)
        dr, dc = DELTA[rec.moved if rec.moved >= 0 else rec.a]
        self.look_dir = (float(dc), float(dr))
        self.antenna = "explore" if rec.explored else "greedy"
        self.bump_dir = (dr, dc) if rec.event == "bump" else None
        self.tilt = dc * 8.0
        if fast:
            self.sink = 0.0
            self.alpha = 1.0
            if rec.event == "goal" and not self.reduced and self.rng.random() < 0.15:
                self._ring(r1, c1, T.pos_color(), 0.4, 0.6)
            return
        if rec.s2 != rec.s and not self.reduced:
            # a fading paw print where DOT just stood (desktop only: the keypad has better uses for its frames)
            side = 1 if (r0 + c0) % 2 else -1
            self.particles.append(Particle(r0 + 0.12 + dc * 0.1 * side, c0 + dr * 0.1 * side + 0.08 * side,
                                           0, 0, 1.6, 1.6, T.TEXT2, 0.09, "paw", angle=math.atan2(dr, dc)))
        if rec.note == "surprise":
            self._mood("confused", 1.4)
        elif rec.event == "bump":
            self._mood("surprised", 0.5)
            self.squash = 0.22
            self.puff = 1.0
            self._flick_ear()
            if not self.reduced:
                for _ in range(5):
                    self._spark(r0 + dr * 0.42, c0 + dc * 0.42, T.WHITE)
        elif rec.event == "goal":
            self._mood("happy", 1.2)
            self._celebrate(r1, c1)
        elif rec.event == "lava":
            self._mood("dead", 1.0)
            self.sink = 0.001
            if not self.reduced:
                for _ in range(10):
                    self._spark(r1, c1, "#FF8A4C", up=True)
        elif visits is not None and visits[rec.s2] == 1:
            self._mood("surprised", 0.7)
            if not self.reduced:
                self._ring(r1, c1, T.AGENT, 0.45, 0.7)
        elif world.cell_reward(rec.s2) > 0 and rec.event == "step":
            self._mood("happy", 0.6)
            if not self.reduced:
                for _ in range(6):
                    self._spark(r1, c1, T.pos_color(), up=True)
        if rec.u is not None and rec.u.kind == "td" and abs(rec.u.td) > 0.15 and not self.reduced:
            self.pulses.append((rec.s, rec.a, T.VIOLET, self.t, 0.7))

    def edit_pop(self, world: World, s: int, kind: str) -> None:
        self.pops[s] = 0.0
        if self.reduced:
            self.pops[s] = 1.0
            return
        r, c = world.rc(s)
        col = {"wall": "#8C949C", "lava": "#FF7A45", "goal": T.pos_color(), "bonus": T.pos_color(),
               "penalty": T.neg_color(), "mud": "#B9874D", "ice": "#9FE6FF"}.get(kind, T.TEXT3)
        for _ in range(12):
            a = self.rng.uniform(0, math.tau)
            sp = self.rng.uniform(0.6, 1.6)
            self.particles.append(Particle(r + 0.5 * math.sin(a) * 0.9, c + 0.5 * math.cos(a) * 0.9,
                                           math.sin(a) * sp, math.cos(a) * sp, 0.5, 0.5, col, 0.03))

    def reset_wave(self, world: World) -> None:
        if self.reduced:
            return
        for s in range(world.n_states):
            r, c = world.rc(s)
            d = (r + c) * 0.06
            self.pulses.append((s, -1, T.VIOLET, self.t + d, 0.6))

    def feedback(self, world: World, s: int, positive: bool) -> None:
        r, c = world.rc(s)
        col = T.pos_color() if positive else T.neg_color()
        self._mood("happy" if positive else "surprised", 0.7)
        if not self.reduced:
            self._ring(r, c, col, 0.6, 0.8)

    # ---- per frame ------------------------------------------------------
    def update(self, dt: float, paused: bool) -> None:
        self.t += dt
        self.paused = paused
        if self.prog < 1.0:
            self.prog = min(1.0, self.prog + dt / max(1e-3, self.dur))
        self.squash *= math.exp(-dt * 9)
        self.puff *= math.exp(-dt * 2.5)
        self.tilt *= math.exp(-dt * 6)
        if self.sink > 0:
            self.sink = min(1.0, self.sink + dt * 1.6)
        if self.scale_in < 1.0:
            self.scale_in = min(1.0, self.scale_in + dt * 4)
        for s in list(self.pops):
            self.pops[s] += dt * 3.2
            if self.pops[s] >= 1.0:
                del self.pops[s]
        if self.t > self.mood_until and self.mood not in ("neutral",):
            self.mood = "neutral"
        if paused and self.t - self.last_event_t > 25 and not self.reduced:
            self.mood = "sleep"
            # a few z's drift up, then DOT sleeps soundly (and the app stops repainting)
            if self.t - self.last_event_t < 90 and self.rng.random() < dt * 0.7:
                r, c = self.pos
                self.particles.append(Particle(r - 0.25, c + 0.2, -0.25, 0.12, 2.2, 2.2, T.TEXT2, 0.12, "z"))
        if self.t >= self.next_blink:
            self.blink_t = self.t
            self.next_blink = self.t + self.rng.uniform(2.2, 5.5)
        if self.t >= self.next_ear:
            if self.mood != "sleep":
                self._flick_ear()
            self.next_ear = self.t + self.rng.uniform(3.0, 8.0)
        alive = []
        for pt in self.particles:
            pt.life -= dt
            if pt.life <= 0:
                continue
            pt.vr += pt.grav * dt
            pt.r += pt.vr * dt
            pt.c += pt.vc * dt
            alive.append(pt)
        self.particles = alive[-300:]
        self.pulses = [x for x in self.pulses if self.t - x[3] < x[4]]
        self.pos = self._current()

    def busy(self) -> bool:
        """Event-driven motion that needs full frame rate. Sleep z's are ambient and don't count."""
        return bool(any(pt.kind not in ("z", "paw") for pt in self.particles) or self.pulses or self.pops
                    or self.prog < 1.0 or self.squash > 0.01 or self.puff > 0.05
                    or self.sink not in (0.0, 1.0) or self.scale_in < 1.0)

    def _current(self):
        if self.prog >= 1.0:
            return self.to
        k = self.prog
        if self.think > 0:
            k = max(0.0, (k - self.think) / (1 - self.think))
        k = k * k * (3 - 2 * k)
        return (self.frm[0] + (self.to[0] - self.frm[0]) * k, self.frm[1] + (self.to[1] - self.frm[1]) * k)

    def agent(self):
        r, c = self.pos
        if self.bump_dir is not None and self.prog < 1.0:
            k = self.prog
            if self.think:
                k = max(0.0, (k - self.think) / (1 - self.think))
            d = math.sin(k * math.pi) * 0.2
            r += self.bump_dir[0] * d
            c += self.bump_dir[1] * d
        look = (0.0, 0.0)
        if self.prog < 1.0 or self.t - self.last_event_t < 0.6:
            look = self.look_dir
        elif self.mood == "neutral":
            ph = self.t * 0.35
            look = (0.6 * math.sin(ph * 1.3) * (math.sin(ph * 0.7) > 0.3), 0.3 * math.sin(ph * 0.9))
        blink = 0.0
        if self.blink_t >= 0:
            bt = self.t - self.blink_t
            if bt < 0.14:
                blink = math.sin(bt / 0.14 * math.pi)
        mood = self.mood
        if self.prog < 1.0 and self.think and self.prog < self.think and mood == "neutral":
            mood = "think"
        t = self.t
        if self.reduced:
            breathe = 0.0
        elif mood == "sleep":
            breathe = math.sin(t * 1.3) * 0.02          # slow, deep breaths
        else:
            breathe = math.sin(t * 2.1) * 0.012
        hop = 0.0
        walk = -1.0
        moving = self.prog < 1.0 and self.bump_dir is None
        if moving and not self.reduced:
            k = self.prog
            if self.think:
                k = max(0.0, (k - self.think) / (1 - self.think))
            hop = math.sin(k * math.pi) * 0.06
            if k > 0:
                walk = k                                  # one paw, then the other
        tilt = self.tilt
        if mood == "happy" and not self.reduced:
            hop += abs(math.sin(t * 9)) * 0.05
            tilt += math.sin(t * 9) * 5                   # happy wiggle
        # the tail tells you how DOT feels: lazy sway, busy swish, wild wag, slow thinking flick
        if self.reduced:
            tail = 0.3
        elif mood == "happy":
            tail = math.sin(t * 11)
        elif mood == "think":
            tail = 0.4 + 0.25 * math.sin(t * 6)
        elif mood == "sleep":
            tail = math.sin(t * 0.8) * 0.3
        elif moving:
            tail = math.sin(t * 6) * 0.8
        else:
            tail = math.sin(t * 1.6) * 0.6 + math.sin(t * 0.37) * 0.2
        ear = 0.0
        if self.ear_t >= 0 and not self.reduced:
            et = t - self.ear_t
            if et < 0.28:
                ear = self.ear_side * math.sin(et / 0.28 * math.pi)
        pose = art.Pose(look=look, blink=blink, mood=mood, squash=self.squash, tilt=tilt,
                        bob=breathe + hop, antenna=self.antenna, glow=0.5 if mood == "happy" else 0.0,
                        alpha=self.alpha * (1 - 0.6 * self.sink), sink=self.sink,
                        scale=0.4 + 0.6 * _ease_out(self.scale_in),
                        tail=tail, ear=ear, walk=walk, puff=min(1.0, self.puff))
        return (r, c, pose)

    # ---- effects ----------------------------------------------------------
    def _flick_ear(self) -> None:
        self.ear_t = self.t
        self.ear_side = self.rng.choice((-1, 1))

    def _mood(self, mood: str, dur: float) -> None:
        self.mood = mood
        self.mood_until = self.t + dur

    def _spark(self, r, c, color, up=False):
        a = self.rng.uniform(0, math.tau)
        sp = self.rng.uniform(0.4, 1.3)
        vr = -abs(math.sin(a)) * sp * 1.4 if up else math.sin(a) * sp
        self.particles.append(Particle(r, c, vr, math.cos(a) * sp * 0.7, 0.55, 0.55, color, 0.025,
                                       "spark", grav=2.2 if up else 0.0))

    def _ring(self, r, c, color, size, life):
        self.particles.append(Particle(r, c, 0, 0, life, life, color, size, "ring"))

    def _celebrate(self, r, c):
        if self.reduced:
            return
        self._ring(r, c, T.pos_color(), 0.6, 0.9)
        for k in range(18):
            a = k / 18 * math.tau + self.rng.uniform(-0.15, 0.15)
            sp = self.rng.uniform(1.0, 2.0)
            col = self.rng.choice([T.pos_color(), T.AGENT, T.WHITE])
            self.particles.append(Particle(r, c, math.sin(a) * sp - 0.6, math.cos(a) * sp, 0.9, 0.9, col,
                                           0.028, "spark", grav=2.5))
        for k in range(3):                       # and a few hearts float up
            self.particles.append(Particle(r - 0.25, c + (k - 1) * 0.22, -0.55 - 0.15 * k, (k - 1) * 0.12,
                                           1.3, 1.3, "#FF8FA6", 0.1, "heart", grav=0.15))

    def paint(self, p: QPainter, geom) -> None:
        cell = geom.cell
        for pt in self.particles:
            k = pt.life / pt.max_life
            pos = geom.point(pt.r, pt.c)
            col = QColor(pt.color)
            if pt.kind == "ring":
                rad = cell * pt.size * (1.2 - k)
                p.setPen(art._pen(T.qc(col, 0.8 * k), max(1.5, cell * 0.03 * k)))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(pos, rad, rad)
            elif pt.kind == "heart":
                hs = cell * pt.size * (0.7 + 0.5 * min(1.0, (1 - k) * 4)) * (1 + 0.08 * math.sin(self.t * 12))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(T.qc(col, min(1.0, k * 1.6)))
                p.drawPath(_heart(pos, hs))
            elif pt.kind == "paw":
                if getattr(geom, "lcd", False):
                    continue
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(T.qc(col, 0.35 * k))
                p.save()
                p.translate(pos)
                p.rotate(math.degrees(pt.angle) + 90)
                u = cell * pt.size
                p.drawEllipse(QPointF(0, u * 0.25), u * 0.42, u * 0.34)
                for tx, ty in ((-0.42, -0.25), (-0.14, -0.52), (0.14, -0.52), (0.42, -0.25)):
                    p.drawEllipse(QPointF(tx * u, ty * u), u * 0.15, u * 0.18)
                p.restore()
            elif pt.kind == "z":
                art.text(p, QRectF(pos.x() - cell * 0.15, pos.y() - cell * 0.15, cell * 0.3, cell * 0.3), "z",
                         cell * pt.size * (1.4 - k * 0.5), T.qc(col, 0.8 * k), 600, mono=False, shadow=False)
            else:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(T.qc(col, k))
                rad = max(1.0, cell * pt.size * (0.5 + 0.5 * k))
                p.drawEllipse(pos, rad, rad)
        for (s, a, color, t0, dur) in self.pulses:
            age = self.t - t0
            if age < 0:
                continue
            k = 1 - age / dur
            rect = geom.rect(s)
            if rect is None:
                continue
            col = QColor(color)
            if a < 0:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(T.qc(col, 0.35 * k))
                p.drawPath(art.rounded(rect, rect.width() * 0.1))
            else:
                p.setPen(art._pen(T.qc(col, 0.9 * k), max(1.5, cell * 0.03)))
                p.setBrush(T.qc(col, 0.35 * k))
                p.drawPolygon(art.wedge(rect.adjusted(6, 6, -6, -6), a, 0.08))


def _heart(c: QPointF, s: float) -> QPainterPath:
    path = QPainterPath()
    x, y = c.x(), c.y()
    path.moveTo(x, y + s * 0.45)
    path.cubicTo(x - s * 0.9, y - s * 0.1, x - s * 0.45, y - s * 0.75, x, y - s * 0.3)
    path.cubicTo(x + s * 0.45, y - s * 0.75, x + s * 0.9, y - s * 0.1, x, y + s * 0.45)
    return path


def _ease_out(x: float) -> float:
    return 1 - (1 - x) ** 3
