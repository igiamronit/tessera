"""Engine tests with a fake keypad (no hardware, offscreen Qt)."""

import os
import sys
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402

app = QApplication.instance() or QApplication(sys.argv)

from tessera import config as C  # noqa: E402
from tessera import device as D  # noqa: E402
from tessera.engine import Engine, profile_matches  # noqa: E402


class FakeKeypad:
    firmware = "fake"

    def __init__(self):
        self.images = {}
        self.brightness = []
        self.writes = 0

    def set_image(self, i, jpeg, force=False):
        if force or self.images.get(i) != jpeg:
            self.writes += 1
        self.images[i] = jpeg

    def set_brightness(self, p):
        self.brightness.append(p)

    def close(self, blank_jpeg=None):
        pass


def key(label, press=None, **kw):
    return C.make_key(label, "", "#333333", press, **kw)


def folder_page():
    p = C.blank_page("F", folder=True)
    p["keys"][1] = key("x", act("x"))
    return p


def act(name):
    return C.action("command", command=name)


class EngineTests(unittest.TestCase):
    def setUp(self):
        cfg = C.normalize_config({"profiles": [
            {"id": "d", "name": "Default", "pages": [
                {"name": "P1", "keys": [
                    key("a", act("a")),
                    key("b", act("b"), hold=act("b-hold")),
                    key("c", act("c"), double=act("c-double")),
                    key("t", act("on"), toggle=True, press_off=act("off")),
                    key("f", folder=folder_page()),
                    key("r", act("r"), repeat=True),
                    key("timer", live={"type": "timer", "minutes": 1}),
                ]},
                {"name": "P2", "keys": [key("p2", act("p2"))]},
            ], "combos": [{"keys": [0, 2], "action": act("combo")}]},
            {"id": "code", "name": "Code", "match": {"windows": ["code"]},
             "pages": [{"name": "C", "keys": [key("code", act("code"))]}]},
            {"id": "claude", "name": "Claude", "match": {"windows": ["konsole"], "title": "claude"},
             "pages": [{"name": "Cl", "keys": [key("cl")]}]},
        ], "default_profile": "d"})
        cfg["settings"]["notify_connect"] = False
        self.e = Engine(cfg, use_device=False)
        self.e.dev = FakeKeypad()
        self.ran = []
        orig = self.e.runner.run

        def run(a, ctx=None):
            if a.get("type") == "command":
                self.ran.append(a["command"])
            else:
                orig(a, ctx)
        self.e.runner.run = run

    def tearDown(self):
        self.e.shutdown()

    def tap(self, *idx, hold_ms=0):
        self.e._on_device_keys(frozenset(idx))
        if hold_ms:
            QTest.qWait(hold_ms)
        self.e._on_device_keys(frozenset())

    def test_plain_press_runs_on_down(self):
        self.e.virtual_press(5, True)      # repeat key: fires on down
        self.assertEqual(self.ran, ["r"])
        self.e.virtual_press(5, False)

    def test_combo_member_runs_on_release(self):
        self.e._on_device_keys(frozenset({0}))
        self.assertEqual(self.ran, [])
        self.e._on_device_keys(frozenset())
        self.assertEqual(self.ran, ["a"])

    def test_hold(self):
        self.tap(1, hold_ms=600)
        self.assertEqual(self.ran, ["b-hold"])
        self.tap(1)
        self.assertEqual(self.ran, ["b-hold", "b"])

    def test_double(self):
        self.tap(2)
        QTest.qWait(60)
        self.tap(2)
        QTest.qWait(400)
        self.assertEqual(self.ran, ["c-double"])
        self.tap(2)
        QTest.qWait(400)
        self.assertEqual(self.ran, ["c-double", "c"])

    def test_toggle(self):
        self.tap(3)
        self.tap(3)
        self.tap(3)
        self.assertEqual(self.ran, ["on", "off", "on"])

    def test_folder_and_back(self):
        self.tap(4)
        self.assertEqual(self.e.visible_keys()[1]["label"], "x")   # Back key is at 0
        self.tap(1)
        self.assertEqual(self.ran, ["x"])
        self.tap(0)   # Back
        self.assertEqual(self.e.visible_keys()[0]["label"], "a")

    def test_repeat(self):
        self.e._on_device_keys(frozenset({5}))
        QTest.qWait(700)
        self.e._on_device_keys(frozenset())
        self.assertGreaterEqual(self.ran.count("r"), 3)

    def test_combo(self):
        self.e._on_device_keys(frozenset({0}))   # 'a' is in a combo: waits for release
        self.e._on_device_keys(frozenset({0, 2}))
        self.e._on_device_keys(frozenset())
        QTest.qWait(400)
        self.assertEqual(self.ran, ["combo"])

    def test_release_in_same_report_as_combo_stops_repeat(self):
        self.e._on_device_keys(frozenset({5, 0}))      # repeat key 'r' + 'a'
        self.e._on_device_keys(frozenset({0, 2}))      # 'r' released, combo completes
        n = self.ran.count("r")
        QTest.qWait(700)
        self.e._on_device_keys(frozenset())
        self.assertEqual(self.ran.count("r"), n)       # repeat stopped
        self.assertIn("combo", self.ran)
        self.assertNotIn(5, self.e.press)

    def test_release_uses_pressed_key_after_page_change(self):
        self.e._on_device_keys(frozenset({0}))        # 'a' waits for release (combo member)
        self.e.page_button("right", True)
        self.e.page_button("right", False)
        QTest.qWait(50)
        self.e._on_device_keys(frozenset())
        self.assertEqual(self.ran, ["a"])             # not 'p2'

    def test_page_buttons(self):
        self.e._on_page_buttons(frozenset({D.CID_PAGE_RIGHT}))
        self.e._on_page_buttons(frozenset())
        QTest.qWait(50)
        self.assertEqual(self.e.visible_keys()[0]["label"], "p2")
        self.e.page_button("left", True)
        self.e.page_button("left", False)
        QTest.qWait(50)
        self.assertEqual(self.e.visible_keys()[0]["label"], "a")

    def test_profile_matching(self):
        self.e.on_active_window("code_code", "x - Visual Studio Code", "code_code")
        self.assertEqual(self.e.profile()["name"], "Code")
        self.e.on_active_window("org.kde.konsole", "claude ~ project", "org.kde.konsole")
        self.assertEqual(self.e.profile()["name"], "Claude")
        self.e.on_active_window("org.kde.konsole", "bash", "org.kde.konsole")
        self.assertEqual(self.e.profile()["name"], "Default")
        # Code profile shows its own page, then the default pages
        self.e.on_active_window("code", "", "")
        self.assertEqual(len(self.e.pages()), 3)

    def test_profile_match_rules(self):
        p = {"match": {"windows": ["konsole"], "title": ""}}
        self.assertEqual(profile_matches(p, "org.kde.konsole", "", ""), 1)
        self.assertEqual(profile_matches({"match": {"windows": [], "title": ""}}, "x", "", ""), 0)

    def test_timer_key(self):
        self.tap(6)
        f = self.e.compute_face(self.e.visible_keys()[6], 6)
        self.assertTrue(f.get("big", "").startswith("01:00") or f.get("big", "").startswith("00:5"))
        self.tap(6)
        f = self.e.compute_face(self.e.visible_keys()[6], 6)
        self.assertFalse(f.get("big"))

    def test_images_pushed_and_overlay(self):
        self.e.refresh()
        self.assertEqual(len(self.e.dev.images), 9)
        cfg = self.e.cfg
        cfg["profiles"][0]["pages"][0]["keys"][0]["id"] = "status"
        self.e.set_config(cfg)
        before = self.e.dev.images[0]
        self.e.api_set_key("status", {"label": "Needs you", "bg": "#2a8fd0"})
        self.assertNotEqual(self.e.dev.images[0], before)
        self.e.api_clear_key("status")
        self.assertEqual(self.e.dev.images[0], before)

    def test_brightness_never_zero(self):
        self.e.api_brightness(0)
        self.assertGreaterEqual(min(self.e.dev.brightness), 1)


if __name__ == "__main__":
    unittest.main()


class MultiStepOrderTest(unittest.TestCase):
    """Steps of a multi action run in order, even when some are handled on the main thread."""

    def test_internal_steps_finish_before_the_next_step(self):
        from tessera import actions as A
        cfg = C.normalize_config({"profiles": C.starter_profiles(), "default_profile": "home"})
        cfg["profiles"][0]["pages"].append(C.normalize_page({"name": "two"}) if hasattr(C, "normalize_page")
                                           else {"name": "two", "keys": [C.make_key("", "", "#000000", {"type": "none"})
                                                                         for _ in range(9)]})
        cfg = C.normalize_config(cfg)
        e = Engine(cfg, use_device=False)
        seen = []
        orig = A.ActionRunner._type_text
        A.ActionRunner._type_text = lambda self, a: seen.append(e.page)
        try:
            e.runner.run({"type": "multi", "steps": [{"type": "page", "op": "next"},
                                                     {"type": "text", "text": "x"}]})
            deadline = time.monotonic() + 3
            while not seen and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(0.01)
            self.assertEqual(seen, [1])   # the page had already changed when the text step ran
        finally:
            A.ActionRunner._type_text = orig
            e.shutdown()
