#!/usr/bin/env python3
"""Render the keypad-app pictures in docs/images/: whackamole.png and detour.png.

Each app runs offscreen in a throwaway HOME, so your scores and DETOUR sessions
are not touched. Whack-a-mole also gets a private D-Bus session and no keypad,
so it never borrows the real one from Tessera:

    python3 tools/screenshots_apps.py

The game is played by a script in real time, so each run catches a slightly
different moment; run it again if the frame is dull.
"""

import os
import random
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "docs", "images")


def isolated_env(home: str) -> dict:
    env = dict(os.environ, HOME=home, QT_QPA_PLATFORM="offscreen", PYTHONPATH=ROOT)
    for var, sub in (("XDG_DATA_HOME", "d"), ("XDG_CONFIG_HOME", "c"), ("XDG_STATE_HOME", "s"),
                     ("XDG_CACHE_HOME", "k")):
        env[var] = os.path.join(home, sub)
    return env


def whackamole_in_process(out: str) -> int:
    """Play a scripted game of Normal for a while and grab the window with moles up."""
    from unittest import mock
    sys.path.insert(0, ROOT)
    import tessera.device as D
    import tessera.system as S
    from whackamole import game as G
    from whackamole import keypad as K
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QApplication

    random.seed(4)
    box = {"t0": time.monotonic()}

    def plan():
        g = box["game"]
        g.start("normal")

        def whack():
            now = time.monotonic()
            g.update(now)
            if g.state == "play":
                for i, h in enumerate(g.holes):
                    if h.phase == "up" and h.kind != "bomb" and g.clk - h.since > 0.75 and random.random() < 0.6:
                        g.press(i, now)
        box["timer"] = t = QTimer()
        t.timeout.connect(whack)
        t.start(120)

        def grab():
            g.update(time.monotonic())
            up = sum(h.phase in ("up", "hit") for h in g.holes)
            hit = any(h.phase == "hit" for h in g.holes)
            if (up >= 4 and hit) or time.monotonic() - box["t0"] > 25:
                win = [w for w in QApplication.topLevelWidgets() if w.isVisible()][0]
                win.grab().save(out)
                QApplication.instance().quit()
            else:
                QTimer.singleShot(40, grab)
        QTimer.singleShot(9000, grab)

    real_init = G.Game.__init__

    def init(self, *a, **k):
        real_init(self, *a, **k)
        box["game"] = self
        QTimer.singleShot(500, plan)

    def acquire(self):
        self._set("connected")       # look like normal play; nothing is sent anywhere
        return False

    with mock.patch.object(D, "find_hidraw", return_value=None), \
            mock.patch.object(S, "service_running", return_value=False), \
            mock.patch.object(G.Game, "__init__", init), \
            mock.patch.object(K.KeypadLink, "acquire", acquire):
        from whackamole import app
        return app.main([])


def whackamole() -> None:
    home = tempfile.mkdtemp(prefix="tessera-shot-")
    try:
        subprocess.run(["dbus-run-session", "--", sys.executable, os.path.abspath(__file__), "--whackamole-child",
                        os.path.join(OUT, "whackamole.png")], env=isolated_env(home), timeout=60,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
    finally:
        shutil.rmtree(home, ignore_errors=True)


def detour() -> None:
    """Break Its Favourite Route after some training, a wall just placed on the cat's route."""
    home = tempfile.mkdtemp(prefix="tessera-shot-")
    try:
        subprocess.run([sys.executable, "-m", "detour", "--snapshot", os.path.join(OUT, "detour.png"),
                        "--size", "1400x880", "--page", "playground:view=world:train=25:wall:step=3"],
                       env=isolated_env(home), cwd=ROOT, timeout=60,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
    finally:
        shutil.rmtree(home, ignore_errors=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--whackamole-child"]:
        sys.exit(whackamole_in_process(sys.argv[2]))
    os.makedirs(OUT, exist_ok=True)
    whackamole()
    detour()
    print("wrote whackamole.png, detour.png")
