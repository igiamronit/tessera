"""Event Horizon. A time-sampled light field in the LCD's physical coordinates.

The renderer only receives transient launch positions, a count and a completed
attempt's outcome. No authentication, USB, event loop or wall clock here.
"""

from __future__ import annotations

import math
import random

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QRadialGradient

from . import device as D
from .lockscreen import EFFECTS, RESET_AFTER

FRAME_MS = 33
FLIGHT = .39
FINALE = .80
FADE = .32
CENTRE = D.KEY_COUNT // 2
ORIGIN = QPointF(*D.key_origin(CENTRE)) + QPointF(D.KEY_SIZE / 2, D.KEY_SIZE / 2)
# The golden rim in the 480 px artwork is just off the key's centre.
EYE = ORIGIN - QPointF(2, 2)
RIM = 41
PLUS = QPainter.CompositionMode.CompositionMode_Plus
OVER = QPainter.CompositionMode.CompositionMode_SourceOver
BLUE = (28, 93, 255)
VIOLET = (132, 58, 255)
ICE = (148, 227, 255)
GOLD = (255, 155, 60)
WHITE = (255, 251, 224)
RED = (255, 12, 36)


def _ease(t):
    t = min(1., max(0., t))
    return t*t*(3 - 2*t)


def _polar(r, a):
    return QPointF(r*math.cos(a), r*math.sin(a))


def _colour(rgb, opacity):
    return QColor(*rgb, min(255, max(0, round(255*opacity))))


def _light(p, pos, radius, stops):
    g = QRadialGradient(pos, radius)
    for at, rgb, alpha in stops:
        g.setColorAt(at, _colour(rgb, alpha))
    g.setColorAt(1, QColor(0, 0, 0, 0))
    p.fillRect(QRectF(pos.x()-radius, pos.y()-radius, 2*radius, 2*radius), g)


def _flare(p, pos, size, strength, hot, haze):
    _light(p, pos, size, [(0, hot, strength), (.12, hot, .65*strength),
                          (.32, haze, .55*strength), (.6, haze, .18*strength)])
    p.save()
    p.translate(pos)
    p.scale(1.7, .065)
    _light(p, QPointF(), size, [(0, hot, strength), (.4, haze, .32*strength)])
    p.restore()


def _ring(p, radius, width, hot, haze, strength):
    outer = radius + width
    _light(p, EYE, outer, [
        (max(0, radius-width)/outer, haze, 0),
        ((radius-width*.24)/outer, haze, .56*strength),
        ((radius-1.3)/outer, hot, .9*strength),
        (radius/outer, hot, strength),
        ((radius+2)/outer, haze, .64*strength),
    ])


def _dust():
    rng = random.Random(214)
    return [(rng.random()*math.tau, rng.random(), rng.random()) for _ in range(156)]


DUST = _dust()


def _stream(p, offset, t):
    """A decaying spiral. Keep the last few degrees tangent to the photon ring."""
    distance = math.hypot(offset.x(), offset.y())
    strength = 1 - _ease((t-.57)/.43)
    if not distance:
        r = RIM + 33*(1-_ease(t/.78))
        _ring(p, r, 28, ICE, BLUE, strength)
        _ring(p, r+11, 9, VIOLET, BLUE, strength*.45)
        for angle in (0, math.pi):
            _flare(p, EYE+_polar(r, angle-4*t), 27, strength, ICE, BLUE)
        return

    origin = EYE + offset
    angle = math.atan2(offset.y(), offset.x())

    def point(s, drift=0):
        u = min(1., s/.79)
        r = RIM + (distance-RIM)*(1-u)*(1+.53*u)
        return EYE + _polar(r, angle - s*s*(1.48 + drift))

    _light(p, origin, 78, [(0, ICE, .91*(1-t)**3), (.5, BLUE, .53*(1-t)**3)])
    # Broad plasma sheath, narrow filaments and a white-hot leading edge.
    tail = max(0, t-.49)
    for width, rgb, alpha, drift in (
        (33, VIOLET, .10, 0), (18, BLUE, .29, 0), (8, BLUE, .62, 0),
        (3.3, ICE, .95, 0), (1.3, WHITE, 1, 0),
        (1.1, ICE, .55, .36), (1.6, VIOLET, .83, -.31)
    ):
        path = QPainterPath()
        back = []
        for k in range(13):
            v = k/12
            s = tail + (t-tail)*v
            a, b = point(s, drift*(1-v)), point(s+.002, drift*(1-v))
            dx, dy = b.x()-a.x(), b.y()-a.y()
            normal = QPointF(-dy, dx) * (width*.5*v**.72 / max(.001, math.hypot(dx, dy)))
            if not k:
                path.moveTo(a)
            path.lineTo(a+normal)
            back.append(a-normal)
        for pt in reversed(back):
            path.lineTo(pt)
        p.fillPath(path, _colour(rgb, strength*alpha))

    p.setPen(Qt.PenStyle.NoPen)
    for a, speed, size in DUST[:32]:
        s = max(0, t-speed*.57)
        pos = point(s) + _polar(3 + speed*20, a)
        p.setBrush(_colour(ICE if size > .5 else VIOLET, strength*(1-speed)))
        p.drawEllipse(pos, .35+size, .35+size)
    _flare(p, point(t), 40, strength, WHITE, BLUE)


