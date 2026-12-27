"""Little synthesized sound effects, written once as WAV files and played with PipeWire.

No audio library needed: PyQt6's multimedia module isn't installed on every
system, so each sound is a short-lived `pw-play` (or `paplay` / `aplay`).
"""

from __future__ import annotations

import math
import os
import random
import shutil
import struct
import subprocess
import wave

RATE = 22050
VERSION = 1


def _tone(f0, f1, dur, wave_="sine", vol=.3, delay=0.0):
    out = []
    phase = 0.0
    n = int(RATE * dur)
    for k in range(n):
        t = k / n
        f = f0 * (f1 / f0) ** t
        phase += f / RATE
        x = phase % 1.0
        if wave_ == "sine":
            v = math.sin(2 * math.pi * x)
        elif wave_ == "square":
            v = 1.0 if x < .5 else -1.0
        elif wave_ == "tri":
            v = 4 * abs(x - .5) - 1
        else:  # saw
            v = 2 * x - 1
        out.append(v * vol * (1 - t) ** 2)
    return int(delay * RATE), out


def _noise(dur, vol=.3, smooth=.3, delay=0.0, seed=1):
    rnd = random.Random(seed)
    out, y = [], 0.0
    n = int(RATE * dur)
    for k in range(n):
        y += smooth * ((rnd.random() * 2 - 1) - y)   # one-pole low-pass
        out.append(y * vol * 3 * (1 - k / n) ** 2)
    return int(delay * RATE), out


def _mix(*parts):
    length = max(start + len(s) for start, s in parts)
    buf = [0.0] * length
    for start, s in parts:
        for k, v in enumerate(s):
            buf[start + k] += v
    return buf


SOUNDS = {
    "pop":   lambda: _mix(_tone(260, 560, .09, "sine", .18)),
    "bonk":  lambda: _mix(_tone(620, 150, .15, "tri", .55), _noise(.05, .35, .6)),
    "gold":  lambda: _mix(_tone(600, 200, .12, "tri", .45),
                          *[_tone(f, f * 1.01, .14, "square", .07, k * .06) for k, f in enumerate((880, 1175, 1568, 2093))]),
    "boom":  lambda: _mix(_noise(.6, .7, .08, seed=3), _tone(140, 38, .5, "saw", .3)),
    "whiff": lambda: _mix(_noise(.13, .22, .12, seed=5)),
    "lost":  lambda: _mix(_tone(400, 200, .2, "square", .06)),
    "combo": lambda: _mix(*[_tone(f, f, .09, "square", .06, k * .05) for k, f in enumerate((660, 880, 1320))]),
    "tick":  lambda: _mix(_tone(1200, 1200, .04, "square", .06)),
    "beep":  lambda: _mix(_tone(520, 520, .15, "square", .1)),
    "go":    lambda: _mix(_tone(880, 880, .3, "square", .1)),
    "pause": lambda: _mix(_tone(660, 440, .14, "tri", .2)),
    "end":   lambda: _mix(*[_tone(f, f, .18, "tri", .25, k * .13) for k, f in enumerate((784, 659, 523, 392))]),
    "best":  lambda: _mix(*[_tone(f, f, .16, "square", .08, .7 + k * .08) for k, f in enumerate((523, 659, 784, 1047, 1319))]),
}


def _write(path, samples):
    peak = max(1e-6, max(abs(v) for v in samples))
    gain = min(1.0, .95 / peak)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<h", int(max(-1, min(1, v * gain)) * 32767)) for v in samples))


class Sounds:
    def __init__(self, cache_dir: str):
        self.dir = os.path.join(cache_dir, f"sounds-v{VERSION}")
        self.muted = False
        self._procs: list = []
        self.player = next(([p] if p != "aplay" else [p, "-q"] for p in ("pw-play", "paplay", "aplay")
                            if shutil.which(p)), None)
        os.makedirs(self.dir, exist_ok=True)
        for name, make in SOUNDS.items():
            path = self.path(name)
            if not os.path.exists(path):
                _write(path + ".tmp", make())
                os.replace(path + ".tmp", path)

    def path(self, name: str) -> str:
        return os.path.join(self.dir, name + ".wav")

    def play(self, name: str) -> None:
        if self.muted or not self.player or name not in SOUNDS:
            return
        self._procs = [p for p in self._procs if p.poll() is None]   # reap finished players
        try:
            self._procs.append(subprocess.Popen(self.player + [self.path(name)], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True))
        except OSError:
            pass
