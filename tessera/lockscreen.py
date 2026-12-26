"""Keypad lock screen: a wallpaper split across the nine keys, and a secret key
sequence that unlocks the computer.

The sequence is never stored: settings keep a salted PBKDF2 hash and its length.
Unlocking asks logind to unlock the session (the same request `loginctl
unlock-session` makes; KDE's lock screen honours it), so no password is needed.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import math
import os
import random
import secrets
import subprocess
import time

from PyQt6.QtCore import QPointF, QRect, QRectF, Qt
from PyQt6.QtGui import (QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen,
                         QRadialGradient)

from . import device as D

log = logging.getLogger(__name__)

PBKDF2_ROUNDS = 200_000
MIN_LEN, MAX_LEN = 4, 12
RESET_AFTER = 5.0          # seconds without a press before the typed sequence is forgotten
MAX_FAILS = 5              # wrong attempts before a lockout
LOCKOUT_FIRST = 30.0       # seconds; doubles with each further lockout


# --------------------------------------------------------------------------
# secret sequence
# --------------------------------------------------------------------------

def _digest(seq, salt: bytes) -> str:
    data = ",".join(str(int(i)) for i in seq).encode()
    return hashlib.pbkdf2_hmac("sha256", data, salt, PBKDF2_ROUNDS).hex()


def make_secret(seq) -> dict:
    seq = [int(i) for i in seq]
    if not MIN_LEN <= len(seq) <= MAX_LEN or any(not 0 <= i < D.KEY_COUNT for i in seq):
        raise ValueError(f"a sequence is {MIN_LEN}-{MAX_LEN} presses of keys 1-9")
    salt = secrets.token_bytes(16)
    return {"salt": salt.hex(), "hash": _digest(seq, salt), "len": len(seq)}


def is_set(secret: dict | None) -> bool:
    return bool(secret and secret.get("hash") and secret.get("salt") and secret.get("len"))


def matches(seq, secret: dict | None) -> bool:
    if not is_set(secret) or len(seq) != int(secret["len"]):
        return False
    try:
        salt = bytes.fromhex(secret["salt"])
    except ValueError:
        return False
    return hmac.compare_digest(_digest(seq, salt), secret["hash"])


class SequenceLock:
    """Collects presses while locked and judges them against the stored hash."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.buf: list[int] = []
        self.last = 0.0
        self.fails = 0
        self.lockouts = 0
        self.locked_until = 0.0

    def reset(self) -> None:
        self.buf = []

    def lockout_left(self) -> float:
        return max(0.0, self.locked_until - self.clock())

    def press(self, index: int, secret: dict) -> str:
        """Returns 'progress', 'ok', 'wrong', 'lockout' or 'unset'."""
        if not is_set(secret):
            return "unset"
        now = self.clock()
        if now < self.locked_until:
            return "lockout"
        if self.buf and now - self.last > RESET_AFTER:
            self.buf = []
        self.last = now
        self.buf.append(int(index))
        if len(self.buf) < int(secret["len"]):
            return "progress"
        ok = matches(self.buf, secret)
        self.buf = []
        if ok:
            self.fails = self.lockouts = 0
            return "ok"
        self.fails += 1
        if self.fails >= MAX_FAILS:
            self.fails = 0
            self.locked_until = now + LOCKOUT_FIRST * (2 ** self.lockouts)
            self.lockouts += 1
            return "lockout"
        return "wrong"


# --------------------------------------------------------------------------
# unlocking
# --------------------------------------------------------------------------

def _session_id() -> str:
    sid = os.environ.get("XDG_SESSION_ID", "")
    if sid:
        return sid
    out = subprocess.run(["loginctl", "show-user", str(os.getuid()), "-p", "Display", "--value"],
                         capture_output=True, text=True, timeout=5)
    return out.stdout.strip()


def unlock_session() -> None:
    """Ask logind to unlock this user's graphical session."""
    sid = _session_id()
    if not sid:
        raise RuntimeError("couldn't find the login session")
    r = subprocess.run(["loginctl", "unlock-session", sid], capture_output=True, text=True, timeout=10)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or "loginctl failed").strip())
    log.info("asked logind to unlock session %s", sid)


# --------------------------------------------------------------------------
# wallpaper
# --------------------------------------------------------------------------

