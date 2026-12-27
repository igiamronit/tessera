"""Whack-a-mole: game rules, screens, drawing, and Tessera lending the keypad."""

import os
import random
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication(sys.argv)

from tessera import config as C  # noqa: E402
from tessera import device as D  # noqa: E402
from tessera import render as R  # noqa: E402
from tessera.engine import Engine  # noqa: E402
from whackamole import game as G  # noqa: E402
from whackamole import sprites  # noqa: E402


def playing(level="normal", seed=1):
    g = G.Game(rng=random.Random(seed))
    g.update(0.0)
    g.press(3 + G.LEVELS.index(level), 0.0)       # the level keys start a round
    t = 0.0
    while g.state != "play":
        t += .05
        g.update(t)
    return g, t


def mole_up(g, i, kind="mole"):
    g.holes[i] = G.Hole("up", kind, g.clk, g.clk + 5)


class GameRules(unittest.TestCase):
    def test_level_key_starts_countdown_then_play(self):
        g = G.Game(rng=random.Random(1))
        g.update(0.0)
        self.assertEqual(g.press(5, 0.0), [])
        self.assertEqual((g.state, g.level), ("countdown", "hard"))
        sounds = []
        t = 0.0
        while g.state == "countdown":
            t += .05
            sounds += g.update(t)
        self.assertEqual(sounds.count("beep"), 3)
        self.assertIn("go", sounds)

    def test_hit_scores_and_combo_multiplies(self):
        g, t = playing()
        for n in range(6):
            mole_up(g, 0)
            g.press(0, t)
        # four hits at x1; the fifth in a row reaches x2
        self.assertEqual(g.stats.score, 4 * 10 + 2 * 20)
        self.assertEqual(g.stats.best_combo, 6)
        mole_up(g, 1, "gold")
        self.assertEqual(g.press(1, t), ["gold"])
        self.assertEqual(g.stats.score, 80 + 60)

    def test_combo_caps_at_five(self):
        g, t = playing()
        g.stats.combo = 40
        mole_up(g, 2)
        g.press(2, t)
        self.assertEqual(g.stats.mult, 5)
        self.assertEqual(g.holes[2].text, "+50")

    def test_miss_and_escape_break_the_combo(self):
        g, t = playing()
        g.stats.combo = 7
        self.assertIn("lost", g.press(8, t))          # empty hole
        self.assertEqual(g.stats.combo, 0)
        g.stats.combo = 3
        g.holes = [G.Hole() for _ in range(9)]
        g.holes[4] = G.Hole("up", "mole", g.clk, g.clk + .05)
        g.next_spawn = 1e9
        g.update(t + .1)
        self.assertEqual((g.stats.combo, g.stats.escaped), (0, 1))

    def test_double_tap_on_a_bonked_mole_is_not_a_miss(self):
        g, t = playing()
        mole_up(g, 0)
        g.press(0, t)
        self.assertEqual(g.press(0, t), [])
        self.assertEqual(g.stats.combo, 1)

    def test_bomb_costs_time_and_combo(self):
        g, t = playing()
        g.stats.combo = 4
        left = g.left
        mole_up(g, 3, "bomb")
        self.assertEqual(g.press(3, t), ["boom"])
        self.assertAlmostEqual(g.left, left - G.BOMB_PENALTY)
        self.assertEqual((g.stats.combo, g.stats.score, g.stats.bombs), (0, 0, 1))

    def test_round_ends_saves_best_and_ignores_late_presses(self):
        g, t = playing()
        g.stats.score = 500
        g.elapsed = G.ROUND - .01
        sounds = g.update(t + .05)
        self.assertEqual(g.state, "over")
        self.assertIn("best", sounds)
        self.assertEqual(g.best, {"normal": 500})
        self.assertTrue(g.best_changed)
        self.assertEqual(g.press(7, t + .1), [])      # still the results' quiet moment
        self.assertEqual(g.state, "over")
        for k in range(1, 30):
            g.update(t + .1 + k * .05)
        g.press(7, t + 1.6)
        self.assertEqual(g.state, "countdown")

    def test_pause_freezes_the_clock(self):
        g, t = playing()
        left = g.left
        g.page("left", t)
        self.assertEqual(g.state, "paused")
        g.update(t + 30)
        self.assertAlmostEqual(g.left, left)
        g.page("right", t + 30)
        self.assertEqual(g.state, "play")
        g.update(t + 30.5)
        self.assertAlmostEqual(g.left, left - .1, places=3)   # a frame is capped at 0.1 s
        g.page("left", t + 31)
        g.page("left", t + 31)                                  # back twice: to the menu
        self.assertEqual(g.state, "ready")

    def test_spawning_follows_the_level(self):
        g, t = playing("hard", seed=7)
        most = 0
        kinds = set()
        while g.state == "play":
            t += .025
            g.update(t)
            up = [h for h in g.holes if h.phase == "up"]
            most = max(most, len(up))
            kinds |= {h.kind for h in up}
        self.assertLessEqual(most, G.DIFF["hard"]["most"][1])
        self.assertGreaterEqual(most, 2)
        self.assertEqual(kinds, {"mole", "gold", "bomb"})

    def test_menu_demo_moles_score_nothing(self):
        g = G.Game(rng=random.Random(2))
        t = 0.0
        while not any(h.phase == "up" for h in g.holes):
            t += .05
            g.update(t)
        i = next(i for i, h in enumerate(g.holes) if h.phase == "up")
        self.assertGreaterEqual(i, 6)
        self.assertTrue(g.press(i, t))
        self.assertEqual((g.state, g.stats.score), ("ready", 0))


