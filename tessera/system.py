"""Desktop integration over D-Bus: Tessera's own service, KWin active-window
tracking, KDE global actions, MPRIS media players, screen lock and notifications."""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import threading

import dbus
import dbus.mainloop
import dbus.service

log = logging.getLogger(__name__)

SERVICE = "org.tessera.Tessera"
PATH = "/Tessera"
IFACE = "org.tessera.Tessera"
KWIN_PLUGIN = "tessera-window-tracker"

_bus = None


_thread_bus = threading.local()


def session_bus():
    """The shared, main-loop connection on the main thread. Other threads (the
    action worker) get their own private connection without a main loop: the
    shared one is tied to Qt's event loop and breaks when used off-thread."""
    global _bus
    if threading.current_thread() is threading.main_thread():
        if _bus is None:
            _bus = dbus.SessionBus()
        return _bus
    bus = getattr(_thread_bus, "bus", None)
    if bus is None:
        bus = dbus.SessionBus(private=True, mainloop=dbus.mainloop.NULL_MAIN_LOOP)
        _thread_bus.bus = bus
    return bus


def _iface(service, path, iface):
    return dbus.Interface(session_bus().get_object(service, path, introspect=False), iface)


# --------------------------------------------------------------------------
# KDE global actions (kglobalaccel)
# --------------------------------------------------------------------------

SYSTEM_ACTIONS = {
    # op: (label, component, shortcut name)
    "lock": ("Lock screen", "ksmserver", "Lock Session"),
    "logout": ("Log out screen", "ksmserver", "Log Out"),
    "sleep": ("Sleep", "org_kde_powerdevil", "Sleep"),
    "screenshot_region": ("Screenshot: region", "org_kde_spectacle_desktop", "RectangularRegionScreenShot"),
    "screenshot_full": ("Screenshot: whole desktop", "org_kde_spectacle_desktop", "FullScreenScreenShot"),
    "screenshot_window": ("Screenshot: active window", "org_kde_spectacle_desktop", "ActiveWindowScreenShot"),
    "screenshot_monitor": ("Screenshot: current monitor", "org_kde_spectacle_desktop", "CurrentMonitorScreenShot"),
    "dnd_toggle": ("Do Not Disturb on/off", "plasmashell", "toggle do not disturb"),
    "overview": ("Overview", "kwin", "Overview"),
    "grid": ("Grid view (all desktops)", "kwin", "Grid View"),
    "present_windows": ("Present windows", "kwin", "Expose"),
    "show_desktop": ("Peek at desktop", "kwin", "Show Desktop"),
    "next_desktop": ("Next virtual desktop", "kwin", "Switch to Next Desktop"),
    "prev_desktop": ("Previous virtual desktop", "kwin", "Switch to Previous Desktop"),
    "night_light": ("Night Light on/off", "kwin", "Toggle Night Color"),
    "clipboard": ("Clipboard history", "plasmashell", "show-on-mouse-pos"),
    "krunner": ("KRunner (search)", "org_kde_krunner_desktop", "_launch"),
    "launcher": ("Application launcher", "plasmashell", "activate application launcher"),
    "display_switch": ("Switch display layout", "org_kde_kscreen_desktop", "ShowOSD"),
    "screen_brightness_up": ("Screen brightness up", "org_kde_powerdevil", "Increase Screen Brightness"),
    "screen_brightness_down": ("Screen brightness down", "org_kde_powerdevil", "Decrease Screen Brightness"),
    "close_window": ("Close window", "kwin", "Window Close"),
    "maximize_window": ("Maximize window", "kwin", "Window Maximize"),
    "minimize_window": ("Minimize window", "kwin", "Window Minimize"),
    "tile_left": ("Tile window left", "kwin", "Window Quick Tile Left"),
    "tile_right": ("Tile window right", "kwin", "Window Quick Tile Right"),
}

