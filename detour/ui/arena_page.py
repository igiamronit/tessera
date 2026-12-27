"""Algorithm Arena: a live race between a few learners, and a fair statistical comparison over many seeds."""

from __future__ import annotations

import time
from typing import Optional

from PyQt6.QtCore import QRectF, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import QComboBox, QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from ..core import experiments as X
from ..core.agents import Params, algo_label
from ..core.arena import Comparison, apply_change
from ..core.metrics import moving
from ..core.session import Session
from ..core.world import World
from . import art
from . import theme as T
from .charts import LineChart
from .pages import Page
from .scene import WorldGeom, paint_scene, session_frame
from .widgets import Button, Card, IconButton, SectionTitle, Segmented, Slider, hbox, label, rr

LANE_COLORS = [T.AGENT, T.AMBER, T.VIOLET, T.MINT]
CHOICES = ["qlearning", "sarsa", "expected_sarsa", "double_q", "monte_carlo", "sarsa_lambda", "q_lambda",
           "dyna_q", "prioritized_sweeping", "reinforce", "actor_critic", "linear_q", "random"]
ON_CHANGE = [("preserve", "Keep values"), ("affected", "Forget affected"), ("reset", "Forget all")]


class LaneConfig:
    def __init__(self, label: str, algo: str, params: dict, on_change: str = "preserve",
                 start: Optional[Session] = None):
        self.label, self.algo, self.params, self.on_change = label, algo, dict(params), on_change or "preserve"
        self.start = start            # a branched session to race from (Time Machine), else a fresh one


# --------------------------------------------------------------------------------------
class LaneRow(QWidget):
    """Editor for one competitor."""
    changed = pyqtSignal()
    removed = pyqtSignal(object)

    def __init__(self, cfg: LaneConfig, color: str):
        super().__init__()
        self.cfg = cfg
        self.color = color
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(10)
        self.dot = QWidget()
        self.dot.setFixedSize(10, 10)
        self.dot.setStyleSheet(f"background:{color}; border-radius:5px;")
        lay.addWidget(self.dot)
        self.name = label(cfg.label, 13, T.TEXT, 600)
        self.name.setMinimumWidth(170)
        lay.addWidget(self.name)
        self.algo = QComboBox()
        for k in CHOICES:
            self.algo.addItem(algo_label(k), k)
        i = self.algo.findData(cfg.algo)
        if i < 0:
            self.algo.addItem(algo_label(cfg.algo), cfg.algo)
            i = self.algo.count() - 1
        self.algo.setCurrentIndex(i)
        self.algo.currentIndexChanged.connect(self._algo)
        self.algo.setFixedWidth(170)
        lay.addWidget(self.algo)
        p = Params().copy(**cfg.params)
        self.alpha = self._slider("α", 0.01, 1.0, p.alpha, "alpha")
        self.eps = self._slider("ε", 0.0, 1.0, p.epsilon, "epsilon", T.AMBER)
        self.gamma = self._slider("γ", 0.5, 0.999, p.gamma, "gamma", T.VIOLET)
        for w in (self.alpha, self.eps, self.gamma):
            lay.addLayout(w)
        self.oc = Segmented([(k, t, None, "") for k, t in ON_CHANGE], cfg.on_change, small=True, height=26)
        self.oc.setToolTip("What this learner does with its values when the world changes")
        self.oc.changed.connect(self._oc)
        lay.addWidget(self.oc)
        lay.addStretch(1)
        x = IconButton("close", "Remove", 26)
        x.clicked.connect(lambda: self.removed.emit(self))
        lay.addWidget(x)

    def _slider(self, sym, lo, hi, v, key, accent=T.AGENT):
        fmt = (lambda x: f"{x:.3f}") if key == "gamma" else (lambda x: f"{x:.2f}")
        s = Slider(lo, hi, v, 0.01 if key != "gamma" else 0.001, fmt, accent=accent, width=84)
        val = label(fmt(v), 12, T.TEXT2, 500, mono=True)
        val.setFixedWidth(40)

        def ch(x):
            val.setText(fmt(x))
            self.cfg.params[key] = round(x, 4)
            if key == "epsilon":
                self.cfg.params.setdefault("epsilon_decay", 1.0)
            self._relabel()
            self.changed.emit()
        s.changed.connect(ch)
        return hbox(label(sym, 12.5, T.TEXT3, 600, mono=True), s, val, spacing=4)

    def _algo(self):
        self.cfg.algo = self.algo.currentData()
        self._relabel()
        self.changed.emit()

    def _oc(self, k):
        self.cfg.on_change = k
        self.changed.emit()

    def _relabel(self):
        if self.cfg.start is None:
            self.cfg.label = algo_label(self.cfg.algo)
            self.name.setText(self.cfg.label)


