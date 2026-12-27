"""Advanced learners: prioritized sweeping, policy gradients and linear function approximation.

All of them use the same interface as the tabular agents in agents.py, record
every change as (table, row, column, old, new) so history review and undo
work, and only learn from experienced transitions (none reads the true model).

Policy-gradient agents keep action *preferences* h(s,a) instead of action
values; q(s) returns the preferences so the Policy view shows the most
probable action, and legends call them h(s,a). Their critic's V(s) is shown
in the Values view.
"""

from __future__ import annotations

import heapq
import math
from typing import Optional

from .agents import (ACTIONS, ALGORITHMS, N_ACTIONS, Agent, Decision, QLearning, Transition, Update, argmax_set)


# ---------------------------------------------------------------------------
class PrioritizedSweeping(QLearning):
    """Model-based planning that updates the most surprising pairs first (Moore & Atkeson, 1993).

    After each real step the pair's priority is |target − Q|. Planning pops the
    highest-priority pair, backs it up with the expected outcome under the
    learned model, and pushes every remembered predecessor whose priority
    exceeds θ. Unlike Dyna-Q's random replay, value spreads backwards from
    surprises along exactly the transitions that lead to them."""

    key = "prioritized_sweeping"
    label = "Prioritized sweeping"
    threshold = 1e-4

    def __init__(self, n_states, params, rng):
        super().__init__(n_states, params, rng)
        self.model: dict = {}            # (s, a) -> {(s2, r, terminal, legal2): count}
        self.preds: dict = {}            # s2 -> {(s, a)}
        self.queue: list = []            # heap of (-priority, s, a)

    def _expected_target(self, s, a) -> float:
        outs = self.model[(s, a)]
        total = sum(outs.values())
        Q = self.tables["Q"]
        tgt = 0.0
        for (s2, r, term, legal2), c in outs.items():
            boot = 0.0 if term else max(Q[s2][b] for b in legal2)
            tgt += c / total * (r + (0.0 if term else self.p.gamma * boot))
        return tgt

    def learn(self, tr, nxt):
        if not self.p.learn:
            return None
        key = (tr.s, tr.a)
        out = (tr.s2, round(tr.r, 12), bool(self._ends(tr)), tuple(tr.legal2))
        slot = self.model.setdefault(key, {})
        slot[out] = slot.get(out, 0) + 1
        self.preds.setdefault(tr.s2, set()).add(key)
        u = super().learn(tr, nxt)
        changes = list(u.changes)
        Q = self.tables["Q"]
        pr = abs(self._expected_target(tr.s, tr.a) - Q[tr.s][tr.a])
        if pr > self.threshold:
            heapq.heappush(self.queue, (-pr, tr.s, tr.a))
        done = 0
        while self.queue and done < self.p.planning_steps:
            _, s, a = heapq.heappop(self.queue)
            old = Q[s][a]
            new = old + self.p.alpha * (self._expected_target(s, a) - old)
            Q[s][a] = new
            changes.append(("Q", s, a, old, new))
            done += 1
            for (ps, pa) in self.preds.get(s, ()):
                p = abs(self._expected_target(ps, pa) - Q[ps][pa])
                if p > self.threshold:
                    heapq.heappush(self.queue, (-p, ps, pa))
        if len(self.queue) > 20 * self.n * N_ACTIONS:      # stale duplicates: rebuild
            best = {}
            for npr, s, a in self.queue:
                best[(s, a)] = min(best.get((s, a), 0.0), npr)
            self.queue = [(v, s, a) for (s, a), v in best.items()]
            heapq.heapify(self.queue)
        u.changes = tuple(changes)
        u.note = f"+{done} prioritized backup(s); {len(self.queue)} queued"
        return u

    def forget(self, s, a):
        self.model.pop((s, a), None)
        for ps in self.preds.values():
            ps.discard((s, a))

    def _extra_state(self):
        return {"model": [[s, a, [[s2, r, t, list(l), c] for (s2, r, t, l), c in outs.items()]]
                          for (s, a), outs in self.model.items()]}

    def _load_extra(self, d):
        self.model, self.preds, self.queue = {}, {}, []
        for s, a, outs in d.get("model", []):
            o = {(int(s2), float(r), bool(t), tuple(int(x) for x in l)): int(c) for s2, r, t, l, c in outs}
            self.model[(int(s), int(a))] = o
            for (s2, _, _, _) in o:
                self.preds.setdefault(s2, set()).add((int(s), int(a)))


# ---------------------------------------------------------------------------
def softmax(h, legal) -> list[float]:
    m = max(h[a] for a in legal)
    ex = {a: math.exp(h[a] - m) for a in legal}
    z = sum(ex.values())
    return [ex[a] / z if a in ex else 0.0 for a in ACTIONS]


