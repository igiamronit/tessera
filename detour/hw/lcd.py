"""Render DETOUR's world onto the keypad's 480×480 panel and cut it into key JPEGs.

The whole panel is painted once with the same scene code as the desktop twin
(``KeypadGeom`` uses the real key size and pitch), then each 118×118 key
window is cropped out. Because the geometry is physical, a trail drawn from
one key to the next lines up across the plastic gap between them.

Only tiles whose bytes changed are queued, and the device keeps just the
newest image per key, so a busy scene never builds a backlog.
"""

from __future__ import annotations

import time
from typing import Optional

from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QImage, QPainter, QPen

from . import device as D

PANEL = D.PANEL
KEY = D.KEY_SIZE
PITCH = 158
ORIGIN = (23, 6)


def key_origin(k: int) -> tuple[int, int]:
    r, c = divmod(k, 3)
    return ORIGIN[0] + c * PITCH, ORIGIN[1] + r * PITCH


def to_jpeg(img: QImage, limit: int = D.MAX_SINGLE_JPEG) -> bytes:
    """Baseline JPEG that fits in a single image packet (Qt writes baseline unless asked otherwise)."""
    data = b""
    for q in (88, 80, 72, 64, 55, 45, 35, 25):
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(buf, "JPG", q)
        buf.close()
        data = bytes(ba)
        if len(data) <= limit:
            return data
    return data


def solid_jpeg(color: str = "#000000") -> bytes:
    img = QImage(KEY, KEY, QImage.Format.Format_RGB32)
    img.fill(QColor(color))
    return to_jpeg(img)


class LcdRenderer:
    """Paints frames into a panel image and returns the per-key JPEGs that changed."""

    def __init__(self):
        self.panel = QImage(PANEL, PANEL, QImage.Format.Format_RGB32)
        self.last: list[Optional[bytes]] = [None] * 9
        self.raw: list[Optional[QImage]] = [None] * 9     # pixels of what was last sent, per key
        self.sent_at = [0.0] * 9
        self.flash: Optional[tuple[str, str, float]] = None      # (title, colour, until)
        self.acks: dict[int, tuple[str, float]] = {}               # key -> (colour, until)

    def reset(self) -> None:
        self.last = [None] * 9
        self.raw: list[Optional[QImage]] = [None] * 9
        self.sent_at = [0.0] * 9

    def show_flash(self, title: str, color: str, seconds: float = 0.9) -> None:
        self.flash = (title, color, time.monotonic() + seconds)

    def ack(self, k: int, color: str, seconds: float = 0.35) -> None:
        self.acks[k] = (color, time.monotonic() + seconds)

    def animating(self) -> bool:
        now = time.monotonic()
        return bool((self.flash and self.flash[2] > now) or any(u > now for _, u in self.acks.values()))

    def render(self, paint_fn) -> QImage:
        """``paint_fn(painter)`` draws the scene in panel coordinates."""
        img = self.panel
        img.fill(QColor("#000000"))
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        paint_fn(p)
        self._paint_extras(p)
        p.end()
        return img

    def _paint_extras(self, p: QPainter) -> None:
        now = time.monotonic()
        for k, (color, until) in list(self.acks.items()):
            if until <= now:
                del self.acks[k]
                continue
            x, y = key_origin(k)
            a = max(0.0, min(1.0, (until - now) / 0.35))
            c = QColor(color)
            c.setAlphaF(0.9 * a)
            p.setPen(QPen(c, 6))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(x + 4, y + 4, KEY - 8, KEY - 8), 14, 14)
        if self.flash and self.flash[2] > now:
            title, color, until = self.flash
            # the card spans the middle row; the gaps cut it, which reads fine on the device
            c = QColor(color)
            bg = QColor("#000000")
            bg.setAlphaF(0.82)
            p.fillRect(QRectF(0, ORIGIN[1] + PITCH, PANEL, KEY), bg)
            p.setPen(QPen(c, 4))
            y = ORIGIN[1] + PITCH
            p.drawLine(QPointF(ORIGIN[0] + 8, y + 10), QPointF(ORIGIN[0] + 2 * PITCH + KEY - 8, y + 10))
            p.drawLine(QPointF(ORIGIN[0] + 8, y + KEY - 10), QPointF(ORIGIN[0] + 2 * PITCH + KEY - 8, y + KEY - 10))
            # one word per key keeps text legible across the gaps
            words = title.split()
            if len(words) > 3:
                words = [" ".join(words[:-2]), words[-2], words[-1]]
            slots = {0: [], 1: [1], 2: [0, 2], 3: [0, 1, 2]}[len(words)]
            from ..ui import theme as T
            for slot, w in zip(slots, words):
                x, _ = key_origin(slot)
                size = 30
                while size > 12:
                    f = T.font(size, 700)
                    p.setFont(f)
                    if p.fontMetrics().horizontalAdvance(w) <= KEY - 14:
                        break
                    size -= 2
                p.setPen(c)
                p.drawText(QRectF(x, y, KEY, KEY), Qt.AlignmentFlag.AlignCenter, w)
        elif self.flash:
            self.flash = None

    def changed(self, img: QImage) -> dict[int, QImage]:
        """Keys whose pixels differ from what was last sent (cheap: no JPEG encoding)."""
        out = {}
        for k in range(9):
            x, y = key_origin(k)
            tile = img.copy(x, y, KEY, KEY)
            if self.raw[k] is None or tile != self.raw[k]:
                out[k] = tile
        return out

    def commit(self, k: int, tile: QImage) -> bytes:
        """Encode a key that is about to be sent, and remember it as shown."""
        data = to_jpeg(tile)
        self.raw[k] = tile
        self.last[k] = data
        self.sent_at[k] = time.monotonic()
        return data

    def tiles(self, img: QImage, force: bool = False) -> list[tuple[int, bytes]]:
        out = []
        for k in range(9):
            x, y = key_origin(k)
            data = to_jpeg(img.copy(x, y, KEY, KEY))
            if force or data != self.last[k]:
                self.last[k] = data
                out.append((k, data))
        return out
