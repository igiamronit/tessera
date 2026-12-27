"""Keypad layer: gestures, LCD tiles, ownership decisions and the device bridge (with a fake keypad)."""

import os
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PyQt6.QtWidgets import QApplication  # noqa: E402

from detour.hw import device as D  # noqa: E402
from detour.hw import lcd as L  # noqa: E402
from detour.hw import link  # noqa: E402
from detour.hw.gestures import Gestures  # noqa: E402

APP = QApplication.instance() or QApplication([])


def kinds(events):
    return [e[0] for e in events]


class GestureTests(unittest.TestCase):
    def test_single_tap_waits_for_double_window(self):
        g = Gestures(260, 520)
        self.assertEqual(kinds(g.down(4, 0.0)), ["press"])
        self.assertEqual(kinds(g.up(4, 0.1)), ["release"])        # no tap yet
        self.assertEqual(g.tick(0.30), [])                         # still inside the window
        self.assertEqual(g.tick(0.37), [("tap", 4)])               # window passed

    def test_double_press_never_also_taps(self):
        g = Gestures(260, 520)
        g.down(1, 0.0)
        g.up(1, 0.08)
        g.down(1, 0.2)
        ev = g.up(1, 0.28)
        self.assertIn(("double", 1), ev)
        self.assertEqual(g.tick(1.0), [])

    def test_hold_fires_while_down_and_release_reports_nothing_more(self):
        g = Gestures(260, 520)
        g.down(2, 0.0)
        self.assertEqual(g.tick(0.4), [])
        self.assertEqual(g.tick(0.53), [("hold", 2)])
        self.assertEqual(kinds(g.up(2, 0.9)), ["release"])
        self.assertEqual(g.tick(2.0), [])

    def test_zero_double_window_makes_taps_immediate(self):
        g = Gestures(0, 520)
        g.down(0, 0.0)
        self.assertIn(("tap", 0), g.up(0, 0.05))

    def test_keys_are_independent(self):
        g = Gestures(260, 520)
        g.down(0, 0.0)
        g.down(8, 0.01)
        g.up(0, 0.05)
        g.up(8, 0.06)
        self.assertEqual(sorted(g.tick(0.5)), [("tap", 0), ("tap", 8)])

    def test_slow_second_press_is_two_taps(self):
        g = Gestures(260, 520)
        g.down(3, 0.0)
        g.up(3, 0.05)
        ev = g.down(3, 0.6)                 # no tick in between: the old tap is reported first
        self.assertEqual(ev[0], ("tap", 3))
        g.up(3, 0.65)
        self.assertEqual(g.tick(1.0), [("tap", 3)])


class LcdTests(unittest.TestCase):
    def test_key_geometry_matches_the_device(self):
        self.assertEqual(L.key_origin(0), (23, 6))
        self.assertEqual(L.key_origin(4), (23 + 158, 6 + 158))
        self.assertEqual(L.key_origin(8), (23 + 316, 6 + 316))
        for k in range(9):
            self.assertEqual(L.key_origin(k), D.key_origin(k))

    def _render(self, mode="values"):
        from detour.core import experiments as X
        from detour.ui.scene import KeypadGeom, paint_scene, session_frame
        sess = X.get("break_route").make_session()
        sess.run(episodes=30)
        f = session_frame(sess)
        r = L.LcdRenderer()
        geom = KeypadGeom(sess.world, L.ORIGIN[0], L.ORIGIN[1], L.KEY, L.PITCH, 0, 0, lcd=True)
        img = r.render(lambda p: paint_scene(p, geom, f, mode, 0.0))
        return r, img

    def test_tiles_are_single_packet_baseline_jpegs(self):
        for mode in ("world", "values", "q", "policy", "visits"):
            r, img = self._render(mode)
            self.assertEqual((img.width(), img.height()), (480, 480))
            tiles = r.tiles(img)
            self.assertEqual(len(tiles), 9)
            for k, data in tiles:
                self.assertLessEqual(len(data), D.MAX_SINGLE_JPEG, mode)
                self.assertEqual(data[:2], b"\xff\xd8")
                self.assertIn(b"\xff\xc0", data)           # SOF0: baseline
                self.assertNotIn(b"\xff\xc2", data)        # never progressive
                self.assertEqual(len(D.image_packets(k, data)), 1)

    def test_only_changed_tiles_are_resent(self):
        r, img = self._render()
        self.assertEqual(len(r.tiles(img)), 9)
        self.assertEqual(r.tiles(img), [])
        self.assertEqual(len(r.tiles(img, force=True)), 9)

    def test_flash_card_draws_and_expires(self):
        r, img = self._render()
        r.tiles(img)
        r.show_flash("EDIT", "#F4B04A", seconds=0.05)
        self.assertTrue(r.animating())
        _, img2 = self._render()
        from detour.ui.scene import KeypadGeom  # noqa: F401
        img3 = r.render(lambda p: None)
        changed = r.tiles(img3)
        self.assertTrue(changed)
        time.sleep(0.08)
        self.assertFalse(r.animating())

    def test_solid_jpeg(self):
        data = L.solid_jpeg("#000000")
        self.assertLess(len(data), D.MAX_SINGLE_JPEG)


