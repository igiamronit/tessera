"""The first-run tour: five short cards. Skippable, and available again from Settings or Ctrl+K."""

from __future__ import annotations

import math
import time

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import QWidget

from ..core.world import World
from . import art
from . import theme as T
from .widgets import Button, rr

CARDS = [
    ("Meet DOT",
     "DOT is a small cat that knows nothing about its world. It learns only from what happens when it "
     "tries things: rewards for good outcomes, penalties for bad ones. That's reinforcement learning."),
    ("A world of cells",
     "DOT lives on a grid. It wants the crystal goal, must avoid lava, can't walk through walls, and pays a "
     "little for every step. You can change any cell at any time, even while it learns."),
    ("Watch it think",
     "Switch views to see inside DOT: how valuable it thinks each cell is, which way it would go, where it "
     "explores, and how surprised it was. Its collar turns amber when it tries something new and cyan when it "
     "trusts what it knows. Every number is the real one, updated live."),
    ("Your keypad is its world",
     "Connect the MX Keypad and its nine keys become DOT's 3×3 world. Tap a key to drop a wall in DOT's path. "
     "Hold ◀ to switch between Train, Edit, Teach and Inspect. No keypad? Everything works on screen."),
    ("Start with an experiment",
     "\"Break Its Favourite Route\" takes two minutes: let DOT learn a route, block it, and watch it adapt "
     "without starting over."),
]


