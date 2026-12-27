"""Who owns the keypad, and how DETOUR borrows it safely.

Tessera (the user's daily keypad app) keeps the keypad open all the time.
Opening the hidraw node a second time *works*, but both programs would then
draw on the keys and read the presses, which is exactly the fight we must
avoid. So:

* If Tessera is running and offers ``Lend``/``Reclaim`` on D-Bus, DETOUR asks
  it to lend the keypad. Tessera stops drawing and closes the device, and
  takes it back on ``Reclaim``, or by itself if DETOUR's bus connection
  disappears (quit or crash). Tessera refuses while the screen is locked,
  because its keys unlock the computer.
* If Tessera is running without that API, DETOUR does not touch the device:
  it explains how to quit Tessera from its tray, and nothing else.
* If any other process has the device open, DETOUR names it and waits.
* DETOUR never kills, restarts or reconfigures other programs.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from typing import Optional

from PyQt6.QtDBus import QDBusConnection, QDBusInterface, QDBusMessage

from . import device as D

log = logging.getLogger("detour.link")

TESSERA = ("org.tessera.Tessera", "/Tessera", "org.tessera.Tessera")
APP_NAME = "DETOUR"


@dataclass
class Probe:
    present: bool = False
    path: Optional[str] = None
    accessible: bool = False
    tessera: bool = False
    tessera_lends: bool = False
    tessera_status: dict = field(default_factory=dict)
    holders: list = field(default_factory=list)       # [(pid, name)] other processes with the device open


def device_holders(path: str) -> list[tuple[int, str]]:
    """Processes (that we may inspect) holding the hidraw node open, except ourselves."""
    out = []
    me = os.getpid()
    try:
        pids = [int(p) for p in os.listdir("/proc") if p.isdigit()]
    except OSError:
        return out
    for pid in pids:
        if pid == me:
            continue
        fd_dir = f"/proc/{pid}/fd"
        try:
            for fd in os.listdir(fd_dir):
                try:
                    if os.readlink(f"{fd_dir}/{fd}") == path:
                        try:
                            with open(f"/proc/{pid}/comm") as f:
                                name = f.read().strip()
                        except OSError:
                            name = "?"
                        try:
                            with open(f"/proc/{pid}/cmdline", "rb") as f:
                                cmd = f.read().replace(b"\0", b" ").decode(errors="replace")
                            if "tessera" in cmd:
                                name = "Tessera"
                            elif "whackamole" in cmd:
                                name = "Whack-a-mole"
                        except OSError:
                            pass
                        out.append((pid, name))
                        break
                except OSError:
                    continue
        except OSError:
            continue
    return out


def _tessera() -> Optional[QDBusInterface]:
    bus = QDBusConnection.sessionBus()
    if not bus.isConnected():
        return None
    reply = bus.interface().isServiceRegistered(TESSERA[0])
    if not reply.isValid() or not reply.value():
        return None
    iface = QDBusInterface(*TESSERA, bus)
    return iface if iface.isValid() else None


def tessera_running() -> bool:
    return _tessera() is not None


def _call(iface: QDBusInterface, method: str, *args):
    msg = iface.call(method, *args)
    if msg.type() == QDBusMessage.MessageType.ErrorMessage:
        return None, msg.errorName()
    a = msg.arguments()
    return (a[0] if a else None), ""


def probe() -> Probe:
    pr = Probe()
    pr.path = D.find_hidraw()
    pr.present = pr.path is not None
    if pr.present:
        pr.accessible = D.device_accessible(pr.path)
        pr.holders = device_holders(pr.path)
    t = _tessera()
    if t is not None:
        pr.tessera = True
        st, err = _call(t, "Status")
        if st:
            try:
                pr.tessera_status = json.loads(str(st))
            except ValueError:
                pass
        intro = QDBusInterface(TESSERA[0], TESSERA[1], "org.freedesktop.DBus.Introspectable",
                               QDBusConnection.sessionBus())
        xml, _ = _call(intro, "Introspect")
        pr.tessera_lends = bool(xml) and 'name="Lend"' in str(xml)
    return pr


EXPLAIN = {
    "connected": "DETOUR is showing on your MX Keypad.",
    "absent": "No MX Keypad found. Plug it in, then click Connect. Everything works in the simulator meanwhile.",
    "no_permission": "This user can't open the keypad. Tessera's setup/grant-access.sh adds the udev rule; "
                     "DETOUR uses the same access.",
    "locked": "The screen is locked. Tessera uses the keys to unlock it, so DETOUR waits until you unlock.",
    "busy": "Another app is using the keypad",
    "tessera_old": "Tessera is running but can't lend the keypad. Quit Tessera from its tray icon "
                   "(right-click → Quit), then click Connect. DETOUR won't stop it for you.",
    "error": "The keypad reported an error.",
}


class KeypadOwnership:
    """Acquire and release the device. Callbacks run on the device's reader thread."""

    def __init__(self, on_keys, on_page, on_lost):
        self.on_keys, self.on_page, self.on_lost = on_keys, on_page, on_lost
        self.dev: Optional[D.Keypad] = None
        self.borrowed = False
        self.last_probe: Optional[Probe] = None
        self.brightness: Optional[int] = None
        self.want_brightness: int = 0      # 0 = leave the keypad's brightness alone

    def acquire(self) -> tuple[str, str]:
        """Returns (state, explanation). State 'connected' means we own the device now."""
        if self.dev is not None:
            return "connected", EXPLAIN["connected"]
        pr = probe()
        self.last_probe = pr
        # check the cheap local facts first, so Tessera is only asked when a keypad is really there
        if not pr.present:
            return "absent", EXPLAIN["absent"]
        if not pr.accessible:
            return "no_permission", EXPLAIN["no_permission"]
        if pr.tessera:
            if not pr.tessera_lends:
                return "tessera_old", EXPLAIN["tessera_old"]
            lent = pr.tessera_status.get("lent_to")
            t = _tessera()
            out, err = _call(t, "Lend", APP_NAME) if t is not None else (None, "gone")
            if err:
                return "error", f"Tessera refused: {err}"
            out = str(out)
            if out == "locked":
                return "locked", EXPLAIN["locked"]
            if out == "busy":
                who = lent or "another app"
                return "busy", f"Tessera has lent the keypad to {who}. Close it there first."
            if out != "ok":
                return "error", f"Tessera said '{out}'."
            self.borrowed = True
            self.brightness = pr.tessera_status.get("brightness")
            # Tessera closes the device before it answers
            pr.holders = device_holders(pr.path)
        others = [n for _, n in pr.holders]
        if others:
            self._give_back()
            return "busy", f"{', '.join(sorted(set(others)))} has the keypad open. Close it, then Connect."
        try:
            self.dev = D.Keypad(pr.path, self.on_keys, self.on_page, self.on_lost)
        except D.PermissionDenied:
            self._give_back()
            return "no_permission", EXPLAIN["no_permission"]
        except D.DeviceError as e:
            self._give_back()
            return "error", f"{EXPLAIN['error']} {e}"
        try:
            self.dev.divert_page_buttons(True)
            if not self.borrowed and self.want_brightness:
                # a borrowed keypad keeps Tessera's brightness; never write 0 (it resets the device)
                self.dev.set_brightness(max(10, min(100, int(self.want_brightness))))
        except D.DeviceError as e:
            log.warning("keypad setup: %s", e)
        log.info("keypad acquired (borrowed from Tessera: %s)", self.borrowed)
        return "connected", EXPLAIN["connected"]

    def release(self, blank: Optional[bytes] = None) -> None:
        dev, self.dev = self.dev, None
        if dev is not None:
            # Tessera redraws everything when it takes the keypad back; without Tessera, blank the keys
            dev.close(None if self.borrowed else blank)
        self._give_back()

    def lost(self) -> None:
        dev, self.dev = self.dev, None
        if dev is not None:
            dev.close()
        self._give_back()

    def _give_back(self) -> None:
        if not self.borrowed:
            return
        self.borrowed = False
        t = _tessera()
        if t is not None:
            _call(t, "Reclaim")
            log.info("keypad returned to Tessera")


def screen_locked() -> bool:
    iface = QDBusInterface("org.freedesktop.ScreenSaver", "/ScreenSaver", "org.freedesktop.ScreenSaver",
                           QDBusConnection.sessionBus())
    if not iface.isValid():
        return False
    v, err = _call(iface, "GetActive")
    return bool(v) if not err else False
