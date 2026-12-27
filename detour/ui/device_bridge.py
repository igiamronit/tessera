"""Glue between the keypad (reader threads, D-Bus) and the Qt UI.

* Connect / Disconnect go through ``hw.link.KeypadOwnership`` (Tessera handoff).
* Presses arrive on the reader thread and are re-emitted as Qt signals.
* The LCD is paced by the keypad itself: a new frame is drawn as soon as the
  previous one has been handed over (at most ``keypad_fps`` a second), and only
  keys whose pixels changed are sent. The panel takes ~30 key images a second,
  so the keys around DOT go first; the rest (trails, decorations) share what
  is left. While DOT plays on the keypad, its pace is capped (``keypad_pace``)
  so every move gets several frames.
* Screen lock and suspend release the keypad (Tessera's lock screen needs
  it); DETOUR takes it back once the session is unlocked or awake again.
* If the keypad disappears, DETOUR keeps running in the simulator and offers
  to reconnect when it comes back. Learning state is never affected.
"""

from __future__ import annotations

import logging
import math
import time

from PyQt6.QtCore import QObject, QTimer, pyqtSignal, pyqtSlot
from PyQt6.QtDBus import QDBusConnection

from ..hw import device as D
from ..hw import lcd as L
from ..hw import link
from . import theme as T
from .scene import KeypadGeom, paint_scene, viewport_for

log = logging.getLogger("detour.device")

PAGE_SIDE = {D.CID_PAGE_LEFT: "left", D.CID_PAGE_RIGHT: "right"}


class _Watcher(QObject):
    """Receives lock / suspend signals from D-Bus."""
    lock = pyqtSignal(bool)
    sleep = pyqtSignal(bool)

    def __init__(self):
        super().__init__()
        sb = QDBusConnection.sessionBus()
        ok = sb.connect("org.freedesktop.ScreenSaver", "/ScreenSaver", "org.freedesktop.ScreenSaver",
                        "ActiveChanged", self._on_lock)
        log.info("lock watcher: %s", ok)
        sysb = QDBusConnection.systemBus()
        if sysb.isConnected():
            ok = sysb.connect("org.freedesktop.login1", "/org/freedesktop/login1",
                              "org.freedesktop.login1.Manager", "PrepareForSleep", self._on_sleep)
            log.info("suspend watcher: %s", ok)

    @pyqtSlot(bool)
    def _on_lock(self, active):
        self.lock.emit(bool(active))

    @pyqtSlot(bool)
    def _on_sleep(self, going):
        self.sleep.emit(bool(going))