MEDIA_ACTIONS = {
    # op: (label, component, shortcut, fallback command)
    "play_pause": ("Play / pause", "mediacontrol", "playpausemedia", None),
    "next": ("Next track", "mediacontrol", "nextmedia", None),
    "previous": ("Previous track", "mediacontrol", "previousmedia", None),
    "stop": ("Stop", "mediacontrol", "stopmedia", None),
    "seek_forward": ("Seek forward 5 s", "mediacontrol", "seekforwardmedia", None),
    "seek_backward": ("Seek back 5 s", "mediacontrol", "seekbackwardmedia", None),
    "volume_up": ("Volume up", "kmix", "increase_volume", ["wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", "5%+"]),
    "volume_down": ("Volume down", "kmix", "decrease_volume", ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "5%-"]),
    "volume_up_small": ("Volume up 1%", "kmix", "increase_volume_small", ["wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", "1%+"]),
    "volume_down_small": ("Volume down 1%", "kmix", "decrease_volume_small", ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "1%-"]),
    "mute": ("Mute speakers", "kmix", "mute", ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"]),
    "mic_mute": ("Mute microphone", "kmix", "mic_mute", ["wpctl", "set-mute", "@DEFAULT_AUDIO_SOURCE@", "toggle"]),
    # handled in actions.py: play/pause if a player is loaded, otherwise open `url`
    "play_or_open": ("Play / pause music, or go to the music site", None, None, None),
}


def invoke_global(component: str, shortcut: str) -> None:
    c = _iface("org.kde.kglobalaccel", "/component/" + component, "org.kde.kglobalaccel.Component")
    c.invokeShortcut(shortcut, signature="s")


def list_global_actions() -> list[tuple[str, str, str, str]]:
    """[(component id, component name, shortcut id, shortcut name)] for every KDE global action."""
    out = []
    try:
        ka = _iface("org.kde.kglobalaccel", "/kglobalaccel", "org.kde.KGlobalAccel")
        for path in ka.allComponents():
            comp_id = str(path).rsplit("/", 1)[-1]
            try:
                c = _iface("org.kde.kglobalaccel", str(path), "org.kde.kglobalaccel.Component")
                for info in c.allShortcutInfos(signature=""):
                    out.append((comp_id, str(info[3]), str(info[0]), str(info[1])))
            except dbus.DBusException:
                continue
    except dbus.DBusException as e:
        log.warning("cannot list global actions: %s", e)
    out.sort(key=lambda r: (r[1].lower(), r[3].lower()))
    return out


def run_system(op: str) -> None:
    label, comp, name = SYSTEM_ACTIONS[op]
    try:
        invoke_global(comp, name)
    except dbus.DBusException:
        fallback = {"lock": ["loginctl", "lock-session"], "sleep": ["systemctl", "suspend"],
                    "screenshot_region": ["spectacle", "-r"], "screenshot_full": ["spectacle", "-f"],
                    "krunner": ["krunner"]}.get(op)
        if not fallback:
            raise
        subprocess.Popen(fallback, start_new_session=True)


def run_media(op: str) -> None:
    _, comp, name, fallback = MEDIA_ACTIONS[op]
    if comp is None:
        op = "play_pause"
        _, comp, name, fallback = MEDIA_ACTIONS[op]
    try:
        invoke_global(comp, name)
        return
    except dbus.DBusException as e:
        if fallback and shutil.which(fallback[0]):
            subprocess.Popen(fallback, start_new_session=True)
            return
        if op in ("play_pause", "next", "previous", "stop"):
            mpris_call({"play_pause": "PlayPause", "next": "Next", "previous": "Previous", "stop": "Stop"}[op])
            return
        raise e


# --------------------------------------------------------------------------
# MPRIS (now playing)
# --------------------------------------------------------------------------

def _players() -> list[str]:
    try:
        names = _iface("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus").ListNames(timeout=1)
    except dbus.DBusException:
        return []
    return [str(n) for n in names if str(n).startswith("org.mpris.MediaPlayer2.")]


def _player_props(name: str) -> dict:
    props = _iface(name, "/org/mpris/MediaPlayer2", "org.freedesktop.DBus.Properties")
    return props.GetAll("org.mpris.MediaPlayer2.Player", timeout=0.5)   # a hung player must not freeze us


