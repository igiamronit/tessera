"""Model-based planning: value iteration, policy iteration, and the referee.

These are the only agents that read the world's true transition model. In
the app they advance by Bellman *sweeps* over all states, not by sampled
transitions, and the UI labels them that way. Once converged they act
greedily in the world to show what the plan does.

``solve`` is the referee: an exact optimal solution used for metrics
(regret, recovery after an edit, challenge scores, "is the goal still
reachable"). It is never shown to a learning agent.
"""

from __future__ import annotations

import random
from typing import Optional

from .agents import ALGORITHMS, Agent, Decision, Params, Update, argmax_set
from .world import ACTIONS, N_ACTIONS, World

MAX_SWEEPS = 20000


def backup(world: World, V: list, s: int, a: int, gamma: float) -> float:
    """One-step lookahead q(s, a) = sum_s' p(s', r | s, a) [r + gamma V(s')] (no bootstrap past a terminal)."""
    total = 0.0
    for o in world.outcomes(s, a):
        total += o.p * (o.r + (0.0 if o.terminal else gamma * V[o.s2]))
    return total


def _actionable(world: World, s: int) -> tuple:
    if world.is_terminal(s) or world.is_wall(s):
        return ()
    return world.legal_actions(s)


class Planner(Agent):
    family = "planning"
    model_based = True

    def __init__(self, n_states, params, rng):
        super().__init__(n_states, params, rng)
        self.tables["V"] = [[0.0] for _ in range(n_states)]
        self.epsilon = 0.0
        self.sweeps = 0
        self.converged = False
        self.last_delta = float("inf")
        self.world: Optional[World] = None

    tables_names = ("Q",)

    def bind(self, world: World) -> None:
        self.world = world
        self.converged = False

    def world_changed(self) -> None:
        self.converged = False

    def v(self, s: int) -> float:
        return self.tables["V"][s][0]

    def act(self, s, legal, greedy_only=False):
        g = self.greedy(s, legal)
        return Decision(self.rng.choice(g), False, g, 0.0)

    def end_episode(self, steps):
        self.episodes += 1
        return None

    def apply_bonus(self, items, h):
        return None      # planners plan from the true model; human reward has nothing to update

    def _refresh_q(self, changes: list) -> None:
        w, g = self.world, self.p.gamma
        V = [row[0] for row in self.tables["V"]]
        Q = self.tables["Q"]
        for s in range(self.n):
            legal = _actionable(w, s)
            for a in ACTIONS:
                new = backup(w, V, s, a, g) if a in legal else 0.0
                if Q[s][a] != new:
                    changes.append(("Q", s, a, Q[s][a], new))
                    Q[s][a] = new

    def _extra_state(self):
        return {"sweeps": self.sweeps, "converged": self.converged, "V": [r[0] for r in self.tables["V"]]}

    def _load_extra(self, d):
        self.sweeps = int(d.get("sweeps", 0))
        self.converged = bool(d.get("converged", False))
        if "V" in d:
            self.tables["V"] = [[float(x)] for x in d["V"]]

    def get_state(self):
        st = super().get_state()
        st["tables"].pop("V", None)
        return st

    def apply_changes(self, changes, reverse=False):
        seq = reversed(changes) if reverse else changes
        for table, s, a, old, new in seq:
            if table in self.tables:
                self.tables[table][s][a] = old if reverse else new


class ValueIteration(Planner):
    key = "value_iteration"
    label = "Value iteration"

    def plan_step(self) -> Update:
        w, g = self.world, self.p.gamma
        V = [row[0] for row in self.tables["V"]]
        changes: list = []
        delta = 0.0
        newV = V[:]
        for s in range(self.n):
            legal = _actionable(w, s)
            if not legal:
                newV[s] = 0.0
            else:
                newV[s] = max(backup(w, V, s, a, g) for a in legal)
            delta = max(delta, abs(newV[s] - V[s]))
        for s in range(self.n):
            if newV[s] != V[s]:
                changes.append(("V", s, 0, V[s], newV[s]))
                self.tables["V"][s][0] = newV[s]
        self._refresh_q(changes)
        self.sweeps += 1
        self.last_delta = delta
        self.converged = delta < self.p.theta or self.sweeps >= MAX_SWEEPS
        return Update("sweep", td=delta, gamma=g, changes=tuple(changes),
                      note=f"Sweep {self.sweeps}: max |ΔV| = {delta:.2e}"
                           + (" (converged)" if delta < self.p.theta else ""))


