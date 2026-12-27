# DETOUR

**Teach a cat. Change its world. Watch it adapt.**

DETOUR is a reinforcement-learning lab you can touch. A small cat called DOT learns to cross a
grid world by trial and error. You can watch every update it makes, rewind it, and change the world
under its feet. On a Logitech MX Keypad the 3×3 keys *are* the world: press a key to drop a wall on
DOT's favourite route and watch it find a detour. Without a keypad, everything runs in an on-screen
twin of the device.

DETOUR is one of Tessera's keypad apps. Open it from Tessera's **Apps** button (or **Keypad apps**
in the tray menu). It opens in its own window and borrows the keypad from Tessera through its D-Bus
`Lend` method; **◀ Tessera** in the top bar, or closing the window, gives the keys back. Your session
is saved automatically and comes back next time.

## Running it

DETOUR needs nothing beyond Tessera's own requirements (Python 3.10+ and PyQt6). Pillow
(`python3-pil`) is optional and only needed for GIF export. Tessera's `install.sh` adds a hidden
desktop entry and the icon; there is no separate install.

From a terminal, in the repository folder:

```sh
python3 -m detour              # the app (borrows the keypad if Tessera lends it)
python3 -m detour --simulate   # on-screen keypad only
python3 -m detour --connect    # take the keypad as soon as the window opens (what Tessera's button does)
```

## What's inside

| Area | What you can do |
|---|---|
| **Playground** | Edit the world with tools (wall, lava, goal, reward, hazard, mud, ice, conveyor), train, step, rewind. Ten visualisations: world, values V(s), policy, Q-values, visits, TD error, exploration, paths, decision margin, reward map. Each has a legend. |
| **Break Its Favourite Route** | Block the route DOT prefers and measure how it adapts: episodes until it succeeds again, until its greedy route is optimal again, and the reward it lost. Choose whether DOT keeps, partly forgets or completely forgets what it learned when the world changes. |
| **Time Machine** | Every transition and table update is recorded. Scrub the timeline, review any past moment exactly, restore it, or branch a new experiment from it. |
| **Interactive Bellman equation** | The inspector shows the update DOT just made as an equation with live numbers. Click a term to highlight where it comes from on the grid. |
| **Human Teacher** | Reward or punish DOT's last move yourself with the thumb buttons, the keyboard (`+`/`-`) or, in Teach mode, the keypad's page buttons. |
| **Algorithm Arena** | Race up to four learners side by side, live, or run many seeds and compare learning curves with 95% confidence intervals. Seeds are shared across variants so the comparison is fair. Also compares adaptation to a scheduled world change. |
| **Experiments** | 13 guided experiments (below) plus a random-world generator with presets: easy, medium, difficult, stochastic, deceptive reward, non-stationary. |
| **Challenges** | You vs Machine, Predict the Agent, Hardest World, Ten Presses, Sabotage, Guess the Algorithm. |
| **Learning Lab** | Small interactive demos: discounting, ε-greedy, learning rate, value iteration sweep by sweep, and a glossary. |
| **Export** | PNG screenshot, animated GIF (and MP4 with ffmpeg) of the latest episode, CSV metrics, Q-table and transitions, JSON experiment definition, and a Markdown summary. |

**Algorithms:** random policy, Q-learning, SARSA, Expected SARSA, Monte Carlo control,
value iteration, policy iteration, Double Q-learning, SARSA(λ), Watkins Q(λ), Dyna-Q / Dyna-Q+,
prioritized sweeping, REINFORCE (with baseline), one-step actor-critic, and linear Q-learning with
function approximation. DQN is not implemented (see [PROGRESS.md](PROGRESS.md)).

### The experiments

