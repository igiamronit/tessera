# Progress

Status as of 2026-12-27. Key: **done** = implemented and covered by tests or checked by hand as
noted; **partial** = works with stated gaps; **not done** = missing.

## Not done / known gaps (read this first)

- **Suspend on real hardware: not tested.** Suspend/resume handling is covered by the mocked
  logind signal in `tests/test_hw.py`, but the machine was not actually suspended with the keypad
  attached.
- **DQN: not implemented** (it was optional). Function approximation is covered by linear Q.
- **Challenges are mouse and keyboard only.** They do not use the physical keypad.
- **Screen readers: partial.** Custom controls have accessible names, and keyboard focus with
  arrow keys works on buttons and segmented controls. The canvases (stage, charts, Bellman panel)
  are not described element by element to assistive technology. The inspector gives the selected
  cell's numbers as text.
- **Visual checks were mostly offscreen renders**, at 1366×768 and 1920×1080, for every page. Only
  the Playground has run live on KDE Wayland (during the keypad run). The other pages have not been
  looked through on the live desktop.
- **MP4 export needs ffmpeg.** GIF export needs Pillow or ffmpeg.
- **No translations.** English only.
- **`pip install` is untested end to end.** A wheel builds offline and contains the assets;
  `install.sh` is the supported route.

## Real-keypad run (2026-12-27, MX Keypad firmware U1 66.00, Tessera running)

- [x] Connect while Tessera runs: Tessera lent the keypad, its keys went dark, DETOUR's world appeared.
- [x] Tap, double-press and hold all registered, with the acknowledgement ring (white, then violet/amber).
- [x] Page buttons: a tap cycles the view, holding ◀ switches Train ↔ Edit; no system actions fired.
- [x] Unplug mid-run: DETOUR noticed straight away, gave the keypad back to Tessera, and DOT kept
      training (771 episodes). On replug, "Keypad is back · Reconnect" appeared and Reconnect worked.
- [x] Lock: playback paused and the keypad went back to Tessera within 0.4 s, and Tessera unlocked
      the screen; DETOUR took the keypad back by itself 1.5 s after unlock.
- [x] Disconnect and quit: Tessera took the keypad back at its own brightness (30 %).
- Measured: about 13 ms to render a keypad frame (max 33 ms); 0.75 images/s while idle. The panel
  refuses about one image in four on the first try while it is busy. Every one of those went
  through on the next try or was replaced by a newer frame, so nothing was lost. These first-try
  refusals are now logged at debug level only, to keep `detour.log` small.
- Fixed after the run: DOT moved too fast for the keys, and motion looked laggy. Cause: the
  driver sent images faster than the panel draws them (~30 ms each), so about a quarter were
  refused and retried after 60–120 ms stalls. Decorations also redrew every frame, and at 8 moves
  a second each move got about one frame. Now the driver paces images to the panel, DOT's keys go
  first, decorations tick at 4 Hz on the keys, and play on the keypad is capped at a "Keypad pace"
  (default 2.5 moves/s). Measured on the device: 13 fps steady, 28–29 images/s, zero refusals.
  The user confirmed it looks good.
- Fixed on the way: the taskbar showed no icon. The only icon was installed into a folder that
  didn't exist yet, and Plasma doesn't scan folders created after it started. `install.sh` now
  also installs a scalable SVG (`tools/make_icon.py` writes both) and tells running KDE programs
  to reload their icons.

## Done

### Separation and safety
- [x] Separate repository; no imports from Tessera or Whack-a-mole (enforced by `test_app.py`).
- [x] Tessera's code, settings, autostart, profiles and udev rule are never modified. DETOUR only
      calls Tessera's D-Bus `Lend`, `Reclaim` and `Status`.
- [x] No killing, restarting or reconfiguring other processes. An old Tessera without `Lend` gets an
      explanation only (tested).
- [x] No unlocking, password typing or input injection anywhere (enforced by a source scan test).
- [x] No network access and no telemetry (enforced by a source scan test). Dependencies are PyQt6 and
      optional Pillow; the installer installs no packages.

### Keypad
- [x] hidraw driver: keys, page buttons (diverted), single-packet JPEG tiles, brightness (never 0,
      never changed when borrowed).
- [x] Ownership flow: absent → permission → Tessera `Lend` (ok / locked / busy) → other holders →
      open. Reclaim on disconnect, quit, loss and lock (unit-tested with mocks).
- [x] Unplug → simulator with nothing lost → poll → Reconnect (fake-keypad test).
- [x] Screen lock and suspend: release the keypad, pause animated playback, reacquire afterwards
      (fake-keypad test).
- [x] Gestures: tap delayed by the double window, double-press, hold, page-button holds (tests).
- [x] LCD: shared painter with real geometry, changed tiles only, mode cards and acknowledgement rings,
      fps limit.
- [x] On-screen twin with the same input logic, standard and alternative mappings.

