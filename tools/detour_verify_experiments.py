#!/usr/bin/env python3
"""Re-check the claims the experiment texts make, headless, over many seeds.

    python3 tools/verify_experiments.py            # 20 seeds per variant
    python3 tools/verify_experiments.py --runs 40 break_route blocking_maze

For every experiment it checks that the world is solvable and that its own
algorithm finds an optimal (or, for on-policy learners, a goal-reaching)
greedy route within the experiment's budget. For experiments with a built-in
comparison it prints the same table the Arena shows: means with 95%
confidence intervals over shared seeds. Read the numbers next to the
experiment's explanation text; they should agree.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from detour.core import experiments as X                    # noqa: E402
from detour.core.arena import Comparison, apply_change       # noqa: E402
from detour.core.metrics import mean_ci                      # noqa: E402
from detour.core.agents import Params                        # noqa: E402
from detour.core.session import Session                      # noqa: E402


def pm(m, h, fmt="{:.2f}"):
    h = 0.0 if h != h else h
    return f"{fmt.format(m)} ± {fmt.format(h)}"


def check_solo(e: X.Experiment, runs: int) -> str:
    greedy, optimal, reached = [], 0, 0
    for seed in range(runs):
        s = e.make_session(seed)
        if s.agent.model_based:
            s.plan_until_converged()
        else:
            s.run(episodes=e.compare_episodes)
        g, _ = s.greedy_check()
        best, ok = s.optimal_return()
        greedy.append(g)
        optimal += int(abs(g - best) < 1e-6)
        recent = s.episodes[-20:]
        reached += sum(ep.success for ep in recent) / len(recent) if recent else 1.0
    m, h = mean_ci(greedy)
    note = "" if ok else " — the optimal policy never ends an episode (intended where a loop pays)"
    return (f"greedy return {pm(m, h)} (optimal {best:.2f}{note}); greedy is optimal in {optimal}/{runs} runs; "
            f"success over the last 20 episodes {reached / runs:.0%}")


def goals_after_change(e: X.Experiment, v: X.Variant, runs: int) -> tuple:
    """For step-budget experiments: goals reached after the scheduled change."""
    out = []
    for seed in range(runs):
        p = Params().copy(**{**e.params, **v.params})
        s = Session(e.make_world(), v.algo, p, seed=seed, history_limit=1)
        s.history.max_snapshots = 1
        if v.on_change:
            s.on_change = v.on_change
        at = e.change["steps"]
        s.run(steps=at)
        apply_change(s, e.change)
        before = sum(ep.success for ep in s.episodes)
        s.run(steps=e.compare_steps - at)
        out.append(sum(ep.success for ep in s.episodes) - before)
    return out


def compare(e: X.Experiment, runs: int) -> None:
    variants = [(v.label, v.algo, {**e.params, **v.params}, v.on_change) for v in e.compare]
    comp = Comparison(e.make_world(), variants, runs=runs, episodes=e.compare_episodes,
                      steps=e.compare_steps, change=e.change).run()
    for i, var in enumerate(variants):
        sm = comp.summary(i)
        line = (f"    {var[0]:26s} train {pm(*sm['train_return'])}  greedy {pm(*sm['greedy_return'])}  "
                f"success {pm(*sm['success'], fmt='{:.0%}')}")
        if e.change and not e.compare_steps:
            if sm["recovered"]:
                line += f"  recovery {pm(*sm['recovery'], fmt='{:.1f}')} eps ({sm['recovered']}/{sm['runs']})"
            else:
                line += "  never recovered"
        print(line)
    if e.change and e.compare_steps:
        print(f"    goals in the {e.compare_steps - e.change['steps']} steps after '{e.change['what']}':")
        for v in e.compare:
            g = goals_after_change(e, v, runs)
            m, h = mean_ci(g)
            print(f"      {v.label:24s} {pm(m, h, '{:.1f}')}  (zero in {sum(x == 0 for x in g)}/{runs} runs)")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("keys", nargs="*", help="experiment keys (default: all)")
    ap.add_argument("--runs", type=int, default=20)
    a = ap.parse_args()
    chosen = [X.BY_KEY[k] for k in a.keys] if a.keys else X.EXPERIMENTS
    t0 = time.perf_counter()
    for e in chosen:
        print(f"\n{e.number:2d}. {e.title}  [{e.key}, {e.algo}]")
        print("    " + check_solo(e, min(a.runs, 10)))
        if e.compare:
            compare(e, a.runs)
    print(f"\nDone in {time.perf_counter() - t0:.0f}s.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