| # | Experiment | Question |
|---|---|---|
| 1 | First Steps | Watch an untrained cat discover a goal by trial and error. |
| 2 | Break Its Favourite Route | Let DOT learn a route, then block it and watch it adapt. |
| 3 | The Exploration Trap | A small reward nearby, a bigger one further away. Does DOT ever find it? |
| 4 | The Shortcut | A short route along lava, or a safe detour, on a floor that sometimes slips. |
| 5 | Cliff Walking | Sutton & Barto's classic: SARSA walks safely, Q-learning walks the edge. |
| 6 | The Discounting Dilemma | A small reward right here, or a big one five steps away? |
| 7 | Optimism Pays | A purely greedy agent that explores anyway, because it expects too much. |
| 8 | The Unreliable Floor | Ice in the middle: actions there slide sideways half the time. |
| 9 | The Human Teacher | No reward anywhere. Teach DOT to reach the marked cell yourself. |
| 10 | Reward Hacking | A reward tile meant to encourage DOT. It finds a better use for it. |
| 11 | The Moving Goal | Learn where the goal is. Then move it. |
| 12 | The Frozen Brain | Freeze learning, change the world, and watch a fixed policy fail. |
| 13 | The Blocking Maze | Sutton & Barto's Dyna example: the gap in the wall moves. |

Every quantitative claim in an experiment's text is checked by
`tools/detour_verify_experiments.py` over many seeds.

## The keypad

| Input | Train mode | Edit mode |
|---|---|---|
| Tap a key | Wall on/off (empty floor only) | Apply the current tool |
| Double-press | Cycle reward → hazard → floor | Place the goal |
| Hold | Inspect the cell | Cycle the cell's type |
| Left / right page button | Previous / next visualisation | Previous / next tool |
| Hold left page button | Switch mode: Train → Edit → Teach → Inspect | |
| Hold right page button | Play / pause | |

In Teach mode the page buttons are ✗ and ✓ feedback. A tap is reported only after the double-press
window has passed (260 ms by default, adjustable in Settings), so a double press never also counts
as a tap. Worlds larger than 3×3 show a window that follows DOT.

The keypad redraws about 30 keys a second, so while it shows DOT, animated play is slowed to a pace
it can show smoothly (Settings → Keypad pace; Smooth = 2.5 moves a second). Fast training is never
slowed.

If the keypad is unplugged mid-run, DETOUR carries on in the simulator without losing anything,
and offers to reconnect when it comes back. When the screen locks or the computer suspends, DETOUR
releases the keypad (Tessera needs it to unlock) and takes it back afterwards.

## Keyboard

`Space` play/pause · `→` / `.` step · `←` step back · `E` run an episode · `R` reset the episode ·
`F` freeze learning · `M` keypad/world view · `1`–`0` visualisations · `V S G W L B H T I C X` tools ·
`+` / `-` reward/punish · `P` presentation mode · `Ctrl+K` command palette · `Ctrl+Z` / `Ctrl+Shift+Z`
undo/redo · `Ctrl+S` save · `Ctrl+O` open · `Ctrl+E` export · `Ctrl+L` lock editing · `F11` full screen.

## Command line

Run these from the repository folder:

```sh
python3 -m detour train -w break_route -a sarsa -e 300 --csv curve.csv
python3 -m detour compare -w cliff_walking --algorithms qlearning,sarsa,expected_sarsa --runs 30
python3 -m detour compare -w break_route -x     # the experiment's own comparison and world change
python3 -m detour replay saved.detour --episode 12 --animate
python3 -m detour export saved.detour --metrics m.csv --qtable q.csv
python3 -m detour experiments                   # list them
```

## Privacy and safety

- **No network.** DETOUR makes no network requests and has no telemetry. Everything stays in
  `~/.local/share/detour` (experiments, autosave) and `~/.config/detour` (settings).
- **Keypad.** DETOUR talks only to the MX Keypad's own hidraw device. It never sends input to other
  applications, and it never types passwords or unlocks anything.
- **Tessera.** DETOUR only calls Tessera's public `Lend`, `Reclaim`, `Status` and `Show` methods. It
  never stops Tessera and never touches Tessera's files.

## More

- [architecture.md](architecture.md): how the code is organised and why
- [hardware.md](hardware.md): the keypad protocol, LCD rendering and sharing it with Tessera
- [math.md](math.md): the update rules, exactly as implemented
- [PROGRESS.md](PROGRESS.md): what is done, what is partial, what is missing
- [NOTICE.md](NOTICE.md): third-party credits and licences

Tests: `QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -t .` (the `test_detour_*` files).
