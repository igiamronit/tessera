"""The GridWorld: cells, rewards, dynamics and the exact transition model.

Everything here is plain Python with no Qt and no hardware, so it can be
tested and run headless.

Conventions
-----------
* A state is the index of a cell, ``s = row * cols + col``.
* Actions are ``UP, RIGHT, DOWN, LEFT`` = ``0, 1, 2, 3``.
* The agent always knows which state it is in (full observability). Every
  dynamic in this module depends only on the current cell and the action,
  so the process is a true Markov decision process.

Reward definition (see docs/detour/math.md)
------------------------------------
For a transition s --a--> s':

* if s' is a terminal cell (goal or lava):
    ``terminal_mode == "replace"`` (default): r = terminal reward
    ``terminal_mode == "include"``:           r = step cost + terminal reward
* otherwise:
    r = base + entry(s')
  where base is the step cost, or the invalid-move penalty if the move was
  blocked (a wall or the edge of the world), and entry(s') is the reward for
  entering s' (bonus and penalty tiles, the extra cost of rough terrain).

A blocked move is a self-loop (s' = s). An agent standing on a bonus tile
that bumps into a wall does NOT collect the bonus again, because it did not
enter the tile.

Invalid actions (``action_model``)
----------------------------------
* ``"bump"`` (default): all four actions are always available; a blocked move
  keeps the agent where it is and costs the invalid-move penalty.
* ``"mask"``: the agent is only offered moves that do not hit a wall or the
  edge. If a slip pushes it into one anyway, it stays put and pays the
  ordinary step cost. A cell with no legal moves ends the episode as
  ``"stuck"`` (a truncation, not a terminal state).

Stochastic floors
-----------------
With slip probability p (the global ``slip``, or ``ice_slip`` on ice), the
intended action is replaced by one of the two perpendicular actions, each with
probability p/2. ``outcomes`` lists the exact distribution, which the planners
use and the tests check.
"""

from __future__ import annotations

import random
from collections import deque
from dataclasses import asdict, dataclass, field, fields
from typing import Iterable, Optional

UP, RIGHT, DOWN, LEFT = 0, 1, 2, 3
ACTIONS = (UP, RIGHT, DOWN, LEFT)
N_ACTIONS = 4
ACTION_NAMES = ("Up", "Right", "Down", "Left")
ACTION_ARROWS = ("↑", "→", "↓", "←")
DELTA = ((-1, 0), (0, 1), (1, 0), (0, -1))
PERPENDICULAR = ((LEFT, RIGHT), (UP, DOWN), (LEFT, RIGHT), (UP, DOWN))

# Cell kinds. The start is a position, not a kind: it always sits on floor-like ground.
FLOOR = "floor"
WALL = "wall"
GOAL = "goal"
LAVA = "lava"
BONUS = "bonus"        # positive reward tile, paid every time it is entered
PENALTY = "penalty"    # negative reward tile, paid every time it is entered
MUD = "mud"            # rough terrain: entering costs extra
ICE = "ice"            # slippery: actions taken here can slip sideways
CONVEYOR = "conveyor"  # entering pushes the agent one more cell (param = direction)

KINDS = (FLOOR, WALL, GOAL, LAVA, BONUS, PENALTY, MUD, ICE, CONVEYOR)
TERMINAL_KINDS = (GOAL, LAVA)
KIND_LABELS = {
    FLOOR: "Floor", WALL: "Wall", GOAL: "Goal", LAVA: "Lava", BONUS: "Reward",
    PENALTY: "Hazard", MUD: "Rough terrain", ICE: "Ice", CONVEYOR: "Conveyor",
}
KIND_BLURBS = {
    FLOOR: "Ordinary ground. Each move costs the step cost.",
    WALL: "Blocks movement. Walking into it is an invalid move.",
    GOAL: "Terminal. Ends the episode with the goal reward.",
    LAVA: "Terminal. Ends the episode with the lava reward.",
    BONUS: "Pays a reward every time the agent steps onto it. Not terminal.",
    PENALTY: "Costs a penalty every time the agent steps onto it. Not terminal.",
    MUD: "Rough terrain. Entering costs extra on top of the step cost.",
    ICE: "Slippery. Actions taken here can slide sideways.",
    CONVEYOR: "Pushes the agent one more cell in its direction.",
}

