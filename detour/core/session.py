"""A live experiment: one world, one agent, its history and its statistics.

The session is the only place where agent and world meet. It advances one
*event* at a time:

* ``step``      one sampled transition s, a -> r, s' (and the agent's update)
* ``sweep``     one Bellman sweep of a planner (model-based, no transition)
* ``improve``   one policy-improvement step of policy iteration
* ``end``       end-of-episode learning (Monte Carlo)
* ``feedback``  human reward credited to recent transitions
* ``edit``      a change to the world (and any reset of estimates it caused)

Every event is recorded in ``History`` with the exact table changes it made,
so the timeline can replay the agent's knowledge at any recorded event.
Nothing here knows about Qt, animation or hardware: the UI drives
``step()`` as fast as it likes and renders whatever state it finds.
"""

from __future__ import annotations

import random
from collections import OrderedDict, deque
from dataclasses import dataclass
from typing import Callable, Optional

from . import planning as plan
from .agents import Agent, Decision, Params, Transition, Update, argmax_set, make_agent
from .world import ACTIONS, CONVEYOR, GOAL, LAVA, WALL, World, WorldError, affected_pairs

OUTCOME_GOAL, OUTCOME_LAVA, OUTCOME_TIMEOUT = "goal", "lava", "timeout"
OUTCOME_STUCK, OUTCOME_INTERRUPTED = "stuck", "interrupted"

CREDIT_MODES = ("last", "window", "trace")


class Record:
    """One event in the history."""

    __slots__ = ("i", "kind", "ep", "t", "s", "a", "s2", "r", "rh", "event", "term", "trunc",
                 "explored", "greedy", "eps", "moved", "u", "ver", "note")

    def __init__(self, i, kind, ep, t=0, s=-1, a=-1, s2=-1, r=0.0, rh=0.0, event="", term=False,
                 trunc=False, explored=False, greedy=(), eps=0.0, moved=-1, u=None, ver=0, note=""):
        self.i, self.kind, self.ep, self.t = i, kind, ep, t
        self.s, self.a, self.s2, self.r, self.rh = s, a, s2, r, rh
        self.event, self.term, self.trunc = event, term, trunc
        self.explored, self.greedy, self.eps, self.moved = explored, greedy, eps, moved
        self.u: Optional[Update] = u
        self.ver = ver
        self.note = note

    @property
    def changes(self) -> tuple:
        return self.u.changes if self.u is not None else ()

    def to_list(self) -> list:
        u = self.u
        ud = None
        if u is not None:
            ud = [u.kind, u.s, u.a, u.q_old, u.boot, u.boot_kind, u.target, u.td, u.q_new, u.alpha,
                  u.gamma, u.a2, [list(c) for c in u.changes], u.note]
        return [self.i, self.kind, self.ep, self.t, self.s, self.a, self.s2, self.r, self.rh, self.event,
                self.term, self.trunc, self.explored, list(self.greedy), self.eps, self.moved, self.ver,
                self.note, ud]

    @classmethod
    def from_list(cls, v: list) -> "Record":
        (i, kind, ep, t, s, a, s2, r, rh, event, term, trunc, explored, greedy, eps, moved, ver,
         note, ud) = v
        u = None
        if ud is not None:
            (k, us, ua, qo, boot, bk, target, td, qn, alpha, gamma, a2, ch, unote) = ud
            u = Update(k, us, ua, qo, boot, bk, target, td, qn, alpha, gamma, a2,
                       tuple((str(c[0]), int(c[1]), int(c[2]), float(c[3]), float(c[4])) for c in ch), unote)
        return cls(int(i), str(kind), int(ep), int(t), int(s), int(a), int(s2), float(r), float(rh),
                   str(event), bool(term), bool(trunc), bool(explored), tuple(greedy), float(eps),
                   int(moved), u, int(ver), str(note))


@dataclass
class EpisodeStat:
    ep: int
    steps: int
    ret: float            # total reward used for learning (environment + human)
    env_ret: float
    human_ret: float
    outcome: str
    epsilon: float
    explore_frac: float
    mean_abs_td: float
    version: int
    greedy_ret: float     # return of the greedy policy right after this episode (evaluation)
    greedy_ok: bool       # the greedy policy reaches a goal
    start_event: int

    @property
    def success(self) -> bool:
        return self.outcome == OUTCOME_GOAL

    def to_list(self):
        return [self.ep, self.steps, self.ret, self.env_ret, self.human_ret, self.outcome, self.epsilon,
                self.explore_frac, self.mean_abs_td, self.version, self.greedy_ret, self.greedy_ok,
                self.start_event]

    @classmethod
    def from_list(cls, v):
        return cls(int(v[0]), int(v[1]), float(v[2]), float(v[3]), float(v[4]), str(v[5]), float(v[6]),
                   float(v[7]), float(v[8]), int(v[9]), float(v[10]), bool(v[11]), int(v[12]))