class DeviceBridge(QObject):
    keys = pyqtSignal(object)        # frozenset of held key indices
    pages = pyqtSignal(object)       # set of held page sides
    _lost_sig = pyqtSignal(str)

    def __init__(self, win, ctl, settings):
        super().__init__(win)
        self.win, self.ctl, self.settings = win, ctl, settings
        self.own = link.KeypadOwnership(self._t_keys, self._t_page, self._t_lost)
        self.lcd = L.LcdRenderer()
        self.state = "simulator"
        self.wanted = False              # the user asked for the keypad (resume after lock/suspend/unplug)
        self.paused = ""                 # "lock" / "sleep" while we gave it back for those
        self.viewport = (0, 0)
        self._last_key = None
        self._last_push = 0.0
        self._blank = None
        self.render_ms = 0.0
        self._hot_prev: set[int] = set()
        self._hot_until: dict[int, float] = {}
        self._last_frame = 0.0
        self.frames = 0
        self._lost_sig.connect(self._on_lost)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.poll = QTimer(self)
        self.poll.setInterval(2000)
        self.poll.timeout.connect(self._poll)
        self.watch = _Watcher()
        self.watch.lock.connect(self._on_lock)
        self.watch.sleep.connect(self._on_sleep)
        self._publish("simulator", "Simulator")

    # ---- reader-thread callbacks (no Qt calls except signal emission) --------
    def _t_keys(self, held):
        self.keys.emit(frozenset(held))

    def _t_page(self, cids):
        self.pages.emit({PAGE_SIDE[c] for c in cids if c in PAGE_SIDE})

    def _t_lost(self, why):
        self._lost_sig.emit(why)

    # ---- public -----------------------------------------------------------------
    @property
    def connected(self) -> bool:
        return self.own.dev is not None

    def toggle(self) -> None:
        if self.connected:
            self.wanted = False
            self.disconnect_keypad()
        else:
            self.connect_keypad()

    def connect_keypad(self, quiet: bool = False) -> bool:
        if link.screen_locked():
            self._publish("locked", "Waiting for unlock")
            if not quiet:
                self.win.toast.show_message("warn", link.EXPLAIN["locked"])
            self.wanted = True
            self.paused = "lock"
            return False
        self.own.want_brightness = int(self.settings.get("brightness") or 0)
        state, text = self.own.acquire()
        if state != "connected":
            short = {"absent": "No keypad", "no_permission": "No permission", "busy": "Keypad in use",
                     "locked": "Waiting for unlock", "tessera_old": "Tessera has it", "error": "Keypad error"}
            self._publish(state, short.get(state, "Simulator"))
            if not quiet:
                self.win.toast.show_message("warn" if state != "error" else "error", text)
            return False
        self.wanted = True
        self.paused = ""
        self.poll.stop()
        self.lcd.reset()
        self._last_key = None
        self.timer.start(10)
        self.apply_pace()
        who = " (lent by Tessera)" if self.own.borrowed else ""
        self._publish("connected", "MX Keypad live")
        if not quiet:
            self.win.toast.show_message("ok", "DETOUR is on your keypad" + who + ". Hold ◀ to change what the keys do.")
        self.lcd.show_flash(self.win.logic.mode.upper() if hasattr(self.win, "logic") else "DETOUR", T.AGENT, 1.2)
        self._tick(force=True)
        return True

    def apply_pace(self) -> None:
        """Cap DOT's animated pace while the keypad shows it (and lift the cap otherwise)."""
        cap = float(self.settings.get("keypad_pace") or 0) if self.connected else 0.0
        self.ctl.set_pace_cap(cap if cap > 0 else None)

    def disconnect_keypad(self, why: str = "") -> None:
        self.timer.stop()
        if self._blank is None:
            self._blank = L.solid_jpeg("#000000")
        self.own.release(self._blank)
        self.apply_pace()
        if hasattr(self.win, "logic"):
            self.win.logic.keys_held(set())
            self.win.logic.pages_held(set())
        self._publish("simulator", why or "Simulator")

    def shutdown(self) -> None:
        self.poll.stop()
        self.wanted = False
        if self.connected:
            self.disconnect_keypad()
        else:
            self.own._give_back()

    def status_text(self) -> str:
        return {"connected": "Live on the keypad"}.get(self.state, "Simulator")

    # ---- events ---------------------------------------------------------------
    def _on_lost(self, why: str) -> None:
        log.info("keypad lost: %s", why)
        self.timer.stop()
        self.own.lost()
        self.apply_pace()
        if hasattr(self.win, "logic"):
            self.win.logic.keys_held(set())
        self._publish("absent", "Keypad unplugged")
        self.win.toast.show_message("warn", "The keypad went away. DOT carries on in the simulator; "
                                            "nothing it learned is lost.")
        if self.wanted:
            self.poll.start()

    def _poll(self) -> None:
        if self.connected:
            self.poll.stop()
            return
        if self.paused:
            return
        if D.find_hidraw():
            self.poll.stop()
            self._publish("returned", "Keypad is back", button="Reconnect")
            self.win.toast.show_message("info", "The keypad is back. Click Reconnect to show this world on it again.")

    def _pause_watching(self, why: str) -> None:
        """Nobody is watching: stop animated playback (a fast 'Train N' batch still finishes)."""
        ctl = self.ctl
        if ctl.playing and ctl.target_episodes is None and ctl.target_steps is None:
            ctl.pause()
            ctl.toast.emit("info", f"Paused while the {why}. Press play to continue.")

    def _on_lock(self, locked: bool) -> None:
        log.info("screen %s", "locked" if locked else "unlocked")
        if locked:
            self._pause_watching("screen was locked")
            if self.connected:
                self.paused = "lock"
                self.disconnect_keypad("Paused (screen locked)")
                self._publish("locked", "Paused: screen locked")
        elif self.paused == "lock":
            self.paused = ""
            QTimer.singleShot(1200, lambda: self.wanted and not self.connected and self.connect_keypad(quiet=True))

    def _on_sleep(self, going: bool) -> None:
        log.info("suspend: %s", going)
        if going:
            self._pause_watching("computer was asleep")
            if self.connected:
                self.paused = "sleep"
                self.disconnect_keypad("Paused (suspended)")
        elif self.paused == "sleep":
            self.paused = ""
            QTimer.singleShot(3000, lambda: self.wanted and not self.connected and not link.screen_locked()
                              and self.connect_keypad(quiet=True))

    # ---- LCD --------------------------------------------------------------------
    def flash(self, title: str, color: str) -> None:
        if self.connected:
            self.lcd.show_flash(title, color)
            self._tick(force=True)

    def ack(self, k: int, color: str) -> None:
        if self.connected:
            self.lcd.ack(k, color)
            self._hot_until[k] = time.monotonic() + 0.5
            self.timer.setInterval(10)

    def _scene_key(self):
        f = self.ctl.frame()
        return (self.ctl.version, self.ctl.mode, self.viewport, f.pos, f.selected, f.review, self.ctl.tool,
                T.setting("colorblind"))

    def _hot_keys(self, agent, mode: str) -> set[int]:
        """Keys DOT covers now (it spans two while crossing a gap)."""
        rf, cf, _ = agent
        if mode not in ("world", "paths", "explore"):
            rf, cf = rf - 0.3, cf - 0.3          # data modes: DOT sits in the cell's corner
        r0, c0 = self.viewport
        out = set()
        for r in {math.floor(rf - r0 - 0.15 + 0.5), math.floor(rf - r0 + 0.15 + 0.5)}:
            for c in {math.floor(cf - c0 - 0.15 + 0.5), math.floor(cf - c0 + 0.15 + 0.5)}:
                if 0 <= r < 3 and 0 <= c < 3:
                    out.add(r * 3 + c)
        return out

    def _tick(self, force: bool = False) -> None:
        dev = self.own.dev
        if dev is None:
            return
        anim = self.ctl.anim
        moving = anim.busy() or self.lcd.animating() or self.ctl.playing
        # idle: look in 10 times a second; moving: as often as the keypad can take frames
        self.timer.setInterval(10 if moving or force else 100)
        queued = dev.queued_images() if hasattr(dev, "queued_images") else dev.pending_images()
        if not force and queued > 0:
            return                          # the keypad is still busy with the last frame
        now = time.monotonic()
        max_fps = max(4, min(30, int(self.settings.get("keypad_fps") or 20)))
        if not force and now - self._last_frame < 1.0 / max_fps:
            return
        f = self.ctl.frame()
        w = f.world
        stage = self.win.playground.stage
        if stage.follow:
            ar, ac, _ = anim.agent()
            ri, ci = int(round(ar)), int(round(ac))
            pos = w.index(ri, ci) if w.inside(ri, ci) else f.pos
            self.viewport = viewport_for(w, pos, self.viewport)
        else:
            self.viewport = stage.viewport
        key = self._scene_key()
        if not force and key == self._last_key and not moving and now - self._last_push < 4.0:
            return
        self._last_key = key
        self._last_push = now
        self._last_frame = now
        t0 = time.perf_counter()
        r0, c0 = self.viewport
        geom = KeypadGeom(w, L.ORIGIN[0], L.ORIGIN[1], L.KEY, L.PITCH, r0, c0, lcd=True)
        mode = self.ctl.mode
        agent = anim.agent()

        def paint(p):
            paint_scene(p, geom, f, mode, anim.t, agent, anim.paint, {"pops": anim.pops})

        img = self.lcd.render(paint)
        changed = self.lcd.changed(img)
        if changed:
            hot_now = self._hot_keys(agent, mode)
            hot = hot_now | self._hot_prev | {k for k, u in self._hot_until.items() if u > now}
            self._hot_prev = hot_now
            self._hot_until = {k: u for k, u in self._hot_until.items() if u > now}
            if force or not moving or self.lcd.flash is not None:
                send = sorted(changed)                      # nothing competes: send everything
            else:
                send = [k for k in sorted(changed) if k in hot]
                # one other key per frame, the one waiting longest, while DOT's keys are few
                rest = sorted((k for k in changed if k not in hot), key=lambda k: self.lcd.sent_at[k])
                if rest and len(send) <= 2:
                    send.append(rest[0])
            for k in send:
                dev.set_image(k, self.lcd.commit(k, changed[k]))
            self.frames += 1
        self.render_ms = (time.perf_counter() - t0) * 1000

    # ---- ui -----------------------------------------------------------------------
    def _publish(self, state: str, text: str, button: str = "") -> None:
        self.state = state
        connected = state == "connected"
        self.win.set_device_state(state, text, connected, button)
        top = getattr(self.win, "top", None)
        if top is not None and hasattr(top, "back_btn"):
            top.back_btn.setVisible(link.tessera_running())
