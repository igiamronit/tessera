"""Keypad lock screen: wallpaper tiles, the secret sequence and unlocking."""

import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from tessera import config as C  # noqa: E402
from tessera import device as D  # noqa: E402
from tessera import lockscreen as LS  # noqa: E402
from tessera.engine import Engine  # noqa: E402
from tessera.render import to_jpeg  # noqa: E402

app = QApplication.instance() or QApplication([])
SEQ = [0, 4, 8, 4, 2]


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class SecretTest(unittest.TestCase):
    def test_hash_only(self):
        s = LS.make_secret(SEQ)
        self.assertEqual(set(s), {"salt", "hash", "len"})
        self.assertNotIn("0,4,8,4,2", json.dumps(s))
        self.assertTrue(LS.matches(SEQ, s))
        self.assertFalse(LS.matches([0, 4, 8, 4, 1], s))
        self.assertFalse(LS.matches(SEQ[:-1], s))
        self.assertNotEqual(LS.make_secret(SEQ)["hash"], s["hash"])  # salted

    def test_length_limits(self):
        for bad in ([1, 2, 3], list(range(9)) * 2, [0, 1, 2, 9]):
            with self.assertRaises(ValueError):
                LS.make_secret(bad)

    def test_sequence_lock(self):
        clk = Clock()
        sl, sec = LS.SequenceLock(clk), LS.make_secret(SEQ)
        self.assertEqual([sl.press(i, sec) for i in SEQ], ["progress"] * 4 + ["ok"])
        # a pause forgets what was typed
        sl.press(7, sec)
        clk.t += LS.RESET_AFTER + 1
        self.assertEqual([sl.press(i, sec) for i in SEQ][-1], "ok")
        self.assertEqual(sl.press(1, {}), "unset")

    def test_lockout_doubles(self):
        clk = Clock()
        sl, sec = LS.SequenceLock(clk), LS.make_secret(SEQ)
        wrong = [1, 1, 1, 1, 1]
        results = [[sl.press(i, sec) for i in wrong][-1] for _ in range(LS.MAX_FAILS)]
        self.assertEqual(results, ["wrong"] * (LS.MAX_FAILS - 1) + ["lockout"])
        self.assertEqual(sl.press(SEQ[0], sec), "lockout")   # even the right keys are ignored
        clk.t += LS.LOCKOUT_FIRST + 0.1
        # a second lockout without a success in between lasts twice as long
        for _ in range(LS.MAX_FAILS):
            for i in wrong:
                sl.press(i, sec)
        self.assertAlmostEqual(sl.lockout_left(), LS.LOCKOUT_FIRST * 2, delta=0.5)
        clk.t += LS.LOCKOUT_FIRST * 2 + 0.1
        # the right sequence works afterwards and resets the escalation
        self.assertEqual([sl.press(i, sec) for i in SEQ][-1], "ok")
        self.assertEqual(sl.lockouts, 0)


class WallpaperTest(unittest.TestCase):
    def test_builtin_tiles(self):
        t = LS.tiles(LS.load_wallpaper(""))
        self.assertEqual(len(t), 9)
        self.assertTrue(all((x.width(), x.height()) == (D.KEY_SIZE, D.KEY_SIZE) for x in t))
        jpegs = [to_jpeg(x) for x in t]
        self.assertTrue(all(len(j) <= D.MAX_SINGLE_JPEG for j in jpegs))
        self.assertGreater(len(set(jpegs)), 5)   # actually a picture, not one colour

    def test_user_picture_cropped_to_cover(self):
        img2 = QImage(1600, 900, QImage.Format.Format_RGB32)   # left half blue, right half red
        img2.fill(QColor("#0000ff"))
        p = QPainter(img2)
        p.fillRect(800, 0, 800, 900, QColor("#ff0000"))
        p.end()
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "w.png")
            img2.save(path)
            panel = LS.load_wallpaper(path)
        self.assertEqual((panel.width(), panel.height()), (480, 480))
        t = LS.tiles(panel)
        self.assertEqual(QColor(t[0].pixel(5, 5)).name(), "#0000ff")
        self.assertEqual(QColor(t[2].pixel(100, 5)).name(), "#ff0000")

    def test_missing_picture_falls_back(self):
        self.assertFalse(LS.load_wallpaper("/nonexistent/x.png").isNull())