class Stats:
    """Per-state statistics for the visualisations. All of it is observed data."""

    def __init__(self, n: int):
        self.n = n
        self.visits = [0] * n
        self.sa = [[0] * 4 for _ in range(n)]
        self.explore = [[0] * 4 for _ in range(n)]
        self.td = [[0.0] * 4 for _ in range(n)]
        self.td_at = [[-1] * 4 for _ in range(n)]     # event index of the last TD update
        self.edges: dict = {}
        self.last_path: list = []
        self.last_success: list = []
        self.best: tuple = (None, [])                # (return, path)
        self.seen_next: dict = {}                    # (s, a) -> last s' observed (for surprise)

    def get_state(self) -> dict:
        return {"visits": self.visits[:], "sa": [r[:] for r in self.sa],
                "explore": [r[:] for r in self.explore], "td": [r[:] for r in self.td],
                "td_at": [r[:] for r in self.td_at],
                "edges": [[a, b, c] for (a, b), c in self.edges.items()],
                "last_path": self.last_path[:], "last_success": self.last_success[:],
                "best": [self.best[0], self.best[1][:]],
                "seen_next": [[s, a, s2] for (s, a), s2 in self.seen_next.items()]}

    def set_state(self, d: dict) -> None:
        self.visits = [int(x) for x in d["visits"]]
        self.sa = [[int(x) for x in r] for r in d["sa"]]
        self.explore = [[int(x) for x in r] for r in d["explore"]]
        self.td = [[float(x) for x in r] for r in d["td"]]
        self.td_at = [[int(x) for x in r] for r in d["td_at"]]
        self.edges = {(int(a), int(b)): int(c) for a, b, c in d["edges"]}
        self.last_path = [int(x) for x in d["last_path"]]
        self.last_success = [int(x) for x in d["last_success"]]
        b = d.get("best") or [None, []]
        self.best = (None if b[0] is None else float(b[0]), [int(x) for x in b[1]])
        self.seen_next = {(int(s), int(a)): int(s2) for s, a, s2 in d.get("seen_next", [])}


@dataclass
class Snapshot:
    ep: int
    i: int                 # index of the next event at the time of the snapshot
    agent: dict
    rng_env: tuple
    rng_agent: tuple
    stats: dict
    ver: int
    steps: int
    n_episodes: int
    n_changes: int

    def to_dict(self):
        return {"ep": self.ep, "i": self.i, "agent": self.agent, "rng_env": _rng_to_json(self.rng_env),
                "rng_agent": _rng_to_json(self.rng_agent), "stats": self.stats, "ver": self.ver,
                "steps": self.steps, "n_episodes": self.n_episodes, "n_changes": self.n_changes}

    @classmethod
    def from_dict(cls, d):
        return cls(int(d["ep"]), int(d["i"]), d["agent"], _rng_from_json(d["rng_env"]),
                   _rng_from_json(d["rng_agent"]), d["stats"], int(d["ver"]), int(d["steps"]),
                   int(d["n_episodes"]), int(d["n_changes"]))


def _rng_to_json(st):
    return [st[0], list(st[1]), st[2]]


def _rng_from_json(v):
    return (int(v[0]), tuple(int(x) for x in v[1]), v[2])


