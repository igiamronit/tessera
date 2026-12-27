"""What keypad presses mean. Shared by the physical keypad and its on-screen twin.

Interaction modes (cycle with a long press on ◀):

  EDIT     tap: use the current tool on that cell (same tool again removes it)
           hold: cycle the cell through the cell types
           double: put the goal there
           ◀ / ▶: previous / next tool          hold ▶: play / pause
  TRAIN    tap: empty cell → wall, wall → empty
           hold: inspect the cell
           double: cycle reward → hazard → empty
           ◀ / ▶: previous / next visualisation  hold ▶: play / pause
  TEACH    ◀: negative feedback   ▶: positive feedback (for DOT's latest move)
           tap: inspect             hold ▶: play / pause
  INSPECT  editing locked: every press only inspects
           ◀ / ▶: previous / next visualisation

The "alt" mapping makes TRAIN safer for demos: tap inspects and only a
double press toggles a wall.
"""

from __future__ import annotations

import time
from typing import Callable, Optional

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from ..core.world import BONUS, FLOOR, GOAL, ICE, KIND_LABELS, LAVA, MUD, PENALTY, WALL, WorldError
from ..hw.gestures import Gestures
from . import theme as T
from .controller import TOOLS, Controller
from .scene import MODE_LABELS, MODES

INTERACTION = ["train", "edit", "teach", "inspect"]
INTERACTION_LABELS = {"edit": "Edit", "train": "Train", "teach": "Teach", "inspect": "Inspect"}
INTERACTION_COLORS = {"edit": T.AMBER, "train": T.AGENT, "teach": T.MINT, "inspect": T.VIOLET}
CYCLE = [FLOOR, WALL, GOAL, LAVA, BONUS, PENALTY, MUD, ICE]