def now_playing() -> dict | None:
    """{'title','artist','status','progress','art'} of the most relevant player."""
    best = None
    for name in _players():
        if "plasma-browser-integration" in name and best:
            continue
        try:
            p = _player_props(name)
        except dbus.DBusException:
            continue
        status = str(p.get("PlaybackStatus", ""))
        md = p.get("Metadata", {}) or {}
        title = str(md.get("xesam:title", "") or "")
        artist = md.get("xesam:artist", [])
        artist = ", ".join(str(a) for a in artist) if isinstance(artist, (list, dbus.Array)) else str(artist or "")
        length = int(md.get("mpris:length", 0) or 0)
        try:
            pos = int(_iface(name, "/org/mpris/MediaPlayer2", "org.freedesktop.DBus.Properties")
                      .Get("org.mpris.MediaPlayer2.Player", "Position", timeout=0.5))
        except dbus.DBusException:
            pos = 0
        info = {"player": name, "title": title, "artist": artist, "status": status,
                "progress": (100.0 * pos / length) if length > 0 else None,
                "art": str(md.get("mpris:artUrl", "") or ""),
                "album": str(md.get("xesam:album", "") or "")}
        rank = {"Playing": 3, "Paused": 2}.get(status, 1)
        if best is None or rank > best[0]:
            best = (rank, info)
    return best[1] if best else None


def is_music(np: dict | None) -> bool:
    """A song rather than a video: YouTube Music, Spotify and music players fill in
    the album; plain YouTube videos (and most other web video) leave it empty."""
    return bool(np and np.get("title") and np.get("album"))


def player_call(player: str, method: str) -> None:
    _iface(player, "/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2.Player").get_dbus_method(method)(timeout=2)


def mpris_call(method: str) -> None:
    np = now_playing()
    if np:
        _iface(np["player"], "/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2.Player").get_dbus_method(method)()


# --------------------------------------------------------------------------
# Notifications, clipboard, screen lock
# --------------------------------------------------------------------------

def notify(title: str, body: str = "", icon: str = "input-keyboard", timeout_ms: int = 4000) -> None:
    try:
        n = _iface("org.freedesktop.Notifications", "/org/freedesktop/Notifications", "org.freedesktop.Notifications")
        n.Notify("Tessera", dbus.UInt32(0), icon, title, body, dbus.Array([], signature="s"),
                 dbus.Dictionary({}, signature="sv"), dbus.Int32(timeout_ms))
    except dbus.DBusException as e:
        log.debug("notify failed: %s", e)


def set_clipboard(text: str) -> bool:
    try:
        _iface("org.kde.klipper", "/klipper", "org.kde.klipper.klipper").setClipboardContents(text)
        return True
    except dbus.DBusException:
        pass
    if shutil.which("wl-copy"):
        subprocess.run(["wl-copy", "--", text], timeout=3)
        return True
    return False


SCREENSAVER = "org.freedesktop.ScreenSaver"


def screen_locked() -> bool:
    try:
        return bool(_iface(SCREENSAVER, "/ScreenSaver", SCREENSAVER).GetActive(timeout=2))
    except dbus.DBusException:
        return False


def watch_screen_lock(callback) -> None:
    """callback(bool locked) whenever the screen locks or unlocks (once: KWin sends the
    signal on two object paths), and once now with the current state."""
    try:
        # bus_name: dbus-python follows whoever owns the name (the real locker) and drops
        # the same signal sent by anyone else
        session_bus().add_signal_receiver(lambda active: callback(bool(active)), signal_name="ActiveChanged",
                                          dbus_interface=SCREENSAVER, path="/ScreenSaver",
                                          bus_name=SCREENSAVER)
    except dbus.DBusException as e:
        log.warning("cannot watch screen lock: %s", e)
    callback(screen_locked())


# --------------------------------------------------------------------------
# KWin active-window tracker
# --------------------------------------------------------------------------

