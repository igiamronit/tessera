"""The Password key: decide whether a password is really being asked for, and
deliver it only there.

Allowed targets:
  lock     the lock screen (Tessera knows the session is locked)
  dialog   KDE's "Authentication required" (polkit) dialog is the active window
  konsole  the active Konsole tab runs sudo / su / … waiting for a password and
           its last line asks for one; the text goes straight to that tab
  vscode   VS Code's active terminal runs sudo / su / … waiting for a password

Anything else is refused with the reason, so a stray press can never type the
password into a chat, a document or a shell (where it would land in history).
"""

from __future__ import annotations

import logging
import os
import re

import dbus

from . import system
from . import vscode as V

log = logging.getLogger(__name__)

PROMPTERS = {"sudo", "sudo-rs", "su", "su-rs", "sudoedit", "doas", "passwd", "pkexec", "run0", "login"}
POLKIT_CLASSES = {"polkit-kde-authentication-agent-1", "org.kde.polkit-kde-authentication-agent-1"}
KONSOLE_CLASSES = {"konsole", "org.kde.konsole", "yakuake", "org.kde.yakuake"}
PROMPT_RE = re.compile(r"(password|passphrase|passwort|mot de passe|contraseña)[^\n]*:\s*$", re.IGNORECASE)


class Refused(Exception):
    """Not typed, with a reason for the user."""


def _comm(pid: int) -> str:
    try:
        with open(f"/proc/{pid}/comm") as f:
            return f.read().strip()
    except OSError:
        return ""


def _has_children(pid: int) -> bool:
    try:
        for t in os.listdir(f"/proc/{pid}/task"):
            with open(f"/proc/{pid}/task/{t}/children") as f:
                if f.read().split():
                    return True
    except OSError:
        return True   # can't tell: be safe
    return False


def _euid(pid: int) -> int:
    try:
        with open(f"/proc/{pid}/status") as f:
            for line in f:
                if line.startswith("Uid:"):
                    return int(line.split()[2])
    except (OSError, ValueError, IndexError):
        pass
    return -1


def waiting_for_password(pid: int) -> bool:
    """sudo/su/… in the foreground, not yet running anything (so still at its prompt).
    It must really be the setuid-root program: any program can call itself "sudo"."""
    return pid > 0 and _comm(pid) in PROMPTERS and _euid(pid) == 0 and not _has_children(pid)


def foreground_of_shell(shell_pid: int) -> int:
    """Foreground process group of the terminal a shell is attached to."""
    try:
        with open(f"/proc/{shell_pid}/stat") as f:
            fields = f.read().rsplit(")", 1)[1].split()
        return int(fields[5])   # tpgid
    except (OSError, ValueError, IndexError):
        return 0


def _last_line(text: str) -> str:
    lines = [ln.rstrip() for ln in text.splitlines() if ln.strip()]
    return lines[-1] if lines else ""


# --------------------------------------------------------------------------
# Konsole
# --------------------------------------------------------------------------

def _konsole_services(window_pid: int) -> list[str]:
    names = [str(n) for n in system._iface("org.freedesktop.DBus", "/org/freedesktop/DBus",
                                           "org.freedesktop.DBus").ListNames()]
    konsoles = [n for n in names if n.startswith("org.kde.konsole-") or n == "org.kde.yakuake"]
    if window_pid:
        exact = [n for n in konsoles if n == f"org.kde.konsole-{window_pid}"]
        if exact:
            return exact
    return konsoles


def konsole_prompt(window_pid: int) -> tuple[str, int]:
    """(service, session id) of the active Konsole tab waiting for a password."""
    found = []
    for svc in _konsole_services(window_pid):
        try:
            for wp in (f"/Windows/{i}" for i in range(1, 21)):
                try:
                    sid = int(system._iface(svc, wp, "org.kde.konsole.Window").currentSession(timeout=1))
                except dbus.DBusException:
                    continue   # that window was closed; later ones may still exist
                sess = system._iface(svc, f"/Sessions/{sid}", "org.kde.konsole.Session")
                fg = int(sess.foregroundProcessId())
                if not waiting_for_password(fg):
                    continue
                text = str(sess.getAllDisplayedText(False, signature="b"))
                if PROMPT_RE.search(_last_line(text)):
                    found.append((svc, sid))
        except dbus.DBusException as e:
            log.debug("konsole %s: %s", svc, e)
    if len(found) == 1:
        return found[0]
    if not found:
        raise Refused("The terminal isn't asking for a password (no sudo/su prompt in the current tab).")
    raise Refused("Several terminals are asking for a password; type it by hand this time.")


def send_to_konsole(target: tuple[str, int], secret: str) -> None:
    svc, sid = target
    sess = system._iface(svc, f"/Sessions/{sid}", "org.kde.konsole.Session")
    sess.sendText(secret + "\r")


# --------------------------------------------------------------------------
# Deciding
# --------------------------------------------------------------------------

def decide(locked: bool, wclass: str, window_pid: int) -> tuple[str, object]:
    """Where the password may go right now, or raise Refused."""
    if locked:
        return "lock", None
    c = (wclass or "").lower()
    if c in POLKIT_CLASSES:
        return "dialog", None
    if c in KONSOLE_CLASSES:
        return "konsole", konsole_prompt(window_pid)
    if V.is_vscode_window(wclass):
        try:
            info = V.BRIDGE.terminal_info()
        except V.VSCodeError as e:
            raise Refused(f"VS Code's terminal can't be checked: {e}") from e
        pid = int(info.get("pid") or 0)
        if not pid:
            raise Refused("VS Code has no terminal open.")
        if not waiting_for_password(foreground_of_shell(pid)):
            raise Refused("VS Code's terminal isn't asking for a password (no sudo/su prompt).")
        return "vscode", pid
    raise Refused("Only types on the lock screen, in a password dialog, or at a sudo/su prompt in a terminal.")