EVENT_STEP, EVENT_BUMP, EVENT_GOAL, EVENT_LAVA = "step", "bump", "goal", "lava"


@dataclass
class Rewards:
    goal: float = 1.0
    lava: float = -1.0
    step: float = -0.02
    bump: float = -0.05
    bonus: float = 0.3
    penalty: float = -0.3
    mud: float = -0.1                 # extra cost for entering rough terrain
    terminal_mode: str = "replace"    # "replace" or "include"


@dataclass
class Dynamics:
    action_model: str = "bump"        # "bump" or "mask"
    slip: float = 0.0                 # slip probability on every cell
    ice_slip: float = 0.3             # slip probability on ice
    max_steps: int = 100              # time limit: the episode is truncated after this
    lava_mode: str = "terminal"       # "terminal", or "restart": pay the lava reward and go back to the start
    drift_every: int = 0              # non-stationary worlds: move some walls every N episodes (0 = never)
    drift_walls: int = 2              # how many walls move each time


@dataclass
class Cell:
    kind: str = FLOOR
    value: Optional[float] = None     # overrides the default reward for this kind
    direction: int = RIGHT            # conveyors only

    def copy(self) -> "Cell":
        return Cell(self.kind, self.value, self.direction)

    def to_dict(self) -> dict:
        d = {"kind": self.kind}
        if self.value is not None:
            d["value"] = self.value
        if self.kind == CONVEYOR:
            d["direction"] = self.direction
        return d


class WorldError(ValueError):
    pass


@dataclass
class Outcome:
    p: float
    s2: int
    r: float
    event: str        # step / bump / goal / lava
    terminal: bool