class OwnershipTests(unittest.TestCase):
    def test_absent_keypad_never_asks_tessera(self):
        own = link.KeypadOwnership(lambda *_: None, lambda *_: None, lambda *_: None)
        with mock.patch.object(link, "probe", return_value=link.Probe(present=False, tessera=True,
                                                                      tessera_lends=True)), \
                mock.patch.object(link, "_call") as call:
            state, _ = own.acquire()
        self.assertEqual(state, "absent")
        call.assert_not_called()

    def test_old_tessera_is_left_alone(self):
        own = link.KeypadOwnership(lambda *_: None, lambda *_: None, lambda *_: None)
        pr = link.Probe(present=True, path="/dev/null", accessible=True, tessera=True, tessera_lends=False)
        with mock.patch.object(link, "probe", return_value=pr), mock.patch.object(link, "_call") as call, \
                mock.patch.object(D, "Keypad") as kp:
            state, text = own.acquire()
        self.assertEqual(state, "tessera_old")
        self.assertIn("Quit Tessera", text)
        call.assert_not_called()
        kp.assert_not_called()

    def test_lend_then_reclaim(self):
        own = link.KeypadOwnership(lambda *_: None, lambda *_: None, lambda *_: None)
        pr = link.Probe(present=True, path="/dev/null", accessible=True, tessera=True, tessera_lends=True,
                        tessera_status={"brightness": 40})
        calls = []

        def fake_call(iface, method, *args):
            calls.append(method)
            return ("ok", "")
        fake_dev = mock.MagicMock()
        with mock.patch.object(link, "probe", return_value=pr), mock.patch.object(link, "_call", fake_call), \
                mock.patch.object(link, "_tessera", return_value=object()), \
                mock.patch.object(link, "device_holders", return_value=[]), \
                mock.patch.object(D, "Keypad", return_value=fake_dev):
            state, _ = own.acquire()
            self.assertEqual(state, "connected")
            self.assertTrue(own.borrowed)
            fake_dev.set_brightness.assert_not_called()      # a borrowed keypad keeps Tessera's brightness
            own.release(b"blank")
        self.assertEqual(calls, ["Lend", "Reclaim"])
        fake_dev.close.assert_called_once_with(None)        # Tessera redraws; no blanking needed

    def test_locked_screen_is_respected(self):
        own = link.KeypadOwnership(lambda *_: None, lambda *_: None, lambda *_: None)
        pr = link.Probe(present=True, path="/dev/null", accessible=True, tessera=True, tessera_lends=True)
        with mock.patch.object(link, "probe", return_value=pr), \
                mock.patch.object(link, "_call", return_value=("locked", "")), \
                mock.patch.object(link, "_tessera", return_value=object()), \
                mock.patch.object(D, "Keypad") as kp:
            state, _ = own.acquire()
        self.assertEqual(state, "locked")
        self.assertFalse(own.borrowed)
        kp.assert_not_called()

    def test_other_holder_blocks_and_tessera_gets_it_back(self):
        own = link.KeypadOwnership(lambda *_: None, lambda *_: None, lambda *_: None)
        pr = link.Probe(present=True, path="/dev/null", accessible=True, tessera=True, tessera_lends=True)
        calls = []
        with mock.patch.object(link, "probe", return_value=pr), \
                mock.patch.object(link, "_call", lambda i, m, *a: (calls.append(m), ("ok", ""))[1]), \
                mock.patch.object(link, "_tessera", return_value=object()), \
                mock.patch.object(link, "device_holders", return_value=[(1234, "Whack-a-mole")]), \
                mock.patch.object(D, "Keypad") as kp:
            state, text = own.acquire()
        self.assertEqual(state, "busy")
        self.assertIn("Whack-a-mole", text)
        self.assertEqual(calls, ["Lend", "Reclaim"])
        kp.assert_not_called()

    def test_without_tessera_keys_are_blanked_on_release(self):
        own = link.KeypadOwnership(lambda *_: None, lambda *_: None, lambda *_: None)
        pr = link.Probe(present=True, path="/dev/null", accessible=True)
        fake_dev = mock.MagicMock()
        with mock.patch.object(link, "probe", return_value=pr), mock.patch.object(D, "Keypad", return_value=fake_dev):
            self.assertEqual(own.acquire()[0], "connected")
            own.release(b"blank")
        fake_dev.close.assert_called_once_with(b"blank")


