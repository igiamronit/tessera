"""Tabular reinforcement-learning agents.

Each agent owns its action-value tables and nothing else: it never sees the
world map. Model-free agents only learn from the transitions the runner hands
them; Dyna-Q builds its own model from those transitions. The planners in
``planning.py`` are the only agents that read the true transition model, and
they say so (``model_based = True``).

Every update returns an ``Update`` describing exactly what changed, with the
numbers that went into it, so the UI can explain and replay it.

Conventions shared by every agent (see docs/detour/math.md):

* Behaviour policy: epsilon-greedy over the legal actions. With probability
  epsilon the agent takes the *exploratory branch* and picks uniformly among
  the legal actions (which can coincide with a greedy action); otherwise it
  picks uniformly among the greedy (tied-best) actions. So
  pi(a|s) = eps/|L| + (1-eps)/|G| * [a in G].
* Ties are broken uniformly at random, never by action order.
* True terminal transitions never bootstrap: target = r.
* A time-limit truncation is not terminal. By default the target bootstraps
  from s' (``timeout = "bootstrap"``); ``"terminal"`` reproduces the common
  mistake of treating the time limit as a terminal state, for comparison.
"""

from __future__ import annotations

import math
import random
from dataclasses import asdict, dataclass, fields
from typing import Optional

from .world import ACTIONS, N_ACTIONS

TIE_TOL = 1e-12


@dataclass
class Params:
    alpha: float = 0.1
    gamma: float = 0.95
    epsilon: float = 1.0           # initial epsilon
    epsilon_min: float = 0.05
    epsilon_decay: float = 0.995   # multiplicative, once per finished episode
    q_init: float = 0.0
    alpha_mode: str = "constant"   # "constant" or "visits" (alpha = 1/N(s,a))
    timeout: str = "bootstrap"     # "bootstrap" or "terminal"
    lam: float = 0.8               # lambda for SARSA(lambda) / Q(lambda)
    trace: str = "replacing"       # "replacing" or "accumulating"
    planning_steps: int = 10       # Dyna-Q planning updates per real step
    kappa: float = 0.0             # Dyna-Q+ exploration bonus (0 = plain Dyna-Q)
    mc_visit: str = "first"        # "first" or "every"
    mc_alpha: str = "constant"     # "constant" or "average"
    theta: float = 1e-6            # planners: convergence tolerance
    learn: bool = True             # False = frozen policy (no updates)

    def validate(self) -> list[str]:
        p = []
        if not 0 < self.alpha <= 1:
            p.append("alpha must be in (0, 1]")
        if not 0 <= self.gamma <= 1:
            p.append("gamma must be in [0, 1]")
        if not 0 <= self.epsilon <= 1 or not 0 <= self.epsilon_min <= 1:
            p.append("epsilon must be in [0, 1]")
        if not 0 < self.epsilon_decay <= 1:
            p.append("epsilon decay must be in (0, 1]")
        if not 0 <= self.lam <= 1:
            p.append("lambda must be in [0, 1]")
        if self.planning_steps < 0 or self.planning_steps > 1000:
            p.append("planning steps must be 0..1000")
        if self.alpha_mode not in ("constant", "visits"):
            p.append("alpha_mode must be constant or visits")
        if self.timeout not in ("bootstrap", "terminal"):
            p.append("timeout must be bootstrap or terminal")
        if self.trace not in ("replacing", "accumulating"):
            p.append("trace must be replacing or accumulating")
        if self.mc_visit not in ("first", "every") or self.mc_alpha not in ("constant", "average"):
            p.append("bad Monte Carlo option")
        if not 0 < self.theta < 1:
            p.append("theta must be in (0, 1)")
        return p

    def copy(self, **changes) -> "Params":
        d = asdict(self)
        d.update(changes)
        return Params(**d)

    @classmethod
    def from_dict(cls, d: dict) -> "Params":
        out = cls()
        for f in fields(cls):
            if f.name in d:
                cur = getattr(out, f.name)
                v = d[f.name]
                setattr(out, f.name, type(cur)(v) if not isinstance(cur, bool) else bool(v))
        bad = out.validate()
        if bad:
            raise ValueError("; ".join(bad))
        return out