# --------------------------------------------------------------------------------------
class LaneView(QWidget):
    """One racing learner: a live board plus its numbers."""

    def __init__(self, color: str):
        super().__init__()
        self.color = color
        self.sess: Optional[Session] = None
        self.title = ""
        self.mode = "values"
        self.changed_at: Optional[int] = None
        self.setMinimumSize(220, 300)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(T.qc(self.color, 0.35), 1))
        p.setBrush(QColor(T.BG2))
        p.drawPath(rr(r, 12))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self.color))
        p.drawRoundedRect(QRectF(r.left() + 14, r.top() + 17, 8, 8), 2, 2)
        art.text(p, QRectF(r.left() + 28, r.top() + 10, r.width() - 40, 22), self.title, 13, T.TEXT, 600, mono=False,
                 align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, shadow=False)
        s = self.sess
        if s is None:
            return
        w = s.world
        board = QRectF(r.left() + 12, r.top() + 40, r.width() - 24, r.height() - 100)
        gap = 2.0 if max(w.rows, w.cols) > 6 else 3.0
        cell = min((board.width() - gap * (w.cols - 1)) / w.cols, (board.height() - gap * (w.rows - 1)) / w.rows)
        gw, gh = cell * w.cols + gap * (w.cols - 1), cell * w.rows + gap * (w.rows - 1)
        geom = WorldGeom(w, board.center().x() - gw / 2, board.center().y() - gh / 2, cell, gap)
        f = session_frame(s)
        f.show_numbers = cell > 60
        rr_, cc_ = w.rc(s.shown_pos)
        paint_scene(p, geom, f, self.mode, time.perf_counter(), (rr_, cc_, art.Pose(antenna="greedy")), None,
                    {"ghost": False})
        eps = [x for x in s.episodes if x.outcome != "interrupted"]
        last = eps[-20:]
        succ = sum(x.success for x in last) / len(last) if last else 0.0
        ret = sum(x.env_ret for x in last) / len(last) if last else 0.0
        g = eps[-1].greedy_ret if eps else float("nan")
        y = r.bottom() - 52
        cols = [("EPISODE", f"{s.episode}"), ("SUCCESS 20", f"{succ:.0%}"), ("RETURN 20", art.fmt(ret)),
                ("GREEDY", art.fmt(g) if g == g else "–")]
        cw = (r.width() - 24) / 4
        for i, (k, v) in enumerate(cols):
            x = r.left() + 12 + i * cw
            art.text(p, QRectF(x, y, cw, 14), k, 9.5, T.TEXT3, 600, mono=False,
                     align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, shadow=False)
            art.text(p, QRectF(x, y + 16, cw, 22), v, 14, T.TEXT, 600,
                     align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, shadow=False)


# --------------------------------------------------------------------------------------
class _Worker(QThread):
    progress = pyqtSignal(int, int)
    finished_ok = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, comp: Comparison):
        super().__init__()
        self.comp = comp
        self.cancel = False

    def run(self):
        try:
            self.comp.run(progress=lambda d, n: self.progress.emit(d, n), cancelled=lambda: self.cancel)
            if not self.cancel:
                self.finished_ok.emit(self.comp)
        except Exception as e:  # a worker crash must not take the UI down
            self.failed.emit(str(e))


