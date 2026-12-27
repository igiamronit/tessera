"""Keypad apps that come with Tessera: Whack-a-mole and DETOUR.

Each runs as its own program, started from Tessera's Apps button or tray menu.
It borrows the keypad through Tessera's Lend/Reclaim D-Bus methods, so:

* Tessera keeps the lock screen: it refuses to lend the keys while the screen
  is locked, and every app gives them back when the screen locks.
* If an app quits or crashes, Tessera takes the keys back by itself
  (it watches the borrower's bus name), and a crash can't take Tessera down.
* Each app keeps its own look and settings; nothing here touches Tessera's config.

Apps are started in their own systemd scope when possible, so quitting Tessera
doesn't kill a game in progress (it just keeps the keys until it is closed).
"""

from __future__ import annotations

import logging
import os
import shutil
import sys
from dataclasses import dataclass, field

from . import paths

log = logging.getLogger("tessera.apps")


@dataclass(frozen=True)
class KeypadApp:
    key: str            # also the module name and the window's desktop-file id
    name: str
    blurb: str
    icon: str           # icon file, relative to the repository
    bus_name: str       # D-Bus name the app holds while it is open
    about: str          # one or two sentences for the Apps panel
    args: tuple = field(default_factory=tuple)

    @property
    def icon_path(self) -> str:
        return os.path.join(paths.REPO_DIR, self.icon)


APPS = (
    KeypadApp("whackamole", "Whack-a-mole", "Arcade game on the keys", "whackamole/data/whackamole.svg",
              "org.tessera.WhackAMole",
              "Moles pop up on the keys. Hit them before they hide. Three levels, best scores kept."),
    KeypadApp("detour", "DETOUR", "Teach a cat to find its way", "detour/assets/detour.svg",
              "org.tessera.Detour",
              "A little cat learns to cross the keys. Put a wall on its route and watch it find a detour.",
              ("--connect",)),
)
BY_KEY = {a.key: a for a in APPS}


def by_name(name: str):
    """The app whose display name Tessera shows while it has the keys (Lend's name)."""
    return next((a for a in APPS if a.name == name), None)


def is_open(app: KeypadApp) -> bool:
    try:
        from . import system
        return bool(system.session_bus().name_has_owner(app.bus_name))
    except Exception:  # noqa: BLE001  (no bus: just don't show the badge)
        return False


def command(app: KeypadApp) -> list[str]:
    """The command line that starts ``app`` from this repository."""
    cmd = [sys.executable, "-m", app.key, *app.args]
    if shutil.which("systemd-run"):
        # its own scope: logs and lifetime are separate from Tessera's
        cmd = ["systemd-run", "--user", "--scope", "--collect", "--quiet",
               f"--description={app.name} (started by Tessera)", "--", *cmd]
    return cmd


def environment() -> dict[str, str]:
    env = dict(os.environ)
    old = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = paths.REPO_DIR + (os.pathsep + old if old else "")
    return env


def menu_into(menu, engine=None, on_fail=None) -> None:
    """Fill a QMenu (the tray's) with one entry per app; refreshed each time it opens."""
    from PyQt6.QtGui import QIcon

    def start(key):
        if not launch(key) and on_fail is not None:
            on_fail(BY_KEY[key].name)

    def fill():
        menu.clear()
        lent = engine.dev_detail if engine is not None and engine.dev_state == "lent" else ""
        for a in APPS:
            state = "  (using the keys)" if lent == a.name else ("  (open)" if is_open(a) else "")
            menu.addAction(QIcon(a.icon_path), f"{a.name}{state}  ·  {a.blurb}", lambda k=a.key: start(k))
    fill()
    menu.aboutToShow.connect(fill)


# ---- installation --------------------------------------------------------------
# Each app gets a *hidden* desktop entry: it is not in the app menu (the apps live
# in Tessera), but the taskbar can still show the app's icon and name.

ICON_DIR = os.path.join(paths.HOME, ".local/share/icons/hicolor/scalable/apps")


def desktop_file(app: KeypadApp) -> str:
    return os.path.join(paths.APPS_DIR, f"{app.key}.desktop")


def icon_dst(app: KeypadApp) -> str:
    return os.path.join(ICON_DIR, f"{app.key}.svg")


def desktop_entry(app: KeypadApp) -> str:
    return "\n".join([
        "[Desktop Entry]",
        "Type=Application",
        f"Name={app.name}",
        f"Comment={app.blurb} (opens from Tessera's Apps button)",
        f"Exec=env PYTHONPATH={paths.REPO_DIR} {sys.executable} -m {app.key}",
        f"Icon={app.key}",
        "Terminal=false",
        "NoDisplay=true",
        f"StartupWMClass={app.key}",
    ]) + "\n"


def _old_launcher(app: KeypadApp) -> str:
    return os.path.join(paths.BIN_DIR, app.key)


def install() -> list[str]:
    os.makedirs(paths.APPS_DIR, exist_ok=True)
    os.makedirs(ICON_DIR, exist_ok=True)
    done = []
    for app in APPS:
        with open(desktop_file(app), "w") as f:
            f.write(desktop_entry(app))
        shutil.copyfile(app.icon_path, icon_dst(app))
        done += [desktop_file(app), icon_dst(app)]
        _remove_old_launcher(app)
    return done


def _remove_old_launcher(app: KeypadApp) -> None:
    """Earlier versions put a separate command in ~/.local/bin; the apps now open from Tessera."""
    p = _old_launcher(app)
    try:
        with open(p) as f:
            head = f.read(300)
    except OSError:
        return
    if "written by install.sh" in head or "written by " in head and app.name in head:
        os.remove(p)


def uninstall() -> None:
    for app in APPS:
        for p in (desktop_file(app), icon_dst(app)):
            if os.path.exists(p):
                os.remove(p)
        _remove_old_launcher(app)


def launch(key: str) -> bool:
    """Start an app (a running one just comes to the front). Returns False if it could not start."""
    app = BY_KEY[key]
    from PyQt6.QtCore import QProcess, QProcessEnvironment
    cmd = command(app)
    proc = QProcess()
    proc.setProgram(cmd[0])
    proc.setArguments(cmd[1:])
    env = QProcessEnvironment()
    for k, v in environment().items():
        env.insert(k, v)
    proc.setProcessEnvironment(env)
    proc.setWorkingDirectory(paths.HOME)
    ok, pid = proc.startDetached()
    if ok:
        log.info("started %s (pid %s)", app.name, pid)
    else:
        log.warning("could not start %s: %s", app.name, " ".join(cmd))
    return bool(ok)