class FakeKeypad:
    """Stands in for detour.hw.device.Keypad: records images, can simulate presses and unplugging."""
    instances = []

    def __init__(self, path, on_keys, on_page, on_lost):
        self.on_keys, self.on_page, self.on_lost = on_keys, on_page, on_lost
        self.images = {}
        self.closed = False
        FakeKeypad.instances.append(self)

    def divert_page_buttons(self, on):
        pass

    def set_brightness(self, v):
        pass

    def pending_images(self):
        return 0

    def set_image(self, k, data, force=False):
        self.images[k] = data

    def close(self, blank=None):
        self.closed = True

    def press(self, keys):
        threading.Thread(target=self.on_keys, args=(frozenset(keys),)).start()

    def unplug(self):
        threading.Thread(target=self.on_lost, args=("unplugged",)).start()


def make_window():
    from detour.core import experiments as X
    from detour.ui import theme as T
    from detour.ui.controller import Controller
    from detour.ui.main_window import MainWindow
    from detour.ui.settings import Settings
    T.load_fonts()
    tmp = Path(os.environ.get("DETOUR_TEST_TMP", "/tmp")) / f"detour-test-{os.getpid()}.json"
    st = Settings(tmp)
    st.data["first_run_done"] = True
    sess = X.get("break_route").make_session()
    ctl = Controller(sess)
    win = MainWindow(ctl, st, simulate=False)
    return win, ctl


