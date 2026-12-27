"""Correctness tests for the world model, the learning rules, planning and history."""

import math
import random
import unittest

from detour.core import planning
from detour.core.agents import (Decision, ExpectedSarsa, MonteCarlo, Params, QLearning, Sarsa,
                                Transition, argmax_set, egreedy_probs, make_agent)
from detour.core.session import Session
from detour.core.world import (DOWN, LEFT, RIGHT, UP, Cell, World, WorldError, affected_pairs, GOAL,
                               LAVA, WALL, ICE, CONVEYOR, FLOOR, BONUS, MUD)

BREAK = """
. . .
S # G
. m .
"""


def corridor(n=4, **kw):
    """S . . G in one row."""
    return World.parse(" ".join(["S"] + ["."] * (n - 2) + ["G"]), **kw)


class WorldTests(unittest.TestCase):
    def test_moves_and_boundaries(self):
        w = World.parse(BREAK)
        s = w.start                     # (1, 0)
        self.assertEqual(w.rc(s), (1, 0))
        o = w.outcomes(s, UP)
        self.assertEqual(len(o), 1)
        self.assertEqual(o[0].s2, w.index(0, 0))
        self.assertAlmostEqual(o[0].r, -0.02)
        # left edge: blocked, self-loop with bump penalty
        o = w.outcomes(s, LEFT)[0]
        self.assertEqual((o.s2, o.event), (s, "bump"))
        self.assertAlmostEqual(o.r, -0.05)
        # wall to the right
        o = w.outcomes(s, RIGHT)[0]
        self.assertEqual((o.s2, o.event), (s, "bump"))

    def test_terminal_reward_modes(self):
        w = corridor(2)
        o = w.outcomes(0, RIGHT)[0]
        self.assertTrue(o.terminal)
        self.assertAlmostEqual(o.r, 1.0)                # replace (default)
        w.rewards.terminal_mode = "include"
        w.invalidate()
        self.assertAlmostEqual(w.outcomes(0, RIGHT)[0].r, 1.0 - 0.02)
        w2 = World.parse("S L")
        self.assertAlmostEqual(w2.outcomes(0, RIGHT)[0].r, -1.0)
        self.assertEqual(w2.outcomes(0, RIGHT)[0].event, "lava")

    def test_entry_rewards(self):
        w = World.parse("S + m G")
        self.assertAlmostEqual(w.outcomes(0, RIGHT)[0].r, -0.02 + 0.3)
        self.assertAlmostEqual(w.outcomes(1, RIGHT)[0].r, -0.02 - 0.1)
        # standing on the bonus and bumping does not pay it again
        w2 = World.parse("S\n+")
        self.assertAlmostEqual(w2.outcomes(1, DOWN)[0].r, -0.05)

    def test_mask_mode(self):
        w = World.parse(BREAK, action_model="mask")
        self.assertEqual(w.legal_actions(w.start), (UP, DOWN))
        self.assertEqual(w.legal_actions(0), (RIGHT, DOWN))

    def test_slip_distribution_sums_to_one(self):
        w = World.parse("S . .\n. i .\n. . G", slip=0.1, ice_slip=0.5)
        for s in range(w.n_states):
            for a in range(4):
                total = sum(o.p for o in w.outcomes(s, a))
                self.assertAlmostEqual(total, 1.0)
        ice = w.index(1, 1)
        out = {o.s2: o.p for o in w.outcomes(ice, UP)}
        self.assertAlmostEqual(out[w.index(0, 1)], 0.5)
        self.assertAlmostEqual(out[w.index(1, 0)], 0.25)
        self.assertAlmostEqual(out[w.index(1, 2)], 0.25)

    def test_sampling_matches_model(self):
        w = World.parse("S . .\n. i .\n. . G", ice_slip=0.4)
        ice = w.index(1, 1)
        rng = random.Random(3)
        counts = {}
        n = 20000
        for _ in range(n):
            s2, *_ = w.sample(ice, RIGHT, rng)
            counts[s2] = counts.get(s2, 0) + 1
        for o in w.outcomes(ice, RIGHT):
            self.assertAlmostEqual(counts[o.s2] / n, o.p, delta=0.015)

    def test_conveyor(self):
        w = World.parse("S > . G")
        o = w.outcomes(0, RIGHT)[0]
        self.assertEqual(o.s2, 2)
        w2 = World.parse("S > G")
        self.assertTrue(w2.outcomes(0, RIGHT)[0].terminal)

    def test_edit_rules_and_validation(self):
        w = World.parse(BREAK)
        with self.assertRaises(WorldError):
            w.set_cell(w.start, WALL)
        self.assertTrue(w.set_cell(w.index(0, 1), WALL))
        self.assertEqual(w.validate(), [])
        w.set_cell(w.index(2, 1), WALL)
        self.assertIn("No goal can be reached from the start.", w.validate())
        self.assertFalse(w.solvable())

    def test_round_trip(self):
        w = World.parse("S > m\n+ i G", slip=0.1)
        w2 = World.from_dict(w.to_dict())
        self.assertEqual(w.signature(), w2.signature())
        self.assertEqual(w.to_text(), w2.to_text())
        with self.assertRaises(WorldError):
            World.from_dict({"rows": 1, "cols": 1, "cells": [{"kind": "portal"}]})
        with self.assertRaises(WorldError):
            World.from_dict({"rows": 1, "cols": 2, "cells": [{"kind": "floor"}] * 2,
                             "dynamics": {"action_model": "teleport"}})

    def test_affected_pairs(self):
        w = World.parse(BREAK)
        top = w.index(0, 1)
        pairs = affected_pairs(w, [top])
        self.assertIn((w.index(0, 0), RIGHT), pairs)
        self.assertIn((w.index(0, 2), LEFT), pairs)
        self.assertIn((top, UP), pairs)
        self.assertNotIn((w.index(2, 2), UP), pairs)


