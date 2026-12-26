"""Run key actions. Slow work happens on one worker thread (so a multi-action
runs in order); actions that change Tessera itself are handed back to the
engine on the Qt main thread."""

from __future__ import annotations

import configparser
import glob
import json
import logging
import os
import queue
import re
import shlex
import shutil
import subprocess
import tempfile
import threading
import time

from PyQt6.QtCore import QObject, pyqtSignal

from . import password, secret, system, vscode
from .uinput import VirtualKeyboard, char_to_key

log = logging.getLogger(__name__)

# Common VS Code commands offered in the editor: id -> label.
VSCODE_COMMANDS = {
    "claude-vscode.editor.openLast": "Open Claude Code",
    "claude-vscode.editor.open": "New Claude Code chat (new tab)",
    "claude-vscode.newConversation": "New Claude Code chat (same tab)",
    "claude-vscode.focus": "Focus the Claude Code input",
    "claude-vscode.toggleDictation": "Claude Code voice dictation on/off",
    "claude-vscode.sidebar.open": "Open Claude Code in the side bar",
    "claude-vscode.reviewSessionChanges": "Review Claude Code's changes",
    "claude-vscode.acceptProposedDiff": "Accept Claude's proposed changes",
    "claude-vscode.rejectProposedDiff": "Reject Claude's proposed changes",
    "workbench.action.files.openFile": "Open file…",
    "workbench.action.files.openFolder": "Open folder…",
    "workbench.action.quickOpen": "Go to file (quick open)",
    "workbench.action.showCommands": "Command palette",
    "workbench.view.explorer": "Explorer",
    "workbench.view.search": "Search",
    "workbench.view.scm": "Source control",
    "workbench.view.debug": "Run and debug",
    "workbench.view.extensions": "Extensions",
    "workbench.action.terminal.toggleTerminal": "Toggle terminal",
    "workbench.action.terminal.new": "New terminal",
    "workbench.action.openSettings": "Settings",
    "workbench.action.openGlobalKeybindings": "Keyboard shortcuts",
    "workbench.action.files.save": "Save",
    "workbench.action.files.saveAll": "Save all",
    "workbench.action.closeActiveEditor": "Close tab",
    "workbench.action.togglePanel": "Toggle bottom panel",
    "workbench.action.toggleSidebarVisibility": "Toggle side bar",
    "workbench.action.toggleZenMode": "Zen mode",
    "workbench.action.debug.start": "Start debugging",
    "workbench.action.debug.stop": "Stop debugging",
    "testing.runAll": "Run all tests",
    "editor.action.formatDocument": "Format document",
    "editor.action.commentLine": "Toggle comment",
    "git.commit": "Git: commit",
    "git.sync": "Git: sync",
    "workbench.action.reloadWindow": "Reload window",
}

INTERNAL = {"page", "folder", "profile", "brightness", "timer", "password"}

ACTION_LABELS = {
    "none": "Do nothing",
    "shortcut": "Press a keyboard shortcut",
    "text": "Type text",
    "command": "Run a command",
    "app": "Open an application",
    "open": "Open a file, folder or website",
    "media": "Media and volume",
    "system": "Desktop action",
    "kde": "Any KDE global action",
    "vscode": "VS Code command",
    "password": "Type my password (lock screen, sudo)",
    "page": "Change page",
    "folder": "Open this key's folder",
    "profile": "Switch profile",
    "brightness": "Keypad brightness",
    "timer": "Start or stop a timer",
    "multi": "Several actions in a row",
    "delay": "Wait",
}

PAGE_OPS = {"main": "Home (the main layout)", "app": "Back to this app's keys", "next": "Next page",
            "prev": "Previous page", "first": "First page", "goto": "Go to page…",
            "back": "Back (leave folder)", "home": "First page, leave folders"}
BRIGHTNESS_OPS = {"up": "Brighter", "down": "Dimmer", "set": "Set to…", "toggle": "Screen off / on"}