def spin(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        APP.processEvents()
        time.sleep(0.005)


class _BridgeBase(unittest.TestCase):
    def setUp(self):
        FakeKeypad.instances = []
        pr = link.Probe(present=True, path="/dev/fake", accessible=True)
        self.patches = [mock.patch.object(link, "probe", return_value=pr),
                        mock.patch.object(D, "Keypad", FakeKeypad),
                        mock.patch.object(link, "screen_locked", return_value=False),
                        mock.patch.object(D, "find_hidraw", return_value="/dev/fake")]
        for p in self.patches:
            p.start()
        from detour.ui.wiring import wire
        self.win, self.ctl = make_window()
        wire(self.win, self.win.settings, simulate=False)

    def tearDown(self):
        self.win.device.shutdown()
        self.win.close()
        for p in self.patches:
            p.stop()


class BridgeTests(_BridgeBase):
    def test_connect_draws_all_nine_keys(self):
        dev = self.win.device
        self.assertTrue(dev.connect_keypad(quiet=True))
        spin(0.2)
        fk = FakeKeypad.instances[-1]
        self.assertEqual(sorted(fk.images), list(range(9)))
        self.assertTrue(all(len(v) <= D.MAX_SINGLE_JPEG for v in fk.images.values()))
        self.assertEqual(dev.state, "connected")

    def test_physical_tap_places_a_wall_after_the_double_window(self):
        dev = self.win.device
        dev.connect_keypad(quiet=True)
        fk = FakeKeypad.instances[-1]
        w = self.ctl.session.world
        self.assertEqual(w.kind(1), "floor")
        fk.press({1})
        spin(0.05)
        fk.press(set())
        spin(0.05)
        self.assertEqual(self.ctl.session.world.kind(1), "floor")     # not before the double window
        spin(0.45)
        self.assertEqual(self.ctl.session.world.kind(1), "wall")

    def test_unplug_falls_back_to_simulator_and_keeps_learning(self):
        dev = self.win.device
        dev.connect_keypad(quiet=True)
        self.ctl.session.run(episodes=5)
        ep = self.ctl.session.episode
        FakeKeypad.instances[-1].unplug()
        spin(0.2)
        self.assertFalse(dev.connected)
        self.assertEqual(dev.state, "absent")
        self.assertEqual(self.ctl.session.episode, ep)              # nothing lost
        dev._poll()                                                  # keypad back: offer to reconnect
        self.assertEqual(dev.state, "returned")
        self.assertTrue(dev.connect_keypad(quiet=True))

    def test_screen_lock_releases_and_unlock_restores(self):
        dev = self.win.device
        dev.connect_keypad(quiet=True)
        first = FakeKeypad.instances[-1]
        self.win.ctl.play()
        dev._on_lock(True)
        self.assertTrue(first.closed)
        self.assertFalse(dev.connected)
        self.assertFalse(self.win.ctl.playing)          # nobody is watching: animated play pauses
        dev._on_lock(False)
        spin(1.5)
        self.assertTrue(dev.connected)
        self.assertIsNot(FakeKeypad.instances[-1], first)

    def test_disconnect_is_clean(self):
        dev = self.win.device
        dev.connect_keypad(quiet=True)
        dev.toggle()
        self.assertTrue(FakeKeypad.instances[-1].closed)
        self.assertEqual(dev.state, "simulator")
        self.assertFalse(dev.wanted)


class PacingTests(unittest.TestCase):
    """The panel takes an image in ~2 ms but needs ~30 ms to draw it, and refuses images sent meanwhile."""

    def make_panel(self, busy=0.03):
        kp = D.Keypad.__new__(D.Keypad)
        kp._init_state()
        state = {"ready": 0.0, "refused": 0, "accepted": 0}

        def write(data):
            if data[0] != D.REPORT_VENDOR_OUT:
                return
            now = time.monotonic()
            if now < state["ready"]:
                state["refused"] += 1
                ack = (0xFB, 0x00)
            else:
                state["accepted"] += 1
                state["ready"] = now + busy
                ack = D.ACK_ACCEPTED
            with kp._ack_cv:
                kp._acks.append(ack)
                kp._ack_cv.notify_all()
        kp._write = write
        return kp, state

    def test_images_are_spaced_so_the_panel_never_refuses(self):
        kp, state = self.make_panel()
        jpeg = L.solid_jpeg("#203040")
        t0 = time.monotonic()
        for i in range(10):
            kp._send(D.image_packets(i % 9, jpeg), i % 9, "key")
        took = time.monotonic() - t0
        self.assertEqual(state["refused"], 0)
        self.assertEqual(state["accepted"], 10)
        self.assertGreaterEqual(took, 9 * 0.03)
        self.assertLess(took, 10 * D.PANEL_GAP_MAX)

    def test_a_slower_panel_widens_the_gap(self):
        kp, state = self.make_panel(busy=0.04)
        jpeg = L.solid_jpeg("#203040")
        for i in range(12):
            kp._send(D.image_packets(4, jpeg), 4, "key")
        self.assertEqual(state["accepted"], 12)
        self.assertGreater(kp.panel_gap, D.PANEL_GAP)
        self.assertLessEqual(kp.panel_gap, D.PANEL_GAP_MAX)


class KeypadPaceTests(_BridgeBase):
    def test_connected_keypad_caps_animated_speed_only(self):
        from detour.ui.controller import SPEEDS
        dev, ctl = self.win.device, self.ctl
        ctl.set_speed(SPEEDS.index(8))
        self.assertEqual(ctl.speed, 8)
        dev.connect_keypad(quiet=True)
        self.assertEqual(ctl.speed, 2.5)
        self.assertTrue(ctl.capped)
        ctl.set_speed(SPEEDS.index(60))                   # fast training is never slowed
        self.assertEqual(ctl.speed, 60)
        self.assertFalse(ctl.capped)
        ctl.set_speed(SPEEDS.index(1))                    # slower than the cap: untouched
        self.assertEqual(ctl.speed, 1)
        ctl.set_speed(SPEEDS.index(8))
        dev.toggle()                                      # disconnect lifts the cap
        self.assertEqual(ctl.speed, 8)

    def test_no_limit_setting(self):
        from detour.ui.controller import SPEEDS
        self.win.settings.set("keypad_pace", "0")
        self.ctl.set_speed(SPEEDS.index(8))
        self.win.device.connect_keypad(quiet=True)
        self.assertEqual(self.ctl.speed, 8)

    def test_dot_keys(self):
        dev = self.win.device
        dev.viewport = (0, 0)
        pose = None
        self.assertEqual(dev._hot_keys((1.0, 0.0, pose), "world"), {3})
        self.assertEqual(dev._hot_keys((1.0, 0.2, pose), "world"), {3})
        self.assertEqual(dev._hot_keys((1.0, 0.5, pose), "world"), {3, 4})
        self.assertEqual(dev._hot_keys((1.0, 0.9, pose), "world"), {4})
        self.assertEqual(dev._hot_keys((5.0, 5.0, pose), "world"), set())

    def test_while_moving_dot_keys_go_first_and_one_other(self):
        dev, ctl = self.win.device, self.ctl
        dev.connect_keypad(quiet=True)
        spin(0.1)
        fk = FakeKeypad.instances[-1]
        sent = []
        fk.set_image = lambda k, data, force=False: sent.append(k)
        dev.lcd.flash = None
        dev._hot_prev, dev._hot_until = set(), {}
        tile = L.QImage(L.KEY, L.KEY, L.QImage.Format.Format_RGB32)
        ctl.playing = True
        with mock.patch.object(dev.lcd, "changed", return_value={k: tile for k in range(9)}), \
                mock.patch.object(ctl.anim, "agent", return_value=(0.0, 0.0, ctl.anim.agent()[2])), \
                mock.patch.object(dev, "_scene_key", return_value=object()):
            dev._last_frame = 0.0
            dev._tick()
        ctl.playing = False
        self.assertEqual(sent[0], 0)                      # DOT's key first
        self.assertEqual(len(sent), 2)                    # plus one other key, not all nine


class MappingTests(unittest.TestCase):
    def setUp(self):
        from detour.ui.keypad_logic import KeypadLogic
        self.win, self.ctl = make_window()
        self.logic = KeypadLogic(self.ctl, lambda k: k, double_ms=0, hold_ms=500)

    def tearDown(self):
        self.win.close()

    def test_train_tap_toggles_wall(self):
        self.logic.key(1, True)
        self.logic.key(1, False)
        self.assertEqual(self.ctl.session.world.kind(1), "wall")
        self.logic.key(1, True)
        self.logic.key(1, False)
        self.assertEqual(self.ctl.session.world.kind(1), "floor")

    def test_inspect_mode_never_edits(self):
        self.logic.set_mode("inspect")
        sig = self.ctl.session.world.signature()
        for k in range(9):
            self.logic.key(k, True)
            self.logic.key(k, False)
        self.assertEqual(self.ctl.session.world.signature(), sig)

    def test_edit_lock_turns_presses_into_inspection(self):
        self.ctl.edit_locked = True
        sig = self.ctl.session.world.signature()
        self.logic.key(0, True)
        self.logic.key(0, False)
        self.assertEqual(self.ctl.session.world.signature(), sig)
        self.assertEqual(self.ctl.selected, 0)

    def test_hold_left_page_cycles_mode(self):
        self.assertEqual(self.logic.mode, "train")
        self.logic.pages_held({"left"})
        self.logic.page.keys["left"].down_t -= 1.0       # pretend it has been held a second
        self.logic._tick()
        self.logic.pages_held(set())
        self.assertEqual(self.logic.mode, "edit")

    def test_alt_mapping_tap_inspects(self):
        self.logic.mapping = "alt"
        sig = self.ctl.session.world.signature()
        self.logic.key(0, True)
        self.logic.key(0, False)
        self.assertEqual(self.ctl.session.world.signature(), sig)

    def test_start_cell_cannot_become_wall(self):
        start = self.ctl.session.world.start
        self.logic.key(start, True)
        self.logic.key(start, False)
        self.assertNotEqual(self.ctl.session.world.kind(start), "wall")


class IdleTests(unittest.TestCase):
    """Low idle CPU: nothing should keep a fast timer running when nothing happens."""

    def test_gestures_report_pending(self):
        g = Gestures(260, 520)
        self.assertFalse(g.pending())
        g.down(2, 0.0)
        self.assertTrue(g.pending())
        g.up(2, 0.05)
        self.assertTrue(g.pending())                 # tap waits for the double window
        g.tick(0.5)
        self.assertFalse(g.pending())

    def test_gesture_timer_runs_only_while_undecided(self):
        from detour.core import experiments as X
        from detour.ui.controller import Controller
        from detour.ui.main_window import MainWindow
        from detour.ui.settings import Settings
        st = Settings(Path(os.environ.get("DETOUR_TEST_TMP", "/tmp")) / f"detour-idle-{os.getpid()}.json")
        st.data["first_run_done"] = True
        from detour.ui.wiring import wire
        win = MainWindow(Controller(X.get("break_route").make_session()), st, simulate=True)
        wire(win, st, simulate=True)
        logic = win.logic
        self.assertFalse(logic.timer.isActive())
        logic.key(4, True)
        self.assertTrue(logic.timer.isActive())
        logic.key(4, False)
        spin(0.45)
        self.assertFalse(logic.timer.isActive())
        win.close()

    def test_sleeping_dot_is_not_busy(self):
        from detour.ui.anim import Animator
        from detour.core.world import World
        a = Animator()
        a.place(World.parse("S . G"), 0)
        a.last_event_t = -100.0
        for _ in range(400):
            a.update(0.05, True)
        self.assertEqual(a.mood, "sleep")
        self.assertFalse(a.busy())
        a.t = a.last_event_t + 200                   # deep sleep: no new z's
        a.particles.clear()
        for _ in range(200):
            a.update(0.05, True)
        self.assertFalse(a.particles)


if __name__ == "__main__":
    unittest.main()