class Screens(unittest.TestCase):
    def test_every_state_draws_nine_keys_that_fit_one_packet(self):
        g = G.Game(rng=random.Random(3))
        seen = set()
        t = 0.0
        for step in range(2600):
            t += .025
            g.update(t)
            if step == 10:
                g.press(4, t)
            if g.state == "play" and step % 3 == 0:
                g.press(step % 9, t)
            if step == 900:
                g.page("left", t)
            if step == 905:
                g.page("right", t)
            specs = g.specs()
            self.assertEqual(len(specs), 9)
            seen.update(specs)
        self.assertEqual(g.state, "over")
        kinds = {s[0] for s in seen}
        self.assertEqual(kinds, {"field", "card", "mascot"})
        for spec in seen:
            jpeg = R.to_jpeg(sprites.render(spec, D.KEY_SIZE))
            self.assertLessEqual(len(jpeg), D.MAX_SINGLE_JPEG, spec)

    def test_rise_and_fall_are_animated(self):
        g, t = playing()
        g.next_spawn = 1e9
        mole_up(g, 0)
        vis = [g.field_spec(0)[2]]
        for _ in range(6):
            g.clk += .025
            vis.append(g.field_spec(0)[2])
        self.assertEqual(vis[0], 35)
        self.assertEqual(vis[-1], 100)
        self.assertEqual(vis, sorted(vis))


    def test_timer_bar_and_glances_are_cosmetic(self):
        base = ("field", "mole", 100, "look0", "", "", 20, False, "", 1)
        self.assertTrue(G.cosmetic_change(base, base[:6] + (19, False) + base[8:]))
        self.assertTrue(G.cosmetic_change(base, base[:3] + ("look1",) + base[4:]))
        self.assertFalse(G.cosmetic_change(base, base[:2] + (70,) + base[3:]))        # rising
        self.assertFalse(G.cosmetic_change(base, base[:3] + ("taunt",) + base[4:]))   # about to escape
        self.assertFalse(G.cosmetic_change(base, base[:4] + ("burst", "+10") + base[6:]))
        self.assertFalse(G.cosmetic_change(None, base))
        self.assertFalse(G.cosmetic_change(("card", "", "3", "", "#000", "#fff"), base))


class Lending(unittest.TestCase):
    def setUp(self):
        self.e = Engine(C.normalize_config({}), use_device=False)

    def test_lend_and_reclaim(self):
        self.assertEqual(self.e.api_lend(":1.42", "Whack-a-mole"), "ok")
        self.assertEqual((self.e.dev_state, self.e.dev_detail), ("lent", "Whack-a-mole"))
        self.assertEqual(self.e.api_lend(":1.99", "Other"), "busy")
        self.assertEqual(self.e.api_reclaim(":1.99"), "ok")      # not theirs to return
        self.assertEqual(self.e.lent_to, ":1.42")
        self.e.api_reclaim(":1.42")
        self.assertIsNone(self.e.lent_to)
        self.assertEqual(self.e.dev_state, "absent")

    def test_lending_closes_the_device(self):
        closed = []

        class Dev:
            firmware = ""

            def close(self, blank_jpeg=None):
                closed.append(True)
        self.e.dev = Dev()
        self.e.api_lend(":1.5", "Game")
        self.assertEqual(closed, [True])
        self.assertIsNone(self.e.dev)

    def test_not_while_locked(self):
        self.e.locked = True
        self.assertEqual(self.e.api_lend(":1.5", "Game"), "locked")
        self.assertIsNone(self.e.lent_to)


if __name__ == "__main__":
    unittest.main()
