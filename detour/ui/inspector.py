"""The contextual inspector on the right."""

from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import (QComboBox, QDoubleSpinBox, QFrame, QGridLayout, QHBoxLayout, QScrollArea,
                             QSizePolicy, QStackedWidget, QVBoxLayout, QWidget)

from ..core import metrics
from ..core.agents import ALGORITHMS, Params
from ..core.world import (ACTION_ARROWS, ACTION_NAMES, BONUS, CONVEYOR, FLOOR, GOAL, ICE, KIND_BLURBS, KIND_LABELS,
                          LAVA, MUD, PENALTY, WALL, WorldError)
from . import art, icons
from . import theme as T
from .bellman import BellmanView
from .charts import LineChart
from .controller import Controller
from .widgets import (Button, Card, Chip, Divider, SectionTitle, Segmented, Slider, Stat, Toggle, hbox, label, vbox)

ALGO_INFO = {
    "random": ("Baseline", "Picks a legal action uniformly at random and learns nothing. Use it to see what "
               "'no learning' looks like.", "π(a|s) = 1/|A(s)|"),
    "qlearning": ("Model-free · off-policy TD", "Learns the value of acting greedily, whatever it actually does "
                  "while exploring. Bootstraps from the best next action.",
                  "Q(s,a) ← Q(s,a) + α[r + γ maxₐ′ Q(s′,a′) − Q(s,a)]"),
    "sarsa": ("Model-free · on-policy TD", "Learns the value of the ε-greedy policy it actually follows, "
              "exploration included. Bootstraps from the next action it really takes.",
              "Q(s,a) ← Q(s,a) + α[r + γ Q(s′,a′) − Q(s,a)]"),
    "expected_sarsa": ("Model-free · on-policy TD", "Like SARSA, but averages over its own next-action "
                       "probabilities instead of sampling one: lower variance.",
                       "Q(s,a) ← Q(s,a) + α[r + γ Σ π(a′|s′)Q(s′,a′) − Q(s,a)]"),
    "monte_carlo": ("Model-free · Monte Carlo", "Waits until the episode ends, then moves each first-visited "
                    "(s,a) towards the actual return that followed. No bootstrapping.",
                    "Q(s,a) ← Q(s,a) + α[Gₜ − Q(s,a)]"),
    "double_q": ("Model-free · off-policy TD", "Two tables: one picks the best next action, the other values "
                 "it. Removes Q-learning's maximisation bias.", "Q₁ ← Q₁ + α[r + γQ₂(s′, argmax Q₁(s′,·)) − Q₁]"),
    "sarsa_lambda": ("Model-free · eligibility traces", "SARSA with a decaying memory of recent state-actions: "
                     "each TD error updates the whole recent trail at once.", "Q ← Q + αδe,  e ← γλe"),
    "q_lambda": ("Model-free · eligibility traces", "Watkins's Q(λ): Q-learning with traces that are cut "
                 "whenever an exploratory action is taken.", "Q ← Q + αδe,  e ← γλe (cut on exploration)"),
    "dyna_q": ("Model learned from experience", "Q-learning plus planning: replays transitions from a model it "
               "builds itself. κ > 0 gives Dyna-Q+, which re-tests old transitions.",
               "real step + n × Q-update on (s,a) ~ model"),
    "value_iteration": ("Model-based planning", "Uses the true transition model. Sweeps every state with the "
                        "Bellman optimality backup until values stop changing.",
                        "V(s) ← maxₐ Σ p(s′,r|s,a)[r + γV(s′)]"),
    "policy_iteration": ("Model-based planning", "Uses the true model. Alternates full policy evaluation with "
                         "greedy improvement until the policy is stable.",
                         "evaluate Vπ, then π(s) ← argmaxₐ Σ p[r + γVπ(s′)]"),
    "prioritized_sweeping": ("Model learned from experience", "Like Dyna-Q, but plans in order of surprise: "
                             "the pair whose value is most wrong is backed up first, then its predecessors.",
                             "pop max |target − Q|, back up, push predecessors"),
    "reinforce": ("Policy gradient · Monte Carlo", "Learns action preferences h(s,a) directly, not values. "
                  "After each episode it makes actions that did better than the baseline V(s) more likely.",
                  "h(s,·) += α γᵗ (Gₜ − V(sₜ)) ∇log π(aₜ|sₜ)"),
    "actor_critic": ("Policy gradient · TD", "An actor (preferences h) and a critic (values V). The critic's TD "
                     "error tells the actor after every step whether its action went better than expected.",
                     "δ = r + γV(s′) − V(s);  V += αδ;  h += αδ∇log π"),
    "linear_q": ("Function approximation", "Q-learning where Q(s,a) is a weighted sum of features (row, column, "
                 "bias) instead of a table. It generalises: one update moves a whole row and column.",
                 "w ← w + α[r + γ maxₐ′ Q(s′,a′) − Q(s,a)] φ(s)"),
}
ORDER = ["qlearning", "sarsa", "expected_sarsa", "monte_carlo", "double_q", "sarsa_lambda", "q_lambda", "dyna_q",
         "prioritized_sweeping", "reinforce", "actor_critic", "linear_q", "value_iteration", "policy_iteration",
         "random"]
NO_EPSILON = ("reinforce", "actor_critic")