### Learning core
- [x] World: 9 cell kinds (floor, wall, goal, lava, reward, hazard, mud, ice, conveyor), slip,
      bump/mask action models, time-limit truncation, lava restart mode, exact `outcomes`.
- [x] Algorithms: random, Q-learning, SARSA, Expected SARSA, Monte Carlo (first/every visit), value
      iteration, policy iteration, Double Q, SARSA(λ), Watkins Q(λ), Dyna-Q/Dyna-Q+, prioritized
      sweeping, REINFORCE with baseline, actor-critic, linear Q.
- [x] Update rules checked against worked examples; planners against closed forms (`test_core.py`).
- [x] Seeded determinism; review rebuilds the live tables exactly; restore and branch are
      reproducible (tests).
- [x] World-change policies: preserve / reset affected / reset all; adaptation metrics.
- [x] Human feedback with three credit modes; Monte Carlo handled separately.
- [x] Random-world generator with 6 presets (always solvable), including non-stationary drift.

### Interface
- [x] Top bar, navigation rail, tool column, Keypad/World stage, inspector, control bar with
      timeline, presentation mode. Fits 1366×768 (compact control bar) and 1920×1080.
- [x] DOT: moods and animations driven by real events (goal, lava, bump, exploration, learning,
      feedback, sleep when idle).
- [x] Ten visualisations with legends: world, values, policy, Q, visits, TD error, exploration,
      paths, decision margin, rewards.
- [x] Break Its Favourite Route with an adaptation report and an Arena comparison of change policies.
- [x] Time Machine: timeline scrubbing, exact review, restore, branch (with Arena comparison of
      original vs branch).
- [x] Interactive Bellman panel at three levels of detail; clicking a term highlights the cells.
- [x] Human Teacher: thumb buttons, `+`/`-`, keypad Teach mode.
- [x] Algorithm Arena: live race of up to 4 lanes, and statistics over many shared seeds with 95% CIs,
      recovery and total-reward columns, and a cautious verdict.
- [x] 13 experiments with guided steps. Their quantitative claims are re-checked by
      `tools/verify_experiments.py`. On 2026-12-27 that run found and fixed an off-by-one in the
      discounting numbers and a misconfigured Optimism comparison.
- [x] Six challenges with best scores: You vs Machine, Predict the Agent, Hardest World, Ten Presses,
      Sabotage, Guess the Algorithm.
- [x] Learning Lab (partial by design): discounting, ε-greedy, learning rate, value iteration sweep by
      sweep, glossary.
- [x] Command palette (Ctrl+K, about 90 commands), undo/redo for world edits, keyboard shortcuts,
      first-run tour.
- [x] Save/open `.detour`; export PNG, GIF, MP4, CSV (metrics, Q-table, transitions), JSON
      definition, Markdown summary.
- [x] Settings: colour-blind palette, reduced motion, sound cues (off by default), keypad timing,
      mapping, fps, auto-connect.
- [x] Low idle CPU, measured offscreen with nothing happening:
      | Time idle | Main thread CPU |
      |---|---|
      | 25–35 s | about 9% of one core |
      | 2 min and longer | about 2.4% of one core |

      The gesture timer only runs while a key is undecided.

### Delivery
- [x] CLI: `train`, `compare` (including `-x` experiment comparisons), `replay`, `export`,
      `experiments`.
- [x] `install.sh` / `uninstall.sh` (user-level, no root, `--purge` optional), desktop entry, icon.
- [x] README, `docs/architecture.md`, `docs/hardware.md`, `docs/math.md`, `NOTICE.md`, MIT licence,
      OFL text for the bundled fonts.
- [x] Tests: 95, run with `QT_QPA_PLATFORM=offscreen python3 -m unittest discover tests`.

### Part of Tessera (2026-12-27)
- [x] DETOUR now lives in the Tessera repo (`detour/`) and opens from Tessera's **Apps** button (or the
      tray's "Keypad apps" menu), next to Whack-a-mole. Each app runs in its own window and process and
      borrows the keys with `Lend`; Tessera takes them back when the app closes. "◀ Tessera" in the top
      bar hands the keys back and closes DETOUR (the session is autosaved).
- [x] The standalone install is gone: no `~/.local/bin/detour`, and a hidden desktop entry only so the
      taskbar shows the icon. From a terminal: `PYTHONPATH=<repo> python3 -m detour`.
- [x] Fixed "DOT gets stuck" after a wall goes up: Dyna-Q's model let old outcomes outvote a new one,
      so planning kept replaying the blocked route. A one-outcome history is now replaced by a new
      outcome, and counts fade once a pair passes 40 visits. Break Its Favourite Route defaults to
      Dyna-Q+ (recovers in about 1.4 episodes over 20 runs, against 6.7 for Q-learning).
- [x] DOT is now a silver tabby cat: tail that sways, swishes while walking, wags when happy and puffs up
      on a bump; ears that flick; paws that step; paw prints (desktop only); hearts at the goal; curled
      tail while asleep. The collar replaces the antenna: amber while exploring, cyan when greedy.
