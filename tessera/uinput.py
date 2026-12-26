"""A tiny virtual keyboard on /dev/uinput (works on Wayland and X11).

No third-party modules: the ioctls are issued with fcntl. Access to
/dev/uinput comes from the udev rule that `setup/grant-access.sh` installs.
"""

from __future__ import annotations

import fcntl
import logging
import os
import re
import struct
import threading
import time

log = logging.getLogger(__name__)

EV_SYN, EV_KEY = 0x00, 0x01
SYN_REPORT = 0

UI_SET_EVBIT = 0x40045564
UI_SET_KEYBIT = 0x40045565
UI_DEV_SETUP = 0x405C5503
UI_DEV_CREATE = 0x5501
UI_DEV_DESTROY = 0x5502
BUS_USB = 0x03

# Linux input-event-codes.h
KEYS = {
    "esc": 1, "1": 2, "2": 3, "3": 4, "4": 5, "5": 6, "6": 7, "7": 8, "8": 9, "9": 10, "0": 11,
    "minus": 12, "equal": 13, "backspace": 14, "tab": 15,
    "q": 16, "w": 17, "e": 18, "r": 19, "t": 20, "y": 21, "u": 22, "i": 23, "o": 24, "p": 25,
    "leftbrace": 26, "rightbrace": 27, "enter": 28, "leftctrl": 29,
    "a": 30, "s": 31, "d": 32, "f": 33, "g": 34, "h": 35, "j": 36, "k": 37, "l": 38,
    "semicolon": 39, "apostrophe": 40, "grave": 41, "leftshift": 42, "backslash": 43,
    "z": 44, "x": 45, "c": 46, "v": 47, "b": 48, "n": 49, "m": 50,
    "comma": 51, "dot": 52, "slash": 53, "rightshift": 54, "kpasterisk": 55, "leftalt": 56,
    "space": 57, "capslock": 58,
    "f1": 59, "f2": 60, "f3": 61, "f4": 62, "f5": 63, "f6": 64, "f7": 65, "f8": 66, "f9": 67, "f10": 68,
    "numlock": 69, "scrolllock": 70,
    "kp7": 71, "kp8": 72, "kp9": 73, "kpminus": 74, "kp4": 75, "kp5": 76, "kp6": 77, "kpplus": 78,
    "kp1": 79, "kp2": 80, "kp3": 81, "kp0": 82, "kpdot": 83,
    "f11": 87, "f12": 88, "kpenter": 96, "rightctrl": 97, "kpslash": 98, "sysrq": 99, "rightalt": 100,
    "home": 102, "up": 103, "pageup": 104, "left": 105, "right": 106, "end": 107, "down": 108,
    "pagedown": 109, "insert": 110, "delete": 111,
    "mute": 113, "volumedown": 114, "volumeup": 115, "power": 116, "kpequal": 117, "pause": 119,
    "leftmeta": 125, "rightmeta": 126, "compose": 127,
    "stop": 128, "again": 129, "undo": 131, "copy": 133, "open": 134, "paste": 135, "find": 136, "cut": 137,
    "help": 138, "menu": 139, "calc": 140, "sleep": 142, "www": 150, "mail": 155, "back": 158, "forward": 159,
    "nextsong": 163, "playpause": 164, "previoussong": 165, "stopcd": 166, "refresh": 173,
    "f13": 183, "f14": 184, "f15": 185, "f16": 186, "f17": 187, "f18": 188, "f19": 189, "f20": 190,
    "f21": 191, "f22": 192, "f23": 193, "f24": 194,
    "print": 210, "brightnessdown": 224, "brightnessup": 225, "micmute": 248,
}

# Friendly names (as written by people and by QKeySequence) -> KEYS name
ALIASES = {
    "ctrl": "leftctrl", "control": "leftctrl", "shift": "leftshift", "alt": "leftalt", "altgr": "rightalt",
    "meta": "leftmeta", "super": "leftmeta", "win": "leftmeta", "windows": "leftmeta", "cmd": "leftmeta",
    "return": "enter", "escape": "esc", "del": "delete", "ins": "insert", "pgup": "pageup", "pgdown": "pagedown",
    "page up": "pageup", "page down": "pagedown", "pgdn": "pagedown", "backtab": "tab",
    "arrowup": "up", "arrowdown": "down", "arrowleft": "left", "arrowright": "right",
    "-": "minus", "=": "equal", "[": "leftbrace", "]": "rightbrace", ";": "semicolon", "'": "apostrophe",
    "`": "grave", "\\": "backslash", ",": "comma", ".": "dot", "/": "slash", " ": "space",
    "printscreen": "print", "print screen": "print", "prtsc": "print",
    "media play": "playpause", "mediaplay": "playpause", "media play/pause": "playpause",
    "mediatoggleplaypause": "playpause", "media next": "nextsong", "medianext": "nextsong",
    "media previous": "previoussong", "mediaprevious": "previoussong", "media stop": "stopcd",
    "volume down": "volumedown", "volume up": "volumeup", "volume mute": "mute",
    "microphone mute": "micmute", "*": "kpasterisk", "+": "kpplus",
}

# US layout: character -> (key name, needs shift)
_SHIFTED = {
    "!": "1", "@": "2", "#": "3", "$": "4", "%": "5", "^": "6", "&": "7", "*": "8", "(": "9", ")": "0",
    "_": "minus", "+": "equal", "{": "leftbrace", "}": "rightbrace", ":": "semicolon", '"': "apostrophe",
    "~": "grave", "|": "backslash", "<": "comma", ">": "dot", "?": "slash",
}
_PLAIN = {"-": "minus", "=": "equal", "[": "leftbrace", "]": "rightbrace", ";": "semicolon", "'": "apostrophe",
          "`": "grave", "\\": "backslash", ",": "comma", ".": "dot", "/": "slash", " ": "space",
          "\n": "enter", "\t": "tab"}