class KeypadLogic(QObject):
    changed = pyqtSignal()                 # mode / banner changed
    flash = pyqtSignal(str, str)           # (title, colour) shown on the keys for a moment
    pressed = pyqtSignal(object)           # set of held key indices (for visual acknowledgement)
    key_feedback = pyqtSignal(int, str)    # key index, colour: brief acknowledgement ring

    def __init__(self, ctl: Controller, cell_at_key: Callable[[int], Optional[int]],
                 double_ms: int = 260, hold_ms: int = 520, mapping: str = "default"):
        super().__init__()
        self.ctl = ctl
        self.cell_at_key = cell_at_key
        self.mode = "train"
        self.mapping = mapping
        self.gest = Gestures(double_ms, hold_ms)
        self.page = Gestures(0, hold_ms)
        self.timer = QTimer(self)
        self.timer.setInterval(20)
        self.timer.timeout.connect(self._tick)      # runs only while a gesture is undecided

    def configure(self, double_ms: int, hold_ms: int, mapping: str) -> None:
        self.gest = Gestures(double_ms, hold_ms)
        self.page = Gestures(0, hold_ms)
        self.mapping = mapping

    def banner(self) -> tuple[str, str]:
        m = self.mode
        if self.ctl.edit_locked and m in ("edit", "train"):
            return f"Keypad · {INTERACTION_LABELS[m]} (locked: presses inspect)", T.VIOLET
        hint = {
            "edit": f"tap: {dict((t[0], t[1]) for t in TOOLS)[self.ctl.tool]} · hold: cycle · ◀▶ tool",
            "train": ("tap: inspect · double: wall" if self.mapping == "alt" else "tap: wall · hold: inspect · double: reward")
                     + " · ◀▶ view",
            "teach": "◀ bad move · ▶ good move",
            "inspect": "presses inspect · ◀▶ view",
        }[m]
        return f"Keypad · {INTERACTION_LABELS[m]} · {hint}", INTERACTION_COLORS[m]

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        self.flash.emit(INTERACTION_LABELS[mode].upper(), INTERACTION_COLORS[mode])
        self.changed.emit()

    def cycle_mode(self) -> None:
        self.set_mode(INTERACTION[(INTERACTION.index(self.mode) + 1) % len(INTERACTION)])

    # ---- input --------------------------------------------------------------
    def keys_held(self, held: set) -> None:
        """The full set of held keys, as the keypad reports it."""
        now = time.monotonic()
        prev = self.gest.held()
        for k in held - prev:
            self._handle(self.gest.down(k, now))
        for k in prev - held:
            self._handle(self.gest.up(k, now))
        self.pressed.emit(set(held))
        self._arm()

    def key(self, k: int, down: bool) -> None:
        held = set(self.gest.held())
        held.add(k) if down else held.discard(k)
        self.keys_held(held)

    def pages_held(self, held: set) -> None:
        now = time.monotonic()
        prev = self.page.held()
        for side in held - prev:
            self._page_events(self.page.down(side, now))
        for side in prev - held:
            self._page_events(self.page.up(side, now))
        self._arm()

    def _arm(self) -> None:
        if (self.gest.pending() or self.page.pending()) and not self.timer.isActive():
            self.timer.start()

    def page_click(self, side: str) -> None:
        """A complete click from the on-screen twin."""
        self._page_action(side, "tap")

    def _tick(self) -> None:
        now = time.monotonic()
        self._handle(self.gest.tick(now))
        self._page_events(self.page.tick(now))
        if not (self.gest.pending() or self.page.pending()):
            self.timer.stop()

    def _page_events(self, events) -> None:
        for kind, side in events:
            if kind in ("tap", "hold"):
                self._page_action(side, kind)

    def _handle(self, events) -> None:
        for kind, k in events:
            if kind == "press":
                self.key_feedback.emit(k, "#FFFFFF")
            elif kind in ("tap", "double", "hold"):
                self._key_action(k, kind)

    # ---- actions ------------------------------------------------------------
    def _page_action(self, side: str, kind: str) -> None:
        ctl = self.ctl
        if kind == "hold":
            if side == "left":
                self.cycle_mode()
            else:
                ctl.toggle()
            return
        d = -1 if side == "left" else 1
        if self.mode == "teach":
            ctl.feedback(side == "right")
            return
        if self.mode == "edit" and not ctl.edit_locked:
            ctl.cycle_tool(d)
            label = dict((t[0], t[1]) for t in TOOLS)[ctl.tool]
            self.flash.emit(label.upper(), T.AMBER)
            self.changed.emit()
            return
        i = MODES.index(ctl.mode)
        ctl.set_mode(MODES[(i + d) % len(MODES)])
        self.flash.emit(MODE_LABELS[ctl.mode].upper(), T.VIOLET)

    def _key_action(self, k: int, kind: str) -> None:
        ctl = self.ctl
        s = self.cell_at_key(k)
        if s is None:
            return
        w = ctl.session.world
        mode = self.mode
        locked = ctl.edit_locked or mode in ("inspect", "teach")
        if locked:
            ctl.select(s) if ctl.selected != s else ctl._bump("select")
            self.key_feedback.emit(k, T.VIOLET)
            return
        if mode == "edit":
            if kind == "tap":
                ctl.apply_tool(s)
            elif kind == "double":
                ctl.apply_tool(s, "goal")
            elif kind == "hold":
                cur = w.kind(s)
                nxt = CYCLE[(CYCLE.index(cur) + 1) % len(CYCLE)] if cur in CYCLE else FLOOR
                if s == w.start and nxt in (WALL, GOAL, LAVA):
                    nxt = BONUS
                self._set(s, nxt)
            self.key_feedback.emit(k, T.AMBER)
            return
        # train
        if self.mapping == "alt":
            if kind == "tap":
                ctl.select(s)
                self.key_feedback.emit(k, T.VIOLET)
            elif kind == "double":
                self._set(s, FLOOR if w.kind(s) == WALL else WALL)
            elif kind == "hold":
                self._cycle_reward(s)
            return
        if kind == "tap":
            if w.kind(s) == WALL:
                self._set(s, FLOOR)
            elif w.kind(s) == FLOOR:
                self._set(s, WALL)
            else:
                ctl.select(s)
                ctl.toast.emit("info", f"That's {KIND_LABELS[w.kind(s)].lower()}. Tap places walls only on empty "
                                       "floor; double-press cycles reward/hazard.")
        elif kind == "hold":
            ctl.select(s)
            self.key_feedback.emit(k, T.VIOLET)
        elif kind == "double":
            self._cycle_reward(s)

    def _cycle_reward(self, s):
        w = self.ctl.session.world
        cur = w.kind(s)
        nxt = {FLOOR: BONUS, BONUS: PENALTY, PENALTY: FLOOR, WALL: BONUS}.get(cur, FLOOR)
        self._set(s, nxt)

    def _set(self, s: int, kind: str) -> None:
        ctl = self.ctl
        tool = {FLOOR: "eraser", WALL: "wall", GOAL: "goal", LAVA: "lava", BONUS: "reward", PENALTY: "hazard",
                MUD: "terrain", ICE: "ice"}[kind]
        if kind == FLOOR:
            ctl.apply_tool(s, "eraser")
            return
        if ctl.session.world.kind(s) == kind:
            return
        ctl.apply_tool(s, tool)
