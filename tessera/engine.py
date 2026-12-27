"""The engine: decides what the keypad shows and what each press does.

Runs on the Qt main thread. Device callbacks arrive through queued signals.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from collections import OrderedDict

from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QImage

from . import device as D
from . import horizon as H
from . import live as L
from . import lockscreen as LS
from . import render, study, system
from .render import to_jpeg
from . import password as P
from . import vscode as V
from .actions import ActionRunner

log = logging.getLogger(__name__)

SLOT_LEFT, SLOT_RIGHT = "L", "R"
BLACK = {"bg": "#000000", "fg": "#000000"}
ERROR_FACE = {"bg": "#5a2222", "fg": "#ffffff", "icon": "dialog-warning", "label": "Error"}
UNLOCK_FACE = {"bg": "#1f5f3f", "fg": "#ffffff", "icon": "object-unlocked", "label": "Unlock"}
LOCK_DIM_AFTER = 120      # seconds without a press on the lock screen before the keys dim
LOCK_DIM_BRIGHTNESS = 3


def window_variants(wclass: str, desktop: str) -> set[str]:
    out = set()
    for v in (wclass, desktop):
        v = (v or "").lower().removesuffix(".desktop")
        if not v:
            continue
        out.add(v)
        out.add(v.split("_")[0])        # snaps: code_code -> code
        out.add(v.rsplit(".", 1)[-1])    # org.kde.konsole -> konsole
    return out


def profile_matches(p: dict, wclass: str, caption: str, desktop: str, claude_chat: bool = False) -> int:
    """0 = no match, 1 = window match, 2 = window+title or title-only match,
    3 = also needs the Claude Code chat to be VS Code's active tab (and it is)."""
    m = p.get("match") or {}
    wins = [w.lower().strip() for w in m.get("windows", []) if w.strip()]
    title = (m.get("title") or "").strip()
    if m.get("claude_chat"):
        if not (claude_chat and V.is_vscode_window(wclass, desktop)):
            return 0
        base = profile_matches({"match": {"windows": wins, "title": title}}, wclass, caption, desktop)
        return 3 if (base or (not wins and not title)) else 0
    if not wins and not title:
        return 0
    if wins:
        variants = window_variants(wclass, desktop)
        if not any(w in variants or w == (wclass or "").lower() for w in wins):
            return 0
    if title:
        try:
            if not re.search(title, caption or "", re.IGNORECASE):
                return 0
        except re.error:
            if title.lower() not in (caption or "").lower():
                return 0
        return 2
    return 1


