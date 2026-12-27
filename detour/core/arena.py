"""Fair comparisons: several variants, many seeds, the same world and budget.

Fairness rules (also shown in the Arena page):

* Every variant runs on an identical copy of the world.
* Run k of every variant uses seed ``base_seed + k`` (common random numbers),
  so differences are not due to one variant drawing luckier seeds.
* Model-free variants get the same budget of episodes (or environment steps).
  Planners use the true model and are reported in Bellman sweeps instead.
* Training returns (with exploration) are reported separately from greedy
  evaluation returns (the policy with exploration switched off).
* Every curve is a mean over runs with a 95% t-interval.

Runs execute in worker processes, so a comparison never blocks the UI and
uses every core.
"""

from __future__ import annotations

import multiprocessing
import os
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from typing import Callable, Optional

from .agents import Params
from .metrics import adaptation_report, mean_ci
from .session import Session
from .world import World


@dataclass
class RunResult:
    variant: int
    seed: int
    returns: list          # training (environment) return per episode
    success: list          # 1/0 per episode
    lengths: list
    greedy: list           # greedy-policy return after each episode
    mean_abs_td: list
    steps: int
    sweeps: int = 0
    model_based: bool = False
    cumulative: list = field(default_factory=list)   # step budgets: cumulative env reward every STEP_CHUNK steps
    change_at: Optional[int] = None                  # episode index (or checkpoint index) of the scheduled change
    recovery: Optional[int] = None                   # episodes until the greedy policy was optimal again
    first_success: Optional[int] = None              # episodes until the first success after the change


STEP_CHUNK = 25


def apply_change(sess: Session, change: dict) -> None:
    """Apply a scheduled change ({"cells": [[r, c, kind], ...]}) as an ordinary recorded edit."""
    w = sess.world
    cells = [(w.index(r, c), kind) for r, c, kind in change["cells"]]
    order = sorted(cells, key=lambda x: x[1] != "floor")      # erase before placing

    def fn(world):
        for s, kind in order:
            world.set_cell(s, kind)
    sess.edit(fn, change.get("what", "scheduled change"), [s for s, _ in cells])


def _one_run(args) -> RunResult:
    world_dict, algo, params_dict, seed, episodes, steps, variant, on_change, change = args
    world = World.from_dict(world_dict)
    sess = Session(world, algo, Params.from_dict(params_dict), seed=seed, history_limit=1)
    sess.history.max_snapshots = 1
    if on_change:
        sess.on_change = on_change
    sweeps = 0
    if sess.agent.model_based:
        sweeps = sess.plan_until_converged()
    cumulative = []
    change_at = None
    if steps:
        at = change.get("steps") if change else None
        done = 0
        while done < steps:
            if at is not None and change_at is None and done >= at:
                apply_change(sess, change)
                change_at = len(cumulative)
            sess.run(steps=STEP_CHUNK)
            done += STEP_CHUNK
            cumulative.append(sum(e.env_ret for e in sess.episodes) + (sess.ep_env if sess.pos is not None else 0.0))
    else:
        at = change.get("episodes") if change else None
        if at is not None and at < episodes:
            sess.run(episodes=at)
            apply_change(sess, change)
            change_at = at
            sess.run(episodes=episodes - at)
        else:
            sess.run(episodes=episodes)
    eps = [e for e in sess.episodes if e.outcome != "interrupted"]
    recovery = first = None
    if change and sess.changes:
        rep = adaptation_report(sess, 0)
        if rep:
            recovery, first = rep["recovery_episodes"], rep["episodes_to_success"]
    return RunResult(variant, seed, [e.env_ret for e in eps], [int(e.success) for e in eps],
                     [e.steps for e in eps], [e.greedy_ret for e in eps], [e.mean_abs_td for e in eps],
                     sess.steps, sweeps, sess.agent.model_based, cumulative, change_at, recovery, first)


@dataclass
class Comparison:
    world: World
    variants: list                  # [(label, algo, params dict)] or [(label, algo, params, on_change)]
    runs: int = 10
    episodes: int = 300
    steps: int = 0                  # if set, budget in environment steps instead of episodes
    base_seed: int = 0
    change: Optional[dict] = None   # scheduled change: {"episodes"|"steps": n, "cells": [[r, c, kind]], "what"}
    results: list = field(default_factory=list)

    def jobs(self):
        wd = self.world.to_dict()
        for k in range(self.runs):
            for v, var in enumerate(self.variants):
                _, algo, params = var[:3]
                on_change = var[3] if len(var) > 3 else ""
                yield (wd, algo, Params().copy(**params).__dict__, self.base_seed + k, self.episodes,
                       self.steps, v, on_change, self.change)

    def run(self, workers: Optional[int] = None, progress: Optional[Callable[[int, int], None]] = None,
            cancelled: Optional[Callable[[], bool]] = None) -> "Comparison":
        jobs = list(self.jobs())
        self.results = []
        workers = workers or max(1, min(len(jobs), (os.cpu_count() or 2) - 1))
        if workers == 1:
            for j in jobs:
                if cancelled and cancelled():
                    break
                self.results.append(_one_run(j))
                if progress:
                    progress(len(self.results), len(jobs))
            return self
        # forkserver: never fork a process that may be running Qt threads
        ctx = multiprocessing.get_context("forkserver")
        with ProcessPoolExecutor(max_workers=workers, mp_context=ctx) as ex:
            futs = [ex.submit(_one_run, j) for j in jobs]
            for f in futs:
                if cancelled and cancelled():
                    for g in futs:
                        g.cancel()
                    break
                self.results.append(f.result())
                if progress:
                    progress(len(self.results), len(jobs))
        return self

    # ---- aggregation -----------------------------------------------------
    def by_variant(self, v: int) -> list[RunResult]:
        return [r for r in self.results if r.variant == v]

    def curve(self, v: int, metric: str = "returns", smooth: int = 1) -> tuple[list, list]:
        """Per-episode (or per-checkpoint) mean and 95% CI half-width across runs (after per-run smoothing)."""
        runs = [getattr(r, metric) for r in self.by_variant(v)]
        runs = [x for x in runs if x]
        if not runs:
            return [], []
        n = min(len(x) for x in runs)
        if smooth > 1:
            from .metrics import moving
            runs = [moving(x[:n], smooth) for x in runs]
        means, cis = [], []
        for t in range(n):
            m, h = mean_ci([x[t] for x in runs])
            means.append(m)
            cis.append(0.0 if h != h else h)
        return means, cis

    def summary(self, v: int, last: int = 50) -> dict:
        rs = self.by_variant(v)
        if not rs:
            return {}
        def per_run(f):
            return mean_ci([f(r) for r in rs])
        return {
            "train_return": per_run(lambda r: _avg(r.returns[-last:])),
            "greedy_return": per_run(lambda r: _avg(r.greedy[-last:])),
            "success": per_run(lambda r: _avg(r.success[-last:])),
            "length": per_run(lambda r: _avg(r.lengths[-last:])),
            "auc": per_run(lambda r: _avg(r.returns)),
            "steps": per_run(lambda r: r.steps),
            "sweeps": per_run(lambda r: r.sweeps),
            "model_based": rs[0].model_based,
            "runs": len(rs),
            "recovery": mean_ci([r.recovery for r in rs if r.recovery is not None]),
            "recovered": sum(r.recovery is not None for r in rs),
            "cumulative": per_run(lambda r: r.cumulative[-1] if r.cumulative else 0.0),
        }


def _avg(xs):
    return sum(xs) / len(xs) if xs else 0.0