class PolicyTests(unittest.TestCase):
    def test_egreedy_probabilities(self):
        q = [0.5, 0.2, 0.5, 0.1]
        p = egreedy_probs(q, (0, 1, 2, 3), 0.2)
        self.assertAlmostEqual(sum(p), 1.0)
        self.assertAlmostEqual(p[0], 0.05 + 0.4)
        self.assertAlmostEqual(p[2], 0.05 + 0.4)
        self.assertAlmostEqual(p[1], 0.05)
        # masked: only legal actions get probability
        p = egreedy_probs(q, (1, 3), 0.2)
        self.assertEqual(p[0], 0.0)
        self.assertAlmostEqual(p[1], 0.1 + 0.8)

    def test_random_tie_breaking(self):
        ag = QLearning(1, Params(epsilon=0.0), random.Random(5))
        picks = {ag.act(0, (0, 1, 2, 3)).action for _ in range(200)}
        self.assertEqual(picks, {0, 1, 2, 3})
        ag.tables["Q"][0] = [0.0, 1.0, 1.0, 0.0]
        picks = [ag.act(0, (0, 1, 2, 3)).action for _ in range(400)]
        self.assertEqual(set(picks), {1, 2})
        self.assertGreater(picks.count(1), 120)

    def test_exploration_frequency(self):
        ag = QLearning(1, Params(epsilon=0.3), random.Random(9))
        n = 20000
        explored = sum(ag.act(0, (0, 1, 2, 3)).explored for _ in range(n))
        self.assertAlmostEqual(explored / n, 0.3, delta=0.015)

    def test_epsilon_decay(self):
        ag = QLearning(1, Params(epsilon=1.0, epsilon_decay=0.5, epsilon_min=0.2), random.Random(0))
        ag.end_episode([])
        self.assertAlmostEqual(ag.epsilon, 0.5)
        ag.end_episode([])
        ag.end_episode([])
        self.assertAlmostEqual(ag.epsilon, 0.2)