KWIN_SCRIPT = r"""
// Tessera: report the active window to org.tessera.Tessera.
var current = null;
function report(w) {
    if (!w) {
        callDBus("%(svc)s", "%(path)s", "%(iface)s", "ActiveWindow", "", "", "");
        return;
    }
    callDBus("%(svc)s", "%(path)s", "%(iface)s", "ActiveWindowRef", String(w.internalId || ""));
    callDBus("%(svc)s", "%(path)s", "%(iface)s", "ActiveWindowEx",
             String(w.resourceClass || ""), String(w.caption || ""), String(w.desktopFileName || ""),
             String(w.pid || 0));
}
function onCaption() { report(current); }
function onActivated(w) {
    if (current) { try { current.captionChanged.disconnect(onCaption); } catch (e) {} }
    current = w;
    if (w) { try { w.captionChanged.connect(onCaption); } catch (e) {} }
    report(w);
}
workspace.windowActivated.connect(onActivated);
onActivated(workspace.activeWindow);
""" % {"svc": SERVICE, "path": PATH, "iface": IFACE}


def install_kwin_tracker(state_dir: str) -> bool:
    """(Re)load the KWin script; returns True on success."""
    os.makedirs(state_dir, exist_ok=True)
    path = os.path.join(state_dir, "kwin-window-tracker.js")
    with open(path, "w") as f:
        f.write(KWIN_SCRIPT)
    try:
        if not _load_kwin_script(path, KWIN_PLUGIN):
            log.warning("KWin refused the tracker script")
            return False
        return True
    except dbus.DBusException as e:
        log.warning("cannot load KWin tracker: %s", e)
        return False


_kwin_lock = threading.RLock()


def _load_kwin_script(path: str, plugin: str) -> bool:
    """(Re)load a KWin script by name and start it.

    KWin numbers scripts by list position, so a number can belong to another script by the
    time we use it: never address a script by number. Scripting.start() starts every loaded
    script that isn't running yet, which is exactly the one just loaded."""
    import time as _t
    with _kwin_lock:
        s = _iface("org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting")
        if s.isScriptLoaded(plugin):
            s.unloadScript(plugin)
            for _ in range(100):          # the unload completes on KWin's next loop turn
                if not s.isScriptLoaded(plugin):
                    break
                _t.sleep(0.01)
        if int(s.loadScript(path, plugin, signature="ss")) < 0:
            return False
        s.start()
        return True


# --------------------------------------------------------------------------
# Bringing windows to the front
#
# On Wayland an app started by a background program (no click on its window) is not
# allowed to take focus: it opens behind the window you're in, or a browser just adds a
# tab without showing it. KWin itself may move focus, so Tessera asks KWin: a tiny
# one-shot KWin script gives the app's new window focus, or raises its existing one.
# --------------------------------------------------------------------------

FOCUS_SCRIPT = r"""
(function () {
    var names = %(names)s, hint = %(hint)s, mode = %(mode)s, deadline = Date.now() + %(ms)d;
    function ids(w) {
        return [w.desktopFileName, w.resourceClass, w.resourceName].map(function (x) {
            return String(x || "").toLowerCase();
        });
    }
    function byApp(w) {
        if (!w || !w.normalWindow) return false;
        var mine = ids(w);
        return names.some(function (n) { return mine.indexOf(n) >= 0; });
    }
    function byHint(w) {
        return !!hint && byApp(w) && String(w.caption || "").toLowerCase().indexOf(hint) >= 0;
    }
    function bring(w) {
        if (w.minimized) w.minimized = false;
        workspace.activeWindow = w;
    }
    if (mode === "new") {
        workspace.windowAdded.connect(function (w) {
            if (Date.now() < deadline && byApp(w)) bring(w);
        });
        return;
    }
    var active = workspace.activeWindow;
    if (hint ? byHint(active) : byApp(active)) return;
    var list = workspace.stackingOrder, best = null, any = null;
    for (var i = 0; i < list.length; i++) {      // bottom to top: the last match is the topmost
        if (byHint(list[i])) best = list[i];
        if (byApp(list[i])) any = list[i];
    }
    if (best || any) bring(best || any);
})();
"""

_later_lock = threading.Lock()
_later_jobs: list = []
_later_wake = threading.Event()
_later_thread: threading.Thread | None = None