class PolicyIteration(Planner):
    key = "policy_iteration"
    label = "Policy iteration"

    def __init__(self, n_states, params, rng):
        super().__init__(n_states, params, rng)
        self.tables["Pi"] = [[-1.0] for _ in range(n_states)]
        self.phase = "evaluate"

    def bind(self, world):
        super().bind(world)
        Pi = self.tables["Pi"]
        for s in range(self.n):
            legal = _actionable(world, s)
            if legal and int(Pi[s][0]) not in legal:
                Pi[s][0] = float(self.rng.choice(legal))   # arbitrary initial policy

    def world_changed(self):
        super().world_changed()
        self.bind(self.world)
        self.phase = "evaluate"

    def pi(self, s: int) -> int:
        return int(self.tables["Pi"][s][0])

    def greedy(self, s, legal):
        a = self.pi(s)
        if a in legal:
            return (a,)
        return super().greedy(s, legal)

    def plan_step(self) -> Update:
        w, g = self.world, self.p.gamma
        changes: list = []
        if self.phase == "evaluate":
            V = [row[0] for row in self.tables["V"]]
            delta = 0.0
            for s in range(self.n):
                legal = _actionable(w, s)
                new = backup(w, V, s, self.pi(s), g) if legal else 0.0
                delta = max(delta, abs(new - V[s]))
                if new != V[s]:
                    changes.append(("V", s, 0, V[s], new))
                    self.tables["V"][s][0] = new
            self._refresh_q(changes)
            self.sweeps += 1
            self.last_delta = delta
            if delta < self.p.theta or self.sweeps >= MAX_SWEEPS:
                self.phase = "improve"
            return Update("sweep", td=delta, gamma=g, changes=tuple(changes),
                          note=f"Evaluation sweep {self.sweeps}: max |ΔV| = {delta:.2e}")
        # improvement
        stable = True
        Q = self.tables["Q"]
        for s in range(self.n):
            legal = _actionable(w, s)
            if not legal:
                continue
            best = argmax_set(Q[s], legal)
            old = self.pi(s)
            if old not in best:      # keep the current action when it is tied for best
                new = best[0] if len(best) == 1 else self.rng.choice(best)
                changes.append(("Pi", s, 0, float(old), float(new)))
                self.tables["Pi"][s][0] = float(new)
                stable = False
        self.sweeps += 1
        if stable:
            self.converged = True
            note = "Improvement: policy is stable, so it is optimal"
        else:
            self.phase = "evaluate"
            note = f"Improvement: {len(changes)} state(s) changed action"
        return Update("improve", gamma=g, changes=tuple(changes), note=note)

    def _extra_state(self):
        d = super()._extra_state()
        d["Pi"] = [r[0] for r in self.tables["Pi"]]
        d["phase"] = self.phase
        return d

    def _load_extra(self, d):
        super()._load_extra(d)
        if "Pi" in d:
            self.tables["Pi"] = [[float(x)] for x in d["Pi"]]
        self.phase = d.get("phase", "evaluate")

    def get_state(self):
        st = super().get_state()
        st["tables"].pop("Pi", None)
        return st


ALGORITHMS[ValueIteration.key] = ValueIteration
ALGORITHMS[PolicyIteration.key] = PolicyIteration


# ---------------------------------------------------------------------------
# The referee
# ---------------------------------------------------------------------------

_solve_cache: dict = {}


class Solution:
    def __init__(self, V, Q, sweeps, converged):
        self.V, self.Q, self.sweeps, self.converged = V, Q, sweeps, converged

    def greedy(self, s: int, legal) -> tuple:
        return argmax_set(self.Q[s], legal) if legal else ()


def solve(world: World, gamma: float, theta: float = 1e-9) -> Solution:
    """Exact optimal values by value iteration (cached per world and gamma)."""
    key = (world.signature(), gamma)
    hit = _solve_cache.get(key)
    if hit:
        return hit
    n = world.n_states
    V = [0.0] * n
    sweeps, converged = 0, False
    while sweeps < MAX_SWEEPS:
        delta = 0.0
        for s in range(n):
            legal = _actionable(world, s)
            if not legal:
                continue
            new = max(backup(world, V, s, a, gamma) for a in legal)
            delta = max(delta, abs(new - V[s]))
            V[s] = new
        sweeps += 1
        if delta < theta:
            converged = True
            break
    Q = [[backup(world, V, s, a, gamma) if a in _actionable(world, s) else 0.0 for a in ACTIONS]
         for s in range(n)]
    sol = Solution(V, Q, sweeps, converged)
    if len(_solve_cache) > 64:
        _solve_cache.clear()
    _solve_cache[key] = sol
    return sol


def policy_value(world: World, policy, gamma: float, theta: float = 1e-10, max_sweeps: int = 100000) -> list[float]:
    """Exact value of a stochastic policy, ``policy(s) -> list of 4 probabilities``."""
    n = world.n_states
    V = [0.0] * n
    probs = [policy(s) if _actionable(world, s) else None for s in range(n)]
    for _ in range(max_sweeps):
        delta = 0.0
        for s in range(n):
            pr = probs[s]
            if pr is None:
                continue
            new = sum(pr[a] * backup(world, V, s, a, gamma) for a in ACTIONS if pr[a] > 0)
            delta = max(delta, abs(new - V[s]))
            V[s] = new
        if delta < theta:
            break
    return V


def greedy_rollout(world: World, q_of, rng: random.Random, max_steps: Optional[int] = None):
    """Follow the greedy policy of ``q_of(s)`` once, breaking ties with ``rng``.

    Returns (discounted-free total reward, reached goal, steps, path). Uses its
    own random stream, so evaluating never disturbs training."""
    s = world.start
    path = [s]
    total = 0.0
    limit = max_steps or world.dynamics.max_steps
    for t in range(limit):
        legal = world.legal_actions(s)
        if not legal:
            return total, False, t, path
        a = rng.choice(argmax_set(q_of(s), legal))
        s2, r, ev, term, _ = world.sample(s, a, rng)
        total += r
        path.append(s2)
        s = s2
        if term:
            return total, ev == "goal", t + 1, path
    return total, False, limit, path
