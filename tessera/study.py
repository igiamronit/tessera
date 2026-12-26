"""Midnight Study. Coordinates for the eyes and joints are in the original artwork."""

import math
from functools import lru_cache
from pathlib import Path

from PyQt6.QtCore import QPointF, QRect, QRectF, Qt
from PyQt6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPolygonF

from . import device as D, lockscreen as LS

DATA = Path(__file__).with_name("data")
WALLPAPER = str(DATA / "study.png")
GOODBYE = 1.65
LOOK = .95
IDLE = 1.25
CANVAS = QRectF(0, 0, 1254, 1254)
SCALE = D.PANEL / CANVAS.width()


def ease(t):
    t = max(0., min(1., t))
    return t*t*(3-2*t)


def window(index):
    return QRect(*D.key_origin(index), D.KEY_SIZE, D.KEY_SIZE)


@lru_cache(maxsize=1)
def artwork():
    return LS.load_wallpaper(WALLPAPER), LS.load_wallpaper(str(DATA / "study-wave.png"))


def _writing(p, source, t):
    # Move the writing hand out of the dead strip between keys seven and eight.
    rect = window(6)
    step = int(t*12)
    dx = round(6*math.sin(math.pi*t/IDLE) + 1.6*math.sin(step*2.2))
    dy = round(1.7*math.sin(step*2.7))
    if not t:
        p.drawImage(rect, source, rect.translated(43, 0))
        return
    p.save()
    p.setClipRect(rect.adjusted(14, 0, 0, -42))
    p.translate(45, 394)
    p.scale(1+dx/85, 1+dy/69)
    p.translate(-45, -394)
    p.drawImage(rect.adjusted(0, -6, 10, 0), source, rect.adjusted(0, -6, 10, 0).translated(43, 0))
    p.restore()


def wallpaper():
    original, _ = artwork()
    panel = original.copy()
    p = QPainter(panel)
    _writing(p, original, 0)
    p.end()
    return panel


def _eye(p, x, y, side, dx, dy, blink):
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(x, y)
    p.rotate(-5*side)
    # Lids cover the original downcast eyes. The iris clips at both lids.
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#ca6c32"))
    p.drawEllipse(QRectF(-24, -13, 48, 28))
    lid = QPainterPath(QPointF(-22, 0))
    lid.quadTo(0, -22 if not blink else 9, 22, 0)
    lid.quadTo(0, 21 if not blink else 10, -22, 0)
    if not blink:
        p.setClipPath(lid, Qt.ClipOperation.IntersectClip)
        p.fillPath(lid, QColor("#f7d3ab"))
        iris = QPointF(dx*9-side, dy*4.5)
        for r, color in ((12, "#280f0b"), (9, "#552817"), (6, "#100d16")):
            p.setBrush(QColor(color))
            p.drawEllipse(iris, r, r)
        p.setBrush(QColor("#fff5db"))
        p.drawEllipse(iris+QPointF(-3, -3), 2.6, 2.6)
        p.setClipping(False)
    p.setPen(QPen(QColor("#28100e"), 3))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(lid)
    p.restore()


def _face(p, source, dx, dy, lift, blink=False):
    p.save()
    p.setClipRect(window(4))
    p.scale(SCALE, SCALE)
    p.translate(604+dx*16, 682+dy*9-10*lift)
    p.rotate(dx*5)
    p.translate(-604, -682)
    p.drawImage(CANVAS, source)
    _eye(p, 565, 614, -1, dx, dy, blink)
    _eye(p, 646, 616, 1, dx, dy, blink)
    p.restore()


def _arm(p, pose, elapsed):
    # Elbow pivots up from the desk. The wrist swings with a slight lag.
    lift = ease(elapsed/.24)
    phase = max(0., elapsed-.19)*math.tau*2.15
    swing = math.sin(phase)*ease((1.31-elapsed)/.22)
    p.save()
    p.setClipRect(window(5))
    p.scale(SCALE, SCALE)
    p.translate(978, 932)
    p.rotate(-56*(1-lift) + 4 + 4*swing)
    p.translate(-943, -932)
    p.save()
    p.setClipRect(QRectF(921, 721, 90, 190), Qt.ClipOperation.IntersectClip)
    p.drawImage(CANVAS, pose)
    p.restore()
    p.translate(970, 720)
    p.rotate(13*math.sin(phase-.45)*ease((1.31-elapsed)/.22))
    p.translate(-970, -720)
    # Trace the silhouette so the skyline stays stationary between the fingers.
    contour = [(938,731),(941,696),(919,663),(909,631),(893,601),(900,591),
               (913,593),(939,628),(945,603),(940,528),(948,516),(959,518),
               (966,593),(972,593),(983,510),(995,503),(1005,510),(995,593),
               (1018,526),(1028,522),(1037,530),(1018,609),(1047,566),(1058,564),
               (1065,574),(1028,628),(1015,680),(1001,702),(998,736)]
    mask = QPainterPath()
    mask.addPolygon(QPolygonF([QPointF(x, y) for x, y in contour]))
    p.setClipPath(mask, Qt.ClipOperation.IntersectClip)
    p.drawImage(CANVAS, pose)
    p.restore()


class Study:
    def __init__(self, panel):
        self.panel = panel
        self.count = 0
        self.last = 0.
        self.result = ""
        self.target = self.start = (0., 1.)

    def _gaze(self, t):
        turn = ease((t - (.08 if self.result == "bye" else 0))/.11)
        relax = ease((t-.68)/.24)
        return tuple((a+(b-a)*turn)*(1-relax) + c*relax
                     for a, b, c in zip(self.start, self.target, (0., 1.)))

    def press(self, index, count, result, now):
        # Keep the final glance visible if the OS responds immediately.
        if result == "bye" and self.result == "ok" and now-self.last < .18:
            self.start = self.target
        else:
            self.start = self._gaze(now-self.last)
        self.target = (index%3-1, index//3-1)
        self.count, self.result, self.last = count, result, now

    def delay(self, now):
        duration = {"bye": GOODBYE, "idle": IDLE}.get(self.result, LOOK)
        if not self.result or now-self.last >= duration:
            return None
        if self.result == "idle":
            return 83
        if self.result in ("progress", "ok") and .14 <= now-self.last < .68:
            # No repaint while the eyes hold still. A press restarts the timer.
            return math.ceil(1000*(.68-(now-self.last)))
        return 40

    def render(self, now, layout=None):
        t = now-self.last
        if self.delay(now) is None:
            return layout if self.result == "bye" and layout is not None else self.panel
        frame = self.panel.copy()
        original, pose = artwork()
        p = QPainter(frame)
        try:
            if self.result == "idle":
                _writing(p, original, t)
                if .45 < t < .61:
                    _face(p, original, 0, 0, 0, True)
            elif self.result == "bye" and layout is not None and t >= .19:
                for i in (4, 7, 8):
                    p.drawImage(window(i), pose, window(i))
                _arm(p, pose, t-.19)
                if t > GOODBYE-.22:
                    p.setOpacity(ease((t-GOODBYE+.22)/.22))
                    p.drawImage(0, 0, layout)
            else:
                dx, dy = self._gaze(t)
                lift = ease(t/.12)*(1-ease((t-.68)/.24))
                _face(p, original, dx, dy, lift, t > .89)
                if self.result in ("wrong", "lockout") and t > .23:
                    p.setOpacity(.42*math.sin(math.pi*(t-.23)/(LOOK-.23)))
                    p.fillRect(frame.rect(), QColor("#a01421"))
        finally:
            p.end()
        return frame
