"""The bottom control bar and the history timeline."""

from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal, QTimer
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen, QAction
from PyQt6.QtWidgets import QHBoxLayout, QMenu, QMessageBox, QSizePolicy, QVBoxLayout, QWidget

from . import art, icons
from . import theme as T
from .controller import SPEED_LABELS, SPEEDS, Controller
from .widgets import Button, Chip, IconButton, Slider, label


class Timeline(QWidget):
    """Scrub through recorded history. The bright head is live; the white cursor is a review."""

    def __init__(self, ctl: Controller, parent=None):
        super().__init__(parent)
        self.ctl = ctl
        self.setFixedHeight(34)
        self.setMouseTracking(True)
        self.hover = None
        self._drag = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Drag to travel back through training history. Double-click to return to live.")
        self._cache_key = None
        self._spark = []

    def _range(self):
        h = self.ctl.session.history
        lo, hi = self.ctl.reviewer.available()
        return lo, max(hi, lo)

    def _x(self, i, lo, hi):
        r = self._track()
        if hi <= lo:
            return r.right()
        return r.left() + r.width() * (i - lo) / (hi - lo)

    def _track(self):
        return QRectF(8, 6, self.width() - 16, self.height() - 12)

    def _sparkline(self, lo, hi):
        sess = self.ctl.session
        key = (len(sess.episodes), lo, hi, self.width())
        if key == self._cache_key:
            return self._spark
        pts = []
        eps = [e for e in sess.episodes if e.start_event >= lo and e.outcome != "interrupted"]
        if eps:
            stride = max(1, len(eps) // 400)
            vals = [e.env_ret for e in eps]
            mn, mx = min(vals), max(vals)
            span = (mx - mn) or 1.0
            for e in eps[::stride]:
                pts.append((e.start_event, (e.env_ret - mn) / span, e.success))
        self._cache_key = key
        self._spark = pts
        return pts

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self._track()
        p.setPen(QPen(QColor(T.LINE), 1))
        p.setBrush(QColor(T.BG2))
        p.drawRoundedRect(r, 7, 7)
        lo, hi = self._range()
        sess = self.ctl.session
        if hi <= lo or not sess.history.records:
            p.setPen(QColor(T.TEXT4))
            p.setFont(T.font(11))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, "Training history appears here")
            return
        # sparkline of returns
        pts = self._sparkline(lo, hi)
        if len(pts) > 1:
            path = QPainterPath()
            for k, (ev, v, ok) in enumerate(pts):
                x = self._x(ev, lo, hi)
                y = r.bottom() - 4 - v * (r.height() - 8)
                path.moveTo(x, y) if k == 0 else path.lineTo(x, y)
            p.setPen(QPen(T.qc(T.AGENT, 0.45), 1.3))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
        # edits
        for ch in sess.changes:
            if lo <= ch["i"] <= hi:
                x = self._x(ch["i"], lo, hi)
                p.setPen(QPen(QColor(T.AMBER), 2))
                p.drawLine(QPointF(x, r.top() + 2), QPointF(x, r.bottom() - 2))
        # live head / review cursor
        if self.ctl.review is not None:
            x = self._x(self.ctl.review, lo, hi)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.qc(T.VIOLET, 0.18))
            p.drawRoundedRect(QRectF(x, r.top(), r.right() - x, r.height()), 6, 6)
            p.setPen(QPen(QColor(T.WHITE), 2))
            p.drawLine(QPointF(x, r.top() - 2), QPointF(x, r.bottom() + 2))
            p.setBrush(QColor(T.WHITE))
            p.drawEllipse(QPointF(x, r.top() - 1), 3.5, 3.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(T.AGENT))
        p.drawEllipse(QPointF(r.right() - 1, r.center().y()), 3, 3)
        if self.hover is not None:
            x = self._x(self.hover, lo, hi)
            p.setPen(QPen(T.qc(T.WHITE, 0.3), 1))
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))

    def _i_at(self, x):
        lo, hi = self._range()
        r = self._track()
        t = (x - r.left()) / max(1.0, r.width())
        return int(round(lo + max(0.0, min(1.0, t)) * (hi - lo)))

    def mousePressEvent(self, e):
        self._drag = True
        self.ctl.review_seek(self._i_at(e.position().x()))

    def mouseMoveEvent(self, e):
        i = self._i_at(e.position().x())
        self.hover = i
        rec = self.ctl.session.history.get(i)
        if rec is not None:
            self.setToolTip(f"Event {i} · episode {rec.ep}" + (f" · t {rec.t}" if rec.kind == "step" else f" · {rec.kind}")
                            + ("\nDouble-click to return to live." if self.ctl.review is not None else ""))
        if self._drag:
            self.ctl.review_seek(i)
        self.update()

    def mouseReleaseEvent(self, e):
        self._drag = False

    def mouseDoubleClickEvent(self, e):
        self.ctl.go_live()

    def leaveEvent(self, e):
        self.hover = None
        self.update()