class Engine(QObject):
    facesChanged = pyqtSignal(list)          # 9 faces now shown
    viewChanged = pyqtSignal()               # profile / page / folder changed
    deviceChanged = pyqtSignal(str, str)     # state, detail
    windowSeen = pyqtSignal(str, str, str)   # class, caption, desktop file
    notice = pyqtSignal(str, str)            # title, body

    _sig_keys = pyqtSignal(object)
    _sig_page = pyqtSignal(object)
    _sig_lost = pyqtSignal(str)
    _live_dirty = pyqtSignal()

    def __init__(self, cfg: dict, use_device: bool = True):
        super().__init__()
        self.cfg = cfg
        self.runner = ActionRunner()
        self.runner.internal.connect(self._internal_action)
        self.runner.failed.connect(lambda msg: self._error(msg))
        self.runner.finished.connect(lambda msg: self.notice.emit("Command output", msg))
        self.sources = L.LiveSources()
        self.sources.changed_callback = self._live_dirty.emit
        self._live_dirty.connect(self.refresh)

        self.window = ("", "", "")
        self.window_pid = 0
        self.vscode_claude = False
        self.auto_profile = cfg["default_profile"]
        self.pinned_profile: str | None = None
        self.page = 0
        self.folder_path: list[int] = []   # key indices of opened folders, outermost first
        self.toggles: dict[str, bool] = {}
        self.timers: dict[str, dict] = {}
        self.overlays: dict[str, dict] = {}
        self.blink_until: dict[str, float] = {}
        self.held: frozenset = frozenset()
        self.virtual_held: frozenset = frozenset()
        self.device_held: frozenset = frozenset()
        self.page_held: frozenset = frozenset()
        self.dev_page_held: frozenset = frozenset()
        self.virtual_page_held: frozenset = frozenset()
        self.press: dict = {}
        self.pending_single: dict = {}
        self.blink_on = False
        self.locked = False
        self.lock_seq = LS.SequenceLock()
        self.lock_fx: dict = {}            # key index (or "all") -> (effect, until)
        self.lock_dimmed = False
        self.last_lock_press = 0.0
        self._lock_art: tuple | None = None   # (source key, panel, tiles)
        self._lock_jpegs: dict = {}
        self._lock_scene: H.EventHorizon | study.Study | None = None
        self._lock_scene_timer = QTimer(self)
        self._lock_scene_timer.setSingleShot(True)
        self._lock_scene_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._lock_scene_timer.timeout.connect(self._scene_frame)
        self._frame_tiles = []
        self._frame_jpegs = {}
        self._reveal = None
        self.capture = None                 # callable(index) while recording a sequence
        self.own_window_active = False      # Tessera's own window is focused
        self._pw_busy = False               # a password delivery is queued or running
        self._pw_last = 0.0
        self._repush_i = 0
        self.dimmed = False
        self.screen_off = False
        self.brightness = int(cfg["settings"]["brightness"])
        self.last_activity = time.monotonic()
        self.faces: list[dict] = [dict(BLACK) for _ in range(D.KEY_COUNT)]
        self._jpeg_cache: OrderedDict = OrderedDict()

        self.dev: D.Keypad | None = None
        self.dev_state, self.dev_detail = "absent", ""
        self.lent_to: str | None = None     # D-Bus name of an app borrowing the keypad (a game)
        self.use_device = use_device
        # Queued: device callbacks may fire on the main thread while the device
        # holds its write lock; handling them later avoids re-entering the driver.
        queued = Qt.ConnectionType.QueuedConnection
        self._sig_keys.connect(self._on_device_keys, queued)
        self._sig_page.connect(self._on_page_buttons, queued)
        self._sig_lost.connect(self._on_lost, queued)

        self._tick = QTimer(self)
        self._tick.timeout.connect(self._on_tick)
        self._tick.start(500)
        self._tick_n = 0
        self._poll = QTimer(self)
        self._poll.timeout.connect(self._poll_device)
        if use_device:
            self._poll.start(1500)
            QTimer.singleShot(0, self._poll_device)
        self.refresh()

    # ------------------------------------------------------------------
    # profiles, pages, folders
    # ------------------------------------------------------------------
    def profile(self, pid: str | None = None) -> dict:
        pid = pid or self.current_profile_id()
        for p in self.cfg["profiles"]:
            if p["id"] == pid:
                return p
        return self.cfg["profiles"][0]

    def default_profile(self) -> dict:
        return self.profile(self.cfg["default_profile"])

    def current_profile_id(self) -> str:
        ids = {p["id"] for p in self.cfg["profiles"]}
        for pid in (self.pinned_profile, self.auto_profile, self.cfg["default_profile"]):
            if pid in ids:
                return pid
        return self.cfg["profiles"][0]["id"]

    def pages(self, profile: dict | None = None) -> list[dict]:
        p = profile or self.profile()
        pages = list(p["pages"])
        if p.get("append_default_pages") and p["id"] != self.cfg["default_profile"]:
            pages += self.default_profile()["pages"]
        return pages

    def _clamp_view(self) -> None:
        n = len(self.pages())
        if self.page >= n or self.page < 0:
            self.page = 0
            self.folder_path = []
        # validate folders
        page = self.pages()[self.page]
        valid = []
        for idx in self.folder_path:
            k = page["keys"][idx] if 0 <= idx < D.KEY_COUNT else None
            if not k or not k.get("folder"):
                break
            valid.append(idx)
            page = k["folder"]
        self.folder_path = valid

    def current_page(self) -> dict:
        self._clamp_view()
        page = self.pages()[self.page]
        for idx in self.folder_path:
            page = page["keys"][idx]["folder"]
        return page

    def view_uid(self) -> str:
        return f"{self.current_profile_id()}/{self.page}" + "".join(f"/f{i}" for i in self.folder_path)

    def key_uid(self, index: int) -> str:
        return f"{self.view_uid()}/{index}"

    def visible_keys(self) -> list[dict]:
        return self.current_page()["keys"]

    def view_name(self) -> str:
        names = [self.pages()[self.page]["name"]]
        page = self.pages()[self.page]
        for idx in self.folder_path:
            k = page["keys"][idx]
            names.append(k.get("label") or "Folder")
            page = k["folder"]
        return " › ".join(names)

    def set_profile_auto(self) -> None:
        wclass, caption, desktop = self.window
        best, best_score = None, 0
        if self.cfg["settings"].get("follow_active_window", True):
            for p in self.cfg["profiles"]:
                if not p.get("enabled", True):
                    continue
                s = profile_matches(p, wclass, caption, desktop, self.vscode_claude)
                if s > best_score:
                    best, best_score = p["id"], s
        new = best or self.cfg["default_profile"]
        if new != self.auto_profile:
            self.auto_profile = new
            if not self.pinned_profile:
                self._view_reset()

    def _view_reset(self) -> None:
        self.page = 0
        self.folder_path = []
        self._flush_pending()
        self.refresh()
        self.viewChanged.emit()

    def set_config(self, cfg: dict) -> None:
        self._stop_scene()
        old = self.current_profile_id()
        self.cfg = cfg
        if self.pinned_profile and self.pinned_profile not in {p["id"] for p in cfg["profiles"]}:
            self.pinned_profile = None
        self.set_profile_auto()
        if self.current_profile_id() != old:
            self.page, self.folder_path = 0, []
        if self.dev and not self.dimmed and not self.locked and not self.screen_off:
            new_b = int(cfg["settings"]["brightness"])
            if new_b != self.brightness:
                self.brightness = new_b
                self._apply_brightness(new_b)
        self.brightness = int(cfg["settings"]["brightness"])
        self.refresh()
        self.viewChanged.emit()

    # ------------------------------------------------------------------
    # drawing
    # ------------------------------------------------------------------
    def own_page_count(self) -> int:
        """Pages of the current layout itself (the main layout's pages come after them)."""
        return len(self.profile()["pages"])

    def compute_face(self, key: dict, index: int) -> dict:
        uid = self.key_uid(index)
        face = {f: key.get(f) for f in ("bg", "fg", "icon", "image", "label", "label_pos", "font_size")}
        if key.get("folder") is not None and not face["icon"] and not face["image"]:
            face["icon"] = "folder"
        if key.get("toggle") and self.toggles.get(uid):
            for f, v in (key.get("on") or {}).items():
                if v:
                    face[f] = v
        live = key.get("live") or {}
        if live.get("type", "none") != "none":
            face.update(L.live_face(live, self.sources, key, self.timers.get(uid)))
        kid = (key.get("id") or "").strip()
        if kid and kid in self.overlays:
            ov = self.overlays[kid]
            for f in ("label", "icon", "bg", "fg", "big", "progress", "image"):
                if f in ov:
                    face[f] = ov[f]
            if ov.get("blink") and self.blink_on:
                face["highlight"] = True
        if uid in self.blink_until and time.monotonic() < self.blink_until[uid] and self.blink_on:
            face["highlight"] = True
        if (key.get("press") or {}).get("type", "none") == "none" and \
                (key.get("hold") or {}).get("type", "none") != "none":
            face["tag"] = "HOLD"          # a tap does nothing: say so on the key
        if live.get("type") == "clock" and self.page >= self.own_page_count() and not self.folder_path:
            # Home shown inside an app's layout: the clock says (and is) the way back
            face["label"] = "▶ " + self.profile()["name"]
        if index in self.held and self.cfg["settings"].get("press_flash", True):
            face["pressed"] = True
        return face

    def refresh(self) -> None:
        keys = self.visible_keys()
        faces = []
        for i, k in enumerate(keys):
            try:
                faces.append(self.compute_face(k, i))
            except Exception:  # noqa: BLE001  (one broken key must not stop the others)
                log.exception("key %d face", i + 1)
                faces.append(dict(ERROR_FACE))
        self.faces = faces
        self.facesChanged.emit(faces)
        self._push()

    def _jpeg_key(self, face: dict) -> str:
        k = json.dumps(face, sort_keys=True, default=str)
        if face.get("image"):
            try:   # a picture rewritten at the same path must show its new content
                k += str(os.stat(os.path.expanduser(str(face["image"]))).st_mtime_ns)
            except OSError:
                k += "missing"
        return k

    def _jpeg(self, face: dict) -> bytes:
        k = self._jpeg_key(face)
        j = self._jpeg_cache.get(k)
        if j is None:
            try:
                j = render.face_jpeg(face)
            except Exception:  # noqa: BLE001
                log.exception("drawing a key failed")
                j = render.face_jpeg(ERROR_FACE)
            self._jpeg_cache[k] = j
            if len(self._jpeg_cache) > 400:
                self._jpeg_cache.popitem(last=False)
        else:
            self._jpeg_cache.move_to_end(k)
        return j

    def _push(self, force: bool = False) -> None:
        if not self.dev:
            return
        for i in range(len(self.faces)):
            self._push_one(i, force)

    def _push_one(self, i: int, force: bool = False) -> None:
        if not self.dev:
            return
        if self._lock_scene and not self.screen_off:
            # Live widgets and the periodic repair pass mustn't overwrite the
            # animation, including after logind has already unlocked the session.
            if force:
                self.dev.set_image(i, self._frame_jpegs[i], force=True)
        elif self.locked and not self.screen_off:
            self.dev.set_image(i, self._lock_jpeg(i), force=force)
        else:
            self.dev.set_image(i, self._jpeg(BLACK if self.screen_off else self.faces[i]), force=force)

    def redraw(self) -> None:
        """Send every key's image again (menu: Troubleshooting ▸ Redraw all keys)."""
        self._push(force=True)

    # ---- lock screen ---------------------------------------------------------
    def unlock_mode(self) -> str:
        """'sequence', 'key' (type the saved password) or 'off'."""
        s = self.cfg["settings"]
        mode = s.get("unlock_mode", "sequence")
        if mode == "key" and not s.get("password_store"):
            return "off"
        if mode == "sequence" and not LS.is_set(s.get("unlock_sequence")):
            return "off"
        return mode if mode in ("sequence", "key") else "off"

    def unlock_slot(self) -> int | None:
        """Key showing Unlock on the lock screen, or None."""
        if self.unlock_mode() != "key":
            return None
        slot = int(self.cfg["settings"].get("unlock_slot", 4))
        return slot if 0 <= slot < 9 else 4

    def lock_view(self) -> str:
        return "black" if self.cfg["settings"].get("lock_view", "wallpaper") == "black" else "wallpaper"

    def _study_enabled(self):
        settings = self.cfg["settings"]
        return (settings.get("lock_animation") == "study" and self.lock_view() == "wallpaper"
                and settings.get("unlock_mode", "sequence") == "sequence")

    def lock_tiles(self) -> list:
        if self._study_enabled():
            if not self._lock_art or self._lock_art[0] != "study":
                panel = study.wallpaper()
                self._lock_art = ("study", panel, LS.tiles(panel))
                self._lock_jpegs.clear()
            return self._lock_art[2]
        path = self.cfg["settings"].get("lock_wallpaper", "") or ""
        try:
            mtime = os.stat(os.path.expanduser(path)).st_mtime if path else 0
        except OSError:
            mtime = -1
        key = (path, mtime)
        if not self._lock_art or self._lock_art[0] != key:
            panel = LS.load_wallpaper(path)
            self._lock_art = (key, panel, LS.tiles(panel))
            self._lock_jpegs = {}
        return self._lock_art[2]

    def _lock_effect(self, i: int) -> str:
        now = time.monotonic()
        for k in (i, "all"):
            fx = self.lock_fx.get(k)
            if fx and fx[1] > now:
                return fx[0]
        return ""

    def _lock_jpeg(self, i: int) -> bytes:
        if i == self.unlock_slot():
            return self._jpeg(UNLOCK_FACE)
        if self.lock_view() == "black":
            return self._jpeg(BLACK)
        tiles = self.lock_tiles()
        kind = self._lock_effect(i)
        k = (i, kind)
        if k not in self._lock_jpegs:
            self._lock_jpegs[k] = to_jpeg(LS.effect(tiles[i], kind))
        return self._lock_jpegs[k]

    def _locked_brightness(self) -> int:
        if self.lock_dimmed:
            return LOCK_DIM_BRIGHTNESS
        if self.lock_view() == "black" and self.unlock_slot() is None:
            return 1
        return max(1, min(100, int(self.cfg["settings"].get("lock_brightness", 40))))

    def _lock_flash(self, target, kind: str, seconds: float) -> None:
        self.lock_fx[target] = (kind, time.monotonic() + seconds)
        self._push()
        QTimer.singleShot(int(seconds * 1000) + 30, self._push)

    def _lock_press(self, i: int) -> None:
        self.last_lock_press = time.monotonic()
        if self.lock_dimmed:
            # the first press only wakes the keys
            self.lock_dimmed = False
            self._apply_brightness(self._locked_brightness())
            return
        mode = self.unlock_mode()
        if mode == "key":
            if i == self.unlock_slot():
                self.password_key()
            return
        if mode != "sequence":
            if self.dev and self._study_enabled() and not self.screen_off:
                self._launch_scene(i, 0, "progress")
            return
        secret = self.cfg["settings"].get("unlock_sequence")
        animated = (self.dev is not None and not self.screen_off and self.lock_view() == "wallpaper"
                    and self.cfg["settings"].get("lock_animation") in ("horizon", "study"))
        ignoring = animated and self.lock_seq.lockout_left() > 0
        res = self.lock_seq.press(i, secret)
        if res == "lockout":
            if ignoring:
                return
            left = self.lock_seq.lockout_left()
            log.warning("lock screen: too many wrong sequences, ignoring presses for %.0f s", left)
            if animated:
                self.lock_fx["all"] = ("lockout", time.monotonic() + left)
            else:
                self._lock_flash("all", "lockout", left)
        if animated:
            if res == "ok":
                self.unlock()  # submit authentication before doing any visual work
            if self.locked:
                count = len(self.lock_seq.buf) if res == "progress" else int(secret["len"])
                self._launch_scene(i, count, res)
        elif res == "progress":
            self._lock_flash(i, "press", 0.25)
        elif res == "ok":
            self._lock_flash("all", "ok", 1.0)
            self.unlock()
        elif res == "wrong":
            self._lock_flash("all", "wrong", 0.8)

    def _launch_scene(self, index, count, result):
        try:
            if self._lock_scene is None:
                self._frame_tiles = self.lock_tiles()
                self._frame_jpegs = {j: self._lock_jpeg(j) for j in range(D.KEY_COUNT)}
                factory = study.Study if self._study_enabled() else H.EventHorizon
                self._lock_scene = factory(self._lock_art[1])
            self._lock_scene.press(index, count, result, self._animation_time())
            self._lock_scene_timer.start(0)
        except Exception:
            self._scene_failed()

    @staticmethod
    def _animation_time():
        # Include suspend time so a stale burst won't replay on resume.
        return time.clock_gettime(time.CLOCK_BOOTTIME)

    def _stop_scene(self):
        self._lock_scene_timer.stop()
        self._lock_scene = None
        self._frame_tiles = []
        self._frame_jpegs.clear()
        self._reveal = None

    def _scene_failed(self):
        log.warning("Lock animation unavailable")
        self._stop_scene()
        self._push()

    def _scene_frame(self):
        try:
            self._sample_scene()
        except Exception:
            self._scene_failed()

    def _sample_scene(self):
        scene = self._lock_scene
        if not scene or not self.dev:
            self._stop_scene()
            return
        now = self._animation_time()
        delay = scene.delay(now)
        if delay is None or self.screen_off:
            self._stop_scene()
            self._push()  # supersede all queued frames with the current view
            return
        # Let slow writers catch up. Check the deadline first, so even an ACK
        # timeout can't keep the animation alive. No image or ACK waits here.
        if self.dev.pending_images() > 2:
            self._lock_scene_timer.start(H.FRAME_MS // 2)
            return
        if not self.locked and self._reveal is None:
            # Never start a cold icon search or load a custom picture mid-flight.
            # Missing faces fade to their background until the final normal push.
            self._reveal = H.panel_from_tiles(self._reveal_tile(f) for f in self.faces)
        tiles = LS.tiles(scene.render(now, self._reveal))
        for j, tile in enumerate(tiles):
            if tile != self._frame_tiles[j]:
                data = to_jpeg(tile)
                if data != self._frame_jpegs[j]:
                    self._frame_jpegs[j] = data
                    self.dev.set_image(j, data)
        self._frame_tiles = tiles
        took = round(1000 * (self._animation_time()-now))
        self._lock_scene_timer.start(max(1, delay-took))

    def _reveal_tile(self, face):
        data = self._jpeg_cache.get(self._jpeg_key(face))
        if data:
            return QImage.fromData(data)
        return render.render_face({"bg": face.get("bg") or "#000000"})

    def unlock(self) -> None:
        """Unlock the session (logind); type the saved password if that didn't work."""
        store = self.cfg["settings"].get("password_store", "")

        def work():
            try:
                LS.unlock_session()
            except Exception as e:  # noqa: BLE001
                log.warning("logind unlock failed: %s", e)
            for _ in range(20):
                time.sleep(0.1)
                if not system.screen_locked():
                    return
            if store:
                log.info("still locked after the unlock request; typing the saved password")
                self.runner.deliver_password("lock", None, store, self._recheck("lock", None))
            else:
                raise RuntimeError("the lock screen didn't respond (save your password in Settings as a fallback)")

        self.runner.run_call(work, "Unlock")

    # ------------------------------------------------------------------
    # periodic work
    # ------------------------------------------------------------------
    def _on_tick(self) -> None:
        self._tick_n += 1
        self.blink_on = not self.blink_on
        now = time.monotonic()
        for uid, t in list(self.timers.items()):
            if t.get("end") and now >= t["end"]:
                del self.timers[uid]
                self.blink_until[uid] = now + 12
                self.notice.emit("Timer finished", t.get("label") or "Time is up")
        self.blink_until = {u: t for u, t in self.blink_until.items() if t > now}
        if self._lock_scene and self._lock_scene.delay(self._animation_time()) is None:
            self._scene_frame()  # a suspended machine may have slept through a single-shot timer
        if (self.locked and self.dev and not self._lock_scene and self._tick_n % 9 == 0
                and not self.screen_off and not self.lock_dimmed and self._study_enabled()
                and now - self.last_lock_press > 2 and not self.lock_seq.lockout_left()):
            self._launch_scene(4, 0, "idle")
        if self._tick_n % 2 == 0 and self.dev:
            # safety net: re-send one key a second, so a key that missed an image
            # (or a panel that reset itself) is fixed within ~9 s
            self._push_one(self._repush_i % D.KEY_COUNT, force=True)
            self._repush_i += 1
        if self._tick_n % 2 == 0:
            needed, commands = L.needed_sources(self.visible_keys())
            self.sources.refresh(needed, commands)
            self._check_idle()
        blinking = self.blink_until or any(o.get("blink") for o in self.overlays.values())
        animated = any((k.get("live") or {}).get("type", "none") != "none" for k in self.visible_keys())
        if blinking or animated or self._tick_n % 2 == 0:
            self.refresh()

    def _target_brightness(self) -> int:
        if self.locked:
            return self._locked_brightness()
        if self.screen_off:
            return 1
        if self.dimmed:
            return int(self.cfg["settings"].get("idle_brightness", 15))
        return self.brightness

    def _check_idle(self) -> None:
        if (self.locked and not self.lock_dimmed and not self.screen_off
                and time.monotonic() - self.last_lock_press > LOCK_DIM_AFTER):
            self.lock_dimmed = True
            if self._lock_scene:
                self._stop_scene()
                self._push()
            self.lock_seq.reset()
            self._apply_brightness(LOCK_DIM_BRIGHTNESS)
        mins = float(self.cfg["settings"].get("idle_dim_minutes", 0) or 0)
        if (mins > 0 and not self.dimmed and not self.locked and not self.screen_off
                and time.monotonic() - self.last_activity > mins * 60):
            self.dimmed = True
            self._apply_brightness(self._target_brightness())

    def activity(self) -> None:
        self.last_activity = time.monotonic()
        if self.dimmed:
            self.dimmed = False
            self._apply_brightness(self._target_brightness())

    def set_locked(self, locked: bool) -> None:
        locked = bool(locked)
        if locked == self.locked:
            return
        if not locked and self.dev and not self.screen_off and self._study_enabled():
            # The wave starts on the OS signal, even for a password entered on
            # the laptop. Never predict success while authentication is pending.
            self._launch_scene(4, 0, "bye")
        finishing = not locked and self._lock_scene and self._lock_scene.result in ("ok", "bye")
        if not finishing:
            self._stop_scene()
        self.locked = locked
        self.lock_seq.reset()
        self.lock_fx = {}
        self.lock_dimmed = False
        self.screen_off = False
        self.dimmed = False
        self.last_lock_press = self.last_activity = time.monotonic()
        self._cancel_pending()
        for st in self.press.values():
            st["consumed"] = True
            self._stop_press_timers(st)
        if locked:
            self._apply_brightness(self._target_brightness())
            self._push(force=True)
        elif finishing:
            self._apply_brightness(self._target_brightness())
        else:
            # images first, then light: the lock picture shouldn't flash bright
            self._push(force=True)
            if self.dev:
                self.dev.flush(1.5)
            self._apply_brightness(self._target_brightness())

    # ------------------------------------------------------------------
    # input
    # ------------------------------------------------------------------
    def _on_device_keys(self, held) -> None:
        self.device_held = frozenset(held)
        self._update_held()

    def virtual_press(self, index: int, down: bool) -> None:
        """Presses from the on-screen keypad in the window."""
        self.virtual_held = (self.virtual_held | {index}) if down else (self.virtual_held - {index})
        self._update_held()

    def _update_held(self) -> None:
        new = self.device_held | self.virtual_held
        old = self.held
        self.held = new
        pressed, released = new - old, old - new
        if self.locked:
            # lock screen: presses only feed the unlock sequence / Unlock key
            for i in released:
                self.press.pop(i, None)
            for i in sorted(pressed):
                self._lock_press(i)
            return
        if self._lock_scene and pressed:
            self._stop_scene()
            self._push()
        if self.capture is not None:
            # recording a sequence in Settings: report presses, run nothing
            for i in sorted(released):
                self._slot_up(i)
            for i in sorted(pressed):
                self.press[i] = {"consumed": True, "timers": []}
                try:
                    self.capture(i)
                except Exception:  # noqa: BLE001
                    log.exception("sequence capture")
            return
        if pressed or released:
            self.activity()
        if len(new) >= 2 and pressed:
            combo = self._find_combo(new)
            if combo:
                for i in sorted(released):
                    self._slot_up(i)
                for i in new:
                    st = self.press.get(i)
                    if st:
                        st["consumed"] = True
                        self._stop_press_timers(st)
                for i in pressed:
                    self.press[i] = {"consumed": True, "timers": []}
                self.runner.run(combo["action"], {"index": None, "uid": self.view_uid() + "/combo"})
                self.refresh()
                return
        for i in sorted(pressed):
            self._slot_down(i)
        for i in sorted(released):
            self._slot_up(i)
        self.refresh()

    def _find_combo(self, held) -> dict | None:
        for c in self.profile().get("combos", []):
            if set(c["keys"]) == set(held):
                return c
        return None

    def _in_combo(self, index) -> bool:
        return any(index in c["keys"] for c in self.profile().get("combos", []))

    def _slot_key(self, slot) -> dict:
        if slot in (SLOT_LEFT, SLOT_RIGHT):
            b = self.profile()["buttons"]["left" if slot == SLOT_LEFT else "right"]
            return {"press": b["press"], "hold": b["hold"], "double": b["double"]}
        return self.visible_keys()[slot]

    def _slot_down(self, slot) -> None:
        key = self._slot_key(slot)
        st = {"consumed": False, "timers": [], "t0": time.monotonic(), "key": key}
        self.press[slot] = st
        has_hold = key.get("hold", {}).get("type", "none") != "none"
        has_double = key.get("double", {}).get("type", "none") != "none"
        settings = self.cfg["settings"]
        if key.get("repeat") and not has_hold:
            st["consumed"] = True
            self._run_press(slot, key)
            t = QTimer(self)
            t.setInterval(int(settings.get("repeat_ms", 120)))
            t.timeout.connect(lambda s=slot, k=key: self._run_press(s, k))
            first = QTimer(self)
            first.setSingleShot(True)
            first.timeout.connect(t.start)
            first.start(400)
            st["timers"] += [first, t]
            return
        if not has_hold and not has_double and not (isinstance(slot, int) and self._in_combo(slot)):
            st["consumed"] = True
            self._run_press(slot, key)
            return
        if has_hold:
            t = QTimer(self)
            t.setSingleShot(True)

            def fire(s=slot, k=key):
                cur = self.press.get(s)
                if cur is st and not st["consumed"]:
                    st["consumed"] = True
                    self.runner.run(k["hold"], self._ctx(s, k))
            t.timeout.connect(fire)
            t.start(int(settings.get("hold_ms", 450)))
            st["timers"].append(t)

    def _stop_press_timers(self, st) -> None:
        for t in st.get("timers", []):
            t.stop()
            t.deleteLater()
        st["timers"] = []

    def _slot_up(self, slot) -> None:
        st = self.press.pop(slot, None)
        if st is None:
            return
        self._stop_press_timers(st)
        if st["consumed"]:
            return
        # The key that was pressed, even if the page or profile changed since.
        key = st.get("key") or self._slot_key(slot)
        if key.get("double", {}).get("type", "none") != "none":
            pending = self.pending_single.pop(slot, None)
            if pending is not None:
                pending.stop()
                pending.deleteLater()
                self.runner.run(key["double"], self._ctx(slot, key))
                return
            t = QTimer(self)
            t.setSingleShot(True)

            def single(s=slot, k=key, timer=t):
                if self.pending_single.get(s) is timer:
                    del self.pending_single[s]
                    self._run_press(s, k)
                timer.deleteLater()
            t.timeout.connect(single)
            t.start(int(self.cfg["settings"].get("double_ms", 280)))
            t._fire = single
            self.pending_single[slot] = t
            return
        self._run_press(slot, key)

    def _cancel_pending(self) -> None:
        for t in self.pending_single.values():
            t.stop()
            t.deleteLater()
        self.pending_single.clear()

    def _flush_pending(self) -> None:
        """The view is changing: a tap that was waiting to see if it becomes a
        double-press counts as a single press now (it already knows its key)."""
        for t in list(self.pending_single.values()):
            t.stop()
            fire = getattr(t, "_fire", None)
            if fire:
                fire()
        self.pending_single.clear()

    def _ctx(self, slot, key) -> dict:
        return {"index": slot, "uid": self.key_uid(slot) if isinstance(slot, int) else self.view_uid() + "/" + slot,
                "label": key.get("label", "")}

    def _run_press(self, slot, key) -> None:
        ctx = self._ctx(slot, key)
        press = key.get("press") or {"type": "none"}
        if isinstance(slot, int) and key.get("folder") is not None and press.get("type", "none") == "none":
            self._open_folder(slot)
            return
        live = key.get("live") or {}
        if isinstance(slot, int) and live.get("type") == "timer" and press.get("type", "none") == "none":
            press = {"type": "timer", "minutes": live.get("minutes", 25)}
        if isinstance(slot, int) and key.get("toggle"):
            uid = ctx["uid"]
            on = self.toggles.get(uid, False)
            off_action = key.get("press_off") or {"type": "none"}
            self.runner.run(off_action if on and off_action.get("type") != "none" else press, ctx)
            self.toggles[uid] = not on
            self.refresh()
            return
        if live.get("type") == "nowplaying" and press.get("type", "none") != "none":
            self.sources.expect_toggle()          # show the new play/pause state right away
            self.refresh()
            QTimer.singleShot(int(L.LiveSources.EXPECT_FOR * 1000) + 100, self.refresh)
        self.runner.run(press, ctx)

    def _on_page_buttons(self, cids) -> None:
        mapping = {D.CID_PAGE_LEFT: SLOT_LEFT, D.CID_PAGE_RIGHT: SLOT_RIGHT}
        self.dev_page_held = frozenset(mapping[c] for c in cids if c in mapping)
        self._update_page_held()

    def page_button(self, side: str, down: bool) -> None:
        """Page buttons clicked on screen."""
        slot = SLOT_LEFT if side == "left" else SLOT_RIGHT
        v = set(self.virtual_page_held)
        (v.add if down else v.discard)(slot)
        self.virtual_page_held = frozenset(v)
        self._update_page_held()

    def _update_page_held(self) -> None:
        new = self.dev_page_held | self.virtual_page_held
        old = self.page_held
        self.page_held = new
        if self.locked:
            return
        if self._lock_scene and new - old:
            self._stop_scene()
            self._push()
        if new != old:
            self.activity()
        for s in sorted(new - old):
            self._slot_down(s)
        for s in sorted(old - new):
            self._slot_up(s)

    # ------------------------------------------------------------------
    # internal actions
    # ------------------------------------------------------------------
    def _internal_action(self, a: dict, ctx: dict) -> None:
        try:
            self._internal_action_inner(a, ctx)
        finally:
            done = ctx.get("_done")
            if done:
                done()   # a multi-step action on the action thread waits for this step

    def _internal_action_inner(self, a: dict, ctx: dict) -> None:
        t = a.get("type")
        if t == "page":
            self._page_action(a)
        elif t == "folder":
            if isinstance(ctx.get("index"), int):
                self._open_folder(ctx["index"])
        elif t == "profile":
            pid = a.get("profile") or None
            if pid and pid not in {p["id"] for p in self.cfg["profiles"]}:
                return
            self.pinned_profile = pid
            self._view_reset()
            if pid:
                self.notice.emit("Profile", f"{self.profile()['name']} (pinned until you switch back to automatic)")
        elif t == "brightness":
            self._brightness_action(a)
        elif t == "password":
            self.password_key()
        elif t == "timer":
            uid = ctx.get("uid", "")
            if uid in self.timers:
                del self.timers[uid]
            else:
                minutes = float(a.get("minutes", 25) or 0)
                now = time.monotonic()
                self.timers[uid] = {"start": now, "end": now + minutes * 60 if minutes else None,
                                    "minutes": minutes, "label": ctx.get("label") or ""}
            self.refresh()

    def password_key(self) -> None:
        """Type the saved password, but only where one is being asked for."""
        store = self.cfg["settings"].get("password_store", "")
        if not store:
            self.notice.emit("Password key", "No password saved yet: Tessera ▸ Settings ▸ Password key.")
            return
        if self.own_window_active and not self.locked:
            self.notice.emit("Password not typed", "Tessera's own window is in front.")
            return
        if self._pw_busy or time.monotonic() - self._pw_last < 3.0:
            return   # one at a time: a second press must never type it into whatever comes next
        if system.view_held() and not self.locked:
            return   # another key is briefly visiting a different window: where focus is isn't known
        try:
            where, target = P.decide(self.locked, self.window[0], self.window_pid)
        except P.Refused as e:
            self.notice.emit("Password not typed", str(e))
            return
        except Exception as e:  # noqa: BLE001
            self.notice.emit("Password not typed", f"Couldn't check where it would go: {type(e).__name__}")
            return
        self._pw_busy = True

        def work():
            try:
                self.runner.deliver_password(where, target, store, self._recheck(where, target))
            finally:
                self._pw_busy = False
                self._pw_last = time.monotonic()
        self.runner.run_call(work, "Password key")

    def _recheck(self, where: str, target):
        """Runs on the action thread right before typing (and before Enter): is the
        prompt the key was pressed for still there? Raises P.Refused if not."""
        def check():
            locked_now = system.screen_locked()       # asked from the screen locker itself
            if where == "lock":
                if not locked_now:
                    raise P.Refused("The screen isn't locked any more.")
                return
            if locked_now:
                raise P.Refused("The screen got locked.")
            if system.view_held():
                raise P.Refused("Another key is switching windows.")
            if self.own_window_active:
                raise P.Refused("Tessera's own window is in front.")
            again = P.decide(False, self.window[0], self.window_pid)
            if again != (where, target):
                raise P.Refused("The password prompt changed. Press the key again.")
        return check

    def _page_action(self, a: dict) -> None:
        op = a.get("op", "next")
        n = len(self.pages())
        if op == "back":
            if self.folder_path:
                self.folder_path.pop()
            else:
                self.page = (self.page - 1) % n
        elif op == "home":
            self.folder_path, self.page = [], 0
        elif op == "main":
            # the main layout (Home): its first page, or its next page if already there
            own = self.own_page_count()
            if own < n and self.page < own:
                self.page = own
            elif own < n:
                self.page = own + (self.page - own + (0 if self.folder_path else 1)) % (n - own)
            elif not self.folder_path:
                self.page = (self.page + 1) % n
            self.folder_path = []
        elif op == "app":
            # back to the app's own keys: its first page, or its next page if already there
            own = self.own_page_count()
            if self.page >= own:
                self.page = 0
            elif not self.folder_path:
                self.page = (self.page + 1) % own
            self.folder_path = []
        elif self.folder_path and op in ("next", "prev"):
            self.folder_path.pop()
        elif op == "next":
            self.page = (self.page + 1) % n
        elif op == "prev":
            self.page = (self.page - 1) % n
        elif op == "first":
            self.page, self.folder_path = 0, []
        elif op == "goto":
            self.page, self.folder_path = max(0, min(n - 1, int(a.get("page", 0)))), []
        self._flush_pending()
        self.refresh()
        self.viewChanged.emit()

    def _open_folder(self, index: int) -> None:
        key = self.visible_keys()[index]
        if key.get("folder") is None:
            return
        self.folder_path.append(index)
        self._flush_pending()
        self.refresh()
        self.viewChanged.emit()

    def _brightness_action(self, a: dict) -> None:
        op = a.get("op", "up")
        if op == "toggle":
            self._stop_scene()
            self.screen_off = not self.screen_off
            self._apply_brightness(self._target_brightness())
            self._push()
            return
        if op == "up":
            self.brightness = min(100, self.brightness + 10)
        elif op == "down":
            self.brightness = max(5, self.brightness - 10)
        elif op == "set":
            self.brightness = max(1, min(100, int(a.get("value", 50))))
        self.screen_off = False
        self.cfg["settings"]["brightness"] = self.brightness   # so the next settings change keeps it
        self._apply_brightness(self._target_brightness())
        self._push()

    def _apply_brightness(self, percent: int) -> None:
        if self.dev:
            try:
                self.dev.set_brightness(percent)
            except D.DeviceError as e:
                log.warning("brightness: %s", e)

    # ------------------------------------------------------------------
    # window tracking
    # ------------------------------------------------------------------
    def refresh_vscode(self) -> None:
        """Ask the running VS Code helpers for their state (e.g. after Tessera starts)."""
        V.BRIDGE.discover()
        new = V.BRIDGE.claude_active()
        if new != self.vscode_claude:
            self.vscode_claude = new
            self.set_profile_auto()

    def on_vscode_state(self, focused: bool, claude: bool, sock_path: str) -> None:
        """From the VS Code helper: focus and whether the Claude chat tab is active."""
        V.BRIDGE.report(focused, claude, sock_path)
        new = V.BRIDGE.claude_active()
        log.debug("VS Code state: focused=%s claude=%s (%s)", focused, claude, sock_path)
        if new != self.vscode_claude:
            log.info("VS Code: Claude chat %s", "active" if new else "not active")
            self.vscode_claude = new
            self.set_profile_auto()

    def on_active_window(self, wclass: str, caption: str, desktop: str, pid: int = 0) -> None:
        self.window_pid = int(pid or 0)
        if (wclass, caption, desktop) == self.window:
            return
        self.window = (wclass, caption, desktop)
        if V.is_vscode_window(wclass, desktop):
            if not V.BRIDGE.known():
                V.BRIDGE.discover()
            self.vscode_claude = V.BRIDGE.claude_active()
        if wclass:
            self.windowSeen.emit(wclass, caption, desktop)
        self.set_profile_auto()

    # ------------------------------------------------------------------
    # device lifecycle
    # ------------------------------------------------------------------
    def _set_dev_state(self, state: str, detail: str = "") -> None:
        if (state, detail) != (self.dev_state, self.dev_detail):
            self.dev_state, self.dev_detail = state, detail
            self.deviceChanged.emit(state, detail)

    def _poll_device(self) -> None:
        if self.dev is not None or self.lent_to:
            return
        path = D.find_hidraw()
        if not path:
            self._set_dev_state("absent")
            return
        if not D.device_accessible(path):
            self._set_dev_state("no_permission", path)
            return
        try:
            dev = D.Keypad(path, on_keys=self._sig_keys.emit, on_page=self._sig_page.emit,
                           on_lost=self._sig_lost.emit)
        except D.PermissionDenied:
            self._set_dev_state("no_permission", path)
            return
        except D.DeviceError as e:
            self._set_dev_state("error", str(e))
            return
        self.dev = dev
        try:
            dev.read_firmware()
        except D.DeviceError:
            pass
        try:
            dev.divert_page_buttons(True)
        except D.DeviceError as e:
            log.warning("page buttons not diverted: %s", e)
        self.dimmed = False
        self._apply_brightness(self._target_brightness())
        self._clear_panel(dev)
        if self.dev is not dev or dev._stop.is_set():
            return  # lost while setting up; _on_lost will report it
        self.device_held = frozenset()
        self.refresh()
        self._push(force=True)
        self._set_dev_state("connected", dev.firmware)
        if self.cfg["settings"].get("notify_connect", True):
            self.notice.emit("MX Keypad connected", f"Profile: {self.profile()['name']}")

    def _clear_panel(self, dev) -> None:
        """Black out the whole panel once: keys only redraw their 118x118 squares, and a
        key's opening shows a few pixels more, so anything another app drew there would stay."""
        try:
            half = render.solid_jpeg(D.PANEL, D.PANEL // 2)
            for y in (0, D.PANEL // 2):
                dev.write_rect(0, y, D.PANEL, D.PANEL // 2, half)
        except (D.DeviceError, ValueError) as e:
            log.info("panel not cleared: %s", e)

    def _on_lost(self, why: str) -> None:
        if self.dev is None:
            return
        self._stop_scene()
        dev, self.dev = self.dev, None
        if dev:
            dev.close()
        self.device_held = frozenset()
        self.dev_page_held = frozenset()
        self._update_held()
        self._update_page_held()
        self._set_dev_state("absent", why)

    def api_lend(self, owner: str, name: str = "") -> str:
        """Hand the keypad to another app (Whack-a-mole) until it calls Reclaim or quits.

        Refused at the lock screen: the keys are how you unlock it."""
        if self.locked:
            return "locked"
        if self.lent_to and self.lent_to != owner:
            return "busy"
        self.lent_to = owner
        self._stop_scene()
        self._cancel_pending()
        for st in self.press.values():
            st["consumed"] = True
            self._stop_press_timers(st)
        if self.dev:
            dev, self.dev = self.dev, None
            dev.close()          # also gives the page buttons back to the keypad
        self.device_held = frozenset()
        self.dev_page_held = frozenset()
        self._update_held()
        self._update_page_held()
        self._set_dev_state("lent", name or owner)
        log.info("keypad lent to %s (%s)", name or "an app", owner)
        return "ok"

    def api_reclaim(self, owner: str = "") -> str:
        if not self.lent_to or (owner and owner != self.lent_to):
            return "ok"
        log.info("keypad back from %s", self.lent_to)
        self.lent_to = None
        self._set_dev_state("absent")
        # give the borrower a moment to close its handle
        QTimer.singleShot(250, self._poll_device)
        return "ok"

    def shutdown(self) -> None:
        self._stop_scene()
        self._tick.stop()
        self._poll.stop()
        if self.dev:
            blank = render.blank_jpeg() if self.cfg["settings"].get("clear_on_exit", True) else None
            self.dev.close(blank_jpeg=blank)
            self.dev = None
        self.runner.stop()

    def _error(self, msg: str) -> None:
        log.warning(msg)
        if self.cfg["settings"].get("notify_errors", True):
            self.notice.emit("Tessera: action failed", msg)

    # ------------------------------------------------------------------
    # scripting API (D-Bus / CLI)
    # ------------------------------------------------------------------
    def api_set_key(self, key_id: str, props: dict) -> str:
        allowed = {"label", "icon", "bg", "fg", "big", "progress", "image", "blink"}
        clean = {}
        for k, v in props.items():
            if k not in allowed or v is None:
                continue
            try:
                clean[k] = bool(v) if k == "blink" else float(v) if k == "progress" else str(v)
            except (TypeError, ValueError):
                continue
        if props.get("merge") and key_id in self.overlays:
            self.overlays[key_id].update(clean)
        else:
            self.overlays[key_id] = clean
        self.refresh()
        found = any(k.get("id") == key_id for k in self.visible_keys())
        return "ok" if found else "ok (key not on screen right now)"

    def api_clear_key(self, key_id: str) -> str:
        self.overlays.pop(key_id, None)
        self.refresh()
        return "ok"

    def api_set_profile(self, name: str) -> str:
        if name.lower() in ("auto", "automatic", ""):
            self.pinned_profile = None
            self._view_reset()
            return "ok"
        for p in self.cfg["profiles"]:
            if p["id"] == name or p["name"].lower() == name.lower():
                self.pinned_profile = p["id"]
                self._view_reset()
                return "ok"
        return f"no profile named {name}"

    def api_page(self, op: str) -> str:
        if op.isdigit():
            self._page_action({"op": "goto", "page": int(op) - 1})
        else:
            self._page_action({"op": op})
        return "ok"

    def api_press(self, n: int) -> str:
        if not 1 <= n <= 9:
            return "key must be 1-9"
        self.virtual_press(n - 1, True)
        QTimer.singleShot(60, lambda: self.virtual_press(n - 1, False))
        return "ok"

    def api_brightness(self, percent: int) -> str:
        self._brightness_action({"op": "set", "value": percent})
        return "ok"

    def api_status(self) -> dict:
        return {"device": self.dev_state, "lent_to": self.lent_to or "", "firmware": self.dev.firmware if self.dev else "",
                "profile": self.profile()["name"], "pinned": bool(self.pinned_profile),
                "page": self.view_name(), "window": self.window[0], "brightness": self.brightness,
                "vscode_claude_chat": self.vscode_claude, "vscode_helper": V.BRIDGE.known()}
