"""Every key of the starter layout must do something real, and the right
profile must show for each window."""

import os
import sys
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt6.QtWidgets import QApplication  # noqa: E402

from tessera import actions as A  # noqa: E402
from tessera import config as C  # noqa: E402
from tessera import render as R  # noqa: E402
from tessera import system as S  # noqa: E402
from tessera import vscode as V  # noqa: E402
from tessera.engine import Engine  # noqa: E402
from tessera.uinput import parse_combo  # noqa: E402

app = QApplication.instance() or QApplication([])

# VS Code commands the starter keys rely on (checked against the live
# extension by tools/trace_keys.py; listed here so a typo fails fast).
KNOWN_VSCODE = {
    "claude-vscode.editor.open", "claude-vscode.editor.openLast", "claude-vscode.focus",
    "claude-vscode.toggleDictation", "workbench.action.files.openFile", "workbench.action.files.openFolder",
    "workbench.view.extensions", "workbench.view.scm", "workbench.action.terminal.toggleTerminal",
    "workbench.action.openSettings",
}


def all_actions(profile):
    for page in profile["pages"]:
        for key in page["keys"]:
            for slot in ("press", "hold", "double", "press_off"):
                yield profile["name"], key, key[slot]


def flatten(a):
    yield a
    for s in a.get("steps", []):
        yield from flatten(s)


class StarterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profiles = C.starter_profiles()
        R._ensure_icon_theme()
        cls.icons = R._icon_index()

    def test_layout(self):
        names = [p["name"] for p in self.profiles]
        self.assertEqual(names, ["Home", "Claude", "VS Code", "ChatGPT", "Terminal", "Password prompt",
                                 "Meeting", "Music"])
        for p in self.profiles:
            self.assertEqual(len(p["pages"]), 1, p["name"])
            self.assertEqual(len(p["pages"][0]["keys"]), 9, p["name"])

    def test_every_action_is_valid(self):
        for pname, key, a in (x for p in self.profiles for x in all_actions(p)):
            for step in flatten(a):
                t = step["type"]
                where = f"{pname} / {key['label'] or key['live']['type']}: {step}"
                self.assertIn(t, C.ACTION_TYPES, where)
                if t == "shortcut":
                    self.assertTrue(parse_combo(step["keys"]), where)
                elif t == "vscode":
                    self.assertIn(step["command"], KNOWN_VSCODE, where)
                    if step.get("keys"):
                        self.assertTrue(parse_combo(step["keys"]), where)
                elif t == "media":
                    self.assertIn(step["op"], S.MEDIA_ACTIONS, where)
                elif t == "system":
                    self.assertIn(step["op"], S.SYSTEM_ACTIONS, where)
                elif t == "app":
                    self.assertIsNotNone(A.find_app(step["app"]), where)
                elif t == "text":
                    self.assertTrue(all(c == "\n" or 32 <= ord(c) < 127 for c in step["text"]), where)

    def test_every_key_does_something(self):
        for p in self.profiles:
            for key in p["pages"][0]["keys"]:
                acts = [key[s]["type"] for s in ("press", "hold", "double")]
                busy = any(t != "none" for t in acts) or key["live"]["type"] in ("clock", "timer", "volume")
                if p["id"] == "password-prompt" and not key["label"]:
                    continue   # deliberately dark around the big Password key
                self.assertTrue(busy, f"{p['name']} / {key['label']}")

    def test_icons_exist(self):
        for p in self.profiles:
            for key in p["pages"][0]["keys"]:
                for icon in (key["icon"], key["on"].get("icon", "")):
                    if icon and not icon.startswith("char:"):
                        self.assertIn(icon, self.icons, f"{p['name']} / {key['label']}")


