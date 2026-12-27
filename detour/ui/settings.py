"""Persistent preferences (~/.config/detour/settings.json)."""

from __future__ import annotations

import json
import os
from pathlib import Path

DEFAULTS = {
    "first_run_done": False,
    "colorblind": False,
    "reduced_motion": False,
    "sound": False,
    "volume": 0.6,
    "view": "hardware",
    "speed": 4,
    "keypad_fps": 20,          # upper limit; the keypad itself paces frames (~30 key images/s)
    "keypad_pace": "2.5",      # DOT's top animated speed (steps/s) while it plays on the keypad; "0" = no cap
    "auto_connect": False,
    "brightness": 0,           # 0 = use Tessera's brightness
    "keypad_mapping": "default",
    "double_ms": 260,
    "hold_ms": 520,
    "history_limit": 200000,
    "last_experiment": None,
    "presets": {},
}


def config_dir() -> Path:
    d = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "detour"
    d.mkdir(parents=True, exist_ok=True)
    return d


class Settings:
    def __init__(self, path: Path | None = None):
        self.path = path or config_dir() / "settings.json"
        self.data = dict(DEFAULTS)
        try:
            loaded = json.loads(self.path.read_text())
            if isinstance(loaded, dict):
                for k, v in loaded.items():
                    if k in DEFAULTS and (DEFAULTS[k] is None or isinstance(v, type(DEFAULTS[k]))
                                          or (isinstance(DEFAULTS[k], float) and isinstance(v, int))):
                        self.data[k] = v
        except (OSError, ValueError):
            pass

    def get(self, key):
        return self.data.get(key, DEFAULTS.get(key))

    def set(self, key, value) -> None:
        self.data[key] = value
        self.save()

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2))
        os.replace(tmp, self.path)
