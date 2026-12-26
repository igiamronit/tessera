"""Midnight Study using simulated time, input and OS notifications."""

import os
import unittest
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from tessera import config, lockscreen, study
from tessera.engine import Engine
from tessera.gui.dialogs import SettingsDialog
from tessera.gui.horizon_preview import HorizonPreview
from tests.test_horizon import Display
from tests.test_lockscreen import Clock

app = QApplication.instance() or QApplication([])


class StudyTest(unittest.TestCase):
    def setUp(self):
        cfg = config.normalize_config({"profiles": [{"id": "demo", "pages": [config.blank_page("Demo")]}]})
        cfg["settings"].update(lock_animation="study", unlock_sequence=lockscreen.make_secret([1]*4))
        self.e = Engine(cfg, use_device=False)
        self.addCleanup(self.e.shutdown)
        self.clock = Clock()
        self.e._animation_time = self.e.lock_seq.clock = self.clock
        self.e.unlock = Mock()
        self.dev = self.e.dev = Display()
        self.e.set_locked(True)
        self.base = self.dev.images.copy()

    def step(self, seconds):
        self.clock.t += seconds
        self.e._scene_frame()

    def tap(self, i):
        self.e._on_device_keys({i})
        self.e._on_device_keys(set())

    def test_all_nine_directions_and_return_to_work(self):
        faces = set()
        for i in range(9):
            self.tap(i)
            self.step(.18)
            faces.add(self.dev.images[4])
            self.assertEqual([key for key in self.base if self.base[key] != self.dev.images[key]], [4])
            self.step(1)
            self.assertEqual(self.dev.images, self.base)
        self.assertEqual(len(faces), 9)
        self.e.unlock.assert_not_called()

    def test_idle_writes_then_blinks_and_stops_when_dimmed(self):
        self.e.last_lock_press -= 4
        self.e._tick_n = 8
        self.e._on_tick()
        self.step(.3)
        self.assertNotEqual(self.base[6], self.dev.images[6])
        self.assertEqual(self.base[4], self.dev.images[4])
        self.step(.2)
        self.assertNotEqual(self.base[4], self.dev.images[4])
        self.e.last_lock_press -= 130
        self.e._check_idle()
        self.assertIsNone(self.e._lock_scene)
        self.tap(1)
        self.assertFalse(self.e.lock_seq.buf)

    def test_wave_requires_os_confirmation_and_ends_on_latest_layout(self):
        for _ in range(4):
            self.tap(1)
        self.e.unlock.assert_called_once_with()
        self.step(.43)
        self.assertEqual(self.base[5], self.dev.images[5])
        self.e.set_locked(False)
        self.step(.5)
        wave = self.dev.images[5]
        self.assertNotEqual(wave, self.base[5])
        self.step(.22)
        self.assertNotEqual(wave, self.dev.images[5])
        self.e.faces[3] = {"label": "New"}
        self.step(1)
        self.assertEqual(self.dev.images[3], self.e._jpeg(self.e.faces[3]))
        self.assertFalse(self.e._lock_scene_timer.isActive())

    def test_password_unlock_and_relock_or_disconnect_mid_wave(self):
        self.e.set_locked(False)
        self.step(.58)
        self.assertNotEqual(self.base[5], self.dev.images[5])
        self.e.set_locked(True)
        self.step(.1)
        self.assertEqual(self.base, self.dev.images)
        self.e.set_locked(False)
        self.step(.5)
        self.e._on_lost("test")
        self.assertFalse(self.e._lock_scene_timer.isActive())
        self.e.unlock.assert_not_called()

    def test_style_preserves_wallpaper_and_preview_is_local(self):
        settings = dict(self.e.cfg["settings"], lock_wallpaper="my-wallpaper.png")
        dialog = SettingsDialog(settings)
        self.assertTrue(dialog.preview_button.isEnabled())
        self.assertEqual(dialog.values()["lock_wallpaper"], settings["lock_wallpaper"])
        demo = HorizonPreview("", style="study")
        self.assertIsInstance(demo.scene, study.Study)
        demo.tap(3)
        demo.play("ok")
        self.assertEqual(demo.demo[-1][-1], "bye")
        demo.reject()
        self.assertFalse(demo.timer.isActive())
        self.e.unlock.assert_not_called()
