"""Command line: headless training, comparisons and replays.

    detour                         open the app
    detour --simulate              open the app without touching the keypad
    detour train --algorithm qlearning --world shortcut --episodes 5000 --seed 42
    detour compare --algorithms qlearning,sarsa --world cliff_walking --runs 30
    detour replay experiment.detour [--episode N]
    detour experiments             list the curated experiments
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

from .core import experiments as X
from .core import generator, store
from .core.agents import ALGORITHMS, Params
from .core.arena import Comparison
from .core.metrics import success_rate
from .core.session import Session
from .core.world import ACTION_ARROWS, World, WorldError


def _world(spec: str) -> tuple[World, dict, str]:
    """(world, params from the experiment, algorithm) for a world spec."""
    if spec in X.BY_KEY:
        e = X.BY_KEY[spec]
        return e.make_world(), dict(e.params), e.algo
    if spec.startswith("random"):
        parts = spec.split(":")
        preset = parts[1] if len(parts) > 1 else "medium"
        seed = int(parts[2]) if len(parts) > 2 else 0
        return generator.generate(preset, seed=seed), {}, "qlearning"
    p = Path(spec)
    if p.exists():
        if p.suffix == ".detour":
            s = store.load(p)
            return s.world, dict(vars(s.params)), s.algo
        text = p.read_text()
        if text.lstrip().startswith("{"):
            s = store.load_definition(p)
            return s.world, dict(vars(s.params)), s.algo
        return World.parse(text, name=p.stem), {}, "qlearning"
    raise SystemExit(f"unknown world {spec!r}. Use an experiment key ({', '.join(X.BY_KEY)}), "
                     "random:<preset>:<seed>, or a file.")


def _params(base: dict, pairs: list[str]) -> Params:
    d = dict(base)
    for kv in pairs or []:
        k, _, v = kv.partition("=")
        if not hasattr(Params(), k):
            raise SystemExit(f"unknown parameter {k!r}")
        cur = getattr(Params(), k)
        d[k] = (v.lower() in ("1", "true", "yes")) if isinstance(cur, bool) else type(cur)(v)
    try:
        return Params.from_dict(d)
    except ValueError as e:
        raise SystemExit(f"invalid parameters: {e}")


def grid_text(world: World, pos=None, q=None) -> str:
    sym = {"floor": "·", "wall": "█", "goal": "G", "lava": "L", "bonus": "+", "penalty": "−",
           "mud": "≈", "ice": "◇", "conveyor": "»"}
    rows = []
    for r in range(world.rows):
        line = []
        for c in range(world.cols):
            s = world.index(r, c)
            if s == pos:
                line.append("●")
            elif q is not None and not world.is_terminal(s) and world.kind(s) != "wall":
                qs = q(s)
                best = max(qs)
                line.append(ACTION_ARROWS[qs.index(best)] if any(abs(x) > 1e-12 for x in qs) else "?")
            elif s == world.start:
                line.append("S")
            else:
                line.append(sym[world.kind(s)])
        rows.append(" ".join(line))
    return "\n".join(rows)


def cmd_train(a) -> int:
    world, base, algo = _world(a.world)
    algo = a.algorithm or algo
    if algo not in ALGORITHMS:
        from .core import planning  # noqa: F401
    if algo not in ALGORITHMS:
        raise SystemExit(f"unknown algorithm {algo!r}; choose from {', '.join(ALGORITHMS)}")
    params = _params(base if not a.algorithm or a.algorithm == algo else {}, a.param)
    sess = Session(world, algo, params, seed=a.seed, name=a.name or world.name)
    t0 = time.perf_counter()
    if sess.agent.model_based:
        n = sess.plan_until_converged()
        print(f"{ALGORITHMS[algo].label}: converged in {n} Bellman sweeps (uses the true model).")
    if a.steps:
        sess.run(steps=a.steps)
    else:
        sess.run(episodes=a.episodes)
    dt = time.perf_counter() - t0
    eps = sess.episodes
    last = eps[-min(100, len(eps)):] if eps else []
    print(f"{ALGORITHMS[algo].label} on '{world.name}' ({world.rows}×{world.cols}), seed {a.seed}")
    print(f"  {len(eps)} episodes, {sess.steps} transitions in {dt:.2f}s ({sess.steps / max(dt, 1e-9):,.0f}/s)")
    if last:
        print(f"  last {len(last)} episodes: success {success_rate(last):.0%}, "
              f"mean return {sum(e.env_ret for e in last) / len(last):+.3f}, "
              f"mean length {sum(e.steps for e in last) / len(last):.1f}")
    g, ok = sess.greedy_check()
    opt, _ = sess.optimal_return() if not world.validate() else (float("nan"), False)
    print(f"  greedy policy return {g:+.3f} (optimal {opt:+.3f}){'' if ok else '  — does not reach the goal'}")
    print("\nGreedy policy:\n" + grid_text(world, q=sess.agent.q))
    if a.out:
        p = store.save(sess, a.out)
        print(f"\nSaved {p}")
    if a.csv:
        Path(a.csv).write_text(store.metrics_csv(sess))
        print(f"Wrote {a.csv}")
    return 0


def cmd_compare(a) -> int:
    world, base, _ = _world(a.world)
    algos = [x.strip() for x in a.algorithms.split(",") if x.strip()]
    from .core import planning  # noqa: F401
    for x in algos:
        if x not in ALGORITHMS:
            raise SystemExit(f"unknown algorithm {x!r}")
    params = vars(_params(base, a.param))
    variants = [(ALGORITHMS[x].label, x, params) for x in algos]
    change = None
    if a.experiment:
        if a.world not in X.BY_KEY or not X.BY_KEY[a.world].compare:
            raise SystemExit(f"--experiment needs a world with a built-in comparison: "
                             f"{', '.join(e.key for e in X.EXPERIMENTS if e.compare)}")
        e = X.BY_KEY[a.world]
        variants = [(v.label, v.algo, {**e.params, **v.params}, v.on_change) for v in e.compare]
        change = e.change
        if e.compare_steps:
            a.steps = e.compare_steps
        else:
            a.episodes = e.compare_episodes
    comp = Comparison(world, variants, runs=a.runs, episodes=a.episodes, steps=a.steps or 0, base_seed=a.seed,
                      change=change)
    t0 = time.perf_counter()
    def progress(done, total):
        print(f"\r  {done}/{total} runs", end="", file=sys.stderr, flush=True)
    comp.run(workers=a.workers, progress=progress)
    print(f"\r  {len(comp.results)} runs in {time.perf_counter() - t0:.1f}s", file=sys.stderr)
    last = a.last
    print(f"\n'{world.name}', {a.runs} runs × {a.steps or a.episodes} {'steps' if a.steps else 'episodes'}, "
          f"seeds {a.seed}..{a.seed + a.runs - 1} (shared across variants). Means ± 95% CI over runs.\n")
    hdr = f"{'variant':22s} {'train return (last %d)' % last:>26s} {'greedy return':>20s} {'success':>16s} {'AUC':>16s}"
    print(hdr)
    print("-" * len(hdr))
    for v, var in enumerate(variants):
        label = var[0]
        sm = comp.summary(v, last)
        def f(k, pct=False):
            m, h = sm[k]
            if pct:
                return f"{m:6.1%} ± {h if h == h else 0:5.1%}"
            return f"{m:+8.3f} ± {h if h == h else 0:6.3f}"
        tag = " (model)" if sm["model_based"] else ""
        print(f"{label + tag:22s} {f('train_return'):>26s} {f('greedy_return'):>20s} {f('success', True):>16s} "
              f"{f('auc'):>16s}")
    if change:
        unit = "steps" if a.steps else "episodes"
        print(f"\nScheduled change after {change.get('steps') or change.get('episodes')} {unit}: {change.get('what')}.")
        for v, var in enumerate(variants):
            sm = comp.summary(v, last)
            m, h = sm["recovery"]
            rec = (f"recovered in {m:.1f} ± {h if h == h else 0:.1f} episodes ({sm['recovered']}/{sm['runs']} runs)"
                   if sm["recovered"] else f"no run recovered within the budget")
            extra = ""
            if a.steps:
                cm, ch = sm["cumulative"]
                extra = f"; total reward {cm:.1f} ± {ch if ch == ch else 0:.1f}"
            print(f"  {var[0]:28s} {rec}{extra}")
    if a.csv:
        import csv
        with open(a.csv, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["variant", "algorithm", "seed", "episode", "return", "success", "length", "greedy_return"])
            for r in comp.results:
                for t in range(len(r.returns)):
                    w.writerow([variants[r.variant][0], variants[r.variant][1], r.seed, t, r.returns[t],
                                r.success[t], r.lengths[t], r.greedy[t]])
        print(f"\nWrote {a.csv}")
    return 0


def cmd_replay(a) -> int:
    sess = store.load(a.file)
    print(f"{sess.name}: {ALGORITHMS[sess.algo].label if sess.algo in ALGORITHMS else sess.algo}, "
          f"{len(sess.episodes)} episodes, {sess.steps} transitions, {len(sess.history.records)} recorded events")
    if not sess.history.records:
        print("No recorded history in this file.")
        return 0
    eps = sorted({r.ep for r in sess.history.records if r.kind == "step"})
    ep = a.episode if a.episode is not None else eps[-1]
    recs = [r for r in sess.history.records if r.ep == ep and r.kind in ("step", "feedback", "edit", "end")]
    if not recs:
        print(f"Episode {ep} is not in the recorded history (available: {eps[0]}–{eps[-1]}).")
        return 1
    rv = sess.reviewer()
    w = None
    for r in recs:
        st = rv.seek(r.i)
        if st is None:
            continue
        w = st.world
        if r.kind == "step":
            u = r.u
            line = (f"t={r.t:3d}  s={w.rc(r.s)} a={ACTION_ARROWS[r.a]} {'explore' if r.explored else 'greedy '}"
                    f"  r={r.r:+.3f}  s'={w.rc(r.s2)}{'  ' + r.event if r.event not in ('step',) else ''}")
            if u is not None and u.kind == "td":
                line += f"   Q {u.q_old:+.3f} → {u.q_new:+.3f} (target {u.target:+.3f}, δ {u.td:+.3f})"
            print(line)
            if a.animate:
                print(grid_text(w, pos=r.s2) + "\n")
                time.sleep(a.delay)
        else:
            print(f"       [{r.kind}] {r.note}")
    return 0


def cmd_list(a) -> int:
    for e in X.EXPERIMENTS:
        w = e.make_world()
        print(f"{e.number:2d}. {e.key:18s} {e.title:28s} {w.rows}×{w.cols}  {ALGORITHMS.get(e.algo).label if e.algo in ALGORITHMS else e.algo}")
        print(f"    {e.blurb}")
    print("\nRandom worlds: random:<preset>:<seed> with presets " + ", ".join(generator.PRESETS))
    return 0


def cmd_export(a) -> int:
    sess = store.load(a.file)
    wrote = []
    if a.metrics:
        Path(a.metrics).write_text(store.metrics_csv(sess)); wrote.append(a.metrics)
    if a.qtable:
        Path(a.qtable).write_text(store.qtable_csv(sess)); wrote.append(a.qtable)
    if a.transitions:
        Path(a.transitions).write_text(store.transitions_csv(sess)); wrote.append(a.transitions)
    if a.definition:
        Path(a.definition).write_text(store.experiment_json(sess)); wrote.append(a.definition)
    print("Wrote " + ", ".join(wrote) if wrote else "Nothing to export: pass --metrics, --qtable, "
          "--transitions or --definition.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    from .core import planning  # noqa: F401  (registers planners for --help)
    ap = argparse.ArgumentParser(prog="detour", description="DETOUR: teach a cat, change its world, "
                                                            "watch it adapt.")
    ap.add_argument("--simulate", action="store_true", help="open the app in simulator mode (no keypad)")
    ap.add_argument("--open", metavar="FILE", help="open an experiment file in the app")
    ap.add_argument("--connect", action="store_true",
                    help="borrow the keypad as soon as the window opens (Tessera's Apps button uses this)")
    ap.add_argument("--snapshot", metavar="PNG", help=argparse.SUPPRESS)
    ap.add_argument("--page", help=argparse.SUPPRESS)
    ap.add_argument("--size", help=argparse.SUPPRESS)
    sub = ap.add_subparsers(dest="cmd")

    t = sub.add_parser("train", help="train headless and print a summary")
    t.add_argument("--algorithm", "-a", help=", ".join(ALGORITHMS))
    t.add_argument("--world", "-w", default="break_route")
    t.add_argument("--episodes", "-e", type=int, default=500)
    t.add_argument("--steps", type=int, default=0, help="budget in transitions instead of episodes")
    t.add_argument("--seed", "-s", type=int, default=0)
    t.add_argument("--param", "-p", action="append", help="override a parameter, e.g. -p alpha=0.3")
    t.add_argument("--name")
    t.add_argument("--out", "-o", help="save the experiment (.detour)")
    t.add_argument("--csv", help="write per-episode metrics as CSV")
    t.set_defaults(fn=cmd_train)

    c = sub.add_parser("compare", help="compare algorithms over many seeds")
    c.add_argument("--algorithms", default="qlearning,sarsa")
    c.add_argument("--world", "-w", default="cliff_walking")
    c.add_argument("--runs", "-r", type=int, default=10)
    c.add_argument("--episodes", "-e", type=int, default=300)
    c.add_argument("--steps", type=int, default=0)
    c.add_argument("--seed", "-s", type=int, default=0)
    c.add_argument("--param", "-p", action="append")
    c.add_argument("--last", type=int, default=50, help="episodes in the final-performance window")
    c.add_argument("--workers", type=int)
    c.add_argument("--csv")
    c.add_argument("--experiment", "-x", action="store_true",
                   help="use the experiment's own variants, budget and scheduled world change")
    c.set_defaults(fn=cmd_compare)

    r = sub.add_parser("replay", help="print (or animate) a recorded episode")
    r.add_argument("file")
    r.add_argument("--episode", type=int)
    r.add_argument("--animate", action="store_true")
    r.add_argument("--delay", type=float, default=0.25)
    r.set_defaults(fn=cmd_replay)

    x = sub.add_parser("export", help="export data from a saved experiment")
    x.add_argument("file")
    x.add_argument("--metrics")
    x.add_argument("--qtable")
    x.add_argument("--transitions")
    x.add_argument("--definition")
    x.set_defaults(fn=cmd_export)

    l = sub.add_parser("experiments", help="list the curated experiments")
    l.set_defaults(fn=cmd_list)
    return ap


def main(argv=None) -> int:
    ap = build_parser()
    argv = list(sys.argv[1:] if argv is None else argv)
    # the app-menu entry and file managers pass a saved experiment as a bare path
    if len(argv) == 1 and argv[0].endswith(".detour") and os.path.isfile(argv[0]):
        argv = ["--open", argv[0]]
    a = ap.parse_args(argv)
    if a.cmd:
        try:
            return a.fn(a)
        except (WorldError, ValueError, FileNotFoundError) as e:
            print(f"detour: {e}", file=sys.stderr)
            return 2
    from .ui.app import run_app
    return run_app(a)
