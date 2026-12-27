"""Whack-a-mole rules and screens, with no Qt, USB or wall clock.

The app calls update(now) about 40 times a second and draws whatever specs()
returns: one hashable spec per key (see sprites.render). Presses come in as
press(index, now) for the 3x3 grid and page(side, now) for the ◀ ▶ buttons.
update(), press() and page() return sound names for the app to play.

Key layout during play is the keypad itself: key 0 is top-left, row-major.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

ROUND = 60.0
COUNTDOWN = 3.0
GO_SHOW = 0.5
BOMB_PENALTY = 5.0
LOW_TIME = 10.0
BAR_STEPS = 24
OVER_LOCK = 1.2          # ignore presses right after the end, so a late whack doesn't skip the results

RISE = 0.12
FALL = 0.14
TAUNT = 0.22             # tongue out just before a mole escapes
HIT_HOLD = 0.46
BOOM = 0.42
WHIFF = 0.22
TINT = 0.16

LEVELS = ("easy", "normal", "hard")
# Seconds a mole stays up and between spawns, start of round -> end of round.
# A little longer than on a screen: you're reaching for physical keys.
DIFF = {
    "easy":   dict(up=(1.70, 1.00), gap=(1.05, 0.62), most=(1, 2), bomb=(.06, .10), gold=.08),
    "normal": dict(up=(1.30, 0.72), gap=(0.86, 0.44), most=(1, 3), bomb=(.08, .14), gold=.08),
    "hard":   dict(up=(1.00, 0.55), gap=(0.66, 0.32), most=(2, 4), bomb=(.10, .18), gold=.09),
}
RANKS = ((0, "Sleepy"), (150, "Rookie"), (400, "Menace"), (800, "Hero"), (1400, "Legend"))

# colours used by screen cards
SKY, CREAM, INK, ACCENT, GOLD = "#5fb8ea", "#fff3dc", "#2b1a0f", "#ff5a36", "#ffc21a"
LEVEL_BG = {"easy": "#3f9d4a", "normal": "#e09b12", "hard": "#d8452c"}


def lerp(a, b, p):
    return a + (b - a) * p


def cosmetic_change(old: tuple | None, new: tuple) -> bool:
    """True when a key only changed its timer bar or an idle animation frame (eyes, fuse).

    The keypad takes about 30 images a second, so these wait for a quiet moment;
    a mole popping up or getting bonked never waits behind them."""
    if old is None or old[0] != "field" or new[0] != "field":
        return False
    idle = ("look0", "look1", "spark0", "spark1")
    if old[3] != new[3] and not (old[3] in idle and new[3] in idle):
        return False
    return old[1:3] == new[1:3] and old[4:6] == new[4:6] and old[8:] == new[8:]


def rank(score: int) -> str:
    return [name for floor, name in RANKS if score >= floor][-1]


@dataclass
class Hole:
    phase: str = "idle"      # idle | up | hit | down | whiff
    kind: str = "mole"       # mole | gold | bomb
    since: float = 0.0       # game clock when this phase began
    until: float = 0.0       # game clock when it ends
    text: str = ""           # "+20 x2" etc, shown while hit
    vis_from: float = 1.0    # how far up it was when it started falling


@dataclass
class Stats:
    score: int = 0
    combo: int = 0
    best_combo: int = 0
    hits: int = 0
    whacks: int = 0
    gold: int = 0
    bombs: int = 0
    escaped: int = 0

    @property
    def mult(self) -> int:
        return min(5, 1 + self.combo // 5)

    @property
    def accuracy(self) -> int:
        return round(100 * self.hits / self.whacks) if self.whacks else 0


@dataclass
class Game:
    best: dict = field(default_factory=dict)
    level: str = "normal"
    rng: random.Random = field(default_factory=random.Random)

    def __post_init__(self):
        self.state = "ready"         # ready | countdown | play | paused | over
        self.holes = [Hole() for _ in range(9)]
        self.stats = Stats()
        self.clk = 0.0               # advances except while paused
        self.elapsed = 0.0           # seconds of the round used up (bombs add to it)
        self.last = None
        self.cd_start = 0.0
        self.play_start = 0.0
        self.next_spawn = 0.0
        self.last_hole = -1
        self.over_at = 0.0
        self.new_best = False
        self.tint_until = -1.0
        self.last_second = None
        self.best_changed = False

    # ------------------------------------------------------------------
    # clock
    def update(self, now: float) -> list[str]:
        dt = 0.0 if self.last is None else max(0.0, min(now - self.last, 0.1))
        self.last = now
        if self.state == "paused":
            return []
        self.clk += dt
        sounds: list[str] = []
        if self.state == "countdown":
            n = 3 - int((self.clk - self.cd_start) // 1)
            if self.clk - self.cd_start >= COUNTDOWN:
                self.state = "play"
                self.play_start = self.clk
                self.next_spawn = self.clk + GO_SHOW
                self.last_second = None
                sounds.append("go")
            elif n != self.last_second:
                self.last_second = n
                sounds.append("beep")
        elif self.state == "play":
            self.elapsed += dt
            left = self.left
            sec = math.ceil(left)
            if sec != self.last_second:
                if self.last_second is not None and 0 < sec <= 5:
                    sounds.append("tick")
                self.last_second = sec
            if left <= 0:
                sounds += self._finish()
            elif self.clk >= self.next_spawn:
                if self._spawn(demo=False):
                    sounds.append("pop")
                d = DIFF[self.level]
                self.next_spawn = self.clk + lerp(*d["gap"], self.progress) * self.rng.uniform(.75, 1.25)
        elif self.state == "ready" and self.clk >= self.next_spawn:
            self._spawn(demo=True)
            self.next_spawn = self.clk + self.rng.uniform(1.0, 2.0)
        sounds += self._tick_holes()
        return sounds

    @property
    def left(self) -> float:
        return max(0.0, ROUND - self.elapsed)

    @property
    def progress(self) -> float:
        return min(1.0, self.elapsed / ROUND)

    # ------------------------------------------------------------------
    # moles
    def _spawn(self, demo: bool) -> bool:
        d = DIFF[self.level]
        pool = (6, 7, 8) if demo else range(9)
        free = [i for i in pool if self.holes[i].phase == "idle"]
        up = sum(1 for i in pool if self.holes[i].phase == "up")
        most = 1 if demo else round(lerp(*d["most"], self.progress))
        if not free or up >= most:
            return False
        choices = [i for i in free if i != self.last_hole] or free
        i = self.rng.choice(choices)
        self.last_hole = i
        r = self.rng.random()
        if demo:
            kind = "gold" if r < .2 else "mole"
            stay = 1.6
        else:
            bp = lerp(*d["bomb"], self.progress)
            kind = "bomb" if r < bp else "gold" if r < bp + d["gold"] else "mole"
            stay = lerp(*d["up"], self.progress) * self.rng.uniform(.85, 1.15)
            stay *= .7 if kind == "gold" else 1.25 if kind == "bomb" else 1
        self.holes[i] = Hole("up", kind, self.clk, self.clk + RISE + stay)
        return True

    def _tick_holes(self) -> list[str]:
        sounds = []
        for h in self.holes:
            if h.phase in ("up", "hit", "whiff") and self.clk >= h.until:
                if h.phase == "up" and self.state == "play" and h.kind != "bomb":
                    self.stats.escaped += 1
                    if self.stats.combo >= 5:
                        sounds.append("lost")
                    self.stats.combo = 0
                if h.phase == "whiff" or (h.phase == "hit" and h.kind == "bomb"):
                    h.phase = "idle"       # nothing left in the hole to sink
                    continue
                h.vis_from = 1.0 if h.phase == "up" else .9
                h.phase, h.since, h.until = "down", self.clk, self.clk + FALL
            elif h.phase == "down" and self.clk >= h.until:
                h.phase = "idle"
        return sounds

    def _whack(self, i: int) -> list[str]:
        h, s = self.holes[i], self.stats
        s.whacks += 1
        if h.phase == "up":
            h.phase, h.since = "hit", self.clk
            if h.kind == "bomb":
                h.until = self.clk + BOOM
                h.text = "-5s"
                self.elapsed = min(ROUND, self.elapsed + BOMB_PENALTY)
                s.combo = 0
                s.bombs += 1
                self.tint_until = self.clk + TINT
                return ["boom"]
            h.until = self.clk + HIT_HOLD
            s.hits += 1
            s.combo += 1
            s.best_combo = max(s.best_combo, s.combo)
            m = s.mult
            pts = (30 if h.kind == "gold" else 10) * m
            s.score += pts
            h.text = f"+{pts}"
            sounds = ["gold"] if h.kind == "gold" else ["bonk"]
            if h.kind == "gold":
                s.gold += 1
            if s.combo % 5 == 0 and s.combo <= 20:
                sounds.append("combo")
            return sounds
        if h.phase in ("hit", "down"):
            return []           # already bonked: a double tap isn't a miss
        if s.combo >= 5:
            sounds = ["whiff", "lost"]
        else:
            sounds = ["whiff"]
        s.combo = 0
        if h.phase == "idle":
            self.holes[i] = Hole("whiff", "mole", self.clk, self.clk + WHIFF)
        return sounds

    def _demo_whack(self, i: int) -> list[str]:
        h = self.holes[i]
        if h.phase != "up":
            return []
        h.phase, h.since, h.until, h.text = "hit", self.clk, self.clk + HIT_HOLD, ""
        return ["gold" if h.kind == "gold" else "bonk"]

    # ------------------------------------------------------------------
    # flow
    def start(self, level: str | None = None) -> list[str]:
        if level in DIFF:
            self.level = level
        self.holes = [Hole() for _ in range(9)]
        self.stats = Stats()
        self.elapsed = 0.0
        self.state = "countdown"
        self.cd_start = self.clk
        self.last_second = None
        self.new_best = False
        self.tint_until = -1.0
        return []

    def pause(self) -> list[str]:
        if self.state in ("play", "countdown"):
            self.resume_to = self.state
            self.state = "paused"
            return ["pause"]
        return []

    def resume(self) -> list[str]:
        if self.state == "paused":
            self.state = self.resume_to
            return ["go"]
        return []

    def to_menu(self) -> list[str]:
        self.state = "ready"
        self.holes = [Hole() for _ in range(9)]
        self.elapsed = 0.0
        self.next_spawn = self.clk + .6
        return []

    def _finish(self) -> list[str]:
        self.state = "over"
        self.over_at = self.clk
        for h in self.holes:
            if h.phase in ("up", "hit"):
                h.vis_from, h.phase, h.since, h.until = 1.0, "down", self.clk, self.clk + FALL
        score = self.stats.score
        self.new_best = score > self.best.get(self.level, 0)
        if self.new_best:
            self.best[self.level] = score
            self.best_changed = True
        return ["end", "best"] if self.new_best and score else ["end"]

    # ------------------------------------------------------------------
    # input
    def press(self, i: int, now: float) -> list[str]:
        self.update(now)
        st = self.state
        if st == "play":
            return self._whack(i)
        if st == "ready":
            if 3 <= i <= 5:
                return self.start(LEVELS[i - 3])
            return self._demo_whack(i) if i >= 6 else []
        if st == "paused":
            return self.resume() if i == 4 else self.to_menu() if i == 3 else []
        if st == "over" and self.clk - self.over_at >= OVER_LOCK:
            return self.start() if i == 7 else self.to_menu() if i == 6 else []
        return []

    def page(self, side: str, now: float) -> list[str]:
        """◀ goes back (pause, then menu); ▶ goes forward (start, resume, play again)."""
        self.update(now)
        st = self.state
        if side == "left":
            if st in ("play", "countdown"):
                return self.pause()
            if st in ("paused", "over"):
                return self.to_menu()
            return []
        if st == "ready":
            return self.start()
        if st == "paused":
            return self.resume()
        if st == "over" and self.clk - self.over_at >= OVER_LOCK:
            return self.start()
        return []

    # ------------------------------------------------------------------
    # what to draw
    def _bar(self) -> tuple[int, bool]:
        if self.state in ("ready", "countdown"):
            return BAR_STEPS, False
        return math.ceil(self.left / ROUND * BAR_STEPS), self.left <= LOW_TIME

    def field_spec(self, i: int, bar: tuple[int, bool] | None = None, dim: bool = False) -> tuple:
        """("field", kind, vis 0-100, face, fx, text, bar, low, tint, variant)"""
        h, t = self.holes[i], self.clk
        bar, low = bar if bar is not None else self._bar()
        # Only the bomb's own key flashes: tinting all nine would queue 18 images
        # and make the next mole show up late.
        tint = "dim" if dim else "red" if h.phase == "hit" and h.kind == "bomb" and t - h.since < TINT else ""
        kind, vis, face, fx, text = "", 0, "", "", ""
        age = t - h.since
        if h.phase == "up":
            kind = h.kind
            vis = 100 if age >= RISE else (35, 70, 100)[min(2, int(age / RISE * 3))]
            if kind == "bomb":
                face = "spark%d" % (int(age / .12) % 2)
            elif h.until - t < TAUNT:
                face = "taunt"
            else:
                face = "look%d" % (int(age / .4) % 2)
        elif h.phase == "hit":
            kind, vis, text = h.kind, 100, h.text
            if h.kind == "bomb":
                kind = ""
                fx = "boom%d" % min(2, int(age / (BOOM / 3)))
            elif age < .09:
                face, fx = "squash", "burst"
            else:
                face, fx = "dizzy", "stars%d" % (int(age / .1) % 2)
        elif h.phase == "down":
            kind = h.kind
            p = min(1.0, age / FALL)
            vis = int(round(h.vis_from * (1 - p) * 3)) * 33 if p < 1 else 0
            face = "dizzy" if h.text else "look0"
            if kind == "bomb":
                face = "spark0"
        elif h.phase == "whiff":
            fx = "dust%d" % min(1, int(age / (WHIFF / 2)))
        if not vis:
            kind = face = ""
        return ("field", kind, vis, face, fx, text, bar, low, tint, i % 3)

    def specs(self) -> list[tuple]:
        st, s = self.state, self.stats
        if st == "ready":
            return [
                ("card", "", "WHACK", "", SKY, "#ffffff"),
                ("mascot", "look%d" % (int(self.clk / .6) % 2)),
                ("card", "a", "MOLE", "", SKY, "#ffffff"),
                *[("card", "play" if lv == self.level else "", lv.capitalize(),
                   f"best {self.best.get(lv, 0)}", LEVEL_BG[lv], "#ffffff") for lv in LEVELS],
                *[self.field_spec(i) for i in (6, 7, 8)],
            ]
        if st == "countdown":
            n = max(1, 3 - int((self.clk - self.cd_start) // 1))
            out = [self.field_spec(i) for i in range(9)]
            out[4] = ("card", "get ready", str(n), "", ("#d8452c", "#e09b12", "#3f9d4a")[3 - n], "#ffffff")
            return out
        if st == "play":
            bar = self._bar()
            out = [self.field_spec(i, bar) for i in range(9)]
            if self.clk - self.play_start < GO_SHOW and self.holes[4].phase == "idle":
                out[4] = ("card", "", "GO!", "", ACCENT, "#ffffff")
            return out
        if st == "paused":
            bar = self._bar()
            out = [self.field_spec(i, bar, dim=True) for i in range(9)]
            out[3] = ("card", "", "Quit", "◀", CREAM, INK)
            out[4] = ("card", "paused", "Resume", "▶", ACCENT, "#ffffff")
            out[5] = ("card", "score", str(s.score), "", CREAM, INK)
            return out
        # over
        ready = self.clk - self.over_at >= OVER_LOCK
        best = self.best.get(self.level, 0)
        return [
            ("card", "score", str(s.score), self.level, ACCENT, "#ffffff"),
            ("card", "rank", rank(s.score), "", CREAM, INK),
            ("card", "best", str(best), "NEW!" if self.new_best and s.score else "", GOLD if self.new_best and s.score else CREAM, INK),
            ("card", "hits", str(s.hits), f"{s.escaped} got away", CREAM, INK),
            ("card", "combo", str(s.best_combo), "longest", CREAM, INK),
            ("card", "accuracy", f"{s.accuracy}%", "", CREAM, INK),
            ("card", "", "Menu", "◀" if ready else "", "#2f6c35", "#ffffff"),
            ("card", "", "Again", "▶" if ready else "", "#3f9d4a" if ready else "#2f6c35", "#ffffff"),
            ("card", "golden", str(s.gold), f"{s.bombs} bombs", CREAM, INK),
        ]
