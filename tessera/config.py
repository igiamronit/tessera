"""Configuration model: profiles -> pages -> 9 keys, plus combos and page buttons.

Everything is plain JSON-compatible dicts so the GUI can edit freely and the
file stays readable. `normalize_*` fills in defaults for anything missing,
so old or hand-edited files keep working.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import tempfile
import time
import uuid

log = logging.getLogger(__name__)

CONFIG_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "tessera")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")
BACKUP_DIR = os.path.join(CONFIG_DIR, "backups")
VERSION = 7   # 2: Home / Claude / VS Code / Meeting / Music; 3: + ChatGPT; 4: + Terminal, Password prompt;
#               5: redesigned starter layouts, page buttons = Home / back to the app;
#               6: Music keys use YouTube Music's own shortcuts; 7: Music: Mute instead of Like
# starter layouts redesigned again after v5 (replaced when migrating from an earlier version)
REDESIGNED_IN = {6: {"music"}, 7: {"music"}}
KEYS_PER_PAGE = 9

DEFAULT_SETTINGS = {
    "brightness": 80,
    "idle_dim_minutes": 10,
    "idle_brightness": 15,
    "follow_active_window": True,
    "hold_ms": 450,
    "double_ms": 280,
    "repeat_ms": 120,
    "press_flash": True,
    "notify_connect": True,
    "notify_errors": True,
    "clear_on_exit": True,
    # Password key: where the password is kept ("wallet" / "file" / "" = not set);
    # the password itself is never in this file.
    "password_store": "",
    # Keypad lock screen
    "lock_view": "wallpaper",  # wallpaper | black
    "lock_wallpaper": "",      # picture file; "" = the built-in one
    "lock_animation": "classic",  # classic | horizon | study
    "lock_brightness": 40,
    "unlock_mode": "sequence",  # sequence | key (types the saved password) | off
    "unlock_sequence": {},     # {"salt", "hash", "len"}: a PBKDF2 hash, never the sequence itself
    "unlock_slot": 4,          # Unlock key position in "key" mode (0-8; 4 = centre)
}

ACTION_TYPES = [
    "none", "shortcut", "text", "command", "app", "open", "media", "system", "kde", "vscode", "password",
    "page", "folder", "profile", "brightness", "timer", "multi", "delay",
]

LIVE_TYPES = ["none", "clock", "date", "cpu", "ram", "battery", "mic", "volume",
              "nowplaying", "command", "timer"]

LABEL_POSITIONS = ["bottom", "top", "center", "hidden"]


def new_id(prefix: str = "") -> str:
    return prefix + uuid.uuid4().hex[:8]


def action(type_: str = "none", **kw) -> dict:
    a = {"type": type_}
    a.update(kw)
    return a


def normalize_action(a) -> dict:
    if not isinstance(a, dict) or a.get("type") not in ACTION_TYPES:
        return {"type": "none"}
    a = dict(a)
    if a["type"] == "multi":
        a["steps"] = [normalize_action(s) for s in a.get("steps", [])]
    return a


def blank_key() -> dict:
    return {
        "label": "", "icon": "", "image": "", "bg": "#1c1d21", "fg": "#ffffff",
        "label_pos": "bottom", "font_size": 15, "id": "",
        "press": {"type": "none"}, "hold": {"type": "none"}, "double": {"type": "none"},
        "repeat": False,
        "toggle": False, "on": {"label": "", "icon": "", "bg": "#1f7a4d"}, "press_off": {"type": "none"},
        "live": {"type": "none"},
        "folder": None,
    }


def normalize_key(k) -> dict:
    base = blank_key()
    if not isinstance(k, dict):
        return base
    for key, val in k.items():
        if key in base:
            base[key] = val
    for slot in ("press", "hold", "double", "press_off"):
        base[slot] = normalize_action(base[slot])
    if not isinstance(base["on"], dict):
        base["on"] = blank_key()["on"]
    if not isinstance(base["live"], dict) or base["live"].get("type") not in LIVE_TYPES:
        base["live"] = {"type": "none"}
    if base["label_pos"] not in LABEL_POSITIONS:
        base["label_pos"] = "bottom"
    if base["folder"] is not None:
        base["folder"] = normalize_page(base["folder"], folder=True)
    return base


def blank_page(name: str = "Page", folder: bool = False) -> dict:
    keys = [blank_key() for _ in range(KEYS_PER_PAGE)]
    if folder:
        keys[0] = make_key("Back", "go-previous", "#3a3f47", action("page", op="back"))
    return {"name": name, "keys": keys}


def normalize_page(p, folder: bool = False) -> dict:
    if not isinstance(p, dict):
        return blank_page(folder=folder)
    keys = [normalize_key(k) for k in (p.get("keys") or [])][:KEYS_PER_PAGE]
    while len(keys) < KEYS_PER_PAGE:
        keys.append(blank_key())
    return {"name": str(p.get("name") or "Page"), "keys": keys}


def default_buttons() -> dict:
    """◀ always leads to the main layout (Home), ▶ always back to the app's own keys.
    Pressing either twice does no harm."""
    return {
        "left": {"press": action("page", op="main"), "hold": {"type": "none"}, "double": {"type": "none"}},
        "right": {"press": action("page", op="app"), "hold": {"type": "none"}, "double": {"type": "none"}},
    }


def _safe(fn, value, fallback, what: str):
    """Normalise one item; a broken item is replaced, never the whole config."""
    try:
        return fn(value)
    except Exception as e:  # noqa: BLE001
        log.warning("dropped a broken %s in the config: %s", what, e)
        return fallback() if callable(fallback) else fallback


def normalize_profile(p) -> dict:
    p = dict(p) if isinstance(p, dict) else {}
    m = p.get("match") if isinstance(p.get("match"), dict) else {}
    wins = m.get("windows") if isinstance(m.get("windows"), list) else []
    pages = p.get("pages") if isinstance(p.get("pages"), list) else []
    out = {
        "id": str(p.get("id") or new_id("p")),
        "name": str(p.get("name") or "Profile"),
        "icon": str(p.get("icon") or ""),
        "accent": str(p.get("accent") or ""),
        "match": {"windows": [str(w) for w in wins if str(w).strip()],
                  "title": str(m.get("title", "") or ""),
                  "claude_chat": bool(m.get("claude_chat", False))},
        "pages": [_safe(normalize_page, pg, lambda: blank_page("Page"), "page") for pg in pages]
                 or [blank_page("Page 1")],
        "combos": [],
        "buttons": default_buttons(),
        "append_default_pages": bool(p.get("append_default_pages", True)),
        "enabled": bool(p.get("enabled", True)),
    }

    def combo(c):
        keys = sorted({int(k) for k in c.get("keys", []) if 0 <= int(k) < KEYS_PER_PAGE})
        if len(keys) < 2:
            return None
        return {"keys": keys, "name": str(c.get("name", "")), "action": normalize_action(c.get("action"))}
    for c in p.get("combos") or []:
        c2 = _safe(combo, c, None, "key combo")
        if c2:
            out["combos"].append(c2)
    b = p.get("buttons") if isinstance(p.get("buttons"), dict) else {}
    for side in ("left", "right"):
        for slot in ("press", "hold", "double"):
            if isinstance(b.get(side), dict) and slot in b[side]:
                out["buttons"][side][slot] = _safe(normalize_action, b[side][slot], lambda: {"type": "none"},
                                                   "page button action")
    return out


def normalize_config(c) -> dict:
    c = c if isinstance(c, dict) else {}
    settings = dict(DEFAULT_SETTINGS)
    raw_settings = c.get("settings") if isinstance(c.get("settings"), dict) else {}
    for k, v in raw_settings.items():
        # keep a setting only if it has the same kind of value as its default
        if k in DEFAULT_SETTINGS and (isinstance(v, type(DEFAULT_SETTINGS[k]))
                                      or (isinstance(DEFAULT_SETTINGS[k], (int, float)) and
                                          isinstance(v, (int, float)) and not isinstance(v, bool))):
            settings[k] = v
    profiles = [_safe(normalize_profile, p, None, "layout") for p in (c.get("profiles") or [])]
    profiles = [p for p in profiles if p]
    if not profiles:
        profiles = starter_profiles()
    ids = set()
    for p in profiles:
        while p["id"] in ids:
            p["id"] = new_id("p")
        ids.add(p["id"])
    default = c.get("default_profile")
    if default not in ids:
        default = profiles[0]["id"]
    return {"version": VERSION, "settings": settings, "default_profile": default, "profiles": profiles}


STARTER_IDS = ("home", "claude", "vscode", "chatgpt", "terminal", "password-prompt", "meeting", "music")


def _keep_old(raw: dict) -> str:
    os.makedirs(BACKUP_DIR, exist_ok=True)
    stem = os.path.join(BACKUP_DIR, f"before-v{VERSION}-{time.strftime('%Y%m%d-%H%M%S')}")
    keep, n = stem + ".json", 1
    while os.path.exists(keep):   # never overwrite an earlier backup
        n += 1
        keep = f"{stem}-{n}.json"
    with open(keep, "w") as f:
        json.dump(raw, f, indent=1)
    return keep


def migrate(raw: dict) -> dict:
    """Bring an older config up to VERSION. The old file is always kept in backups/ first."""
    if not isinstance(raw, dict):
        return raw
    try:
        version = int(float(raw.get("version", 1)))
    except (TypeError, ValueError):
        version = 1
    if version >= VERSION:
        return raw
    keep = _keep_old(raw)
    if version < 2:
        log.info("config v%s -> v%s: new starter layouts (old one saved as %s)", version, VERSION, keep)
        return {"settings": raw.get("settings") or {}, "profiles": starter_profiles(), "default_profile": "home"}
    # v2-v4: the starter layouts are replaced by the redesigned ones (same ids, same place in
    # the list); layouts the user made are kept as they are. From v5 on, only the starter
    # layouts redesigned since then are replaced.
    new = {p["id"]: p for p in starter_profiles()}
    if version >= 5:
        replace = set().union(*(REDESIGNED_IN.get(v, set()) for v in range(version + 1, VERSION + 1)))
        out = dict(raw)
        out["profiles"] = [new[p["id"]] if isinstance(p, dict) and p.get("id") in replace else p
                           for p in raw.get("profiles") or []]
        out["version"] = VERSION
        log.info("config v%s -> v%s: updated %s (old one saved as %s)", version, VERSION,
                 ", ".join(sorted(replace)) or "nothing", keep)
        return out
    profiles = []
    seen = set()
    for p in raw.get("profiles") or []:
        pid = p.get("id") if isinstance(p, dict) else None
        if pid in new:
            profiles.append(new[pid])
            seen.add(pid)
        else:
            profiles.append(p)
            if isinstance(p, dict):   # their own layouts get the new page buttons too
                p.pop("buttons", None)
    # starter layouts that were added in this or an earlier version, unless the user deleted them
    added_in = {"chatgpt": 3, "terminal": 4, "password-prompt": 4}
    for pid, v in added_in.items():
        if pid not in seen and version < v:
            # in starter order: just before the first starter layout that comes after it
            later = set(STARTER_IDS[STARTER_IDS.index(pid) + 1:])
            at = next((i for i, q in enumerate(profiles) if isinstance(q, dict) and q.get("id") in later),
                      len(profiles))
            profiles.insert(at, new[pid])
    out = dict(raw)
    out["profiles"] = profiles
    out["version"] = VERSION
    log.info("config v%s -> v%s: redesigned layouts (old one saved as %s)", version, VERSION, keep)
    return out


def load() -> dict:
    try:
        with open(CONFIG_PATH) as f:
            raw = json.load(f)
        migrated = migrate(raw)
        cfg = normalize_config(migrated)
        if migrated is not raw:
            save(cfg)
        return cfg
    except FileNotFoundError:
        cfg = normalize_config({})
        save(cfg)
        return cfg
    except (OSError, ValueError) as e:
        log.error("config unreadable (%s); starting from defaults, old file kept", e)
        try:
            os.makedirs(BACKUP_DIR, exist_ok=True)
            os.replace(CONFIG_PATH, os.path.join(BACKUP_DIR, f"broken-{int(time.time())}.json"))
        except OSError:
            pass
        cfg = normalize_config({})
        save(cfg)
        return cfg


def save(cfg: dict, path: str = CONFIG_PATH) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".config-", suffix=".json")
    with os.fdopen(fd, "w") as f:
        json.dump(cfg, f, indent=1)
    os.replace(tmp, path)


def backup(cfg: dict) -> str:
    os.makedirs(BACKUP_DIR, exist_ok=True)
    path = os.path.join(BACKUP_DIR, time.strftime("config-%Y%m%d-%H%M%S.json"))
    save(cfg, path)
    files = sorted(f for f in os.listdir(BACKUP_DIR) if f.startswith("config-"))
    for old in files[:-20]:
        try:
            os.remove(os.path.join(BACKUP_DIR, old))
        except OSError:
            pass
    return path


def clone(obj):
    return copy.deepcopy(obj)


# --------------------------------------------------------------------------
# Starter content
# --------------------------------------------------------------------------

def make_key(label, icon, bg, press=None, **kw) -> dict:
    k = blank_key()
    k.update({"label": label, "icon": icon, "bg": bg})
    if press:
        k["press"] = press
    k.update(kw)
    return normalize_key(k)


def _sc(keys):
    return action("shortcut", keys=keys)


VSCODE_WINDOWS = ["code", "code_code", "code-oss", "vscodium", "codium"]
BROWSER_WINDOWS = ["brave", "brave-browser", "firefox", "firefox_firefox", "google-chrome", "chromium",
                   "chromium-browser", "microsoft-edge", "vivaldi"]
YT_MUSIC = "https://music.youtube.com"


def _vs(command, keys="", args=None):
    """A VS Code command, run through Tessera's VS Code helper (`keys` if it isn't running)."""
    a = action("vscode", command=command, keys=keys)
    if args is not None:
        a["args"] = args
    return a


def _claude_type(text, enter_delay=0):
    """Focus the Claude Code input in VS Code, then type `text` and send it."""
    steps = [_vs("claude-vscode.focus", "Ctrl+Escape"), action("delay", ms=350)]
    if enter_delay:
        steps += [action("text", text=text, method="type"), action("delay", ms=enter_delay), _sc("Enter")]
    else:
        steps += [action("text", text=text + "\n", method="type")]
    return action("multi", steps=steps)


def starter_profiles() -> list[dict]:
    """The layouts. Same function, same place: Terminal is always key 6, the password
    key is always the centre (where the lock screen's Unlock key is), the bottom row is
    volume / music / volume wherever there's room, and risky keys need a hold."""
    g = GREY
    home = {
        "id": "home", "name": "Home", "icon": "go-home", "match": {"windows": [], "title": ""},
        "pages": [
            {"name": "Home", "keys": [
                make_key("", "", DISPLAY, action("page", op="app"),
                         live={"type": "clock", "format": "%H:%M", "sub": "%a %d"}),
                make_key("Mic", "mic-on", LIVE_GREEN, action("media", op="mic_mute"), live={"type": "mic"}),
                make_key("Lock", "system-lock-screen", g, action("system", op="lock")),
                make_key("Files", "folder-symbolic", g, action("app", app="org.kde.dolphin.desktop")),
                make_key("Screenshot", "camera-photo-symbolic", g, action("system", op="screenshot_region")),
                make_key("Terminal", "utilities-terminal-symbolic", g, action("app", app="org.kde.konsole.desktop")),
                make_key("Vol −", "audio-volume-low", g, action("media", op="volume_down"), repeat=True),
                make_key("YT Music", "library-music-symbolic", MUSIC_RED,
                         action("media", op="play_or_open", url=YT_MUSIC),
                         live={"type": "nowplaying", "idle_label": "YT Music", "music_only": True}),
                make_key("Vol +", "audio-volume-high", g, action("media", op="volume_up"), repeat=True),
            ]},
        ],
        "append_default_pages": False,
    }
    claude = {
        "id": "claude", "name": "Claude", "icon": "char:✳",
        "match": {"windows": [], "title": "", "claude_chat": True},
        "pages": [{"name": "Claude", "keys": [
            make_key("New chat", "char:✳", CLAUDE_ORANGE, _vs("claude-vscode.editor.open", "Ctrl+Shift+Escape")),
            make_key("Explain", "char:💡", PROMPT_BROWN,
                     _claude_type("Explain the selected code (or the file I'm in if nothing is selected): "
                                  "what it does and how it works.")),
            make_key("Run tests", "char:🧪", PROMPT_BROWN,
                     _claude_type("Run the project's tests and summarize the results. If anything fails, "
                                  "explain why.")),
            make_key("Debug", "char:🐞", PROMPT_BROWN,
                     _claude_type("Debug this: find the root cause of the problem in the selected code "
                                  "(or the latest error) and fix it.")),
            make_key("Model", "char:Aa", g, _claude_type("/model", enter_delay=400)),
            make_key("Terminal", "utilities-terminal-symbolic", g,
                     _vs("workbench.action.terminal.toggleTerminal", "Ctrl+`"), hold=dict(PASSWORD)),
            make_key("Effort", "speedometer", g, _claude_type("/effort", enter_delay=400)),
            make_key("Agents", "view-process-tree", g, _claude_type("/tasks", enter_delay=400)),
            # press to start dictating, press again to stop (Claude also stops by itself after silence)
            make_key("Voice", "mic-on", g, _vs("claude-vscode.toggleDictation")),
        ]}],
        "accent": CLAUDE_ORANGE,
    }
    code = {
        "id": "vscode", "name": "VS Code", "icon": "app:code_code,code,code-oss,codium,com.visualstudio.code", "match": {"windows": VSCODE_WINDOWS, "title": ""},
        "pages": [{"name": "VS Code", "keys": [
            # key 1, so a double press lands on Claude's harmless "New chat", not on a prompt
            make_key("Claude", "char:✳", CLAUDE_ORANGE, _vs("claude-vscode.editor.openLast", "Ctrl+Escape")),
            make_key("Open folder", "folder-open", g, _vs("workbench.action.files.openFolder", "Ctrl+K, Ctrl+O")),
            make_key("Open file", "document-open", g, _vs("workbench.action.files.openFile", "Ctrl+O")),
            make_key("Extensions", "extension-symbolic", g, _vs("workbench.view.extensions", "Ctrl+Shift+X")),
            make_key("Git", "vcs-branch", g, _vs("workbench.view.scm", "Ctrl+Shift+G")),
            make_key("Terminal", "utilities-terminal-symbolic", g,
                     _vs("workbench.action.terminal.toggleTerminal", "Ctrl+`"), hold=dict(PASSWORD)),
            make_key("Settings", "configure", g, _vs("workbench.action.openSettings", "Ctrl+,")),
            make_key("Desktop", "desktop-symbolic", g, action("system", op="show_desktop")),
            make_key("Clipboard", "edit-paste", g, action("system", op="clipboard")),
        ]}],
        "accent": "#1478c8",
    }
    meeting = {
        "id": "meeting", "name": "Meeting", "icon": "camera-web",
        "match": {"windows": BROWSER_WINDOWS, "title": r"Google Meet|^Meet\s*[-–:]"},
        "pages": [{"name": "Meet", "keys": [
            make_key("Camera", "camera-web-symbolic", g, _sc("Ctrl+E")),
            make_key("Mic", "mic-on", g, _sc("Ctrl+D")),
            make_key("Leave", "call-stop", DANGER, action("none"), hold=_sc("Ctrl+W")),
            make_key("Chat", "comment-symbolic", g, _sc("Ctrl+Alt+C")),
            make_key("Hand", "hand", g, _sc("Ctrl+Alt+H")),
            make_key("People", "system-users", g, _sc("Ctrl+Alt+P")),
            make_key("Vol −", "audio-volume-low", g, action("media", op="volume_down"), repeat=True),
            make_key("Captions", "view-list-details", g, _sc("C")),
            make_key("Vol +", "audio-volume-high", g, action("media", op="volume_up"), repeat=True),
        ]}],
        "accent": "#00897b",
    }
    music = {
        "id": "music", "name": "Music", "icon": "library-music",
        "match": {"windows": BROWSER_WINDOWS, "title": "YouTube Music"},
        # YouTube Music's own keyboard shortcuts, sent to the tab in front of you. (The
        # browser's media controls follow whichever tab last played something, which may
        # be a paused YouTube video in another tab.)
        "pages": [{"name": "Music", "keys": [
            make_key("Previous", "media-skip-backward", g, action("shortcut", keys="Shift+P")),
            make_key("Mute", "audio-volume-high", g, action("media", op="mute"),
                     live={"type": "volume", "mute_key": True}),
            make_key("Next", "media-skip-forward", g, action("shortcut", keys="Shift+N")),
            make_key("−10 s", "media-seek-backward", g, action("shortcut", keys="H"), repeat=True),
            make_key("Volume", "audio-volume-medium", DISPLAY, live={"type": "volume", "level_only": True}),
            make_key("+10 s", "media-seek-forward", g, action("shortcut", keys="L"), repeat=True),
            make_key("Vol −", "audio-volume-low", g, action("media", op="volume_down"), repeat=True),
            make_key("Play / Pause", "media-playback-start", MUSIC_RED, action("shortcut", keys="Space"),
                     live={"type": "nowplaying", "music_only": True, "icon_only": True,
                           "idle_label": "Play / Pause"}),
            make_key("Vol +", "audio-volume-high", g, action("media", op="volume_up"), repeat=True),
        ]}],
        "accent": MUSIC_RED,
    }
    # Claude first: when the Claude chat is active it must win over the plain VS Code layout.
    return [normalize_profile(p) for p in (home, claude, code, chatgpt_profile(), terminal_profile(),
                                           password_prompt_profile(), meeting, music)]


PASSWORD = {"type": "password"}

GREY = "#2e3238"
DISPLAY = "#1d2026"
LIVE_GREEN = "#1f7a4d"
CLAUDE_ORANGE = "#a84a26"
PROMPT_BROWN = "#4a3329"
DANGER = "#5a2222"
PASSWORD_GREEN = "#1f5f3f"
MUSIC_RED = "#7a1f1a"


def terminal_profile() -> dict:
    """Konsole. Shortcuts are Konsole's defaults."""
    g = GREY
    return normalize_profile({
        "id": "terminal", "name": "Terminal", "icon": "utilities-terminal",
        "match": {"windows": ["konsole", "org.kde.konsole", "yakuake"], "title": ""},
        "pages": [{"name": "Terminal", "keys": [
            make_key("Copy", "edit-copy", g, _sc("Ctrl+Shift+C")),
            make_key("Paste", "edit-paste", g, _sc("Ctrl+Shift+V")),
            make_key("Stop", "process-stop", DANGER, _sc("Ctrl+C")),
            make_key("Prev tab", "go-previous", g, _sc("Shift+Left")),
            make_key("Password", "char:•••", PASSWORD_GREEN, dict(PASSWORD)),
            make_key("Next tab", "go-next", g, _sc("Shift+Right")),
            make_key("Find", "edit-find", g, _sc("Ctrl+Shift+F")),
            make_key("New tab", "tab-new", g, _sc("Ctrl+Shift+T")),
            make_key("Clear", "edit-clear-history", g, _sc("Ctrl+Shift+K")),
        ]}],
        "accent": "#5d6b7a",
    })


def password_prompt_profile() -> dict:
    """KDE's "Authentication required" dialog: just the password key and Cancel."""
    keys = [blank_key() for _ in range(9)]
    keys[4] = make_key("Password", "char:•••", PASSWORD_GREEN, dict(PASSWORD))
    keys[7] = make_key("Cancel", "dialog-cancel", GREY, _sc("Esc"))
    for k in keys:
        if not k.get("label"):
            k["bg"] = "#000000"
    p = normalize_profile({
        "id": "password-prompt", "name": "Password prompt", "icon": "dialog-password",
        "match": {"windows": ["polkit-kde-authentication-agent-1", "org.kde.polkit-kde-authentication-agent-1"],
                  "title": ""},
        "pages": [{"name": "Password", "keys": keys}],
    })
    p["append_default_pages"] = False
    return p


def chatgpt_profile() -> dict:
    """OpenAI's ChatGPT desktop app. Every shortcut is one of the app's own Linux defaults."""
    g = GREY
    return normalize_profile({
        "id": "chatgpt", "name": "ChatGPT", "icon": "chatgpt",
        "match": {"windows": ["chatgpt"], "title": ""},
        "pages": [{"name": "ChatGPT", "keys": [
            make_key("New chat", "chatgpt", "#0d7f63", _sc("Ctrl+N")),
            make_key("Temporary", "view-private", g, _sc("Ctrl+Shift+N")),
            make_key("Archive", "archive-insert", DANGER, action("none"), hold=_sc("Ctrl+Shift+A")),
            make_key("Copy code", "edit-copy", g, _sc("Ctrl+Shift+;")),
            make_key("Find", "edit-find", g, _sc("Ctrl+F")),
            make_key("Sidebar", "sidebar-collapse", g, _sc("Ctrl+Shift+S")),
            make_key("Vol −", "audio-volume-low", g, action("media", op="volume_down"), repeat=True),
            make_key("YT Music", "library-music-symbolic", MUSIC_RED, action("media", op="play_or_open", url=YT_MUSIC),
                     live={"type": "nowplaying", "idle_label": "YT Music", "music_only": True}),
            make_key("Vol +", "audio-volume-high", g, action("media", op="volume_up"), repeat=True),
        ]}],
        "accent": "#0d7f63",
    })
