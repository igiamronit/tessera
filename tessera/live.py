"""Live values shown on keys: clock, system load, audio state, media, command output.

`LiveSources.refresh(needed)` is called about once a second from the engine
with the set of source names visible right now, so nothing is polled unless a
key on screen shows it. Slow sources run on a background thread.
"""

from __future__ import annotations

import glob
import logging
import os
import re
import subprocess
import threading
import time

from . import system

log = logging.getLogger(__name__)


def _read(path: str) -> str:
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return ""


class LiveSources:
    def __init__(self):
        self.values: dict = {}
        self._cpu_prev = None
        self._lock = threading.Lock()
        self._busy: set = set()
        self._cmd_last: dict = {}
        self.changed_callback = None  # called (from any thread) when a slow value updates

    # ---- cheap sources (main thread) --------------------------------------
    def _cpu(self) -> int:
        parts = _read("/proc/stat").split("\n", 1)[0].split()[1:]
        if not parts:
            return 0
        vals = [int(x) for x in parts]
        idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
        total = sum(vals)
        prev = self._cpu_prev
        self._cpu_prev = (idle, total)
        if not prev or total == prev[1]:
            return self.values.get("cpu", 0)
        return max(0, min(100, round(100 * (1 - (idle - prev[0]) / (total - prev[1])))))

    def _ram(self) -> int:
        info = {}
        for line in _read("/proc/meminfo").splitlines():
            k, _, v = line.partition(":")
            info[k] = int(v.split()[0]) if v.split() else 0
        total = info.get("MemTotal", 0)
        avail = info.get("MemAvailable", 0)
        return round(100 * (total - avail) / total) if total else 0

    def _battery(self):
        for d in sorted(glob.glob("/sys/class/power_supply/BAT*")):
            cap = _read(os.path.join(d, "capacity")).strip()
            status = _read(os.path.join(d, "status")).strip()
            if cap.isdigit():
                return {"percent": int(cap), "status": status}
        return None

    # ---- slow sources (thread) -------------------------------------------
    def _wpctl(self, target: str):
        try:
            out = subprocess.run(["wpctl", "get-volume", target], capture_output=True, text=True, timeout=2).stdout
        except (OSError, subprocess.TimeoutExpired):
            return None
        m = re.search(r"Volume:\s*([0-9.]+)", out)
        if not m:
            return None
        return {"volume": round(float(m.group(1)) * 100), "muted": "MUTED" in out}

    def _slow(self, name: str, fn) -> None:
        if name in self._busy:
            return
        self._busy.add(name)

        def work():
            try:
                val = fn()
                with self._lock:
                    old = self.values.get(name)
                    self.values[name] = val
                if old != val and self.changed_callback:
                    self.changed_callback()
            except Exception as e:
                log.debug("live source %s failed: %s", name, e)
            finally:
                self._busy.discard(name)
        threading.Thread(target=work, daemon=True).start()

    def _run_command(self, cmd: str) -> dict:
        try:
            r = subprocess.run(["bash", "-lc", cmd], capture_output=True, text=True, timeout=20,
                               cwd=os.path.expanduser("~"))
            out = (r.stdout or "").strip().splitlines()
            return {"text": out[0][:40] if out else "", "lines": out[:3], "code": r.returncode}
        except subprocess.TimeoutExpired:
            return {"text": "timeout", "lines": [], "code": -1}
        except OSError as e:
            return {"text": "error", "lines": [str(e)], "code": -1}

    # ---- public -----------------------------------------------------------
    def refresh(self, needed: set, commands: dict) -> None:
        """needed: source names; commands: {command string: interval seconds}."""
        if "cpu" in needed:
            self.values["cpu"] = self._cpu()
        if "ram" in needed:
            self.values["ram"] = self._ram()
        if "battery" in needed:
            self.values["battery"] = self._battery()
        if "mic" in needed:
            self._slow("mic", lambda: self._wpctl("@DEFAULT_AUDIO_SOURCE@"))
        if "volume" in needed:
            self._slow("volume", lambda: self._wpctl("@DEFAULT_AUDIO_SINK@"))
        if "nowplaying" in needed:
            # D-Bus calls must stay on the main thread with dbus-python's Qt loop
            try:
                self.values["nowplaying"] = system.now_playing()
            except Exception as e:
                log.debug("now playing failed: %s", e)
            if not system.is_music(self.values.get("nowplaying")):
                # the media controls may follow a paused video while music plays in another tab
                self._slow("browser_audio", lambda: system.browser_audio_playing(listen=False))
            else:
                self.values["browser_audio"] = False
        now = time.monotonic()
        for cmd, interval in commands.items():
            last = self._cmd_last.get(cmd, 0)
            if now - last >= max(1, interval):
                self._cmd_last[cmd] = now
                self._slow("cmd:" + cmd, lambda c=cmd: self._run_command(c))

    def get(self, name: str):
        with self._lock:
            return self.values.get(name)

    EXPECT_FOR = 3.5   # long enough for the sound check to catch up with a play / pause

    def music_playing(self) -> bool:
        """What a play/pause key shows right now."""
        exp = self.get("np_expect")
        if exp and exp["until"] > time.monotonic():
            return exp["playing"]
        np = self.get("nowplaying")
        if system.is_music(np):
            return np.get("status") == "Playing"
        return bool(self.get("browser_audio"))

    def expect_toggle(self) -> None:
        """A play/pause key was pressed: show the new state now instead of waiting for the
        player (or the sound) to catch up."""
        playing = not self.music_playing()
        with self._lock:
            self.values["np_expect"] = {"playing": playing, "until": time.monotonic() + self.EXPECT_FOR}

    def force_command(self, cmd: str) -> None:
        self._cmd_last.pop(cmd, None)


