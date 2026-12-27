# Architecture

DETOUR is about 15,000 lines of Python in three layers. Dependencies only point downwards:

```
detour/ui     PyQt6 desktop app: pages, stage, inspector, Arena, challenges, keypad glue
   │
detour/hw     MX Keypad: hidraw driver, gestures, LCD tiles, ownership (D-Bus with Tessera)
   │
detour/core   pure Python: worlds, agents, sessions, history, metrics, experiments, Arena runs
```

`detour/core` imports neither Qt nor hardware code. It runs headless, from the CLI and the tests,
and in the Arena's worker processes. `detour/hw` uses Qt only for QtDBus and QImage. Both
third-party dependencies are PyQt6 and, optionally, Pillow.

## Core

| Module | Role |
|---|---|
| `world.py` | The grid MDP: cell kinds, rewards, slip and conveyor dynamics, and `outcomes(s, a)` (the exact transition distribution). Also `validate()`, parse and serialise, and `affected_pairs`. |
| `agents.py` | The tabular agents and the `Agent` interface (`act`, `learn`, `end_episode`, `apply_bonus`, `reset_pairs`). Every update returns an `Update` holding the numbers that went into it and the exact table changes `(table, row, col, old, new)`. |
| `advanced.py` | Prioritized sweeping, REINFORCE, actor-critic and linear Q. They use the same interface and change format. |
| `planning.py` | Value and policy iteration, plus `solve()`, the referee used for metrics. Only planners read the true model. |
| `session.py` | One experiment: a world, an agent, RNGs, the episode loop, edits, human feedback, history, snapshots, undo/redo, branching and the `Reviewer`. |
| `metrics.py` | Episode statistics, adaptation reports and confidence intervals. |
| `experiments.py` | The 13 curated experiments: world, parameters, guided steps, explanation, Arena comparison and scheduled change. |
| `generator.py` | Random solvable worlds from presets, and non-stationary wall drift. |
| `arena.py` | `Comparison` runs variants × seeds in a process pool and aggregates curves and summaries. |
| `store.py` | Saves and loads `.detour` files (JSON), plus the Markdown summary. |

**Determinism.** A session has two RNGs seeded from its seed: one for the environment (slips) and
one for the agent (exploration, ties, Dyna sampling). The same seed, world and parameters always
give the same history. The Arena relies on this: every variant sees seeds `base…base+n−1`.

**History.** Every step, edit, feedback and planning sweep becomes a `Record` holding its table
changes. Full snapshots of the agent and world are taken at episode boundaries, up to a limit. The
`Reviewer` replays to any event: it restores the nearest earlier snapshot, then applies the
recorded changes. This is exact, and the tests check that a review rebuilds the live tables bit for
bit. Restore truncates history at a snapshot. Branch starts a new, independent session from a snapshot, random-number
state included. An unchanged branch replays exactly what happened, so any difference comes from
the parameter you changed.

**World changes.** `Session.edit()` records the world version and the cells that changed, then
applies the `on_change` policy (preserve, affected or reset). Model-free agents are not notified;
planners re-plan. Scheduled drift in non-stationary worlds goes through the same path, so it is
recorded, reviewable and measurable like a manual edit.

## UI

The UI is one `Controller` (`ui/controller.py`) wrapping the live `Session`, with views that listen
to it.

- **Controller.** It runs training in UI-thread time slices of at most 9 ms per tick, so the window
  never freezes and no locking is needed. It owns transport (play, step, episode, train N), speed,
  the visual mode, the selected tool and cell, history review and the guide.
  - It emits `changed(what)` and `stepped(record)`, and keeps a `version` counter that views use to
    skip redundant repaints.
  - It ticks at 60 Hz only while something moves, then 30, 8 and 2 Hz the longer nothing happens.
- **Frames and scene.** `controller.frame()` returns an immutable `Frame` with the world, the tables
  to show (live or reviewed), DOT's position, highlights and legend data. `scene.paint_scene()`
  draws a frame through a geometry object:
  - `WorldGeom` for the World view.
  - `KeypadGeom` for the on-screen twin and the physical LCD, using the real 118 px keys at a
    158 px pitch.

  So the twin, the World view, exports and the keypad's keys are all one painter.
- **Stage.** The centre view, in Keypad or World mode. Its painting is throttled the same way as the
  controller's tick, and its static backdrop is cached.
- **Inspector.** The right-hand panel with Live, State, Agent and Adapt tabs:
  - telemetry
  - the interactive Bellman panel (`bellman.py`), which renders the last `Update` as a clickable
    equation
  - learning curves (`charts.py`)
  - algorithm parameters
  - the adaptation report.
- **Pages.** Playground (stage, tools, inspector and controls), Arena (`arena_page.py`), Experiments,
  Lab and Settings (`pages.py`), and Challenges (`challenges.py`). Challenges run their own small
  sessions and never touch the Playground's.
- **Keypad.** `keypad_logic.py` turns key events into actions. The physical keypad
  (`device_bridge.py`) and the twin (clicks on the stage) feed the same logic, so they cannot drift
  apart. `wiring.py` connects them.
- **Look.** `theme.py` defines the palette and colour roles:
  - cyan = DOT, mint = positive, amber = exploration, coral = danger, violet = learning
  - a colour-blind-safe alternative
  - the bundled IBM Plex fonts.

  `art.py` and `icons.py` draw all artwork as vector paths. There are no bitmaps and no emoji.

### Threads and processes

| Where | What |
|---|---|
| UI thread | Everything Qt, plus training time slices. |
| Keypad reader / writer threads (`hw/device.py`) | Blocking hidraw I/O. Callbacks are re-emitted as Qt signals by `DeviceBridge`. |
| Arena statistics | A `ProcessPoolExecutor` with the **forkserver** start method, so worker processes never fork a process that has Qt threads. Started from a `QThread` that reports progress. |

### Files

| Path | Contents |
|---|---|
| `~/.config/detour/settings.json` | Preferences and challenge best scores |
| `~/.local/share/detour/` | Saved experiments and the autosave |
| `~/.local/state/detour/detour.log` | Log |
| `~/.cache/detour/sounds/` | Synthesised sound cues (only if sound is turned on) |

Nothing else is written, and nothing leaves the machine. The only sockets are the session D-Bus
(to Tessera, the screensaver and logind) and a local Unix socket that brings an already-running
DETOUR to the front.

## Tests

```sh
QT_QPA_PLATFORM=offscreen python3 -m unittest discover tests
python3 tools/detour_verify_experiments.py      # re-checks the numbers the experiment texts quote
```

| File | What it covers |
|---|---|
| `test_core.py` | World dynamics against `outcomes`, the update rules against worked examples (Q-learning, SARSA, Expected SARSA with ties, first-visit Monte Carlo, value iteration against a closed form), terminal/truncation handling, history review equals live, undo/redo, restore and branch reproducibility, save/load, human feedback, seeded runs being identical. |
| `test_advanced.py` | The advanced learners: each reaches the goal, review is exact, save/load round-trips, and they reset on world change. |
| `test_hw.py` | Gestures, LCD tiling and JPEG size, ownership decisions with a mocked D-Bus, the bridge with a fake keypad (connect, taps, unplug, lock, disconnect), mappings, idle timers. |
| `test_app.py` | Separation rules (no Tessera imports, no network or kill/unlock code, only PyQt6 and Pillow as dependencies), plus smoke tests that open every page, challenge, visual mode, experiment and algorithm, with an exception hook that fails a test on any error raised inside a Qt callback. |
