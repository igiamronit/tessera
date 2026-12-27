"""Separation from Tessera, privacy, and GUI smoke tests (offscreen)."""

import ast
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PyQt6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication([])
PKG = ROOT / "detour"


def imports_of(path: Path) -> set:
    tree = ast.parse(path.read_text())
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            out.add(node.module.split(".")[0])
    return out


class SeparationTests(unittest.TestCase):
    def test_no_tessera_imports(self):
        for f in PKG.rglob("*.py"):
            self.assertNotIn("tessera", imports_of(f), f)
            self.assertNotIn("whackamole", imports_of(f), f)

    def test_no_network_libraries(self):
        banned = {"socket", "urllib", "http", "requests", "httpx", "aiohttp", "ftplib", "smtplib"}
        for f in PKG.rglob("*.py"):
            self.assertFalse(imports_of(f) & banned, f)
        src = "\n".join(f.read_text() for f in PKG.rglob("*.py"))
        self.assertNotIn("QNetworkAccessManager", src)

    def test_no_unlock_or_password_code(self):
        src = "\n".join(f.read_text() for f in PKG.rglob("*.py")).lower()
        for word in ("password", "unlock(", "xdotool", "ydotool", "type_text", "keyboard.write"):
            self.assertNotIn(word, src)

    def test_never_kills_or_reconfigures_other_apps(self):
        src = "\n".join(f.read_text() for f in PKG.rglob("*.py"))
        for word in ("os.kill", "pkill", "killall", "systemctl", "signal.SIGTERM", "autostart"):
            self.assertNotIn(word, src)

    def test_dependencies_are_only_stdlib_and_pyqt(self):
        std = set(sys.stdlib_module_names)
        for f in PKG.rglob("*.py"):
            third = {m for m in imports_of(f) if m not in std and m != "detour"}
            self.assertTrue(third <= {"PyQt6", "PIL"}, (f, third))

    def test_device_driver_carries_attribution(self):
        head = (PKG / "hw" / "device.py").read_text()[:600]
        self.assertIn("Tessera", head)
        self.assertIn("MIT", head)