class _PolicyGradient(Agent):
    """Softmax policy over preferences H, with a learned state-value critic V."""
    tables_names = ("H", "V")
    has_v = True
    q_name = "h(s,a)"
    family = "pg"

    def __init__(self, n_states, params, rng):
        super().__init__(n_states, params, rng)
        self.tables["H"] = [[0.0] * N_ACTIONS for _ in range(n_states)]
        self.tables["V"] = [[0.0] for _ in range(n_states)]
        self.epsilon = 0.0          # exploration comes from the softmax itself

    def q(self, s):
        return self.tables["H"][s]

    def v(self, s):
        return self.tables["V"][s][0]

    def policy(self, s, legal):
        return softmax(self.tables["H"][s], legal) if legal else [0.0] * N_ACTIONS

    def act(self, s, legal, greedy_only=False):
        g = argmax_set(self.tables["H"][s], legal)
        if greedy_only:
            return Decision(self.rng.choice(g), False, g, 0.0)
        pr = softmax(self.tables["H"][s], legal)
        x = self.rng.random()
        for a in legal:
            x -= pr[a]
            if x <= 0:
                break
        return Decision(a, a not in g, g, 0.0)

    def end_episode(self, steps):
        self.episodes += 1         # no epsilon schedule
        return None

    def _actor_step(self, s, a, legal, scale, changes):
        """H(s,·) += scale · (1[b=a] − π(b|s)): the gradient of log π(a|s) for a softmax."""
        pr = softmax(self.tables["H"][s], legal)
        for b in legal:
            g = (1.0 if b == a else 0.0) - pr[b]
            self._apply("H", s, b, self.tables["H"][s][b] + scale * g, changes)

    def apply_bonus(self, items, h):
        """Human feedback nudges the policy directly: preference of the credited actions moves by α·w·h."""
        if not self.p.learn:
            return None
        changes: list = []
        for s, a, w in items:
            self._apply("H", s, a, self.tables["H"][s][a] + self.p.alpha * w * h, changes)
        if not changes:
            return None
        s0, a0, _ = items[0]
        return Update("feedback", s0, a0, changes=tuple(changes), alpha=self.p.alpha, target=h,
                      note=f"human feedback {h:+.2f} on the policy over {len(items)} step(s)")

    def reset_pairs(self, pairs):
        changes: list = []
        states = set()
        for s, a in pairs:
            self._apply("H", s, a, 0.0, changes)
            states.add(s)
            self.N[s][a] = 0
        for s in states:
            self._apply("V", s, 0, 0.0, changes)
        return tuple(changes)

    def set_state(self, st):
        st = dict(st)
        tables = dict(st["tables"])
        if "V" in tables and tables["V"] and len(tables["V"][0]) != 1:
            raise ValueError("bad critic table")
        Agent.set_state(self, st)


class Reinforce(_PolicyGradient):
    """REINFORCE with a learned baseline (Williams, 1992; Sutton & Barto §13.4).

    At the end of each episode, for every step t: δ = G_t − V(s_t);
    V(s_t) += α·δ; H(s_t,·) += α·γᵗ·δ·∇log π(a_t|s_t). Learns only from complete
    returns, like Monte Carlo, so it is unbiased but noisy."""

    key = "reinforce"
    label = "REINFORCE"
    family = "mc"

    def end_episode(self, steps):
        u = None
        if self.p.learn and steps:
            gamma, alpha = self.p.gamma, self.p.alpha
            G = 0.0
            rets = []
            for s, a, r in reversed(steps):
                G = r + gamma * G
                rets.append(G)
            rets.reverse()
            changes: list = []
            disc = 1.0
            legal_all = ACTIONS
            for t, (s, a, r) in enumerate(steps):
                G = rets[t]
                V = self.tables["V"]
                delta = G - V[s][0]
                self._apply("V", s, 0, V[s][0] + alpha * delta, changes)
                legal = self.legal_of.get(s, legal_all)
                self._actor_step(s, a, legal, alpha * disc * delta, changes)
                disc *= gamma
            s0, a0, _ = steps[0]
            u = Update("mc", s0, a0, target=rets[0], alpha=alpha, gamma=gamma, changes=tuple(changes),
                       note=f"policy-gradient update from a {len(steps)}-step episode")
        self.episodes += 1
        return u

    def __init__(self, n_states, params, rng):
        super().__init__(n_states, params, rng)
        self.legal_of: dict = {}

    def learn(self, tr, nxt):
        # remember which actions were legal where (needed for the softmax at episode end)
        return None

    def act(self, s, legal, greedy_only=False):
        self.legal_of[s] = tuple(legal)
        return super().act(s, legal, greedy_only)


class ActorCritic(_PolicyGradient):
    """One-step actor-critic (Sutton & Barto §13.5).

    δ = r + γ·V(s′) − V(s);  V(s) += α·δ;  H(s,·) += α·δ·∇log π(a|s).
    The critic's TD error tells the actor whether the action went better or
    worse than expected. (The γᵗ factor of the textbook version is omitted, as
    is common in practice.)"""

    key = "actor_critic"
    label = "Actor-critic"

    def __init__(self, n_states, params, rng):
        super().__init__(n_states, params, rng)
        self.legal_of: dict = {}

    def act(self, s, legal, greedy_only=False):
        self.legal_of[s] = tuple(legal)
        return super().act(s, legal, greedy_only)

    def learn(self, tr: Transition, nxt):
        if not self.p.learn:
            return None
        V = self.tables["V"]
        v_old = V[tr.s][0]
        boot = 0.0 if self._ends(tr) else V[tr.s2][0]
        target = tr.r + (0.0 if self._ends(tr) else self.p.gamma * boot)
        td = target - v_old
        alpha = self.p.alpha
        changes: list = []
        self._apply("V", tr.s, 0, v_old + alpha * td, changes)
        h_old = self.tables["H"][tr.s][tr.a]
        self._actor_step(tr.s, tr.a, self.legal_of.get(tr.s, ACTIONS), alpha * td, changes)
        return Update("td", tr.s, tr.a, h_old, boot, "critic" if not self._ends(tr) else "none", target, td,
                      self.tables["H"][tr.s][tr.a], alpha, self.p.gamma, -1, tuple(changes),
                      note="critic V(s) and actor h(s,·) updated by the same TD error")