@dataclass
class Decision:
    action: int
    explored: bool                 # took the exploratory branch
    greedy: tuple                  # the tied-best actions at decision time
    epsilon: float

    @property
    def is_greedy(self) -> bool:
        return self.action in self.greedy


@dataclass
class Transition:
    s: int
    a: int
    r: float                       # reward used for learning (environment + human)
    s2: int
    terminal: bool                 # true terminal (goal, lava, dead end)
    truncated: bool                # time limit reached at this step
    legal2: tuple                  # legal actions at s2


class Update:
    """What one learning event changed. ``changes`` lists (table, s, a, old, new)."""

    __slots__ = ("kind", "s", "a", "q_old", "boot", "boot_kind", "target", "td", "q_new",
                 "alpha", "gamma", "a2", "changes", "note")

    def __init__(self, kind="td", s=-1, a=-1, q_old=0.0, boot=0.0, boot_kind="none", target=0.0,
                 td=0.0, q_new=0.0, alpha=0.0, gamma=0.0, a2=-1, changes=(), note=""):
        self.kind, self.s, self.a = kind, s, a
        self.q_old, self.boot, self.boot_kind = q_old, boot, boot_kind
        self.target, self.td, self.q_new = target, td, q_new
        self.alpha, self.gamma, self.a2 = alpha, gamma, a2
        self.changes = changes
        self.note = note


def argmax_set(values, legal) -> tuple:
    best = max(values[a] for a in legal)
    return tuple(a for a in legal if values[a] >= best - TIE_TOL * max(1.0, abs(best)))


def egreedy_probs(values, legal, eps) -> list[float]:
    probs = [0.0] * N_ACTIONS
    if not legal:
        return probs
    g = argmax_set(values, legal)
    for a in legal:
        probs[a] += eps / len(legal)
    for a in g:
        probs[a] += (1.0 - eps) / len(g)
    return probs


