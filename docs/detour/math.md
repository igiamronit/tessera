# The maths, exactly as implemented

This page states every rule DETOUR uses, matching the code in `detour/core`. Where the code
departs from a textbook version, this page says so. Notation follows Sutton & Barto (2018):
s state, a action, r reward, s′ next state, γ discount, α step size, ε exploration rate.

## 1. The world (an MDP)

A state is a cell index `s = row·cols + col`. Actions are Up, Right, Down, Left (0–3). DOT always
knows its cell, and every dynamic depends only on the current cell and action, so the process is
Markov (`world.py`).

**Rewards** for a transition s → s′ (defaults in brackets):

- s′ terminal (goal [+1], lava [−1]): `r = terminal reward` (`terminal_mode = "replace"`), or
  `r = step + terminal reward` (`"include"`, used by Cliff Walking).
- otherwise: `r = base + entry(s′)`, where base is the step cost [−0.02], or the bump penalty
  [−0.05] if the move was blocked by a wall or the edge. entry(s′) is +0.3 for a reward tile,
  −0.3 for a hazard and −0.1 extra for mud. A cell can override its value.
- A blocked move is a self-loop. Bumping a wall while standing on a reward tile does not collect
  the tile again, because DOT did not enter it.

**Stochastic floors.** With slip probability p (`slip` everywhere, `ice_slip` [0.3] on ice), the
intended action is replaced by each perpendicular action with probability p/2. A conveyor pushes
DOT one more cell in its direction after entering it. `World.outcomes(s, a)` lists the exact
distribution `p(s′, r | s, a)`, which the planners use and the tests check.

**Episodes** end at a terminal cell (no bootstrap past it), or are *truncated* at `max_steps`
[100]. Truncation is not termination. By default the target still bootstraps from s′
(`timeout = "bootstrap"`). `"terminal"` reproduces the common mistake of treating the time limit as
terminal, for comparison. Lava in `"restart"` mode (Cliff Walking) pays the lava reward and sends
DOT back to the start without ending the episode.

## 2. Behaviour policy

ε-greedy over the legal actions L(s). With probability ε, DOT takes the *exploratory branch* and
picks uniformly from L (which may coincide with a greedy action). Otherwise it picks uniformly
among the tied-best actions G(s) (ties within 1e-12, never broken by action order):

    π(a|s) = ε/|L| + (1 − ε)/|G| · [a ∈ G]

After each finished episode `ε ← max(ε_min, ε · decay)`. The Exploration view and the amber colour
mark the exploratory branch, not merely "a non-greedy action".

## 3. One-step temporal-difference learners

All share `Q(s,a) ← Q(s,a) + α (target − Q(s,a))` with `target = r` on a true terminal, else:

| Algorithm | target (non-terminal) |
|---|---|
| Q-learning | r + γ max_b Q(s′,b) |
| SARSA | r + γ Q(s′,a′), where a′ is the action DOT will actually take next |
| Expected SARSA | r + γ Σ_b π(b\|s′) Q(s′,b) with π the ε-greedy policy above |
| Double Q-learning | with probability ½ update Q_A with target r + γ Q_B(s′, argmax_b Q_A(s′,b)), otherwise the mirror image (ties in the argmax broken at random); DOT acts on ½(Q_A + Q_B) |

α is constant, or `1/N(s,a)` with `alpha_mode = "visits"`. The Bellman panel shows these numbers
for the update DOT just made: Q_old, r, the bootstrap term, target, δ = target − Q_old and Q_new.

## 4. Eligibility traces

SARSA(λ) and Watkins Q(λ) (`_LambdaAgent`):

    δ = target − Q(s,a)
    e(s,a) ← 1 (replacing) or e(s,a) + 1 (accumulating)
    for every traced pair: Q(x,y) += α δ e(x,y);  e(x,y) ← γλ e(x,y)

A trace below 1e-4 is dropped. Watkins Q(λ) uses the Q-learning target and clears all traces when
the next action is exploratory, because the backup is no longer of the greedy policy.

## 5. Monte Carlo control

At the end of an episode, `G_t = r_{t+1} + γ G_{t+1}` is computed backwards. For each first visit
(or every visit) of (s,a): `Q(s,a) += α (G_t − Q(s,a))`, with α constant or `1/N(s,a)`. A truncated
episode uses its observed partial returns. Monte Carlo has nothing to bootstrap the missing tail
with, so those returns are biased, which is a known property of the method.

## 6. Model-based learners (from experience only)

**Dyna-Q.** After each real Q-learning update, it records the outcome in a count model
`(s,a) → {(s′, r, terminal): count}`, then performs n [`planning_steps` = 10] simulated updates.
Each picks a remembered (s,a) uniformly, samples an outcome by its observed frequency and applies
the Q-learning rule. The model is learned, so it stays correct in stochastic worlds. It also
follows a changing world. If a pair had only ever produced one outcome (seen at least twice) and
now produces a different one, the world has changed there: the old outcome is dropped and the new
one kept. This is how the textbook's last-outcome model behaves on deterministic cells. Counts are
halved once a pair has more than 40, so in random cells old experience fades. Without this, a
newly placed wall was "outvoted" by a hundred remembered successful moves, and planning kept
pulling the blocked move's value back up.