def describe(a: dict) -> str:
    """One-line human description of an action (for tooltips and lists)."""
    t = a.get("type", "none")
    if t == "none":
        return "Nothing"
    if t == "shortcut":
        return f"Shortcut {a.get('keys', '')}"
    if t == "text":
        txt = a.get("text", "").replace("\n", "⏎")
        return f"Type “{txt[:40]}”"
    if t == "command":
        return f"Run {a.get('command', '')[:50]}"
    if t == "app":
        return f"Open {a.get('name') or a.get('app', '')}"
    if t == "open":
        return f"Open {a.get('target', '')}"
    if t == "media":
        return system.MEDIA_ACTIONS.get(a.get("op", ""), ("Media",))[0]
    if t == "system":
        return system.SYSTEM_ACTIONS.get(a.get("op", ""), ("Desktop action",))[0]
    if t == "password":
        return "Type your password (only where one is asked for)"
    if t == "vscode":
        cmd = a.get("command", "")
        return "VS Code: " + (VSCODE_COMMANDS.get(cmd) or cmd or "nothing chosen")
    if t == "kde":
        return a.get("label") or f"{a.get('component', '')}: {a.get('shortcut', '')}"
    if t == "page":
        op = a.get("op", "next")
        return f"Go to page {int(a.get('page', 0)) + 1}" if op == "goto" else PAGE_OPS.get(op, "Page")
    if t == "folder":
        return "Open folder"
    if t == "profile":
        return f"Switch to profile {a.get('name') or a.get('profile', '')}" if a.get("profile") else "Back to automatic profile"
    if t == "brightness":
        op = a.get("op", "up")
        return f"Brightness {a.get('value', 50)}%" if op == "set" else BRIGHTNESS_OPS.get(op, "Brightness")
    if t == "timer":
        m = a.get("minutes", 25)
        return f"Timer {m} min" if m else "Stopwatch"
    if t == "multi":
        return " → ".join(describe(s) for s in a.get("steps", [])) or "Several actions"
    if t == "delay":
        return f"Wait {a.get('ms', 200)} ms"
    return t


# --------------------------------------------------------------------------
# Applications (.desktop files)
# --------------------------------------------------------------------------

def app_dirs() -> list[str]:
    dirs = [os.path.expanduser("~/.local/share/applications")]
    for d in os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":"):
        dirs.append(os.path.join(d, "applications"))
    dirs += ["/var/lib/snapd/desktop/applications", "/var/lib/flatpak/exports/share/applications",
             os.path.expanduser("~/.local/share/flatpak/exports/share/applications")]
    seen, out = set(), []
    for d in dirs:
        if d not in seen and os.path.isdir(d):
            seen.add(d)
            out.append(d)
    return out


def _read_desktop(path: str) -> dict | None:
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        cp.read(path, encoding="utf-8")
    except (configparser.Error, UnicodeDecodeError, OSError):
        return None
    if "Desktop Entry" not in cp:
        return None
    e = cp["Desktop Entry"]
    if e.get("Type", "Application") != "Application" or e.get("NoDisplay", "false").lower() == "true":
        return None
    if e.get("Hidden", "false").lower() == "true" or not e.get("Exec"):
        return None
    return {"id": os.path.basename(path), "path": path, "name": e.get("Name", os.path.basename(path)),
            "icon": e.get("Icon", ""), "exec": e.get("Exec", ""), "terminal": e.get("Terminal", "false").lower() == "true",
            "wmclass": e.get("StartupWMClass", "")}


def list_apps() -> list[dict]:
    apps = {}
    for d in app_dirs():
        for path in glob.glob(os.path.join(d, "*.desktop")):
            if os.path.basename(path) in apps:
                continue
            info = _read_desktop(path)
            if info:
                apps[info["id"]] = info
    return sorted(apps.values(), key=lambda a: a["name"].lower())


def find_app(app_id: str) -> dict | None:
    if not app_id:
        return None
    if app_id.startswith("/") and app_id.endswith(".desktop"):
        return _read_desktop(app_id)
    name = app_id if app_id.endswith(".desktop") else app_id + ".desktop"
    for d in app_dirs():
        p = os.path.join(d, name)
        if os.path.exists(p):
            return _read_desktop(p)
    return None


def exec_args(exec_line: str) -> list[str]:
    args = []
    for a in shlex.split(exec_line):
        if a in ("%f", "%F", "%u", "%U", "%i", "%c", "%k", "%d", "%D", "%n", "%N", "%v", "%m"):
            continue
        args.append(a.replace("%%", "%"))
    return args


def caps_lock_on() -> bool:
    """Caps Lock is one state for the whole seat; any keyboard's LED shows it."""
    for f in glob.glob("/sys/class/leds/*::capslock/brightness"):
        try:
            with open(f) as fh:
                if fh.read().strip() not in ("", "0"):
                    return True
        except OSError:
            pass
    return False


