"""The curated experiments.

Each one is a ready-to-run world, algorithm and parameters, an optional
guided walkthrough, and a plain explanation of what it shows. Where a concept
needs a comparison, ``compare`` lists the variants the Algorithm Arena runs.

Every claim in these texts was checked with headless runs over many seeds
(tools/detour_verify_experiments.py); where the result depends on luck the text says so.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .agents import Params
from .session import Session
from .world import World

CLIFF = "\n".join([" ".join(["."] * 12)] * 3) + "\nS " + " ".join(["L"] * 10) + " G"
BLOCKING = """
. . . . . . . . G
. . . . . . . . .
. . . . . . . . .
# # # # # # # # .
. . . . . . . . .
. . . S . . . . .
"""


@dataclass
class Step:
    say: str
    wait: Optional[dict] = None     # {"episodes": n} | {"cell": [r, c, kind]} | {"start": [r, c]}
                                    # | {"optimal": True} | {"feedback": n} | {"frozen": bool}
    do: Optional[dict] = None       # a button: {"label": str, "action": "train", "episodes": n} ...


@dataclass
class Variant:
    label: str
    algo: str
    params: dict = field(default_factory=dict)
    on_change: str = ""             # "", "preserve", "affected" or "reset"


@dataclass
class Experiment:
    key: str
    number: int
    title: str
    blurb: str
    concept: str
    world: str
    world_opts: dict = field(default_factory=dict)
    algo: str = "qlearning"
    params: dict = field(default_factory=dict)
    on_change: str = "preserve"
    guide: list = field(default_factory=list)
    explain: str = ""
    compare: list = field(default_factory=list)
    compare_episodes: int = 300
    teacher: bool = False
    accent: str = "agent"           # colour role for the thumbnail
    change: Optional[dict] = None   # a scheduled world change for Arena comparisons (see arena.apply_change)
    compare_steps: int = 0          # Arena budget in environment steps instead of episodes

    def make_world(self) -> World:
        w = World.parse(self.world, name=self.title, **self.world_opts)
        return w

    def make_session(self, seed: int = 0) -> Session:
        p = Params().copy(**self.params)
        s = Session(self.make_world(), self.algo, p, seed=seed, name=self.title)
        s.on_change = self.on_change
        return s


E = Experiment
EXPERIMENTS: list[Experiment] = [
    E("first_steps", 1, "First Steps",
      "Watch an untrained cat discover a goal by trial and error.",
      "Trial and error, reward, and how value spreads backwards from the goal.",
      """
      . . G
      . # .
      S . .
      """,
      params={"alpha": 0.2, "epsilon_decay": 0.95},
      guide=[
          Step("DOT knows nothing about this world. Every action looks equally good, so it wanders.",
               do={"label": "Play", "action": "play"}),
          Step("Switch to Values. Each time DOT reaches the goal, the cells it came through gain value. "
               "The values spread backwards one step per visit.", wait={"episodes": 10}),
          Step("Now switch to Policy. The arrows are DOT's current best guess in each cell, and they "
               "settle into a route.", wait={"episodes": 40}),
          Step("Done. DOT learned a shortest route without ever being told where the goal was."),
      ],
      explain="Q-learning starts with every action value at zero. The first episodes are random walks. "
              "Reaching the goal gives +1, and each update moves Q(s,a) towards r + γ·max Q(s′,·). "
              "That carries the goal's value back to the cells before it, one step per visit. Exploration "
              "decays, so the agent spends more and more time on the route it believes is best."),

    E("break_route", 2, "Break Its Favourite Route",
      "Let DOT learn a route, then block it with your finger and watch it adapt.",
      "Non-stationary environments, stale value estimates, and adaptation without retraining.",
      """
      . . .
      S # G
      . m .
      """,
      algo="dyna_q",
      params={"alpha": 0.2, "epsilon_decay": 0.93, "epsilon_min": 0.05, "planning_steps": 20, "kappa": 0.003},
      guide=[
          Step("Two routes lead from the start to the goal. The top one is cheaper: the bottom one crosses "
               "rough terrain, which costs extra.", do={"label": "Train 60 episodes", "action": "train",
                                                       "episodes": 60}),
          Step("DOT now prefers the top route. Look at the Policy view to see it.", wait={"episodes": 60}),
          Step("Block the route: press the top-middle key (or click that cell) to place a wall.",
               wait={"cell": [0, 1, "wall"]}),
          Step("DOT still believes in the old route. It bumps into the new wall: that move now does something "
               "new, so DOT fixes its mental map and replans. The old values drain away in a few moves. "
               "Nothing was reset.", do={"label": "Play", "action": "play"}),
          Step("Watch the lower route take over. The Adaptation panel measures how long recovery took.",
               wait={"optimal": True}),
          Step("Recovered. The ghost trail shows the route DOT used to take."),
      ],
      explain="DOT learns with Dyna-Q+: Q-learning plus a small map of what each move did, which it replays "
              "20 times per real step to plan, and a small curiosity bonus for moves it has not tried in a while. "
              "When the wall appears, the bump contradicts the map, so DOT re-learns that move and replans: the "
              "top route's values drain in a few moves. Plain Q-learning has no map. It has to unlearn the old "
              "route one real step at a time, and it can sit in the corner for hundreds of steps. Recovery is "
              "measured from the edit until the greedy policy earns the new optimal return for 5 episodes in a "
              "row.",
      compare=[Variant("Dyna-Q+ (map + curiosity)", "dyna_q",
                       {"alpha": 0.2, "epsilon_decay": 0.93, "planning_steps": 20, "kappa": 0.003}, "preserve"),
               Variant("Q-learning, keeps what it learned", "qlearning", {"alpha": 0.2, "epsilon_decay": 0.93},
                       "preserve"),
               Variant("Q-learning, forgets everything", "qlearning", {"alpha": 0.2, "epsilon_decay": 0.93},
                       "reset")],
      change={"episodes": 60, "cells": [[0, 1, "wall"]], "what": "blocked the top route"},
      compare_episodes=140),

    E("exploration_trap", 3, "The Exploration Trap",
      "A small reward nearby, a bigger one further away. Does DOT ever find it?",
      "Exploration vs exploitation: a greedy agent locks onto the first reward it finds.",
      "G:0.2 . S . . . G",
      world_opts={"step": -0.01},
      params={"epsilon": 0.05, "epsilon_decay": 1.0, "epsilon_min": 0.05},
      guide=[
          Step("The goal on the left is worth 0.2. The goal on the right is worth 1.0 but is further away. "
               "DOT explores only 5% of the time.", do={"label": "Train 200 episodes", "action": "train",
                                                          "episodes": 200}),
          Step("DOT almost always settles for the small goal: once it pays off, nothing pushes DOT to look "
               "further. Open the Arena to compare with decaying exploration over 20 seeds.",
               wait={"episodes": 200}),
      ],
      explain="With ε = 0.05 the agent rarely takes more than a step or two in the unexplored direction, so the "
              "big goal is almost never discovered. Starting with ε = 1 and decaying it finds the big goal in "
              "most seeds (about 3 in 4 in our checks), but not all. That is why the Arena reports many seeds "
              "with confidence intervals.",
      compare=[Variant("ε = 0.05 constant", "qlearning", {"epsilon": 0.05, "epsilon_decay": 1.0}),
               Variant("ε 1 → 0.05, decay 0.99", "qlearning", {"epsilon": 1.0, "epsilon_decay": 0.99})],
      compare_episodes=400, accent="explore"),

    E("shortcut", 4, "The Shortcut",
      "A short route along lava, or a safe detour, on a floor that sometimes slips.",
      "Risk under stochastic transitions: expected return, not the happy path.",
      """
      . . . . .
      S . . . G
      L L L L L
      """,
      world_opts={"slip": 0.2},
      algo="value_iteration",
      guide=[
          Step("Each move slips sideways 20% of the time. Walking along the lava is shorter, but a slip there "
               "is fatal.", do={"label": "Plan", "action": "play"}),
          Step("Value iteration knows the true model. It sweeps every state and converges in a few sweeps: "
               "the safe route along the top wins.", wait={"optimal": True}),
          Step("Try Settings → Dynamics → slip 0 and plan again: without slips the direct route is best."),
      ],
      explain="The optimal policy maximises expected discounted return. With a 20% slip, walking beside the "
              "lava risks −1 with probability 0.1 on every step, so the policy climbs to the top row first. "
              "This is a planner (model-based): it reads the transition probabilities and needs no "
              "experience."),

    E("cliff_walking", 5, "Cliff Walking",
      "Sutton & Barto's classic: SARSA walks safely, Q-learning walks the edge.",
      "On-policy vs off-policy learning under constant exploration.",
      CLIFF,
      world_opts={"step": -1.0, "lava": -100.0, "goal": 0.0, "terminal_mode": "include",
                  "lava_mode": "restart", "max_steps": 1000},
      params={"alpha": 0.5, "gamma": 1.0, "epsilon": 0.1, "epsilon_decay": 1.0, "epsilon_min": 0.1},
      guide=[
          Step("A 4×12 world (larger than the keypad: the keys show a window that follows DOT). Falling off "
               "the cliff costs −100 and sends DOT back to the start.",
               do={"label": "Train 300 episodes", "action": "train", "episodes": 300}),
          Step("Q-learning learns the optimal path right along the cliff edge, but with ε = 0.1 it keeps "
               "falling off while it trains. Compare with SARSA in the Arena.", wait={"episodes": 300}),
      ],
      explain="Q-learning learns the value of the greedy policy (off-policy), so it learns the shortest path "
              "beside the cliff, even though its ε-greedy behaviour often falls off: about −50 per episode "
              "while training (20 seeds, last 50 of 500 episodes). SARSA learns the value of the policy it "
              "actually follows, including the exploration, so it prefers the safer path further from the "
              "edge: about −25 per episode. That is the pattern of Figure 6.4 in Sutton & Barto (2018).",
      compare=[Variant("Q-learning", "qlearning"), Variant("SARSA", "sarsa"),
               Variant("Expected SARSA", "expected_sarsa")],
      compare_episodes=500, accent="danger"),

    E("discounting", 6, "The Discounting Dilemma",
      "A small reward right here, or a big one five steps away?",
      "The discount factor γ trades near rewards against far ones.",
      "G:0.3 S . . . . G",
      world_opts={"step": 0.0},
      algo="value_iteration", params={"gamma": 0.6},
      guide=[
          Step("With γ = 0.6, a reward that arrives five steps from now is worth 0.6⁴ ≈ 0.13 of its value today.",
               do={"label": "Plan", "action": "play"}),
          Step("So DOT takes the small goal. Now raise γ to 0.9 in the inspector and plan again.",
               wait={"optimal": True}),
      ],
      explain="The return is r₁ + γr₂ + γ²r₃ + … The far goal is five steps away, so its reward arrives as r₅ "
              "and is worth γ⁴ × 1.0 from the start: 0.6⁴ ≈ 0.13 with γ = 0.6, less than the 0.3 next door. "
              "With γ = 0.9 it is worth 0.9⁴ ≈ 0.66, so the policy flips. "
              "Nothing about the world changed, only how much the agent cares about the future.",
      compare=[Variant("γ = 0.6", "value_iteration", {"gamma": 0.6}),
               Variant("γ = 0.9", "value_iteration", {"gamma": 0.9})],
      compare_episodes=300),

    E("optimism", 7, "Optimism Pays",
      "A purely greedy agent that explores anyway, because it expects too much.",
      "Optimistic initial values as a systematic exploration strategy.",
      """
      . . . . G
      . # # # .
      S . G:0.2 # .
      """,
      world_opts={"step": 0.0},
      params={"epsilon": 0.0, "epsilon_decay": 1.0, "epsilon_min": 0.0, "q_init": 1.0},
      guide=[
          Step("ε is 0: DOT never explores at random. But every action starts at Q = 1, more than any "
               "reward here can pay.", do={"label": "Train 100 episodes", "action": "train", "episodes": 100}),
          Step("Each action it tries disappoints it, so it moves on to untried ones and ends up finding the "
               "big goal. In the Arena, the same agent with Q = 0 stops at the small goal.",
               wait={"episodes": 100}),
      ],
      explain="Optimistic initial values make every untried action look better than anything experienced. "
              "A greedy agent therefore tries each one until reality brings the estimate down, which "
              "explores systematically with no randomness. With zero initial values and no step cost, the "
              "first reward found becomes the best-known action forever.",
      compare=[Variant("Q₀ = 0, greedy", "qlearning", {"epsilon": 0.0, "epsilon_decay": 1.0, "epsilon_min": 0.0,
                                                         "q_init": 0.0}),
               Variant("Q₀ = 1, greedy", "qlearning",
                       {"epsilon": 0.0, "epsilon_decay": 1.0, "epsilon_min": 0.0, "q_init": 1.0})],
      compare_episodes=200, accent="learn"),

    E("unreliable_floor", 8, "The Unreliable Floor",
      "Ice in the middle: actions there slide sideways half the time.",
      "Stochastic transitions, and SARSA vs Expected SARSA.",
      """
      S . . .
      . i i .
      L i i .
      L . . G
      """,
      world_opts={"ice_slip": 0.5},
      algo="expected_sarsa", params={"alpha": 0.3, "epsilon_decay": 0.97},
      guide=[
          Step("On ice, half the time DOT slides sideways instead. Lava waits on the left.",
               do={"label": "Train 200 episodes", "action": "train", "episodes": 200}),
          Step("The learned route goes around the ice on the right. Open the Q-values view: actions that "
               "start on ice have lower, noisier estimates.", wait={"episodes": 200}),
      ],
      explain="With random outcomes the same action can give different results, so TD targets are noisy. "
              "Expected SARSA averages over its own next action instead of sampling it, which removes one "
              "source of noise. The Arena compares it with SARSA over many seeds.",
      compare=[Variant("SARSA", "sarsa", {"alpha": 0.3, "epsilon_decay": 0.97}),
               Variant("Expected SARSA", "expected_sarsa", {"alpha": 0.3, "epsilon_decay": 0.97})],
      compare_episodes=300),

    E("human_teacher", 9, "The Human Teacher",
      "No reward anywhere. Teach DOT to reach the marked cell with ◀ and ▶.",
      "Reward shaping by a human, and credit assignment.",
      """
      . . .
      . . .
      S . G:0
      """,
      world_opts={"step": 0.0, "bump": 0.0, "max_steps": 25},
      params={"alpha": 0.3, "epsilon": 0.3, "epsilon_decay": 1.0, "epsilon_min": 0.3},
      teacher=True,
      guide=[
          Step("The marked cell ends the episode but pays nothing, and every move is free, so the world "
               "gives no signal at all. You are the reward.", do={"label": "Play slowly", "action": "play"}),
          Step("Press ▶ (or the + key) right after a good move and ◀ (or −) after a bad one. Feedback applies "
               "to the most recent move.", wait={"feedback": 15}),
          Step("Now stop giving feedback and freeze learning. Does the behaviour persist?",
               wait={"frozen": True}),
      ],
      explain="Your presses are added to the reward of recent transitions (reward shaping). A TD update is "
              "linear in r, so feedback arriving after an update is applied as the extra step α·h it would have "
              "made. This is not RLHF: there is no learned reward model, just shaped rewards. Environment "
              "reward and human reward are tracked separately in the charts.", accent="explore"),

    E("reward_hacking", 10, "Reward Hacking",
      "A reward tile meant to encourage DOT. It finds a better use for it.",
      "Specification gaming: the agent optimises the reward, not your intent.",
      "S + . . G",
      params={"alpha": 0.2, "epsilon_decay": 0.97},
      guide=[
          Step("The reward tile pays +0.3 every time DOT steps onto it. The idea was to encourage DOT to "
               "head towards the goal.", do={"label": "Train 200 episodes", "action": "train", "episodes": 200}),
          Step("DOT walks back and forth over the tile until time runs out, and almost never finishes. "
               "By the reward we wrote, that is optimal.", wait={"episodes": 200}),
          Step("Fix it: turn the reward tile into floor (or change it to a hazard) and watch the behaviour "
               "change."),
      ],
      explain="Stepping on and off the tile earns +0.3 − 0.02 every two moves, forever. That is worth about "
              "2.7 to an agent with γ = 0.95, while the goal is worth under 0.9. The agent did what the reward "
              "said. Potential-based shaping (Ng et al., 1999) adds rewards that cannot create such loops.",
      accent="reward"),

    E("moving_goal", 11, "The Moving Goal",
      "Learn where the goal is. Then move it.",
      "Adaptation when the reward moves, with and without a model.",
      """
      S . . . .
      . # . # .
      . . . . .
      . # . # .
      . . . . G
      """,
      params={"alpha": 0.3, "epsilon_decay": 0.95, "epsilon_min": 0.1},
      guide=[
          Step("Train until DOT goes straight for the bottom-right corner.",
               do={"label": "Train 80 episodes", "action": "train", "episodes": 80}),
          Step("Move the goal: pick the Goal tool and place it in the top-right corner, then erase the old one.",
               wait={"cell": [0, 4, "goal"]}),
          Step("The old goal's value lingers and DOT keeps visiting the empty corner. Compare Q-learning with "
               "Dyna-Q+ in the Arena."),
      ],
      explain="Moving the goal invalidates every value that pointed at it. A model-free learner has to "
              "physically revisit those states to correct them. Dyna-Q replays remembered transitions, which "
              "spreads corrections quickly once it has seen the new layout. Dyna-Q+ adds a bonus for "
              "revisiting old transitions, so it notices changes sooner.",
      compare=[Variant("Q-learning", "qlearning", {"alpha": 0.3, "epsilon_decay": 0.95, "epsilon_min": 0.1}),
               Variant("Dyna-Q+", "dyna_q", {"alpha": 0.3, "epsilon_decay": 0.95, "epsilon_min": 0.1,
                                             "kappa": 0.001})],
      change={"episodes": 80, "cells": [[4, 4, "floor"], [0, 4, "goal"]], "what": "moved the goal"},
      compare_episodes=200),

    E("frozen_brain", 12, "The Frozen Brain",
      "Freeze learning, change the world, and watch a fixed policy fail.",
      "The difference between acting on a policy and learning from experience.",
      """
      . . .
      S # G
      . m .
      """,
      params={"alpha": 0.2, "epsilon_decay": 0.93},
      guide=[
          Step("Train DOT on the top route.", do={"label": "Train 60 episodes", "action": "train", "episodes": 60}),
          Step("Freeze learning (the snowflake in the control bar). DOT now acts greedily and learns nothing.",
               wait={"frozen": True}),
          Step("Block the top route by pressing the top-middle key.", wait={"cell": [0, 1, "wall"]}),
          Step("DOT walks into the wall until time runs out, every episode. Unfreeze it and it adapts within a "
               "few episodes."),
      ],
      explain="A policy is a fixed mapping from states to actions. Without learning, nothing that happens can "
              "change it, so it repeats the same failing action. Learning is what turns surprises (TD errors) "
              "into new behaviour."),

    E("blocking_maze", 13, "The Blocking Maze",
      "Sutton & Barto's Dyna example: the gap in the wall moves.",
      "Model-based learning with Dyna-Q, and why Dyna-Q+ explores old transitions.",
      BLOCKING,
      world_opts={"step": 0.0, "bump": 0.0, "max_steps": 3000},
      algo="dyna_q", params={"alpha": 1.0, "epsilon": 0.1, "epsilon_decay": 1.0, "epsilon_min": 0.1,
                             "planning_steps": 10, "kappa": 0.001},
      guide=[
          Step("Dyna-Q+ learns a model from its own experience and plans with it: 10 imagined updates per "
               "real step.", do={"label": "Train 1000 steps", "action": "train", "steps": 1000}),
          Step("Move the gap: put a wall in the right gap (row 4, last column) and erase the leftmost wall.",
               wait={"cell": [3, 8, "wall"]}),
          Step("Its model still has the old gap. The exploration bonus κ√τ makes it re-test transitions it "
               "has not tried in a while, so it finds the new way round."),
      ],
      explain="Dyna-Q's model is only as good as its experience. When the right-hand gap closes, the model "
              "still predicts it is open until the agent tries it again. Dyna-Q+ adds κ√τ to the planned reward "
              "of transitions not tried for τ steps, which drives it to re-check them (Sutton & Barto, 2018, "
              "§8.3). Over 30 seeds, Dyna-Q+ reached the goal 77 ± 3 times in the 2000 steps after the "
              "change; plain Dyna-Q 27 ± 14 times, and never in half of the runs: without the bonus it rarely "
              "looks for the new gap.",
      compare=[Variant("Dyna-Q", "dyna_q", {"alpha": 1.0, "epsilon": 0.1, "epsilon_decay": 1.0,
                                            "epsilon_min": 0.1, "planning_steps": 10, "kappa": 0.0}),
               Variant("Dyna-Q+", "dyna_q", {"alpha": 1.0, "epsilon": 0.1, "epsilon_decay": 1.0,
                                             "epsilon_min": 0.1, "planning_steps": 10, "kappa": 0.001}),
               Variant("Q-learning", "qlearning", {"alpha": 0.5, "epsilon": 0.1, "epsilon_decay": 1.0,
                                                   "epsilon_min": 0.1})],
      change={"steps": 1000, "cells": [[3, 0, "floor"], [3, 8, "wall"]], "what": "moved the gap"},
      compare_steps=3000, accent="learn"),
]

BY_KEY = {e.key: e for e in EXPERIMENTS}

# Named worlds for the CLI and the world menu
WORLDS = {e.key: e for e in EXPERIMENTS}


def get(key: str) -> Experiment:
    if key not in BY_KEY:
        raise KeyError(f"unknown experiment {key!r}; try one of: {', '.join(BY_KEY)}")
    return BY_KEY[key]