def _lens(p, panel, collapse):
    """Pull the actual wallpaper into the contracting rim with differential rotation.

    Approximate a radial displacement field with nested circular samples. Each
    sample encloses the next, with the largest deflection at the photon ring.
    """
    p.save()
    p.translate(EYE)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    inner = RIM - 29*collapse
    for step in range(15):
        u = step/14
        radius = 88 - (88-inner)*u
        source = radius + 29*collapse*u*u
        clip = QPainterPath()
        clip.addEllipse(QPointF(), radius, radius)
        p.save()
        p.setClipPath(clip)
        p.rotate(-56*collapse*u*u)
        p.drawImage(QRectF(-radius, -radius, radius*2, radius*2), panel,
                    QRectF(EYE.x()-source, EYE.y()-source, source*2, source*2))
        p.restore()
    p.restore()


def _disk(p, charge, phase, collapse, crimson):
    """Layers of counter-shearing arcs around a dark, contracting core."""
    r = RIM - 29*collapse
    haze, hot = (RED, (255, 72, 24)) if crimson else (BLUE, GOLD)
    strength = .10 + .78*charge + collapse
    if collapse:
        p.setCompositionMode(OVER)
        shadow = (36, 0, 9) if crimson else (0, 0, 20)
        _light(p, EYE, 85, [(0, shadow, .86*collapse), (.57, shadow, .50*collapse)])
        p.setCompositionMode(PLUS)
    _ring(p, r+3, 38, hot, haze, strength)
    _ring(p, r, 8, WHITE if not crimson else hot, hot, strength)
    p.setBrush(Qt.BrushStyle.NoBrush)
    for n, (a, speed, size) in enumerate(DUST[:48]):
        radius = r + 2 + 15*speed
        theta = a + phase*(2.4-speed)
        rgb = hot if crimson or n % 3 == 0 else (ICE if n % 2 else VIOLET)
        p.setPen(QPen(_colour(rgb, strength*(.32 + .65*size)), .45+size))
        p.drawArc(QRectF(EYE.x()-radius, EYE.y()-radius, 2*radius, 2*radius),
                  round(math.degrees(theta)*16), int(18+430*size**5))
    for a in (0, math.pi):
        _flare(p, EYE+_polar(r, a-phase*1.7), 17, strength, WHITE if not crimson else RED, hot)
    p.setCompositionMode(OVER)
    _light(p, EYE, r, [(0, (0, 0, 3), 1), (.85, (0, 0, 3), .99)])
    p.setCompositionMode(PLUS)


def _nova(p, t, success):
    r = 12 + 403*(1-(1-t)**1.5)
    fade = 1-_ease((t-.49)/.51)
    hot, haze, edge = (WHITE, BLUE, GOLD) if success else ((255, 114, 55), (124, 0, 18), RED)
    if not success:
        p.setCompositionMode(OVER)
        _light(p, EYE, r+72, [(0, (42, 0, 9), .86*fade), (.78, (62, 0, 17), .79*fade)])
        p.setCompositionMode(PLUS)
    # The leading shell carries the energy. Let the centre cool quickly so
    # the wallpaper and then the revealed keys retain texture in its wake.
    core = (1-_ease(t/.68)) * (1 if success else .28)
    _light(p, EYE, r+75, [(0, hot, core), (.46, edge, .36*fade),
                          (.78, haze, .55*fade), (.92, haze, .15*fade)])
    _ring(p, r, min(r, 51), hot, haze, fade)
    _ring(p, r*.84, min(r*.7, 18), edge, haze, .65*fade)
    for angle, speed, size in DUST:
        tip = r*(.22 + .91*speed)
        length = 1 + (size**4)*tip*.59
        p.setPen(QPen(_colour(hot if size < .6 else edge, fade*(.25+.7*speed)), .5+size))
        p.drawLine(EYE+_polar(tip-length, angle), EYE+_polar(tip, angle))
    _flare(p, EYE, 92 + 170*math.sin(t*math.pi), core*1.23, hot, edge)