@dataclass
class World:
    rows: int = 3
    cols: int = 3
    cells: list = field(default_factory=list)
    start: int = 0
    rewards: Rewards = field(default_factory=Rewards)
    dynamics: Dynamics = field(default_factory=Dynamics)
    name: str = "Untitled world"
    version: int = 0                  # bumped on every edit

    def __post_init__(self) -> None:
        if not (1 <= self.rows <= 32 and 1 <= self.cols <= 32):
            raise WorldError("worlds are 1x1 to 32x32")
        if not self.cells:
            self.cells = [Cell() for _ in range(self.rows * self.cols)]
        if len(self.cells) != self.rows * self.cols:
            raise WorldError("cell count does not match the dimensions")
        if not 0 <= self.start < self.n_states:
            raise WorldError("start is outside the world")
        if self.cells[self.start].kind in (WALL, GOAL, LAVA):
            raise WorldError("the start must be on open, non-terminal ground")
        self._cache: dict = {}

    # ---- geometry ------------------------------------------------------
    @property
    def n_states(self) -> int:
        return self.rows * self.cols

    def rc(self, s: int) -> tuple[int, int]:
        return divmod(s, self.cols)

    def index(self, r: int, c: int) -> int:
        return r * self.cols + c

    def inside(self, r: int, c: int) -> bool:
        return 0 <= r < self.rows and 0 <= c < self.cols

    def kind(self, s: int) -> str:
        return self.cells[s].kind

    def is_terminal(self, s: int) -> bool:
        k = self.cells[s].kind
        return k == GOAL or (k == LAVA and self.dynamics.lava_mode == "terminal")

    def is_wall(self, s: int) -> bool:
        return self.cells[s].kind == WALL

    def neighbour(self, s: int, a: int) -> Optional[int]:
        """The cell a move leads to, or None if it is blocked (edge or wall)."""
        r, c = self.rc(s)
        dr, dc = DELTA[a]
        r2, c2 = r + dr, c + dc
        if not self.inside(r2, c2):
            return None
        s2 = self.index(r2, c2)
        if self.cells[s2].kind == WALL:
            return None
        return s2

    def legal_actions(self, s: int) -> tuple[int, ...]:
        if self.dynamics.action_model == "mask":
            key = ("legal", s)
            hit = self._cache.get(key)
            if hit is None:
                hit = tuple(a for a in ACTIONS if self.neighbour(s, a) is not None)
                self._cache[key] = hit
            return hit
        return ACTIONS

    def cell_reward(self, s: int) -> float:
        """Reward for entering cell s (not counting the base step cost)."""
        cell = self.cells[s]
        rw = self.rewards
        default = {GOAL: rw.goal, LAVA: rw.lava, BONUS: rw.bonus,
                   PENALTY: rw.penalty, MUD: rw.mud}.get(cell.kind, 0.0)
        return default if cell.value is None else cell.value

    def slip_prob(self, s: int) -> float:
        if self.cells[s].kind == ICE:
            return min(1.0, max(0.0, self.dynamics.ice_slip))
        return min(1.0, max(0.0, self.dynamics.slip))

    # ---- dynamics ------------------------------------------------------
    def _move(self, s: int, a: int, legal: tuple) -> tuple[int, float, str, bool]:
        """Deterministic result of actually moving in direction a from s."""
        rw = self.rewards
        s2 = self.neighbour(s, a)
        if s2 is None:
            # Blocked: self-loop. In mask mode the agent never chose this, a slip did.
            cost = rw.step if (self.dynamics.action_model == "mask") else rw.bump
            return s, cost, EVENT_BUMP, False
        cell = self.cells[s2]
        if cell.kind == CONVEYOR:
            pushed = self.neighbour(s2, cell.direction)
            if pushed is not None:
                s2 = pushed
                cell = self.cells[s2]
        if cell.kind == LAVA and self.dynamics.lava_mode == "restart":
            pen = self.cell_reward(s2)
            r = pen if rw.terminal_mode == "replace" else rw.step + pen
            return self.start, r, EVENT_LAVA, False
        if cell.kind in TERMINAL_KINDS:
            term = self.cell_reward(s2)
            r = term if rw.terminal_mode == "replace" else rw.step + term
            return s2, r, (EVENT_GOAL if cell.kind == GOAL else EVENT_LAVA), True
        return s2, rw.step + self.cell_reward(s2), EVENT_STEP, False

    def outcomes(self, s: int, a: int) -> list[Outcome]:
        """The exact next-state distribution p(s', r | s, a), merged by (s', r)."""
        key = ("out", s, a)
        hit = self._cache.get(key)
        if hit is not None:
            return hit
        if self.is_terminal(s):
            res = [Outcome(1.0, s, 0.0, EVENT_STEP, True)]
        else:
            legal = self.legal_actions(s)
            p_slip = self.slip_prob(s)
            dist: list[tuple[float, int]] = [(1.0 - p_slip, a)]
            if p_slip > 0:
                for b in PERPENDICULAR[a]:
                    dist.append((p_slip / 2, b))
            merged: dict = {}
            for p, b in dist:
                if p <= 0:
                    continue
                s2, r, ev, term = self._move(s, b, legal)
                k = (s2, round(r, 12), ev, term)
                merged[k] = merged.get(k, 0.0) + p
            res = [Outcome(p, s2, r, ev, term) for (s2, r, ev, term), p in merged.items()]
        self._cache[key] = res
        return res

    def sample(self, s: int, a: int, rng: random.Random) -> tuple[int, float, str, bool, int]:
        """One sampled transition: (s', r, event, terminal, actual direction moved)."""
        legal = self.legal_actions(s)
        p_slip = self.slip_prob(s)
        moved = a
        if p_slip > 0:
            u = rng.random()
            if u < p_slip:
                moved = PERPENDICULAR[a][0] if u < p_slip / 2 else PERPENDICULAR[a][1]
        s2, r, ev, term = self._move(s, moved, legal)
        return s2, r, ev, term, moved

    @property
    def stochastic(self) -> bool:
        if self.dynamics.slip > 0:
            return True
        return self.dynamics.ice_slip > 0 and any(c.kind == ICE for c in self.cells)

    # ---- analysis ------------------------------------------------------
    def reachable(self, frm: Optional[int] = None) -> set[int]:
        """States reachable from `frm` with positive probability (terminals included, not expanded)."""
        frm = self.start if frm is None else frm
        seen = {frm}
        q = deque([frm])
        while q:
            s = q.popleft()
            if self.is_terminal(s):
                continue
            for a in self.legal_actions(s):
                for o in self.outcomes(s, a):
                    if o.p > 0 and o.s2 not in seen:
                        seen.add(o.s2)
                        q.append(o.s2)
        return seen

    def goals(self) -> list[int]:
        return [s for s in range(self.n_states) if self.cells[s].kind == GOAL]

    def solvable(self) -> bool:
        reach = self.reachable()
        return any(g in reach for g in self.goals())

    def shortest_path(self, frm: Optional[int] = None) -> Optional[list[int]]:
        """Fewest-moves path to a goal, ignoring slips (for the 'unreachable' explanation)."""
        frm = self.start if frm is None else frm
        prev = {frm: None}
        q = deque([frm])
        while q:
            s = q.popleft()
            if self.cells[s].kind == GOAL:
                path = [s]
                while prev[path[-1]] is not None:
                    path.append(prev[path[-1]])
                return path[::-1]
            if self.is_terminal(s):
                continue
            for a in ACTIONS:
                s2, _, _, _ = self._move(s, a, ACTIONS)
                if s2 not in prev:
                    prev[s2] = s
                    q.append(s2)
        return None

    def validate(self) -> list[str]:
        """Human-readable problems. An empty list means a playable world."""
        problems = []
        if not self.goals():
            problems.append("There is no goal, so no episode can succeed.")
        elif not self.solvable():
            problems.append("No goal can be reached from the start.")
        return problems

    # ---- editing -------------------------------------------------------
    def set_cell(self, s: int, kind: str, value: Optional[float] = None,
                 direction: Optional[int] = None) -> bool:
        """Change one cell. Returns False if nothing changed. Raises WorldError if not allowed."""
        if kind not in KINDS:
            raise WorldError(f"unknown cell kind {kind!r}")
        if s == self.start and kind in (WALL, GOAL, LAVA):
            raise WorldError("Move the start before putting a wall, goal or lava there.")
        cell = self.cells[s]
        new = Cell(kind, value, cell.direction if direction is None else direction)
        if new == cell:
            return False
        self.cells[s] = new
        self._touch()
        return True

    def set_start(self, s: int) -> bool:
        if self.cells[s].kind in (WALL, GOAL, LAVA):
            raise WorldError("The start has to be on open ground.")
        if s == self.start:
            return False
        self.start = s
        self._touch()
        return True

    def _touch(self) -> None:
        self.version += 1
        self._cache.clear()

    def invalidate(self) -> None:
        """Call after changing rewards or dynamics in place."""
        self._touch()

    # ---- copies and files ---------------------------------------------
    def copy(self) -> "World":
        w = World(self.rows, self.cols, [c.copy() for c in self.cells], self.start,
                  Rewards(**asdict(self.rewards)), Dynamics(**asdict(self.dynamics)),
                  self.name, self.version)
        return w

    def signature(self) -> tuple:
        """Everything that affects the MDP (for detecting edits)."""
        return (self.rows, self.cols, self.start, tuple((c.kind, c.value, c.direction) for c in self.cells),
                tuple(asdict(self.rewards).items()), tuple(asdict(self.dynamics).items()))

    def to_dict(self) -> dict:
        return {
            "name": self.name, "rows": self.rows, "cols": self.cols, "start": self.start,
            "cells": [c.to_dict() for c in self.cells],
            "rewards": asdict(self.rewards), "dynamics": asdict(self.dynamics),
        }

    @classmethod
    def from_dict(cls, d: dict) -> "World":
        try:
            rows, cols = int(d["rows"]), int(d["cols"])
            cells = []
            for c in d["cells"]:
                kind = c.get("kind", FLOOR)
                if kind not in KINDS:
                    raise WorldError(f"unknown cell kind {kind!r}")
                v = c.get("value")
                direction = int(c.get("direction", RIGHT))
                if direction not in ACTIONS:
                    raise WorldError("bad conveyor direction")
                cells.append(Cell(kind, None if v is None else float(v), direction))
            rw = _dataclass_from(Rewards, d.get("rewards", {}))
            dy = _dataclass_from(Dynamics, d.get("dynamics", {}))
            if rw.terminal_mode not in ("replace", "include"):
                raise WorldError("terminal_mode must be 'replace' or 'include'")
            if dy.action_model not in ("bump", "mask"):
                raise WorldError("action_model must be 'bump' or 'mask'")
            if dy.lava_mode not in ("terminal", "restart"):
                raise WorldError("lava_mode must be 'terminal' or 'restart'")
            if not 1 <= dy.max_steps <= 100000:
                raise WorldError("max_steps must be 1..100000")
            return cls(rows, cols, cells, int(d.get("start", 0)), rw, dy, str(d.get("name", "World")))
        except (KeyError, TypeError) as e:
            raise WorldError(f"malformed world: {e}") from e

    @classmethod
    def parse(cls, text: str, name: str = "World", **kw) -> "World":
        """Build a world from a small text map, one row per line:

        ``.`` floor, ``#`` wall, ``G`` goal, ``L`` lava, ``S`` start, ``+`` reward,
        ``-`` hazard, ``m`` rough terrain, ``i`` ice, ``> < ^ v`` conveyors.
        A ``:value`` suffix overrides that cell's reward, e.g. ``G:0.3``."""
        lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]
        rows, cols = len(lines), len(lines[0].split())
        cells, start = [], 0
        sym = {".": FLOOR, "#": WALL, "G": GOAL, "L": LAVA, "+": BONUS, "-": PENALTY,
               "m": MUD, "i": ICE}
        conv = {">": RIGHT, "<": LEFT, "^": UP, "v": DOWN}
        for r, ln in enumerate(lines):
            toks = ln.split()
            if len(toks) != cols:
                raise WorldError("ragged map")
            for c, t in enumerate(toks):
                value = None
                if ":" in t:
                    t, v = t.split(":", 1)
                    value = float(v)
                if t == "S":
                    start = r * cols + c
                    cells.append(Cell(FLOOR))
                elif t in conv:
                    cells.append(Cell(CONVEYOR, None, conv[t]))
                elif t in sym:
                    cells.append(Cell(sym[t], value))
                else:
                    raise WorldError(f"unknown map symbol {t!r}")
        w = cls(rows, cols, cells, start, name=name)
        for k, v in kw.items():
            if hasattr(w.rewards, k):
                setattr(w.rewards, k, v)
            elif hasattr(w.dynamics, k):
                setattr(w.dynamics, k, v)
            else:
                raise WorldError(f"unknown world option {k}")
        w.invalidate()
        return w

    def to_text(self) -> str:
        rev = {FLOOR: ".", WALL: "#", GOAL: "G", LAVA: "L", BONUS: "+", PENALTY: "-", MUD: "m", ICE: "i"}
        conv = {RIGHT: ">", LEFT: "<", UP: "^", DOWN: "v"}
        out = []
        for r in range(self.rows):
            row = []
            for c in range(self.cols):
                s = self.index(r, c)
                cell = self.cells[s]
                if s == self.start:
                    row.append("S")
                elif cell.kind == CONVEYOR:
                    row.append(conv[cell.direction])
                else:
                    row.append(rev[cell.kind] + ("" if cell.value is None else f":{cell.value:g}"))
            out.append(" ".join(row))
        return "\n".join(out)