class Agent:
    key = "base"
    label = "Agent"
    family = "td"                  # td / mc / planning / random
    model_based = False            # reads the true model (planners only)
    next_action_first = False      # needs A' before updating (SARSA family)
    learns = True
    tables_names = ("Q",)
    has_v = False                  # keeps its own state values V(s) (planners, critics)
    needs_world = False            # needs bind(world): planners, function approximation
    q_name = "Q(s,a)"              # what q(s) means, for legends ("h(s,a)" for policy-gradient preferences)

    def __init__(self, n_states: int, params: Params, rng: random.Random):
        self.n = n_states
        self.p = params
        self.rng = rng
        self.epsilon = params.epsilon
        self.episodes = 0
        self.tables = {name: [[params.q_init] * N_ACTIONS for _ in range(n_states)]
                       for name in self.tables_names}
        self.N = [[0] * N_ACTIONS for _ in range(n_states)]   # update counts per (s, a)

    # ---- views ---------------------------------------------------------
    def q(self, s: int) -> list[float]:
        """The action values shown to the user and used for acting."""
        return self.tables["Q"][s]

    def v(self, s: int) -> float:
        return max(self.q(s))

    def bind(self, world) -> None:
        """Agents with needs_world (or model_based) are told the world's layout; others never see it."""

    def greedy(self, s: int, legal) -> tuple:
        return argmax_set(self.q(s), legal) if legal else ()

    def policy(self, s: int, legal) -> list[float]:
        return egreedy_probs(self.q(s), legal, self.epsilon)

    # ---- acting --------------------------------------------------------
    def act(self, s: int, legal, greedy_only: bool = False) -> Decision:
        g = self.greedy(s, legal)
        eps = 0.0 if greedy_only else self.epsilon
        if eps > 0 and self.rng.random() < eps:
            return Decision(self.rng.choice(legal), True, g, eps)
        return Decision(self.rng.choice(g), False, g, eps)

    # ---- learning ------------------------------------------------------
    def start_episode(self, s: int) -> None:
        pass

    def learn(self, tr: Transition, nxt: Optional[Decision]) -> Optional[Update]:
        return None

    def end_episode(self, steps: list) -> Optional[Update]:
        """Called once per finished episode. ``steps`` are (s, a, r) tuples."""
        self.episodes += 1
        if self.p.learn:
            self.epsilon = max(self.p.epsilon_min, self.epsilon * self.p.epsilon_decay)
        return None

    def _alpha(self, s: int, a: int) -> float:
        self.N[s][a] += 1
        if self.p.alpha_mode == "visits":
            return 1.0 / self.N[s][a]
        return self.p.alpha

    def _ends(self, tr: Transition) -> bool:
        """Whether the target must not bootstrap."""
        return tr.terminal or (tr.truncated and self.p.timeout == "terminal") or not tr.legal2

    def _apply(self, table: str, s: int, a: int, new: float, changes: list) -> None:
        t = self.tables[table]
        old = t[s][a]
        t[s][a] = new
        changes.append((table, s, a, old, new))

    def apply_bonus(self, items, h: float) -> Optional[Update]:
        """Human feedback as retroactive reward shaping (see docs/detour/math.md).

        ``items`` are (s, a, weight) for the transitions the feedback is credited to.
        A TD update is linear in r, so adding h to a reward that was already
        learned from is the same as one extra step of size alpha * weight * h."""
        if not self.p.learn:
            return None
        changes: list = []
        for s, a, w in items:
            for name in self.tables_names:
                t = self.tables[name]
                self._apply(name, s, a, t[s][a] + self.p.alpha * w * h, changes)
        if not changes:
            return None
        s0, a0, _ = items[0]
        return Update("feedback", s0, a0, changes=tuple(changes), alpha=self.p.alpha, target=h,
                      note=f"human feedback {h:+.2f} over {len(items)} step(s)")

    def reset_pairs(self, pairs) -> tuple:
        changes: list = []
        for s, a in pairs:
            for name in self.tables_names:
                self._apply(name, s, a, self.p.q_init, changes)
            self.N[s][a] = 0
            self.forget(s, a)
        return tuple(changes)

    def forget(self, s: int, a: int) -> None:
        """Drop anything else learned about (s, a), such as a model entry."""

    def world_changed(self) -> None:
        """Only planners are told about edits: model-free agents must discover them."""

    # ---- state ---------------------------------------------------------
    def get_state(self) -> dict:
        return {"epsilon": self.epsilon, "episodes": self.episodes,
                "tables": {k: [row[:] for row in v] for k, v in self.tables.items()},
                "N": [row[:] for row in self.N], "extra": self._extra_state()}

    def set_state(self, st: dict) -> None:
        self.epsilon = float(st["epsilon"])
        self.episodes = int(st["episodes"])
        for k in self.tables_names:
            rows = st["tables"][k]
            width = len(self.tables[k][0]) if self.tables[k] else N_ACTIONS
            if len(rows) != self.n or any(len(r) != width for r in rows):
                raise ValueError("Q-table shape does not match the world")
            self.tables[k] = [[float(x) for x in r] for r in rows]
        self.N = [[int(x) for x in r] for r in st["N"]]
        self._load_extra(st.get("extra") or {})

    def _extra_state(self) -> dict:
        return {}

    def _load_extra(self, d: dict) -> None:
        pass

    def apply_changes(self, changes, reverse: bool = False) -> None:
        """Replay recorded changes forwards (or undo them backwards)."""
        seq = reversed(changes) if reverse else changes
        for table, s, a, old, new in seq:
            if table in self.tables:
                self.tables[table][s][a] = old if reverse else new


# ---------------------------------------------------------------------------

class RandomAgent(Agent):
    key = "random"
    label = "Random policy"
    family = "random"
    learns = False

    def act(self, s, legal, greedy_only=False):
        return Decision(self.rng.choice(legal), True, tuple(legal), 1.0)

    def policy(self, s, legal):
        return [1.0 / len(legal) if a in legal else 0.0 for a in ACTIONS] if legal else [0.0] * 4

    def end_episode(self, steps):
        self.episodes += 1
        return None


