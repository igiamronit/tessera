"""Where things live, and desktop integration files (launcher, menu entry, autostart)."""

from __future__ import annotations

import os
import shutil
import sys

PKG_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_DIR = os.path.dirname(PKG_DIR)
SETUP_DIR = os.path.join(REPO_DIR, "setup")
GRANT_SCRIPT = os.path.join(SETUP_DIR, "grant-access.sh")
UDEV_RULE = "/etc/udev/rules.d/70-tessera-mx-keypad.rules"

HOME = os.path.expanduser("~")
STATE_DIR = os.path.join(os.environ.get("XDG_STATE_HOME", os.path.join(HOME, ".local/state")), "tessera")
LOG_PATH = os.path.join(STATE_DIR, "tessera.log")
BIN_DIR = os.path.join(HOME, ".local/bin")
LAUNCHER = os.path.join(BIN_DIR, "tessera")
APPS_DIR = os.path.join(HOME, ".local/share/applications")
DESKTOP_FILE = os.path.join(APPS_DIR, "tessera.desktop")
AUTOSTART_FILE = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.join(HOME, ".config")), "autostart", "tessera.desktop")
ICON_SRC = os.path.join(PKG_DIR, "data", "tessera.svg")
ICON_DST = os.path.join(HOME, ".local/share/icons/hicolor/scalable/apps/tessera.svg")


def launcher_path() -> str:
    """Absolute command that starts Tessera (used in hooks and autostart)."""
    if os.path.exists(LAUNCHER):
        return LAUNCHER
    return f"env PYTHONPATH={REPO_DIR} {sys.executable} -m tessera"


def desktop_entry(background: bool = False) -> str:
    exec_line = launcher_path() + (" --background" if background else "")
    lines = [
        "[Desktop Entry]",
        "Type=Application",
        "Name=Tessera",
        "GenericName=MX Keypad settings",
        "Comment=Customize the Logitech MX Keypad on KDE Plasma",
        f"Exec={exec_line}",
        "Icon=tessera",
        "Terminal=false",
        "Categories=Settings;HardwareSettings;Utility;",
        "Keywords=keypad;macro;logitech;mx;stream deck;lcd;shortcut;",
        "StartupNotify=false" if background else "StartupNotify=true",
        "StartupWMClass=tessera",
    ]
    if background:
        lines += ["X-GNOME-Autostart-enabled=true", "X-KDE-autostart-phase=2", "NoDisplay=true"]
    return "\n".join(lines) + "\n"


def write_launcher() -> None:
    os.makedirs(BIN_DIR, exist_ok=True)
    with open(LAUNCHER, "w") as f:
        f.write("#!/bin/sh\n# Tessera launcher (written by install.sh)\n"
                f'PYTHONPATH="{REPO_DIR}${{PYTHONPATH:+:$PYTHONPATH}}" exec {sys.executable} -m tessera "$@"\n')
    os.chmod(LAUNCHER, 0o755)


def install_desktop_files() -> None:
    write_launcher()
    os.makedirs(APPS_DIR, exist_ok=True)
    with open(DESKTOP_FILE, "w") as f:
        f.write(desktop_entry())
    if os.path.exists(ICON_SRC):
        os.makedirs(os.path.dirname(ICON_DST), exist_ok=True)
        shutil.copyfile(ICON_SRC, ICON_DST)


def autostart_enabled() -> bool:
    return os.path.exists(AUTOSTART_FILE)


def set_autostart(on: bool) -> None:
    if on:
        os.makedirs(os.path.dirname(AUTOSTART_FILE), exist_ok=True)
        with open(AUTOSTART_FILE, "w") as f:
            f.write(desktop_entry(background=True))
    elif os.path.exists(AUTOSTART_FILE):
        os.remove(AUTOSTART_FILE)


def uninstall_desktop_files() -> None:
    for p in (LAUNCHER, DESKTOP_FILE, AUTOSTART_FILE, ICON_DST):
        if os.path.exists(p):
            os.remove(p)