class History:
    """Bounded event log plus snapshots taken at episode starts.

    Records are kept in a ring buffer (``limit`` events). Snapshots are kept
    for at most ``max_snapshots`` episodes; when there are too many, every
    other one in the older half is dropped, so old history gets coarser
    instead of disappearing."""

    def __init__(self, limit: int = 200_000, max_snapshots: int = 1500):
        self.limit = limit
        self.max_snapshots = max_snapshots
        self.records: deque = deque(maxlen=limit)
        self.snapshots: "OrderedDict[int, Snapshot]" = OrderedDict()
        self.worlds: dict = {}          # version -> world dict

    def add(self, rec: Record) -> None:
        self.records.append(rec)

    @property
    def first(self) -> int:
        return self.records[0].i if self.records else 0

    @property
    def last(self) -> int:
        return self.records[-1].i if self.records else -1

    def get(self, i: int) -> Optional[Record]:
        if not self.records:
            return None
        k = i - self.records[0].i
        if 0 <= k < len(self.records):
            return self.records[k]
        return None

    def span(self, a: int, b: int):
        """Records with a <= i <= b that are still retained."""
        if not self.records:
            return []
        lo = max(a, self.records[0].i) - self.records[0].i
        hi = min(b, self.records[-1].i) - self.records[0].i
        if hi < lo:
            return []
        return [self.records[k] for k in range(lo, hi + 1)]

    def snapshot_for(self, i: int) -> Optional[Snapshot]:
        """The latest snapshot taken at or before event i whose follow-up records are retained."""
        best = None
        for snap in self.snapshots.values():
            if snap.i <= i + 1 and (snap.i >= self.first or snap.i == i + 1 or not self.records):
                if best is None or snap.i > best.i:
                    best = snap
        return best

    def add_snapshot(self, snap: Snapshot) -> None:
        self.snapshots[snap.ep] = snap
        if len(self.snapshots) > self.max_snapshots:
            keys = list(self.snapshots.keys())
            old = keys[1:len(keys) // 2]
            for k in old[::2]:
                del self.snapshots[k]

    def truncate_after(self, i: int, ep: int) -> None:
        while self.records and self.records[-1].i >= i:
            self.records.pop()
        for k in [k for k in self.snapshots if k > ep]:
            del self.snapshots[k]

    def clear(self) -> None:
        self.records.clear()
        self.snapshots.clear()


class Session:
    """One experiment. See the module docstring."""

    def __init__(self, world: World, algo: str = "qlearning", params: Optional[Params] = None,
                 seed: int = 0, name: str = "Experiment", history_limit: int = 200_000):
        self.world = world
        self.algo = algo
        self.params = params or Params()
        bad = self.params.validate()
        if bad:
            raise ValueError("; ".join(bad))
        self.seed = int(seed)
        self.name = name
        self.on_change = "preserve"      # preserve / affected / reset
        self.credit = "last"             # last / window / trace
        self.credit_window = 3
        self.credit_decay = 0.6
        self.evaluate_only = False       # act greedily, learn nothing
        self.history = History(history_limit)
        self.listeners: list[Callable] = []
        self._reset_all()

    # ---- construction ---------------------------------------------------
    def _reset_all(self) -> None:
        self.rng_env = random.Random(self.seed * 2 + 1)
        self.rng_agent = random.Random(self.seed * 2 + 2)
        self.agent: Agent = make_agent(self.algo, self.world.n_states, self.params, self.rng_agent)
        if self.agent.model_based or self.agent.needs_world:
            self.agent.bind(self.world)
        self.stats = Stats(self.world.n_states)
        self.episodes: list[EpisodeStat] = []
        self.changes: list[dict] = []     # environment edits: {"ep", "i", "ver", "what"}
        self.events = 0                    # index of the next event
        self.steps = 0                     # environment transitions so far
        self.episode = 0
        self.pos: Optional[int] = None     # None between episodes
        self.shown_pos = self.world.start  # where to draw the agent (stays on the terminal cell)
        self.pending: Optional[Decision] = None
        self.last: Optional[Record] = None
        self.recent: deque = deque(maxlen=12)   # (s, a, record index, episode) for feedback credit
        self.undo_stack: list = []
        self.redo_stack: list = []
        self.history.clear()
        self.history.worlds = {self.world.version: self.world.to_dict()}
        self._ep_reset_counters()

    def _ep_reset_counters(self) -> None:
        self.t = 0
        self.ep_steps: list = []
        self.ep_ret = 0.0
        self.ep_env = 0.0
        self.ep_human = 0.0
        self.ep_explore = 0
        self.ep_td = 0.0
        self.ep_start_event = self.events
        self.traj: list = []

    def reset_learning(self) -> None:
        """Forget everything learned (tables, statistics, history). The world stays."""
        self._reset_all()
        self._emit("reset")

    def reset_episode(self) -> None:
        """Abandon the current episode without ending it; learned values stay."""
        if self.pos is not None:
            self._finish_episode(OUTCOME_INTERRUPTED, learn=False)
        self.shown_pos = self.world.start
        self._emit("episode")

    def set_algorithm(self, algo: str, params: Optional[Params] = None) -> None:
        self.algo = algo
        if params is not None:
            self.params = params
        self._reset_all()
        self._emit("reset")

    def set_params(self, **changes) -> None:
        """Change hyperparameters in place (learned values are kept)."""
        p = self.params.copy(**changes)
        bad = p.validate()
        if bad:
            raise ValueError("; ".join(bad))
        eps_changed = "epsilon" in changes
        self.params = p
        self.agent.p = p
        if eps_changed:
            self.agent.epsilon = 0.0 if (self.agent.model_based or self.agent.family == "pg") else p.epsilon
        if self.agent.model_based:
            self.agent.world_changed()
        self._emit("params")

    def _emit(self, what: str) -> None:
        for fn in list(self.listeners):
            fn(what)

    # ---- the main loop --------------------------------------------------
    @property
    def planning(self) -> bool:
        """True while a planner still has sweeps to do."""
        return self.agent.model_based and not self.agent.converged

    def step(self) -> Record:
        if self.planning:
            return self._plan()
        if self.pos is None:
            self._begin_episode()
        w, ag = self.world, self.agent
        s = self.pos
        legal = w.legal_actions(s)
        if not legal:     # boxed in (mask mode): a dead end
            rec = self._record("step", s=s, s2=s, event="stuck", term=True)
            self._finish_episode(OUTCOME_STUCK)
            return rec
        dec = self.pending
        self.pending = None
        if dec is None or dec.action not in legal:
            dec = ag.act(s, legal, greedy_only=self.evaluate_only)
        a = dec.action
        s2, r, ev, term, moved = w.sample(s, a, self.rng_env)
        self.t += 1
        self.steps += 1
        legal2 = () if term else w.legal_actions(s2)
        if not term and not legal2:
            term, ev = True, "stuck"
        trunc = (not term) and self.t >= w.dynamics.max_steps
        nxt = None
        if ag.next_action_first and not term:
            nxt = ag.act(s2, legal2, greedy_only=self.evaluate_only)
        u = None
        if not self.evaluate_only:
            u = ag.learn(Transition(s, a, r, s2, term, trunc, legal2), nxt)
        # statistics
        st = self.stats
        st.visits[s2] += 1
        st.sa[s][a] += 1
        if dec.explored:
            st.explore[s][a] += 1
            self.ep_explore += 1
        st.edges[(s, s2)] = st.edges.get((s, s2), 0) + 1
        surprise = (s, a) in st.seen_next and st.seen_next[(s, a)] != s2 and not w.stochastic
        st.seen_next[(s, a)] = s2
        if u is not None and u.kind == "td":
            st.td[s][a] = u.td
            st.td_at[s][a] = self.events
            self.ep_td += abs(u.td)
        self.ep_steps.append((s, a, r))
        self.ep_ret += r
        self.ep_env += r
        self.traj.append(s2)
        rec = self._record("step", s=s, a=a, s2=s2, r=r, event=ev, term=term, trunc=trunc,
                           explored=dec.explored, greedy=dec.greedy, eps=dec.epsilon, moved=moved, u=u,
                           note="surprise" if surprise else "")
        self.recent.append((s, a, rec.i, self.episode))
        self.shown_pos = s2
        if term:
            self._finish_episode({"goal": OUTCOME_GOAL, "lava": OUTCOME_LAVA}.get(ev, OUTCOME_STUCK))
        elif trunc:
            self._finish_episode(OUTCOME_TIMEOUT)
        else:
            self.pos = s2
            self.pending = nxt
        return rec

    def _plan(self) -> Record:
        u = self.agent.plan_step()
        return self._record(u.kind, u=u, note=u.note)

    def _record(self, kind: str, **kw) -> Record:
        rec = Record(self.events, kind, self.episode, self.t, ver=self.world.version, **kw)
        self.events += 1
        self.history.add(rec)
        self.last = rec
        return rec

    def _begin_episode(self) -> None:
        self._ep_reset_counters()
        self.pos = self.world.start
        self.shown_pos = self.pos
        self.traj = [self.pos]
        self.stats.visits[self.pos] += 1
        self.agent.start_episode(self.pos)
        self.pending = None
        self._snapshot()

    def _finish_episode(self, outcome: str, learn: bool = True) -> None:
        u = self.agent.end_episode(self.ep_steps if (learn and outcome != OUTCOME_INTERRUPTED) else [])
        if u is not None and u.changes:
            self._record("end", u=u, note=u.note)
        st = self.stats
        st.last_path = self.traj[:]
        if outcome == OUTCOME_GOAL:
            st.last_success = self.traj[:]
            if st.best[0] is None or self.ep_ret > st.best[0] + 1e-12:
                st.best = (self.ep_ret, self.traj[:])
        g_ret, g_ok = self.greedy_check()
        n = max(1, self.t)
        self.episodes.append(EpisodeStat(
            self.episode, self.t, self.ep_ret, self.ep_env, self.ep_human, outcome,
            self.agent.epsilon, self.ep_explore / n, self.ep_td / n, self.world.version,
            g_ret, g_ok, self.ep_start_event))
        self.episode += 1
        self.pos = None
        self.pending = None
        self._emit("episode_end")
        dy = self.world.dynamics
        if dy.drift_every > 0 and outcome != OUTCOME_INTERRUPTED and self.episode % dy.drift_every == 0:
            self._drift()

    def _drift(self) -> None:
        """Non-stationary worlds move a few walls. Deterministic per (seed, episode), recorded as an edit."""
        from .generator import shuffle_walls
        plan = shuffle_walls(self.world, random.Random(f"drift:{self.seed}:{self.episode}"),
                             self.world.dynamics.drift_walls)
        if not plan:
            return

        def apply(w):
            for s, kind in plan:
                w.set_cell(s, kind)
        try:
            self.edit(apply, "the world shifted", [s for s, _ in plan])
        except WorldError:
            pass

    # ---- batch running ---------------------------------------------------
    def run(self, steps: Optional[int] = None, episodes: Optional[int] = None,
            max_events: int = 10_000_000) -> int:
        """Advance until a number of transitions or finished episodes. Returns events run."""
        target_ep = self.episode + episodes if episodes is not None else None
        target_steps = self.steps + steps if steps is not None else None
        n = 0
        while n < max_events:
            if target_ep is not None and self.episode >= target_ep and self.pos is None:
                break
            if target_steps is not None and self.steps >= target_steps:
                break
            if self.planning and target_ep is None and target_steps is None:
                break
            self.step()
            n += 1
        return n

    def plan_until_converged(self, max_sweeps: int = plan.MAX_SWEEPS) -> int:
        n = 0
        while self.planning and n < max_sweeps:
            self.step()
            n += 1
        return n

    # ---- evaluation -----------------------------------------------------
    def greedy_check(self) -> tuple[float, bool]:
        """Return of the current greedy policy from the start (one rollout, fixed seed)."""
        rng = random.Random(self.seed * 7919 + 13)
        ret, ok, _, _ = plan.greedy_rollout(self.world, self.agent.q, rng)
        return ret, ok

    def optimal_return(self) -> tuple[float, bool]:
        """What the referee's optimal policy gets from the start (same rollout seed)."""
        sol = plan.solve(self.world, self.params.gamma)
        rng = random.Random(self.seed * 7919 + 13)
        ret, ok, _, _ = plan.greedy_rollout(self.world, lambda s: sol.Q[s], rng)
        return ret, ok

    def evaluate(self, episodes: int = 10, seed: Optional[int] = None) -> dict:
        rng = random.Random(self.seed * 104729 + 7 if seed is None else seed)
        rets, wins, lens = [], 0, []
        for _ in range(episodes):
            ret, ok, n, _ = plan.greedy_rollout(self.world, self.agent.q, rng)
            rets.append(ret)
            wins += ok
            lens.append(n)
        return {"mean_return": sum(rets) / len(rets), "success": wins / episodes,
                "mean_length": sum(lens) / len(lens)}

    # ---- human feedback -------------------------------------------------
    def feedback(self, h: float) -> Optional[Record]:
        """Credit human reward h to recent transitions (see docs/detour/math.md)."""
        if not self.recent or self.evaluate_only:
            return None
        recent = list(self.recent)
        if self.credit == "last":
            chosen = [(recent[-1], 1.0)]
        elif self.credit == "window":
            chosen = [(x, 1.0) for x in recent[-self.credit_window:]]
        else:
            chosen = [(x, self.credit_decay ** k) for k, x in enumerate(reversed(recent[-8:]))]
            chosen.reverse()
        items = [(s, a, w) for (s, a, _, _), w in chosen]
        u = None
        if self.agent.family == "mc" and self.pos is not None:
            # Monte Carlo learns at the end of the episode: add the reward to the steps it is credited to.
            weight_by_event = {i: w for (s, a, i, ep), w in chosen if ep == self.episode}
            ev_steps = [r.i for r in self.history.span(self.ep_start_event, self.events) if r.kind == "step"]
            k = 0
            for pos_k, ev in enumerate(ev_steps):
                if ev in weight_by_event and pos_k < len(self.ep_steps):
                    s, a, r = self.ep_steps[pos_k]
                    self.ep_steps[pos_k] = (s, a, r + h * weight_by_event[ev])
                    k += 1
            u = Update("feedback", items[0][0], items[0][1], target=h,
                       note=f"human feedback {h:+.2f} added to {k} step reward(s) of this episode")
        else:
            u = self.agent.apply_bonus(items, h)
        self.ep_human += h
        self.ep_ret += h
        rec = self._record("feedback", s=items[-1][0], a=items[-1][1], rh=h, u=u,
                           note=f"{'+' if h > 0 else '−'} feedback ({self.credit})")
        self._emit("feedback")
        return rec

    # ---- editing the world --------------------------------------------
    def edit(self, fn: Callable[[World], None], what: str, cells=()) -> Optional[Record]:
        """Apply an edit to the live world. Raises WorldError if the edit is not allowed."""
        before = self.world.to_dict()
        ver = self.world.version
        sig = self.world.signature()
        try:
            fn(self.world)
        except WorldError:
            self.world = World.from_dict(before)
            self.world.version = ver
            if self.agent.model_based or self.agent.needs_world:
                self.agent.bind(self.world)
            raise
        if self.world.signature() == sig:
            return None
        self.undo_stack.append((before, what))
        self.redo_stack.clear()
        return self._after_edit(what, cells)

    def _after_edit(self, what: str, cells) -> Record:
        w = self.world
        if w.version in self.history.worlds or w.version == 0:
            w.version = max(self.history.worlds) + 1
        self.history.worlds[w.version] = w.to_dict()
        changes: tuple = ()
        if self.on_change == "reset":
            changes = self.agent.reset_pairs([(s, a) for s in range(w.n_states) for a in ACTIONS])
        elif self.on_change == "affected" and cells:
            changes = self.agent.reset_pairs(sorted(affected_pairs(w, cells)))
        self.agent.world_changed()
        self.changes.append({"ep": self.episode, "i": self.events, "ver": w.version, "what": what,
                             "steps": self.steps})
        u = Update("edit", changes=changes, note=what)
        rec = self._record("edit", u=u, note=what)
        if self.pos is not None:
            here = w.cells[self.pos].kind
            if here in (WALL, GOAL, LAVA):
                self._finish_episode(OUTCOME_INTERRUPTED, learn=False)
                self.shown_pos = w.start
        if self.pos is None:
            self.shown_pos = w.start
        self.pending = None
        self._emit("edit")
        return rec

    def set_cell(self, s: int, kind: str, **kw) -> Optional[Record]:
        from .world import KIND_LABELS
        r, c = self.world.rc(s)
        return self.edit(lambda w: w.set_cell(s, kind, **kw),
                         f"{KIND_LABELS.get(kind, kind)} at ({r}, {c})", cells=(s,))

    def set_start(self, s: int) -> Optional[Record]:
        r, c = self.world.rc(s)
        return self.edit(lambda w: w.set_start(s), f"Start moved to ({r}, {c})", cells=())

    def replace_world(self, world: World, what: str = "New world") -> None:
        """Swap in a different world of the same size as an edit; otherwise start over."""
        if world.n_states != self.world.n_states or world.rows != self.world.rows:
            self.world = world
            self._reset_all()
            self._emit("reset")
            return
        new = world.to_dict()
        def fn(w):
            nw = World.from_dict(new)
            w.cells, w.start, w.rewards, w.dynamics, w.name = nw.cells, nw.start, nw.rewards, nw.dynamics, nw.name
            w.invalidate()
        diff = [s for s in range(world.n_states)
                if self.world.cells[s] != world.cells[s]]
        self.edit(fn, what, cells=diff)

    def undo(self) -> bool:
        if not self.undo_stack:
            return False
        before, what = self.undo_stack.pop()
        cur = self.world.to_dict()
        self._restore_world_dict(before)
        self.redo_stack.append((cur, what))
        self._after_edit(f"Undo: {what}", self._diff_cells(cur, before))
        return True

    def redo(self) -> bool:
        if not self.redo_stack:
            return False
        after, what = self.redo_stack.pop()
        cur = self.world.to_dict()
        self._restore_world_dict(after)
        self.undo_stack.append((cur, what))
        self._after_edit(f"Redo: {what}", self._diff_cells(cur, after))
        return True

    @staticmethod
    def _diff_cells(a: dict, b: dict) -> list:
        return [s for s, (x, y) in enumerate(zip(a["cells"], b["cells"])) if x != y]

    def _restore_world_dict(self, d: dict) -> None:
        nw = World.from_dict(d)
        w = self.world
        w.cells, w.start, w.rewards, w.dynamics, w.name = nw.cells, nw.start, nw.rewards, nw.dynamics, nw.name
        w.invalidate()

    def world_report(self) -> list[str]:
        return self.world.validate()

    # ---- snapshots, restore, branch ------------------------------------
    def _snapshot(self) -> None:
        if self.episode in self.history.snapshots:
            return
        self.history.add_snapshot(self._make_snapshot())

    def _make_snapshot(self) -> Snapshot:
        return Snapshot(self.episode, self.events, self.agent.get_state(), self.rng_env.getstate(),
                        self.rng_agent.getstate(), self.stats.get_state(), self.world.version, self.steps,
                        len(self.episodes), len(self.changes))

    def restorable_episodes(self) -> list[int]:
        return list(self.history.snapshots.keys())

    def restore(self, ep: int) -> None:
        """Rewind the live experiment to the start of episode ``ep`` (later history is discarded)."""
        snap = self.history.snapshots.get(ep)
        if snap is None:
            raise KeyError(f"no snapshot for episode {ep}")
        self._load_snapshot(snap)
        self.history.truncate_after(snap.i, ep)
        self._emit("reset")

    def _load_snapshot(self, snap: Snapshot) -> None:
        self.world = World.from_dict(self.history.worlds[snap.ver])
        self.world.version = snap.ver
        self.agent = make_agent(self.algo, self.world.n_states, self.params, self.rng_agent)
        self.agent.set_state(snap.agent)
        if self.agent.model_based:
            self.agent.world = self.world
        elif self.agent.needs_world:
            self.agent.bind(self.world)
        self.rng_env.setstate(snap.rng_env)
        self.rng_agent.setstate(snap.rng_agent)
        self.stats = Stats(self.world.n_states)
        self.stats.set_state(snap.stats)
        self.episodes = self.episodes[:snap.n_episodes]
        self.changes = self.changes[:snap.n_changes]
        self.events = snap.i
        self.steps = snap.steps
        self.episode = snap.ep
        self.pos = None
        self.pending = None
        self.shown_pos = self.world.start
        self.recent.clear()
        self._ep_reset_counters()
        self.last = None

    def branch(self, ep: int, name: Optional[str] = None, **param_changes) -> "Session":
        """A new, independent session starting from this one's state at the start of episode ``ep``."""
        snap = self.history.snapshots.get(ep)
        if snap is None:
            raise KeyError(f"no snapshot for episode {ep}")
        world = World.from_dict(self.history.worlds[snap.ver])
        params = self.params.copy(**param_changes)
        b = Session(world, self.algo, params, self.seed, name or f"{self.name} · branch @ {ep}",
                    self.history.limit)
        b.on_change, b.credit = self.on_change, self.credit
        b.history.worlds = {k: v for k, v in self.history.worlds.items() if k <= snap.ver}
        b.world.version = snap.ver
        b.episodes = self.episodes[:snap.n_episodes]
        b.changes = self.changes[:snap.n_changes]
        b._load_snapshot(snap)
        b.params = params
        b.agent.p = params
        if "epsilon" in param_changes:
            b.agent.epsilon = params.epsilon
        b.parent = (self.name, ep)
        return b

    # ---- reviewing history ---------------------------------------------
    def reviewer(self) -> "Reviewer":
        return Reviewer(self)

    # ---- persistence ----------------------------------------------------
    def to_dict(self, history: bool = True, max_records: int = 50_000) -> dict:
        d = {
            "format": "detour-experiment", "version": 1,
            "name": self.name, "algo": self.algo, "params": vars(self.params).copy(), "seed": self.seed,
            "world": self.world.to_dict(), "world_version": self.world.version,
            "on_change": self.on_change, "credit": self.credit,
            "agent": self.agent.get_state(), "stats": self.stats.get_state(),
            "rng_env": _rng_to_json(self.rng_env.getstate()),
            "rng_agent": _rng_to_json(self.rng_agent.getstate()),
            "episodes": [e.to_list() for e in self.episodes],
            "changes": self.changes, "events": self.events, "steps": self.steps, "episode": self.episode,
            "worlds": {str(k): v for k, v in self.history.worlds.items()},
        }
        if history:
            recs = list(self.history.records)[-max_records:]
            first = recs[0].i if recs else self.events
            d["records"] = [r.to_list() for r in recs]
            d["snapshots"] = [s.to_dict() for s in self.history.snapshots.values() if s.i >= first]
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Session":
        if d.get("format") != "detour-experiment":
            raise ValueError("not a DETOUR experiment file")
        if int(d.get("version", 0)) > 1:
            raise ValueError("this experiment was saved by a newer DETOUR")
        world = World.from_dict(d["world"])
        params = Params.from_dict(d.get("params", {}))
        algo = str(d.get("algo", "qlearning"))
        sess = cls(world, algo, params, int(d.get("seed", 0)), str(d.get("name", "Experiment")))
        sess.on_change = d.get("on_change", "preserve")
        sess.credit = d.get("credit", "last")
        sess.world.version = int(d.get("world_version", 0))
        sess.history.worlds = {int(k): v for k, v in d.get("worlds", {}).items()} or {
            sess.world.version: sess.world.to_dict()}
        sess.agent.set_state(d["agent"])
        if sess.agent.model_based or sess.agent.needs_world:
            sess.agent.bind(sess.world)
            sess.agent._load_extra(d["agent"].get("extra") or {})
        sess.stats.set_state(d["stats"])
        sess.rng_env.setstate(_rng_from_json(d["rng_env"]))
        sess.rng_agent.setstate(_rng_from_json(d["rng_agent"]))
        sess.episodes = [EpisodeStat.from_list(e) for e in d.get("episodes", [])]
        sess.changes = list(d.get("changes", []))
        sess.events = int(d.get("events", 0))
        sess.steps = int(d.get("steps", 0))
        sess.episode = int(d.get("episode", len(sess.episodes)))
        for r in d.get("records", []):
            sess.history.add(Record.from_list(r))
        for s in d.get("snapshots", []):
            snap = Snapshot.from_dict(s)
            sess.history.snapshots[snap.ep] = snap
        return sess


class ReviewState:
    """The agent's knowledge as it was right after event ``i``."""

    def __init__(self, i, record, q_tables, visits, world, pos, traj, epsilon, episode):
        self.i, self.record = i, record
        self.tables, self.visits, self.world = q_tables, visits, world
        self.pos, self.traj, self.epsilon, self.episode = pos, traj, epsilon, episode


class Reviewer:
    """Read-only time travel over a session's history.

    It rebuilds the agent's tables from the nearest snapshot and replays the
    recorded changes, then moves forwards or backwards incrementally. It
    never touches the live session."""

    def __init__(self, session: Session):
        self.sess = session
        self.agent: Optional[Agent] = None
        self.visits: list = []
        self.cur: int = -2
        self._worlds: dict = {}

    def available(self) -> tuple[int, int]:
        h = self.sess.history
        if not h.records:
            return (0, -1)
        first = h.first
        snaps = [s.i for s in h.snapshots.values() if s.i >= first]
        lo = min(snaps) if snaps else h.last + 1
        return (lo, h.last)

    def _world(self, ver: int) -> World:
        w = self._worlds.get(ver)
        if w is None:
            d = self.sess.history.worlds.get(ver)
            if d is None:
                d = self.sess.world.to_dict()
            w = World.from_dict(d)
            w.version = ver
            self._worlds[ver] = w
        return w

    def _rebuild(self, i: int) -> bool:
        h = self.sess.history
        snap = None
        for sn in h.snapshots.values():
            if sn.i <= i and sn.i >= h.first and (snap is None or sn.i > snap.i):
                snap = sn
        if snap is None:
            return False
        ag = make_agent(self.sess.algo, self.sess.world.n_states, self.sess.params, random.Random(0))
        ag.set_state(snap.agent)
        self.agent = ag
        self.visits = list(snap.stats["visits"])
        self.cur = snap.i - 1
        self._snap_ep = snap.ep
        return True

    def _apply(self, rec: Record, reverse: bool) -> None:
        if rec.changes:
            self.agent.apply_changes(rec.changes, reverse=reverse)
        if rec.kind == "step":
            d = -1 if reverse else 1
            self.visits[rec.s2] += d
            if rec.t == 1 and rec.ep != self._snap_ep:
                self.visits[rec.s] += d      # the visit counted when that episode began

    def seek(self, i: int) -> Optional[ReviewState]:
        h = self.sess.history
        lo, hi = self.available()
        if hi < lo:
            return None
        i = max(lo, min(hi, i))
        if (self.agent is None or self.agent.key != self.sess.algo or abs(i - self.cur) > 400
                or self.cur < lo - 1 or self.cur > hi):
            if not self._rebuild(i):
                return None
        while self.cur < i:
            self.cur += 1
            rec = h.get(self.cur)
            if rec is None:
                return None
            self._apply(rec, False)
        while self.cur > i:
            rec = h.get(self.cur)
            if rec is None:
                return None
            self._apply(rec, True)
            self.cur -= 1
        rec = h.get(i)
        # trajectory of this episode up to i
        traj = []
        ep_recs = []
        j = i
        while True:
            r = h.get(j)
            if r is None or r.ep != rec.ep:
                break
            if r.kind == "step":
                ep_recs.append(r)
            j -= 1
            if j < h.first:
                break
        ep_recs.reverse()
        if ep_recs:
            traj = [ep_recs[0].s] + [r.s2 for r in ep_recs]
        world = self._world(rec.ver)
        pos = rec.s2 if rec.kind == "step" else (traj[-1] if traj else world.start)
        tables = {k: [row[:] for row in v] for k, v in self.agent.tables.items()}
        eps = rec.eps if rec.kind == "step" else self.agent.epsilon
        return ReviewState(i, rec, tables, self.visits[:], world, pos, traj, eps, rec.ep)

    def q_before(self, i: int) -> Optional[dict]:
        """Tables as they were just before event i (for explaining its update)."""
        st = self.seek(i)
        if st is None:
            return None
        rec = st.record
        tables = {k: [row[:] for row in v] for k, v in st.tables.items()}
        for table, s, a, old, new in reversed(rec.changes):
            if table in tables:
                tables[table][s][a] = old
        return tables