class QLearning(Agent):
    key = "qlearning"
    label = "Q-learning"

    def _bootstrap(self, tr: Transition, nxt) -> tuple[float, str, int]:
        q2 = self.q(tr.s2)
        return max(q2[b] for b in tr.legal2), "max", -1

    def learn(self, tr, nxt):
        if not self.p.learn:
            return None
        Q = self.tables["Q"]
        q_old = Q[tr.s][tr.a]
        if self._ends(tr):
            boot, kind, a2 = 0.0, "none", -1
        else:
            boot, kind, a2 = self._bootstrap(tr, nxt)
        gamma = self.p.gamma
        target = tr.r + (0.0 if kind == "none" else gamma * boot)
        td = target - q_old
        alpha = self._alpha(tr.s, tr.a)
        changes: list = []
        self._apply("Q", tr.s, tr.a, q_old + alpha * td, changes)
        return Update("td", tr.s, tr.a, q_old, boot, kind, target, td, Q[tr.s][tr.a],
                      alpha, gamma, a2, tuple(changes))


class Sarsa(QLearning):
    key = "sarsa"
    label = "SARSA"
    next_action_first = True

    def _bootstrap(self, tr, nxt):
        if nxt is None:   # cannot happen from the runner; kept for safety
            nxt = self.act(tr.s2, tr.legal2)
        return self.q(tr.s2)[nxt.action], "sample", nxt.action


class ExpectedSarsa(QLearning):
    key = "expected_sarsa"
    label = "Expected SARSA"

    def _bootstrap(self, tr, nxt):
        q2 = self.q(tr.s2)
        probs = egreedy_probs(q2, tr.legal2, self.epsilon)
        return sum(probs[b] * q2[b] for b in tr.legal2), "expect", -1


class DoubleQLearning(QLearning):
    key = "double_q"
    label = "Double Q-learning"
    tables_names = ("A", "B")

    def __init__(self, n_states, params, rng):
        super().__init__(n_states, params, rng)
        self._view = [[params.q_init] * N_ACTIONS for _ in range(n_states)]

    def q(self, s):
        A, B = self.tables["A"][s], self.tables["B"][s]
        row = self._view[s]
        for a in ACTIONS:
            row[a] = 0.5 * (A[a] + B[a])
        return row

    def learn(self, tr, nxt):
        if not self.p.learn:
            return None
        first = self.rng.random() < 0.5
        upd, other = ("A", "B") if first else ("B", "A")
        T, O = self.tables[upd], self.tables[other]
        q_old = T[tr.s][tr.a]
        if self._ends(tr):
            boot, kind = 0.0, "none"
        else:
            a_star = self.rng.choice(argmax_set(T[tr.s2], tr.legal2))
            boot, kind = O[tr.s2][a_star], "double"
        target = tr.r + (0.0 if kind == "none" else self.p.gamma * boot)
        td = target - q_old
        alpha = self._alpha(tr.s, tr.a)
        changes: list = []
        self._apply(upd, tr.s, tr.a, q_old + alpha * td, changes)
        return Update("td", tr.s, tr.a, q_old, boot, kind, target, td, T[tr.s][tr.a],
                      alpha, self.p.gamma, -1, tuple(changes), note=f"updated table {upd}")

    def apply_bonus(self, items, h):
        return Agent.apply_bonus(self, items, h)


class _LambdaAgent(Agent):
    """Shared machinery for eligibility traces."""

    def __init__(self, n_states, params, rng):
        super().__init__(n_states, params, rng)
        self.traces: dict = {}

    def start_episode(self, s):
        self.traces = {}

    def _trace_update(self, tr, q_old, boot, kind, a2, cut: bool):
        Q = self.tables["Q"]
        gamma = self.p.gamma
        target = tr.r + (0.0 if kind == "none" else gamma * boot)
        td = target - q_old
        alpha = self._alpha(tr.s, tr.a)
        e = self.traces
        if self.p.trace == "replacing":
            e[(tr.s, tr.a)] = 1.0
        else:
            e[(tr.s, tr.a)] = e.get((tr.s, tr.a), 0.0) + 1.0
        changes: list = []
        decay = gamma * self.p.lam
        for (s, a), z in list(e.items()):
            self._apply("Q", s, a, Q[s][a] + alpha * td * z, changes)
            z *= decay
            if cut or z < 1e-4:
                del e[(s, a)]
            else:
                e[(s, a)] = z
        return Update("td", tr.s, tr.a, q_old, boot, kind, target, td, Q[tr.s][tr.a], alpha, gamma,
                      a2, tuple(changes), note=f"{len(changes)} traced pair(s)")