def spawn(args: list[str], cwd: str | None = None, **kw) -> subprocess.Popen:
    """Start a program in its own systemd scope (like Plasma does), so it keeps running
    when Tessera's service stops or restarts. Falls back to a plain child."""
    if shutil.which("systemd-run") and os.environ.get("TESSERA_NO_SCOPE") != "1":
        args = ["systemd-run", "--user", "--scope", "--quiet", "--collect", "--slice=app.slice", "--"] + list(args)
    kw.setdefault("stdout", subprocess.DEVNULL)
    kw.setdefault("stderr", subprocess.DEVNULL)
    return subprocess.Popen(args, start_new_session=True, cwd=cwd or os.path.expanduser("~"),
                            stdin=subprocess.DEVNULL, **kw)


def window_names(info: dict | None) -> list[str]:
    """Names an app's windows go by in KWin: its desktop file id, StartupWMClass and
    program name (e.g. org.kde.dolphin / dolphin, brave_brave / brave / brave-browser)."""
    if not info:
        return []
    did = info["id"][:-8] if info["id"].endswith(".desktop") else info["id"]
    names = {did, info.get("wmclass", ""), did.rsplit(".", 1)[-1]}
    if "_" in did:                       # snaps: <snap>_<app>
        names.add(did.split("_", 1)[0])
    try:
        args = [a for a in exec_args(info["exec"]) if "=" not in a and a != "env"]
    except ValueError:
        args = []
    if args:
        prog = os.path.basename(args[0])
        if prog == "flatpak" and len(args) > 2:
            prog = next((a for a in args[2:] if not a.startswith("-")), prog)
        names.add(prog)
        if prog in ("brave", "chromium"):    # their windows are classed "<name>-browser"
            names.add(prog + "-browser")
    return sorted(n.lower() for n in names if n)


def handler_app(target: str) -> dict | None:
    """The app xdg-open will use for a link, file or folder."""
    try:
        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target) and not target.startswith("file:"):
            mime = "x-scheme-handler/" + target.split(":", 1)[0].lower()
        else:
            path = target[7:] if target.startswith("file://") else target
            if os.path.isdir(path):
                mime = "inode/directory"
            else:
                mime = subprocess.run(["xdg-mime", "query", "filetype", path], capture_output=True,
                                      text=True, timeout=3).stdout.strip()
        desk = subprocess.run(["xdg-mime", "query", "default", mime], capture_output=True,
                              text=True, timeout=3).stdout.strip() if mime else ""
        return find_app(desk.split(";")[0]) if desk else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def bring_forward(names: list[str], hint: str = "") -> None:
    """Started programs don't get focus on their own on Wayland; ask KWin to give it."""
    if names and os.environ.get("TESSERA_NO_FOCUS") != "1":
        try:
            system.focus_app(names, hint=hint)
        except Exception as e:  # noqa: BLE001  (never let focusing break the action)
            log.debug("focus failed: %s", e)


def open_target(target: str, hint: str = "") -> None:
    spawn(["xdg-open", target])
    bring_forward(window_names(handler_app(target)), hint)


def launch_app(app_id: str) -> None:
    info = find_app(app_id)
    if info is None:
        # treat it as a command line
        spawn(shlex.split(app_id))
        return
    args = exec_args(info["exec"])
    if info["terminal"]:
        args = ["konsole", "-e"] + args
        info = find_app("org.kde.konsole")
    spawn(args)
    bring_forward(window_names(info))


# --------------------------------------------------------------------------
# Runner
# --------------------------------------------------------------------------