class EventHorizon:
    def __init__(self, panel: QImage):
        self.panel = panel
        self.launches = []
        self.last = 0.
        self.count = 0
        self.result = ""

    def press(self, index, count, result, now):
        if self.result or now-self.last > RESET_AFTER:
            self.launches.clear()
        self.last = now
        self.count = count
        self.result = "" if result == "progress" else result
        offset = QPointF(*D.key_origin(index)) - QPointF(*D.key_origin(CENTRE))
        if index != CENTRE:
            offset += ORIGIN - EYE
        self.launches.append((offset, now))

    def delay(self, now):
        """Milliseconds until the next sample. Sleep through the charged hold."""
        elapsed = now-self.last
        # Expire launch positions even when USB backpressure skips rendering.
        self.launches = [(v, born) for v, born in self.launches if now-born < FLIGHT]
        if self.result:
            return FRAME_MS if elapsed < FINALE else None
        if not self.count or elapsed >= RESET_AFTER + FADE:
            return None
        if FLIGHT <= elapsed < RESET_AFTER:
            return math.ceil(1000*(RESET_AFTER-elapsed))
        return FRAME_MS

    def render(self, now, layout: QImage | None = None) -> QImage:
        elapsed = now-self.last
        if self.delay(now) is None:
            self.launches.clear()
            return layout if layout is not None and self.result == "ok" else self.panel
        frame = self.panel.copy()
        p = QPainter(frame)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            nova = _ease((elapsed-.38)/.42) if self.result else 0
            collapse = _ease((elapsed-.28)/.11) if self.result else 0
            if collapse and nova < .45:
                _lens(p, self.panel, collapse*(1-_ease(nova/.45)))
            if nova and layout is not None and self.result == "ok":
                # Reveal each face just behind the passing wavefront.
                for i in range(D.KEY_COUNT):
                    x, y = D.key_origin(i)
                    window = QRectF(x, y, D.KEY_SIZE, D.KEY_SIZE)
                    delta = window.center() - ORIGIN
                    distance = math.hypot(delta.x(), delta.y())
                    p.setOpacity(_ease((elapsed-.43-distance*.00060)/.17))
                    p.drawImage(window, layout, window)
                p.setOpacity(1)
            p.setCompositionMode(PLUS)
            for offset, born in self.launches:
                _stream(p, offset, (now-born)/FLIGHT)

            if nova < .20:
                # Freeze the orbit between absorption and expiry, including its phase.
                incoming = [1-_ease((now-born-.17)/.15) for _, born in self.launches]
                absorbed = max(0, self.count - sum(incoming))
                phase = min(FLIGHT, elapsed) + absorbed*.53
                charge = 1-math.exp(-absorbed*.19)
                # A short caustic as each streak joins the disk.
                charge += sum(.85*v*(1-v) for v in incoming)
                p.setOpacity((1-_ease((elapsed-RESET_AFTER)/FADE))*(1-_ease(nova/.20)))
                _disk(p, charge, phase, collapse, bool(collapse and self.result != "ok"))
                p.setOpacity(1)
            if self.result == "lockout" and nova:
                p.setCompositionMode(OVER)
                p.setOpacity(_ease((nova-.47)/.53))
                p.fillRect(frame.rect(), EFFECTS["lockout"][0])
                p.setOpacity(1)
                p.setCompositionMode(PLUS)
            if nova:
                _nova(p, nova, self.result == "ok")
        finally:
            p.end()
        return frame


def panel_from_tiles(tiles) -> QImage:
    """Assemble a layout in the same coordinates as the wallpaper."""
    panel = QImage(D.PANEL, D.PANEL, QImage.Format.Format_RGB32)
    panel.fill(Qt.GlobalColor.black)
    p = QPainter(panel)
    try:
        for i, tile in enumerate(tiles):
            p.drawImage(*D.key_origin(i), tile)
    finally:
        p.end()
    return panel