**Default learner for Break Its Favourite Route:** Dyna-Q+ with n = 20 and κ = 0.003. Over 20
seeds it recovers in 1.4 ± 0.3 episodes after the top route is blocked, against 6.7 ± 0.7 for
Q-learning. Over 270 random wall edits that kept the goal reachable, it hit the 100-step time
limit 3 times; Q-learning hit it 131 times.

**Dyna-Q+** (κ > 0) adds `κ √τ` to planned rewards, where τ is the number of real steps since
(s,a) was last tried. A quarter of planning updates may also pick an action never tried in a
visited state, modelled as a self-loop with reward 0. This differs from the textbook, which
considers all untried actions always. The bonus drives DOT to re-check old transitions, which is
why it finds the new gap in the Blocking Maze.

**Prioritized sweeping** keeps the same count model plus predecessor lists. After a real step, the
pair's priority is |expected target − Q|. Planning pops the highest-priority pair, sets it to its
expected backup under the model, and pushes predecessors whose priority exceeds θ = 1e-4.

## 7. Planners (the referee)

Only these read the true model `p(s′, r | s, a)`:

    q(s,a) = Σ p(s′,r|s,a) [r + γ V(s′)]   (no γV(s′) past a terminal)

- **Value iteration** performs synchronous sweeps `V(s) ← max_a q(s,a)` until max |ΔV| < θ [1e-6].
- **Policy iteration** alternates iterative policy evaluation with greedy improvement until the
  policy is stable.

`planning.solve()` is also the *referee*. It provides the optimal return used by the adaptation
metrics and the "optimal?" checks. It never influences what a learning agent does.

## 8. Policy gradients

These agents keep preferences H(s,a) and act by softmax: `π(a|s) = exp H(s,a) / Σ_b exp H(s,b)`
over the legal actions, with ε = 0. The update direction is `∇ log π(a|s) = 1[b=a] − π(b|s)` for
each b.

- **REINFORCE with baseline** (end of episode): `δ_t = G_t − V(s_t)`, `V(s_t) += α δ_t`,
  `H(s_t,·) += α γ^t δ_t ∇log π`.
- **One-step actor-critic**: `δ = r + γ V(s′) − V(s)` (no bootstrap on a terminal),
  `V(s) += α δ`, `H(s,·) += α δ ∇log π`. The textbook's γ^t factor is omitted, as is common.

The Q view shows h(s,a) for these agents, and the Values view shows the critic V(s).

## 9. Linear function approximation

Linear Q has `Q(s,a) = w_a · x(s)`, with three binary features per state: its row, its column and a
bias. That is 4 × (rows + cols + 1) weights instead of 4 × rows × cols values. Semi-gradient
Q-learning updates each active weight by `α/3 · δ`, so the effective step is α. Because cells in
the same row or column share weights, a change in one place moves the values of others. That is
generalisation, and the reason it can't represent every value function exactly.

## 10. Human feedback

A press adds reward h (±0.5) to recent transitions:

- **last** (default): the last transition, weight 1.
- **window**: the last 3, weight 1 each.
- **trace**: the last 8, with weights 0.6^k going back.

A TD update is linear in r, so adding h to a reward already learned from is the same as one more
step of `α · weight · h` on those pairs (`Agent.apply_bonus`). Monte Carlo and REINFORCE instead add h
to the stored rewards of the current episode before they learn from it. The environment return and
the human reward are tracked separately in the metrics.

## 11. When the world changes

An edit is recorded with the world version. What DOT does with its old knowledge is a choice
(`on_change`):

- **preserve**: keep everything (it must discover the change).
- **affected**: reset the pairs that start in an edited cell, and those whose move, slip or
  conveyor push could land in one (`world.affected_pairs`). Model entries for them are dropped too.
- **reset**: start over.

Model-free agents are never told about an edit. Planners are told and re-plan.

**Adaptation metrics** (`metrics.adaptation_report`) for change k at episode e₀:

- Episodes to first success after e₀, and the steps that took.
- **Recovery**: episodes until the greedy policy's return matches the referee's optimal return for
  the new world for 5 consecutive episodes.
- Success and return over the 20 episodes before the change and the latest 20 after it.

## 12. Statistics in the Arena

Every variant runs with the same seeds (base, base+1, …), so differences come from the algorithms,
not the luck of the draw. For a metric with per-run values x₁…x_n:

    mean ± t_{0.975, n−1} · s / √n

where s is the sample standard deviation. This is a 95% confidence interval for the mean over seeds.
Learning curves are smoothed per run (moving average) before averaging. With one run, no interval is
shown. The Arena's verdict calls a difference clear only when the best two variants' intervals do
not overlap. Otherwise it says the data don't clearly separate them. Overlap is a conservative test,
and it does not prove the two learners are equal.