def builtin_art(size: int = D.PANEL) -> QImage:
    """A night sky with an aurora over mountains (deterministic)."""
    img = QImage(size, size, QImage.Format.Format_RGB32)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = size / 480.0
    sky = QLinearGradient(0, 0, 0, size)
    sky.setColorAt(0.0, QColor("#03040f"))
    sky.setColorAt(0.45, QColor("#0b1438"))
    sky.setColorAt(0.8, QColor("#1d1250"))
    sky.setColorAt(1.0, QColor("#2a0f3d"))
    p.fillRect(0, 0, size, size, sky)

    rnd = random.Random(7)
    p.setPen(Qt.PenStyle.NoPen)
    for _ in range(170):
        x, y = rnd.uniform(0, size), rnd.uniform(0, size * 0.75)
        r = rnd.choice((0.6, 0.8, 1.0, 1.0, 1.4, 2.0)) * s
        p.setBrush(QColor(255, 255, rnd.randint(200, 255), rnd.randint(110, 255)))
        p.drawEllipse(QPointF(x, y), r, r)

    # aurora: soft overlapping curtains
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
    curtains = [("#22ffb0", 150, 0.0, 60), ("#1ad5ff", 190, 1.7, 45), ("#b45cff", 120, 3.1, 40),
                ("#3dff7a", 230, 4.4, 35)]
    for colour, base, phase, alpha in curtains:
        c = QColor(colour)
        for k in range(18):
            path = QPainterPath()
            off = k * 4 * s
            path.moveTo(-10, (base + off) * s)
            for xi in range(0, 500, 10):
                y = base + 38 * math.sin(xi / 70 + phase) + 18 * math.sin(xi / 23 + phase * 2) + off
                path.lineTo(xi * s, y * s)
            col = QColor(c)
            col.setAlpha(max(4, alpha - k * 3))
            pen = QPen(col, 9 * s)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

    # moon glow
    glow = QRadialGradient(QPointF(380 * s, 80 * s), 70 * s)
    glow.setColorAt(0, QColor(255, 244, 214, 255))
    glow.setColorAt(0.22, QColor(255, 240, 200, 230))
    glow.setColorAt(0.3, QColor(255, 230, 190, 60))
    glow.setColorAt(1, QColor(255, 230, 190, 0))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(glow)
    p.drawEllipse(QPointF(380 * s, 80 * s), 70 * s, 70 * s)

    # mountain ranges, far to near
    for colour, pts in (
        ("#2e2766", [(0, 360), (60, 300), (120, 335), (190, 270), (260, 330), (330, 285), (400, 320),
                     (480, 280)]),
        ("#1b1844", [(0, 400), (70, 345), (140, 380), (220, 330), (300, 385), (370, 350), (430, 375),
                     (480, 350)]),
        ("#0a0a1e", [(0, 440), (90, 400), (170, 430), (250, 395), (340, 435), (420, 405), (480, 425)]),
    ):
        path = QPainterPath()
        path.moveTo(0, size)
        for x, y in pts:
            path.lineTo(x * s, y * s)
        path.lineTo(size, size)
        path.closeSubpath()
        p.fillPath(path, QColor(colour))
    p.end()
    return img


def load_wallpaper(path: str) -> QImage:
    """The panel-sized (480x480) image: the user's picture, cropped to cover, or the built-in art."""
    if path:
        img = QImage(os.path.expanduser(path))
        if not img.isNull():
            scaled = img.scaled(D.PANEL, D.PANEL, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                Qt.TransformationMode.SmoothTransformation)
            x = (scaled.width() - D.PANEL) // 2
            y = (scaled.height() - D.PANEL) // 2
            return scaled.copy(x, y, D.PANEL, D.PANEL).convertToFormat(QImage.Format.Format_RGB32)
        log.warning("lock screen picture can't be read; using the built-in one")
    return builtin_art()


def tiles(panel: QImage) -> list[QImage]:
    """Cut the panel picture into what each key window shows."""
    out = []
    for i in range(D.KEY_COUNT):
        x, y = D.key_origin(i)
        out.append(panel.copy(QRect(x, y, D.KEY_SIZE, D.KEY_SIZE)))
    return out


EFFECTS = {
    "press": (QColor(255, 255, 255, 90), QColor(255, 255, 255, 230)),
    "wrong": (QColor(255, 30, 30, 120), QColor(255, 60, 60, 255)),
    "ok": (QColor(40, 255, 120, 110), QColor(80, 255, 150, 255)),
    "lockout": (QColor(120, 0, 0, 150), None),
}


def effect(tile: QImage, kind: str) -> QImage:
    """Tile with a feedback tint (press / wrong / ok / lockout)."""
    if kind not in EFFECTS:
        return tile
    fill, ring = EFFECTS[kind]
    img = tile.copy()
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.fillRect(img.rect(), fill)
    if ring is not None:
        p.setPen(QPen(ring, 6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(3, 3, img.width() - 6, img.height() - 6), 14, 14)
    p.end()
    return img


def preview(panel: QImage, size: int = 240) -> QImage:
    """What the keypad will look like: the key windows on a black panel."""
    img = QImage(D.PANEL, D.PANEL, QImage.Format.Format_RGB32)
    img.fill(QColor("#000000"))
    p = QPainter(img)
    for i, t in enumerate(tiles(panel)):
        x, y = D.key_origin(i)
        p.drawImage(x, y, t)
    p.end()
    return img.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                      Qt.TransformationMode.SmoothTransformation)
