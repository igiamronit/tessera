"""Keypad apps in Tessera: how they are started, installed, and shown in the Apps panel."""

import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt6.QtWidgets import QApplication  # noqa: E402

from tessera import apps as KA  # noqa: E402
from tessera import paths  # noqa: E402

APP = QApplication.instance() or QApplication([])


class CommandTests(unittest.TestCase):
    def test_every_app_is_a_module_in_this_repo_with_an_icon(self):
        for a in KA.APPS:
            self.assertTrue(os.path.exists(os.path.join(paths.REPO_DIR, a.key, "__main__.py")), a.key)
            self.assertTrue(os.path.exists(a.icon_path), a.icon_path)

    def test_command_runs_the_module_from_this_python(self):
        with mock.patch("shutil.which", return_value=None):
            cmd = KA.command(KA.BY_KEY["detour"])
        self.assertEqual(cmd, [sys.executable, "-m", "detour", "--connect"])

    def test_command_uses_its_own_scope_when_systemd_is_there(self):
        with mock.patch("shutil.which", return_value="/usr/bin/systemd-run"):
            cmd = KA.command(KA.BY_KEY["whackamole"])
        self.assertEqual(cmd[:3], ["systemd-run", "--user", "--scope"])
        self.assertEqual(cmd[-3:], [sys.executable, "-m", "whackamole"])

    def test_environment_finds_the_repo_first(self):
        with mock.patch.dict(os.environ, {"PYTHONPATH": "/x"}):
            self.assertEqual(KA.environment()["PYTHONPATH"], paths.REPO_DIR + os.pathsep + "/x")

    def test_lend_names_map_back_to_apps(self):
        # the names the apps pass to Tessera's Lend()
        from detour.hw.link import APP_NAME
        self.assertIs(KA.by_name(APP_NAME), KA.BY_KEY["detour"])
        self.assertIs(KA.by_name("Whack-a-mole"), KA.BY_KEY["whackamole"])
        self.assertIsNone(KA.by_name("something else"))


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        home = self.tmp.name
        self.patches = [mock.patch.object(paths, "APPS_DIR", os.path.join(home, "apps")),
                        mock.patch.object(paths, "BIN_DIR", os.path.join(home, "bin")),
                        mock.patch.object(KA, "ICON_DIR", os.path.join(home, "icons"))]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_install_writes_hidden_entries_and_icons_and_uninstall_removes_them(self):
        files = KA.install()
        self.assertEqual(len(files), 2 * len(KA.APPS))
        for a in KA.APPS:
            with open(KA.desktop_file(a)) as f:
                entry = f.read()
            self.assertIn("NoDisplay=true", entry)
            self.assertIn(f"StartupWMClass={a.key}", entry)
            self.assertIn(f"-m {a.key}", entry)
            self.assertTrue(os.path.exists(KA.icon_dst(a)))
        KA.uninstall()
        for p in files:
            self.assertFalse(os.path.exists(p))

    def test_only_our_old_launchers_are_removed(self):
        os.makedirs(paths.BIN_DIR)
        ours = os.path.join(paths.BIN_DIR, "whackamole")
        theirs = os.path.join(paths.BIN_DIR, "detour")
        with open(ours, "w") as f:
            f.write("#!/bin/sh\n# Whack-a-mole launcher (written by install.sh)\n")
        with open(theirs, "w") as f:
            f.write("#!/bin/sh\n# somebody else's script\n")
        KA.install()
        self.assertFalse(os.path.exists(ours))
        self.assertTrue(os.path.exists(theirs))


class PanelTests(unittest.TestCase):
    def engine(self, state="connected", detail=""):
        return SimpleNamespace(dev_state=state, dev_detail=detail)

    def test_panel_lists_every_app_and_marks_the_one_with_the_keys(self):
        from PyQt6.QtWidgets import QLabel, QWidget
        from tessera.gui.apps_panel import AppCard, AppsPanel
        parent = QWidget()
        with mock.patch.object(KA, "is_open", return_value=False):
            panel = AppsPanel(self.engine("lent", "DETOUR"), parent)
        cards = panel.findChildren(AppCard)
        self.assertEqual([c.key for c in cards], [a.key for a in KA.APPS])
        badges = {c.key: [w.text() for w in c.findChildren(QLabel) if w.objectName().startswith("badge")]
                  for c in cards}
        self.assertEqual(badges["detour"], ["● Using the keys"])
        self.assertEqual(badges["whackamole"], [])

    def test_choosing_a_card_emits_its_key(self):
        from PyQt6.QtWidgets import QWidget
        from tessera.gui.apps_panel import AppCard, AppsPanel
        parent = QWidget()
        with mock.patch.object(KA, "is_open", return_value=False):
            panel = AppsPanel(self.engine(), parent)
        got = []
        panel.launched.connect(got.append)
        panel.findChildren(AppCard)[0].activated.emit("whackamole")
        self.assertEqual(got, ["whackamole"])


if __name__ == "__main__":
    unittest.main()
