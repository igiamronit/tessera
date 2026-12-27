"""The bridge between a Session and everything that shows or drives it.

Training runs on the UI thread in time slices: each 16 ms tick runs as many
transitions as the speed asks for, but never more than ~9 ms of work, so the
UI stays responsive at any speed and edits from the mouse or the keypad always
land *between* transitions (no locks, no races). The session's speed is
independent of rendering: views and the keypad sample the newest state at
their own rates and never queue stale frames. Statistical comparisons with
many seeds run in worker processes (see core/arena.py).
"""

from __future__ import annotations

import random
import time
from typing import Optional

from PyQt6.QtCore import QElapsedTimer, QObject, QTimer, pyqtSignal, Qt

from ..core import metrics
from ..core.agents import ALGORITHMS, Params
from ..core.experiments import Experiment
from ..core.agents import make_agent
from ..core.session import Record, Session
from ..core.world import (BONUS, CONVEYOR, FLOOR, GOAL, ICE, KIND_LABELS, LAVA, MUD, PENALTY, RIGHT, WALL,
                          WorldError)
from . import theme
from .anim import Animator
from .scene import Frame, value_range

SPEEDS = [0.5, 1, 2, 4, 8, 15, 30, 60, 150, 500, 2000, float("inf")]
SPEED_LABELS = ["0.5/s", "1/s", "2/s", "4/s", "8/s", "15/s", "30/s", "60/s", "150/s", "500/s", "2k/s", "Max"]
ANIMATED_UP_TO = 15      # steps/s at which every step is animated

TOOLS = [
    ("select", "Select / inspect", "V", None),
    ("start", "Agent start", "S", None),
    ("goal", "Goal", "G", GOAL),
    ("wall", "Wall", "W", WALL),
    ("lava", "Lava", "L", LAVA),
    ("reward", "Reward tile", "R", BONUS),
    ("hazard", "Hazard tile", "H", PENALTY),
    ("terrain", "Rough terrain", "T", MUD),
    ("ice", "Ice", "I", ICE),
    ("conveyor", "Conveyor", "C", CONVEYOR),
    ("eraser", "Eraser", "E", FLOOR),
]
TOOL_KIND = {k: kind for k, _, _, kind in TOOLS}