class Onboarding(QWidget):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.i = 0
        self.t0 = time.perf_counter()
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.back = Button("Back", None, "ghost", self, height=32)
        self.back.clicked.connect(lambda: self._go(-1))
        self.next = Button("Next", "chev_right", "primary", self, height=32)
        self.next.clicked.connect(lambda: self._go(1))
        self.skip = Button("Skip tour", None, "ghost", self, height=32)
        self.skip.clicked.connect(self._finish)
        self.free = Button("Explore on my own", None, "secondary", self, height=32)
        self.free.clicked.connect(self._finish)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update)
        if not T.setting("reduced_motion"):
            self.timer.start(33)
        self.world = World.parse(". G .\nS # +\nm L .", name="tour")

    def popup(self):
        self.setGeometry(self.win.rect())
        self._layout()
        self.show()
        self.raise_()
        self.next.setFocus()

    def _card(self) -> QRectF:
        w, h = min(720, self.width() - 80), 420
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    def _layout(self):
        c = self._card()
        y = int(c.bottom() - 52)
        self.next.adjustSize()
        self.next.move(int(c.right() - 24 - self.next.width()), y)
        self.back.adjustSize()
        self.back.move(int(c.right() - 32 - self.next.width() - self.back.width()), y)
        self.skip.adjustSize()
        self.skip.move(int(c.left() + 20), y)
        self.free.adjustSize()
        self.free.move(int(c.right() - 32 - self.next.width() - self.free.width()), y)
        last = self.i == len(CARDS) - 1
        self.next.setText("Open the experiment" if last else "Next")
        self.next.set_icon("play" if last else "chev_right")
        self.next.adjustSize()
        self.next.move(int(c.right() - 24 - self.next.width()), y)
        self.free.setVisible(last)
        self.back.setVisible(self.i > 0 and not last)
        self.free.move(int(c.right() - 32 - self.next.width() - self.free.width()), y)

    def resizeEvent(self, e):
        self._layout()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self._finish()
        elif e.key() in (Qt.Key.Key_Right, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._go(1)
        elif e.key() == Qt.Key.Key_Left:
            self._go(-1)

    def _go(self, d):
        if self.i == len(CARDS) - 1 and d > 0:
            from ..core import experiments as X
            self._finish()
            self.win.open_experiment(X.get("break_route"))
            return
        self.i = max(0, min(len(CARDS) - 1, self.i + d))
        self.t0 = time.perf_counter()
        self._layout()
        self.update()

    def _finish(self):
        self.win.settings.set("first_run_done", True)
        self.timer.stop()
        self.close()

    def mousePressEvent(self, e):
        if not self._card().contains(e.position()):
            self._finish()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(0, 0, 0, 170))
        c = self._card()
        p.setPen(QPen(QColor(T.LINE2), 1))
        p.setBrush(QColor(T.BG1))
        p.drawPath(rr(c, 18))
        t = time.perf_counter()
        title, text = CARDS[self.i]
        art_r = QRectF(c.left() + 28, c.top() + 28, 250, c.height() - 110)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(T.BG0))
        p.drawPath(rr(art_r, 14))
        self._paint_art(p, art_r, t)
        tx = QRectF(art_r.right() + 28, c.top() + 34, c.right() - art_r.right() - 56, 40)
        p.setPen(QColor(T.TEXT3))
        p.setFont(T.font(11, 600, spacing=1.0))
        p.drawText(tx, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, f"{self.i + 1} / {len(CARDS)}")
        p.setPen(QColor(T.TEXT))
        p.setFont(T.font(24, 600))
        p.drawText(QRectF(tx.left(), tx.top() + 22, tx.width(), 40), Qt.AlignmentFlag.AlignLeft, title)
        p.setPen(QColor(T.TEXT2))
        p.setFont(T.font(14.5))
        p.drawText(QRectF(tx.left(), tx.top() + 72, tx.width(), art_r.bottom() - tx.top() - 72),
                   Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignTop, text)
        # progress dots
        for k in range(len(CARDS)):
            on = k == self.i
            p.setBrush(QColor(T.AGENT if on else T.LINE2))
            w = 18 if on else 6
            x = c.center().x() - (len(CARDS) * 12 + 12) / 2 + k * 12 + (0 if k <= self.i else 12)
            p.drawRoundedRect(QRectF(x, c.bottom() - 70, w, 6), 3, 3)

    def _paint_art(self, p, r, t):
        moving = not T.setting("reduced_motion")
        cx, cy = r.center().x(), r.center().y()
        if self.i == 0:
            bob = 0.04 * math.sin(t * 2.2) if moving else 0.0
            blink = 1.0 if moving and (t % 3.6) < 0.12 else 0.0
            look = (math.sin(t * 0.7) * 0.6, 0.0) if moving else (0.0, 0.0)
            # looks around, flicks an ear now and then, and every few seconds a happy little wiggle
            happy = moving and 3.8 < t % 6.0 < 5.2
            ear_ph = t % 2.7
            ear = math.sin(ear_ph / 0.28 * math.pi) * (1 if int(t / 2.7) % 2 else -1) if moving and ear_ph < 0.28 else 0.0
            tail = (math.sin(t * 11) if happy else math.sin(t * 1.8) * 0.7) if moving else 0.3
            art.draw_dot(p, QPointF(cx, cy), 130, art.Pose(look=(0.0, 0.0) if happy else look, blink=blink,
                                                          bob=bob + (abs(math.sin(t * 9)) * 0.05 if happy else 0.0),
                                                          tilt=math.sin(t * 9) * 5 if happy else 0.0,
                                                          antenna="greedy", mood="happy" if happy else "neutral",
                                                          tail=tail, ear=ear), t)
        elif self.i in (1, 2, 4):
            from .scene import WorldGeom, paint_scene, session_frame
            from ..core.agents import Params
            from ..core.session import Session
            w = self.world
            sess = getattr(self, "_sess", None)
            if sess is None:
                sess = self._sess = Session(w.copy(), "qlearning", Params(alpha=0.5, epsilon_decay=0.9), seed=2,
                                            history_limit=1)
                sess.run(episodes=40)
            cell = (min(r.width(), r.height()) - 40) / 3
            geom = WorldGeom(sess.world, cx - (cell * 3 + 8) / 2, cy - (cell * 3 + 8) / 2, cell - 1, 4)
            mode = {1: "world", 2: ("values", "policy", "q")[int(t / 2.5) % 3] if moving else "values",
                    4: "paths"}[self.i]
            f = session_frame(sess)
            f.show_numbers = True
            paint_scene(p, geom, f, mode, t, None, None, {"ghost": False})
            if self.i == 1:
                rr_, cc = sess.world.rc(sess.world.start)
                art.draw_dot(p, geom.point(rr_, cc), cell * 0.6, art.Pose(), t)
        elif self.i == 3:
            from .scene import KeypadGeom
            dev = QRectF(cx - 100, cy - 110, 200, 220)
            p.setPen(QPen(QColor("#30353B"), 1.2))
            p.setBrush(QColor("#1B1E22"))
            p.drawPath(rr(dev, 20))
            pitch, key = 54, 42
            ox, oy = cx - (2 * pitch + key) / 2, dev.top() + 18
            for k in range(9):
                kr = QRectF(ox + (k % 3) * pitch, oy + (k // 3) * pitch, key, key)
                hot = moving and int(t * 1.2) % 9 == k
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor("#2E3338" if not hot else T.AGENT))
                p.drawRoundedRect(kr, 7, 7)
            for j, txt in enumerate(("◀", "▶")):
                br = QRectF(cx - 46 + j * 52, dev.bottom() - 40, 40, 22)
                p.setBrush(QColor("#2E3338"))
                p.drawRoundedRect(br, 11, 11)
                p.setPen(QColor(T.TEXT2))
                p.setFont(T.font(11))
                p.drawText(br, Qt.AlignmentFlag.AlignCenter, txt)
                p.setPen(Qt.PenStyle.NoPen)
