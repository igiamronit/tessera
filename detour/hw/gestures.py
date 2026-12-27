"""Tap / double-press / hold recognition for keypad keys. Pure and time-injected (testable).

A single tap is only reported once the double-press window has passed
without a second press, so a double press never also fires a single tap.
Callers that want a snappy single tap can set ``double_ms = 0`` (then
doubles are never reported). A hold fires while the key is still down,
once it has been held ``hold_ms``; releasing it afterwards reports nothing.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class _Key:
    down_t: float = -1.0
    held_fired: bool = False
    pending_up: float = -1.0      # release time of a first tap waiting for a possible second
    second: bool = False          # the current press is the second of a double


class Gestures:
    def __init__(self, double_ms: int = 260, hold_ms: int = 520):
        self.double = double_ms / 1000.0
        self.hold = hold_ms / 1000.0
        self.keys: dict = {}

    def _k(self, key) -> _Key:
        if key not in self.keys:
            self.keys[key] = _Key()
        return self.keys[key]

    def down(self, key, t: float) -> list:
        k = self._k(key)
        out = [("press", key)]
        if k.down_t >= 0:          # already down: ignore repeats
            return []
        k.down_t = t
        k.held_fired = False
        if k.pending_up >= 0 and t - k.pending_up <= self.double:
            k.second = True
            k.pending_up = -1.0
        else:
            if k.pending_up >= 0:     # the old tap expired without a tick: report it first
                out.insert(0, ("tap", key))
                k.pending_up = -1.0
            k.second = False
        return out

    def up(self, key, t: float) -> list:
        k = self._k(key)
        if k.down_t < 0:
            return []
        out = [("release", key)]
        if k.held_fired:
            pass
        elif t - k.down_t >= self.hold:
            out.append(("hold", key))
        elif k.second:
            out.append(("double", key))
        elif self.double <= 0:
            out.append(("tap", key))
        else:
            k.pending_up = t
        k.down_t = -1.0
        k.second = False
        k.held_fired = False
        return out

    def tick(self, t: float) -> list:
        out = []
        for key, k in self.keys.items():
            if k.down_t >= 0 and not k.held_fired and t - k.down_t >= self.hold:
                k.held_fired = True
                k.pending_up = -1.0
                out.append(("hold", key))
            if k.pending_up >= 0 and t - k.pending_up > self.double:
                k.pending_up = -1.0
                out.append(("tap", key))
        return out

    def held(self) -> set:
        return {key for key, k in self.keys.items() if k.down_t >= 0}

    def pending(self) -> bool:
        """True while tick() may still report something (a key is down or a tap awaits its window)."""
        return any(k.down_t >= 0 or k.pending_up >= 0 for k in self.keys.values())

    def reset(self) -> None:
        self.keys.clear()