def _later(delay: float, fn) -> None:
    """Run fn after `delay` seconds on one shared helper thread (one D-Bus connection,
    not one per timer)."""
    global _later_thread
    import heapq
    import time as _t
    with _later_lock:
        heapq.heappush(_later_jobs, (_t.monotonic() + delay, id(fn), fn))
        if _later_thread is None:
            def loop():
                while True:
                    with _later_lock:
                        now = _t.monotonic()
                        due = []
                        while _later_jobs and _later_jobs[0][0] <= now:
                            due.append(heapq.heappop(_later_jobs)[2])
                        wait = (_later_jobs[0][0] - now) if _later_jobs else None
                    for job in due:
                        try:
                            job()
                        except Exception as e:  # noqa: BLE001
                            log.debug("delayed job failed: %s", e)
                    _later_wake.wait(wait if wait is not None else 60)
                    _later_wake.clear()
            _later_thread = threading.Thread(target=loop, name="tessera-later", daemon=True)
            _later_thread.start()
    _later_wake.set()


# One fixed name per kind of helper script: a new one replaces the previous one, so they
# can never pile up in KWin, and quitting removes them all.
HELPER_SCRIPTS = ("tessera-focus-new", "tessera-focus-now", "tessera-activate")
_script_gen: dict[str, int] = {}


def _run_kwin_script(plugin: str, source: str, keep_for: float) -> bool:
    folder = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp", "tessera")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    path = os.path.join(folder, plugin + ".js")
    with _kwin_lock:
        gen = _script_gen[plugin] = _script_gen.get(plugin, 0) + 1
        with open(path, "w") as f:
            f.write(source)
        try:
            ok = _load_kwin_script(path, plugin)
        except dbus.DBusException as e:
            log.debug("KWin helper script failed: %s", e)
            ok = False

    def unload():
        with _kwin_lock:
            if _script_gen.get(plugin) != gen:
                return                    # a newer one with this name is running now
            _unload_helper(plugin)
    _later(keep_for, unload)
    return ok