class SarsaLambda(_LambdaAgent):
    key = "sarsa_lambda"
    label = "SARSA(λ)"
    next_action_first = True

    def learn(self, tr, nxt):
        if not self.p.learn:
            return None
        q_old = self.tables["Q"][tr.s][tr.a]
        if self._ends(tr):
            boot, kind, a2 = 0.0, "none", -1
        else:
            boot, kind, a2 = self.q(tr.s2)[nxt.action], "sample", nxt.action
        return self._trace_update(tr, q_old, boot, kind, a2, cut=False)


class WatkinsQLambda(_LambdaAgent):
    key = "q_lambda"
    label = "Watkins Q(λ)"
    next_action_first = True   # needs to know whether the next action is exploratory

    def learn(self, tr, nxt):
        if not self.p.learn:
            return None
        q_old = self.tables["Q"][tr.s][tr.a]
        if self._ends(tr):
            boot, kind = 0.0, "none"
        else:
            q2 = self.q(tr.s2)
            boot, kind = max(q2[b] for b in tr.legal2), "max"
        cut = nxt is not None and not nxt.is_greedy
        return self._trace_update(tr, q_old, boot, kind, -1, cut)


MODEL_MEMORY = 40     # per (s, a): counts are halved past this, so the model follows a changing world


class DynaQ(QLearning):
    """Dyna-Q: Q-learning plus planning updates replayed from a learned model.

    The model is built only from transitions the agent has experienced. It
    records how often each (s, a) led to each (s', r, terminal), so it stays
    correct for stochastic worlds, and it follows a changing world: a move that
    always had one outcome and suddenly has another is re-learned from the new
    one, and old counts fade (MODEL_MEMORY). With kappa > 0 this is Dyna-Q+: planning
    rewards get a bonus kappa * sqrt(tau) for pairs not tried for tau steps,
    and planning may also consider untried actions in visited states."""

    key = "dyna_q"
    label = "Dyna-Q"

    def __init__(self, n_states, params, rng):
        super().__init__(n_states, params, rng)
        self.model: dict = {}        # (s, a) -> {(s2, r, terminal, legal2): count}
        self.last_tried: dict = {}   # (s, a) -> real step count
        self.visited_states: dict = {}
        self.steps = 0

    def learn(self, tr, nxt):
        if not self.p.learn:
            return None
        u = super().learn(tr, nxt)
        self.steps += 1
        key = (tr.s, tr.a)
        out = (tr.s2, round(tr.r, 12), bool(self._ends(tr)), tuple(tr.legal2))
        slot = self.model.setdefault(key, {})
        if out not in slot and len(slot) == 1 and sum(slot.values()) >= 2:
            # this move always did the same thing and now does something new: the world changed here,
            # so the old outcome is stale (Sutton & Barto's Dyna-Q keeps only the last outcome)
            slot.clear()
        slot[out] = slot.get(out, 0) + 1
        if sum(slot.values()) > MODEL_MEMORY:
            # random outcomes (ice): keep the proportions, but let old experience fade
            for k in list(slot):
                slot[k] = slot[k] / 2
        self.last_tried[key] = self.steps
        self.visited_states.setdefault(tr.s, set()).add(tr.a)
        changes = list(u.changes)
        n = self.p.planning_steps
        if n and self.model:
            keys = list(self.model.keys())
            kappa = self.p.kappa
            Q = self.tables["Q"]
            for _ in range(n):
                s, a = self.rng.choice(keys)
                if kappa > 0 and self.rng.random() < 0.25:
                    # Dyna-Q+: also plan untried actions in visited states (as a self-loop, reward 0)
                    tried = self.visited_states.get(s, set())
                    untried = [b for b in ACTIONS if b not in tried]
                    if untried:
                        a = self.rng.choice(untried)
                if (s, a) in self.model:
                    outs = self.model[(s, a)]
                    total = sum(outs.values())
                    pick = self.rng.random() * total
                    for (s2, r, term, legal2), c in outs.items():
                        pick -= c
                        if pick <= 0:
                            break
                else:
                    s2, r, term, legal2 = s, 0.0, False, ACTIONS
                if kappa > 0:
                    r = r + kappa * math.sqrt(self.steps - self.last_tried.get((s, a), 0))
                boot = 0.0 if term else max(Q[s2][b] for b in legal2)
                target = r + (0.0 if term else self.p.gamma * boot)
                old = Q[s][a]
                new = old + self.p.alpha * (target - old)
                Q[s][a] = new
                changes.append(("Q", s, a, old, new))
        u.changes = tuple(changes)
        u.note = f"+{n} planning update(s) from a model of {len(self.model)} pair(s)"
        return u

    def forget(self, s, a):
        self.model.pop((s, a), None)
        self.last_tried.pop((s, a), None)

    def _extra_state(self):
        return {"model": [[s, a, [[s2, r, t, list(l), c] for (s2, r, t, l), c in outs.items()]]
                          for (s, a), outs in self.model.items()],
                "last_tried": [[s, a, n] for (s, a), n in self.last_tried.items()],
                "steps": self.steps}

    def _load_extra(self, d):
        self.model = {}
        self.visited_states = {}
        for s, a, outs in d.get("model", []):
            self.model[(int(s), int(a))] = {(int(s2), float(r), bool(t), tuple(int(x) for x in l)): float(c)
                                            for s2, r, t, l, c in outs}
            self.visited_states.setdefault(int(s), set()).add(int(a))
        self.last_tried = {(int(s), int(a)): int(n) for s, a, n in d.get("last_tried", [])}
        self.steps = int(d.get("steps", 0))


