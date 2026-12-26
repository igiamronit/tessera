"""The Password key must only ever type where a password is being asked for,
and the password must never leak into logs, errors or config."""

import logging
import os
import pty
import select
import signal
import stat
import sys
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt6.QtWidgets import QApplication  # noqa: E402

from tessera import actions as A  # noqa: E402
from tessera import config as C  # noqa: E402
from tessera import password as P  # noqa: E402
from tessera import secret as SEC  # noqa: E402
from tessera.engine import Engine  # noqa: E402

app = QApplication.instance() or QApplication([])
SECRET = "S3cret-pw!(x)"


class RecordingKeyboard:
    def __init__(self):
        self.events = []

    def press_key(self, name, down):
        self.events.append(("key", name, down))

    def type_text(self, text, delay_ms=6):
        self.events.append(("type", text))
        return []

    def shortcut(self, keys):
        self.events.append(("shortcut", keys))

    def close(self):
        pass


class DecideTest(unittest.TestCase):
    def test_lock_and_dialog_allowed(self):
        self.assertEqual(P.decide(True, "code_code", 0)[0], "lock")
        self.assertEqual(P.decide(False, "org.kde.polkit-kde-authentication-agent-1", 0)[0], "dialog")

    def test_everything_else_refused(self):
        for cls in ("brave", "Chatgpt", "org.kde.dolphin", "", "tessera"):
            with self.assertRaises(P.Refused, msg=cls):
                P.decide(False, cls, 0)

    def test_prompt_text(self):
        for line in ("[sudo: authenticate] Password:", "[sudo] password for alex: ", "Password:",
                     "Enter passphrase for key:"):
            self.assertTrue(P.PROMPT_RE.search(line), line)
        for line in ("alex@host:~$ ", "password", "echo password: done"):
            self.assertFalse(P.PROMPT_RE.search(line), line)

    def test_real_sudo_prompt_detected_and_ordinary_process_not(self):
        pid, fd = pty.fork()
        if pid == 0:
            os.execvp("sudo", ["sudo", "-k", "true"])
        try:
            out, end = b"", time.time() + 5
            while time.time() < end and b"assword" not in out:
                if select.select([fd], [], [], 0.2)[0]:
                    try:
                        out += os.read(fd, 1024)
                    except OSError:
                        break
            if b"assword" not in out:
                self.skipTest("sudo didn't prompt here")
            self.assertTrue(P.waiting_for_password(P.foreground_of_shell(pid)))
        finally:
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
        self.assertFalse(P.waiting_for_password(os.getpid()))   # python, not sudo


class SecretFileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = mock.patch.multiple(SEC, FILE_DIR=self.tmp.name, FILE_PATH=os.path.join(self.tmp.name, "password"))
        self.p.start()

    def tearDown(self):
        self.p.stop()
        self.tmp.cleanup()

    def test_round_trip_private_and_not_plain(self):
        SEC.save(SECRET, "file")
        st = os.stat(SEC.FILE_PATH)
        self.assertEqual(stat.S_IMODE(st.st_mode), 0o600)
        with open(SEC.FILE_PATH, "rb") as f:
            self.assertNotIn(SECRET.encode(), f.read())
        self.assertEqual(SEC.read("file"), SECRET)
        SEC.remove("file")
        with self.assertRaises(SEC.SecretError):
            SEC.read("file")

    def test_refuses_world_readable_file(self):
        SEC.save(SECRET, "file")
        os.chmod(SEC.FILE_PATH, 0o644)
        with self.assertRaises(SEC.SecretError):
            SEC.read("file")