class ActionRunner(QObject):
    internal = pyqtSignal(object, object)   # action, context
    failed = pyqtSignal(str)
    finished = pyqtSignal(str)              # message to show (command output)

    def __init__(self):
        super().__init__()
        self.keyboard = VirtualKeyboard()
        self._hidden_warned = 0.0
        self._q: queue.Queue = queue.Queue()
        self._t = threading.Thread(target=self._loop, name="tessera-actions", daemon=True)
        self._t.start()

    def run(self, action: dict, ctx: dict | None = None) -> None:
        if not action or action.get("type", "none") == "none":
            return
        if action["type"] in INTERNAL:
            self.internal.emit(action, ctx or {})
            return
        self._q.put((action, ctx or {}))

    def run_call(self, fn, label: str) -> None:
        """Run fn() on the action thread (in order with key actions)."""
        self._q.put(("call", fn, label))

    def deliver_password(self, where: str, target, store: str, recheck=None) -> None:
        """Runs on the action thread. The password is read here, used, and dropped;
        it never goes into an action, a log line or an error message. `recheck()`
        raises if the prompt it was meant for has gone; it runs right before typing
        and again before Enter."""
        try:
            pw = secret.read(store)
        except Exception:  # noqa: BLE001  (its text could hold secret-derived bytes)
            raise RuntimeError("couldn't read the saved password") from None
        recheck = recheck or (lambda: None)
        try:
            if where in ("lock", "dialog"):
                if any(char_to_key(c) is None for c in pw):
                    raise RuntimeError("the password has characters the virtual keyboard can't type "
                                       "(only US-layout characters work on the lock screen)")
                if where == "lock":
                    # wake the screen / show the password field without typing anything
                    self.keyboard.press_key("leftshift", True)
                    self.keyboard.press_key("leftshift", False)
                    time.sleep(0.7)
                recheck()
                caps = caps_lock_on()   # with Caps Lock on every letter would come out flipped
                if caps:
                    self._tap("capslock")
                try:
                    self.keyboard.type_text(pw)
                    time.sleep(0.05)
                    recheck()
                    self.keyboard.shortcut("Enter")
                finally:
                    if caps:
                        self._tap("capslock")   # leave it as the user had it
            elif where == "konsole":
                recheck()
                password.send_to_konsole(target, pw)
            elif where == "vscode":
                recheck()
                vscode.BRIDGE.terminal_send(int(target), pw)
            else:
                raise RuntimeError(f"unknown target {where}")
        finally:
            pw = None  # noqa: F841
        log.info("password typed (%s)", where)

    def _press_in_window(self, title: str, keys: str) -> bool:
        """Press `keys` in the window whose title contains `title`, then return focus to
        the window you were in. False if there is no such window. The keys are only sent
        once that window is confirmed to be in front."""
        want = title.lower()
        if want in system.ACTIVE["caption"].lower():
            self.keyboard.shortcut(keys)          # already there
            return True
        back = system.ACTIVE["ref"]
        system.hold_view(3)                       # keep the keypad's layout while we visit
        try:
            if not system.raise_window_titled(title):
                return False
            deadline = time.monotonic() + 1.5
            while want not in system.ACTIVE["caption"].lower():
                if time.monotonic() > deadline:
                    log.info("the %s window didn't come to the front; nothing pressed", title)
                    return True               # leave you there rather than guess
                time.sleep(0.03)
            time.sleep(0.15)                      # let the page take keyboard focus
            self.keyboard.shortcut(keys)
            time.sleep(0.15)
            if back:
                system.activate_window_ref(back)
                time.sleep(0.3)
            return True
        finally:
            system.hold_view(0.4)                 # then follow windows again

    def _go_to_window(self, title: str, keys: str) -> bool:
        """Bring the window whose title contains `title` to the front and leave you there.
        Already in it: press `keys` instead (e.g. play). False if there is no such window."""
        if title.lower() in system.ACTIVE["caption"].lower():
            self.keyboard.shortcut(keys)
            return True
        return system.raise_window_titled(title)

    def _tap(self, key: str) -> None:
        self.keyboard.press_key(key, True)
        self.keyboard.press_key(key, False)
        time.sleep(0.05)

    def _loop(self) -> None:
        while True:
            item = self._q.get()
            if item is None:
                return
            if item[0] == "call":
                _, fn, label = item
                try:
                    fn()
                except Exception as e:  # noqa: BLE001  (messages never contain the secret)
                    log.warning("%s failed: %s", label, type(e).__name__)
                    self.failed.emit(f"{label}: {e}")
                continue
            action, ctx = item
            try:
                self._execute(action, ctx)
            except Exception as e:  # report and keep going
                log.warning("action %s failed: %s", action.get("type"), e)
                self.failed.emit(f"{describe(action)}: {e}")

    def _execute(self, a: dict, ctx: dict) -> None:
        t = a.get("type")
        if t in INTERNAL:
            # handled on the main thread; wait for it so the steps after it run in order
            done = threading.Event()
            self.internal.emit(a, {**ctx, "_done": done.set})
            done.wait(2)
        elif t == "multi":
            for step in a.get("steps", []):
                self._execute(step, ctx)
        elif t == "delay":
            time.sleep(max(0, min(60000, int(a.get("ms", 200)))) / 1000)
        elif t == "shortcut":
            self.keyboard.shortcut(a.get("keys", ""))
        elif t == "text":
            self._type_text(a)
        elif t == "command":
            self._command(a)
        elif t == "app":
            launch_app(a.get("app", ""))
        elif t == "open":
            target = os.path.expanduser(a.get("target", "").strip())
            if target:
                open_target(target)
        elif t == "media" and a.get("op") == "play_or_open":
            # The key shows the song when the system's media controls are on music: then it
            # plays / pauses that. Otherwise (nothing, or a YouTube video in another tab) it
            # shows "YT Music" and takes you there: the open window if there is one, else a
            # new tab, brought to the front either way.
            np = system.now_playing()
            if np and system.is_music(np) and np.get("status") in ("Playing", "Paused"):
                if np.get("player"):
                    system.player_call(np["player"], "PlayPause")   # that exact player, not "whichever"
                else:
                    system.run_media("play_pause")
            else:
                # The browser's media controls follow whichever tab played last (often a
                # paused video). If music is audibly playing, it's in the site's window:
                # press its own play / pause key there, then go back to where you were.
                # Nothing playing: take you to the site's window and stay (pressing again
                # there plays). No such window: open the site.
                url = (a.get("url") or "https://music.youtube.com").strip()
                title = a.get("window_title") or ("YouTube Music" if "music.youtube." in url else "")
                keys = a.get("toggle_keys") or "Space"
                audible = bool(title) and system.browser_audio_playing()
                if title and audible and self._press_in_window(title, keys):
                    return
                if title and not audible and self._go_to_window(title, keys):
                    return
                if audible and time.monotonic() - self._hidden_warned > 10:
                    # probably playing in a background tab: a new tab would be a second player
                    self._hidden_warned = time.monotonic()
                    system.notify(f"{title} is in a background tab",
                                  "The keypad can only reach it when it's the tab showing in a window: "
                                  "drag that tab out into its own window. Press the key again to open "
                                  "a new one anyway.", "tessera", 9000)
                    return
                self._hidden_warned = 0.0
                open_target(url, hint=title)
        elif t == "media":
            system.run_media(a.get("op", "play_pause"))
        elif t == "system":
            system.run_system(a.get("op", "lock"))
        elif t == "kde":
            system.invoke_global(a.get("component", ""), a.get("shortcut", ""))
        elif t == "vscode":
            self._vscode(a)
        else:
            raise ValueError(f"unknown action type {t}")

    def _vscode(self, a: dict) -> None:
        cmd = (a.get("command") or "").strip()
        if not cmd:
            return
        args = a.get("args")
        if isinstance(args, str):
            args = json.loads(args) if args.strip() else None
        try:
            vscode.BRIDGE.run(cmd, args)
        except vscode.VSCodeError:
            if a.get("keys"):   # helper missing: fall back to the command's keyboard shortcut
                self.keyboard.shortcut(a["keys"])
            else:
                raise

    def _type_text(self, a: dict) -> None:
        text = a.get("text", "")
        method = a.get("method", "type")
        ascii_ok = all(c == "\n" or c == "\t" or 32 <= ord(c) < 127 for c in text)
        if method == "type" and ascii_ok:
            self.keyboard.type_text(text)
            return
        # paste: put the text on the clipboard, then press the paste shortcut
        trailing_enter = text.endswith("\n")
        body = text[:-1] if trailing_enter else text
        if not system.set_clipboard(body):
            raise RuntimeError("could not set the clipboard")
        time.sleep(0.12)
        self.keyboard.shortcut(a.get("paste_keys") or "Ctrl+V")
        if trailing_enter:
            time.sleep(0.08)
            self.keyboard.shortcut("Enter")

    def _command(self, a: dict) -> None:
        cmd = a.get("command", "").strip()
        if not cmd:
            return
        cwd = os.path.expanduser(a.get("cwd") or "~")
        if not os.path.isdir(cwd):
            cwd = os.path.expanduser("~")
        if a.get("terminal"):
            term = shutil.which("konsole")
            if term:
                args = [term, "--workdir", cwd] + (["--hold"] if a.get("keep_open", True) else []) + ["-e", "bash", "-lc", cmd]
            else:
                args = ["x-terminal-emulator", "-e", "bash", "-lc", cmd]
            spawn(args, cwd=cwd)
            return
        if a.get("show_output"):
            # output to a file, and wait for bash itself: a background child keeping a pipe
            # open must not block every other key for two minutes
            with tempfile.TemporaryFile() as f:
                p = spawn(["bash", "-lc", cmd], cwd=cwd, stdout=f, stderr=subprocess.STDOUT)
                try:
                    code = p.wait(timeout=60)
                    f.seek(0)
                    out = f.read(4000).decode(errors="replace").replace("\0", "").strip() or f"exit code {code}"
                except subprocess.TimeoutExpired:
                    out = "Still running after a minute; it carries on in the background."
            self.finished.emit(out[:400])
            return
        spawn(["bash", "-lc", cmd], cwd=cwd)

    def stop(self) -> None:
        self._q.put(None)
        self.keyboard.close()
