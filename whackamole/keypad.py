"""Borrow the MX Keypad from Tessera for a game, and give it back.

Tessera normally holds the keypad. Lend() makes it let go until we call
Reclaim(), or until this process leaves the session bus (quits or crashes),
which Tessera notices by itself. Without Tessera running we just open it.
"""

from __future__ import annotations

import json
import logging

import dbus
from PyQt6.QtCore import QObject, Qt, pyqtSignal

from tessera import device as D
from tessera import render as R
from tessera import system

log = logging.getLogger("whackamole.keypad")

MESSAGES = {
    "connected": "Playing on your MX Keypad",
    "absent": "MX Keypad not plugged in. Click the holes to play here",
    "no_permission": "No permission for the keypad. Open Tessera once and click Allow access",
    "busy": "Another app is using the keypad",
    "locked": "Unlock the computer to play on the keypad",
    "old_tessera": "Restart Tessera so it can lend the keypad to games",
    "error": "Keypad error",
    "off": "",
}


class KeypadLink(QObject):
    keys = pyqtSignal(object)        # frozenset of held key indices
    page = pyqtSignal(object)        # frozenset of held page-button CIDs
    changed = pyqtSignal(str, str)   # state, message
    _sig_keys = pyqtSignal(object)
    _sig_page = pyqtSignal(object)
    _sig_lost = pyqtSignal(str)

    def __init__(self, name: str = "Whack-a-mole"):
        super().__init__()
        self.name = name
        self.dev: D.Keypad | None = None
        self.state = "off"
        self.borrowed = False
        q = Qt.ConnectionType.QueuedConnection     # device callbacks arrive on its reader thread
        self._sig_keys.connect(self.keys.emit, q)
        self._sig_page.connect(self.page.emit, q)
        self._sig_lost.connect(self._on_lost, q)

    def _set(self, state: str, detail: str = "") -> None:
        msg = MESSAGES.get(state, state) + (f": {detail}" if detail and state == "error" else "")
        if state != self.state:
            log.info("keypad %s %s", state, detail)
        self.state = state
        self.changed.emit(state, msg)

    def acquire(self) -> bool:
        if self.dev:
            return True
        brightness = None
        if system.service_running():
            try:
                tessera = system.remote()
                out = str(tessera.Lend(self.name))
            except dbus.DBusException as e:
                if "UnknownMethod" in (e.get_dbus_name() or ""):
                    self._set("old_tessera")
                else:
                    self._set("error", e.get_dbus_message() or str(e))
                return False
            if out != "ok":
                self._set(out if out in MESSAGES else "busy")
                return False
            self.borrowed = True
            try:
                brightness = json.loads(str(tessera.Status())).get("brightness")
            except (dbus.DBusException, ValueError):
                pass
        path = D.find_hidraw()
        if not path:
            self._set("absent")
            return False
        if not D.device_accessible(path):
            self._set("no_permission")
            self._give_back()
            return False
        try:
            dev = D.Keypad(path, on_keys=self._sig_keys.emit, on_page=self._sig_page.emit,
                           on_lost=self._sig_lost.emit)
        except D.PermissionDenied:
            self._set("no_permission")
            self._give_back()
            return False
        except D.DeviceError as e:
            self._set("error", str(e))
            self._give_back()
            return False
        self.dev = dev
        try:
            dev.divert_page_buttons(True)
            if brightness:
                dev.set_brightness(max(30, int(brightness)))
            half = R.solid_jpeg(D.PANEL, D.PANEL // 2)
            for y in (0, D.PANEL // 2):     # wipe the bits of panel between the keys too
                dev.write_rect(0, y, D.PANEL, D.PANEL // 2, half)
        except (D.DeviceError, ValueError) as e:
            log.warning("keypad setup: %s", e)
        if self.dev is None:   # lost while setting up
            return False
        self._set("connected")
        return True

    def show(self, index: int, jpeg: bytes) -> None:
        if self.dev:
            self.dev.set_image(index, jpeg)

    def release(self, why: str = "off") -> None:
        dev, self.dev = self.dev, None
        if dev:
            dev.close()            # page buttons go back to normal; Tessera redraws everything
        self._give_back()
        self._set(why)

    def _give_back(self) -> None:
        if not self.borrowed:
            return
        self.borrowed = False
        try:
            system.remote().Reclaim()
        except dbus.DBusException as e:
            log.info("Tessera didn't take the keypad back: %s", e)

    def _on_lost(self, why: str) -> None:
        dev, self.dev = self.dev, None
        if dev:
            dev.close()
        self._set("absent")