def _dataclass_from(cls, d: dict):
    names = {f.name: f.type for f in fields(cls)}
    kw = {}
    for k, v in d.items():
        if k not in names:
            continue
        default = getattr(cls(), k)
        if isinstance(default, bool):
            kw[k] = bool(v)
        elif isinstance(default, int):
            kw[k] = int(v)
        elif isinstance(default, float):
            kw[k] = float(v)
        else:
            kw[k] = str(v)
    return cls(**kw)


def affected_pairs(world: World, cells: Iterable[int]) -> set[tuple[int, int]]:
    """State-action pairs whose outcome can involve the given cells.

    Used by the 'reset affected estimates' option after an edit: the pairs
    that start in a changed cell, and the pairs whose move (or slip, or
    conveyor push) could land in or bounce off one."""
    cells = set(cells)
    pairs = set()
    for s in range(world.n_states):
        for a in ACTIONS:
            if s in cells:
                pairs.add((s, a))
                continue
            r, c = world.rc(s)
            for b in (a, *PERPENDICULAR[a]):
                dr, dc = DELTA[b]
                r2, c2 = r + dr, c + dc
                if world.inside(r2, c2):
                    t = world.index(r2, c2)
                    if t in cells:
                        pairs.add((s, a))
                        break
                    if world.cells[t].kind == CONVEYOR:
                        dr2, dc2 = DELTA[world.cells[t].direction]
                        if world.inside(r2 + dr2, c2 + dc2) and world.index(r2 + dr2, c2 + dc2) in cells:
                            pairs.add((s, a))
                            break
    return pairs
