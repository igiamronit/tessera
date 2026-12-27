"""Challenges: short games that make one idea from reinforcement learning stick."""

from __future__ import annotations

import random
import time
from typing import Callable, Optional

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QFontMetricsF, QColor, QPainter, QPen
from PyQt6.QtWidgets import QGridLayout, QHBoxLayout, QStackedWidget, QVBoxLayout, QWidget

from ..core import experiments as X
from ..core import generator, planning
from ..core.agents import Params, algo_label, argmax_set, egreedy_probs
from ..core.metrics import adaptation_report
from ..core.session import Session
from ..core.world import ACTIONS, DELTA, FLOOR, GOAL, LAVA, WALL, World, WorldError
from . import art, icons
from . import theme as T
from .pages import Page
from .scene import WorldGeom, paint_scene, session_frame
from .widgets import Button, Card, SectionTitle, Segmented, hbox, label, rr

ARROWS = {0: "↑", 1: "→", 2: "↓", 3: "←"}
NAMES = {0: "up", 1: "right", 2: "down", 3: "left"}


# --------------------------------------------------------------------------------------
class Board(QWidget):
    """A world view for games: optional fog, a player token, clickable cells and arrow keys."""
    cell_clicked = pyqtSignal(int)
    move = pyqtSignal(int)

    def __init__(self, min_size: int = 340):
        super().__init__()
        self.sess: Optional[Session] = None
        self.world: Optional[World] = None
        self.mode = "world"
        self.fog: Optional[set] = None
        self.player: Optional[int] = None
        self.dot: Optional[int] = None
        self.marks: dict = {}           # cell -> colour ring
        self.path: list = []
        self.path_color = T.AMBER
        self.arrow: Optional[tuple] = None   # (s, a, colour)
        self.show_numbers = True
        self.setMinimumSize(min_size, min_size)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._geom = None

    def _w(self) -> Optional[World]:
        return self.sess.world if self.sess is not None else self.world

    def paintEvent(self, e):
        w = self._w()
        if w is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        gap = 3.0 if max(w.rows, w.cols) <= 6 else 2.0
        cell = min((self.width() - 8 - gap * (w.cols - 1)) / w.cols, (self.height() - 8 - gap * (w.rows - 1)) / w.rows)
        cell = min(cell, 110)
        gw, gh = cell * w.cols + gap * (w.cols - 1), cell * w.rows + gap * (w.rows - 1)
        geom = WorldGeom(w, (self.width() - gw) / 2, (self.height() - gh) / 2, cell, gap)
        self._geom = geom
        sess = self.sess or Session(w, "qlearning", Params(), seed=0, history_limit=1)
        f = session_frame(sess)
        f.show_numbers = self.show_numbers and cell >= 64
        paint_scene(p, geom, f, self.mode, time.perf_counter(), None, None, {"ghost": False})
        if self.path:
            pts = [geom.rect(s).center() for s in self.path if geom.rect(s) is not None]
            p.setPen(QPen(T.qc(self.path_color, 0.8), max(2.0, cell * 0.05), Qt.PenStyle.SolidLine,
                          Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            for a, b in zip(pts, pts[1:]):
                p.drawLine(a, b)
        for s, col in self.marks.items():
            r = geom.rect(s)
            if r is not None:
                p.setPen(QPen(QColor(col), 3))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(rr(r.adjusted(-2, -2, 2, 2), cell * 0.14))
        if self.arrow is not None:
            s, a, col = self.arrow
            r = geom.rect(s)
            if r is not None:
                art.arrow(p, r.center(), a, cell * 0.8, max(3.0, cell * 0.07), QColor(col))
        if self.fog is not None:
            for s in range(w.n_states):
                if s not in self.fog:
                    r = geom.rect(s)
                    p.setPen(QPen(QColor(255, 255, 255, 12), 1))
                    p.setBrush(QColor("#060708"))       # clearly darker than any explored floor
                    p.drawPath(rr(r.adjusted(-1, -1, 1, 1), cell * 0.1))
                    p.setPen(QColor(255, 255, 255, 34))
                    p.setFont(T.font(cell * 0.22, 500))
                    p.drawText(r, Qt.AlignmentFlag.AlignCenter, "?")
        if self.dot is not None:
            r, c = w.rc(self.dot)
            if self.mode == "world":
                art.draw_dot(p, geom.point(r, c), cell * 0.6, art.Pose(antenna="greedy"), time.perf_counter())
            else:
                art.draw_dot(p, geom.point(r - 0.3, c - 0.3), cell * 0.3, art.Pose(antenna="greedy"),
                             time.perf_counter())
        for pos, size, pose in ((self.player, 0.5, None),):
            if pos is None:
                continue
            r, c = w.rc(pos)
            pt = geom.point(r, c)
            if pose is not None:
                art.draw_dot(p, pt, cell * size, pose, time.perf_counter())
            else:
                p.setPen(QPen(QColor(T.BG0), 3))
                p.setBrush(QColor(T.AMBER))
                p.drawEllipse(pt, cell * 0.2, cell * 0.2)
                p.setPen(QColor(T.BG0))
                size = cell * 0.13
                f = T.font(size, 700)
                while size > 6 and QFontMetricsF(f).horizontalAdvance("YOU") > cell * 0.32:
                    size -= 0.5
                    f = T.font(size, 700)
                p.setFont(f)
                p.drawText(QRectF(pt.x() - cell * 0.2, pt.y() - cell * 0.2, cell * 0.4, cell * 0.4),
                           Qt.AlignmentFlag.AlignCenter, "YOU")

    def mousePressEvent(self, e):
        g = self._geom
        if g is None:
            return
        w = self._w()
        for s in range(w.n_states):
            r = g.rect(s)
            if r is not None and r.contains(e.position()):
                self.cell_clicked.emit(s)
                return

    def keyPressEvent(self, e):
        k = {Qt.Key.Key_Up: 0, Qt.Key.Key_Right: 1, Qt.Key.Key_Down: 2, Qt.Key.Key_Left: 3,
             Qt.Key.Key_W: 0, Qt.Key.Key_D: 1, Qt.Key.Key_S: 2, Qt.Key.Key_A: 3}.get(e.key())
        if k is not None:
            self.move.emit(k)
        else:
            super().keyPressEvent(e)


def neighbour_dir(w: World, a: int, b: int) -> Optional[int]:
    ra, ca = w.rc(a)
    rb, cb = w.rc(b)
    for act, (dr, dc) in enumerate(DELTA):
        if (ra + dr, ca + dc) == (rb, cb):
            return act
    return None


class Challenge(QWidget):
    """Base: a header with title and goal, a back button, a body, and a score line."""
    key = ""
    title = ""
    goal = ""
    icon = "challenges"
    accent = T.AGENT
    tagline = ""
    scoring = ""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.win = page.win
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        back = Button("All challenges", "chev_left", "ghost", height=28)
        back.clicked.connect(page.show_list)
        lay.addLayout(hbox(back, None))
        t = label(self.title, 22, T.TEXT, 600)
        lay.addWidget(t)
        lay.addWidget(label(self.goal, 13.5, T.TEXT2, wrap=True))
        self.body = QHBoxLayout()
        self.body.setSpacing(18)
        lay.addLayout(self.body, 1)
        self.status = label("", 13.5, T.TEXT, 500, wrap=True)
        self.side = QVBoxLayout()
        self.side.setSpacing(10)

    def side_panel(self) -> QWidget:
        w = QWidget()
        w.setFixedWidth(360)
        w.setLayout(self.side)
        return w

    def best(self) -> Optional[float]:
        return self.win.settings.get("presets").get(f"challenge:{self.key}")

    def record(self, score: float, higher_is_better: bool = True) -> bool:
        presets = dict(self.win.settings.get("presets"))
        k = f"challenge:{self.key}"
        old = presets.get(k)
        better = old is None or (score > old if higher_is_better else score < old)
        if better:
            presets[k] = score
            self.win.settings.set("presets", presets)
        return better

    def start(self):
        pass


# --------------------------------------------------------------------------------------
class YouVsMachine(Challenge):
    key = "you_vs_machine"
    tagline = "Explore a world in the dark, then see what DOT does with the same experience."
    scoring = "Score: your return on the second attempt"
    title = "You vs Machine"
    goal = ("Find the goal in a world you can't see. You only see the cells you've stood on and their neighbours, "
            "just like DOT, which knows nothing until it tries. Arrow keys or click a neighbouring cell. Then DOT "
            "gets exactly the same number of steps of experience you used.")
    accent = T.AMBER

    def __init__(self, page):
        super().__init__(page)
        self.board = Board(420)
        self.board.move.connect(self._move)
        self.board.cell_clicked.connect(self._click)
        self.body.addWidget(self.board, 1)
        self.body.addWidget(self.side_panel())
        self.score_you = label("", 15, T.AMBER, 600)
        self.score_dot = label("", 15, T.AGENT, 600)
        self.side.addWidget(SectionTitle("Score"))
        self.side.addWidget(self.score_you)
        self.side.addWidget(self.score_dot)
        self.side.addWidget(self.status)
        self.again = Button("Try the same world again", "reset", "secondary", height=30)
        self.again.clicked.connect(self._retry)
        self.new = Button("New world", "dice", "ghost", height=30)
        self.new.clicked.connect(self.start)
        self.side.addLayout(hbox(self.again, self.new, None))
        self.side.addStretch(1)

    def start(self):
        self.world = generator.generate("medium", 5, 5, seed=random.randrange(100000))
        self.attempt = 0
        self.history = []
        self._begin()

    def _retry(self):
        self._begin()

    def _begin(self):
        w = self.world
        self.pos = w.start
        self.steps = 0
        self.ret = 0.0
        self.trail = [w.start]
        self.done = False
        self.rng = random.Random(1)
        if self.attempt == 0:
            self.fog = set()
        self._reveal(w.start)
        self.board.world = w
        self.board.sess = None
        self.board.fog = self.fog
        self.board.player = self.pos
        self.board.dot = None
        self.board.path = self.trail
        self.board.path_color = T.AMBER
        self.score_you.setText(f"You: attempt {self.attempt + 1}")
        self.score_dot.setText("DOT: waiting for you")
        self.status.setText("Your move. The goal is somewhere in the dark.")
        self.board.setFocus()
        self.board.update()

    def _reveal(self, s):
        w = self.world
        self.fog.add(s)
        r, c = w.rc(s)
        for dr, dc in DELTA:
            if w.inside(r + dr, c + dc):
                self.fog.add(w.index(r + dr, c + dc))

    def _click(self, s):
        d = neighbour_dir(self.world, self.pos, s)
        if d is not None:
            self._move(d)

    def _move(self, a):
        if self.done:
            return
        w = self.world
        s2, r, ev, term, moved = w.sample(self.pos, a, self.rng)
        self.steps += 1
        self.ret += r
        self.pos = s2
        self.trail.append(s2)
        self._reveal(s2)
        self.board.player = s2
        self.score_you.setText(f"You: {self.steps} steps · return {self.ret:+.2f}")
        if term or self.steps >= w.dynamics.max_steps:
            self.done = True
            self._finish(ev)
        elif ev == "bump":
            self.status.setText("Bump. That cost a little.")
        self.board.update()

    def _finish(self, ev):
        w = self.world
        self.attempt += 1
        you_ok = ev == "goal"
        self.history.append((self.steps, self.ret, you_ok))
        total_steps = sum(h[0] for h in self.history)
        sess = Session(w.copy(), "qlearning", Params(alpha=0.5, epsilon=0.3, epsilon_decay=1.0, epsilon_min=0.3),
                       seed=7, history_limit=1)
        sess.run(steps=total_steps)
        g_ret, g_ok = sess.greedy_check()
        opt, _ = sess.optimal_return()
        firsts = [e for e in sess.episodes if e.success]
        self.board.fog = None
        rng = random.Random(3)
        _, _, _, path = planning.greedy_rollout(w, sess.agent.q, rng)
        self.board.path = path
        self.board.path_color = T.AGENT
        self.board.dot = path[-1] if path else w.start
        you = f"You: {'reached the goal' if you_ok else ('fell in lava' if ev == 'lava' else 'ran out of steps')} " \
              f"in {self.steps} steps, return {self.ret:+.2f}"
        dot = (f"DOT, after the same {total_steps} steps of experience: its best route now "
               f"{'reaches' if g_ok else 'does not reach'} the goal, return {g_ret:+.2f}. "
               f"(Best possible: {opt:+.2f}.)")
        self.score_you.setText(you)
        self.score_dot.setText(dot)
        if self.attempt == 1:
            msg = ("First attempt: you had to explore, like DOT. Now try again: you remember the map. "
                   "DOT will get your total experience from both attempts.")
        else:
            beat = self.ret > g_ret + 1e-9
            msg = ("You beat DOT: people generalise from very little experience." if beat else
                   "DOT matched or beat you with the same experience. It never forgets a cell it has tried.")
            if self.record(self.ret):
                msg += " New personal best."
        self.status.setText(msg + " The cyan line is DOT's greedy route.")
        self.board.update()


# --------------------------------------------------------------------------------------
class PredictAgent(Challenge):
    key = "predict"
    tagline = "Read its Q-values and call its next move, or the sign of its next update."
    scoring = "Score: correct answers out of 10"
    title = "Predict the Agent"
    goal = ("Ten questions about a learner in the middle of training. Look at its Q-values and predict what "
            "happens next: which way it moves, or whether the value it updates goes up or down.")
    accent = T.VIOLET

    def __init__(self, page):
        super().__init__(page)
        self.board = Board(420)
        self.board.mode = "q"
        self.body.addWidget(self.board, 1)
        self.body.addWidget(self.side_panel())
        self.q_label = label("", 16, T.TEXT, 600, wrap=True)
        self.side.addWidget(self.q_label)
        self.btns = QGridLayout()
        self.side.addLayout(self.btns)
        self.side.addWidget(self.status)
        self.score = label("", 14, T.VIOLET, 600)
        self.side.addWidget(self.score)
        self.next_btn = Button("Next question", "chev_right", "secondary", height=30)
        self.next_btn.clicked.connect(self._next)
        self.side.addLayout(hbox(self.next_btn, None))
        self.side.addStretch(1)

    def start(self):
        exp = X.get(random.choice(["first_steps", "break_route", "moving_goal", "cliff_walking"]))
        self.sess = exp.make_session(seed=random.randrange(1000))
        self.sess.params.epsilon_decay = 0.98
        self.sess.run(episodes=random.randint(8, 20))
        self.board.sess = self.sess
        self.n = 0
        self.right = 0
        self._next()

    def _clear_btns(self):
        while self.btns.count():
            it = self.btns.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

    def _next(self):
        if self.n >= 10:
            self.q_label.setText(f"Done: {self.right}/10.")
            best = self.record(self.right)
            self.status.setText("Next actions are mostly predictable from the arrows, apart from exploration. "
                                "TD signs need you to compare Q with r + γ·max Q(s′)." + (" New best!" if best else ""))
            self._clear_btns()
            return
        s = self.sess
        # advance to a state where something interesting can be asked
        for _ in range(random.randint(1, 6)):
            if s.pos is None:
                s.step()
            s.step()
        if s.pos is None:
            s.step()
        self.board.dot = s.shown_pos
        self.board.arrow = None
        self.kind = "action" if self.n % 2 == 0 else "td"
        self._clear_btns()
        self.status.setText("")
        self.next_btn.setEnabled(False)
        st = s.shown_pos
        if self.kind == "action":
            legal = s.world.legal_actions(st)
            self.q_label.setText(f"Question {self.n + 1}: where does DOT go next? (ε = {s.agent.epsilon:.2f})")
            for i, a in enumerate(ACTIONS):
                b = Button(f"{ARROWS[a]}  {NAMES[a].capitalize()}", None, "secondary", height=34)
                b.setEnabled(a in legal)
                b.clicked.connect(lambda _=False, a=a: self._answer_action(a))
                self.btns.addWidget(b, i // 2, i % 2)
        else:
            self.q_label.setText(f"Question {self.n + 1}: DOT is about to step. Will the value of the action it "
                                 "takes go up or down?")
            for i, (t, v) in enumerate((("Up", 1), ("Down", -1), ("Stay the same", 0))):
                b = Button(t, None, "secondary", height=34)
                b.clicked.connect(lambda _=False, v=v: self._answer_td(v))
                self.btns.addWidget(b, 0, i)
        self.board.update()

    def _answer_action(self, guess):
        s = self.sess
        st = s.shown_pos
        legal = s.world.legal_actions(st)
        probs = egreedy_probs(s.agent.q(st), legal, s.agent.epsilon)
        rec = s.step()
        a = rec.a if rec is not None else guess
        ok = guess == a
        self.right += ok
        self.n += 1
        self.board.arrow = (st, a, T.MINT if ok else T.CORAL)
        why = ("explored: a random action" if rec is not None and rec.explored else "exploited its best estimate")
        self.status.setText(f"{'Right' if ok else 'Not this time'}: it went {NAMES[a]} ({why}). Your pick had a "
                            f"{probs[guess]:.0%} chance.")
        self._after()

    def _answer_td(self, guess):
        s = self.sess
        rec = s.step()
        self.n += 1
        if rec is None or rec.u is None:
            self.status.setText("Nothing was updated on that step (an episode ended). Free point.")
            self.right += 1
            self._after()
            return
        d = rec.u.q_new - rec.u.q_old
        truth = 0 if abs(d) < 1e-9 else (1 if d > 0 else -1)
        ok = guess == truth
        self.right += ok
        self.board.arrow = (rec.s, rec.a, T.MINT if ok else T.CORAL)
        self.status.setText(f"{'Right' if ok else 'No'}: Q({NAMES[rec.a]}) went from {rec.u.q_old:+.3f} to "
                            f"{rec.u.q_new:+.3f}. Target {rec.u.target:+.3f}, so the TD error was {rec.u.td:+.3f}.")
        self._after()

    def _after(self):
        self.score.setText(f"Score {self.right}/{self.n}")
        self._clear_btns()
        self.next_btn.setEnabled(True)
        self.board.dot = self.sess.shown_pos
        self.board.update()


# --------------------------------------------------------------------------------------
class WorldEditorChallenge(Challenge):
    """Shared: edit a world with a small palette under constraints, then score it headlessly."""
    budget_walls = 6
    budget_lava = 2
    size = 5

    def build_editor(self):
        self.board = Board(420)
        self.board.cell_clicked.connect(self._edit)
        self.body.addWidget(self.board, 1)
        self.body.addWidget(self.side_panel())
        self.tool = Segmented([("wall", "Wall", "wall", ""), ("lava", "Lava", "lava", ""),
                               ("floor", "Erase", "eraser", "")], "wall")
        self.side.addWidget(self.tool)
        self.budget_lbl = label("", 12.5, T.TEXT3, wrap=True)
        self.side.addWidget(self.budget_lbl)

    def _count(self, kind):
        return sum(1 for c in self.world.cells if c.kind == kind)

    def _edit(self, s):
        w = self.world
        kind = self.tool.current
        if w.kind(s) == kind:
            kind = FLOOR
        if kind == WALL and self._count(WALL) >= self.budget_walls + self.base_walls:
            self.status.setText(f"Wall budget used up ({self.budget_walls}). Erase one first.")
            return
        if kind == LAVA and self._count(LAVA) >= self.budget_lava + self.base_lava:
            self.status.setText(f"Lava budget used up ({self.budget_lava}).")
            return
        if w.kind(s) == GOAL:
            self.status.setText("The goal stays where it is.")
            return
        try:
            w.set_cell(s, kind)
        except WorldError as e:
            self.status.setText(str(e))
            return
        if not w.solvable():
            w.set_cell(s, FLOOR)
            self.status.setText("That would make the goal unreachable, which isn't allowed.")
            return
        self.status.setText("")
        self._update_budget()
        self.board.update()

    def _update_budget(self):
        self.budget_lbl.setText(f"Walls {self._count(WALL) - self.base_walls}/{self.budget_walls} · "
                                f"Lava {self._count(LAVA) - self.base_lava}/{self.budget_lava}. "
                                "The goal must stay reachable.")


class HardestWorld(WorldEditorChallenge):
    key = "hardest"
    tagline = "Build a 5×5 maze that takes Q-learning as long as possible to master."
    scoring = "Score: episodes to optimal, mean of 8 seeds"
    title = "Hardest World"
    goal = ("Design the 5×5 world that takes Q-learning the longest to master. Six walls, two lava tiles, and the "
            "goal must stay reachable. Scored by the average number of episodes over 8 seeds until the greedy "
            "policy is optimal five episodes in a row.")
    accent = T.CORAL

    def __init__(self, page):
        super().__init__(page)
        self.build_editor()
        self.test = Button("Test my world", "play", "primary", height=32)
        self.test.clicked.connect(self._score)
        self.reset_b = Button("Clear", "reset", "ghost", height=32)
        self.reset_b.clicked.connect(self.start)
        self.side.addLayout(hbox(self.test, self.reset_b, None))
        self.side.addWidget(self.status)
        self.result = label("", 15, T.CORAL, 600, wrap=True)
        self.side.addWidget(self.result)
        self.side.addStretch(1)

    def start(self):
        self.world = World.parse("S . . . .\n. . . . .\n. . . . .\n. . . . .\n. . . . G", name="Your world")
        self.base_walls = self.base_lava = 0
        self.board.world = self.world
        self.board.sess = None
        self.result.setText(f"Best so far: {self.best():.1f} episodes" if self.best() else "")
        self._update_budget()
        self.board.update()

    def _score(self):
        eps = []
        for seed in range(8):
            s = Session(self.world.copy(), "qlearning", Params(alpha=0.2, epsilon_decay=0.97), seed=seed,
                        history_limit=1)
            opt, _ = s.optimal_return()
            run = 0
            n = 0
            while n < 600:
                s.run(episodes=1)
                n += 1
                g, ok = s.greedy_check()
                run = run + 1 if (abs(g - opt) < 1e-6 or g > opt) else 0
                if run >= 5:
                    break
            eps.append(n - 4 if run >= 5 else 600)
        score = sum(eps) / len(eps)
        best = self.record(score)
        self.result.setText(f"{score:.1f} episodes on average (seeds: {', '.join(map(str, eps))})."
                            + ("  New record!" if best else f"  Your record: {self.best():.1f}."))
        self.status.setText("Long corridors, dead ends and lava next to the only route slow learning down: "
                            "value has to travel further, and exploration gets punished.")


class Sabotage(WorldEditorChallenge):
    key = "sabotage"
    tagline = "Three walls and one lava tile to throw a trained DOT off its game."
    scoring = "Score: episodes to recover, mean of 6 seeds"
    title = "Sabotage"
    goal = ("DOT has mastered this world. With at most three walls and one lava tile, make it take as long as "
            "possible to adapt, without making the goal unreachable. Scored over 6 seeds: episodes until its "
            "greedy policy is optimal again.")
    accent = T.CORAL
    budget_walls = 3
    budget_lava = 1

    def __init__(self, page):
        super().__init__(page)
        self.build_editor()
        self.test = Button("Sabotage!", "lava", "danger", height=32)
        self.test.clicked.connect(self._score)
        self.reset_b = Button("Undo all", "reset", "ghost", height=32)
        self.reset_b.clicked.connect(self._undo)
        self.side.addLayout(hbox(self.test, self.reset_b, None))
        self.side.addWidget(self.status)
        self.result = label("", 15, T.CORAL, 600, wrap=True)
        self.side.addWidget(self.result)
        self.side.addStretch(1)

    def start(self):
        self.original = generator.generate("easy", 5, 5, seed=random.randrange(100000))
        self.trained = []
        for seed in range(6):
            s = Session(self.original.copy(), "qlearning", Params(alpha=0.3, epsilon_decay=0.95, epsilon_min=0.05),
                        seed=seed, history_limit=1)
            s.run(episodes=120)
            self.trained.append(s)
        self._undo()

    def _undo(self):
        self.world = self.original.copy()
        self.base_walls = self._count(WALL)
        self.base_lava = self._count(LAVA)
        self.board.world = self.world
        self.board.sess = None
        self.board.mode = "world"
        _, _, _, path = planning.greedy_rollout(self.original, self.trained[0].agent.q, random.Random(1))
        self.board.path = path
        self.board.path_color = T.AGENT
        self.result.setText(f"Best so far: {self.best():.1f} episodes" if self.best() else "")
        self.status.setText("The cyan line is DOT's current route.")
        self._update_budget()
        self.board.update()

    def _score(self):
        if self.world.signature() == self.original.signature():
            self.status.setText("Change something first.")
            return
        cells = [s for s in range(self.world.n_states)
                 if self.world.cells[s].kind != self.original.cells[s].kind]
        out = []
        for s0 in self.trained:
            s = s0.branch(s0.episode) if s0.episode in s0.history.snapshots else None
            if s is None:
                s = Session(s0.world.copy(), s0.algo, s0.params.copy(), seed=s0.seed, history_limit=1)
                s.agent.set_state(s0.agent.get_state())
            new = self.world

            def fn(w, new=new, cells=cells):
                for c in sorted(cells, key=lambda c: new.cells[c].kind != FLOOR):
                    w.set_cell(c, new.cells[c].kind)
            try:
                s.edit(fn, "sabotage", cells)
            except WorldError:
                continue
            s.run(episodes=300)
            rep = adaptation_report(s)
            out.append(rep["recovery_episodes"] if rep and rep["recovery_episodes"] else 300)
        score = sum(out) / max(1, len(out))
        best = self.record(score)
        self.result.setText(f"DOT needed {score:.1f} episodes on average to recover ({', '.join(map(str, out))})."
                            + ("  New record!" if best else ""))
        self.status.setText("The nastiest edits block the learned route close to the goal, so the old values "
                            "keep pulling DOT in, and leave the detour long.")


# --------------------------------------------------------------------------------------
class TenPresses(Challenge):
    key = "ten_presses"
    tagline = "Ten pieces of feedback to make an untrained DOT learn faster."
    scoring = "Score: return gained per episode vs no help"
    title = "Ten Presses"
    goal = ("You get ten presses of feedback to help an untrained DOT: good or bad, on the move it just made. Spend "
            "them well. After 25 episodes we compare with an identical DOT that got no help (same seed).")
    accent = T.MINT

    def __init__(self, page):
        super().__init__(page)
        self.board = Board(420)
        self.body.addWidget(self.board, 1)
        self.body.addWidget(self.side_panel())
        self.left = label("", 15, T.MINT, 600)
        self.side.addWidget(self.left)
        self.up = Button("Good move", "thumb_up", "secondary", height=34)
        self.up.clicked.connect(lambda: self._fb(True))
        self.down = Button("Bad move", "thumb_down", "secondary", height=34)
        self.down.clicked.connect(lambda: self._fb(False))
        self.side.addLayout(hbox(self.up, self.down, None))
        self.go = Button("Play", "play", "primary", height=32)
        self.go.clicked.connect(self._toggle)
        self.side.addLayout(hbox(self.go, None))
        self.side.addWidget(self.status)
        self.result = label("", 14, T.TEXT, 500, wrap=True)
        self.side.addWidget(self.result)
        self.side.addStretch(1)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)

    def start(self):
        self.world = World.parse("S . . . .\n. # # # .\n. . . # .\n# # . . .\nG . . # .", name="Ten Presses")
        self.sess = Session(self.world.copy(), "qlearning", Params(alpha=0.2, epsilon_decay=0.9), seed=11,
                            history_limit=5000)
        self.presses = 10
        self.board.sess = self.sess
        self.board.mode = "policy"
        self.left.setText("10 presses left")
        self.result.setText("")
        self.status.setText("Press Play, then judge DOT's moves as it walks. Feedback applies to its latest move.")
        self.timer.stop()
        self.go.setText("Play")
        self.board.update()

    def _toggle(self):
        if self.timer.isActive():
            self.timer.stop()
            self.go.setText("Play")
        else:
            self.timer.start(140)
            self.go.setText("Pause")

    def _tick(self):
        s = self.sess
        if s.episode >= 25:
            self.timer.stop()
            self._finish()
            return
        s.step()
        self.board.dot = s.shown_pos
        self.board.update()

    def _fb(self, good):
        if self.presses <= 0:
            self.status.setText("No presses left.")
            return
        rec = self.sess.feedback(0.5 if good else -0.5)
        if rec is None:
            self.status.setText("DOT hasn't moved yet.")
            return
        self.presses -= 1
        self.left.setText(f"{self.presses} presses left")
        self.status.setText(f"{'Good' if good else 'Bad'}-move feedback applied to its last move.")

    def _finish(self):
        base = Session(self.world.copy(), "qlearning", Params(alpha=0.2, epsilon_decay=0.9), seed=11,
                       history_limit=1)
        base.run(episodes=25)
        a = [e for e in self.sess.episodes if e.outcome != "interrupted"][:25]
        b = base.episodes[:25]
        sa, sb = sum(e.success for e in a), sum(e.success for e in b)
        ra, rb = sum(e.env_ret for e in a) / len(a), sum(e.env_ret for e in b) / len(b)
        ga, _ = self.sess.greedy_check()
        gb, _ = base.greedy_check()
        score = ra - rb
        best = self.record(score)
        self.result.setText(f"Your DOT: {sa}/25 successes, average return {ra:+.3f}, greedy {ga:+.3f}.\n"
                            f"Unhelped DOT: {sb}/25 successes, average return {rb:+.3f}, greedy {gb:+.3f}.\n"
                            f"Your help was worth {score:+.3f} per episode." + ("  New best!" if best else ""))
        self.status.setText("Feedback works best early and on decisions near the start, where it changes many "
                            "later moves. Positive feedback on a wrong turn can teach DOT the wrong habit.")


# --------------------------------------------------------------------------------------
class GuessAlgorithm(Challenge):
    key = "guess_algo"
    tagline = "Watch a mystery learner on the cliff and name its algorithm."
    scoring = "Score: correct out of 3"
    title = "Guess the Algorithm"
    goal = ("A mystery learner trains on the cliff. Watch how it behaves and what its values look like, then "
            "say which algorithm it is. Three rounds.")
    accent = T.VIOLET
    POOL = ["qlearning", "sarsa", "monte_carlo", "random", "dyna_q"]
    TELLS = {
        "qlearning": "Q-learning's values show the cliff-edge route is best, even though exploring along it "
                     "keeps dropping it into lava.",
        "sarsa": "SARSA accounts for its own exploration, so it learns the safer route a row or two away "
                 "from the cliff.",
        "monte_carlo": "Monte Carlo only updates when an episode ends, so values change in bursts along "
                       "whole paths.",
        "random": "The random policy never improves: its values stay at zero and it keeps falling in.",
        "dyna_q": "Dyna-Q plans with a learned model, so value spreads far from where it has been after only "
                  "a few real steps.",
    }

    def __init__(self, page):
        super().__init__(page)
        self.board = Board(420)
        self.board.mode = "values"
        self.body.addWidget(self.board, 1)
        self.body.addWidget(self.side_panel())
        self.info = label("", 13, T.TEXT2, wrap=True)
        self.side.addWidget(self.info)
        self.view = Segmented([("world", "World", None, ""), ("values", "Values", None, ""),
                               ("policy", "Policy", None, ""), ("visits", "Visits", None, "")], "values", small=True)
        self.view.changed.connect(lambda m: (setattr(self.board, "mode", m), self.board.update()))
        self.side.addWidget(self.view)
        self.btns = QGridLayout()
        self.side.addLayout(self.btns)
        self.side.addWidget(self.status)
        self.score = label("", 14, T.VIOLET, 600)
        self.side.addWidget(self.score)
        self.next_btn = Button("Next round", "chev_right", "secondary", height=30)
        self.next_btn.clicked.connect(self._round)
        self.side.addLayout(hbox(self.next_btn, None))
        self.side.addStretch(1)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)

    def start(self):
        self.round = 0
        self.right = 0
        self.order = random.sample(self.POOL, 3)
        self._round()

    def _round(self):
        if self.round >= 3:
            self.status.setText(f"Final score {self.right}/3." + (" New best!" if self.record(self.right) else ""))
            self.next_btn.setEnabled(False)
            return
        algo = self.order[self.round]
        exp = X.get("cliff_walking")
        p = dict(exp.params)
        p.update({"alpha": 0.5, "epsilon": 0.1, "epsilon_decay": 1.0, "epsilon_min": 0.1})
        self.sess = Session(exp.make_world(), algo, Params().copy(**p), seed=random.randrange(1000), history_limit=1)
        self.algo = algo
        self.board.sess = self.sess
        self.info.setText(f"Round {self.round + 1}: the learner trains for 150 episodes. ε = 0.1 for everyone.")
        self.status.setText("")
        self.next_btn.setEnabled(False)
        while self.btns.count():
            it = self.btns.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        for i, k in enumerate(self.POOL):
            b = Button(algo_label(k), None, "secondary", height=32)
            b.clicked.connect(lambda _=False, k=k: self._guess(k))
            self.btns.addWidget(b, i // 2, i % 2)
        self.timer.start(30)

    def _tick(self):
        s = self.sess
        if s.episode >= 150:
            self.timer.stop()
            return
        s.run(steps=40)
        self.board.dot = s.shown_pos
        self.board.update()

    def _guess(self, k):
        self.timer.stop()
        ok = k == self.algo
        self.right += ok
        self.round += 1
        self.status.setText(f"{'Right' if ok else 'It was ' + algo_label(self.algo)}. {self.TELLS[self.algo]}")
        self.score.setText(f"Score {self.right}/{self.round}")
        while self.btns.count():
            it = self.btns.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self.next_btn.setEnabled(True)


# --------------------------------------------------------------------------------------
CHALLENGES = [YouVsMachine, PredictAgent, HardestWorld, TenPresses, Sabotage, GuessAlgorithm]
ICONS = {"you_vs_machine": "robot", "predict": "eye", "hardest": "wall", "ten_presses": "teach",
         "sabotage": "lava", "guess_algo": "search"}


class ChallengeCard(QWidget):
    clicked = pyqtSignal(str)

    def __init__(self, cls, best):
        super().__init__()
        self.cls = cls
        self.best = best
        self.setFixedHeight(150)
        self.setMinimumWidth(300)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hover = False

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mouseReleaseEvent(self, e):
        self.clicked.emit(self.cls.key)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        c = self.cls.accent
        p.setPen(QPen(T.qc(c, 0.5) if self._hover else QColor(T.LINE), 1))
        p.setBrush(QColor(T.BG2))
        p.drawPath(rr(r, 14))
        ic = QRectF(r.left() + 18, r.top() + 18, 40, 40)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(T.qc(c, 0.14))
        p.drawRoundedRect(ic, 10, 10)
        icons.paint(p, ICONS.get(self.cls.key, "challenges"), ic.adjusted(10, 10, -10, -10), QColor(c))
        art.text(p, QRectF(r.left() + 72, r.top() + 18, r.width() - 90, 22), self.cls.title, 16, T.TEXT, 600,
                 mono=False, align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, shadow=False)
        if self.best is not None:
            art.text(p, QRectF(r.left() + 72, r.top() + 40, r.width() - 90, 18), f"Best: {self.best:g}", 11.5, c,
                     600, mono=False, align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, shadow=False)
        p.setFont(T.font(13))
        p.setPen(QColor(T.TEXT2))
        p.drawText(QRectF(r.left() + 18, r.top() + 72, r.width() - 36, 44),
                   Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignTop, self.cls.tagline)
        p.setFont(T.font(11.5, 500))
        p.setPen(QColor(T.TEXT3))
        p.drawText(QRectF(r.left() + 18, r.bottom() - 32, r.width() - 36, 18),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.cls.scoring)


class ChallengesPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        lay.addWidget(self.stack)
        self.list_page = Page("Challenges", "Six short games. Each one makes a single idea stick.")
        grid = QGridLayout()
        grid.setSpacing(14)
        self.cards = []
        for i, cls in enumerate(CHALLENGES):
            best = win.settings.get("presets").get(f"challenge:{cls.key}")
            c = ChallengeCard(cls, best)
            c.clicked.connect(self.open)
            grid.addWidget(c, i // 2, i % 2)
            self.cards.append(c)
        self.list_page.body.addLayout(grid)
        self.list_page.finish()
        self.stack.addWidget(self.list_page)
        self.games = {}

    def show_list(self):
        for c in self.cards:
            c.best = self.win.settings.get("presets").get(f"challenge:{c.cls.key}")
            c.update()
        self.stack.setCurrentWidget(self.list_page)

    def open(self, key):
        if key not in self.games:
            cls = next(c for c in CHALLENGES if c.key == key)
            holder = QWidget()
            h = QVBoxLayout(holder)
            h.setContentsMargins(36, 24, 36, 24)
            g = cls(self)
            h.addWidget(g)
            self.games[key] = (holder, g)
            self.stack.addWidget(holder)
        holder, g = self.games[key]
        self.stack.setCurrentWidget(holder)
        g.start()

    def snapshot_setup(self, parts):
        if parts:
            self.open(parts[0])