class Progress(QWidget):
    def __init__(self):
        super().__init__()
        self.v = 0.0
        self.text = ""
        self.setFixedHeight(22)

    def set(self, v, text):
        self.v, self.text = v, text
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(0, 7, self.width() - 170, 8)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(T.BG4))
        p.drawRoundedRect(r, 4, 4)
        p.setBrush(QColor(T.VIOLET))
        p.drawRoundedRect(QRectF(r.left(), r.top(), r.width() * self.v, r.height()), 4, 4)
        art.text(p, QRectF(r.right() + 10, 0, 160, 22), self.text, 11.5, T.TEXT2, 500, mono=True,
                 align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, shadow=False)


# --------------------------------------------------------------------------------------
class ArenaPage(Page):
    def __init__(self, win):
        super().__init__("Algorithm Arena",
                         "Race learners on the same world, then compare them properly: many seeds, shared between "
                         "variants, with 95% confidence intervals.", max_width=1400)
        self.win = win
        self.world: World = win.ctl.session.world.copy()
        self.world_name = "Playground world"
        self.change: Optional[dict] = None
        self.episodes = 300
        self.steps = 0
        self.lanes: list[LaneConfig] = []
        self.rows: list[LaneRow] = []
        self.views: list[LaneView] = []
        self.race: list[Session] = []
        self.racing = False
        self.comp: Optional[Comparison] = None
        self.worker: Optional[_Worker] = None

        # ---- setup
        self.body.addWidget(SectionTitle("Competitors"))
        setup = Card(padding=16)
        top = QHBoxLayout()
        top.setSpacing(10)
        top.addWidget(label("World", 12.5, T.TEXT3, 500))
        self.world_box = QComboBox()
        self.world_box.addItem("Current Playground world", "")
        for e in X.EXPERIMENTS:
            self.world_box.addItem(f"{e.number:02d} · {e.title}", e.key)
        self.world_box.setFixedWidth(300)
        self.world_box.activated.connect(self._pick_world)
        top.addWidget(self.world_box)
        self.world_note = label("", 12, T.TEXT3)
        top.addWidget(self.world_note, 1)
        self.add_btn = Button("Add learner", "plus", "ghost", height=30)
        self.add_btn.clicked.connect(self._add_lane)
        top.addWidget(self.add_btn)
        setup.lay.addLayout(top)
        self.rows_box = QVBoxLayout()
        self.rows_box.setSpacing(4)
        setup.lay.addLayout(self.rows_box)
        self.body.addWidget(setup)

        # ---- race
        self.body.addSpacing(8)
        self.race_btn = Button("Start race", "play", "primary", height=30)
        self.race_btn.clicked.connect(self._toggle_race)
        rb = Button("Restart", "reset", "ghost", height=30)
        rb.clicked.connect(self._reset_race)
        self.race_speed = Segmented([("1", "Watch", None, "About 20 steps a second per learner"),
                                     ("2", "Fast", None, "A few hundred steps a second"),
                                     ("3", "Fastest", None, "As fast as the UI allows")], "2", small=True)
        self.race_mode = Segmented([("world", "World", None, ""), ("values", "Values", None, ""),
                                    ("policy", "Policy", None, "")], "values", small=True)
        self.race_mode.changed.connect(self._race_mode)
        self.body.addWidget(SectionTitle("Live race", None))
        self.body.addLayout(hbox(self.race_btn, rb, 12, self.race_speed, None, self.race_mode))
        self.race_note = label("Every learner gets the same world and the same random seed, and takes one step per "
                               "tick, so they have had exactly the same amount of experience at every moment.",
                               12, T.TEXT3, wrap=True)
        self.body.addWidget(self.race_note)
        self.lane_grid = QGridLayout()
        self.lane_grid.setSpacing(12)
        self.body.addLayout(self.lane_grid)

        # ---- statistics
        self.body.addSpacing(14)
        self.body.addWidget(SectionTitle("Statistics"))
        stats = Card(padding=16)
        self.runs = Segmented([("5", "5 seeds", None, ""), ("10", "10", None, ""), ("20", "20", None, ""),
                               ("30", "30", None, "")], "20", small=True)
        self.budget = Segmented([("100", "100 episodes", None, ""), ("300", "300", None, ""),
                                 ("1000", "1000", None, "")], "300", small=True)
        self.budget.changed.connect(lambda k: setattr(self, "episodes", int(k)))
        self.run_btn = Button("Run comparison", "chart", "accent", height=32)
        self.run_btn.clicked.connect(self._run_stats)
        stats.lay.addLayout(hbox(label("Runs", 12.5, T.TEXT3), self.runs, 12, label("Budget", 12.5, T.TEXT3),
                                 self.budget, None, self.run_btn))
        self.progress = Progress()
        self.progress.hide()
        stats.lay.addWidget(self.progress)
        self.metric = Segmented([("returns", "Training return", None, "With exploration, as it learned"),
                                 ("greedy", "Greedy return", None, "Exploration off, evaluated after each episode"),
                                 ("success", "Success rate", None, ""),
                                 ("lengths", "Episode length", None, ""),
                                 ("cumulative", "Cumulative reward", None, "Step budgets: total reward so far")],
                                "returns", small=True)
        self.metric.changed.connect(lambda _: self._plot())
        self.smooth = Segmented([("1", "Raw", None, ""), ("10", "Smooth 10", None, ""), ("25", "25", None, "")], "10",
                                small=True)
        self.smooth.changed.connect(lambda _: self._plot())
        stats.lay.addLayout(hbox(self.metric, None, self.smooth))
        self.chart = LineChart("Mean over seeds, shaded 95% confidence interval", height=280)
        self.chart.empty_text = "Run a comparison to see learning curves"
        stats.lay.addWidget(self.chart)
        self.table = QGridLayout()
        self.table.setHorizontalSpacing(18)
        self.table.setVerticalSpacing(6)
        stats.lay.addLayout(self.table)
        self.verdict = label("", 13, T.TEXT, 500, wrap=True)
        stats.lay.addWidget(self.verdict)
        stats.lay.addWidget(label(
            "Fair by construction: the same world copy for everyone; run k of every learner uses seed k (common "
            "random numbers); identical budgets; training returns (with exploration) are kept apart from greedy "
            "evaluation. Intervals are Student-t 95% intervals over runs. Overlapping intervals mean the data "
            "don't separate the learners, not that they are equal.", 11.5, T.TEXT3, wrap=True))
        self.body.addWidget(stats)
        self.finish()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self._default_lanes()

    # ---- configuration ----------------------------------------------------------
    def activated(self):
        if self.world_box.currentData() == "" and not self.racing and not any(c.start for c in self.lanes):
            self.world = self.win.ctl.session.world.copy()
            self._reset_race()

    def _default_lanes(self):
        base = vars(self.win.ctl.session.params).copy()
        self._set_lanes([LaneConfig("Q-learning", "qlearning", base), LaneConfig("SARSA", "sarsa", base)])

    def _set_lanes(self, lanes):
        self.lanes = lanes[:4]
        for r in self.rows:
            r.deleteLater()
        self.rows = []
        for i, cfg in enumerate(self.lanes):
            row = LaneRow(cfg, LANE_COLORS[i])
            row.changed.connect(self._reset_race)
            row.removed.connect(self._remove_lane)
            self.rows_box.addWidget(row)
            self.rows.append(row)
        for v in self.views:
            v.deleteLater()
        self.views = []
        for i, cfg in enumerate(self.lanes):
            v = LaneView(LANE_COLORS[i])
            v.mode = self.race_mode.current
            self.views.append(v)
            self.lane_grid.addWidget(v, 0, i)
        for i in range(4):
            self.lane_grid.setColumnStretch(i, 1 if i < len(self.lanes) else 0)
        self.add_btn.setEnabled(len(self.lanes) < 4)
        self._describe_world()
        self._reset_race()

    def _add_lane(self):
        if len(self.lanes) >= 4:
            return
        base = dict(self.lanes[-1].params) if self.lanes else {}
        algo = next((a for a in CHOICES if a not in [c.algo for c in self.lanes]), "qlearning")
        self._set_lanes(self.lanes + [LaneConfig(algo_label(algo), algo, base)])

    def _remove_lane(self, row):
        if len(self.lanes) <= 1:
            return
        self._set_lanes([c for c in self.lanes if c is not row.cfg])

    def _pick_world(self):
        key = self.world_box.currentData()
        if key:
            self.load_experiment(X.get(key), keep_box=True)
        else:
            self.world = self.win.ctl.session.world.copy()
            self.world_name = "Playground world"
            self.change = None
            self.steps = 0
            self._default_lanes()

    def load_experiment(self, exp: X.Experiment, keep_box: bool = False):
        if not keep_box:
            i = self.world_box.findData(exp.key)
            if i >= 0:
                self.world_box.setCurrentIndex(i)
        self.world = exp.make_world()
        self.world_name = exp.title
        self.change = exp.change
        self.steps = exp.compare_steps
        self.episodes = exp.compare_episodes
        if exp.compare:
            lanes = [LaneConfig(v.label, v.algo, {**exp.params, **v.params}, v.on_change or exp.on_change)
                     for v in exp.compare]
        else:
            lanes = [LaneConfig("Q-learning", "qlearning", exp.params), LaneConfig("SARSA", "sarsa", exp.params)]
        for c in lanes:
            c.label = c.label
        self._set_lanes(lanes)
        for row, c in zip(self.rows, lanes):
            row.name.setText(c.label)

    def branch_from(self, sess: Session, ep: int):
        """Time Machine: race the original history against a branch with different settings."""
        self.world_box.setCurrentIndex(0)
        orig = sess.branch(ep, name="Original")
        self.world = orig.world.copy()
        self.world_name = f"{sess.name}, from episode {ep}"
        self.change = None
        self.steps = 0
        base = vars(sess.params).copy()
        alt = dict(base)
        alt["epsilon"] = min(1.0, max(0.3, sess.agent.epsilon * 3))
        a = LaneConfig("Original", sess.algo, base, sess.on_change, start=orig)
        b = LaneConfig("Branch", sess.algo, alt, sess.on_change, start=sess.branch(ep, name="Branch", **alt))
        a.source, b.source = (sess, ep), (sess, ep)
        self._set_lanes([a, b])
        self.race_note.setText(f"Both lanes start from the exact state at the start of episode {ep}: the same "
                               "values, statistics and random-number state. The original continues unchanged; change "
                               "the Branch's settings above and the race restarts from that moment.")
        self.win.toast.show_message("info", f"Branched at episode {ep}. Change the Branch's settings, then Start race.")

    def _describe_world(self):
        w = self.world
        budget = f"{self.steps} steps" if self.steps else f"{self.episodes} episodes"
        ch = ""
        if self.change:
            at = self.change.get("steps") or self.change.get("episodes")
            unit = "steps" if "steps" in self.change else "episodes"
            ch = f" · after {at} {unit} the world changes: {self.change.get('what')}"
        self.world_note.setText(f"{self.world_name} · {w.rows}×{w.cols} · budget {budget}{ch}")
        if self.steps:
            self.budget.setEnabled(False)
            self.metric.set_current("cumulative", animate=False)
        else:
            self.budget.setEnabled(True)
            if str(self.episodes) in ("100", "300", "1000"):
                self.budget.set_current(str(self.episodes), animate=False)

    # ---- race -------------------------------------------------------------------
    def _make_lane_session(self, cfg: LaneConfig) -> Session:
        if cfg.start is not None:
            src = getattr(cfg, "source", None)
            if src is not None:
                sess, ep = src
                changes = {k: v for k, v in cfg.params.items() if getattr(sess.params, k, None) != v}
                s = sess.branch(ep, name=cfg.label, **changes)
                if cfg.algo != sess.algo:
                    s.set_algorithm(cfg.algo)
                s.on_change = cfg.on_change
                return s
            return cfg.start
        s = Session(self.world.copy(), cfg.algo, Params().copy(**cfg.params), seed=0, name=cfg.label,
                    history_limit=2000)
        s.on_change = cfg.on_change
        return s

    def _reset_race(self, *_):
        self.racing = False
        self.timer.stop()
        self.race_btn.setText("Start race")
        self.race_btn.set_icon("play")
        self.race = [self._make_lane_session(c) for c in self.lanes]
        self._changed = False
        for v, s, c in zip(self.views, self.race, self.lanes):
            v.sess = s
            v.title = c.label
            v.update()

    def _race_mode(self, m):
        for v in self.views:
            v.mode = m
            v.update()

    def _toggle_race(self):
        self.racing = not self.racing
        self.race_btn.setText("Pause race" if self.racing else "Resume race")
        self.race_btn.set_icon("pause" if self.racing else "play")
        if self.racing:
            self._last = time.perf_counter()
            self._acc = 0.0
            self.timer.start(16)
        else:
            self.timer.stop()

    def _tick(self):
        now = time.perf_counter()
        dt, self._last = now - self._last, now
        spd = self.race_speed.current
        if spd == "1":
            self._acc += dt * 20
            n = int(self._acc)
            self._acc -= n
        elif spd == "2":
            n = max(1, int(dt * 400))
        else:
            n = 10_000
        t0 = time.perf_counter()
        done_all = True
        for _ in range(n):
            for s in self.race:
                if not self._lane_done(s):
                    s.step()
                    done_all = False
            self._maybe_change()
            if time.perf_counter() - t0 > 0.010:
                break
        for v in self.views:
            v.update()
        if done_all:
            self.racing = False
            self.timer.stop()
            self.race_btn.setText("Finished")
            self.race_btn.set_icon("check")

    def _lane_done(self, s: Session) -> bool:
        if self.steps:
            return s.steps >= self.steps
        return s.episode >= self.episodes and s.pos is None

    def _maybe_change(self):
        if not self.change or self._changed:
            return
        ref = self.race[0]
        if "episodes" in self.change:
            hit = all(s.episode >= self.change["episodes"] and s.pos is None for s in self.race)
        else:
            hit = all(s.steps >= self.change["steps"] for s in self.race)
        if hit:
            for s in self.race:
                try:
                    apply_change(s, self.change)
                except Exception:
                    pass
            self._changed = True
            self.win.toast.show_message("info", f"The world changed in every lane: {self.change.get('what')}.")

    # ---- statistics ---------------------------------------------------------------
    def _run_stats(self):
        if self.worker is not None and self.worker.isRunning():
            self.worker.cancel = True
            self.run_btn.setText("Cancelling…")
            return
        variants = [(c.label, c.algo, dict(c.params), c.on_change) for c in self.lanes]
        runs = int(self.runs.current)
        self.comp = Comparison(self.world.copy(), variants, runs=runs, episodes=self.episodes, steps=self.steps,
                               base_seed=0, change=self.change)
        self.worker = _Worker(self.comp)
        self.worker.progress.connect(self._on_progress)
        self.worker.finished_ok.connect(self._on_done)
        self.worker.failed.connect(lambda m: self.win.toast.show_message("error", f"Comparison failed: {m}"))
        self.worker.finished.connect(self._on_thread_end)
        self.progress.show()
        self.progress.set(0, f"0/{runs * len(variants)} runs")
        self.run_btn.setText("Cancel")
        self._t0 = time.perf_counter()
        self.worker.start()

    def _on_progress(self, d, n):
        self.progress.set(d / max(1, n), f"{d}/{n} runs · {time.perf_counter() - self._t0:.1f}s")

    def _on_thread_end(self):
        self.run_btn.setText("Run comparison")
        if self.worker is not None and self.worker.cancel:
            self.progress.set(0, "cancelled")

    def _on_done(self, comp):
        self.progress.set(1.0, f"{len(comp.results)} runs · {time.perf_counter() - self._t0:.1f}s")
        self._plot()
        self._summarise()
        QTimer.singleShot(50, lambda: self.scroll.ensureWidgetVisible(self.verdict))

    def _plot(self):
        comp = self.comp
        if comp is None or not comp.results:
            return
        metric = self.metric.current
        if metric == "cumulative" and not comp.steps:
            metric = "returns"
        if metric != "cumulative" and comp.steps:
            pass
        sm = int(self.smooth.current) if metric != "cumulative" else 1
        series = []
        for v, var in enumerate(comp.variants):
            m, ci = comp.curve(v, metric, sm)
            series.append({"name": var[0], "ys": m, "ci": ci, "color": LANE_COLORS[v % 4]})
        markers = []
        if comp.change:
            if comp.steps and "steps" in comp.change:
                markers = [(comp.change["steps"] // 25, comp.change.get("what", "change"))]
            elif "episodes" in comp.change:
                markers = [(comp.change["episodes"], comp.change.get("what", "change"))]
        self.chart.xlabel = f"× {25} steps" if metric == "cumulative" else "episode"
        ylim = (0, 1) if metric == "success" else None
        self.chart.set_series(series, markers, ylim)

    def _summarise(self):
        comp = self.comp
        while self.table.count():
            it = self.table.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        last = 50
        heads = ["", f"Training return (last {last})", "Greedy return", "Success", "Area under curve"]
        if comp.change:
            heads.append("Recovery (episodes)")
        if comp.steps:
            heads.append("Total reward")
        for j, h in enumerate(heads):
            self.table.addWidget(label(h, 11, T.TEXT3, 600), 0, j)
        sums = []
        for v, var in enumerate(comp.variants):
            s = comp.summary(v, last)
            sums.append(s)
            col = LANE_COLORS[v % 4]
            self.table.addWidget(label(var[0], 12.5, col, 600), v + 1, 0)

            def f(k, pct=False):
                m, h = s[k]
                h = 0 if h != h else h
                return f"{m:.0%} ± {h:.0%}" if pct else f"{m:+.3f} ± {h:.3f}"
            vals = [f("train_return"), f("greedy_return"), f("success", True), f("auc")]
            if comp.change:
                m, h = s["recovery"]
                vals.append(f"{m:.1f} ± {0 if h != h else h:.1f}  ({s['recovered']}/{s['runs']})"
                            if s["recovered"] else f"not within budget (0/{s['runs']})")
            if comp.steps:
                m, h = s["cumulative"]
                vals.append(f"{m:.1f} ± {0 if h != h else h:.1f}")
            for j, t in enumerate(vals):
                self.table.addWidget(label(t, 12.5, T.TEXT, 500, mono=True), v + 1, j + 1)
        self.verdict.setText(self._verdict(comp, sums))

    @staticmethod
    def _verdict(comp, sums) -> str:
        key, name = ("cumulative", "total reward") if comp.steps else ("auc", "average return over training")
        ranked = sorted(range(len(sums)), key=lambda i: -sums[i][key][0])
        if len(ranked) < 2:
            return ""
        a, b = ranked[0], ranked[1]
        (ma, ha), (mb, hb) = sums[a][key], sums[b][key]
        ha, hb = (0 if ha != ha else ha), (0 if hb != hb else hb)
        la, lb = comp.variants[a][0], comp.variants[b][0]
        if ma - ha > mb + hb:
            return (f"{la} has the highest {name} ({ma:+.3f}), and its 95% interval does not overlap "
                    f"{lb}'s ({mb:+.3f}): a clear difference with {sums[a]['runs']} seeds.")
        return (f"{la} has the highest {name} ({ma:+.3f} vs {lb} {mb:+.3f}), but the intervals overlap: "
                f"with {sums[a]['runs']} seeds the data don't clearly separate them.")

    def snapshot_setup(self, parts):
        for p in parts:
            if p.startswith("exp="):
                self.load_experiment(X.get(p[4:]))
            elif p == "race":
                self._toggle_race()
            elif p == "stats":
                self.runs.set_current("10", animate=False)
                self._run_stats()
            elif p == "bottom":
                QTimer.singleShot(200, lambda: self.scroll.verticalScrollBar().setValue(
                    self.scroll.verticalScrollBar().maximum()))
