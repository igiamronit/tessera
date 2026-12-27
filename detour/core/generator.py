"""Procedural worlds. Every preset is checked for solvability before it is returned."""

from __future__ import annotations

import random

from .world import (BONUS, CONVEYOR, FLOOR, GOAL, ICE, LAVA, MUD, PENALTY, WALL, Cell, World)

PRESETS = {
    "easy": "Easy: a small open world with a couple of walls.",
    "medium": "Medium: walls, a lava pit and some rough terrain.",
    "difficult": "Difficult: a larger maze with lava and dead ends.",
    "stochastic": "Stochastic: slippery floors and ice, so plans can go wrong.",
    "deceptive": "Deceptive reward: a tempting small reward on the way to a better goal.",
    "nonstationary": "Non-stationary: a world whose walls move every few dozen episodes.",
}


def _place(rng, cells, free, kind, n, value=None):
    rng.shuffle(free)
    for _ in range(min(n, len(free))):
        s = free.pop()
        cells[s] = Cell(kind, value)


def generate(preset: str = "medium", rows: int = 0, cols: int = 0, seed: int = 0) -> World:
    if preset not in PRESETS:
        raise ValueError(f"unknown preset {preset!r}")
    rng = random.Random(f"{preset}:{rows}:{cols}:{seed}")
    size = {"easy": 3, "medium": 5, "difficult": 7, "stochastic": 5, "deceptive": 5,
            "nonstationary": 5}[preset]
    rows = rows or size
    cols = cols or size
    for attempt in range(500):
        n = rows * cols
        cells = [Cell(FLOOR) for _ in range(n)]
        corners = [0, cols - 1, n - cols, n - 1]
        start = rng.choice(corners)
        r0, c0 = divmod(start, cols)
        goal = (rows - 1 - r0) * cols + (cols - 1 - c0)       # the opposite corner
        cells[goal] = Cell(GOAL)
        free = [s for s in range(n) if s not in (start, goal)]
        density = {"easy": 0.15, "medium": 0.2, "difficult": 0.28, "stochastic": 0.12,
                   "deceptive": 0.15, "nonstationary": 0.18}[preset]
        _place(rng, cells, free, WALL, int(density * n), None)
        if preset in ("medium", "difficult", "stochastic"):
            _place(rng, cells, free, LAVA, max(1, n // 12), None)
        if preset in ("medium", "difficult"):
            _place(rng, cells, free, MUD, max(1, n // 10), None)
        if preset == "stochastic":
            _place(rng, cells, free, ICE, max(2, n // 6), None)
        if preset == "deceptive":
            near = [s for s in free if abs(s // cols - r0) + abs(s % cols - c0) == 1]
            if near:
                cells[near[0]] = Cell(BONUS, 0.25)
                free.remove(near[0])
            _place(rng, cells, free, PENALTY, 1, None)
        w = World(rows, cols, cells, start, name=f"{preset.capitalize()} #{seed}")
        if preset == "stochastic":
            w.dynamics.slip = 0.1
            w.dynamics.ice_slip = 0.4
        if preset == "difficult":
            w.dynamics.max_steps = 200
        if preset == "nonstationary":
            w.dynamics.drift_every = 40
            w.dynamics.drift_walls = 2
        w.invalidate()
        if w.solvable():
            path = w.shortest_path()
            # demand a non-trivial route for the harder presets
            if preset in ("difficult",) and path and len(path) < rows + cols - 1:
                continue
            return w
    raise RuntimeError("could not generate a solvable world")


def shuffle_walls(world: World, rng: random.Random, n: int = 2) -> list[tuple[int, str]]:
    """Plan moving up to n walls to empty cells, keeping the world solvable.

    Returns [(cell, new_kind)] to apply (an empty list if no valid move was found).
    The world itself is not changed, so the caller can apply it as a recorded edit."""
    for _ in range(200):
        w = world.copy()
        walls = [s for s in range(w.n_states) if w.cells[s].kind == WALL]
        empty = [s for s in range(w.n_states) if w.cells[s].kind == FLOOR and s != w.start]
        if not walls or not empty:
            return []
        plan = []
        for _ in range(min(n, len(walls))):
            a = rng.choice(walls)
            b = rng.choice(empty)
            walls.remove(a)
            empty.remove(b)
            w.cells[a] = Cell(FLOOR)
            w.cells[b] = Cell(WALL)
            plan += [(a, FLOOR), (b, WALL)]
        w.invalidate()
        if w.solvable():
            return plan
    return []