def _unload_helper(plugin: str) -> None:
    try:
        s = _iface("org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting")
        if s.isScriptLoaded(plugin):
            s.unloadScript(plugin)
    except dbus.DBusException:
        pass
    try:
        os.unlink(os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp", "tessera", plugin + ".js"))
    except OSError:
        pass


def focus_app(names, hint: str = "", new_window_for: float = 8.0, raise_after: float = 1.2) -> None:
    """After starting an app (or opening a link in it): give its next new window focus,
    and if none shows up soon, raise its existing window (the one whose title contains
    `hint`, if given). `names` are desktop file ids / window classes, any case."""
    names = sorted({str(n).lower() for n in names if n})
    if not names:
        return

    def script(mode, ms):
        return FOCUS_SCRIPT % {"names": json.dumps(names), "hint": json.dumps(hint.lower()),
                               "mode": json.dumps(mode), "ms": int(ms)}
    if new_window_for > 0:
        _run_kwin_script("tessera-focus-new", script("new", new_window_for * 1000), new_window_for + 1)
    _later(raise_after, lambda: _run_kwin_script("tessera-focus-now", script("now", 0), 3))


# The window in front, as KWin's tracker last reported it (written on the main thread,
# read by the action thread).
ACTIVE = {"ref": "", "class": "", "caption": ""}
TRACKER = {"heard": 0.0}   # when the KWin tracker last reported (it reports as soon as it starts)


def _now() -> float:
    import time as _t
    return _t.monotonic()
# While a key briefly visits another window (e.g. to pause YouTube Music), the keypad
# keeps its layout instead of flickering to that window's layout and back.
VIEW_HOLD = {"until": 0.0}


def hold_view(seconds: float) -> None:
    import time as _t
    VIEW_HOLD["until"] = _t.monotonic() + seconds if seconds > 0 else 0.0


def view_held() -> float:
    """Seconds the view stays held (0 when not held)."""
    import time as _t
    return max(0.0, VIEW_HOLD["until"] - _t.monotonic())


ACTIVATE_REF_SCRIPT = r"""
(function () {
    var want = %(ref)s, list = workspace.windowList();
    for (var i = 0; i < list.length; i++) {
        if (String(list[i].internalId) === want) {
            if (list[i].minimized) list[i].minimized = false;
            workspace.activeWindow = list[i];
            return;
        }
    }
})();
"""


def activate_window_ref(ref: str) -> bool:
    """Give focus back to a window by its KWin id (from ACTIVE["ref"])."""
    return bool(ref) and _run_kwin_script("tessera-activate", ACTIVATE_REF_SCRIPT % {"ref": json.dumps(ref)}, 3)


BROWSERS = {"brave", "brave-browser", "chrome", "google-chrome", "chromium", "chromium-browser",
            "firefox", "firefox-bin", "vivaldi", "vivaldi-bin", "msedge", "microsoft-edge", "opera"}


_last_sound = {"t": 0.0}
SOUND_GRACE = 2.0     # quiet gaps between songs still count as playing


def _stream_peak(index: int, seconds: float = 0.35) -> int | None:
    """Loudest sample (0-32767) a playback stream sends over `seconds`; None if it can't
    be measured. Only the level is looked at; the audio isn't kept."""
    import array
    try:
        r = subprocess.run(["timeout", str(seconds), "parec", f"--monitor-stream={int(index)}", "--raw",
                            "--format=s16le", "--channels=1", "--rate=8000", "--latency-msec=50"],
                           capture_output=True, timeout=seconds + 2)
    except (OSError, subprocess.SubprocessError):
        return None
    data = r.stdout[: len(r.stdout) // 2 * 2]
    if not data:
        return None
    samples = array.array("h")
    samples.frombytes(data)
    return max(abs(x) for x in samples)


def browser_audio_playing(listen: bool = True) -> bool:
    """Is a web browser making sound right now? Its media controls may be following a
    different, paused tab. A paused page keeps its audio stream open for a while (sending
    silence), so with `listen` the stream's level is checked, not just that it is open.
    Listening opens a recording stream, which the desktop shows as "microphone in use":
    only do it when a key is pressed, never in a background poll."""
    try:
        out = subprocess.run(["pactl", "-f", "json", "list", "sink-inputs"], capture_output=True,
                             text=True, timeout=2).stdout
        streams = json.loads(out or "[]")
    except (OSError, subprocess.SubprocessError, ValueError):
        return False
    open_streams = []
    for st in streams:
        props = st.get("properties") or {}
        who = {str(props.get("application.process.binary", "")).lower(),
               str(props.get("application.name", "")).lower()}
        if who & BROWSERS and not st.get("corked", False):
            open_streams.append(st.get("index"))
    if not open_streams:
        return False
    if not listen or not shutil.which("parec"):
        return True                       # not listening: an open stream will have to do
    now = _now()
    for idx in open_streams:
        peak = _stream_peak(idx)
        if peak is None:
            return True
        if peak > 16:                     # digital silence is 0; music is far louder
            _last_sound["t"] = now
            return True
    return now - _last_sound["t"] < SOUND_GRACE


def raise_window_titled(text: str) -> bool:
    """Bring the window whose title contains `text` to the front, through KWin's own
    window switcher (the one KRunner uses). False if there is no such window."""
    try:
        runner = _iface("org.kde.KWin", "/WindowsRunner", "org.kde.krunner1")
        matches = runner.Match(text, timeout=2)
        want = text.lower()
        for m in matches:
            if want in str(m[1]).lower():
                runner.Run(m[0], "", timeout=2)
                return True
    except dbus.DBusException as e:
        log.debug("window search failed: %s", e)
    return False


def remove_kwin_tracker() -> None:
    for name in HELPER_SCRIPTS:
        _unload_helper(name)
    try:
        s = _iface("org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting")
        if s.isScriptLoaded(KWIN_PLUGIN):
            s.unloadScript(KWIN_PLUGIN)
    except dbus.DBusException:
        pass


def watch_kwin_restart(callback) -> None:
    def changed(name, old, new):
        if name == "org.kde.KWin" and new:
            callback()
    try:
        session_bus().add_signal_receiver(changed, signal_name="NameOwnerChanged",
                                          dbus_interface="org.freedesktop.DBus", arg0="org.kde.KWin")
    except dbus.DBusException:
        pass


# --------------------------------------------------------------------------
# Tessera's own D-Bus service (single instance + scripting API)
# --------------------------------------------------------------------------

def claim_name():
    """Take Tessera's bus name before touching the keypad, so two copies started at the
    same moment can't both drive it. None if another copy already has it."""
    try:
        return dbus.service.BusName(SERVICE, session_bus(), do_not_queue=True)
    except dbus.exceptions.NameExistsException:
        return None


class TesseraService(dbus.service.Object):
    """Methods forward to `handler`, an object with matching Python methods."""

    def __init__(self, handler, busname=None):
        self.handler = handler
        self._busname = busname or dbus.service.BusName(SERVICE, session_bus(), do_not_queue=True)
        super().__init__(session_bus(), PATH)

    @dbus.service.method(IFACE, in_signature="sss")
    def ActiveWindow(self, wclass, caption, desktop_file):
        TRACKER["heard"] = _now()
        self.handler.on_active_window(str(wclass), str(caption), str(desktop_file))

    @dbus.service.method(IFACE, in_signature="ssss")
    def ActiveWindowEx(self, wclass, caption, desktop_file, pid):
        TRACKER["heard"] = _now()
        try:
            pid = int(pid)
        except ValueError:
            pid = 0
        self.handler.on_active_window(str(wclass), str(caption), str(desktop_file), pid)

    @dbus.service.method(IFACE, in_signature="s")
    def ActiveWindowRef(self, ref):
        TRACKER["heard"] = _now()
        ACTIVE["ref"] = str(ref)[:64]

    @dbus.service.method(IFACE, in_signature="bbs")
    def VSCodeState(self, focused, claude, sock_path):
        self.handler.on_vscode_state(bool(focused), bool(claude), str(sock_path))

    @dbus.service.method(IFACE, in_signature="s", out_signature="s", sender_keyword="sender")
    def Lend(self, name, sender=None):
        """Lend the keypad to the calling app until it calls Reclaim or leaves the bus."""
        out = self.handler.api_lend(str(sender), str(name))
        if out == "ok":
            self._watch_borrower(str(sender))
        return out

    @dbus.service.method(IFACE, out_signature="s", sender_keyword="sender")
    def Reclaim(self, sender=None):
        self._unwatch_borrower()
        return self.handler.api_reclaim(str(sender))

    def _watch_borrower(self, owner):
        self._unwatch_borrower()

        def changed(new_owner):
            if not new_owner:      # the borrower quit or crashed: take the keypad back
                self._unwatch_borrower()
                self.handler.api_reclaim(owner)
        self._borrower_watch = session_bus().watch_name_owner(owner, changed)

    def _unwatch_borrower(self):
        w = getattr(self, "_borrower_watch", None)
        self._borrower_watch = None
        if w is not None:
            try:
                w.cancel()
            except Exception:  # noqa: BLE001
                pass

    @dbus.service.method(IFACE)
    def Show(self):
        self.handler.show_window()

    @dbus.service.method(IFACE, in_signature="ss", out_signature="s")
    def SetKey(self, key_id, props_json):
        return self.handler.api_set_key(str(key_id), json.loads(str(props_json) or "{}"))

    @dbus.service.method(IFACE, in_signature="s", out_signature="s")
    def ClearKey(self, key_id):
        return self.handler.api_clear_key(str(key_id))

    @dbus.service.method(IFACE, in_signature="s", out_signature="s")
    def SetProfile(self, name):
        return self.handler.api_set_profile(str(name))

    @dbus.service.method(IFACE, in_signature="s", out_signature="s")
    def Page(self, op):
        return self.handler.api_page(str(op))

    @dbus.service.method(IFACE, in_signature="i", out_signature="s")
    def Press(self, n):
        return self.handler.api_press(int(n))

    @dbus.service.method(IFACE, in_signature="i", out_signature="s")
    def Brightness(self, percent):
        return self.handler.api_brightness(int(percent))

    @dbus.service.method(IFACE, out_signature="s")
    def Status(self):
        return json.dumps(self.handler.api_status())

    @dbus.service.method(IFACE)
    def Reload(self):
        self.handler.api_reload()

    @dbus.service.method(IFACE)
    def Quit(self):
        self.handler.quit_app()


def service_running() -> bool:
    try:
        return bool(_iface("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus").NameHasOwner(SERVICE))
    except dbus.DBusException:
        return False


def remote():
    return _iface(SERVICE, PATH, IFACE)
