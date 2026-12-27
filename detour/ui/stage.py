"""The centre stage: the keypad's digital twin and the continuous World view."""

from __future__ import annotations

import math
import time
from typing import Optional

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal, QVariantAnimation, QEasingCurve
from PyQt6.QtGui import (QBrush, QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF,
                         QRadialGradient)
from PyQt6.QtWidgets import QWidget

from ..core.world import GOAL
from . import art, icons
from . import theme as T
from .controller import Controller
from .scene import KeypadGeom, MODE_HELP, MODE_LABELS, WorldGeom, legend_for, paint_scene, viewport_for

KEY_LCD, PITCH_LCD = 118.0, 158.0


class Stage(QWidget):
    page_event = pyqtSignal(str, bool)     # the twin's page buttons: side ("left"/"right"), down
    key_event = pyqtSignal(int, bool)      # the twin's keys (hardware view): key index, down
    cell_clicked = pyqtSignal(int, str)    # world view / right click: state, button ("left"/"right")

    def __init__(self, ctl: Controller, parent=None):
        super().__init__(parent)
        self.ctl = ctl
        self.view = "hardware"
        self._blend = 1.0                   # 1 = fully the current view
        self._prev_view = "world"
        self.viewport = (0, 0)
        self.follow = True
        self.hover_cell = -1
        self.pressed_keys: set = set()      # key indices held (mouse or hardware)
        self.hw_pressed: set = set()
        self.page_down = ""
        self.hw_pages: set = set()          # page buttons held on the physical keypad
        self.hw_live = False                # the physical keypad mirrors this
        self.banner = ""                    # keypad interaction mode text
        self.banner_color = T.AGENT
        self.flash_text = ("", T.AGENT)      # big mode card after a keypad mode/tool/view change
        self.flash_until = 0.0
        self.presenting = False
        self._geom = None
        self._key_rects: list = []
        self._page_rects: dict = {}
        self._drag_tool = False
        self._mouse_key = -1
        self._painted: set = set()
        self._last_version = -1
        self._last_paint = 0.0
        self._idle_since = time.perf_counter()
        self.anim = QVariantAnimation(self)
        self.anim.setDuration(320)
        self.anim.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self.anim.valueChanged.connect(self._on_blend)
        self.setMouseTracking(True)
        self.setMinimumSize(420, 380)
        self.setAccessibleName("Stage: the grid world DOT is learning in")
        self.setAccessibleDescription("Click a cell to apply the current tool; right-click to inspect it. "
                                      "The inspector on the right describes the selected cell in text.")
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._frame_tick)
        self.timer.start(16)
        ctl.changed.connect(self._on_change)

    # ---- state ------------------------------------------------------------
    def set_view(self, view: str) -> None:
        if view == self.view:
            return
        self._prev_view = self.view
        self.view = view
        self.anim.stop()
        self.anim.setStartValue(0.0)
        self.anim.setEndValue(1.0)
        self.anim.start()

    def _on_blend(self, v):
        self._blend = float(v)
        self.update()

    def _on_change(self, what: str) -> None:
        self._idle_since = time.perf_counter()
        if self.timer.interval() != 16:
            self.timer.setInterval(16)
        if what in ("reset", "review"):
            self.viewport = viewport_for(self._world(), self.ctl.frame().pos, (0, 0))
        self.update()

    def _world(self):
        return self.ctl.frame().world

    def _frame_tick(self):
        now = time.perf_counter()
        busy = self.ctl.playing or self.ctl.anim.busy() or self.anim.state() == QVariantAnimation.State.Running
        if self.ctl.version != self._last_version:
            busy = True
            self._last_version = self.ctl.version
        if busy:
            self._idle_since = now
            if self.timer.interval() != 16:
                self.timer.setInterval(16)
            self.update()
            return
        idle = now - self._idle_since
        interval = 1 / 30 if idle < 20 else (1 / 8 if idle < 120 else 1 / 2)
        if T.setting("reduced_motion"):
            interval = 1.0
        want = max(16, int(interval * 1000))
        if self.timer.interval() != want:
            self.timer.setInterval(want)
        if not self.isVisible() or self.window().isMinimized():
            return
        if now - self._last_paint >= interval:
            self.update()

    # ---- painting ---------------------------------------------------------
    def paintEvent(self, e):
        self._last_paint = time.perf_counter()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self._paint_backdrop(p)
        f = self.ctl.frame()
        w = f.world
        if self.follow and (w.rows > 3 or w.cols > 3):
            ar, ac, _ = self.ctl.anim.agent()
            pos = w.index(int(round(ar)), int(round(ac))) if w.inside(int(round(ar)), int(round(ac))) else f.pos
            self.viewport = viewport_for(w, pos, self.viewport)
        b = self._blend
        if b < 1.0:
            p.setOpacity(1 - b)
            self._paint_view(p, self._prev_view, f, 1 - b, active=False)
            p.setOpacity(b)
        self._paint_view(p, self.view, f, b, active=True)
        p.setOpacity(1.0)
        self._paint_hud(p, f)

    def _paint_backdrop(self, p: QPainter):
        dpr = self.devicePixelRatioF()
        key = (self.width(), self.height(), dpr)
        if getattr(self, "_bd_key", None) != key:
            pm = QPixmap(int(self.width() * dpr), int(self.height() * dpr))
            pm.setDevicePixelRatio(dpr)
            q = QPainter(pm)
            self._draw_backdrop(q)
            q.end()
            self._bd, self._bd_key = pm, key
        p.drawPixmap(0, 0, self._bd)

    def _draw_backdrop(self, p: QPainter):
        r = QRectF(self.rect())
        p.fillRect(r, QColor(T.BG0))
        g = QRadialGradient(r.center(), max(r.width(), r.height()) * 0.7)
        g.setColorAt(0, QColor(23, 27, 31, 255))
        g.setColorAt(1, QColor(10, 11, 13, 255))
        p.fillRect(r, QBrush(g))
        # faint engineering grid
        p.setPen(QPen(QColor(255, 255, 255, 7), 1))
        step = 28
        x = r.left() + (r.width() / 2) % step
        while x < r.right():
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
            x += step
        y = r.top() + (r.height() / 2) % step
        while y < r.bottom():
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            y += step

    def _area(self) -> QRectF:
        top = 90 if not self.presenting else 24
        bottom = 44 if not self.presenting else 24
        return QRectF(24, top, self.width() - 48, self.height() - top - bottom)

    def _paint_view(self, p, view, f, k, active):
        if view == "hardware":
            self._paint_hardware(p, f, k, active)
        else:
            self._paint_world(p, f, k, active)

    # world view -------------------------------------------------------------
    def _world_geom(self, w) -> WorldGeom:
        area = self._area()
        gap_ratio = 0.05
        cell = min(area.width() / (w.cols + gap_ratio * (w.cols - 1)),
                   area.height() / (w.rows + gap_ratio * (w.rows - 1)))
        cell = min(cell, 220)
        gap = cell * gap_ratio
        tw = w.cols * cell + (w.cols - 1) * gap
        th = w.rows * cell + (w.rows - 1) * gap
        return WorldGeom(w, area.center().x() - tw / 2, area.center().y() - th / 2, cell, gap)

    def _paint_world(self, p, f, k, active):
        w = f.world
        geom = self._world_geom(w)
        if active:
            self._geom = geom
            self._key_rects = []
            self._page_rects = {}
        b = geom.bounds()
        # plate
        plate = b.adjusted(-geom.gap * 2 - 8, -geom.gap * 2 - 8, geom.gap * 2 + 8, geom.gap * 2 + 8)
        p.setPen(QPen(QColor(T.LINE), 1))
        p.setBrush(QColor(12, 14, 16, 230))
        p.drawPath(art.rounded(plate, 16))
        p.save()
        paint_scene(p, geom, f, self.ctl.mode, self.ctl.anim.t, self.ctl.anim.agent(), self.ctl.anim.paint,
                    {"pops": self.ctl.anim.pops})
        p.restore()
        if self.hover_cell >= 0 and active and self.hover_cell < w.n_states:
            r = geom.rect(self.hover_cell)
            p.setPen(QPen(T.qc(T.WHITE, 0.35), 1.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(art.rounded(r.adjusted(-2, -2, 2, 2), geom.cell * 0.12))
        if w.rows > 3 or w.cols > 3:
            r0, c0 = self.viewport
            tl = geom.rect(w.index(r0, c0))
            br = geom.rect(w.index(min(w.rows - 1, r0 + 2), min(w.cols - 1, c0 + 2)))
            vr = QRectF(tl.topLeft(), br.bottomRight()).adjusted(-5, -5, 5, 5)
            pen = QPen(T.qc(T.AGENT, 0.6), 1.5)
            pen.setStyle(Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(art.rounded(vr, 12))
            art.text(p, QRectF(vr.left(), vr.top() - 18, 120, 16), "ON KEYPAD", 9.5, T.qc(T.AGENT, 0.8), 600,
                     mono=False, align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, shadow=False)

    # hardware view ----------------------------------------------------------
    def _hw_layout(self, w):
        area = self._area()
        mini = (w.rows > 3 or w.cols > 3)
        avail_w = area.width() - (190 if mini else 0)
        # device: panel 480 + bezel, plus page buttons strip
        unit = min(avail_w / 560.0, area.height() / 640.0)
        unit = min(unit, 1.45)
        dw, dh = 560 * unit, 640 * unit
        cx = area.left() + avail_w / 2
        dev = QRectF(cx - dw / 2, area.center().y() - dh / 2, dw, dh)
        panel = QRectF(dev.left() + 40 * unit, dev.top() + 40 * unit, 480 * unit, 480 * unit)
        return unit, dev, panel, mini

    def _paint_hardware(self, p, f, k, active):
        w = f.world
        unit, dev, panel, mini = self._hw_layout(w)
        # device body
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 120))
        p.drawPath(art.rounded(dev.adjusted(6, 14, 6, 18), 34 * unit))
        g = QLinearGradient(dev.topLeft(), dev.bottomLeft())
        g.setColorAt(0, QColor("#24282D"))
        g.setColorAt(0.08, QColor("#1D2125"))
        g.setColorAt(1, QColor("#141619"))
        p.setBrush(QBrush(g))
        p.setPen(QPen(QColor("#30353B"), 1.2))
        p.drawPath(art.rounded(dev, 30 * unit))
        p.setPen(QPen(QColor(255, 255, 255, 18), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(art.rounded(dev.adjusted(2, 2, -2, -2), 28 * unit))
        # the single LCD panel behind the keys (dark glass)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#08090A"))
        p.drawPath(art.rounded(panel.adjusted(-6 * unit, -6 * unit, 6 * unit, 6 * unit), 14 * unit))
        key = KEY_LCD * unit
        pitch = PITCH_LCD * unit
        ox = panel.left() + 23 * unit
        oy = panel.top() + 6 * unit + (480 * unit - (2 * pitch + key)) / 2 - 6 * unit
        r0, c0 = self.viewport
        geom = KeypadGeom(w, ox, oy, key, pitch, r0, c0, lcd=True)
        if active:
            self._geom = geom
            self._key_rects = [geom.key_rect(i) for i in range(9)]
        # key caps (behind content): recess + cap edge
        for i in range(9):
            kr = geom.key_rect(i)
            down = i in self.pressed_keys or i in self.hw_pressed
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 200))
            p.drawPath(art.rounded(kr.adjusted(-7 * unit, -6 * unit, 7 * unit, 9 * unit), 14 * unit))
            cap = kr.adjusted(-5 * unit, -5 * unit, 5 * unit, 5 * unit)
            if down:
                cap.translate(0, 2.5 * unit)
            cg = QLinearGradient(cap.topLeft(), cap.bottomLeft())
            cg.setColorAt(0, QColor("#3A4047" if not down else "#2C3136"))
            cg.setColorAt(1, QColor("#1E2226"))
            p.setBrush(QBrush(cg))
            p.drawPath(art.rounded(cap, 13 * unit))
        # LCD contents, clipped to the key windows (the gaps hide what lies between)
        p.save()
        clip = QPainterPath()
        for i in range(9):
            kr = geom.key_rect(i)
            if i in self.pressed_keys or i in self.hw_pressed:
                kr = kr.translated(0, 2.5 * unit)
            clip.addRoundedRect(kr, 9 * unit, 9 * unit)
        p.setClipPath(clip)
        p.fillRect(QRectF(ox - 10, oy - 10, 2 * pitch + key + 20, 2 * pitch + key + 20), QColor("#050607"))
        paint_scene(p, geom, f, self.ctl.mode, self.ctl.anim.t, self.ctl.anim.agent(), self.ctl.anim.paint,
                    {"pops": self.ctl.anim.pops})
        # keys beyond the world's edge
        for i in range(9):
            if geom.cell_at_key(i) is None:
                kr = geom.key_rect(i)
                p.fillRect(kr, QColor("#0B0C0E"))
                p.setPen(QPen(QColor(255, 255, 255, 14), 1))
                for d in range(-3, 4):
                    p.drawLine(QPointF(kr.left() + kr.width() * (d / 3), kr.bottom()),
                               QPointF(kr.left() + kr.width() * (d / 3 + 1), kr.top()))
        p.restore()
        # glass sheen and press flash
        for i in range(9):
            kr = geom.key_rect(i)
            down = i in self.pressed_keys or i in self.hw_pressed
            if down:
                kr = kr.translated(0, 2.5 * unit)
            sheen = QLinearGradient(kr.topLeft(), kr.bottomRight())
            sheen.setColorAt(0, QColor(255, 255, 255, 22))
            sheen.setColorAt(0.45, QColor(255, 255, 255, 0))
            p.setPen(QPen(QColor(255, 255, 255, 16), 1))
            p.setBrush(QBrush(sheen))
            p.drawPath(art.rounded(kr, 9 * unit))
            if down:
                p.setPen(QPen(T.qc(T.WHITE, 0.8), 2))
                p.setBrush(T.qc(T.WHITE, 0.08))
                p.drawPath(art.rounded(kr.adjusted(1, 1, -1, -1), 9 * unit))
            if self.hover_cell >= 0 and active and geom.cell_at_key(i) == self.hover_cell and not down:
                p.setPen(QPen(T.qc(T.WHITE, 0.3), 1.5))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(art.rounded(kr.adjusted(-2, -2, 2, 2), 10 * unit))
        # off-screen goal indicators
        if w.rows > 3 or w.cols > 3:
            self._goal_arrows(p, w, geom, unit)
        # page buttons
        by = panel.bottom() + 22 * unit
        bw, bh = 88 * unit, 40 * unit
        pr = {"left": QRectF(dev.center().x() - bw - 10 * unit, by, bw, bh),
              "right": QRectF(dev.center().x() + 10 * unit, by, bw, bh)}
        if active:
            self._page_rects = pr
        for side, r in pr.items():
            down = self.page_down == side or side in self.hw_pages
            rr = r.translated(0, 2 * unit) if down else r
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 160))
            p.drawPath(art.rounded(r.adjusted(-2, -1, 2, 4 * unit), bh / 2))
            bg = QLinearGradient(rr.topLeft(), rr.bottomLeft())
            bg.setColorAt(0, QColor("#353A40" if not down else "#2A2E33"))
            bg.setColorAt(1, QColor("#202428"))
            p.setBrush(QBrush(bg))
            p.setPen(QPen(QColor(255, 255, 255, 20), 1))
            p.drawPath(art.rounded(rr, bh / 2))
            icons.paint(p, "chev_left" if side == "left" else "chev_right",
                        QRectF(rr.center().x() - 9 * unit, rr.center().y() - 9 * unit, 18 * unit, 18 * unit),
                        T.TEXT2 if not down else T.TEXT, 2.0)
        # brand + live LED
        lx = dev.left() + 34 * unit
        ly = dev.bottom() - 34 * unit
        art.text(p, QRectF(lx, ly - 8 * unit, 200, 16 * unit), "DETOUR · MX KEYPAD", max(8, 10 * unit),
                 T.qc(T.TEXT3, 0.9), 600, mono=False, align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                 shadow=False)
        led = QPointF(dev.right() - 40 * unit, ly)
        col = QColor(T.MINT if self.hw_live else T.TEXT4)
        if self.hw_live:
            gl = QRadialGradient(led, 12 * unit)
            gl.setColorAt(0, T.qc(T.MINT, 0.45))
            gl.setColorAt(1, T.qc(T.MINT, 0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(gl))
            p.drawEllipse(led, 12 * unit, 12 * unit)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawEllipse(led, 3.5 * unit, 3.5 * unit)
        art.text(p, QRectF(led.x() - 120 * unit, ly - 8 * unit, 110 * unit, 16 * unit),
                 "LIVE" if self.hw_live else "SIMULATED", max(8, 9.5 * unit), col, 600, mono=False,
                 align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, shadow=False)
        if mini:
            self._minimap(p, f, dev)

    def _goal_arrows(self, p, w, geom: KeypadGeom, unit):
        r0, c0 = self.viewport
        for g in w.goals():
            gr, gc = w.rc(g)
            if r0 <= gr < r0 + 3 and c0 <= gc < c0 + 3:
                continue
            cr = min(max(gr, r0), r0 + 2)
            cc = min(max(gc, c0), c0 + 2)
            kr = geom.key_rect((cr - r0) * 3 + (cc - c0))
            dx = (gc > c0 + 2) - (gc < c0)
            dy = (gr > r0 + 2) - (gr < r0)
            c = kr.center()
            pt = QPointF(c.x() + dx * kr.width() * 0.62, c.y() + dy * kr.height() * 0.62)
            ang = math.atan2(dy, dx)
            s = 9 * unit
            tri = QPolygonF([QPointF(pt.x() + math.cos(ang) * s, pt.y() + math.sin(ang) * s),
                             QPointF(pt.x() + math.cos(ang + 2.4) * s, pt.y() + math.sin(ang + 2.4) * s),
                             QPointF(pt.x() + math.cos(ang - 2.4) * s, pt.y() + math.sin(ang - 2.4) * s)])
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.qc(T.pos_color(), 0.85))
            p.drawPolygon(tri)

    def _minimap(self, p, f, dev: QRectF):
        w = f.world
        area = self._area()
        size = min(170.0, area.height() * 0.4)
        cell = size / max(w.rows, w.cols)
        mw, mh = cell * w.cols, cell * w.rows
        x = min(area.right() - mw, dev.right() + 28)
        y = dev.top() + 18
        art.text(p, QRectF(x, y - 20, 200, 16), "WHOLE WORLD", 9.5, T.TEXT3, 600, mono=False,
                 align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, shadow=False)
        geom = WorldGeom(w, x, y, cell * 0.9, cell * 0.1)
        p.setPen(QPen(QColor(T.LINE), 1))
        p.setBrush(QColor(T.BG1))
        p.drawPath(art.rounded(QRectF(x - 6, y - 6, mw + 12, mh + 12), 8))
        for s in range(w.n_states):
            r = geom.rect(s)
            k = w.kind(s)
            col = {"wall": "#3A4048", "goal": T.pos_color(), "lava": T.neg_color(), "bonus": T.qc(T.pos_color(), 0.5),
                   "penalty": T.qc(T.neg_color(), 0.5), "mud": "#5A4630", "ice": "#2D5466"}.get(k, "#1C2024")
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(col) if isinstance(col, str) else col)
            p.drawRoundedRect(r, 2, 2)
        ar, ac, _ = self.ctl.anim.agent()
        p.setBrush(QColor(T.AGENT))
        p.drawEllipse(geom.point(ar, ac), cell * 0.28, cell * 0.28)
        r0, c0 = self.viewport
        vr = QRectF(geom.rect(w.index(r0, c0)).topLeft(),
                    geom.rect(w.index(min(w.rows - 1, r0 + 2), min(w.cols - 1, c0 + 2))).bottomRight()).adjusted(-2, -2, 2, 2)
        p.setPen(QPen(T.qc(T.AGENT, 0.9), 1.5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(vr, 3, 3)
        self._mini = (geom, QRectF(x - 6, y - 6, mw + 12, mh + 12))
        art.text(p, QRectF(x - 6, y + mh + 10, mw + 12, 30),
                 "Follow DOT" if self.follow else "Click to move the keypad window", 10, T.TEXT3, 500, mono=False,
                 align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, shadow=False)

    # heads-up display ---------------------------------------------------------
    def _paint_hud(self, p, f):
        if self.presenting:
            return
        mode = self.ctl.mode
        leg = legend_for(mode, f)
        x, y = 24, self.height() - 34
        if leg["kind"] == "diverging" or leg["kind"] == "sequential":
            art.text(p, QRectF(x, y - 1, 200, 20), leg["title"], 11, T.TEXT2, 500, mono=False,
                     align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, shadow=False)
            bx = x + 112
            bar = QRectF(bx, y + 6, 150, 8)
            scale = T.diverging() if leg["kind"] == "diverging" else T.sequential()
            g = QLinearGradient(bar.topLeft(), bar.topRight())
            for i in range(11):
                g.setColorAt(i / 10, scale.at(i / 10))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(g))
            p.drawRoundedRect(bar, 4, 4)
            lo = leg["lo"]
            hi = leg["hi"]
            lo_s = art.fmt(lo) if isinstance(lo, float) else str(lo)
            hi_s = "max" if hi is None else (art.fmt(hi) if isinstance(hi, float) else str(hi))
            art.text(p, QRectF(bx - 60, y - 1, 56, 20), lo_s, 10.5, T.TEXT3, 500,
                     align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, shadow=False)
            art.text(p, QRectF(bar.right() + 6, y - 1, 70, 20), hi_s, 10.5, T.TEXT3, 500,
                     align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, shadow=False)
            if mode in ("values", "q"):
                art.text(p, QRectF(bar.right() + 52, y - 1, 140, 20),
                         "fixed scale" if self.ctl.fixed_scale else "adaptive scale", 10.5, T.TEXT4, 500, mono=False,
                         align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, shadow=False)
        elif leg["kind"] == "swatches":
            art.text(p, QRectF(x, y - 1, 200, 20), leg["title"], 11, T.TEXT2, 500, mono=False,
                     align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, shadow=False)
            xx = x + 100
            for name, col in leg["items"]:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(col))
                p.drawRoundedRect(QRectF(xx, y + 5, 10, 10), 3, 3)
                p.setFont(T.font(11, 500))
                fw = p.fontMetrics().horizontalAdvance(name)
                art.text(p, QRectF(xx + 15, y - 1, fw + 10, 20), name, 11, T.TEXT2, 500, mono=False,
                         align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, shadow=False)
                xx += fw + 32
        # hover readout
        if 0 <= self.hover_cell < f.world.n_states:
            s = self.hover_cell
            w = f.world
            r, c = w.rc(s)
            txt = f"({r}, {c})  {w.kind(s)}"
            if not w.is_wall(s) and not w.is_terminal(s):
                txt += f"   V {art.fmt(f.state_value(s))}   visits {f.visits[s]}"
            art.text(p, QRectF(self.width() - 424, self.height() - 35, 400, 20), txt, 11, T.TEXT3, 500,
                     align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, shadow=False)
        if self.flash_until > time.monotonic() and self.flash_text[0]:
            title, col = self.flash_text
            left = self.flash_until - time.monotonic()
            a = min(1.0, left / 0.25)
            p.setFont(T.font(20, 700, spacing=2.0))
            tw = p.fontMetrics().horizontalAdvance(title) + 56
            r = QRectF(self.width() / 2 - tw / 2, self.height() * 0.42, tw, 52)
            p.setOpacity(a)
            p.setPen(QPen(T.qc(col, 0.5), 1.2))
            p.setBrush(T.qc(T.BG0, 0.88))
            p.drawPath(art.rounded(r, 14))
            art.text(p, r, title, 20, col, 700, mono=False, shadow=False)
            p.setOpacity(1.0)
            self.update()
        if self.banner:
            p.setFont(T.font(11.5, 600))
            fm_w = p.fontMetrics().horizontalAdvance(self.banner) + 40
            r = QRectF(self.width() / 2 - fm_w / 2, 54, fm_w, 28)
            p.setPen(QPen(T.qc(self.banner_color, 0.35), 1))
            p.setBrush(T.qc(self.banner_color, 0.1))
            p.drawPath(art.rounded(r, 14))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(self.banner_color))
            p.drawEllipse(QPointF(r.left() + 14, r.center().y()), 3.5, 3.5)
            art.text(p, r.adjusted(24, 0, -8, 0), self.banner, 11.5, self.banner_color, 600, mono=False,
                     align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, shadow=False)

    # ---- interaction --------------------------------------------------------
    def cell_at(self, pos: QPointF) -> int:
        g = self._geom
        if g is None:
            return -1
        if isinstance(g, KeypadGeom):
            for i, kr in enumerate(self._key_rects):
                if kr.contains(pos):
                    s = g.cell_at_key(i)
                    return -1 if s is None else s
            return -1
        w = g.w
        for s in range(w.n_states):
            if g.rect(s).contains(pos):
                return s
        return -1

    def key_at(self, pos: QPointF) -> int:
        for i, kr in enumerate(self._key_rects):
            if kr.contains(pos):
                return i
        return -1

    def mouseMoveEvent(self, e):
        s = self.cell_at(e.position())
        if s != self.hover_cell:
            self.hover_cell = s
            self.update()
        if self._drag_tool and e.buttons() & Qt.MouseButton.LeftButton and s >= 0 and s not in self._painted:
            if self.ctl.tool in ("wall", "lava", "terrain", "ice", "eraser", "hazard", "reward"):
                self._painted.add(s)
                kind_now = self.ctl.session.world.kind(s)
                from .controller import TOOL_KIND
                if kind_now != TOOL_KIND[self.ctl.tool]:
                    self.ctl.apply_tool(s)

    def leaveEvent(self, e):
        self.hover_cell = -1
        self.update()

    def mousePressEvent(self, e):
        pos = e.position()
        for side, r in self._page_rects.items():
            if r.contains(pos) and self.view == "hardware":
                self.page_down = side
                self.page_event.emit(side, True)
                self.update()
                return
        if hasattr(self, "_mini") and self.view == "hardware" and self._mini[1].contains(pos):
            geom = self._mini[0]
            w = geom.w
            for s in range(w.n_states):
                if geom.rect(s).adjusted(-1, -1, 1, 1).contains(pos):
                    r, c = w.rc(s)
                    self.follow = False
                    self.viewport = (max(0, min(w.rows - 3, r - 1)), max(0, min(w.cols - 3, c - 1)))
                    self.update()
                    return
            self.follow = True
            return
        left = e.button() == Qt.MouseButton.LeftButton
        if self.view == "hardware" and isinstance(self._geom, KeypadGeom):
            k = self.key_at(pos)
            if k < 0:
                return
            if left:
                # the twin behaves exactly like the device: tap / double / hold go through KeypadLogic
                self._mouse_key = k
                self.pressed_keys.add(k)
                self.key_event.emit(k, True)
            else:
                s = self._geom.cell_at_key(k)
                if s is not None:
                    self.cell_clicked.emit(s, "right")
            self.update()
            return
        s = self.cell_at(pos)
        if s >= 0:
            self._drag_tool = left
            self._painted = {s}
            self.cell_clicked.emit(s, "left" if left else "right")
        self.update()

    def mouseReleaseEvent(self, e):
        if self.page_down:
            side = self.page_down
            self.page_down = ""
            self.page_event.emit(side, False)
        if self._mouse_key >= 0:
            k, self._mouse_key = self._mouse_key, -1
            self.key_event.emit(k, False)
        self.pressed_keys.clear()
        self._drag_tool = False
        self.update()

    def mouseDoubleClickEvent(self, e):
        self.mousePressEvent(e)

    def set_hw_pressed(self, keys) -> None:
        self.hw_pressed = set(keys)
        self.update()