class UpdateTests(unittest.TestCase):
    """The worked example from the spec, then each rule's special cases."""

    def setUp(self):
        self.p = Params(alpha=0.1, gamma=0.95, epsilon=0.1)

    def test_q_learning_worked_example(self):
        ag = QLearning(2, self.p, random.Random(0))
        ag.tables["Q"][0][RIGHT] = 0.40
        ag.tables["Q"][1] = [0.80, 0.1, -0.3, 0.2]
        u = ag.learn(Transition(0, RIGHT, -0.02, 1, False, False, (0, 1, 2, 3)), None)
        self.assertAlmostEqual(u.boot, 0.80)
        self.assertAlmostEqual(u.target, 0.74)
        self.assertAlmostEqual(u.td, 0.34)
        self.assertAlmostEqual(u.q_new, 0.434)
        self.assertAlmostEqual(ag.tables["Q"][0][RIGHT], 0.434)
        self.assertEqual(u.changes, (("Q", 0, RIGHT, 0.40, u.q_new),))

    def test_terminal_does_not_bootstrap(self):
        ag = QLearning(2, self.p, random.Random(0))
        ag.tables["Q"][1] = [5.0] * 4
        u = ag.learn(Transition(0, RIGHT, 1.0, 1, True, False, ()), None)
        self.assertEqual(u.boot_kind, "none")
        self.assertAlmostEqual(u.target, 1.0)
        self.assertAlmostEqual(u.q_new, 0.1)

    def test_truncation_bootstraps_by_default(self):
        ag = QLearning(2, self.p, random.Random(0))
        ag.tables["Q"][1] = [0.5] * 4
        u = ag.learn(Transition(0, RIGHT, -0.02, 1, False, True, (0, 1, 2, 3)), None)
        self.assertAlmostEqual(u.target, -0.02 + 0.95 * 0.5)
        ag2 = QLearning(2, self.p.copy(timeout="terminal"), random.Random(0))
        ag2.tables["Q"][1] = [0.5] * 4
        u2 = ag2.learn(Transition(0, RIGHT, -0.02, 1, False, True, (0, 1, 2, 3)), None)
        self.assertAlmostEqual(u2.target, -0.02)

    def test_masked_max_ignores_illegal(self):
        ag = QLearning(2, self.p, random.Random(0))
        ag.tables["Q"][1] = [9.0, 0.3, 0.1, 9.0]
        u = ag.learn(Transition(0, RIGHT, 0.0, 1, False, False, (RIGHT, DOWN)), None)
        self.assertAlmostEqual(u.boot, 0.3)

    def test_sarsa_uses_next_action(self):
        ag = Sarsa(2, self.p, random.Random(0))
        ag.tables["Q"][0][UP] = 0.2
        ag.tables["Q"][1] = [0.8, -0.4, 0.0, 0.0]
        nxt = Decision(RIGHT, True, (UP,), 0.1)
        u = ag.learn(Transition(0, UP, -0.02, 1, False, False, (0, 1, 2, 3)), nxt)
        self.assertAlmostEqual(u.boot, -0.4)
        self.assertAlmostEqual(u.q_new, 0.2 + 0.1 * (-0.02 + 0.95 * -0.4 - 0.2))
        self.assertEqual(u.a2, RIGHT)

    def test_expected_sarsa_expectation_with_ties(self):
        ag = ExpectedSarsa(2, self.p, random.Random(0))
        ag.tables["Q"][1] = [1.0, 1.0, 0.0, -1.0]
        u = ag.learn(Transition(0, UP, 0.0, 1, False, False, (0, 1, 2, 3)), None)
        # pi = eps/4 each + 0.45 to each of the two tied best actions
        expect = (0.025 + 0.45) * 1.0 * 2 + 0.025 * 0.0 + 0.025 * -1.0
        self.assertAlmostEqual(u.boot, expect)
        # masked expectation only over legal actions
        u = ag.learn(Transition(0, UP, 0.0, 1, False, False, (2, 3)), None)
        self.assertAlmostEqual(u.boot, (0.05 + 0.9) * 0.0 + 0.05 * -1.0)

    def test_monte_carlo_first_visit_returns(self):
        p = Params(alpha=1.0, gamma=0.5, mc_visit="first")
        ag = MonteCarlo(3, p, random.Random(0))
        steps = [(0, RIGHT, 1.0), (1, LEFT, 2.0), (0, RIGHT, 4.0)]
        ag.end_episode(steps)
        # G_2 = 4, G_1 = 2 + 0.5*4 = 4, G_0 = 1 + 0.5*4 = 3
        self.assertAlmostEqual(ag.tables["Q"][0][RIGHT], 3.0)     # first visit only
        self.assertAlmostEqual(ag.tables["Q"][1][LEFT], 4.0)
        ag2 = MonteCarlo(3, p.copy(mc_visit="every", mc_alpha="average"), random.Random(0))
        ag2.end_episode(steps)
        self.assertAlmostEqual(ag2.tables["Q"][0][RIGHT], (3.0 + 4.0) / 2)

    def test_frozen_agent_does_not_learn(self):
        ag = QLearning(2, self.p.copy(learn=False), random.Random(0))
        self.assertIsNone(ag.learn(Transition(0, 0, 1.0, 1, True, False, ()), None))
        ag.end_episode([(0, 0, 1.0)])
        self.assertAlmostEqual(ag.epsilon, 0.1)

    def test_invalid_params(self):
        with self.assertRaises(ValueError):
            Params.from_dict({"alpha": 0})
        with self.assertRaises(ValueError):
            Params.from_dict({"gamma": 1.5})
        with self.assertRaises(ValueError):
            Session(World.parse("S G"), "qlearning", Params(epsilon=2))
        with self.assertRaises(ValueError):
            make_agent("teleport", 2, Params(), random.Random(0))