MODIFIERS = {"leftctrl", "rightctrl", "leftshift", "rightshift", "leftalt", "rightalt", "leftmeta", "rightmeta"}


def char_to_key(ch: str):
    """(key name, shift) for a character on a US layout, or None."""
    if "a" <= ch <= "z" or "0" <= ch <= "9":
        return ch, False
    if "A" <= ch <= "Z":
        return ch.lower(), True
    if ch in _PLAIN:
        return _PLAIN[ch], False
    if ch in _SHIFTED:
        return _SHIFTED[ch], True
    return None


def _token_names(tok: str) -> list[str]:
    low = tok.strip().lower()
    if low in KEYS:
        return [low]
    if low in ALIASES and ALIASES[low] in KEYS:
        return [ALIASES[low]]
    if len(tok) == 1:
        k = char_to_key(tok)
        if k:
            return (["leftshift"] if k[1] else []) + [k[0]]
    raise ValueError(f"unknown key '{tok}'")


def parse_combo(text: str) -> list[list[str]]:
    """Parse 'Ctrl+Shift+P', 'Ctrl++' or a sequence 'Ctrl+K, Ctrl+C' into chords of key names."""
    text = text.strip()
    if not text:
        raise ValueError("empty shortcut")
    parts = re.split(r"(?<=[^,]),\s+|^,\s+", text) if ", " in text else [text]
    chords = []
    for part in parts:
        part = part.strip()
        if not part:
            continue
        if part == "+":
            mods, key = [], "+"
        elif part.endswith("++"):
            mods, key = part[:-2].split("+") if part[:-2] else [], "+"
        else:
            *mods, key = part.split("+")
        names: list[str] = []
        for tok in [m for m in mods if m.strip()] + [key]:
            for n in _token_names(tok):
                if n not in names:
                    names.append(n)
        chords.append(names)
    return chords


class VirtualKeyboard:
    def __init__(self):
        self.fd = None
        self.error = ""
        self._lock = threading.Lock()

    def available(self) -> bool:
        return os.access("/dev/uinput", os.W_OK)

    def open(self) -> bool:
        if self.fd is not None:
            return True
        try:
            fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
        except OSError as e:
            self.error = f"/dev/uinput: {e.strerror}"
            return False
        try:
            fcntl.ioctl(fd, UI_SET_EVBIT, EV_KEY)
            fcntl.ioctl(fd, UI_SET_EVBIT, EV_SYN)
            for code in set(KEYS.values()):
                fcntl.ioctl(fd, UI_SET_KEYBIT, code)
            name = b"Tessera virtual keyboard"
            setup = struct.pack("<HHHH80sI", BUS_USB, 0x1209, 0x7E55, 1, name, 0)
            fcntl.ioctl(fd, UI_DEV_SETUP, setup)
            fcntl.ioctl(fd, UI_DEV_CREATE)
        except OSError as e:
            os.close(fd)
            self.error = f"uinput setup failed: {e}"
            log.error(self.error)
            return False
        self.fd = fd
        time.sleep(0.25)  # let the compositor pick the new device up
        return True

    def _emit(self, type_: int, code: int, value: int) -> None:
        now = time.time()
        sec = int(now)
        usec = int((now - sec) * 1_000_000)
        os.write(self.fd, struct.pack("llHHi", sec, usec, type_, code, value))

    def _key(self, code: int, down: bool) -> None:
        self._emit(EV_KEY, code, 1 if down else 0)
        self._emit(EV_SYN, SYN_REPORT, 0)

    def chord(self, names: list[str], hold_ms: int = 20) -> None:
        codes = [KEYS[n] for n in names]
        mods = [c for n, c in zip(names, codes) if n in MODIFIERS]
        rest = [c for n, c in zip(names, codes) if n not in MODIFIERS]
        for c in mods + rest:
            self._key(c, True)
            time.sleep(0.004)
        time.sleep(hold_ms / 1000)
        for c in reversed(mods + rest):
            self._key(c, False)
            time.sleep(0.004)

    def shortcut(self, text: str) -> None:
        chords = parse_combo(text)
        with self._lock:
            if not self.open():
                raise RuntimeError(self.error or "virtual keyboard unavailable")
            for i, ch in enumerate(chords):
                if i:
                    time.sleep(0.05)
                self.chord(ch)

    def press_key(self, name: str, down: bool) -> None:
        with self._lock:
            if not self.open():
                raise RuntimeError(self.error or "virtual keyboard unavailable")
            self._key(KEYS[ALIASES.get(name, name)], down)

    def type_text(self, text: str, delay_ms: int = 6) -> list[str]:
        """Type ASCII text; returns characters that could not be typed."""
        skipped = []
        with self._lock:
            if not self.open():
                raise RuntimeError(self.error or "virtual keyboard unavailable")
            shift = KEYS["leftshift"]
            for ch in text:
                k = char_to_key(ch)
                if k is None:
                    skipped.append(ch)
                    continue
                name, sh = k
                if sh:
                    self._key(shift, True)
                self._key(KEYS[name], True)
                self._key(KEYS[name], False)
                if sh:
                    self._key(shift, False)
                time.sleep(delay_ms / 1000)
        return skipped

    def close(self) -> None:
        with self._lock:
            if self.fd is not None:
                try:
                    fcntl.ioctl(self.fd, UI_DEV_DESTROY)
                except OSError:
                    pass
                os.close(self.fd)
                self.fd = None
