"""Optional, quiet sound cues (off by default). Tones are synthesised once into ~/.cache/detour/sounds.

Played with whichever of pw-play / paplay / aplay exists, in the background,
at most a few per second, and only while DOT moves at a watchable speed.
"""

from __future__ import annotations

import math
import os
import shutil
import struct
import subprocess
import time
import wave
from pathlib import Path

RATE = 44100

# name: [(frequency Hz, duration s)] with a soft attack/decay on each note
CUES = {
    "goal": [(660, 0.07), (880, 0.07), (1320, 0.16)],
    "lava": [(220, 0.12), (165, 0.22)],
    "edit": [(990, 0.05)],
    "discover": [(1180, 0.06), (1570, 0.09)],
    "mode": [(740, 0.05), (990, 0.06)],
}


def _cache() -> Path:
    d = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "detour" / "sounds"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _synth(path: Path, notes, volume: float) -> None:
    frames = bytearray()
    for f, dur in notes:
        n = int(RATE * dur)
        for i in range(n):
            t = i / RATE
            env = min(1.0, i / (0.008 * RATE)) * math.exp(-3.2 * t / dur)
            v = env * (0.8 * math.sin(2 * math.pi * f * t) + 0.2 * math.sin(4 * math.pi * f * t))
            frames += struct.pack("<h", int(max(-1.0, min(1.0, v * volume)) * 32767))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(bytes(frames))


class Sounds:
    def __init__(self, enabled: bool = False, volume: float = 0.6):
        self.enabled = enabled
        self.volume = volume
        self.player = next((shutil.which(p) for p in ("pw-play", "paplay", "aplay") if shutil.which(p)), None)
        self._last = 0.0
        self._files: dict = {}

    def available(self) -> bool:
        return self.player is not None

    def _file(self, name: str) -> Path:
        key = (name, round(self.volume, 2))
        p = self._files.get(key)
        if p is None:
            p = _cache() / f"{name}-{int(self.volume * 100)}.wav"
            if not p.exists():
                _synth(p, CUES[name], 0.35 * self.volume)
            self._files[key] = p
        return p

    def play(self, name: str) -> None:
        if not self.enabled or self.player is None or name not in CUES:
            return
        now = time.monotonic()
        if now - self._last < 0.12:
            return
        self._last = now
        try:
            subprocess.Popen([self.player, str(self._file(name))], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            self.player = None

    def on_record(self, rec, watchable: bool) -> None:
        if not self.enabled or not watchable or rec is None:
            return
        if rec.kind == "edit":
            self.play("edit")
        elif rec.kind == "step" and rec.term:
            self.play("goal" if rec.r > 0 else "lava")
        elif rec.kind == "step" and rec.u is not None and rec.u.kind == "td" and rec.u.td > 0.3:
            self.play("discover")