class PlanningTests(unittest.TestCase):
    def test_value_iteration_matches_closed_form(self):
        # S . . G: from distance d the optimal return is sum of d-1 step costs then +1
        w = corridor(4)
        g = 0.9
        sol = planning.solve(w, g)
        for d, s in ((1, 2), (2, 1), (3, 0)):
            expect = sum(-0.02 * g ** k for k in range(d - 1)) + g ** (d - 1) * 1.0
            self.assertAlmostEqual(sol.V[s], expect, places=7)
        self.assertEqual(sol.V[3], 0.0)

    def test_planner_agents_converge_to_referee(self):
        w = World.parse(BREAK)
        for algo in ("value_iteration", "policy_iteration"):
            s = Session(w.copy(), algo)
            s.plan_until_converged()
            self.assertTrue(s.agent.converged)
            sol = planning.solve(w, s.params.gamma)
            for st in range(w.n_states):
                self.assertAlmostEqual(s.agent.v(st), sol.V[st], places=4)

    def test_policy_evaluation_of_uniform_random_policy(self):
        # Two-state chain S G: random policy among 4 moves; only RIGHT ends.
        w = World.parse("S G")
        g = 0.9
        V = planning.policy_value(w, lambda s: [0.25] * 4, g)
        # V = 0.25*1 + 0.75*(-0.05 + g V)  =>  V (1 - 0.75 g) = 0.25 - 0.0375
        self.assertAlmostEqual(V[0], (0.25 - 0.0375) / (1 - 0.75 * g), places=7)

    def test_stochastic_world_values(self):
        w = World.parse("S . G", slip=0.2)
        sol = planning.solve(w, 0.95)
        # from the middle, RIGHT succeeds with 0.8; slipping up/down bumps (self-loop)
        v_mid = sol.V[1]
        expect = (0.8 * 1.0 + 0.2 * -0.05) / (1 - 0.2 * 0.95)
        self.assertAlmostEqual(v_mid, expect, places=6)