# ---------------------------------------------------------------------------
class LinearQ(Agent):
    """Semi-gradient Q-learning with linear features (Sutton & Barto §10.1).

    Features of a cell: one-hot row, one-hot column, and a bias, per action:
    Q(s,a) = w_a · φ(s). With far fewer weights than cells it *generalises*:
    learning about one cell changes the estimate for its whole row and
    column. That speeds learning in open worlds and fails where walls make
    neighbouring cells very different, which is the point of the demo."""

    key = "linear_q"
    label = "Linear Q (function approx.)"
    needs_world = True
    tables_names = ("W",)

    def __init__(self, n_states, params, rng):
        super().__init__(n_states, params, rng)
        self.rows = self.cols = 0
        self.tables["W"] = []
        self._q_cache: dict = {}

    def bind(self, world):
        if (self.rows, self.cols) != (world.rows, world.cols) or not self.tables["W"]:
            self.rows, self.cols = world.rows, world.cols
            self.tables["W"] = [[0.0] * N_ACTIONS for _ in range(self.rows + self.cols + 1)]
        self._q_cache = {}

    def features(self, s) -> tuple:
        r, c = divmod(s, self.cols)
        return (r, self.rows + c, self.rows + self.cols)       # indices of the three active features

    def q(self, s):
        W = self.tables["W"]
        if not W:
            return [0.0] * N_ACTIONS
        f = self.features(s)
        return [W[f[0]][a] + W[f[1]][a] + W[f[2]][a] for a in ACTIONS]

    def learn(self, tr, nxt):
        if not self.p.learn:
            return None
        q_old = self.q(tr.s)[tr.a]
        if self._ends(tr):
            boot, kind = 0.0, "none"
        else:
            q2 = self.q(tr.s2)
            boot, kind = max(q2[b] for b in tr.legal2), "max"
        target = tr.r + (0.0 if kind == "none" else self.p.gamma * boot)
        td = target - q_old
        # three active binary features: step α/3 each keeps the effective step size at α
        step = self.p.alpha / 3.0 * td
        changes: list = []
        for i in self.features(tr.s):
            self._apply("W", i, tr.a, self.tables["W"][i][tr.a] + step, changes)
        self.N[tr.s][tr.a] += 1
        return Update("td", tr.s, tr.a, q_old, boot, kind, target, td, self.q(tr.s)[tr.a], self.p.alpha,
                      self.p.gamma, -1, tuple(changes),
                      note="one update moves the whole row and column (3 shared weights)")

    def apply_bonus(self, items, h):
        if not self.p.learn:
            return None
        changes: list = []
        for s, a, w in items:
            for i in self.features(s):
                self._apply("W", i, a, self.tables["W"][i][a] + self.p.alpha / 3.0 * w * h, changes)
        if not changes:
            return None
        s0, a0, _ = items[0]
        return Update("feedback", s0, a0, changes=tuple(changes), alpha=self.p.alpha, target=h,
                      note=f"human feedback {h:+.2f} (shared weights)")

    def reset_pairs(self, pairs):
        """Weights are shared, so only 'forget everything' is meaningful: reset when every pair is listed."""
        pairs = list(pairs)
        if len(pairs) < self.n * N_ACTIONS:
            return ()
        changes: list = []
        for i, row in enumerate(self.tables["W"]):
            for a in ACTIONS:
                self._apply("W", i, a, 0.0, changes)
        self.N = [[0] * N_ACTIONS for _ in range(self.n)]
        return tuple(changes)

    def get_state(self):
        st = super().get_state()
        st["extra"] = {"rows": self.rows, "cols": self.cols}
        return st

    def set_state(self, st):
        self.epsilon = float(st["epsilon"])
        self.episodes = int(st["episodes"])
        ex = st.get("extra") or {}
        self.rows, self.cols = int(ex.get("rows", self.rows)), int(ex.get("cols", self.cols))
        W = st["tables"]["W"]
        if self.rows and len(W) != self.rows + self.cols + 1:
            raise ValueError("weight shape does not match the world")
        self.tables["W"] = [[float(x) for x in r] for r in W]
        self.N = [[int(x) for x in r] for r in st["N"]]


for _cls in (PrioritizedSweeping, Reinforce, ActorCritic, LinearQ):
    ALGORITHMS[_cls.key] = _cls
