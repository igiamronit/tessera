"""Experiments, Learning Lab and Settings pages."""

from __future__ import annotations

import math
import random
import subprocess
from pathlib import Path

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QLinearGradient, QPainter, QPen, QPixmap, QBrush
from PyQt6.QtWidgets import (QGridLayout, QHBoxLayout, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from .. import __version__
from ..core import experiments as X
from ..core import generator, store
from ..core.agents import Params, algo_label, egreedy_probs
from ..core.session import Session
from ..core.world import World
from . import art, icons
from . import theme as T
from .charts import LineChart
from .scene import WorldGeom, paint_scene, session_frame
from .widgets import Button, Card, Divider, SectionTitle, Segmented, Slider, Toggle, hbox, label, rr

ACCENTS = {"agent": T.AGENT, "mint": T.MINT, "amber": T.AMBER, "coral": T.CORAL, "violet": T.VIOLET}


class Page(QWidget):
    """Title, subtitle and a scrolling body with a readable max width."""

    def __init__(self, title: str, subtitle: str, max_width: int = 1240):
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        outer.addWidget(self.scroll)
        holder = QWidget()
        holder.setObjectName("PageBody")
        self.scroll.setWidget(holder)
        h = QHBoxLayout(holder)
        h.setContentsMargins(36, 28, 36, 36)
        col = QWidget()
        col.setMaximumWidth(max_width)
        h.addWidget(col, 1)
        self.body = QVBoxLayout(col)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(14)
        t = label(title, 26, T.TEXT, 600)
        t.setFont(T.font(26, 600, spacing=-0.3))
        self.body.addWidget(t)
        if subtitle:
            s = label(subtitle, 14, T.TEXT2, 400, wrap=True)
            self.body.addWidget(s)
        self.body.addSpacing(6)

    def finish(self):
        self.body.addStretch(1)


def world_thumbnail(world: World, size: QSize, accent: str = T.AGENT, sess=None) -> QPixmap:
    pm = QPixmap(size)
    pm.fill(QColor(0, 0, 0, 0))
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    sess = sess or Session(world, "qlearning", Params(), seed=0, history_limit=1)
    f = session_frame(sess)
    gap = 3.0
    cell = min((size.width() - 16 - gap * (world.cols - 1)) / world.cols,
               (size.height() - 16 - gap * (world.rows - 1)) / world.rows)
    gw = cell * world.cols + gap * (world.cols - 1)
    gh = cell * world.rows + gap * (world.rows - 1)
    geom = WorldGeom(world, (size.width() - gw) / 2, (size.height() - gh) / 2, cell, gap)
    paint_scene(p, geom, f, "world", 0.0, None, None, {"ghost": False})
    r, c = world.rc(world.start)
    art.draw_dot(p, geom.point(r, c), cell * 0.6, art.Pose(), 0.0)
    p.end()
    return pm


# ======================================================================================
# Experiments
# ======================================================================================

class ExperimentCard(QWidget):
    open_clicked = pyqtSignal(object)
    compare_clicked = pyqtSignal(object)

    def __init__(self, exp: X.Experiment):
        super().__init__()
        self.exp = exp
        self.accent = ACCENTS.get(exp.accent, T.AGENT)
        self.setFixedHeight(330)
        self.setMinimumWidth(280)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self._hover = False
        self._thumb = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 176, 18, 16)
        lay.setSpacing(6)
        head = QHBoxLayout()
        head.setSpacing(8)
        num = label(f"{exp.number:02d}", 12, self.accent, 600, mono=True)
        head.addWidget(num)
        title = label(exp.title, 16, T.TEXT, 600)
        head.addWidget(title, 1)
        lay.addLayout(head)
        blurb = label(exp.blurb, 12.5, T.TEXT2, 400, wrap=True)
        blurb.setAlignment(Qt.AlignmentFlag.AlignTop)
        lay.addWidget(blurb, 1)
        tags = [algo_label(exp.algo)]
        if exp.guide:
            tags.append("Guided")
        if exp.teacher:
            tags.append("You teach")
        if exp.change:
            tags.append("World changes")
        lay.addWidget(label("  ·  ".join(tags), 11, T.TEXT3, 500))
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addStretch(1)
        if exp.compare:
            b = Button("Compare", "arena", "ghost", height=28, tip="Run the variants side by side in the Arena")
            b.clicked.connect(lambda: self.compare_clicked.emit(self.exp))
            row.addWidget(b)
        o = Button("Open", "play", "secondary", height=28)
        o.clicked.connect(lambda: self.open_clicked.emit(self.exp))
        row.addWidget(o)
        lay.addLayout(row)

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.open_clicked.emit(self.exp)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(T.qc(self.accent, 0.45) if self._hover else QColor(T.LINE), 1))
        p.setBrush(QColor(T.BG2))
        p.drawPath(rr(r, 14))
        th = QRectF(r.left() + 1, r.top() + 1, r.width() - 2, 160)
        g = QLinearGradient(th.topLeft(), th.bottomLeft())
        g.setColorAt(0, T.qc(self.accent, 0.10))
        g.setColorAt(1, T.qc(self.accent, 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g))
        path = rr(th, 13)
        p.drawPath(path)
        size = QSize(int(th.width()), int(th.height()))
        if self._thumb is None or self._thumb.size() != size:
            try:
                self._thumb = world_thumbnail(self.exp.make_world(), size, self.accent)
            except Exception:
                self._thumb = QPixmap(size)
                self._thumb.fill(QColor(0, 0, 0, 0))
        p.drawPixmap(th.topLeft(), self._thumb)
        p.setPen(QPen(QColor(T.LINE), 1))
        p.drawLine(QPointF(r.left() + 1, th.bottom()), QPointF(r.right() - 1, th.bottom()))