class ControlBar(QWidget):
    branch_requested = pyqtSignal()

    def __init__(self, ctl: Controller, parent=None):
        super().__init__(parent)
        self.ctl = ctl
        self.setFixedHeight(100)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 8, 16, 10)
        root.setSpacing(6)
        self.timeline = Timeline(ctl)
        root.addWidget(self.timeline)
        row = QHBoxLayout()
        row.setSpacing(6)
        root.addLayout(row)
        self.b_reset_ep = IconButton("reset", "Reset episode: DOT goes back to the start, learned values stay", 36,
                                     shortcut="R")
        self.b_back = IconButton("step_back", "Step backward through recorded history", 36, shortcut="←")
        self.b_play = PlayButton()
        self.b_step = IconButton("step", "Single step: one transition and its update", 36, shortcut="→ / .")
        self.b_episode = IconButton("episode", "Run to the end of this episode, fast", 36, shortcut="E")
        for b in (self.b_reset_ep, self.b_back, self.b_play, self.b_step, self.b_episode):
            row.addWidget(b)
        self.b_reset_ep.clicked.connect(ctl.reset_episode)
        self.b_back.clicked.connect(ctl.step_back)
        self.b_play.clicked.connect(ctl.toggle)
        self.b_step.clicked.connect(ctl.step_once)
        self.b_episode.clicked.connect(ctl.run_episode)
        row.addSpacing(12)
        self.speed = Slider(0, len(SPEEDS) - 1, ctl.speed_i, 1, width=110)
        self.speed.setToolTip("Simulation speed (transitions per second). Above 15/s steps are no longer animated; "
                              "the views show the newest state.")
        self.speed.changed.connect(lambda v: ctl.set_speed(int(round(v))))
        row.addWidget(self.speed)
        self.speed_lab = label("", 12, T.TEXT, 500, mono=True)
        self.speed_lab.setFixedWidth(52)
        row.addWidget(self.speed_lab)
        row.addSpacing(6)
        self.b_train = Button("Train 100", "ffwd", "secondary", tip="Run 100 episodes as fast as possible", height=32)
        self.b_train.clicked.connect(self._train_menu)
        row.addWidget(self.b_train)
        row.addSpacing(10)
        self.counter = label("", 11.5, T.TEXT2, 500, mono=True)
        self.counter.setMinimumWidth(216)
        row.addWidget(self.counter)
        row.addStretch(1)
        self.review_chip = Chip("REVIEWING HISTORY", T.VIOLET, dot=True)
        row.addWidget(self.review_chip)
        self.b_live = Button("Back to live", None, "secondary", height=30, tip="Leave the history review")
        self.b_live.clicked.connect(ctl.go_live)
        self.b_restore = Button("Restore here", "rewind", "ghost", height=30,
                                tip="Rewind the live experiment to the start of this episode (later history is discarded)")
        self.b_restore.clicked.connect(self._restore)
        self.b_branch = Button("Branch", "branch", "ghost", height=30,
                               tip="Fork a new experiment from this point and change a parameter")
        self.b_branch.clicked.connect(self.branch_requested.emit)
        for b in (self.b_live, self.b_restore, self.b_branch):
            row.addWidget(b)
        row.addSpacing(8)
        # Human Teacher: reward or punish DOT's last action (same as + / - or the keypad's page buttons in Teach)
        self.b_punish = IconButton("thumb_down", "Punish DOT's last move (human feedback)", 36, shortcut="-",
                                   accent=T.CORAL)
        self.b_punish.clicked.connect(lambda: ctl.feedback(False))
        self.b_reward = IconButton("thumb_up", "Reward DOT's last move (human feedback)", 36, shortcut="+",
                                   accent=T.MINT)
        self.b_reward.clicked.connect(lambda: ctl.feedback(True))
        row.addWidget(self.b_punish)
        row.addWidget(self.b_reward)
        row.addSpacing(8)
        self.b_freeze = IconButton("freeze", "Freeze learning: act greedily, update nothing", 36, checkable=True,
                                   shortcut="F", accent=T.AGENT)
        self.b_freeze.toggled.connect(ctl.set_frozen)
        row.addWidget(self.b_freeze)
        self.b_reset = IconButton("reset_all", "Reset…", 36)
        self.b_reset.clicked.connect(self._reset_menu)
        row.addWidget(self.b_reset)
        ctl.changed.connect(self._sync)
        self._sync()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._live_update)
        self._timer.start(120)

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(T.BG1))
        p.setPen(QPen(QColor(T.LINE), 1))
        p.drawLine(0, 0, self.width(), 0)

    COMPACT_BELOW = 1060

    def resizeEvent(self, e):
        super().resizeEvent(e)
        compact = self.width() < self.COMPACT_BELOW
        if compact == getattr(self, "_compact", None):
            return
        self._compact = compact
        # narrow windows (1366×768): icon-only history buttons and a shorter counter
        for b, text in ((self.b_branch, "Branch"), (self.b_restore, "Restore here")):
            b.setText("" if compact else text)
            b.updateGeometry()
        self.b_live.setText("Live" if compact else "Back to live")
        self.b_live.updateGeometry()
        self.counter.setMinimumWidth(120 if compact else 216)
        self._counter()

    def _live_update(self):
        if self.ctl.playing:
            self.timeline.update()
            self._counter()

    def _counter(self):
        s = self.ctl.session
        if self.ctl.review is not None and self.ctl._review_state is not None:
            st = self.ctl._review_state
            rec = st.record
            self.counter.setText(f"EVENT {st.i:,} · EP {rec.ep} · t {rec.t}")
        elif s.agent.model_based and s.planning:
            self.counter.setText(f"SWEEP {s.agent.sweeps} · max|ΔV| {s.agent.last_delta:.1e}")
        elif getattr(self, "_compact", False):
            self.counter.setText(f"EP {s.episode:,} · t {s.t if s.pos is not None else 0}")
            self.counter.setToolTip(f"{s.steps:,} steps in total")
        else:
            self.counter.setText(f"EP {s.episode:,} · t {s.t if s.pos is not None else 0} · {s.steps:,} steps")

    def _sync(self, what: str = ""):
        ctl = self.ctl
        self.b_play.playing = ctl.playing
        self.b_play.update()
        self.speed.set_value(ctl.speed_i)
        if ctl.capped:
            self.speed_lab.setText(f"{ctl.speed:g}/s")
            self.speed_lab.setStyleSheet(f"color: {T.AMBER}; background: transparent;")
            self.speed_lab.setToolTip(f"{SPEED_LABELS[ctl.speed_i]} chosen; slowed to {ctl.speed:g}/s while the keypad "
                                      "shows DOT, so each move is smooth there. Change it in Settings → Keypad pace, "
                                      "or pick 30/s or more for fast training.")
        else:
            self.speed_lab.setText(SPEED_LABELS[ctl.speed_i])
            self.speed_lab.setStyleSheet(f"color: {T.TEXT}; background: transparent;")
            self.speed_lab.setToolTip("")
        reviewing = ctl.review is not None
        for w in (self.review_chip, self.b_live, self.b_restore):
            w.setVisible(reviewing)
        for w in (self.b_punish, self.b_reward):
            w.setVisible(not reviewing)
        self.b_freeze.blockSignals(True)
        self.b_freeze.setChecked(ctl.frozen)
        self.b_freeze.blockSignals(False)
        self._counter()
        self.timeline.update()

    def _train_menu(self):
        m = QMenu(self)
        for n in (10, 100, 500, 1000, 5000, 10000):
            a = m.addAction(f"Train {n:,} episodes")
            a.triggered.connect(lambda _=False, n=n: self.ctl.train(episodes=n))
        m.addSeparator()
        for n in (1000, 10000):
            a = m.addAction(f"Train {n:,} steps")
            a.triggered.connect(lambda _=False, n=n: self.ctl.train(steps=n))
        m.exec(self.b_train.mapToGlobal(self.b_train.rect().topLeft()) - QPointF(0, m.sizeHint().height()).toPoint())

    def _reset_menu(self):
        m = QMenu(self)
        a1 = m.addAction(icons.icon("reset", 16, T.TEXT2), "Reset episode — DOT back to start, values kept")
        a1.triggered.connect(self.ctl.reset_episode)
        a2 = m.addAction(icons.icon("reset_all", 16, T.CORAL), "Reset learning — forget all values and history…")
        a2.triggered.connect(self._confirm_reset_learning)
        a3 = m.addAction(icons.icon("map", 16, T.TEXT2), "Reset world — back to this experiment's original map…")
        a3.triggered.connect(self._confirm_reset_world)
        m.exec(self.b_reset.mapToGlobal(self.b_reset.rect().topLeft()) - QPointF(220, m.sizeHint().height()).toPoint())

    def _confirm(self, title, text) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(text)
        box.setStandardButtons(QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Yes)
        box.button(QMessageBox.StandardButton.Yes).setText("Reset")
        return box.exec() == QMessageBox.StandardButton.Yes

    def _confirm_reset_learning(self):
        if self._confirm("Reset learning?", "DOT forgets every learned value, statistic and the recorded history. "
                                            "The world stays as it is. Save first if you want to keep this run."):
            self.ctl.reset_learning()

    def _confirm_reset_world(self):
        win = self.window()
        if hasattr(win, "reset_world") and self._confirm(
                "Reset the world?", "The map goes back to how this experiment started. This is recorded as an edit, "
                                    "so you can undo it (Ctrl+Z), and learned values are kept."):
            win.reset_world()

    def _restore(self):
        if self._confirm("Restore to this point?", "The live experiment rewinds to the start of the reviewed episode. "
                                                   "Everything after it is discarded. (Branch instead to keep both.)"):
            self.ctl.restore_here()


class PlayButton(IconButton):
    def __init__(self):
        super().__init__("play", "Play / pause", 44, shortcut="Space", icon_size=20)
        self.playing = False

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(2, 2, 40, 40)
        h = self.hover.value
        col = QColor(T.AGENT)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col.lighter(int(100 + 10 * h)))
        p.drawEllipse(r)
        sc = 1 - 0.06 * self.press.value
        icons.paint(p, "pause" if self.playing else "play",
                    QRectF(r.center().x() - 9 * sc + (0 if self.playing else 1.5), r.center().y() - 9 * sc, 18 * sc, 18 * sc),
                    "#061113")