class SessionTests(unittest.TestCase):
    def test_learns_optimal_route_across_seeds(self):
        w = World.parse(BREAK)
        good = 0
        for seed in range(10):
            s = Session(w.copy(), "qlearning", Params(epsilon_decay=0.97), seed=seed)
            s.run(episodes=300)
            ret, ok = s.greedy_check()
            opt, _ = s.optimal_return()
            good += ok and abs(ret - opt) < 1e-9
        self.assertGreaterEqual(good, 9)

    def test_seeded_runs_are_identical(self):
        w = World.parse("S . .\n. i .\n. . G", ice_slip=0.3)
        a = Session(w.copy(), "sarsa", seed=42)
        b = Session(w.copy(), "sarsa", seed=42)
        a.run(episodes=50)
        b.run(episodes=50)
        self.assertEqual(a.agent.tables, b.agent.tables)
        self.assertEqual([e.to_list() for e in a.episodes], [e.to_list() for e in b.episodes])
        c = Session(w.copy(), "sarsa", seed=43)
        c.run(episodes=50)
        self.assertNotEqual(a.agent.tables, c.agent.tables)

    def test_truncation(self):
        w = World.parse("S . . . G", max_steps=3)
        s = Session(w, "random", seed=0)
        s.run(episodes=20)
        self.assertTrue(all(e.steps <= 3 for e in s.episodes))
        self.assertIn("timeout", {e.outcome for e in s.episodes})
        last_trunc = [r for r in s.history.records if r.kind == "step" and r.trunc]
        self.assertTrue(all(r.t == 3 and not r.term for r in last_trunc))

    def test_edit_preserves_values_by_default(self):
        s = Session(World.parse(BREAK), "qlearning", Params(epsilon_decay=0.97), seed=1)
        s.run(episodes=200)
        before = [row[:] for row in s.agent.tables["Q"]]
        top = s.world.index(0, 1)
        s.set_cell(top, WALL)
        self.assertEqual(s.agent.tables["Q"], before)
        self.assertEqual(s.changes[-1]["what"], "Wall at (0, 1)")
        s.run(episodes=300)
        ret, ok = s.greedy_check()
        self.assertTrue(ok)       # found the lower route
        self.assertAlmostEqual(ret, s.optimal_return()[0])

    def test_edit_reset_affected(self):
        s = Session(World.parse(BREAK), "qlearning", Params(epsilon_decay=0.97), seed=1)
        s.on_change = "affected"
        s.run(episodes=200)
        left = s.world.index(0, 0)
        self.assertNotEqual(s.agent.q(left)[RIGHT], 0.0)
        s.set_cell(s.world.index(0, 1), WALL)
        self.assertEqual(s.agent.q(left)[RIGHT], 0.0)
        self.assertNotEqual(s.agent.q(s.world.index(2, 0))[RIGHT], 0.0)

    def test_undo_redo(self):
        s = Session(World.parse(BREAK), "qlearning")
        top = s.world.index(0, 1)
        s.set_cell(top, WALL)
        self.assertEqual(s.world.kind(top), WALL)
        s.undo()
        self.assertEqual(s.world.kind(top), FLOOR)
        s.redo()
        self.assertEqual(s.world.kind(top), WALL)

    def test_wall_on_agent_interrupts_episode(self):
        s = Session(World.parse(BREAK), "qlearning", seed=3)
        while s.pos is None or s.pos == s.world.start:
            s.step()
        here = s.pos
        s.set_cell(here, WALL)
        self.assertIsNone(s.pos)
        self.assertEqual(s.episodes[-1].outcome, "interrupted")

    def test_replay_reconstructs_tables(self):
        s = Session(World.parse(BREAK), "dyna_q", Params(epsilon_decay=0.95), seed=2)
        checkpoints = {}
        for _ in range(600):
            rec = s.step()
            if rec.i % 97 == 0:
                checkpoints[rec.i] = [row[:] for row in s.agent.tables["Q"]]
        s.set_cell(s.world.index(0, 1), WALL)
        s.run(episodes=5)
        rv = s.reviewer()
        for i in sorted(checkpoints, reverse=True) + sorted(checkpoints):
            st = rv.seek(i)
            for a, b in zip(st.tables["Q"], checkpoints[i]):
                for x, y in zip(a, b):
                    self.assertAlmostEqual(x, y, places=12)
        st = rv.seek(s.history.last)
        self.assertEqual(st.tables["Q"], s.agent.tables["Q"])
        self.assertEqual(st.visits, s.stats.visits)

    def test_restore_and_branch_are_reproducible(self):
        s = Session(World.parse(BREAK), "qlearning", seed=5)
        s.run(episodes=30)
        q30 = None
        b = s.branch(10)
        s.restore(10)
        self.assertEqual(s.episode, 10)
        s.run(episodes=20)
        b.run(episodes=20)
        self.assertEqual(s.agent.tables, b.agent.tables)
        c = s.branch(10, alpha=0.5)
        self.assertEqual(c.params.alpha, 0.5)
        c.run(episodes=20)
        self.assertNotEqual(c.agent.tables, s.agent.tables)

    def test_save_and_load(self):
        s = Session(World.parse("S . m\n+ i G", ice_slip=0.2), "dyna_q", seed=8)
        s.run(episodes=25)
        s.set_cell(1, WALL)
        d = s.to_dict()
        import json
        d = json.loads(json.dumps(d))
        t = Session.from_dict(d)
        self.assertEqual(t.agent.tables, s.agent.tables)
        self.assertEqual(t.world.signature(), s.world.signature())
        s.run(episodes=10)
        t.run(episodes=10)
        self.assertEqual(t.agent.tables, s.agent.tables)
        with self.assertRaises(ValueError):
            Session.from_dict({"format": "something-else"})

    def test_human_feedback_shapes_q(self):
        s = Session(World.parse("S . . G"), "qlearning", Params(epsilon=0.0), seed=0)
        s.agent.tables["Q"] = [[0.0, 1.0, 0.0, 0.0] for _ in range(4)]   # walk right
        rec = s.step()
        q = s.agent.q(rec.s)[rec.a]
        s.feedback(0.5)
        self.assertAlmostEqual(s.agent.q(rec.s)[rec.a], q + 0.1 * 0.5)
        self.assertAlmostEqual(s.ep_human, 0.5)
        s.credit = "trace"
        s.step()
        recs = list(s.recent)
        q_prev = s.agent.q(recs[-2][0])[recs[-2][1]]
        s.feedback(-1.0)
        self.assertAlmostEqual(s.agent.q(recs[-2][0])[recs[-2][1]], q_prev - 0.1 * 0.6)

    def test_planner_sees_edits_but_learner_does_not(self):
        w = World.parse(BREAK)
        vi = Session(w.copy(), "value_iteration")
        vi.plan_until_converged()
        vi.set_cell(vi.world.index(0, 1), WALL)
        self.assertTrue(vi.planning)
        vi.plan_until_converged()
        sol = planning.solve(vi.world, vi.params.gamma)
        self.assertAlmostEqual(vi.agent.v(vi.world.start), sol.V[vi.world.start], places=5)