PARAM_SPECS = [
    # key, label, lo, hi, step, log, tip, algos (None = all learners)
    ("alpha", "Learning rate α", 0.01, 1.0, 0.01, True, "How far each update moves the estimate towards its target.", None),
    ("gamma", "Discount γ", 0.0, 1.0, 0.01, False, "How much future reward counts: 0 = only now, 1 = all future equally.", "all"),
    ("epsilon", "Exploration ε now", 0.0, 1.0, 0.01, False, "Probability of taking the random (exploratory) branch.", None),
    ("epsilon_min", "Minimum ε", 0.0, 1.0, 0.01, False, "ε never decays below this.", None),
    ("epsilon_decay", "ε decay per episode", 0.9, 1.0, 0.001, False, "ε is multiplied by this after every episode.", None),
    ("q_init", "Initial Q", -1.0, 2.0, 0.05, False, "Starting value of every untried action. Above the best "
     "possible return is 'optimistic' and drives exploration.", None),
    ("lam", "Trace decay λ", 0.0, 1.0, 0.01, False, "How long the eligibility trace remembers.", ("sarsa_lambda", "q_lambda")),
    ("planning_steps", "Planning steps n", 0, 50, 1, False, "Imagined updates per real step.",
     ("dyna_q", "prioritized_sweeping")),
    ("kappa", "Exploration bonus κ", 0.0, 0.01, 0.0005, False, "Dyna-Q+ bonus κ√τ for transitions untried for τ steps.", ("dyna_q",)),
    ("theta", "Tolerance θ", 1e-8, 1e-2, 0, True, "Stop sweeping when no value changes by more than θ.", ("value_iteration", "policy_iteration")),
]


def scroll(inner: QWidget) -> QScrollArea:
    sa = QScrollArea()
    sa.setWidgetResizable(True)
    sa.setWidget(inner)
    sa.setFrameShape(QFrame.Shape.NoFrame)
    sa.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    return sa


class ParamRow(QWidget):
    def __init__(self, key, text, lo, hi, step, log, tip, value, on_change, fmt=None):
        super().__init__()
        self.key = key
        self.fmt = fmt or (lambda v: f"{v:.3g}" if abs(v) < 1e-3 and v else f"{v:.3f}".rstrip("0").rstrip(".")
                           if isinstance(v, float) else str(v))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        self.name = label(text, 12, T.TEXT2, 500)
        self.name.setToolTip(tip)
        self.val = label("", 12, T.TEXT, 500, mono=True)
        lay.addLayout(hbox(self.name, None, self.val))
        self.slider = Slider(lo, hi, value, step, log=log)
        self.slider.setToolTip(tip)
        lay.addWidget(self.slider)
        self.slider.changed.connect(lambda v: (self._show(v), on_change(key, v)))
        self._show(value)

    def _show(self, v):
        self.val.setText(self.fmt(v))

    def set(self, v):
        self.slider.set_value(v)
        self._show(v)