class DeliverTest(unittest.TestCase):
    def setUp(self):
        self.runner = A.ActionRunner()
        self.kb = self.runner.keyboard = RecordingKeyboard()
        self._caps = mock.patch.object(A, "caps_lock_on", return_value=False)   # not this machine's state
        self._caps.start()

    def tearDown(self):
        self._caps.stop()
        self.runner.stop()

    def test_lock_wakes_then_types_and_enters(self):
        with mock.patch.object(SEC, "read", return_value=SECRET), mock.patch.object(A.time, "sleep"):
            self.runner.deliver_password("lock", None, "file")
        self.assertEqual(self.kb.events[0][:2], ("key", "leftshift"))
        self.assertIn(("type", SECRET), self.kb.events)
        self.assertEqual(self.kb.events[-1], ("shortcut", "Enter"))

    def test_caps_lock_is_turned_off_for_typing_and_back_on(self):
        with mock.patch.object(SEC, "read", return_value=SECRET), mock.patch.object(A.time, "sleep"), \
                mock.patch.object(A, "caps_lock_on", return_value=True):
            self.runner.deliver_password("dialog", None, "file")
        ev = self.kb.events
        typed = ev.index(("type", SECRET))
        self.assertEqual(ev[:2], [("key", "capslock", True), ("key", "capslock", False)])
        self.assertEqual(ev[typed + 1], ("shortcut", "Enter"))
        self.assertEqual(ev[-2:], [("key", "capslock", True), ("key", "capslock", False)])

    def test_konsole_goes_to_the_session_not_the_keyboard(self):
        with mock.patch.object(SEC, "read", return_value=SECRET), \
                mock.patch.object(P, "send_to_konsole") as send:
            self.runner.deliver_password("konsole", ("org.kde.konsole-1", 2), "file")
        send.assert_called_once_with(("org.kde.konsole-1", 2), SECRET)
        self.assertEqual(self.kb.events, [])

    def test_untypeable_password_refused_before_typing(self):
        with mock.patch.object(SEC, "read", return_value="pässword"), self.assertRaises(RuntimeError) as cm:
            self.runner.deliver_password("dialog", None, "file")
        self.assertEqual(self.kb.events, [])
        self.assertNotIn("pässword", str(cm.exception))


class RecheckTest(unittest.TestCase):
    """The prompt can vanish between the key press and the typing: then nothing is typed."""

    def setUp(self):
        self.runner = A.ActionRunner()
        self.kb = self.runner.keyboard = RecordingKeyboard()
        self._caps = mock.patch.object(A, "caps_lock_on", return_value=False)   # not this machine's state
        self._caps.start()

    def tearDown(self):
        self._caps.stop()
        self.runner.stop()

    def test_prompt_gone_before_typing(self):
        def gone():
            raise P.Refused("gone")
        with mock.patch.object(SEC, "read", return_value=SECRET), mock.patch.object(A.time, "sleep"), \
                self.assertRaises(P.Refused):
            self.runner.deliver_password("lock", None, "file", gone)
        self.assertNotIn(("type", SECRET), self.kb.events)
        self.assertNotIn(("shortcut", "Enter"), self.kb.events)

    def test_prompt_gone_after_typing_means_no_enter(self):
        calls = []

        def second_fails():
            calls.append(1)
            if len(calls) > 1:
                raise P.Refused("gone")
        with mock.patch.object(SEC, "read", return_value=SECRET), mock.patch.object(A.time, "sleep"), \
                self.assertRaises(P.Refused):
            self.runner.deliver_password("dialog", None, "file", second_fails)
        self.assertNotIn(("shortcut", "Enter"), self.kb.events)

    def test_konsole_not_sent_when_window_changed(self):
        def gone():
            raise P.Refused("gone")
        with mock.patch.object(SEC, "read", return_value=SECRET), \
                mock.patch.object(P, "send_to_konsole") as send, self.assertRaises(P.Refused):
            self.runner.deliver_password("konsole", ("org.kde.konsole-1", 2), "file", gone)
        send.assert_not_called()

    def test_engine_recheck(self):
        from tessera import system as S
        cfg = C.normalize_config({"profiles": C.starter_profiles(), "default_profile": "home"})
        e = Engine(cfg, use_device=False)
        try:
            with mock.patch.object(S, "screen_locked", return_value=False):
                self.assertRaises(P.Refused, e._recheck("lock", None))
                e.window = ("org.kde.polkit-kde-authentication-agent-1", "Authentication Required", "")
                with mock.patch.object(P, "decide", return_value=("dialog", None)):
                    e._recheck("dialog", None)()          # still there: fine
                    e.own_window_active = True
                    self.assertRaises(P.Refused, e._recheck("dialog", None))
                    e.own_window_active = False
                with mock.patch.object(P, "decide", return_value=None):
                    self.assertRaises(P.Refused, e._recheck("dialog", None))
            with mock.patch.object(S, "screen_locked", return_value=True):
                e._recheck("lock", None)()
                self.assertRaises(P.Refused, e._recheck("dialog", None))
        finally:
            e.shutdown()