def live_face(live: dict, sources: LiveSources, key: dict, timer_state=None) -> dict:
    """Face overrides for a key's live setting."""
    t = live.get("type", "none")
    if t == "clock":
        return {"big": time.strftime(live.get("format") or "%H:%M"),
                "label": time.strftime(live.get("sub") if live.get("sub") is not None else "%a %d"), "icon": ""}
    if t == "date":
        return {"big": time.strftime(live.get("format") or "%d"),
                "label": time.strftime(live.get("sub") if live.get("sub") is not None else "%b"), "icon": ""}
    if t == "cpu":
        v = sources.get("cpu") or 0
        return {"big": f"{v}%", "progress": v, "icon": "", "label": key.get("label") or "CPU"}
    if t == "ram":
        v = sources.get("ram") or 0
        return {"big": f"{v}%", "progress": v, "icon": "", "label": key.get("label") or "RAM"}
    if t == "battery":
        b = sources.get("battery")
        if not b:
            return {"big": "—", "icon": "", "label": "No battery"}
        lab = "Charging" if b["status"] == "Charging" else (key.get("label") or "Battery")
        return {"big": f"{b['percent']}%", "progress": b["percent"], "icon": "", "label": lab}
    if t == "mic":
        m = sources.get("mic")
        if m and m["muted"]:
            return {"icon": "microphone-sensitivity-muted", "label": live.get("muted_label") or "Muted",
                    "bg": live.get("muted_bg") or "#b3261e"}
        return {"icon": key.get("icon") or "audio-input-microphone", "label": key.get("label") or "Mic on"}
    if t == "volume":
        v = sources.get("volume")
        if not v:
            return {}
        if live.get("mute_key"):   # a mute button: shows whether sound is on
            if v["muted"]:
                return {"icon": "audio-volume-muted", "label": "Muted", "bg": live.get("muted_bg") or "#8a2f2f"}
            return {"icon": "audio-volume-high", "label": key.get("label") or "Mute"}
        if live.get("level_only"):  # just the level (a separate key mutes)
            return {"big": f"{v['volume']}%", "progress": None if v["muted"] else min(100, v["volume"]),
                    "icon": "", "label": "Muted" if v["muted"] else "Volume"}
        if v["muted"]:
            return {"icon": "audio-volume-muted", "label": "Muted", "bg": live.get("muted_bg") or "#8a2f2f",
                    "progress": None}
        return {"big": f"{v['volume']}%", "progress": min(100, v["volume"]), "icon": "", "label": "Volume"}
    if t == "nowplaying":
        np = sources.get("nowplaying")
        exp = sources.get("np_expect")   # just pressed: the state it is switching to
        expected = exp["playing"] if exp and exp.get("until", 0) > time.monotonic() else None
        if live.get("music_only") and not system.is_music(np):
            np = None   # e.g. a paused YouTube video: not music, don't show it
            playing = sources.get("browser_audio") if expected is None else expected
            if playing:
                # music plays in a tab the media controls aren't following: still show it's on
                return {"icon": "media-playback-pause",
                        "label": "Pause" if live.get("icon_only") else (live.get("idle_label") or "Pause")}
            if expected is False and live.get("icon_only"):
                return {"icon": "media-playback-start", "label": "Play"}
        if not np or not np.get("title"):
            if live.get("icon_only"):    # nothing is making sound: pressing it plays
                return {"icon": "media-playback-start", "label": "Play"}
            if live.get("idle_label"):   # keep the key's own icon
                return {"label": live["idle_label"]}
            return {"label": "Nothing playing", "icon": "media-playback-stopped"}
        playing = np["status"] == "Playing" if expected is None else expected
        icon = "media-playback-pause" if playing else "media-playback-start"
        if live.get("icon_only"):   # a play/pause key that shows what pressing it will do
            return {"icon": icon, "label": "Pause" if playing else "Play",
                    "progress": np.get("progress")}
        face = {"label": np["title"], "icon": icon, "progress": np.get("progress")}
        if live.get("show_artist") and np.get("artist"):
            face["big"] = ""
            face["label"] = f"{np['title']} · {np['artist']}"
        return face
    if t == "command":
        cmd = live.get("command", "")
        r = sources.get("cmd:" + cmd)
        if r is None:
            return {"big": "…", "icon": ""} if live.get("show", "big") == "big" else {"label": "…"}
        face = {}
        if live.get("show", "big") == "big":
            face.update({"big": r["text"], "icon": ""})
        else:
            face["label"] = r["text"]
        if r["code"] == 0 and live.get("ok_bg"):
            face["bg"] = live["ok_bg"]
        elif r["code"] != 0 and live.get("fail_bg"):
            face["bg"] = live["fail_bg"]
        return face
    if t == "timer":
        minutes = float(live.get("minutes", 25) or 0)
        if timer_state:
            minutes = float(timer_state.get("minutes", minutes) or 0)
        if not timer_state:
            label = f"{int(minutes)} min" if minutes else "Stopwatch"
            return {"label": key.get("label") or label, "icon": key.get("icon") or "chronometer"}
        now = time.monotonic()
        if minutes:
            left = max(0, timer_state["end"] - now)
            m, s = divmod(int(left + 0.999), 60)
            total = minutes * 60
            return {"big": f"{m:02d}:{s:02d}", "progress": 100 * (1 - left / total) if total else None,
                    "icon": "", "label": key.get("label") or "Timer"}
        el = int(now - timer_state["start"])
        m, s = divmod(el, 60)
        h, m = divmod(m, 60)
        return {"big": f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}", "icon": "",
                "label": key.get("label") or "Stopwatch"}
    return {}


def needed_sources(keys: list[dict]) -> tuple[set, dict]:
    needed, commands = set(), {}
    for k in keys:
        live = k.get("live") or {}
        t = live.get("type", "none")
        if t in ("cpu", "ram", "battery", "mic", "volume", "nowplaying"):
            needed.add(t)
        elif t == "command" and live.get("command"):
            commands[live["command"]] = int(live.get("interval", 10) or 10)
    return needed, commands