class ExperimentsPage(Page):
    def __init__(self, win):
        super().__init__("Experiments",
                         "Thirteen small, carefully checked experiments. Each opens in the Playground with a world, "
                         "an algorithm and a guide. Change anything; the explanations update with what DOT actually does.")
        self.win = win
        grid_holder = QWidget()
        self.grid = QGridLayout(grid_holder)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(14)
        self.cards = []
        for exp in X.EXPERIMENTS:
            c = ExperimentCard(exp)
            c.open_clicked.connect(lambda e: win.open_experiment(e))
            c.compare_clicked.connect(self._compare)
            self.cards.append(c)
        self._cols = 0
        self.body.addWidget(grid_holder)
        self._layout_cards()

        # generator
        self.body.addSpacing(18)
        self.body.addWidget(SectionTitle("Generate a world"))
        gen = Card(padding=16)
        self.preset = Segmented([(k, k.capitalize() if k != "nonstationary" else "Shifting", None, v)
                                 for k, v in generator.PRESETS.items()], "medium")
        self.gen_text = label(generator.PRESETS["medium"], 12.5, T.TEXT2, wrap=True)
        self.preset.changed.connect(lambda k: self.gen_text.setText(generator.PRESETS[k]))
        self.size = Segmented([("0", "Preset size", None, ""), ("3", "3×3", None, "Fits the keypad exactly"),
                               ("5", "5×5", None, ""), ("7", "7×7", None, ""), ("9", "9×9", None, "")], "0", small=True)
        b = Button("Generate and open", "dice", "primary", height=32)
        b.clicked.connect(self._generate)
        gen.lay.addLayout(hbox(self.preset, None))
        gen.lay.addWidget(self.gen_text)
        gen.lay.addLayout(hbox(label("Size", 12, T.TEXT3), self.size, None, b))
        gen.lay.addWidget(label("Every generated world is checked: the goal is reachable from the start, and the "
                                "seed reproduces it exactly.", 11.5, T.TEXT3, wrap=True))
        self.body.addWidget(gen)

        # saved
        self.body.addSpacing(18)
        self.saved_title = SectionTitle("Saved experiments")
        self.body.addWidget(self.saved_title)
        self.saved_box = QVBoxLayout()
        self.saved_box.setSpacing(6)
        self.body.addLayout(self.saved_box)
        self.finish()

    def activated(self):
        self._refresh_saved()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._layout_cards()

    def _layout_cards(self):
        w = self.width() - 72 - 12
        cols = max(1, min(4, w // 300))
        if cols == self._cols:
            return
        self._cols = cols
        for c in self.cards:
            self.grid.removeWidget(c)
        for i, c in enumerate(self.cards):
            self.grid.addWidget(c, i // cols, i % cols)
        for i in range(4):
            self.grid.setColumnStretch(i, 1 if i < cols else 0)

    def _compare(self, exp):
        self.win.go("arena")
        page = self.win._lazy_pages.get("arena")
        if page is not None:
            page.load_experiment(exp)

    def _generate(self):
        n = int(self.size.current)
        w = generator.generate(self.preset.current, n, n, seed=random.randrange(1_000_000))
        cur = self.win.ctl.session
        sess = Session(w, cur.algo, cur.params.copy(), seed=cur.seed, name=w.name)
        self.win.ctl.set_session(sess)
        self.win.go("playground")
        self.win.toast.show_message("info", f"{w.name}: {generator.PRESETS[self.preset.current]}")

    def _refresh_saved(self):
        while self.saved_box.count():
            it = self.saved_box.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        files = sorted(store.experiments_dir().glob("*.detour"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not files:
            self.saved_box.addWidget(label("Nothing saved yet. Ctrl+S in the Playground saves the world, what DOT "
                                           "learned and its recent history.", 12.5, T.TEXT3, wrap=True))
            return
        for f in files[:20]:
            row = Card(padding=10)
            from datetime import datetime
            when = datetime.fromtimestamp(f.stat().st_mtime).strftime("%d %b %Y, %H:%M")
            b = Button("Open", "play", "ghost", height=28)
            b.clicked.connect(lambda _=False, p=str(f): (self.win.open_file(p), self.win.go("playground")))
            row.lay.addLayout(hbox(label(f.stem, 13, T.TEXT, 500), label(when, 11.5, T.TEXT3), None, b))
            self.saved_box.addWidget(row)

    def snapshot_setup(self, parts):
        pass


# ======================================================================================
# Learning Lab: small interactive explainers
# ======================================================================================

class _Canvas(QWidget):
    def __init__(self, height: int = 180):
        super().__init__()
        self.setMinimumHeight(height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)


class DiscountDemo(_Canvas):
    """γ^k: how much a reward k steps away is worth now."""

    def __init__(self):
        super().__init__(190)
        self.gamma = 0.9

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        n = 12
        w = self.width()
        bw = (w - 40) / n
        base = self.height() - 34
        top = 16
        for k in range(n):
            v = self.gamma ** k
            x = 20 + k * bw
            h = (base - top) * v
            col = T.mix(T.VIOLET, T.MINT, v)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawRoundedRect(QRectF(x + 4, base - h, bw - 8, h), 4, 4)
            art.text(p, QRectF(x, base - h - 18, bw, 16), f"{v:.2f}", 10.5, T.TEXT2, 500, shadow=False)
            art.text(p, QRectF(x, base + 4, bw, 16), str(k), 10.5, T.TEXT3, 500, shadow=False)
        art.text(p, QRectF(20, self.height() - 16, w - 40, 14), "steps until the reward  →", 10.5, T.TEXT3, 500,
                 mono=False, shadow=False)


class EpsilonDemo(_Canvas):
    def __init__(self):
        super().__init__(170)
        self.eps = 0.2
        self.q = [0.4, 0.7, 0.1, 0.65]

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pr = egreedy_probs(self.q, [0, 1, 2, 3], self.eps)
        names = ["↑ Up", "→ Right", "↓ Down", "← Left"]
        best = max(self.q)
        y = 10
        for a in range(4):
            r = QRectF(110, y, self.width() - 200, 26)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(T.BG3))
            p.drawRoundedRect(r, 6, 6)
            col = T.AGENT if self.q[a] == best else T.AMBER
            p.setBrush(T.qc(col, 0.85))
            p.drawRoundedRect(QRectF(r.left(), r.top(), max(4, r.width() * pr[a]), r.height()), 6, 6)
            art.text(p, QRectF(0, y, 100, 26), f"{names[a]}  Q {self.q[a]:.2f}", 11.5, T.TEXT2, 500, mono=False,
                     align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, shadow=False)
            art.text(p, QRectF(r.right() + 8, y, 80, 26), f"{pr[a] * 100:.1f}%", 12, T.TEXT, 600,
                     align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, shadow=False)
            y += 36


class LabPage(Page):
    def __init__(self, win):
        super().__init__("Learning Lab",
                         "The ideas behind DOT, one at a time. Move the sliders; nothing here is pre-recorded.",
                         max_width=1000)
        self.win = win
        # 1. discounting
        c = Card(padding=18)
        c.lay.addWidget(label("1 · Why later rewards count for less", 16, T.TEXT, 600))
        c.lay.addWidget(label("The discount factor γ says how much DOT cares about the future. A reward k steps "
                              "away is worth γᵏ of a reward right now. Small γ makes DOT short-sighted: it grabs the "
                              "nearest reward even if a bigger one is a few steps further.", 13, T.TEXT2, wrap=True))
        self.disc = DiscountDemo()
        self.disc_note = label("", 12.5, T.TEXT, 500, wrap=True)
        s = Slider(0.5, 0.999, 0.9, 0.001, lambda v: f"{v:.3f}", accent=T.VIOLET, show_value=True)
        s.changed.connect(self._on_gamma)
        c.lay.addLayout(hbox(label("γ", 13, T.TEXT2, 600, mono=True), s, spacing=12))
        c.lay.addWidget(self.disc)
        c.lay.addWidget(self.disc_note)
        self.body.addWidget(c)
        self._on_gamma(0.9)

        # 2. exploration
        c = Card(padding=18)
        c.lay.addWidget(label("2 · Exploring versus exploiting", 16, T.TEXT, 600))
        c.lay.addWidget(label("With ε-greedy, DOT picks a completely random action with probability ε, and its "
                              "best-known action otherwise. The random pick can also land on the best action, so "
                              "the best one gets 1 − ε + ε/4 here (four legal actions).", 13, T.TEXT2, wrap=True))
        self.eps_demo = EpsilonDemo()
        s = Slider(0.0, 1.0, 0.2, 0.01, lambda v: f"{v:.2f}", accent=T.AMBER, show_value=True)
        s.changed.connect(lambda v: (setattr(self.eps_demo, "eps", v), self.eps_demo.update()))
        c.lay.addLayout(hbox(label("ε", 13, T.TEXT2, 600, mono=True), s, spacing=12))
        c.lay.addWidget(self.eps_demo)
        b = Button("Shuffle the Q-values", "dice", "ghost", height=28)
        b.clicked.connect(self._shuffle_q)
        c.lay.addLayout(hbox(b, None))
        self.body.addWidget(c)

        # 3. learning rate
        c = Card(padding=18)
        c.lay.addWidget(label("3 · How fast to believe new evidence", 16, T.TEXT, 600))
        c.lay.addWidget(label("Every update nudges an estimate a fraction α of the way towards a new sample: "
                              "Q ← Q + α(sample − Q). Here the samples are noisy rewards whose true average is 0.5, and "
                              "halfway through the world changes and the true average becomes −0.3. Large α reacts "
                              "fast but jitters; small α is smooth but slow to notice the change.", 13, T.TEXT2,
                              wrap=True))
        self.alpha_chart = LineChart("Estimate after each sample", height=200)
        s = Slider(0.01, 1.0, 0.1, 0.01, lambda v: f"{v:.2f}", accent=T.AGENT, show_value=True)
        s.changed.connect(self._on_alpha)
        c.lay.addLayout(hbox(label("α", 13, T.TEXT2, 600, mono=True), s, spacing=12))
        c.lay.addWidget(self.alpha_chart)
        self.body.addWidget(c)
        self._on_alpha(0.1)

        # 4. value iteration
        c = Card(padding=18)
        c.lay.addWidget(label("4 · Planning: value iteration, sweep by sweep", 16, T.TEXT, 600))
        c.lay.addWidget(label("If you already know the rules of the world you don't need to explore. Value "
                              "iteration applies the Bellman optimality backup to every state at once, "
                              "V(s) ← maxₐ Σ p(s′|s,a)[r + γV(s′)], and repeats until nothing changes. Watch the "
                              "value spread out from the goal, one step further per sweep.", 13, T.TEXT2, wrap=True))
        self.vi_world = World.parse("""
            S . . # .
            . # . . .
            . # L # .
            . . . # G
        """, name="Lab")
        self.vi_view = _ViView()
        self.vi_note = label("", 12.5, T.TEXT, 500, wrap=True)
        b1 = Button("One sweep", "step", "secondary", height=30)
        b1.clicked.connect(self._vi_step)
        b2 = Button("Until converged", "ffwd", "ghost", height=30)
        b2.clicked.connect(self._vi_all)
        b3 = Button("Start over", "reset", "ghost", height=30)
        b3.clicked.connect(self._vi_reset)
        c.lay.addLayout(hbox(b1, b2, b3, None))
        c.lay.addWidget(self.vi_view)
        c.lay.addWidget(self.vi_note)
        self.body.addWidget(c)
        self._vi_reset()

        # glossary
        c = Card(padding=18)
        c.lay.addWidget(label("Words you'll meet", 16, T.TEXT, 600))
        for term, text in GLOSSARY:
            row = QHBoxLayout()
            t = label(term, 12.5, T.AGENT, 600)
            t.setFixedWidth(170)
            t.setAlignment(Qt.AlignmentFlag.AlignTop)
            row.addWidget(t)
            row.addWidget(label(text, 12.5, T.TEXT2, wrap=True), 1)
            c.lay.addLayout(row)
        self.body.addWidget(c)
        self.finish()

    def _on_gamma(self, g):
        self.disc.gamma = g
        self.disc.update()
        k = next((k for k in range(1, 10000) if g ** k < 0.5), None)
        self.disc_note.setText(f"With γ = {g:.3f}, a reward loses half its worth after {k} steps. "
                               f"Effective horizon ≈ 1/(1 − γ) = {1 / (1 - g):.0f} steps.")

    def _shuffle_q(self):
        self.eps_demo.q = [round(random.uniform(-0.5, 1.0), 2) for _ in range(4)]
        self.eps_demo.update()

    def _on_alpha(self, a):
        rng = random.Random(7)
        n = 160
        samples = [(0.5 if i < n // 2 else -0.3) + rng.gauss(0, 0.6) for i in range(n)]
        q, est, avg, tot = 0.0, [], [], 0.0
        for i, x in enumerate(samples):
            q += a * (x - q)
            est.append(q)
            tot += x
            avg.append(tot / (i + 1))
        truth = [0.5 if i < n // 2 else -0.3 for i in range(n)]
        self.alpha_chart.set_series([
            {"name": "true average", "ys": truth, "color": T.TEXT3},
            {"name": f"estimate, α = {a:.2f}", "ys": est, "color": T.AGENT},
            {"name": "plain average of all samples", "ys": avg, "color": T.AMBER},
        ], markers=[(n // 2, "world changes")], ylim=(-1.2, 1.4))

    def _vi_reset(self):
        self.vi_sess = Session(self.vi_world.copy(), "value_iteration", Params(gamma=0.9), seed=0, history_limit=1000)
        self.vi_view.sess = self.vi_sess
        self.vi_view.update()
        self.vi_note.setText("Sweep 0: every value starts at 0.")

    def _vi_step(self):
        ag = self.vi_sess.agent
        if ag.converged:
            self.vi_note.setText(f"Converged after {ag.sweeps} sweeps: no value moved by more than θ.")
            return
        self.vi_sess.step()
        self.vi_view.update()
        self.vi_note.setText(f"Sweep {ag.sweeps}: the largest change was {ag.last_delta:.4f}."
                             + ("  Converged." if ag.converged else ""))

    def _vi_all(self):
        n = self.vi_sess.plan_until_converged()
        self.vi_view.update()
        ag = self.vi_sess.agent
        self.vi_note.setText(f"Converged after {ag.sweeps} sweeps (max change {ag.last_delta:.1e}). The arrows are "
                             "now the optimal policy.")

    def snapshot_setup(self, parts):
        for _ in range(3):
            self._vi_step()


class _ViView(_Canvas):
    def __init__(self):
        super().__init__(260)
        self.sess = None
        self.mode = "values"

    def paintEvent(self, e):
        if self.sess is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = self.sess.world
        gap = 4
        cell = min((self.height() - 10 - gap * (w.rows - 1)) / w.rows, 72)
        gw = cell * w.cols + gap * (w.cols - 1)
        f = session_frame(self.sess, fixed_scale=True)
        geom = WorldGeom(w, 0, 5, cell, gap)
        paint_scene(p, geom, f, "values", 0.0)
        geom2 = WorldGeom(w, gw + 40, 5, cell, gap)
        if geom2.x + gw <= self.width():
            paint_scene(p, geom2, f, "policy", 0.0)


GLOSSARY = [
    ("State", "Where DOT is: one cell of the grid. DOT sees nothing else, which is why the world must be Markov."),
    ("Action", "Up, right, down or left."),
    ("Reward", "The number the world hands back after each move: +1 at the goal, −1 in lava, a small cost per step."),
    ("Return", "All rewards of an episode added up, later ones discounted by γ."),
    ("Q(s,a)", "DOT's estimate of the return if it takes action a in state s and behaves well afterwards."),
    ("V(s)", "The value of a state: what DOT expects to collect from there on."),
    ("Policy π", "DOT's rule for choosing actions. Greedy: always the highest Q."),
    ("TD error δ", "Surprise: how much better or worse a step went than DOT expected. Learning moves Q by α·δ."),
    ("Episode", "One attempt, from the start until the goal, lava, or the step limit."),
    ("On-/off-policy", "SARSA learns about what it actually does, exploration included; Q-learning learns about the "
                       "greedy policy while exploring."),
    ("Model-based", "Knows or learns the world's rules and plans with them (value iteration, Dyna-Q)."),
]


# ======================================================================================
# Settings
# ======================================================================================

class SettingsPage(Page):
    def __init__(self, win):
        super().__init__("Settings", "Stored in ~/.config/detour/settings.json.", max_width=860)
        self.win = win
        st = win.settings

        def row(title, sub, w):
            box = QHBoxLayout()
            col = QVBoxLayout()
            col.setSpacing(2)
            col.addWidget(label(title, 13.5, T.TEXT, 500))
            if sub:
                col.addWidget(label(sub, 12, T.TEXT3, wrap=True))
            box.addLayout(col, 1)
            box.addSpacing(20)
            box.addWidget(w, 0, Qt.AlignmentFlag.AlignVCenter)
            return box

        def toggle(key, on_change=None):
            t = Toggle(bool(st.get(key)))

            def ch(v):
                st.set(key, bool(v))
                if on_change:
                    on_change(bool(v))
            t.toggled.connect(ch)
            return t

        # appearance
        self.body.addWidget(SectionTitle("Appearance and motion"))
        c = Card(padding=18)
        c.lay.setSpacing(14)
        c.lay.addLayout(row("Colour-blind friendly palette",
                            "Uses blue/orange instead of green/red for good and bad values, everywhere including "
                            "the keypad.", toggle("colorblind", self._colorblind)))
        c.lay.addLayout(row("Reduce motion", "No bouncing, particles or camera moves; DOT moves cell to cell.",
                            toggle("reduced_motion", lambda v: T.configure(reduced_motion=v))))
        c.lay.addLayout(row("Sound effects", "Soft cues for goal, lava and discoveries. Off by default.",
                            toggle("sound", self._sound)))
        self.body.addWidget(c)

        # keypad
        self.body.addWidget(SectionTitle("MX Keypad"))
        c = Card(padding=18)
        c.lay.setSpacing(14)
        c.lay.addLayout(row("Connect automatically at start",
                            "Only if the keypad is free, or Tessera lends it. DETOUR never stops other apps.",
                            toggle("auto_connect")))
        self.dbl = Slider(0, 500, st.get("double_ms"), 10, lambda v: f"{v:.0f} ms", width=250, show_value=True)
        self.dbl.changed.connect(lambda v: self._gest("double_ms", int(v)))
        c.lay.addLayout(row("Double-press window",
                            "A single tap waits this long before it counts, so a double press never also fires a "
                            "tap. 0 makes taps instant and turns double presses off.", self.dbl))
        self.hold = Slider(250, 1200, st.get("hold_ms"), 10, lambda v: f"{v:.0f} ms", width=250, show_value=True)
        self.hold.changed.connect(lambda v: self._gest("hold_ms", int(v)))
        c.lay.addLayout(row("Hold time", "How long a press must last to count as a hold.", self.hold))
        self.mapping = Segmented([("default", "Standard", None, "tap: wall · double: reward · hold: inspect"),
                                  ("alt", "Safer for demos", None, "tap: inspect · double: wall · hold: reward")],
                                 st.get("keypad_mapping"), small=True)
        self.mapping.changed.connect(lambda v: self._gest("keypad_mapping", v))
        c.lay.addLayout(row("Train-mode mapping", "What taps do while DOT trains.", self.mapping))
        self.pace = Segmented([("1.5", "Calm", None, "1.5 moves a second"),
                               ("2.5", "Smooth", None, "2.5 moves a second (recommended)"),
                               ("4", "Brisk", None, "4 moves a second: fewer frames per move"),
                               ("0", "No limit", None, "Use the speed you pick, even if moves look jumpy on the keys")],
                              str(st.get("keypad_pace")), small=True)
        self.pace.changed.connect(self._pace)
        c.lay.addLayout(row("Keypad pace",
                            "The keypad redraws about 30 keys a second, so while DOT plays on it, its moves are "
                            "slowed to this pace to stay smooth. Fast training (30/s and up) is never slowed.",
                            self.pace))
        self.fps = Slider(4, 30, st.get("keypad_fps"), 1, lambda v: f"{v:.0f} / s", width=250, show_value=True)
        self.fps.changed.connect(lambda v: st.set("keypad_fps", int(v)))
        c.lay.addLayout(row("Keypad frame limit",
                            "Frames are sent as fast as the keypad takes them, up to this. Lower uses less CPU.",
                            self.fps))
        c.lay.addWidget(label("Hold ◀ to switch between Train, Edit, Teach and Inspect. Hold ▶ to play or pause. "
                              "The current mode is always shown above the keypad on screen.", 12, T.TEXT3, wrap=True))
        self.body.addWidget(c)

        # data
        self.body.addWidget(SectionTitle("Data and privacy"))
        c = Card(padding=18)
        c.lay.setSpacing(12)
        c.lay.addWidget(label("DETOUR makes no network requests and collects nothing. Your experiments stay in "
                              f"{store.data_dir()}.", 13, T.TEXT2, wrap=True))
        b = Button("Open data folder", "experiments", "ghost", height=30)
        b.clicked.connect(lambda: subprocess.Popen(["xdg-open", str(store.data_dir())]))
        b2 = Button("Show the welcome tour again", "sparkle", "ghost", height=30)
        b2.clicked.connect(win.show_onboarding)
        c.lay.addLayout(hbox(b, b2, None))
        self.body.addWidget(c)

        self.body.addWidget(SectionTitle("About"))
        c = Card(padding=18)
        c.lay.addWidget(label(f"DETOUR {__version__}", 14, T.TEXT, 600))
        c.lay.addWidget(label("Teach a cat. Change its world. Watch it adapt. Uses IBM Plex (SIL OFL 1.1). "
                              "Part of Tessera: open it from Tessera's Apps button. Credits: docs/detour/NOTICE.md.", 12.5, T.TEXT2,
                              wrap=True))
        self.body.addWidget(c)
        self.finish()

    def _colorblind(self, v):
        T.configure(colorblind=v)
        self.win.ctl._bump("params")
        self.win.update()

    def _sound(self, v):
        snd = getattr(self.win, "sound", None)
        if snd is not None:
            snd.enabled = v

    def _pace(self, v):
        self.win.settings.set("keypad_pace", v)
        dev = getattr(self.win, "device", None)
        if dev is not None:
            dev.apply_pace()

    def _gest(self, key, v):
        self.win.settings.set(key, v)
        logic = getattr(self.win, "logic", None)
        if logic is not None:
            st = self.win.settings
            logic.configure(st.get("double_ms"), st.get("hold_ms"), st.get("keypad_mapping"))
            logic.changed.emit()

    def snapshot_setup(self, parts):
        pass