class FakeDev:
    def __init__(self):
        self.images = {}
        self.levels = []

    def set_image(self, i, jpeg, force=False):
        self.images[i] = jpeg

    def set_brightness(self, *a, **k):
        self.levels.append(a)

    def flush(self, timeout=0):
        pass

    def close(self, blank_jpeg=None):
        pass


class EngineLockTest(unittest.TestCase):
    def setUp(self):
        cfg = C.normalize_config({"profiles": C.starter_profiles(), "default_profile": "home"})
        cfg["settings"]["unlock_sequence"] = LS.make_secret(SEQ)
        self.e = Engine(cfg, use_device=False)
        self.ran, self.unlocks = [], []
        self.e.runner.run = lambda a, ctx=None: self.ran.append(a)
        self.e.unlock = lambda: self.unlocks.append(1)

    def tearDown(self):
        self.e.shutdown()

    def tap(self, i):
        self.e._on_device_keys(frozenset({i}))
        self.e._on_device_keys(frozenset())

    def test_sequence_unlocks_and_runs_nothing(self):
        self.e.set_locked(True)
        self.assertEqual(self.e.unlock_mode(), "sequence")
        for i in [1, 1, 1, 1, 1]:
            self.tap(i)
        self.assertEqual(self.unlocks, [])
        self.assertEqual(self.e._lock_effect(3), "wrong")
        for i in SEQ:
            self.tap(i)
        self.assertEqual((self.unlocks, self.ran), ([1], []))

    def test_no_sequence_means_no_unlock(self):
        self.e.cfg["settings"]["unlock_sequence"] = {}
        self.assertEqual(self.e.unlock_mode(), "off")
        self.e.set_locked(True)
        for i in SEQ:
            self.tap(i)
        self.assertEqual(self.unlocks, [])

    def test_lock_view_pushes_tiles(self):
        dev = FakeDev()
        self.e.dev = dev
        self.e._apply_brightness = lambda p: dev.levels.append(p)
        self.e.set_locked(True)
        self.assertEqual(len(dev.images), 9)
        self.assertGreater(len(set(dev.images.values())), 5)
        self.assertEqual(dev.levels[-1], 40)
        self.e.cfg["settings"]["lock_view"] = "black"
        self.e.set_locked(False)
        self.e.set_locked(True)
        self.assertEqual(len(set(dev.images.values())), 1)
        self.assertEqual(dev.levels[-1], 1)
        self.e.dev = None

    def test_dim_and_first_press_only_wakes(self):
        self.e._apply_brightness = lambda p: None
        self.e.set_locked(True)
        self.e.last_lock_press -= 1000
        self.e._check_idle()
        self.assertTrue(self.e.lock_dimmed)
        self.tap(SEQ[0])                      # wakes, isn't counted
        self.assertFalse(self.e.lock_dimmed)
        for i in SEQ:
            self.tap(i)
        self.assertEqual(self.unlocks, [1])

    def test_capture_records_without_running(self):
        got = []
        self.e.capture = got.append
        for i in (3, 5):
            self.tap(i)
        self.e.capture = None
        self.assertEqual((got, self.ran), ([3, 5], []))

    def test_unlock_falls_back_to_password(self):
        from tessera import system
        e = Engine(self.e.cfg, use_device=False)
        e.cfg["settings"]["password_store"] = "file"
        calls = []
        e.runner.run_call = lambda fn, label: fn()
        e.runner.deliver_password = lambda where, target, store, recheck=None: calls.append((where, store))
        logind = mock.patch.object(LS, "unlock_session", side_effect=lambda: calls.append("logind"))
        # still locked after asking logind: type the password
        with logind, mock.patch.object(time, "sleep"), mock.patch.object(system, "screen_locked", return_value=True):
            e.unlock()
        self.assertEqual(calls, ["logind", ("lock", "file")])
        calls.clear()
        # logind did it: nothing typed
        with logind, mock.patch.object(time, "sleep"), mock.patch.object(system, "screen_locked", return_value=False):
            e.unlock()
        self.assertEqual(calls, ["logind"])
        e.shutdown()


if __name__ == "__main__":
    unittest.main()