class SpawnTest(unittest.TestCase):
    def test_apps_start_outside_tesseras_service(self):
        with mock.patch.object(A.shutil, "which", return_value="/usr/bin/systemd-run"), \
                mock.patch.dict(os.environ, {"TESSERA_NO_SCOPE": ""}), \
                mock.patch.object(A.subprocess, "Popen") as popen:
            A.spawn(["dolphin"])
        args = popen.call_args[0][0]
        self.assertEqual(args[:2], ["systemd-run", "--user"])
        self.assertIn("--scope", args)
        self.assertEqual(args[-1], "dolphin")
        with mock.patch.dict(os.environ, {"TESSERA_NO_SCOPE": "1"}), \
                mock.patch.object(A.subprocess, "Popen") as popen:
            A.spawn(["dolphin"])
        self.assertEqual(popen.call_args[0][0], ["dolphin"])


class LockedKeypadTest(unittest.TestCase):
    def setUp(self):
        cfg = C.normalize_config({"profiles": C.starter_profiles(), "default_profile": "home"})
        cfg["settings"]["password_store"] = "file"
        cfg["settings"]["unlock_mode"] = "key"
        self.e = Engine(cfg, use_device=False)
        self.calls = []
        self.e.password_key = lambda: self.calls.append("password")
        self.ran = []
        self.e.runner.run = lambda a, ctx=None: self.ran.append(a)

    def tearDown(self):
        self.e.shutdown()

    def test_only_unlock_key_works_while_locked(self):
        self.e.set_locked(True)
        for i in range(9):
            if i != 4:
                self.e._on_device_keys(frozenset({i}))
                self.e._on_device_keys(frozenset())
        self.e.page_button("right", True)
        self.e.page_button("right", False)
        self.assertEqual((self.calls, self.ran), ([], []))
        self.e._on_device_keys(frozenset({4}))
        self.e._on_device_keys(frozenset())
        self.assertEqual(self.calls, ["password"])
        self.e.set_locked(False)
        self.e._on_device_keys(frozenset({2}))   # Home: Lock key works again
        self.e._on_device_keys(frozenset())
        self.assertTrue(self.ran)

    def test_no_unlock_key_without_saved_password(self):
        self.e.cfg["settings"]["password_store"] = ""
        self.assertIsNone(self.e.unlock_slot())
        self.e.set_locked(True)
        self.e._on_device_keys(frozenset({4}))
        self.assertEqual(self.calls, [])


class NoLeakTest(unittest.TestCase):
    def test_refusal_and_success_never_log_the_password(self):
        cfg = C.normalize_config({"profiles": C.starter_profiles(), "default_profile": "home"})
        cfg["settings"]["password_store"] = "file"
        e = Engine(cfg, use_device=False)
        notices = []
        e.notice.connect(lambda t, b: notices.append(t + b))
        e.runner.keyboard = RecordingKeyboard()
        with self.assertLogs(level=logging.DEBUG) as logs, \
                mock.patch.object(SEC, "read", return_value=SECRET), mock.patch.object(A.time, "sleep"), \
                mock.patch("tessera.system.screen_locked", return_value=True):
            logging.getLogger("tessera").debug("start")
            e.window = ("brave", "Some chat - Brave", "brave")
            e.password_key()                                  # refused
            e.set_locked(True)
            e.password_key()                                  # typed on the lock screen
            deadline = time.time() + 3
            while time.time() < deadline and not any(ev[0] == "type" for ev in e.runner.keyboard.events):
                app.processEvents()
                time.sleep(0.02)
        e.shutdown()
        self.assertTrue(any("Password not typed" in n for n in notices))
        self.assertIn(("type", SECRET), e.runner.keyboard.events)
        everything = "\n".join(logs.output + notices)
        self.assertNotIn(SECRET, everything)
        self.assertNotIn(SECRET, C.json.dumps(cfg) if hasattr(C, "json") else str(cfg))


if __name__ == "__main__":
    unittest.main()
