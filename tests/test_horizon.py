"""Synthetic input only. Never open a device, load settings or ask logind to unlock."""

import os
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtGui import QImage
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from tessera import config as C, device as D, horizon as H, lockscreen as LS, render
from tessera.engine import Engine
from tessera.gui.dialogs import SettingsDialog
from tessera.gui.horizon_preview import HorizonPreview, TOP
from tests.test_device_queue import FakeKeypad
from tests.test_lockscreen import Clock, FakeDev

app = QApplication.instance() or QApplication([])


class RendererTest(unittest.TestCase):
    def setUp(self):
        self.panel = LS.builtin_art()
        self.scene = H.EventHorizon(self.panel)

    def test_physical_spacing_and_overlap(self):
        self.assertEqual((H.ORIGIN.x(), H.ORIGIN.y()), (240, 223))
        self.scene.press(0, 1, "progress", 0)
        self.scene.press(8, 2, "progress", .06)
        frame = LS.tiles(self.scene.render(.11))
        base = LS.tiles(self.panel)
        changed = {i for i in range(9) if frame[i] != base[i]}
        self.assertEqual(changed, {0, 4, 8})
        self.scene.render(.5)
        self.assertFalse(self.scene.launches)

    def test_centre_and_charged_hold(self):
        self.scene.press(4, 1, "progress", 0)
        early = LS.tiles(self.scene.render(.09))[4]
        late = LS.tiles(self.scene.render(.20))[4]
        self.assertNotEqual(early, late)
        held = self.scene.render(.5)
        self.assertEqual(self.scene.render(4), held)
        self.assertEqual(self.scene.delay(4), 1000)
        self.scene.press(4, 2, "progress", 4)
        self.assertNotEqual(held, self.scene.render(4.5))
        fading = self.scene.render(4 + LS.RESET_AFTER + H.FADE/2)
        self.assertNotEqual(fading, self.panel)
        self.assertEqual(self.scene.render(10), self.panel)
        self.assertIsNone(self.scene.delay(10))

    def test_wave_order_and_jpeg_budget(self):
        layout = QImage(self.panel.size(), self.panel.format())
        layout.fill(Qt.GlobalColor.black)
        for outcome in ("ok", "wrong"):
            self.scene.press(3, 6, outcome, 0)
            # The expanding front hits side keys before corner keys.
            wave = LS.tiles(self.scene.render(.45, layout))
            self.assertNotEqual(wave[1], LS.tiles(self.panel)[1])
            self.assertEqual(wave[0], LS.tiles(self.panel)[0])
            for n in range(15, 25):
                for tile in LS.tiles(self.scene.render(n/30, layout)):
                    data = render.to_jpeg(tile)
                    self.assertTrue(0 < len(data) <= D.MAX_SINGLE_JPEG)
                    self.assertEqual(QImage.fromData(data).size(), tile.size())
            self.assertEqual(self.scene.render(1, layout), layout if outcome == "ok" else self.panel)


class Display(FakeDev):
    backlog = 0

    def pending_images(self):
        return self.backlog


