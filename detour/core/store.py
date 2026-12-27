"""Saving and loading experiments, and exporting data. JSON only (no pickle)."""

from __future__ import annotations

import csv
import gzip
import io
import json
import os
from pathlib import Path

from .session import Session

MAGIC = b"\x1f\x8b"       # .detour files are gzip-compressed JSON


def data_dir() -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "detour"
    base.mkdir(parents=True, exist_ok=True)
    return base


def experiments_dir() -> Path:
    d = data_dir() / "experiments"
    d.mkdir(parents=True, exist_ok=True)
    return d


def save(sess: Session, path: str | Path, history: bool = True, max_records: int = 50_000) -> Path:
    path = Path(path)
    if path.suffix != ".detour":
        path = path.with_suffix(".detour")
    data = json.dumps(sess.to_dict(history=history, max_records=max_records), separators=(",", ":"))
    tmp = path.with_suffix(".detour.tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as f:
        f.write(data)
    os.replace(tmp, path)
    return path


def load(path: str | Path) -> Session:
    raw = Path(path).read_bytes()
    if raw[:2] == MAGIC:
        raw = gzip.decompress(raw)
    if len(raw) > 512 * 1024 * 1024:
        raise ValueError("file too large")
    d = json.loads(raw.decode("utf-8"))
    if not isinstance(d, dict):
        raise ValueError("not a DETOUR experiment file")
    return Session.from_dict(d)


def metrics_csv(sess: Session) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["episode", "steps", "return", "env_return", "human_return", "outcome", "epsilon",
                "explore_fraction", "mean_abs_td", "world_version", "greedy_return", "greedy_reaches_goal"])
    for e in sess.episodes:
        w.writerow([e.ep, e.steps, f"{e.ret:.6f}", f"{e.env_ret:.6f}", f"{e.human_ret:.6f}", e.outcome,
                    f"{e.epsilon:.6f}", f"{e.explore_frac:.4f}", f"{e.mean_abs_td:.6f}", e.version,
                    f"{e.greedy_ret:.6f}", int(e.greedy_ok)])
    return out.getvalue()


def qtable_csv(sess: Session) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["state", "row", "col", "kind", "Q_up", "Q_right", "Q_down", "Q_left", "visits"])
    for s in range(sess.world.n_states):
        r, c = sess.world.rc(s)
        q = sess.agent.q(s)
        w.writerow([s, r, c, sess.world.kind(s), *[f"{x:.6f}" for x in q], sess.stats.visits[s]])
    return out.getvalue()


def transitions_csv(sess: Session) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["event", "kind", "episode", "t", "s", "a", "r", "human_r", "s_next", "terminal", "truncated",
                "explored", "epsilon", "q_old", "target", "td_error", "q_new", "world_version", "note"])
    for r in sess.history.records:
        u = r.u
        w.writerow([r.i, r.kind, r.ep, r.t, r.s, r.a, f"{r.r:.6f}", f"{r.rh:.6f}", r.s2, int(r.term),
                    int(r.trunc), int(r.explored), f"{r.eps:.4f}",
                    "" if u is None or u.kind != "td" else f"{u.q_old:.6f}",
                    "" if u is None or u.kind != "td" else f"{u.target:.6f}",
                    "" if u is None or u.kind != "td" else f"{u.td:.6f}",
                    "" if u is None or u.kind != "td" else f"{u.q_new:.6f}", r.ver, r.note])
    return out.getvalue()


def experiment_json(sess: Session) -> str:
    """The definition only: world, algorithm, parameters and seed (no learned values)."""
    return json.dumps({"format": "detour-definition", "version": 1, "name": sess.name, "algo": sess.algo,
                       "params": vars(sess.params), "seed": sess.seed, "on_change": sess.on_change,
                       "world": sess.world.to_dict()}, indent=2)


def load_definition(path: str | Path) -> Session:
    d = json.loads(Path(path).read_text())
    if d.get("format") not in ("detour-definition", "detour-experiment"):
        raise ValueError("not a DETOUR file")
    if d["format"] == "detour-experiment":
        return Session.from_dict(d)
    from .agents import Params
    from .world import World
    s = Session(World.from_dict(d["world"]), d.get("algo", "qlearning"), Params.from_dict(d.get("params", {})),
                int(d.get("seed", 0)), d.get("name", "Experiment"))
    s.on_change = d.get("on_change", "preserve")
    return s


def summary_markdown(sess: Session) -> str:
    """A short, plain-language report of an experiment, from the recorded data only."""
    from .agents import algo_label
    from .metrics import adaptation_report, success_rate
    w = sess.world
    p = sess.params
    eps = [e for e in sess.episodes if e.outcome != "interrupted"]
    lines = [f"# {sess.name}", "",
             f"- World: {w.rows}×{w.cols}, start {w.rc(w.start)}, goals {[w.rc(g) for g in w.goals()]}",
             f"- Algorithm: {algo_label(sess.algo)} (α={p.alpha}, γ={p.gamma}, ε {p.epsilon}→{p.epsilon_min}, "
             f"decay {p.epsilon_decay}), seed {sess.seed}",
             f"- Experience: {len(eps)} episodes, {sess.steps} environment steps", ""]
    if eps:
        last = eps[-20:]
        lines += [f"Over the last {len(last)} episodes DOT reached the goal {success_rate(last):.0%} of the time, "
                  f"with an average return of {sum(e.env_ret for e in last) / len(last):+.3f}.", ""]
        g, ok = sess.greedy_check()
        if not w.validate():
            opt, _ = sess.optimal_return()
            lines.append(f"Its greedy policy earns {g:+.3f}; the best possible is {opt:+.3f}"
                         + (" (optimal)." if abs(g - opt) < 1e-6 else "."))
        else:
            lines.append("The goal is currently unreachable.")
        lines.append("")
    if sess.changes:
        lines.append("## World changes")
        for k, ch in enumerate(sess.changes):
            rep = adaptation_report(sess, k)
            rec = rep and rep["recovery_episodes"]
            lines.append(f"- Episode {ch['ep']}: {ch['what']}"
                         + (f" — recovered in {rec} episodes" if rec else " — not (yet) recovered"))
        lines.append("")
    lines.append("Generated by DETOUR from the recorded history; no numbers were estimated or rounded "
                 "beyond what is shown.")
    return "\n".join(lines) + "\n"
