"""Advanced learners: they learn, and history replay / save-load reproduce them exactly."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from detour.core import experiments as X  # noqa: E402
from detour.core import store  # noqa: E402
from detour.core.advanced import softmax  # noqa: E402
from detour.core.agents import ALGORITHMS, Params  # noqa: E402
from detour.core.session import Session  # noqa: E402

NEW = ["prioritized_sweeping", "reinforce", "actor_critic", "linear_q"]


def trained(algo, episodes=150, key="break_route"):
    s = Session(X.get(key).make_world(), algo, Params(alpha=0.2, epsilon_decay=0.95), seed=5)
    s.run(episodes=episodes)
    return s


class AdvancedTests(unittest.TestCase):
    def test_registered(self):
        for k in NEW:
            self.assertIn(k, ALGORITHMS)

    def test_they_reach_the_goal(self):
        for k in NEW:
            s = trained(k)
            g, ok = s.greedy_check()
            self.assertTrue(ok, k)

    def test_review_rebuilds_live_tables(self):
        for k in NEW:
            s = trained(k, 60)
            st = s.reviewer().seek(s.events - 1)
            for name, table in s.agent.tables.items():
                for a, b in zip(st.tables[name], table):
                    for x, y in zip(a, b):
                        self.assertAlmostEqual(x, y, places=9, msg=(k, name))

    def test_save_load_roundtrip(self):
        for k in NEW:
            s = trained(k, 40)
            with tempfile.TemporaryDirectory() as d:
                p = store.save(s, Path(d) / "x.detour")
                s2 = store.load(p)
            for st in range(s.world.n_states):
                self.assertEqual([round(x, 9) for x in s.agent.q(st)], [round(x, 9) for x in s2.agent.q(st)], k)
            s2.run(episodes=2)

    def test_softmax_is_a_distribution_over_legal_actions(self):
        p = softmax([1.0, 2.0, -1.0, 50.0], [0, 1, 2])
        self.assertAlmostEqual(sum(p), 1.0)
        self.assertEqual(p[3], 0.0)
        self.assertTrue(p[1] > p[0] > p[2])

    def test_linear_q_generalises_across_a_row(self):
        s = Session(X.get("first_steps").make_world(), "linear_q", Params(alpha=0.5), seed=1)
        before = s.agent.q(s.world.index(0, 0))[1]
        s.run(episodes=20)
        # cell (0,0) is in the same row as the goal: its estimate moved even if never updated directly
        self.assertNotEqual(before, s.agent.q(s.world.index(0, 0))[1])

    def test_policy_gradient_has_no_epsilon(self):
        s = trained("actor_critic", 5)
        self.assertEqual(s.agent.epsilon, 0.0)
        s.set_params(epsilon=0.7)
        self.assertEqual(s.agent.epsilon, 0.0)

    def test_world_change_reset_modes(self):
        for k in NEW:
            s = trained(k, 30)
            s.on_change = "reset"
            s.set_cell(s.world.index(0, 1), "wall")
            self.assertTrue(all(abs(x) < 1e-12 for st in range(s.world.n_states) for x in s.agent.q(st)), k)


if __name__ == "__main__":
    unittest.main()