class MonteCarlo(Agent):
    """On-policy Monte Carlo control with an epsilon-soft policy.

    Learns only at the end of an episode, from the observed discounted return
    G_t. First-visit by default; every-visit optional. A truncated episode's
    returns are the observed partial sums: Monte Carlo has no bootstrap to
    stand in for the missing tail, so those returns are biased (documented)."""

    key = "monte_carlo"
    label = "Monte Carlo control"
    family = "mc"

    def end_episode(self, steps):
        u = None
        if self.p.learn and steps:
            Q = self.tables["Q"]
            gamma = self.p.gamma
            G = 0.0
            returns = []
            for s, a, r in reversed(steps):
                G = r + gamma * G
                returns.append((s, a, G))
            returns.reverse()
            first = {}
            for t, (s, a, G) in enumerate(returns):
                first.setdefault((s, a), t)
            changes: list = []
            for t, (s, a, G) in enumerate(returns):
                if self.p.mc_visit == "first" and first[(s, a)] != t:
                    continue
                self.N[s][a] += 1
                alpha = self.p.alpha if self.p.mc_alpha == "constant" else 1.0 / self.N[s][a]
                old = Q[s][a]
                self._apply("Q", s, a, old + alpha * (G - old), changes)
            s0, a0, G0 = returns[0]
            u = Update("mc", s0, a0, target=G0, alpha=self.p.alpha, gamma=gamma, changes=tuple(changes),
                       note=f"{len(changes)} {self.p.mc_visit}-visit update(s) from a {len(steps)}-step episode")
        super().end_episode(steps)
        return u


ALGORITHMS: dict[str, type] = {}
for _cls in (RandomAgent, QLearning, Sarsa, ExpectedSarsa, MonteCarlo, DoubleQLearning,
             SarsaLambda, WatkinsQLambda, DynaQ):
    ALGORITHMS[_cls.key] = _cls


def make_agent(key: str, n_states: int, params: Params, rng: random.Random) -> Agent:
    if key not in ALGORITHMS:
        from . import planning  # noqa: F401  (registers the planners)
    if key not in ALGORITHMS:
        raise ValueError(f"unknown algorithm {key!r}")
    return ALGORITHMS[key](n_states, params, rng)


from . import advanced  # noqa: E402,F401  (registers the advanced learners)


def algo_label(key: str) -> str:
    if key not in ALGORITHMS:
        from . import planning  # noqa: F401  (registers the planners)
    cls = ALGORITHMS.get(key)
    return cls.label if cls is not None else key