class SwitchingTest(unittest.TestCase):
    def setUp(self):
        # hermetic: no real VS Code windows, and the fake socket path counts as ours
        self._patches = [mock.patch.object(V, "socket_dirs", return_value=["/nonexistent-dir"]),
                         mock.patch.object(V, "trusted_socket", return_value=True)]
        for p in self._patches:
            p.start()
        cfg = C.normalize_config({"profiles": C.starter_profiles(), "default_profile": "home"})
        self.e = Engine(cfg, use_device=False)

    def tearDown(self):
        self.e.shutdown()
        for p in self._patches:
            p.stop()

    def show(self, wclass, caption, claude=False):
        V.BRIDGE.windows.clear()
        V.BRIDGE.report(True, claude, "/nonexistent.sock")
        self.e.window = ("", "", "")
        self.e.vscode_claude = claude
        self.e.on_active_window(wclass, caption, wclass)
        return self.e.profile()["name"]

    def test_switching(self):
        self.assertEqual(self.show("org.kde.dolphin", "Home — Dolphin"), "Home")
        self.assertEqual(self.show("code_code", "main.py - proj - Visual Studio Code"), "VS Code")
        self.assertEqual(self.show("code_code", "Fix the bug… - proj - Visual Studio Code", claude=True),
                         "Claude")
        self.assertEqual(self.show("Chatgpt", "ChatGPT"), "ChatGPT")
        self.assertEqual(self.show("brave", "Meet - abc-defg-hij - Brave"), "Meeting")
        self.assertEqual(self.show("brave", "Song - YouTube Music - Brave"), "Music")
        self.assertEqual(self.show("brave", "Meeting notes - Google Docs - Brave"), "Home")
        # Claude chat state only counts inside VS Code
        self.assertEqual(self.show("org.kde.konsole", "~ : bash", claude=True), "Terminal")
        self.assertEqual(self.show("org.kde.polkit-kde-authentication-agent-1", "Authentication Required"),
                         "Password prompt")

    def test_vscode_state_switches_live(self):
        self.show("code_code", "main.py - proj - Visual Studio Code")
        self.e.on_vscode_state(True, True, "/nonexistent.sock")
        self.assertEqual(self.e.profile()["name"], "Claude")
        self.e.on_vscode_state(True, False, "/nonexistent.sock")
        self.assertEqual(self.e.profile()["name"], "VS Code")

    def test_home_pages_follow_every_app_profile(self):
        self.show("code_code", "main.py - proj - Visual Studio Code")
        self.assertEqual(self.e.view_name(), "VS Code")
        self.e.page_button("left", True)
        self.e.page_button("left", False)
        app.processEvents()
        # ◀ goes to the Home keys, ▶ comes back to the app's own keys
        self.assertEqual(self.e.visible_keys()[7]["label"], "YT Music")
        self.e.page_button("right", True)
        self.e.page_button("right", False)
        app.processEvents()
        self.assertEqual(self.e.visible_keys()[0]["label"], "Claude")


class MigrationTest(unittest.TestCase):
    def test_old_config_gets_new_layout_and_keeps_settings(self):
        import tempfile
        old_dir = C.BACKUP_DIR
        with tempfile.TemporaryDirectory() as tmp:
            C.BACKUP_DIR = tmp
            try:
                raw = {"version": 1, "settings": {"brightness": 55},
                       "profiles": [{"id": "desktop", "name": "Desktop"}], "default_profile": "desktop"}
                cfg = C.normalize_config(C.migrate(raw))
                self.assertEqual(cfg["settings"]["brightness"], 55)
                self.assertEqual(cfg["default_profile"], "home")
                self.assertEqual(len(os.listdir(tmp)), 1)
                again = C.migrate(cfg)
                self.assertIs(again, cfg)
                # v2-v4: starter layouts are redesigned in place, the user's own layouts are kept,
                # missing newer starters are added in order, and the old file is backed up
                mine = {"id": "p-mine", "name": "My app", "match": {"classes": ["gimp"]},
                        "buttons": {"left": {"press": {"type": "page", "op": "next"}}}}
                v2 = {"version": 2, "settings": {"brightness": 70},
                      "profiles": [{"id": "home", "name": "Old home"}, {"id": "vscode", "name": "VS"},
                                   dict(mine), {"id": "music", "name": "M"}]}
                out = C.normalize_config(C.migrate(v2))
                ids = [p["id"] for p in out["profiles"]]
                self.assertEqual(ids, ["home", "vscode", "p-mine", "chatgpt", "terminal", "password-prompt", "music"])
                self.assertEqual(out["profiles"][0]["name"], "Home")
                self.assertEqual(out["profiles"][2]["name"], "My app")
                self.assertEqual(out["profiles"][2]["buttons"]["left"]["press"]["op"], "main")
                self.assertEqual(out["settings"]["brightness"], 70)
                self.assertEqual(len(os.listdir(tmp)), 2)
                # a deleted starter stays deleted when it existed in that version
                v4 = {"version": 4, "profiles": [{"id": "home", "name": "H"}]}
                self.assertEqual([p["id"] for p in C.migrate(v4)["profiles"]], ["home"])
                # v5 -> v6: only the Music layout is replaced; everything else stays as it was
                v5 = {"version": 5, "settings": {"brightness": 33},
                      "profiles": [{"id": "home", "name": "My home"}, {"id": "music", "name": "Old music"},
                                   {"id": "p-mine", "name": "My app"}]}
                out = C.migrate(v5)
                self.assertEqual(out["version"], C.VERSION)
                self.assertEqual([p["name"] for p in out["profiles"]], ["My home", "Music", "My app"])
                self.assertEqual(out["settings"]["brightness"], 33)
                # broken items don't take the whole config down
                bad = C.normalize_config({"version": 5, "profiles": [{"id": "x", "pages": "nope", "match": 3},
                                                                       "junk"], "settings": {"brightness": "loud"}})
                self.assertTrue(bad["profiles"])
                self.assertIsInstance(bad["settings"]["brightness"], int)
            finally:
                C.BACKUP_DIR = old_dir