class Controller(QObject):
    changed = pyqtSignal(str)          # frame / episode / reset / edit / params / review / mode / guide / select
    stepped = pyqtSignal(object)       # Record
    toast = pyqtSignal(str, str)       # level, text

    def __init__(self, session: Session):
        super().__init__()
        self.session = session
        self.anim = Animator()
        self.playing = False
        self.speed_i = 4
        self.pace_cap: Optional[float] = None
        self.mode = "world"
        self.value_kind = "max"
        self.fixed_scale = False
        self.log_visits = True
        self.show_numbers = True
        self.selected = -1
        self.tool = "select"
        self.edit_locked = False
        self.hl_cells: tuple = ()
        self.hl_pairs: tuple = ()
        self.hl_color = "#A38CFF"
        self.ghost: list = []
        self.feedback_size = 0.5
        self.review: Optional[int] = None       # event index while reviewing history
        self.reviewer = session.reviewer()
        self._review_state = None
        self.target_episodes: Optional[int] = None
        self.target_steps: Optional[int] = None
        self.experiment: Optional[Experiment] = None
        self.guide_i = 0
        self.feedback_count = 0
        self.recent: list = []            # (s, a, s2, explored, born_event)
        self._acc = 0.0
        self._last_tick = time.perf_counter()
        self._frame_cache = None
        self._frame_key = None
        self.version = 0                  # bumps whenever anything visible changes
        self._active_at = time.perf_counter()
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._tick)
        self.timer.start(16)
        self.anim.place(session.world, session.shown_pos)
        session.listeners.append(self._session_event)

    # ---- session swaps ----------------------------------------------------
    def set_session(self, session: Session, experiment: Optional[Experiment] = None) -> None:
        self.pause()
        self.session.listeners.clear()
        self.session = session
        session.listeners.append(self._session_event)
        self.reviewer = session.reviewer()
        self.review = None
        self.experiment = experiment
        self.guide_i = 0
        self.feedback_count = 0
        self.ghost = []
        self.recent = []
        self.selected = -1
        self.hl_cells = self.hl_pairs = ()
        self.target_episodes = self.target_steps = None
        self.anim.spawn(session.world, session.shown_pos)
        self._bump("reset")

    def _session_event(self, what: str) -> None:
        if what == "reset":
            self.recent = []
            self.ghost = []
            self.reviewer = self.session.reviewer()      # history was cleared: drop the cached replay
            self.anim.reset_wave(self.session.world)
            self.anim.spawn(self.session.world, self.session.shown_pos)
        self._bump(what)

    def _bump(self, what: str = "frame") -> None:
        self.version += 1
        self._active_at = time.perf_counter()
        if self.timer.interval() != 16:
            self.timer.setInterval(16)
        self.changed.emit(what)

    def _pace(self, now: float) -> None:
        """Tick at 60 Hz while anything moves; slow down the longer nothing happens (low idle CPU)."""
        if self.playing or self.anim.busy():
            self._active_at = now
            want = 16
        else:
            idle = now - self._active_at
            want = 33 if idle < 20 else (125 if idle < 120 else 500)
        if self.timer.interval() != want:
            self.timer.setInterval(want)

    # ---- transport ------------------------------------------------------
    @property
    def speed(self) -> float:
        """Transitions per second actually used: the chosen speed, capped while the keypad shows DOT."""
        s = SPEEDS[self.speed_i]
        cap = self.pace_cap
        if cap and cap < s <= ANIMATED_UP_TO:
            return cap
        return s

    @property
    def capped(self) -> bool:
        return self.speed != SPEEDS[self.speed_i]

    def set_pace_cap(self, cap: Optional[float]) -> None:
        """The keypad redraws ~30 keys a second, so animated play is slowed to a pace it can show smoothly.
        Speeds above ANIMATED_UP_TO (fast training) are never capped."""
        if cap != self.pace_cap:
            self.pace_cap = cap
            self._acc = min(self._acc, 1.0)
            self._bump("speed")

    def set_speed(self, i: int) -> None:
        self.speed_i = max(0, min(len(SPEEDS) - 1, i))
        self._acc = 0.0
        self._bump("speed")

    def play(self) -> None:
        self.timer.setInterval(16)
        if self.review is not None:
            self.go_live()
        if self.session.world.validate() and not self.session.planning:
            self.toast.emit("warn", "Heads up: " + self.session.world.validate()[0] +
                            " DOT will train anyway (sandbox).")
        self.playing = True
        self._last_tick = time.perf_counter()
        self._acc = 1.0 if self.speed <= ANIMATED_UP_TO else 0.0
        self._bump("play")

    def pause(self) -> None:
        self.playing = False
        self.target_episodes = self.target_steps = None
        self._bump("play")

    def toggle(self) -> None:
        self.pause() if self.playing else self.play()

    def step_once(self) -> Optional[Record]:
        if self.review is not None:
            self.review_seek(self.review + 1)
            return None
        self.playing = False
        rec = self.session.step()
        self._after_step(rec, 0.45)
        self._bump("frame")
        return rec

    def step_back(self) -> None:
        h = self.session.history
        if not h.records:
            return
        i = self.review if self.review is not None else h.last
        self.review_seek(i - 1)

    def run_episode(self) -> None:
        if self.review is not None:
            self.go_live()
        self.train(episodes=1)

    def train(self, episodes: Optional[int] = None, steps: Optional[int] = None) -> None:
        self.timer.setInterval(16)
        """Run fast (without per-step animation) until a target, then pause."""
        if self.review is not None:
            self.go_live()
        if episodes:
            self.target_episodes = self.session.episode + episodes
        if steps:
            self.target_steps = self.session.steps + steps
        self.playing = True
        self._last_tick = time.perf_counter()
        self._bump("play")

    def reset_episode(self) -> None:
        self.session.reset_episode()
        self.anim.spawn(self.session.world, self.session.world.start)
        self._bump("episode")

    def reset_learning(self) -> None:
        self.pause()
        self.session.reset_learning()
        self.reviewer = self.session.reviewer()
        self.review = None
        self.toast.emit("info", "Learning reset: DOT forgot everything. The world is unchanged.")

    def set_frozen(self, frozen: bool) -> None:
        self.session.set_params(learn=not frozen)
        self.session.evaluate_only = frozen
        self._bump("params")
        self._check_guide()

    @property
    def frozen(self) -> bool:
        return self.session.evaluate_only

    def _tick(self) -> None:
        now = time.perf_counter()
        dt = min(0.1, now - self._last_tick)
        self._last_tick = now
        self.anim.reduced = bool(theme.setting("reduced_motion"))
        self.anim.update(dt, not self.playing)
        self._pace(now)
        if not self.playing:
            return
        sess = self.session
        fast = self.target_episodes is not None or self.target_steps is not None
        speed = float("inf") if fast else self.speed
        budget = 0.009
        t0 = time.perf_counter()
        n = 0
        last = None
        if speed == float("inf"):
            while time.perf_counter() - t0 < budget:
                for _ in range(64):
                    last = sess.step()
                    n += 1
                    self._after_step(last, 0.0, light=True)
                    if self._reached():
                        break
                if self._reached():
                    break
        else:
            self._acc += dt * speed
            k = int(self._acc)
            self._acc -= k
            step_dur = 1.0 / speed
            for _ in range(k):
                last = sess.step()
                n += 1
                self._after_step(last, step_dur, light=speed > ANIMATED_UP_TO)
                if self._reached() or time.perf_counter() - t0 > budget:
                    self._acc = 0.0
                    break
        if n:
            if speed > ANIMATED_UP_TO and last is not None:
                self.anim.place(sess.world, sess.shown_pos)
            self._bump("frame")
        if self._reached():
            hit_ep = self.target_episodes
            self.target_episodes = self.target_steps = None
            self.playing = False
            self._bump("play")
            if hit_ep is not None:
                self.toast.emit("info", f"Trained to episode {sess.episode}.")

    def _reached(self) -> bool:
        s = self.session
        if self.target_episodes is not None and s.episode >= self.target_episodes and s.pos is None:
            return True
        if self.target_steps is not None and s.steps >= self.target_steps:
            return True
        return False

    def _after_step(self, rec: Record, step_dur: float, light: bool = False) -> None:
        sess = self.session
        if rec.kind == "step":
            self.recent.append((rec.s, rec.a, rec.s2, rec.explored, rec.i))
            if len(self.recent) > 16:
                self.recent = self.recent[-16:]
            if not light:
                self.anim.event(rec, sess.world, step_dur, sess.stats.visits)
        elif rec.kind == "improve" and not light:
            self.anim.reset_wave(sess.world)
        if (rec.kind == "step" and (rec.term or rec.trunc)) or rec.kind in ("sweep", "improve"):
            self._check_guide()
        if not light:
            self.stepped.emit(rec)

    # ---- editing --------------------------------------------------------
    def apply_tool(self, s: int, tool: Optional[str] = None) -> bool:
        """Use the current (or given) tool on cell s. Returns True if the world changed."""
        tool = tool or self.tool
        if tool == "select":
            self.select(s)
            return False
        if self.edit_locked:
            self.toast.emit("info", "Editing is locked: presses only inspect. Unlock it in the toolbar.")
            self.select(s)
            return False
        if self.review is not None:
            self.go_live()
        sess = self.session
        w = sess.world
        before_route = sess.stats.best[1] or sess.stats.last_success
        try:
            if tool == "start":
                rec = sess.set_start(s)
            else:
                kind = TOOL_KIND[tool]
                if w.kind(s) == kind and kind != FLOOR:
                    kind = FLOOR       # pressing the same tool again removes it
                if kind == CONVEYOR and w.kind(s) == CONVEYOR:
                    rec = sess.set_cell(s, CONVEYOR, direction=(w.cells[s].direction + 1) % 4)
                else:
                    rec = sess.set_cell(s, kind)
        except WorldError as e:
            self.toast.emit("warn", str(e))
            return False
        if rec is None:
            return False
        self.ghost = list(before_route) if before_route else self.ghost
        self.anim.edit_pop(w, s, w.kind(s))
        if sess.pos is None:
            self.anim.place(w, sess.shown_pos)
        probs = w.validate()
        if probs:
            self.toast.emit("warn", probs[0] + " The goal is unreachable until you change it back.")
        self._check_guide()
        self._bump("edit")
        return True

    def undo(self) -> None:
        if self.session.undo():
            self.anim.place(self.session.world, self.session.shown_pos)
            self._bump("edit")

    def redo(self) -> None:
        if self.session.redo():
            self._bump("edit")

    def select(self, s: int) -> None:
        self.selected = -1 if s == self.selected else s
        self._bump("select")

    def set_tool(self, tool: str) -> None:
        self.tool = tool
        self._bump("tool")

    def cycle_tool(self, d: int) -> None:
        keys = [t[0] for t in TOOLS]
        self.set_tool(keys[(keys.index(self.tool) + d) % len(keys)])

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        self._bump("mode")

    def highlight(self, cells=(), pairs=(), color="#A38CFF") -> None:
        self.hl_cells, self.hl_pairs, self.hl_color = tuple(cells), tuple(pairs), color
        self._bump("highlight")

    # ---- human feedback -------------------------------------------------
    def feedback(self, positive: bool) -> None:
        sess = self.session
        h = self.feedback_size if positive else -self.feedback_size
        rec = sess.feedback(h)
        if rec is None:
            self.toast.emit("info", "Nothing to give feedback on yet: let DOT take a step first.")
            return
        self.feedback_count += 1
        self.anim.feedback(sess.world, sess.shown_pos, positive)
        self._check_guide()
        self._bump("frame")

    # ---- history review -------------------------------------------------
    def review_seek(self, i: int) -> None:
        self.playing = False
        lo, hi = self.reviewer.available()
        if hi < lo:
            self.toast.emit("info", "No recorded history to review yet.")
            return
        i = max(lo, min(hi, i))
        st = self.reviewer.seek(i)
        if st is None:
            return
        self.review = i
        self._review_state = st
        rec = st.record
        if rec.kind == "step":
            self.anim.place(st.world, st.pos)
        self._bump("review")

    def go_live(self) -> None:
        if self.review is None:
            return
        self.review = None
        self._review_state = None
        self.anim.place(self.session.world, self.session.shown_pos)
        self._bump("review")

    def review_record(self) -> Optional[Record]:
        if self.review is not None and self._review_state is not None:
            return self._review_state.record
        return self.session.last

    def restore_here(self) -> Optional[int]:
        """Restore the live session to the start of the reviewed episode."""
        if self.review is None:
            return None
        ep = self._review_state.episode
        snaps = sorted(k for k in self.session.history.snapshots if k <= ep)
        if not snaps:
            self.toast.emit("warn", "No snapshot that early is kept any more.")
            return None
        target = snaps[-1]
        self.session.restore(target)
        self.reviewer = self.session.reviewer()
        self.review = None
        self._review_state = None
        self.anim.spawn(self.session.world, self.session.world.start)
        self.toast.emit("info", f"Restored to the start of episode {target}. Later history was discarded.")
        self._bump("reset")
        return target

    # ---- frames ------------------------------------------------------------
    def frame(self) -> Frame:
        key = (self.version, self.review)
        if self._frame_key == key and self._frame_cache is not None:
            return self._frame_cache
        sess = self.session
        planner = sess.agent.model_based
        if self.review is not None and self._review_state is not None:
            st = self._review_state
            w = st.world
            tables = st.tables
            n = w.n_states
            # a throwaway agent of the same kind reads the recorded tables, so every learner reviews the same way
            tmp = make_agent(sess.algo, n, sess.params, random.Random(0))
            if tmp.model_based or tmp.needs_world:
                tmp.bind(w)
            tmp.tables = {k: v for k, v in tables.items()}
            q = [list(tmp.q(s)) for s in range(n)]
            v = [tmp.v(s) for s in range(n)] if (planner or tmp.has_v) else None
            sa = [[1] * 4 if st.visits[s] else [0] * 4 for s in range(n)]
            f = Frame(w, q, v, st.visits, sa, [[0] * 4 for _ in range(n)], [[0.0] * 4 for _ in range(n)],
                      [[-1] * 4 for _ in range(n)], st.i, {}, st.traj, [], [], [], st.pos, st.epsilon, planner,
                      review=True)
            rec = st.record
            if rec.kind == "step":
                f.recent = [(rec.s, rec.a, rec.s2, rec.explored, 0)]
                if rec.u is not None and rec.u.kind == "td":
                    f.td[rec.s][rec.a] = rec.u.td
                    f.td_at[rec.s][rec.a] = st.i
        else:
            w = sess.world
            ag = sess.agent
            q = [list(ag.q(s)) for s in range(w.n_states)]
            v = [ag.v(s) for s in range(w.n_states)] if (planner or ag.has_v) else None
            st = sess.stats
            f = Frame(w, q, v, st.visits[:], [r[:] for r in st.sa], [r[:] for r in st.explore],
                      [r[:] for r in st.td], [r[:] for r in st.td_at], sess.events, dict(st.edges),
                      sess.traj[:] if sess.pos is not None else st.last_path[:], st.last_success[:],
                      st.best[1][:], self.ghost, sess.shown_pos, ag.epsilon, planner,
                      learning=not sess.evaluate_only)
            f.recent = [(a, b, c, d, sess.events - e) for (a, b, c, d, e) in self.recent]
        f.selected = self.selected
        f.q_name = sess.agent.q_name
        f.hl_cells, f.hl_pairs, f.hl_color = self.hl_cells, self.hl_pairs, self.hl_color
        f.value_kind = self.value_kind
        f.log_visits = self.log_visits
        f.show_numbers = self.show_numbers
        if self.fixed_scale:
            rw = f.world.rewards
            m = max(abs(rw.goal), abs(rw.lava), 1e-6)
            f.scale = (-m, m)
        else:
            f.scale = value_range(f)
        self._frame_cache, self._frame_key = f, key
        return f

    # ---- guided experiments --------------------------------------------
    def guide_steps(self) -> list:
        return self.experiment.guide if self.experiment else []

    def guide_do(self, action: dict) -> None:
        a = action.get("action")
        if a == "play":
            self.play()
        elif a == "train":
            self.train(episodes=action.get("episodes"), steps=action.get("steps"))
        self.guide_next_if_free()

    def guide_next_if_free(self) -> None:
        steps = self.guide_steps()
        if self.guide_i < len(steps) and steps[self.guide_i].wait is None and self.guide_i < len(steps) - 1:
            self.guide_i += 1
            self._bump("guide")

    def guide_skip(self, d: int = 1) -> None:
        steps = self.guide_steps()
        self.guide_i = max(0, min(len(steps) - 1, self.guide_i + d))
        self._bump("guide")

    def _check_guide(self) -> None:
        steps = self.guide_steps()
        if not steps or self.guide_i >= len(steps):
            return
        wait = steps[self.guide_i].wait
        if not wait:
            return
        sess = self.session
        ok = False
        if "episodes" in wait:
            ok = sess.episode >= wait["episodes"]
        elif "cell" in wait:
            r, c, kind = wait["cell"]
            if sess.world.inside(r, c):
                ok = sess.world.kind(sess.world.index(r, c)) == kind
        elif "optimal" in wait:
            if sess.agent.model_based:
                ok = not sess.planning
            else:
                rep = metrics.adaptation_report(sess)
                if rep and rep["recovered_episode"] is not None:
                    ok = True
                elif not sess.changes and sess.episodes and sess.episodes[-1].greedy_ok:
                    opt = sess.optimal_return()[0]
                    ok = abs(sess.episodes[-1].greedy_ret - opt) < 1e-6
        elif "feedback" in wait:
            ok = self.feedback_count >= wait["feedback"]
        elif "frozen" in wait:
            ok = self.frozen == wait["frozen"]
        if ok:
            self.guide_i = min(len(steps) - 1, self.guide_i + 1)
            self._bump("guide")