class PlaybackTest(unittest.TestCase):
    def setUp(self):
        cfg = C.normalize_config({"profiles": [{"id": "demo", "pages": [C.blank_page("Demo")]}]})
        cfg["settings"].update(lock_animation="horizon", unlock_sequence=LS.make_secret([1]*4))
        self.e = Engine(cfg, use_device=False)
        self.addCleanup(self.e.shutdown)
        self.clock = Clock()
        self.e._animation_time = self.e.lock_seq.clock = self.clock
        self.e.unlock = mock.Mock()
        self.dev = self.e.dev = Display()
        self.e.set_locked(True)
        self.base = self.dev.images.copy()

    def tap(self, i):
        self.e._on_device_keys({i})
        self.e._on_device_keys(set())

    def step(self, seconds=0):
        self.clock.t += seconds
        self.e._scene_frame()

    def test_rapid_success_refresh_and_handoff(self):
        for _ in range(4):
            self.tap(1)
        self.e.unlock.assert_called_once_with()
        self.assertEqual(self.dev.images, self.base)  # before even the first rendered frame
        self.step(.1)
        self.assertIsNone(self.e._reveal)
        self.e.set_locked(False)
        self.assertFalse(self.e.locked)
        self.step(.44)
        flash = self.dev.images.copy()
        self.assertNotEqual(flash, self.base)
        self.e.refresh()
        self.e.redraw()
        self.assertEqual(self.dev.images, flash)
        self.e.faces[1] = {"label": "Changed"}
        self.step(.3)
        self.assertFalse(self.e._lock_scene_timer.isActive())
        self.assertEqual(self.dev.images[1], self.e._jpeg(self.e.faces[1]))
        self.assertIsNone(self.e._lock_scene)

    def test_partial_feedback_is_independent_of_secret(self):
        self.tap(1)
        self.step(.13)
        matching = self.dev.images.copy()
        self.e.set_locked(False)
        self.e.set_locked(True)
        self.e.cfg["settings"]["unlock_sequence"] = LS.make_secret([2]*4)
        self.tap(1)
        self.step(.13)
        self.assertEqual(self.dev.images, matching)
        self.e.unlock.assert_not_called()

    def test_cold_layout_and_input_during_reveal(self):
        for _ in range(4):
            self.tap(1)
        self.e.set_locked(False)
        self.e._jpeg_cache.clear()
        with mock.patch.object(render, "face_jpeg") as load:
            self.step(.52)
            load.assert_not_called()
        self.tap(3)
        self.assertFalse(self.e._lock_scene_timer.isActive())
        self.assertEqual(self.dev.images, {i: self.e._jpeg(f) for i, f in enumerate(self.e.faces)})

    def test_qt_timer_and_unchanged_frames(self):
        with mock.patch.object(self.dev, "set_image", wraps=self.dev.set_image) as send:
            self.tap(0)
            QTest.qWait(30)
            self.assertEqual({call.args[0] for call in send.call_args_list}, {0, 4})
            send.reset_mock()
            self.step()
            self.e.refresh()
            send.assert_not_called()

    def test_unconfirmed_success_does_not_show_layout(self):
        for _ in range(4):
            self.tap(1)
        self.step(.64)
        self.assertIsNone(self.e._reveal)
        self.step(.20)
        self.assertTrue(self.e.locked)
        self.assertEqual(self.dev.images, self.base)

    def test_failed_attempt_lockout_and_ignored_presses(self):
        for _ in range(4):
            self.tap(0)
        self.assertEqual(self.e.lock_seq.fails, 1)
        self.step(.46)
        colour = QImage.fromData(self.dev.images[4]).pixelColor(59, 59)
        self.assertGreater(colour.red(), colour.blue())
        self.step(.41)
        self.assertEqual(self.dev.images, self.base)
        self.e.lock_seq.fails = LS.MAX_FAILS - 1
        for _ in range(4):
            self.tap(0)
        self.step(1)
        self.assertGreater(self.e.lock_seq.lockout_left(), 0)
        self.assertNotEqual(self.dev.images, self.base)
        self.tap(1)
        self.assertFalse(self.e._lock_scene_timer.isActive())
        self.assertFalse(self.e.lock_seq.buf)
        self.e.unlock.assert_not_called()

    def test_timeout_and_delayed_frames(self):
        self.tap(2)
        self.dev.backlog = 5
        self.step(.1)
        self.assertEqual(self.dev.images, self.base)
        self.dev.backlog = 0
        self.step(.4)
        self.assertNotEqual(self.dev.images[4], self.base[4])
        self.assertGreater(self.e._lock_scene_timer.interval(), 4000)
        self.step(LS.RESET_AFTER)
        self.assertEqual(self.dev.images, self.base)
        self.tap(1)
        self.assertEqual(self.e._lock_scene.count, 1)
        self.clock.t += 100  # resume after a missed deadline
        self.e._on_tick()
        self.assertIsNone(self.e._lock_scene)

    def test_disconnect_reconnect_and_shutdown(self):
        self.tap(2)
        self.step(.09)
        self.e._on_lost("test")
        self.assertFalse(self.e._lock_scene_timer.isActive())
        replacement = self.e.dev = Display()
        self.e.refresh()
        self.step(.1)
        self.assertEqual(replacement.images, self.base)
        self.tap(0)
        self.e.shutdown()
        self.assertFalse(self.e._lock_scene_timer.isActive())
        self.assertIsNone(self.e._lock_scene)

    def test_external_unlock_relock_and_config_change(self):
        self.tap(3)
        self.step(.11)
        self.e.set_locked(False)
        self.assertIsNone(self.e._lock_scene)
        self.e.set_locked(True)
        for _ in range(4):
            self.tap(1)
        self.e.set_locked(False)
        self.step(.52)
        self.e.set_locked(True)
        self.step(.1)
        self.assertEqual(self.dev.images, self.base)
        self.tap(1)
        self.e.cfg["settings"]["lock_animation"] = "classic"
        self.e.set_config(self.e.cfg)
        self.assertIsNone(self.e._lock_scene)
        self.tap(3)
        self.assertEqual(self.e._lock_effect(3), "press")

    def test_render_failure_does_not_block_unlock(self):
        for _ in range(4):
            self.tap(1)
        with mock.patch.object(H.EventHorizon, "render", side_effect=RuntimeError):
            self.step(.1)
        self.e.unlock.assert_called_once_with()
        self.assertEqual(self.dev.images, self.base)
        self.assertFalse(self.e._lock_scene_timer.isActive())

    def test_black_password_and_dim(self):
        self.e.last_lock_press -= 130
        self.e._check_idle()
        self.tap(3)
        self.assertFalse(self.e.lock_seq.buf)
        self.e.cfg["settings"]["lock_view"] = "black"
        self.tap(3)
        self.assertIsNone(self.e._lock_scene)
        self.assertEqual(len(set(self.dev.images.values())), 1)
        self.e.cfg["settings"].update(unlock_mode="key", password_store="file", lock_view="wallpaper")
        with mock.patch.object(self.e, "password_key") as password:
            self.tap(4)
            password.assert_called_once_with()
        self.assertIsNone(self.e._lock_scene)

    def test_slow_ack_queue_ends_on_normal_layout(self):
        kp = FakeKeypad(ack_delay=.009)
        kp.set_brightness = lambda _: None
        self.e.dev = kp
        try:
            for _ in range(4):
                self.tap(1)
            self.e.set_locked(False)
            self.step(.55)
            self.assertGreater(kp.pending_images(), 0)
            self.step(.4)
            kp.flush()
            self.assertEqual(kp.shown, [self.e._jpeg(f) for f in self.e.faces])
            self.assertEqual(kp.pending_images(), 0)
        finally:
            self.e.dev = None
            kp.stop()


class SettingsTest(unittest.TestCase):
    def test_default_round_trip_and_local_preview(self):
        dialog = SettingsDialog(C.DEFAULT_SETTINGS)
        self.assertEqual(dialog.values()["lock_animation"], "classic")
        dialog.lock_animation.setCurrentIndex(dialog.lock_animation.findData("horizon"))
        self.assertTrue(dialog.preview_button.isEnabled())
        cfg = C.normalize_config({"settings": dialog.values()})
        self.assertEqual(cfg["settings"]["lock_animation"], "horizon")
        with mock.patch.object(LS.SequenceLock, "press") as press, mock.patch.object(LS, "unlock_session") as unlock:
            preview = HorizonPreview("")
            preview.show()
            QTest.mouseClick(preview.pad, Qt.MouseButton.LeftButton, pos=QPoint(82, 65+TOP))
            QTest.mouseClick(preview.pad, Qt.MouseButton.LeftButton, pos=QPoint(160, 65+TOP))
            self.assertEqual(preview.scene.count, 1)
            preview.play("ok")
            self.assertTrue(preview.timer.isActive())
            preview.close()
            self.assertFalse(preview.timer.isActive())
            press.assert_not_called()
            unlock.assert_not_called()
