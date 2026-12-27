"""DETOUR's icon set, drawn as vector paths on a 20-unit grid (1.6-unit strokes, round caps)."""

from __future__ import annotations

import math

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF


def _poly(*pts, close=False) -> QPainterPath:
    p = QPainterPath(QPointF(*pts[0]))
    for x, y in pts[1:]:
        p.lineTo(x, y)
    if close:
        p.closeSubpath()
    return p


def _circle(cx, cy, r) -> QPainterPath:
    p = QPainterPath()
    p.addEllipse(QPointF(cx, cy), r, r)
    return p


def _rrect(x, y, w, h, r) -> QPainterPath:
    p = QPainterPath()
    p.addRoundedRect(QRectF(x, y, w, h), r, r)
    return p


def _arc(cx, cy, r, start, span) -> QPainterPath:
    p = QPainterPath()
    rect = QRectF(cx - r, cy - r, 2 * r, 2 * r)
    p.arcMoveTo(rect, start)
    p.arcTo(rect, start, span)
    return p


# Each icon: list of (path, mode) with mode "s" stroke, "f" fill
def _icons() -> dict:
    I = {}
    # navigation
    I["playground"] = [(_rrect(3, 3, 5, 5, 1.2), "s"), (_rrect(12, 3, 5, 5, 1.2), "s"),
                       (_rrect(3, 12, 5, 5, 1.2), "s"), (_rrect(12, 12, 5, 5, 1.2), "s"),
                       (_circle(14.5, 14.5, 1.3), "f")]
    I["arena"] = [(_poly((4, 16), (4, 9)), "s"), (_poly((8, 16), (8, 5)), "s"),
                  (_poly((12, 16), (12, 11)), "s"), (_poly((16, 16), (16, 7)), "s")]
    I["experiments"] = [(_poly((8, 3), (8, 8.5), (3.8, 15.2), (4.6, 17), (15.4, 17), (16.2, 15.2), (12, 8.5),
                               (12, 3)), "s"), (_poly((6.8, 3), (13.2, 3)), "s"), (_poly((5.8, 12.5), (14.2, 12.5)), "s")]
    I["challenges"] = [(_poly((5, 17.5), (5, 3)), "s"), (_poly((5, 3.8), (15.5, 3.8), (13, 7.3), (15.5, 10.8), (5, 10.8)), "s")]
    I["lab"] = [(_poly((15, 4), (5, 4), (10.5, 10), (5, 16), (15, 16)), "s")]
    gear = QPainterPath()
    for k in range(8):
        a = k * math.pi / 4
        gear.moveTo(10 + 5.4 * math.cos(a), 10 + 5.4 * math.sin(a))
        gear.lineTo(10 + 7.6 * math.cos(a), 10 + 7.6 * math.sin(a))
    I["settings"] = [(_circle(10, 10, 4.6), "s"), (_circle(10, 10, 1.8), "s"), (gear, "s")]
    # tools
    I["select"] = [(_poly((5, 3.5), (5, 15.5), (8.3, 12.4), (10.6, 17), (12.6, 16), (10.4, 11.5), (15, 11.2), close=True), "s")]
    I["start"] = [(_circle(10, 10, 6.5), "s"), (_circle(10, 10, 2.6), "f")]
    I["goal"] = [(_poly((10, 2.5), (15.5, 9), (10, 17.5), (4.5, 9), close=True), "s"), (_poly((4.5, 9), (15.5, 9)), "s"),
                 (_poly((7.6, 9), (10, 2.5), (12.4, 9), (10, 17.5)), "s")]
    I["wall"] = [(_rrect(3, 4, 14, 12, 1.5), "s"), (_poly((3, 10), (17, 10)), "s"), (_poly((8, 4), (8, 10)), "s"),
                 (_poly((12, 10), (12, 16)), "s")]
    lava = QPainterPath(QPointF(10, 2.8))
    lava.cubicTo(13, 6.5, 15.5, 9, 15.2, 12.2)
    lava.cubicTo(15, 15.4, 12.6, 17.4, 10, 17.4)
    lava.cubicTo(7.2, 17.4, 4.8, 15.4, 4.8, 12.4)
    lava.cubicTo(4.8, 10, 6.4, 8.6, 7.6, 7.4)
    lava.cubicTo(7.8, 9.6, 8.6, 10.6, 9.6, 10.8)
    lava.cubicTo(9.2, 8, 9.2, 5.4, 10, 2.8)
    I["lava"] = [(lava, "s")]
    I["reward"] = [(_poly((10, 2.8), (11.8, 8.2), (17.2, 10), (11.8, 11.8), (10, 17.2), (8.2, 11.8), (2.8, 10),
                          (8.2, 8.2), close=True), "s")]
    I["hazard"] = [(_poly((10, 3.2), (17.4, 16.4), (2.6, 16.4), close=True), "s"), (_poly((10, 8), (10, 11.6)), "s"),
                   (_circle(10, 13.9, 0.9), "f")]
    terr = QPainterPath()
    for y in (6.5, 10.5, 14.5):
        terr.moveTo(3, y)
        terr.cubicTo(5.3, y - 2.2, 7.7, y + 2.2, 10, y)
        terr.cubicTo(12.3, y - 2.2, 14.7, y + 2.2, 17, y)
    I["terrain"] = [(terr, "s")]
    ice = QPainterPath()
    for k in range(3):
        a = k * math.pi / 3 + math.pi / 2
        ice.moveTo(10 + 7 * math.cos(a), 10 + 7 * math.sin(a))
        ice.lineTo(10 - 7 * math.cos(a), 10 - 7 * math.sin(a))
    I["ice"] = [(ice, "s"), (_poly((8, 4.2), (10, 5.8), (12, 4.2)), "s"), (_poly((8, 15.8), (10, 14.2), (12, 15.8)), "s")]
    I["conveyor"] = [(_poly((4, 5), (9, 10), (4, 15)), "s"), (_poly((10, 5), (15, 10), (10, 15)), "s")]
    I["eraser"] = [(_poly((7.4, 16.5), (3.4, 12.5), (11.8, 4.1), (16.8, 9.1), (9.4, 16.5), close=True), "s"),
                   (_poly((6.6, 9.3), (11.6, 14.3)), "s"), (_poly((9.4, 16.5), (17, 16.5)), "s")]
    # transport
    I["play"] = [(_poly((6, 4), (16, 10), (6, 16), close=True), "f")]
    I["pause"] = [(_rrect(5, 4, 3.4, 12, 1), "f"), (_rrect(11.6, 4, 3.4, 12, 1), "f")]
    I["step"] = [(_poly((5, 4.5), (13, 10), (5, 15.5), close=True), "f"), (_rrect(13.6, 4.5, 2.4, 11, 0.8), "f")]
    I["step_back"] = [(_poly((15, 4.5), (7, 10), (15, 15.5), close=True), "f"), (_rrect(4, 4.5, 2.4, 11, 0.8), "f")]
    I["ffwd"] = [(_poly((3, 5), (10, 10), (3, 15), close=True), "f"), (_poly((10, 5), (17, 10), (10, 15), close=True), "f")]
    I["episode"] = [(_poly((4, 5), (11, 10), (4, 15), close=True), "f"), (_poly((11, 5), (16, 10), (11, 15), close=True), "f"),
                    (_rrect(16, 5, 1.8, 10, 0.6), "f")]
    rot = _arc(10, 10.5, 6, 140, -290)
    I["reset"] = [(rot, "s"), (_poly((3.2, 3.6), (4.4, 7.4), (8.2, 6.4)), "s")]
    I["reset_all"] = [(_arc(10, 10, 6.5, 90, 300), "s"), (_poly((10, 0.8), (10, 3.5), (12.6, 3.5)), "s"),
                      (_poly((7.5, 7.5), (12.5, 12.5)), "s"), (_poly((12.5, 7.5), (7.5, 12.5)), "s")]
    snow = QPainterPath()
    for k in range(3):
        a = k * math.pi / 3
        snow.moveTo(10 + 7.5 * math.cos(a), 10 + 7.5 * math.sin(a))
        snow.lineTo(10 - 7.5 * math.cos(a), 10 - 7.5 * math.sin(a))
    for k in range(6):
        a = k * math.pi / 3
        cx, cy = 10 + 5 * math.cos(a), 10 + 5 * math.sin(a)
        for d in (-1, 1):
            b = a + d * 0.9
            snow.moveTo(cx, cy)
            snow.lineTo(cx + 2.2 * math.cos(b + math.pi), cy + 2.2 * math.sin(b + math.pi))
    I["freeze"] = [(snow, "s")]
    eye = QPainterPath(QPointF(2.5, 10))
    eye.cubicTo(5.5, 4.5, 14.5, 4.5, 17.5, 10)
    eye.cubicTo(14.5, 15.5, 5.5, 15.5, 2.5, 10)
    I["eye"] = [(eye, "s"), (_circle(10, 10, 2.5), "f")]
    I["save"] = [(_poly((10, 3), (10, 12.5)), "s"), (_poly((6.2, 8.8), (10, 12.6), (13.8, 8.8)), "s"),
                 (_poly((4, 13), (4, 16.5), (16, 16.5), (16, 13)), "s")]
    I["open"] = [(_poly((3, 6.5), (3, 16), (17, 16), (17, 8), (10, 8), (8.4, 5), (3, 5), (3, 6.5)), "s")]
    I["plug"] = [(_rrect(5.5, 6, 9, 7, 2), "s"), (_poly((8, 6), (8, 2.8)), "s"), (_poly((12, 6), (12, 2.8)), "s"),
                 (_poly((10, 13), (10, 17.5)), "s")]
    I["keypad"] = [(_rrect(2.8, 2.8, 14.4, 14.4, 2.6), "s")] + [
        (_rrect(5 + 3.6 * c, 5 + 3.6 * r, 2.6, 2.6, 0.6), "f") for r in range(3) for c in range(3)]
    I["command"] = [(_rrect(3, 4, 14, 12, 2.2), "s"), (_poly((6.5, 8), (8.8, 10), (6.5, 12)), "s"),
                    (_poly((10.5, 12.2), (13.5, 12.2)), "s")]
    I["chev_left"] = [(_poly((12, 4.5), (6.5, 10), (12, 15.5)), "s")]
    I["chev_right"] = [(_poly((8, 4.5), (13.5, 10), (8, 15.5)), "s")]
    I["chev_down"] = [(_poly((4.5, 8), (10, 13.5), (15.5, 8)), "s")]
    I["close"] = [(_poly((5, 5), (15, 15)), "s"), (_poly((15, 5), (5, 15)), "s")]
    I["plus"] = [(_poly((10, 4), (10, 16)), "s"), (_poly((4, 10), (16, 10)), "s")]
    I["minus"] = [(_poly((4, 10), (16, 10)), "s")]
    I["check"] = [(_poly((4, 10.5), (8.2, 14.5), (16, 5.8)), "s")]
    I["info"] = [(_circle(10, 10, 7.4), "s"), (_poly((10, 9), (10, 14)), "s"), (_circle(10, 6.3, 0.9), "f")]
    I["branch"] = [(_circle(6, 4.8, 1.9), "s"), (_circle(6, 15.2, 1.9), "s"), (_circle(14.5, 7.8, 1.9), "s"),
                   (_poly((6, 6.7), (6, 13.3)), "s"),
                   (_poly((14.5, 9.7), (14.5, 10.5), (6.5, 12.6)), "s")]
    I["rewind"] = [(_poly((17, 5), (10, 10), (17, 15), close=True), "f"), (_poly((10, 5), (3, 10), (10, 15), close=True), "f")]
    I["camera"] = [(_rrect(2.8, 5.6, 14.4, 10.6, 2), "s"), (_circle(10, 10.9, 2.9), "s"), (_poly((7, 5.6), (8.2, 3.6), (11.8, 3.6), (13, 5.6)), "s")]
    I["film"] = [(_rrect(3, 3, 14, 14, 2), "s"), (_poly((7, 3), (7, 17)), "s"), (_poly((13, 3), (13, 17)), "s"),
                 (_poly((3, 10), (7, 10)), "s"), (_poly((13, 10), (17, 10)), "s")]
    I["undo"] = [(_poly((7, 4.5), (3.5, 8), (7, 11.5)), "s"), (_arc(11, 11.5, 5.5, 90, -180), "s"),
                 (_poly((3.5, 8), (11, 8)), "s"), (_poly((11, 17), (8, 17)), "s")]
    I["redo"] = [(_poly((13, 4.5), (16.5, 8), (13, 11.5)), "s"), (_arc(9, 11.5, 5.5, 90, 180), "s"),
                 (_poly((16.5, 8), (9, 8)), "s"), (_poly((9, 17), (12, 17)), "s")]
    I["expand"] = [(_poly((3.5, 8), (3.5, 3.5), (8, 3.5)), "s"), (_poly((12, 3.5), (16.5, 3.5), (16.5, 8)), "s"),
                   (_poly((16.5, 12), (16.5, 16.5), (12, 16.5)), "s"), (_poly((8, 16.5), (3.5, 16.5), (3.5, 12)), "s")]
    I["dice"] = [(_rrect(3.5, 3.5, 13, 13, 3), "s"), (_circle(7, 7, 1.1), "f"), (_circle(13, 13, 1.1), "f"),
                 (_circle(10, 10, 1.1), "f"), (_circle(13, 7, 1.1), "f"), (_circle(7, 13, 1.1), "f")]
    I["lock"] = [(_rrect(4, 9, 12, 8.5, 2), "s"), (_arc(10, 8.6, 3.8, 0, 180), "s"), (_poly((6.2, 8.6), (6.2, 9)), "s"),
                 (_poly((13.8, 8.6), (13.8, 9)), "s")]
    I["unlock"] = [(_rrect(4, 9, 12, 8.5, 2), "s"), (_arc(10, 6.6, 3.8, 0, 180), "s"), (_poly((6.2, 6.6), (6.2, 9)), "s")]
    I["target"] = [(_circle(10, 10, 7), "s"), (_circle(10, 10, 3.6), "s"), (_circle(10, 10, 1), "f")]
    I["thumb_up"] = [(_poly((6.5, 9), (9.5, 3.5), (11, 4), (10.6, 8.2), (15.6, 8.2), (16.4, 9.2), (14.8, 16), (6.5, 16), close=True), "s"),
                     (_rrect(3, 9, 3.5, 7, 0.8), "s")]
    I["thumb_down"] = [(_poly((6.5, 11), (9.5, 16.5), (11, 16), (10.6, 11.8), (15.6, 11.8), (16.4, 10.8), (14.8, 4), (6.5, 4), close=True), "s"),
                       (_rrect(3, 4, 3.5, 7, 0.8), "s")]
    I["sparkle"] = [(_poly((10, 3), (11.4, 8.6), (17, 10), (11.4, 11.4), (10, 17), (8.6, 11.4), (3, 10), (8.6, 8.6), close=True), "f")]
    I["sound"] = [(_poly((3.5, 8), (6.5, 8), (10.5, 4.5), (10.5, 15.5), (6.5, 12), (3.5, 12), close=True), "s"),
                  (_arc(11, 10, 3.2, -50, 100), "s"), (_arc(11, 10, 6, -50, 100), "s")]
    I["mute"] = [(_poly((3.5, 8), (6.5, 8), (10.5, 4.5), (10.5, 15.5), (6.5, 12), (3.5, 12), close=True), "s"),
                 (_poly((13, 8), (17, 12)), "s"), (_poly((17, 8), (13, 12)), "s")]
    I["grid"] = [(_rrect(3, 3, 14, 14, 2), "s"), (_poly((7.7, 3), (7.7, 17)), "s"), (_poly((12.3, 3), (12.3, 17)), "s"),
                 (_poly((3, 7.7), (17, 7.7)), "s"), (_poly((3, 12.3), (17, 12.3)), "s")]
    I["robot"] = [(_rrect(3.5, 6, 13, 10.5, 4), "s"), (_rrect(5.8, 8.4, 8.4, 5, 2), "s"), (_poly((10, 6), (10, 3.2)), "s"),
                  (_circle(10, 2.6, 1.1), "f")]
    I["teach"] = [(_circle(10, 6, 3), "s"), (_poly((4, 17), (4.8, 13.4), (7.5, 11.2), (12.5, 11.2), (15.2, 13.4), (16, 17)), "s")]
    I["mode"] = [(_circle(6, 6, 2.6), "s"), (_circle(14, 14, 2.6), "s"), (_poly((9, 6), (16.5, 6)), "s"),
                 (_poly((3.5, 14), (11, 14)), "s")]
    I["trash"] = [(_poly((4, 5.5), (16, 5.5)), "s"), (_poly((5.5, 5.5), (6.4, 17), (13.6, 17), (14.5, 5.5)), "s"),
                  (_poly((8, 5.5), (8, 3), (12, 3), (12, 5.5)), "s")]
    I["search"] = [(_circle(8.8, 8.8, 5.2), "s"), (_poly((12.6, 12.6), (16.8, 16.8)), "s")]
    I["chart"] = [(_poly((3, 16.5), (17, 16.5)), "s"), (_poly((4, 13), (8, 9), (11, 11.5), (16, 5)), "s")]
    I["warning"] = I["hazard"]
    I["map"] = [(_poly((3, 5), (8, 3), (12, 5), (17, 3), (17, 15), (12, 17), (8, 15), (3, 17), close=True), "s"),
                (_poly((8, 3), (8, 15)), "s"), (_poly((12, 5), (12, 17)), "s")]
    return I


_ICONS: dict = {}


def names() -> list[str]:
    if not _ICONS:
        _ICONS.update(_icons())
    return list(_ICONS)


def paint(p: QPainter, name: str, rect: QRectF, color, stroke: float = 1.6) -> None:
    if not _ICONS:
        _ICONS.update(_icons())
    parts = _ICONS.get(name)
    if not parts:
        return
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = min(rect.width(), rect.height()) / 20.0
    p.translate(rect.center().x() - 10 * s, rect.center().y() - 10 * s)
    p.scale(s, s)
    col = QColor(color)
    pen = QPen(col, stroke, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    for path, mode in parts:
        if mode == "f":
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(col))
        else:
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
    p.restore()


def pixmap(name: str, size: int, color, dpr: float = 2.0, stroke: float = 1.6) -> QPixmap:
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    paint(p, name, QRectF(0, 0, size, size), color, stroke)
    p.end()
    return pm


def icon(name: str, size: int, color) -> QIcon:
    return QIcon(pixmap(name, size, color))
