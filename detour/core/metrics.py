"""Metrics: moving averages, confidence intervals and the adaptation report.

Recovery criterion (documented in docs/detour/math.md): after an edit, the agent
has *recovered* at the first episode from which its greedy policy, evaluated
right after each episode, earns the optimal return of the edited world (to
within 1e-6) for ``hold`` consecutive episodes. The optimal return comes from
the referee (exact value iteration); the agent never sees it.
"""

from __future__ import annotations

import math
from typing import Optional

from . import planning
from .world import World

# two-sided 95% Student t critical values, df = 1..30
_T95 = [12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179, 2.160,
        2.145, 2.131, 2.120, 2.110, 2.101, 2.093, 2.086, 2.080, 2.074, 2.069, 2.064, 2.060, 2.056,
        2.052, 2.048, 2.045, 2.042]


def t95(df: int) -> float:
    if df <= 0:
        return float("nan")
    if df <= 30:
        return _T95[df - 1]
    return 1.96 + 2.4 / df          # close to the exact value for df > 30


def mean_ci(xs) -> tuple[float, float]:
    """Mean and the half-width of its 95% confidence interval (t distribution)."""
    xs = list(xs)
    n = len(xs)
    if n == 0:
        return float("nan"), float("nan")
    m = sum(xs) / n
    if n == 1:
        return m, float("nan")
    var = sum((x - m) ** 2 for x in xs) / (n - 1)
    return m, t95(n - 1) * math.sqrt(var / n)


def moving(xs, window: int) -> list[float]:
    out, acc = [], 0.0
    q = []
    for x in xs:
        q.append(x)
        acc += x
        if len(q) > window:
            acc -= q.pop(0)
        out.append(acc / len(q))
    return out


def success_rate(episodes, last: Optional[int] = None) -> float:
    eps = [e for e in episodes if e.outcome != "interrupted"]
    if last:
        eps = eps[-last:]
    if not eps:
        return 0.0
    return sum(e.success for e in eps) / len(eps)


def adaptation_report(sess, k: int = -1, hold: int = 5, window: int = 20) -> Optional[dict]:
    """How the agent coped with environment change number k (default: the latest)."""
    if not sess.changes:
        return None
    ch = sess.changes[k]
    idx = k % len(sess.changes)
    ep0 = ch["ep"]
    end_ep = sess.changes[idx + 1]["ep"] if idx + 1 < len(sess.changes) else None
    eps = [e for e in sess.episodes if e.outcome != "interrupted"]
    before = [e for e in eps if e.ep < ep0][-window:]
    after = [e for e in eps if e.ep >= ep0 and (end_ep is None or e.ep < end_ep)]
    wd = sess.history.worlds.get(ch["ver"])
    world = World.from_dict(wd) if wd else sess.world
    problems = world.validate()
    rng_ret = None
    if not problems:
        sol = planning.solve(world, sess.params.gamma)
        import random
        rng = random.Random(sess.seed * 7919 + 13)
        rng_ret, _, _, _ = planning.greedy_rollout(world, lambda s: sol.Q[s], rng)
    first_success_ep = None
    steps_to_success = 0
    for e in after:
        steps_to_success += e.steps
        if e.success:
            first_success_ep = e.ep
            break
    if first_success_ep is None:
        steps_to_success = None
    recovered_ep = None
    run = 0
    if rng_ret is not None:
        for e in after:
            if e.version != ch["ver"]:
                continue
            if abs(e.greedy_ret - rng_ret) < 1e-6 or e.greedy_ret > rng_ret:
                run += 1
                if run >= hold:
                    recovered_ep = e.ep - hold + 1
                    break
            else:
                run = 0

    def avg(es, f):
        return sum(f(e) for e in es) / len(es) if es else None

    return {
        "what": ch["what"], "episode": ep0, "episodes_since": max(0, sess.episode - ep0),
        "unreachable": bool(problems), "problems": problems,
        "success_before": avg(before, lambda e: e.success),
        "success_after": avg(after[-window:], lambda e: e.success),
        "return_before": avg(before, lambda e: e.env_ret),
        "return_after": avg(after[-window:], lambda e: e.env_ret),
        "first_success_episode": first_success_ep,
        "episodes_to_success": None if first_success_ep is None else first_success_ep - ep0 + 1,
        "steps_to_success": steps_to_success,
        "recovered_episode": recovered_ep,
        "recovery_episodes": None if recovered_ep is None else recovered_ep - ep0 + 1,
        "optimal_return": rng_ret,
        "hold": hold,
    }