if __name__ == "__main__":
    unittest.main()


class NowPlayingTest(unittest.TestCase):
    VIDEO = {"title": "How To Set Up the Logitech MX Keypad", "artist": "corbin", "album": "",
             "status": "Paused", "progress": 10.0}
    SONG = {"title": "Song", "artist": "Band", "album": "Album", "status": "Paused", "progress": 10.0}

    class Src:
        def __init__(self, np, browser_audio=False):
            self.np, self.audio = np, browser_audio

        def get(self, name):
            return {"nowplaying": self.np, "browser_audio": self.audio}.get(name)

    def face(self, np, audio=False, **live):
        from tessera.live import live_face
        return live_face({"type": "nowplaying", **live}, self.Src(np, audio), {}, None)

    def test_play_key_flips_as_soon_as_it_is_pressed(self):
        from tessera.live import LiveSources
        src = LiveSources()
        src.values.update(nowplaying=self.VIDEO, browser_audio=True)        # YT Music playing
        live = {"type": "nowplaying", "music_only": True, "icon_only": True, "idle_label": "Play / Pause"}
        from tessera.live import live_face
        self.assertEqual(live_face(live, src, {}, None)["label"], "Pause")
        src.expect_toggle()                                                # pressed: pausing
        self.assertEqual(live_face(live, src, {}, None)["label"], "Play")
        src.values["browser_audio"] = False                                # the sound check agrees
        src.expect_toggle()                                                # pressed again: playing
        self.assertEqual(live_face(live, src, {}, None)["label"], "Pause")
        src.values["np_expect"]["until"] = 0                               # expired: real state wins
        self.assertEqual(live_face(live, src, {}, None)["label"], "Play")

    def test_mute_key_and_level_display(self):
        from tessera.live import live_face

        class V:
            def __init__(self, v):
                self.v = v

            def get(self, name):
                return self.v if name == "volume" else None
        on, off = V({"volume": 45, "muted": False}), V({"volume": 45, "muted": True})
        self.assertEqual(live_face({"type": "volume", "mute_key": True}, on, {"label": "Mute"}, None)["label"], "Mute")
        self.assertEqual(live_face({"type": "volume", "mute_key": True}, off, {}, None)["label"], "Muted")
        self.assertEqual(live_face({"type": "volume", "level_only": True}, on, {}, None)["big"], "45%")
        self.assertEqual(live_face({"type": "volume", "level_only": True}, off, {}, None)["label"], "Muted")

    def test_paused_page_with_open_stream_counts_as_silent(self):
        from unittest import mock
        stream = '[{"index": 7, "corked": false, "properties": {"application.name": "Brave", ' \
                 '"application.process.binary": "brave"}}]'
        run = mock.Mock(return_value=mock.Mock(stdout=stream))
        with mock.patch.object(S.subprocess, "run", run), mock.patch.object(S.shutil, "which", return_value="/usr/bin/parec"):
            with mock.patch.object(S, "_stream_peak", return_value=900):
                self.assertTrue(S.browser_audio_playing())
            with mock.patch.object(S, "_stream_peak", return_value=0):
                S._last_sound["t"] = 0
                self.assertFalse(S.browser_audio_playing())     # stream open, but silent: paused
            # the background poll never records (the desktop would show the mic in use)
            with mock.patch.object(S, "_stream_peak") as peak:
                self.assertTrue(S.browser_audio_playing(listen=False))
                peak.assert_not_called()

    def test_music_in_another_tab_still_shows_as_playing(self):
        # media controls stuck on a paused video, but the browser is sending sound
        f = self.face(self.VIDEO, audio=True, idle_label="YT Music", music_only=True)
        self.assertEqual((f["icon"], f["label"]), ("media-playback-pause", "YT Music"))
        f = self.face(self.VIDEO, audio=True, music_only=True, icon_only=True, idle_label="Play / Pause")
        self.assertEqual((f["icon"], f["label"]), ("media-playback-pause", "Pause"))
        f = self.face(self.VIDEO, audio=False, music_only=True, icon_only=True, idle_label="Play / Pause")
        self.assertEqual(f["label"], "Play")

    def test_music_only_ignores_videos(self):
        self.assertEqual(self.face(self.VIDEO, idle_label="YT Music", music_only=True), {"label": "YT Music"})
        self.assertEqual(self.face(self.SONG, idle_label="YT Music", music_only=True)["label"], "Song")
        self.assertEqual(self.face(self.VIDEO)["label"], self.VIDEO["title"])   # option off: shows anything

    def test_play_or_open(self):
        """Music on the media controls: play / pause it. Anything else (a YouTube video in
        another tab, nothing): go to YT Music and stay there, raising its window rather
        than opening a second tab."""
        from unittest import mock
        runner = A.ActionRunner()
        a = {"type": "media", "op": "play_or_open", "url": "https://music.youtube.com"}
        playing_video = {**self.VIDEO, "status": "Playing"}
        cases = [(self.VIDEO, False, "open"), (playing_video, False, "open"), (self.SONG, False, "toggle"),
                 ({**self.SONG, "status": "Playing"}, True, "toggle"), (None, False, "open"),
                 (self.VIDEO, True, "raise"), (None, True, "raise")]
        for np, window_open, want in cases:
            with mock.patch.object(S, "now_playing", return_value=np), \
                    mock.patch.object(S, "run_media") as media, \
                    mock.patch.object(runner, "_go_to_window", return_value=window_open) as raised, \
                    mock.patch.object(runner, "_press_in_window") as visited, \
                    mock.patch.object(S, "focus_app") as focus, \
                    mock.patch.object(A, "handler_app", return_value={"id": "brave_brave.desktop",
                                                                      "exec": "/snap/bin/brave %U"}), \
                    mock.patch.dict(os.environ, {"TESSERA_NO_FOCUS": ""}), \
                    mock.patch.object(S, "browser_audio_playing", return_value=False), \
                    mock.patch.object(A.subprocess, "Popen") as popen:
                runner._execute(a, {})
                got = "toggle" if media.called else "open" if popen.called else \
                    "raise" if raised.called else "nothing"
                self.assertEqual(got, want, (np, window_open))
                if got == "open":   # the browser is brought to the front, showing YT Music
                    self.assertEqual(focus.call_args.kwargs.get("hint"), "YouTube Music")
                    self.assertIn("brave_brave", focus.call_args.args[0])
                if got == "raise":
                    raised.assert_called_once_with("YouTube Music", "Space")
                visited.assert_not_called()      # nothing playing: never bounce back
        runner.stop()

    def test_audible_music_is_paused_in_place(self):
        """Music plays in the YT Music window but the media controls follow a paused
        video: press its play / pause key there and come back, without staying."""
        from unittest import mock
        runner = A.ActionRunner()
        a = {"type": "media", "op": "play_or_open", "url": "https://music.youtube.com"}
        with mock.patch.object(S, "now_playing", return_value=self.VIDEO), \
                mock.patch.object(S, "browser_audio_playing", return_value=True), \
                mock.patch.object(runner, "_press_in_window", return_value=True) as visited, \
                mock.patch.object(runner, "_go_to_window") as went, \
                mock.patch.object(A, "open_target") as opened:
            runner._execute(a, {})
            visited.assert_called_once_with("YouTube Music", "Space")
            went.assert_not_called()
            opened.assert_not_called()
        runner.stop()

    def test_go_to_window_stays_or_plays(self):
        from unittest import mock
        runner = A.ActionRunner()
        runner.keyboard = mock.Mock()
        old = dict(S.ACTIVE)
        try:
            S.ACTIVE.update(ref="vscode-id", caption="main.py - Visual Studio Code")
            with mock.patch.object(S, "raise_window_titled", return_value=True) as up, \
                    mock.patch.object(S, "activate_window_ref") as back:
                self.assertTrue(runner._go_to_window("YouTube Music", "Space"))
                up.assert_called_once_with("YouTube Music")
                back.assert_not_called()                 # stays in YT Music
                runner.keyboard.shortcut.assert_not_called()
            S.ACTIVE.update(ref="brave-id", caption="YouTube Music - Brave")
            with mock.patch.object(S, "raise_window_titled") as up:
                self.assertTrue(runner._go_to_window("YouTube Music", "Space"))
                up.assert_not_called()
                runner.keyboard.shortcut.assert_called_once_with("Space")   # already there: play
            S.ACTIVE.update(ref="vscode-id", caption="main.py - Visual Studio Code")
            with mock.patch.object(S, "raise_window_titled", return_value=False):
                self.assertFalse(runner._go_to_window("YouTube Music", "Space"))
        finally:
            S.ACTIVE.clear()
            S.ACTIVE.update(old)
        runner.stop()

    def test_no_second_player_when_music_plays_in_a_background_tab(self):
        from unittest import mock
        runner = A.ActionRunner()
        a = {"type": "media", "op": "play_or_open", "url": "https://music.youtube.com"}
        with mock.patch.object(S, "now_playing", return_value=self.VIDEO), \
                mock.patch.object(runner, "_press_in_window", return_value=False), \
                mock.patch.object(S, "browser_audio_playing", return_value=True), \
                mock.patch.object(S, "notify") as note, \
                mock.patch.object(A, "open_target") as opened:
            runner._execute(a, {})
            self.assertTrue(note.called)
            opened.assert_not_called()
            runner._execute(a, {})          # pressed again: open it anyway
            opened.assert_called_once()
        runner.stop()

    def test_press_in_window_visits_and_comes_back(self):
        from unittest import mock
        runner = A.ActionRunner()
        sent = []
        runner.keyboard = mock.Mock()
        runner.keyboard.shortcut.side_effect = lambda k: sent.append((k, S.ACTIVE["caption"]))
        old = dict(S.ACTIVE)
        try:
            S.ACTIVE.update(ref="vscode-id", caption="main.py - Visual Studio Code")

            def raise_it(title):          # KWin brings it up; the tracker reports it
                S.ACTIVE.update(ref="brave-id", caption="YouTube Music - Brave")
                return True
            with mock.patch.object(S, "raise_window_titled", side_effect=raise_it), \
                    mock.patch.object(S, "activate_window_ref") as back, mock.patch.object(A.time, "sleep"):
                self.assertTrue(runner._press_in_window("YouTube Music", "Space"))
            self.assertEqual(sent, [("Space", "YouTube Music - Brave")])   # pressed only in YT Music
            back.assert_called_once_with("vscode-id")
            # the window never shows up: nothing is pressed anywhere
            sent.clear()
            S.ACTIVE.update(ref="vscode-id", caption="main.py - Visual Studio Code")
            with mock.patch.object(S, "raise_window_titled", return_value=True), \
                    mock.patch.object(S, "activate_window_ref"), \
                    mock.patch.object(A.time, "monotonic", side_effect=[0, 0, 5, 5, 5, 5]), \
                    mock.patch.object(A.time, "sleep"):
                runner._press_in_window("YouTube Music", "Space")
            self.assertEqual(sent, [])
            # no such window at all
            with mock.patch.object(S, "raise_window_titled", return_value=False):
                self.assertFalse(runner._press_in_window("YouTube Music", "Space"))
            self.assertEqual(sent, [])
        finally:
            S.ACTIVE.clear()
            S.ACTIVE.update(old)
            S.hold_view(0)
            runner.stop()

    def test_music_layout_talks_to_the_tab_in_front(self):
        music = next(p for p in C.starter_profiles() if p["id"] == "music")
        keys = {k["label"]: k for k in music["pages"][0]["keys"]}
        for label in ("Previous", "Next", "−10 s", "+10 s", "Play / Pause"):
            self.assertEqual(keys[label]["press"]["type"], "shortcut", label)
        self.assertEqual(keys["Mute"]["press"]["op"], "mute")
        self.assertEqual(keys["Volume"]["press"]["type"], "none")   # just shows the level
        presses = [k["press"] for k in music["pages"][0]["keys"]]
        self.assertEqual(len(presses), len({str(p) for p in presses}), "two keys do the same thing")