if __name__ == "__main__":
    unittest.main()


class DynaFollowsChangeTests(unittest.TestCase):
    """Dyna-Q's model must follow a world that changes, or planning undoes what DOT just learned."""

    def test_a_new_outcome_replaces_a_one_outcome_history(self):
        from detour.core import experiments as X
        s = X.get("break_route").make_session(0)
        s.run(episodes=60)
        model = s.agent.model
        w = s.world
        pair = (w.index(0, 0), RIGHT)
        self.assertEqual({o[0] for o in model[pair]}, {w.index(0, 1)})      # always moved right
        s.set_cell(w.index(0, 1), "wall")
        s.pos = w.index(0, 0)
        while True:                       # walk until DOT tries the blocked move
            rec = s.step()
            if rec.kind == "step" and (rec.s, rec.a) == pair:
                break
            if rec.kind == "step" and (rec.term or rec.trunc) and s.episode > 70:
                self.fail("never tried the blocked move")
        self.assertEqual({o[0] for o in model[pair]}, {w.index(0, 0)})      # now: bumps, stays put

    def test_blocked_route_recovers_in_a_few_episodes(self):
        from detour.core import experiments as X
        for seed in range(5):
            s = X.get("break_route").make_session(seed)
            s.run(episodes=150)
            s.set_cell(s.world.index(0, 1), "wall")
            n0 = len(s.episodes)
            s.run(episodes=5)
            steps = sum(e.steps for e in s.episodes[n0:])
            self.assertLess(steps, 120, f"seed {seed}: {[e.steps for e in s.episodes[n0:]]}")

    def test_random_outcomes_keep_their_proportions(self):
        from detour.core.agents import MODEL_MEMORY, DynaQ, Transition
        a = DynaQ(4, Params(planning_steps=0), random.Random(0))
        legal = (UP, RIGHT, DOWN, LEFT)
        for i in range(3 * MODEL_MEMORY):     # an icy move: half the time it slides elsewhere
            a.learn(Transition(0, RIGHT, -0.01, 1 if i % 2 else 2, False, False, legal), None)
        slot = a.model[(0, RIGHT)]
        self.assertEqual({o[0] for o in slot}, {1, 2})                       # both outcomes kept
        self.assertAlmostEqual(slot[(1, -0.01, False, legal)] / sum(slot.values()), 0.5, delta=0.1)
        self.assertLessEqual(sum(slot.values()), MODEL_MEMORY)               # old counts fade

    def test_one_odd_outcome_after_a_steady_history_replaces_it(self):
        from detour.core.agents import DynaQ, Transition
        a = DynaQ(4, Params(planning_steps=0), random.Random(0))
        legal = (UP, RIGHT, DOWN, LEFT)
        for _ in range(30):
            a.learn(Transition(0, RIGHT, -0.01, 1, False, False, legal), None)
        a.learn(Transition(0, RIGHT, -0.05, 0, False, False, legal), None)   # a wall appeared
        self.assertEqual(list(a.model[(0, RIGHT)]), [(0, -0.05, False, legal)])