class Inspector(QWidget):
    def __init__(self, ctl: Controller, parent=None):
        super().__init__(parent)
        self.ctl = ctl
        self.setFixedWidth(340)
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 10)
        root.setSpacing(10)
        self.tabs = Segmented([("live", "Live", None, "Training telemetry and the latest update"),
                               ("state", "State", None, "The selected cell"),
                               ("agent", "Agent", None, "Algorithm, hyperparameters and world rules"),
                               ("adapt", "Adapt", None, "Guide and adaptation report")], "live", height=30)
        self.tabs.changed.connect(self.show_tab)
        root.addWidget(self.tabs)
        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)
        self.pages = {}
        for key, builder in (("live", self._build_live), ("state", self._build_state),
                             ("agent", self._build_agent), ("adapt", self._build_adapt)):
            w = QWidget()
            builder(w)
            self.pages[key] = w
            self.stack.addWidget(scroll(w))
        ctl.changed.connect(self._on_change)
        ctl.stepped.connect(self._on_step)
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.timeout.connect(self.refresh)
        self._last_bellman = None
        self.refresh()

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(T.BG1))
        p.setPen(QPen(QColor(T.LINE), 1))
        p.drawLine(0, 0, 0, self.height())

    def show_tab(self, key: str) -> None:
        self.tabs.set_current(key)
        self.stack.setCurrentIndex(list(self.pages).index(key))
        self.refresh()

    # ---- live ----------------------------------------------------------------
    def _build_live(self, w):
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 4, 8)
        lay.setSpacing(10)
        self.mode_chip = Chip("Training", T.AGENT, dot=True)
        lay.addWidget(SectionTitle("Telemetry", self.mode_chip))
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(8)
        self.st_ep = Stat("Episode", tip="Episodes finished so far")
        self.st_step = Stat("Step", tip="Transitions in this episode / time limit")
        self.st_ret = Stat("Episode return", tip="Sum of rewards in the current episode (environment + human)")
        self.st_succ = Stat("Success (last 20)", tip="Share of the last 20 episodes that reached a goal")
        self.st_eps = Stat("Exploration ε", tip="Probability of the random branch of ε-greedy")
        self.st_alpha = Stat("Learning rate α")
        self.st_len = Stat("Last path length", tip="Steps in the last finished episode")
        self.st_td = Stat("Last TD error δ", tip="Target minus old estimate in the latest update")
        stats = [self.st_ep, self.st_step, self.st_ret, self.st_succ, self.st_eps, self.st_alpha, self.st_len, self.st_td]
        for i, s in enumerate(stats):
            grid.addWidget(s, i // 2, i % 2)
        lay.addLayout(grid)
        self.action_line = label("", 12, T.TEXT2, wrap=True)
        lay.addWidget(self.action_line)
        lay.addWidget(Divider())
        self.level = Segmented([("beginner", "Beginner"), ("standard", "Standard"), ("detailed", "Detailed")],
                               "standard", height=26, small=True)
        self.level.changed.connect(self._set_level)
        lay.addWidget(SectionTitle("The update", self.level))
        self.bellman = BellmanView()
        self.bellman.term_clicked.connect(self._term_clicked)
        lay.addWidget(self.bellman)
        lay.addWidget(Divider())
        lay.addWidget(SectionTitle("Learning curve"))
        self.chart = LineChart("Return per episode (moving average of 10)", height=150)
        lay.addWidget(self.chart)
        self.split = label("", 11.5, T.TEXT3, wrap=True)
        lay.addWidget(self.split)
        lay.addStretch(1)

    def _set_level(self, lv):
        self.bellman.level = lv
        self._update_bellman(force=True)

    def _term_clicked(self, key: str):
        rec = self.ctl.review_record()
        if not key or rec is None or rec.kind != "step":
            self.ctl.highlight()
            return
        u = rec.u
        if key in ("q", "td", "new", "alpha"):
            self.ctl.highlight(cells=(rec.s,), pairs=((rec.s, rec.a),), color=T.VIOLET)
        elif key == "r":
            self.ctl.highlight(cells=(rec.s2,), color=T.pos_color() if rec.r >= 0 else T.neg_color())
        elif key in ("boot", "target", "gamma"):
            pairs = ()
            if u is not None and u.boot_kind != "none":
                q2 = self.ctl.frame().q[rec.s2]
                legal = self.ctl.session.world.legal_actions(rec.s2)
                if u.boot_kind == "sample" and u.a2 >= 0:
                    pairs = ((rec.s2, u.a2),)
                elif legal:
                    best = max(q2[b] for b in legal)
                    pairs = tuple((rec.s2, b) for b in legal if (u.boot_kind == "expect" or q2[b] >= best - 1e-12))
            self.ctl.highlight(cells=(rec.s2,), pairs=pairs, color=T.AGENT)

    def _update_bellman(self, force=False, animate=False):
        rec = self.ctl.review_record()
        if rec is self._last_bellman and not force:
            return
        self._last_bellman = rec
        sess = self.ctl.session
        q_before = None
        if rec is not None and rec.kind == "step":
            if self.ctl.review is not None:
                tables = self.ctl.reviewer.q_before(rec.i)
                if tables:
                    q_before = tables.get("Q") or None
                    if "A" in tables:
                        q_before = [[0.5 * (a + b) for a, b in zip(x, y)] for x, y in zip(tables["A"], tables["B"])]
            else:
                q_before = [list(sess.agent.q(s)) for s in range(sess.world.n_states)]
                for (table, s, a, old, new) in reversed(rec.changes):
                    if table in ("Q", "A", "B"):
                        q_before[s][a] = old if table == "Q" else q_before[s][a] - 0.5 * (new - old)
        self.bellman.show_record(rec, sess, q_before, animate)

    def _on_step(self, rec):
        if self.ctl.speed <= 4 or not self.ctl.playing:
            self._update_bellman(force=True, animate=True)

    # ---- state ----------------------------------------------------------------
    def _build_state(self, w):
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 4, 8)
        lay.setSpacing(10)
        self.state_title = label("No cell selected", 15, T.TEXT, 600)
        self.state_sub = label("Click a key with the Select tool (V), or right-click any cell.", 12, T.TEXT3, wrap=True)
        lay.addWidget(self.state_title)
        lay.addWidget(self.state_sub)
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(8)
        self.ss_reward = Stat("Reward on entry", tip="Immediate reward for stepping into this cell (given by the world)")
        self.ss_visits = Stat("Visits")
        self.ss_vmax = Stat("max Q(s,·)", tip="Value of the best action: the estimate Q-learning bootstraps from")
        self.ss_vpi = Stat("Vπ(s)", tip="Expected value under DOT's current ε-greedy policy")
        for i, s in enumerate((self.ss_reward, self.ss_visits, self.ss_vmax, self.ss_vpi)):
            grid.addWidget(s, i // 2, i % 2)
        lay.addLayout(grid)
        lay.addWidget(SectionTitle("Action values"))
        self.qtable = QWidget()
        self.qgrid = QGridLayout(self.qtable)
        self.qgrid.setContentsMargins(0, 0, 0, 0)
        self.qgrid.setHorizontalSpacing(10)
        self.qgrid.setVerticalSpacing(5)
        heads = ["", "Q(s,a)", "tried", "random", "last δ"]
        for c, h in enumerate(heads):
            self.qgrid.addWidget(label(h, 10.5, T.TEXT3, 600), 0, c)
        self.qcells = []
        for a in range(4):
            row = [label(f"{ACTION_ARROWS[a]} {ACTION_NAMES[a]}", 12, T.TEXT2)]
            row += [label("", 12, T.TEXT, 500, mono=True) for _ in range(4)]
            for c, lab in enumerate(row):
                self.qgrid.addWidget(lab, a + 1, c)
            self.qcells.append(row)
        lay.addWidget(self.qtable)
        self.greedy_line = label("", 12, T.TEXT2, wrap=True)
        lay.addWidget(self.greedy_line)
        lay.addWidget(SectionTitle("True transitions (the world's model)"))
        self.trans = label("", 11.5, T.TEXT2, mono=True, wrap=True)
        self.trans.setToolTip("What the world actually does. Model-free agents never see this; planners do.")
        lay.addWidget(self.trans)
        lay.addWidget(SectionTitle("Edit this cell"))
        self.kind_buttons = {}
        row1, row2 = QHBoxLayout(), QHBoxLayout()
        for i, (kind, icon) in enumerate(((FLOOR, "grid"), (WALL, "wall"), (GOAL, "goal"), (LAVA, "lava"),
                                          (BONUS, "reward"), (PENALTY, "hazard"), (MUD, "terrain"), (ICE, "ice"),
                                          (CONVEYOR, "conveyor"))):
            b = Button("", icon, "secondary", tip=f"{KIND_LABELS[kind]}: {KIND_BLURBS[kind]}", height=30)
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, k=kind: self._set_kind(k))
            (row1 if i < 5 else row2).addWidget(b)
            self.kind_buttons[kind] = b
        row1.addStretch(1)
        row2.addStretch(1)
        lay.addLayout(row1)
        lay.addLayout(row2)
        self.val_spin = QDoubleSpinBox()
        self.val_spin.setRange(-100, 100)
        self.val_spin.setDecimals(2)
        self.val_spin.setSingleStep(0.1)
        self.val_spin.setFixedWidth(90)
        self.val_spin.setToolTip("Override this cell's reward (blank = the world default)")
        self.val_apply = Button("Set value", None, "secondary", height=28)
        self.val_apply.clicked.connect(self._set_value)
        self.val_clear = Button("Default", None, "ghost", height=28)
        self.val_clear.clicked.connect(lambda: self._set_value(clear=True))
        lay.addLayout(hbox(label("Reward", 12, T.TEXT2), self.val_spin, self.val_apply, self.val_clear, None))
        self.start_btn = Button("Make this the start", "start", "secondary", height=30)
        self.start_btn.clicked.connect(lambda: self.ctl.apply_tool(self.ctl.selected, "start"))
        lay.addWidget(self.start_btn)
        lay.addStretch(1)

    def _set_kind(self, kind):
        s = self.ctl.selected
        if s < 0:
            return
        sess = self.ctl.session
        try:
            sess.set_cell(s, kind)
        except WorldError as e:
            self.ctl.toast.emit("warn", str(e))
        self.ctl.anim.edit_pop(sess.world, s, kind)
        self.ctl._bump("edit")

    def _set_value(self, clear=False):
        s = self.ctl.selected
        if s < 0:
            return
        sess = self.ctl.session
        cell = sess.world.cells[s]
        try:
            sess.set_cell(s, cell.kind, value=None if clear else float(self.val_spin.value()))
        except WorldError as e:
            self.ctl.toast.emit("warn", str(e))
        self.ctl._bump("edit")

    # ---- agent ----------------------------------------------------------------
    def _build_agent(self, w):
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 4, 8)
        lay.setSpacing(10)
        lay.addWidget(SectionTitle("Algorithm"))
        self.algo_box = QComboBox()
        for k in ORDER:
            self.algo_box.addItem(ALGORITHMS[k].label if k in ALGORITHMS else k, k)
        self.algo_box.activated.connect(self._algo_changed)
        lay.addWidget(self.algo_box)
        self.algo_family = Chip("", T.VIOLET)
        lay.addWidget(self.algo_family)
        self.algo_text = label("", 12.5, T.TEXT2, wrap=True)
        lay.addWidget(self.algo_text)
        self.algo_eq = label("", 12.5, T.VIOLET, 500, mono=True, wrap=True)
        lay.addWidget(self.algo_eq)
        lay.addWidget(SectionTitle("Hyperparameters", self._small_btn("Defaults", self._defaults)))
        self.param_rows = {}
        self.param_box = QVBoxLayout()
        self.param_box.setSpacing(10)
        p = self.ctl.session.params
        for key, text, lo, hi, step, log, tip, algos in PARAM_SPECS:
            fmt = (lambda v: f"{v:.0e}") if key == "theta" else ((lambda v: f"{int(v)}") if key == "planning_steps" else None)
            row = ParamRow(key, text, lo, hi, step, log, tip, getattr(p, key), self._param_changed, fmt)
            row.algos = algos
            self.param_rows[key] = row
            self.param_box.addWidget(row)
        lay.addLayout(self.param_box)
        self.timeout_seg = Segmented([("bootstrap", "Bootstrap", None, "Time limit is not terminal: bootstrap from s′ (correct)"),
                                      ("terminal", "Terminal", None, "Treat the time limit as terminal (a common bug, for comparison)")],
                                     p.timeout, height=26, small=True)
        self.timeout_seg.changed.connect(lambda v: self._param_changed("timeout", v))
        lay.addLayout(hbox(label("At the time limit", 12, T.TEXT2), None, self.timeout_seg))
        lay.addWidget(SectionTitle("When the world changes"))
        self.change_seg = Segmented([("preserve", "Keep values", None, "Keep everything learned (default)"),
                                     ("affected", "Reset nearby", None, "Reset the estimates for moves into or out of the edited cells"),
                                     ("reset", "Reset all", None, "Forget all action values")], "preserve",
                                    height=26, small=True)
        self.change_seg.changed.connect(self._change_policy)
        lay.addWidget(self.change_seg)
        lay.addWidget(SectionTitle("Human feedback"))
        self.credit_seg = Segmented([("last", "Last move", None, "Feedback applies to the most recent transition"),
                                     ("window", "Last 3", None, "Feedback applies equally to the last three transitions"),
                                     ("trace", "Decaying", None, "Feedback applies to recent transitions with weights 1, 0.6, 0.36, …")],
                                    "last", height=26, small=True)
        self.credit_seg.changed.connect(self._credit)
        lay.addWidget(self.credit_seg)
        self.fb_row = ParamRow("feedback", "Feedback size h", 0.05, 2.0, 0.05, False,
                               "Reward added per press of ◀ (−h) or ▶ (+h)", self.ctl.feedback_size,
                               lambda k, v: setattr(self.ctl, "feedback_size", v))
        lay.addWidget(self.fb_row)
        lay.addWidget(SectionTitle("World rules"))
        self.world_rows = {}
        wr = self.ctl.session.world.rewards
        for key, text, lo, hi in (("goal", "Goal reward", -2, 2), ("lava", "Lava reward", -2, 0),
                                  ("step", "Step cost", -0.5, 0.0), ("bump", "Invalid-move penalty", -0.5, 0.0),
                                  ("bonus", "Reward tile", -1, 1), ("penalty", "Hazard tile", -1, 1),
                                  ("mud", "Rough terrain extra", -1, 0)):
            row = ParamRow(key, text, lo, hi, 0.01, False, "", getattr(wr, key), self._reward_changed)
            self.world_rows[key] = row
            lay.addWidget(row)
        dy = self.ctl.session.world.dynamics
        self.slip_row = ParamRow("slip", "Slip probability (all floors)", 0, 0.5, 0.01, False,
                                 "Chance an action goes sideways instead", dy.slip, self._dyn_changed)
        self.ice_row = ParamRow("ice_slip", "Slip on ice", 0, 1, 0.01, False, "", dy.ice_slip, self._dyn_changed)
        self.max_row = ParamRow("max_steps", "Time limit (steps)", 5, 1000, 1, True, "Episodes are truncated here",
                                dy.max_steps, self._dyn_changed, fmt=lambda v: f"{int(v)}")
        for r in (self.slip_row, self.ice_row, self.max_row):
            lay.addWidget(r)
        self.action_seg = Segmented([("bump", "Self-loop", None, "Blocked moves keep DOT in place and cost the invalid-move penalty"),
                                     ("mask", "Masked", None, "DOT is only offered moves that are not blocked")],
                                    dy.action_model, height=26, small=True)
        self.action_seg.changed.connect(lambda v: self._dyn_changed("action_model", v))
        lay.addLayout(hbox(label("Invalid moves", 12, T.TEXT2), None, self.action_seg))
        self.term_seg = Segmented([("replace", "Replace", None, "Entering a goal/lava pays only its reward"),
                                   ("include", "Include", None, "Entering a goal/lava pays the step cost plus its reward")],
                                  wr.terminal_mode, height=26, small=True)
        self.term_seg.changed.connect(lambda v: self._reward_changed("terminal_mode", v))
        lay.addLayout(hbox(label("Terminal reward", 12, T.TEXT2), None, self.term_seg))
        self.lava_seg = Segmented([("terminal", "Ends episode", None, "Lava is terminal"),
                                   ("restart", "Back to start", None, "Lava costs its reward and sends DOT to the start (Cliff Walking)")],
                                  dy.lava_mode, height=26, small=True)
        self.lava_seg.changed.connect(lambda v: self._dyn_changed("lava_mode", v))
        lay.addLayout(hbox(label("Lava", 12, T.TEXT2), None, self.lava_seg))
        lay.addStretch(1)

    def _small_btn(self, text, fn):
        b = Button(text, None, "ghost", height=22)
        b.clicked.connect(fn)
        return b

    def _algo_changed(self, i):
        key = self.algo_box.itemData(i)
        if key == self.ctl.session.algo:
            return
        self.ctl.pause()
        self.ctl.session.set_algorithm(key)
        self.ctl.toast.emit("info", f"Switched to {ALGORITHMS[key].label}. Learning starts from scratch.")
        self.refresh()

    def _param_changed(self, key, v):
        try:
            if key == "planning_steps":
                v = int(v)
            self.ctl.session.set_params(**{key: v})
        except ValueError as e:
            self.ctl.toast.emit("warn", str(e))

    def _defaults(self):
        d = Params()
        for key in ("alpha", "gamma", "epsilon", "epsilon_min", "epsilon_decay", "q_init", "lam", "planning_steps",
                    "kappa", "theta"):
            self.ctl.session.set_params(**{key: getattr(d, key)})
        self.refresh()
        self.ctl.toast.emit("info", "Recommended defaults restored (learned values kept).")

    def _change_policy(self, v):
        self.ctl.session.on_change = v

    def _credit(self, v):
        self.ctl.session.credit = v

    def _reward_changed(self, key, v):
        sess = self.ctl.session
        def fn(w):
            setattr(w.rewards, key, v)
            w.invalidate()
        try:
            sess.edit(fn, f"{key.replace('_', ' ').capitalize()} set to {v if isinstance(v, str) else round(v, 3)}")
        except WorldError as e:
            self.ctl.toast.emit("warn", str(e))
        self.ctl._bump("edit")

    def _dyn_changed(self, key, v):
        sess = self.ctl.session
        if key == "max_steps":
            v = int(v)
        def fn(w):
            setattr(w.dynamics, key, v)
            w.invalidate()
        try:
            sess.edit(fn, f"{key.replace('_', ' ').capitalize()} set to {v if isinstance(v, str) else round(v, 3)}")
        except WorldError as e:
            self.ctl.toast.emit("warn", str(e))
        self.ctl._bump("edit")

    # ---- adapt / guide ------------------------------------------------------
    def _build_adapt(self, w):
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 4, 8)
        lay.setSpacing(10)
        self.guide_card = Card(padding=14)
        self.guide_title = label("", 14, T.TEXT, 600, wrap=True)
        self.guide_step = label("", 11, T.TEXT3, 600)
        self.guide_text = label("", 13, T.TEXT, wrap=True)
        self.guide_wait = label("", 11.5, T.AMBER, 500, wrap=True)
        self.guide_do = Button("", "play", "accent", height=32)
        self.guide_do.clicked.connect(self._guide_do)
        self.guide_prev = Button("Back", None, "ghost", height=28)
        self.guide_prev.clicked.connect(lambda: self.ctl.guide_skip(-1))
        self.guide_next = Button("Next", None, "ghost", height=28)
        self.guide_next.clicked.connect(lambda: self.ctl.guide_skip(1))
        self.guide_card.lay.addWidget(self.guide_step)
        self.guide_card.lay.addWidget(self.guide_title)
        self.guide_card.lay.addWidget(self.guide_text)
        self.guide_card.lay.addWidget(self.guide_wait)
        self.guide_card.lay.addLayout(hbox(self.guide_do, None, self.guide_prev, self.guide_next))
        lay.addWidget(self.guide_card)
        lay.addWidget(SectionTitle("Adaptation"))
        self.adapt_empty = label("Change the world while DOT is learning (place a wall on its route) and this panel "
                                 "measures how it copes: success before and after, steps to rediscover the goal, "
                                 "and recovery time.", 12, T.TEXT3, wrap=True)
        lay.addWidget(self.adapt_empty)
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(8)
        self.ad_since = Stat("Episodes since change")
        self.ad_first = Stat("Steps to next success", tip="Environment steps from the edit until DOT next reached a goal")
        self.ad_succ = Stat("Success before → after", tip="Last 20 episodes before the edit, and the latest 20 after it")
        self.ad_ret = Stat("Return before → after", tip="Mean environment return, same windows")
        self.ad_rec = Stat("Recovered after", tip="Episodes until the greedy policy earned the new optimal return 5 times in a row")
        self.ad_opt = Stat("New optimal return", tip="From exact value iteration on the edited world (the referee; DOT never sees it)")
        for i, s in enumerate((self.ad_since, self.ad_first, self.ad_succ, self.ad_ret, self.ad_rec, self.ad_opt)):
            grid.addWidget(s, i // 2, i % 2)
        self.adapt_grid = QWidget()
        self.adapt_grid.setLayout(grid)
        lay.addWidget(self.adapt_grid)
        self.adapt_note = label("", 12, T.TEXT2, wrap=True)
        lay.addWidget(self.adapt_note)
        lay.addWidget(SectionTitle("What this shows"))
        self.explain = label("", 12.5, T.TEXT2, wrap=True)
        lay.addWidget(self.explain)
        lay.addStretch(1)

    def _guide_do(self):
        steps = self.ctl.guide_steps()
        if not steps:
            return
        st = steps[min(self.ctl.guide_i, len(steps) - 1)]
        if st.do:
            self.ctl.guide_do(st.do)

    # ---- refresh ----------------------------------------------------------------
    def _on_change(self, what):
        if what == "select" and self.ctl.selected >= 0:
            self.show_tab("state")
            return
        if what in ("guide",) and self.ctl.experiment:
            self.show_tab("adapt")
        if not self._refresh_timer.isActive():
            self._refresh_timer.start(80 if self.ctl.playing else 0)

    def refresh(self):
        tab = self.tabs.current
        if tab == "live":
            self._refresh_live()
        elif tab == "state":
            self._refresh_state()
        elif tab == "agent":
            self._refresh_agent()
        else:
            self._refresh_adapt()

    def _refresh_live(self):
        ctl, sess = self.ctl, self.ctl.session
        eps_list = sess.episodes
        reviewing = ctl.review is not None
        if reviewing:
            self.mode_chip.set("Reviewing history", T.VIOLET)
        elif sess.planning:
            self.mode_chip.set("Planning (model)", T.VIOLET)
        elif sess.evaluate_only:
            self.mode_chip.set("Frozen · greedy", T.TEXT2)
        elif ctl.playing:
            self.mode_chip.set("Training", T.AGENT)
        else:
            self.mode_chip.set("Paused", T.TEXT3)
        if sess.agent.model_based:
            self.st_ep.title = "Sweeps / episodes"
            self.st_ep.set(f"{sess.agent.sweeps} / {sess.episode}")
        else:
            self.st_ep.title = "Episode"
            self.st_ep.set(f"{sess.episode}")
        ms = sess.world.dynamics.max_steps
        self.st_step.set(f"{sess.t if sess.pos is not None else 0}", sub=f"/ {ms}",
                         bar=(sess.t / ms) if sess.pos is not None else 0.0)
        ret = sess.ep_ret if sess.pos is not None else (eps_list[-1].ret if eps_list else 0.0)
        self.st_ret.set(art.fmt(ret, 3), T.pos_color() if ret > 0 else (T.neg_color() if ret < 0 else T.TEXT),
                        sub="" if sess.pos is not None or not eps_list else "last")
        sr = metrics.success_rate(eps_list, 20)
        self.st_succ.set(f"{sr:.0%}" if eps_list else "–", bar=sr if eps_list else None, bar_color=T.pos_color())
        self.st_eps.set(f"{sess.agent.epsilon:.3f}", T.explore_color(), bar=sess.agent.epsilon,
                        bar_color=T.explore_color())
        self.st_alpha.set(f"{sess.params.alpha:g}" if sess.params.alpha_mode == "constant" else "1/N(s,a)")
        self.st_len.set(f"{eps_list[-1].steps}" if eps_list else "–")
        rec = ctl.review_record()
        td = rec.u.td if rec is not None and rec.u is not None and rec.u.kind == "td" else None
        self.st_td.set(art.fmt(td, 3) if td is not None else "–",
                       T.pos_color() if (td or 0) > 0 else (T.neg_color() if (td or 0) < 0 else T.TEXT))
        if rec is not None and rec.kind == "step":
            branch = "explored (random branch)" if rec.explored else "exploited (greedy branch)"
            col = T.explore_color() if rec.explored else T.AGENT
            w = sess.world
            tie = f", {len(rec.greedy)}-way tie" if len(rec.greedy) > 1 and not rec.explored else ""
            slip = f" but slipped {ACTION_NAMES[rec.moved].lower()}" if rec.moved >= 0 and rec.moved != rec.a else ""
            self.action_line.setText(f"Last action: <b style='color:{col}'>{ACTION_ARROWS[rec.a]} "
                                     f"{ACTION_NAMES[rec.a]}</b> from {w.rc(rec.s)}{slip}: {branch}{tie}.")
        else:
            self.action_line.setText("")
        self._update_bellman()
        # chart
        rets = [e.env_ret for e in eps_list if e.outcome != "interrupted"]
        if len(rets) > 1:
            k = max(1, min(10, len(rets) // 4 or 1))
            mov = metrics.moving(rets, 10)
            series = [{"name": "return", "color": T.AGENT, "ys": mov}]
            hum = [e.human_ret for e in eps_list if e.outcome != "interrupted"]
            if any(abs(h) > 0 for h in hum):
                series.append({"name": "human", "color": T.AMBER, "ys": metrics.moving(hum, 10)})
            greedy = [e.greedy_ret for e in eps_list if e.outcome != "interrupted"]
            series.append({"name": "greedy policy", "color": T.TEXT3, "ys": greedy, "dashed": True, "width": 1.2})
            idx_of = {e.ep: i for i, e in enumerate([e for e in eps_list if e.outcome != "interrupted"])}
            markers = []
            for ch in sess.changes[-6:]:
                i = idx_of.get(ch["ep"], len(rets) - 1 if ch["ep"] >= len(eps_list) else None)
                if i is not None:
                    markers.append((i, "edit"))
            self.chart.set_series(series, markers)
        else:
            self.chart.set_series([])
        if eps_list:
            env = sum(e.env_ret for e in eps_list[-20:]) / len(eps_list[-20:])
            hum = sum(e.human_ret for e in eps_list[-20:]) / len(eps_list[-20:])
            txt = f"Last 20 episodes: environment return {art.fmt(env, 3)}"
            if any(e.human_ret for e in eps_list[-20:]):
                txt += f", human feedback {art.fmt(hum, 3)}, combined {art.fmt(env + hum, 3)}"
            self.split.setText(txt + ".")

    def _refresh_state(self):
        ctl = self.ctl
        f = ctl.frame()
        s = ctl.selected
        w = f.world
        has = 0 <= s < w.n_states
        for wdg in (self.qtable, self.trans, self.greedy_line, self.start_btn, self.val_spin, self.val_apply,
                    self.val_clear, *self.kind_buttons.values()):
            wdg.setEnabled(has)
        if not has:
            self.state_title.setText("No cell selected")
            self.state_sub.setText("Click a key with the Select tool (V), or right-click any cell.")
            for st in (self.ss_reward, self.ss_visits, self.ss_vmax, self.ss_vpi):
                st.set("–")
            return
        r, c = w.rc(s)
        cell = w.cells[s]
        self.state_title.setText(f"State ({r}, {c}) · {KIND_LABELS[cell.kind]}" + (" · start" if s == w.start else ""))
        self.state_sub.setText(KIND_BLURBS[cell.kind])
        rw = w.rewards
        if w.is_terminal(s):
            ent = w.cell_reward(s) + (rw.step if rw.terminal_mode == "include" else 0.0)
        else:
            ent = rw.step + w.cell_reward(s)
        self.ss_reward.set(art.fmt(ent, 3), T.pos_color() if ent > 0 else (T.neg_color() if ent < 0 else T.TEXT))
        self.ss_visits.set(str(f.visits[s]))
        legal = w.legal_actions(s)
        if w.is_wall(s) or w.is_terminal(s) or not legal:
            self.ss_vmax.set("–")
            self.ss_vpi.set("–")
        else:
            vmax = max(f.q[s][a] for a in legal)
            from ..core.agents import egreedy_probs
            pr = egreedy_probs(f.q[s], legal, f.epsilon)
            vpi = sum(pr[a] * f.q[s][a] for a in legal)
            self.ss_vmax.set(art.fmt(vmax, 3))
            self.ss_vpi.set(art.fmt(vpi, 3))
        best = set()
        if legal and f.acted(s):
            m = max(f.q[s][a] for a in legal)
            best = {a for a in legal if f.q[s][a] >= m - 1e-12}
        for a in range(4):
            row = self.qcells[a]
            ok = a in legal and not w.is_wall(s) and not w.is_terminal(s)
            row[1].setText(art.fmt(f.q[s][a], 3) if ok else "—")
            row[1].setStyleSheet(f"color: {T.AGENT if a in best else T.TEXT};")
            row[2].setText(str(f.sa[s][a]) if ok and not f.review else ("" if not ok else "·"))
            row[3].setText(str(f.explore[s][a]) if ok and not f.review else "")
            td = f.td[s][a] if f.td_at[s][a] >= 0 else None
            row[4].setText(art.fmt(td, 3) if td is not None and ok else "")
            row[4].setStyleSheet(f"color: {T.pos_color() if (td or 0) >= 0 else T.neg_color()};")
        if w.is_terminal(s):
            self.greedy_line.setText("Terminal: the episode ends here, so its value is 0 by definition (no future).")
        elif w.is_wall(s):
            self.greedy_line.setText("A wall is not a state DOT can be in.")
        elif not f.acted(s):
            self.greedy_line.setText("DOT has never acted here, so all actions are tied at their initial value.")
        else:
            m = self.ctl.frame().margin(s)
            names = ", ".join(f"{ACTION_ARROWS[a]} {ACTION_NAMES[a]}" for a in sorted(best))
            self.greedy_line.setText(f"Greedy: <b style='color:{T.AGENT}'>{names}</b>"
                                     + (f" · preference margin {m:.3f}" if m is not None else ""))
        lines = []
        if not w.is_wall(s) and not w.is_terminal(s):
            for a in legal:
                outs = w.outcomes(s, a)
                parts = [f"{w.rc(o.s2)} p={o.p:.2f} r={art.fmt(o.r)}{' ⏹' if o.terminal else ''}" for o in outs]
                lines.append(f"{ACTION_ARROWS[a]}  " + "; ".join(parts))
        self.trans.setText("\n".join(lines) or "No transitions.")
        for kind, b in self.kind_buttons.items():
            b.setChecked(cell.kind == kind)
        self.val_spin.setValue(w.cell_reward(s))

    def _refresh_agent(self):
        sess = self.ctl.session
        i = self.algo_box.findData(sess.algo)
        if i >= 0 and i != self.algo_box.currentIndex():
            self.algo_box.setCurrentIndex(i)
        fam, text, eq = ALGO_INFO.get(sess.algo, ("", "", ""))
        self.algo_family.set(fam, T.VIOLET if "planning" in fam else (T.AMBER if "Baseline" in fam else T.AGENT))
        self.algo_text.setText(text)
        self.algo_eq.setText(eq)
        p = sess.params
        for key, row in self.param_rows.items():
            algos = row.algos
            visible = True
            if algos is None:
                visible = not sess.agent.model_based and sess.algo != "random" and not (
                    key.startswith("epsilon") and sess.algo in NO_EPSILON) and not (
                    key == "q_init" and sess.agent.family == "pg")
            elif algos == "all":
                visible = True
            else:
                visible = sess.algo in algos
            row.setVisible(visible)
            v = sess.agent.epsilon if key == "epsilon" else getattr(p, key)
            row.set(v)
        self.timeout_seg.set_current(p.timeout, animate=False)
        self.change_seg.set_current(sess.on_change, animate=False)
        self.credit_seg.set_current(sess.credit, animate=False)
        w = sess.world
        for key, row in self.world_rows.items():
            row.set(getattr(w.rewards, key))
        self.slip_row.set(w.dynamics.slip)
        self.ice_row.set(w.dynamics.ice_slip)
        self.max_row.set(w.dynamics.max_steps)
        self.action_seg.set_current(w.dynamics.action_model, animate=False)
        self.term_seg.set_current(w.rewards.terminal_mode, animate=False)
        self.lava_seg.set_current(w.dynamics.lava_mode, animate=False)

    def _refresh_adapt(self):
        ctl, sess = self.ctl, self.ctl.session
        exp = ctl.experiment
        steps = ctl.guide_steps()
        self.guide_card.setVisible(bool(exp))
        if exp:
            i = min(ctl.guide_i, len(steps) - 1) if steps else 0
            self.guide_title.setText(exp.title)
            if steps:
                st = steps[i]
                self.guide_step.setText(f"STEP {i + 1} OF {len(steps)}")
                self.guide_text.setText(st.say)
                wait = st.wait or {}
                wt = ""
                if "episodes" in wait:
                    wt = f"Waiting for episode {wait['episodes']} (now {sess.episode})."
                elif "cell" in wait:
                    r, c, kind = wait["cell"]
                    wt = f"Waiting for: {KIND_LABELS.get(kind, kind)} at row {r + 1}, column {c + 1}."
                elif "optimal" in wait:
                    wt = "Waiting for the greedy policy to become optimal."
                elif "feedback" in wait:
                    wt = f"Feedback given: {ctl.feedback_count} / {wait['feedback']}."
                elif "frozen" in wait:
                    wt = "Waiting for you to freeze learning (snowflake button)."
                self.guide_wait.setText(wt)
                self.guide_wait.setVisible(bool(wt))
                self.guide_do.setVisible(bool(st.do))
                if st.do:
                    self.guide_do.setText(st.do["label"])
                    self.guide_do.set_icon("play" if st.do.get("action") == "play" else "ffwd")
                    self.guide_do.adjustSize()
            self.explain.setText(exp.explain)
        else:
            self.explain.setText("Open an experiment from the Experiments page for a guided walkthrough. "
                                 "Here in the Playground, everything is up to you.")
        rep = metrics.adaptation_report(sess) if sess.changes else None
        self.adapt_empty.setVisible(rep is None)
        self.adapt_grid.setVisible(rep is not None)
        self.adapt_note.setVisible(rep is not None)
        if rep:
            def pct(x):
                return "–" if x is None else f"{x:.0%}"
            def num(x):
                return "–" if x is None else art.fmt(x, 3)
            self.ad_since.set(str(rep["episodes_since"]))
            self.ad_first.set("–" if rep["steps_to_success"] is None else str(rep["steps_to_success"]),
                              sub="" if rep["episodes_to_success"] is None else f"{rep['episodes_to_success']} ep")
            self.ad_succ.set(f"{pct(rep['success_before'])} → {pct(rep['success_after'])}")
            self.ad_ret.set(f"{num(rep['return_before'])} → {num(rep['return_after'])}")
            self.ad_rec.set("not yet" if rep["recovery_episodes"] is None else f"{rep['recovery_episodes']} ep",
                            T.pos_color() if rep["recovery_episodes"] is not None else T.TEXT2)
            self.ad_opt.set(num(rep["optimal_return"]))
            if rep["unreachable"]:
                self.adapt_note.setText(f"<b style='color:{T.CORAL}'>The goal cannot be reached any more.</b> "
                                        + " ".join(rep["problems"]) + " DOT can still learn to avoid costs, but no "
                                        "episode can succeed until you open a route.")
            else:
                self.adapt_note.setText(f"Latest change: {rep['what']} (episode {rep['episode']}). Recovery means "
                                        f"the greedy policy earned the new optimal return {rep['hold']} episodes in a row.")