class GuiSmokeTests(unittest.TestCase):
    errors: list = []

    @classmethod
    def setUpClass(cls):
        # exceptions inside Qt callbacks (paintEvent etc.) only print; collect them so they fail the suite
        cls._old_hook = sys.excepthook
        sys.excepthook = lambda *exc: cls.errors.append(exc)
        from detour.core import experiments as X
        from detour.ui import theme as T
        from detour.ui.controller import Controller
        from detour.ui.main_window import MainWindow
        from detour.ui.settings import Settings
        from detour.ui.wiring import wire
        T.load_fonts()
        APP.setStyleSheet(T.stylesheet())
        cls.tmp = tempfile.TemporaryDirectory()
        st = Settings(Path(cls.tmp.name) / "settings.json")
        st.data["first_run_done"] = True
        cls.ctl = Controller(X.get("break_route").make_session())
        cls.win = MainWindow(cls.ctl, st, simulate=True)
        wire(cls.win, st, simulate=True)
        cls.win.resize(1366, 768)
        cls.win.show()
        APP.processEvents()

    @classmethod
    def tearDownClass(cls):
        cls.win.close()
        cls.tmp.cleanup()
        sys.excepthook = cls._old_hook

    def tearDown(self):
        self.spin(0.05)
        if self.errors:
            import traceback
            msg = "".join(traceback.format_exception(*self.errors[0]))
            self.errors.clear()
            self.fail("exception inside a Qt callback:\n" + msg)

    def spin(self, s=0.1):
        end = time.monotonic() + s
        while time.monotonic() < end:
            APP.processEvents()
            time.sleep(0.005)

    def test_every_page_opens(self):
        for key in ("experiments", "arena", "challenges", "lab", "settings", "playground"):
            self.win.go(key)
            self.spin(0.05)
            self.assertEqual(self.win.current_page(), key)
            self.win.grab()

    def test_every_challenge_starts(self):
        self.win.go("challenges")
        page = self.win._lazy_pages["challenges"]
        for key in ("you_vs_machine", "predict", "hardest", "ten_presses", "sabotage", "guess_algo"):
            page.open(key)
            self.spin(0.05)
            page.grab()
        page.show_list()

    def test_every_view_mode_renders(self):
        from detour.ui.scene import MODES
        self.win.go("playground")
        self.ctl.session.run(episodes=20)
        for view in ("hardware", "world"):
            self.win.playground.stage.set_view(view)
            for m in MODES:
                self.ctl.set_mode(m)
                self.win.playground.stage.grab()

    def test_every_experiment_opens(self):
        from detour.core import experiments as X
        for e in X.EXPERIMENTS:
            self.win.open_experiment(e)
            self.ctl.step_once()
            self.win.grab()
        self.assertEqual(self.ctl.experiment.key, X.EXPERIMENTS[-1].key)

    def test_every_algorithm_runs_in_the_playground(self):
        from detour.core import experiments as X
        from detour.ui.inspector import ORDER
        from detour.ui.scene import MODES
        self.win.open_experiment(X.get("first_steps"))
        insp = self.win.playground.inspector
        for algo in ORDER:
            self.win.set_algorithm(algo)
            self.assertEqual(self.ctl.session.algo, algo)
            self.ctl.session.run(episodes=4)
            self.ctl.step_once()
            self.ctl.step_once()
            for tab in ("live", "state", "agent", "adapt"):
                insp.show_tab(tab)
                insp.grab()
            for m in MODES:
                self.ctl.set_mode(m)
                self.win.playground.stage.grab()
            if self.ctl.session.history.records:
                self.ctl.review_seek(max(0, self.ctl.session.events - 3))
                self.win.grab()
                self.ctl.go_live()
        self.ctl.set_mode("world")

    def test_palette_lists_and_filters(self):
        from detour.ui.palette import CommandPalette, commands, score
        cmds = commands(self.win)
        self.assertGreater(len(cmds), 60)
        self.assertGreater(score("dyna", "Switch to Dyna-Q"), 0)
        self.assertEqual(score("zzz", "Switch to Dyna-Q"), 0)
        pal = CommandPalette(self.win)
        pal.popup()
        pal.edit.setText("cliff")
        self.assertTrue(any("Cliff" in m[1] for m in pal.matches))
        pal.close()

    def test_time_machine_review_restore_branch(self):
        from detour.core import experiments as X
        self.win.open_experiment(X.get("first_steps"))
        self.ctl.session.run(episodes=6)
        self.ctl.review_seek(10)
        self.assertIsNotNone(self.ctl.review)
        self.win.grab()
        self.ctl.go_live()
        self.win.branch()
        arena = self.win._lazy_pages["arena"]
        self.assertEqual([c.label for c in arena.lanes], ["Original", "Branch"])
        self.win.go("playground")

    def test_export_writes_files(self):
        from detour.ui.export import export_all
        self.win.go("playground")
        self.ctl.session.run(episodes=10)
        with tempfile.TemporaryDirectory() as d:
            files = export_all(self.win, Path(d), {"png", "gif", "metrics", "qtable", "transitions", "definition",
                                                   "summary"})
            names = {f.suffix for f in files}
            self.assertTrue({".png", ".gif", ".csv", ".json", ".md"} <= names, names)
            for f in files:
                self.assertGreater(f.stat().st_size, 0)

    def test_onboarding_walks_through(self):
        from detour.ui.onboarding import CARDS, Onboarding
        ob = Onboarding(self.win)
        ob.popup()
        for _ in range(len(CARDS) - 1):
            ob._go(1)
            ob.grab()
        ob._finish()
        self.assertTrue(self.win.settings.get("first_run_done"))

    def test_controls_have_accessible_names(self):
        from detour.ui.widgets import Button, IconButton, Segmented
        for page in ("playground", "arena", "experiments", "challenges", "lab", "settings"):
            self.win.go(page)
            self.spin(0.05)
        missing = [type(w).__name__ for w in self.win.findChildren((Button, IconButton, Segmented))
                   if not w.accessibleName().strip()]
        self.assertEqual(missing, [])

    def test_presentation_toggle(self):
        self.win.go("playground")
        self.win.toggle_presentation()
        self.win.grab()
        self.win.toggle_presentation()


if __name__ == "__main__":
    unittest.main()
