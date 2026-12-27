"""The interactive Bellman inspector.

Shows the update rule of the current algorithm with the actual numbers of a
recorded event substituted in. Terms are clickable: they light up the
matching state, action or next-state values on the stage. All numbers come
from the recorded Update and the reconstructed tables just before it.
"""

from __future__ import annotations

import time
from typing import Optional

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFontMetricsF, QPainter, QPen
from PyQt6.QtWidgets import QSizePolicy, QWidget

from ..core.agents import argmax_set, egreedy_probs
from ..core.world import ACTION_ARROWS, ACTION_NAMES
from . import art
from . import theme as T

RULES = {
    "qlearning": ("Q-learning", [("Q(s,a)", "q"), (" ← ", None), ("Q(s,a)", "q"), (" + ", None), ("α", "alpha"),
                                 ("[", None), ("r", "r"), (" + ", None), ("γ", "gamma"), ("·", None),
                                 ("max", "boot"), ("ₐ′ Q(s′,a′)", "boot"), (" − ", None), ("Q(s,a)", "q"), ("]", None)]),
    "dyna_q": ("Dyna-Q (real step)", None),
    "sarsa": ("SARSA", [("Q(s,a)", "q"), (" ← ", None), ("Q(s,a)", "q"), (" + ", None), ("α", "alpha"), ("[", None),
                        ("r", "r"), (" + ", None), ("γ", "gamma"), ("·", None), ("Q(s′,a′)", "boot"), (" − ", None),
                        ("Q(s,a)", "q"), ("]", None)]),
    "expected_sarsa": ("Expected SARSA", [("Q(s,a)", "q"), (" ← ", None), ("Q(s,a)", "q"), (" + ", None),
                                          ("α", "alpha"), ("[", None), ("r", "r"), (" + ", None), ("γ", "gamma"),
                                          ("·", None), ("Σₐ′ π(a′|s′) Q(s′,a′)", "boot"), (" − ", None),
                                          ("Q(s,a)", "q"), ("]", None)]),
    "double_q": ("Double Q-learning", [("Q₁(s,a)", "q"), (" ← ", None), ("Q₁(s,a)", "q"), (" + ", None),
                                       ("α", "alpha"), ("[", None), ("r", "r"), (" + ", None), ("γ", "gamma"),
                                       ("·", None), ("Q₂(s′, argmax Q₁(s′,·))", "boot"), (" − ", None),
                                       ("Q₁(s,a)", "q"), ("]", None)]),
    "sarsa_lambda": ("SARSA(λ)", [("δ", "td"), (" = ", None), ("r", "r"), (" + ", None), ("γ", "gamma"),
                                  ("Q(s′,a′)", "boot"), (" − ", None), ("Q(s,a)", "q"), (";  Q ← Q + ", None),
                                  ("α", "alpha"), ("δ", "td"), ("·e", None)]),
    "q_lambda": ("Watkins Q(λ)", [("δ", "td"), (" = ", None), ("r", "r"), (" + ", None), ("γ", "gamma"),
                                  ("max Q(s′,·)", "boot"), (" − ", None), ("Q(s,a)", "q"), (";  Q ← Q + ", None),
                                  ("α", "alpha"), ("δ", "td"), ("·e", None)]),
}
RULES["dyna_q"] = ("Dyna-Q", RULES["qlearning"][1])
RULES["prioritized_sweeping"] = ("Prioritized sweeping", RULES["qlearning"][1])
RULES["linear_q"] = ("Linear Q (shared weights)", [("w", "q"), (" ← ", None), ("w", "q"), (" + ", None),
                                                   ("α", "alpha"), ("[", None), ("r", "r"), (" + ", None),
                                                   ("γ", "gamma"), ("·", None), ("max Q(s′,·)", "boot"),
                                                   (" − ", None), ("Q(s,a)", "q"), ("]", None), ("·φ(s)", None)])
RULES["actor_critic"] = ("Actor-critic", [("δ", "td"), (" = ", None), ("r", "r"), (" + ", None), ("γ", "gamma"),
                                          ("V(s′)", "boot"), (" − ", None), ("V(s)", "q"), (";  h ← h + ", None),
                                          ("α", "alpha"), ("δ", "td"), ("∇log π", None)])

BOOT_WORDS = {"max": "the best action value in s′", "sample": "the value of the next action DOT actually chose",
              "expect": "the average over its ε-greedy policy in s′", "double": "the other table's value of "
              "the action the first table prefers", "none": "nothing: s′ is terminal"}


class Seg:
    __slots__ = ("text", "key", "color", "mono", "rect", "weight", "size", "_stage")

    def __init__(self, text, key=None, color=T.TEXT, mono=True, weight=500, size=13.5):
        self.text, self.key, self.color, self.mono, self.weight, self.size = text, key, color, mono, weight, size
        self.rect = QRectF()
        self._stage = 0


class BellmanView(QWidget):
    term_clicked = pyqtSignal(str)     # key of the clicked term ("" to clear)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.level = "standard"          # beginner / standard / detailed
        self.lines: list = []            # list of list[Seg]
        self.title = ""
        self.subtitle = ""
        self.active_key = ""
        self.hover_key = ""
        self.reveal_t0 = 0.0
        self.reveal_n = 0                # how many reveal stages exist
        self.bar = None                  # (old, new) for the before/after bar
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self._h = 120

    def _tick(self):
        if time.perf_counter() - self.reveal_t0 > 1.6:
            self.timer.stop()
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(300, self._h)

    def minimumSizeHint(self) -> QSize:
        return QSize(260, self._h)

    # ---- content ------------------------------------------------------------
    def show_record(self, rec, sess, q_before: Optional[list], animate: bool) -> None:
        """q_before: n×4 action values just before the event (for the next-state terms)."""
        self.lines = []
        self.bar = None
        if rec is None:
            self.title, self.subtitle = "No update yet", "Press Step or Play: each transition's update appears here."
            self._finish(False)
            return
        u = rec.u
        w = sess.world if rec.ver == sess.world.version else None
        world = w or sess.world
        rc = world.rc
        algo = sess.algo
        label = RULES.get(algo, (sess.agent.label, None))[0]
        where = f"event {rec.i} · episode {rec.ep}" + (f" · t {rec.t}" if rec.kind == "step" else "")
        if rec.kind == "edit":
            self.title, self.subtitle = "The world changed", where
            self._para(rec.note or "Edit", T.TEXT, 13.5, 600)
            n = len(rec.changes)
            self._para(f"{n} action value(s) were reset to their initial value." if n else
                       "Learned values were kept: DOT has to discover the change by experience.", T.TEXT2)
            self._finish(animate)
            return
        if rec.kind in ("sweep", "improve"):
            self._sweep(rec, sess, where)
            self._finish(animate)
            return
        if rec.kind == "feedback":
            self.title, self.subtitle = "Human feedback", where
            h = rec.rh
            col = T.pos_color() if h > 0 else T.neg_color()
            self._line([Seg("h", "r", col), Seg(" = ", None, T.TEXT3), Seg(art.fmt(h), "r", col)])
            if u is not None and u.changes:
                for (_, s, a, old, new) in u.changes[:4]:
                    self._line([Seg(f"Q({_cell(rc(s))},{ACTION_ARROWS[a]})", "q", T.VIOLET), Seg("  ", None),
                                Seg(f"{art.fmt(old, 3)} → {art.fmt(new, 3)}", None, T.TEXT)])
                self._para("Reward shaping: a TD update is linear in r, so adding h to a reward already learned "
                           "from is one extra step of α·weight·h. This is not RLHF: no reward model is learned.",
                           T.TEXT3, 11.5)
            else:
                self._para(u.note if u else "No update.", T.TEXT2)
            self._finish(animate)
            return
        if rec.kind == "end":
            self.title, self.subtitle = "Monte Carlo update", where
            self._line([Seg("Q(s,a)", "q", T.VIOLET), Seg(" ← ", None, T.TEXT3), Seg("Q(s,a)", "q", T.VIOLET),
                        Seg(" + ", None, T.TEXT3), Seg("α", "alpha", T.AMBER), Seg("[", None, T.TEXT3),
                        Seg("G", "r", T.MINT), Seg(" − ", None, T.TEXT3), Seg("Q(s,a)", "q", T.VIOLET),
                        Seg("]", None, T.TEXT3)])
            self._para("At the end of an episode, each " + ("first " if sess.params.mc_visit == "first" else "") +
                       "visit to (s,a) moves towards the actual discounted return G that followed it. "
                       "No bootstrapping: G is what really happened.", T.TEXT2, 12)
            for (_, s, a, old, new) in (u.changes if u else ())[:6]:
                self._line([Seg(f"({_cell(rc(s))}) {ACTION_ARROWS[a]}", None, T.TEXT2, size=12),
                            Seg(f"  {art.fmt(old, 3)} → {art.fmt(new, 3)}", None, T.TEXT, size=12)])
            if u and len(u.changes) > 6:
                self._para(f"…and {len(u.changes) - 6} more.", T.TEXT3, 11.5)
            self._finish(animate)
            return
        # an environment step
        s, a, s2, r = rec.s, rec.a, rec.s2, rec.r
        self.title = f"{label} update"
        self.subtitle = where
        if u is None or u.kind != "td":
            self._line([Seg(f"s = {_cell(rc(s))}  a = {ACTION_ARROWS[a]}  r = {art.fmt(r)}  s′ = {_cell(rc(s2))}", None,
                            T.TEXT2, size=12.5)])
            why = ("Learning is frozen: DOT acts greedily and changes nothing." if sess.evaluate_only else
                   "This algorithm does not learn from single transitions." if sess.agent.family != "mc" else
                   "Monte Carlo waits until the episode ends, then learns from the whole return.")
            if sess.agent.model_based:
                why = "A converged planner just acts: its values came from the model, not from this step."
            self._para(why, T.TEXT3, 12)
            self._finish(animate)
            return
        alpha, gamma = u.alpha, u.gamma
        q_old, boot, target, td, q_new = u.q_old, u.boot, u.target, u.td, u.q_new
        terminal = u.boot_kind == "none"
        rcol = T.pos_color() if r > 0 else (T.neg_color() if r < 0 else T.TEXT)
        rule = RULES.get(algo, RULES["qlearning"])[1] or RULES["qlearning"][1]
        colors = {"q": T.VIOLET, "alpha": T.AMBER, "gamma": T.TEXT2, "r": rcol, "boot": T.AGENT, "td": T.VIOLET}
        if self.level != "beginner":
            self._line([Seg(t, k, colors.get(k, T.TEXT3) if k else T.TEXT3, weight=600 if k else 400) for t, k in rule],
                       stage=0)
        sname, s2name = _cell(rc(s)), _cell(rc(s2))
        boot_terms = self._boot_terms(u, rec, sess, q_before, s2)
        if self.level == "beginner":
            self._para(f"DOT was at {sname} and moved {ACTION_NAMES[a].lower()}"
                       + (" (a random, exploratory choice)" if rec.explored else "") + ".", T.TEXT, 13, stage=0)
            self._para(f"It received a reward of {art.fmt(r)} and arrived at {s2name}"
                       + (", which ends the episode." if terminal else "."), rcol if r else T.TEXT, 13, stage=1)
            if terminal:
                self._para(f"So this move was worth exactly {art.fmt(target, 3)}.", T.TEXT, 13, stage=2)
            else:
                self._para(f"From there, it expects {art.fmt(boot, 3)} ({BOOT_WORDS.get(u.boot_kind, '')}). "
                           f"Counting that at {gamma:g}× (future rewards count a little less), the move looks "
                           f"worth {art.fmt(r)} + {gamma:g} × {art.fmt(boot, 3)} = {art.fmt(target, 3)}.", T.TEXT, 13,
                           stage=2)
            self._para(f"Its old guess was {art.fmt(q_old, 3)}: a surprise of {art.fmt(td, 3)}. It moves its guess "
                       f"{alpha:.0%} of the way there: {art.fmt(q_old, 3)} → {art.fmt(q_new, 3)}.",
                       T.pos_color() if td > 0 else T.neg_color(), 13, stage=3)
        else:
            self._line([Seg("s ", None, T.TEXT3, size=12), Seg(sname, "q", T.VIOLET, size=12),
                        Seg("   a ", None, T.TEXT3, size=12), Seg(ACTION_ARROWS[a], "q", T.VIOLET, size=12),
                        Seg("   r ", None, T.TEXT3, size=12), Seg(art.fmt(r), "r", rcol, size=12),
                        Seg("   s′ ", None, T.TEXT3, size=12), Seg(s2name, "boot", T.AGENT, size=12),
                        Seg("   " + ("explore" if rec.explored else "greedy"), None,
                            T.explore_color() if rec.explored else T.AGENT, mono=False, size=11.5)], stage=0)
            if terminal:
                self._line([Seg("target ", None, T.TEXT3), Seg("= ", None, T.TEXT3), Seg(art.fmt(r), "r", rcol),
                            Seg(" = ", None, T.TEXT3), Seg(art.fmt(target, 3), "target", T.TEXT, weight=600),
                            Seg("   " + ("terminal: no bootstrap" if rec.term else "time limit treated as terminal"),
                                None, T.TEXT3, mono=False, size=11.5)], stage=1)
            else:
                self._line([Seg("target ", None, T.TEXT3), Seg("= ", None, T.TEXT3), Seg(art.fmt(r), "r", rcol),
                            Seg(" + ", None, T.TEXT3), Seg(f"{gamma:g}", "gamma", T.TEXT2), Seg(" × ", None, T.TEXT3),
                            Seg(art.fmt(boot, 3), "boot", T.AGENT), Seg(" = ", None, T.TEXT3),
                            Seg(art.fmt(target, 3), "target", T.TEXT, weight=600)], stage=1)
            self._line([Seg("δ      ", None, T.TEXT3), Seg("= ", None, T.TEXT3), Seg(art.fmt(target, 3), "target", T.TEXT),
                        Seg(" − ", None, T.TEXT3), Seg(art.fmt(q_old, 3), "q", T.VIOLET), Seg(" = ", None, T.TEXT3),
                        Seg(art.fmt(td, 3), "td", T.pos_color() if td >= 0 else T.neg_color(), weight=600)], stage=2)
            self._line([Seg("Q new  ", None, T.TEXT3), Seg("= ", None, T.TEXT3), Seg(art.fmt(q_old, 3), "q", T.VIOLET),
                        Seg(" + ", None, T.TEXT3), Seg(f"{alpha:g}", "alpha", T.AMBER), Seg(" × ", None, T.TEXT3),
                        Seg(art.fmt(td, 3), "td", T.pos_color() if td >= 0 else T.neg_color()),
                        Seg(" = ", None, T.TEXT3), Seg(art.fmt(q_new, 3), "new", T.TEXT, weight=700)], stage=3)
            if self.level == "detailed" and boot_terms:
                segs = [Seg("Q(s′,·) ", None, T.TEXT3, size=12)]
                for b, q, wgt, star in boot_terms:
                    segs.append(Seg(f" {ACTION_ARROWS[b]} {art.fmt_short(q)}", "boot" if star else None,
                                    T.AGENT if star else T.TEXT2, size=12, weight=600 if star else 400))
                    if wgt is not None:
                        segs.append(Seg(f"·{wgt:.2f}", None, T.TEXT3, size=11))
                self._line(segs, stage=1)
                info = []
                if u.boot_kind == "expect":
                    info.append(f"π uses ε = {rec.eps:.3f}; ties share the greedy mass.")
                if u.boot_kind == "sample" and u.a2 >= 0:
                    info.append(f"a′ = {ACTION_ARROWS[u.a2]} is the action DOT will actually take next.")
                if rec.trunc:
                    info.append("This step hit the time limit: " + ("bootstrapped (not terminal)." if not terminal
                                                                     else "treated as terminal."))
                if len(rec.greedy) > 1:
                    info.append(f"{len(rec.greedy)} actions were tied for best in s; one was chosen at random.")
                if u.note:
                    info.append(u.note)
                info.append(f"α = {alpha:g}, γ = {gamma:g}, ε = {rec.eps:.3f}, Q(s,a) updated "
                            f"{sess.agent.N[s][a] if hasattr(sess.agent, 'N') else '?'} time(s) so far.")
                for x in info:
                    self._para(x, T.TEXT3, 11.5, stage=3)
        self.bar = (q_old, q_new, td)
        self._finish(animate)

    def _boot_terms(self, u, rec, sess, q_before, s2):
        if q_before is None or u.boot_kind == "none":
            return []
        q2 = q_before[s2]
        legal = sess.world.legal_actions(s2) if s2 < sess.world.n_states else ()
        if not legal:
            return []
        if u.boot_kind == "max":
            best = set(argmax_set(q2, legal))
            return [(b, q2[b], None, b in best) for b in legal]
        if u.boot_kind == "expect":
            pr = egreedy_probs(q2, legal, rec.eps)
            return [(b, q2[b], pr[b], pr[b] > 0) for b in legal]
        if u.boot_kind == "sample":
            return [(b, q2[b], None, b == u.a2) for b in legal]
        return [(b, q2[b], None, False) for b in legal]

    def _sweep(self, rec, sess, where):
        u = rec.u
        self.title = "Bellman sweep" if rec.kind == "sweep" else "Policy improvement"
        self.subtitle = where + " · uses the true model"
        if sess.algo == "policy_iteration" and rec.kind == "sweep":
            self._line([Seg("V(s)", "q", T.VIOLET), Seg(" ← ", None, T.TEXT3), Seg("Σ", None, T.TEXT2),
                        Seg(" p(s′,r|s,π(s))", "boot", T.AGENT), Seg("[", None, T.TEXT3), Seg("r", "r", T.MINT),
                        Seg(" + ", None, T.TEXT3), Seg("γ", "gamma", T.TEXT2), Seg("V(s′)", "boot", T.AGENT),
                        Seg("]", None, T.TEXT3)])
            self._para("Policy evaluation: compute the value of the current policy, one sweep over every state.",
                       T.TEXT2, 12)
        elif rec.kind == "sweep":
            self._line([Seg("V(s)", "q", T.VIOLET), Seg(" ← ", None, T.TEXT3), Seg("max", "boot", T.AGENT),
                        Seg("ₐ Σ p(s′,r|s,a)", "boot", T.AGENT), Seg("[", None, T.TEXT3), Seg("r", "r", T.MINT),
                        Seg(" + ", None, T.TEXT3), Seg("γ", "gamma", T.TEXT2), Seg("V(s′)", "boot", T.AGENT),
                        Seg("]", None, T.TEXT3)])
            self._para("Value iteration: every state backs up the best one-step lookahead through the true "
                       "transition probabilities. No experience is involved.", T.TEXT2, 12)
        else:
            self._line([Seg("π(s)", "q", T.VIOLET), Seg(" ← ", None, T.TEXT3), Seg("argmax", "boot", T.AGENT),
                        Seg("ₐ Σ p(s′,r|s,a)[r + γV(s′)]", "boot", T.AGENT)])
        if u is not None:
            if rec.kind == "sweep":
                self._line([Seg("max |ΔV| ", None, T.TEXT3), Seg(f"= {u.td:.2e}", "td", T.VIOLET),
                            Seg(f"   tolerance θ = {sess.params.theta:g}", None, T.TEXT3, size=12)])
            vchanges = [c for c in u.changes if c[0] == "V"]
            vchanges.sort(key=lambda c: -abs(c[4] - c[3]))
            for (_, s, _, old, new) in vchanges[:4]:
                self._line([Seg(f"V{_cell(sess.world.rc(s))}", None, T.TEXT2, size=12),
                            Seg(f"  {art.fmt(old, 3)} → {art.fmt(new, 3)}", None, T.TEXT, size=12)])
            if u.note:
                self._para(u.note, T.TEXT3, 11.5)

    def _line(self, segs, stage: int = 0):
        for sg in segs:
            sg._stage = stage
        self.lines.append(("line", segs, stage))

    def _para(self, text, color=T.TEXT2, size=12.5, weight=400, stage: int = 0):
        self.lines.append(("para", Seg(text, None, color, False, weight, size), stage))

    def _finish(self, animate: bool):
        self.reveal_t0 = time.perf_counter() if animate and not T.setting("reduced_motion") else 0.0
        if animate:
            self.timer.start(16)
        self._layout()
        self.update()

    # ---- layout & paint ---------------------------------------------------
    def _layout(self):
        width = max(200, self.width() - 4)
        y = 44
        self._items = []
        for kind, content, stage in self.lines:
            if kind == "line":
                x = 0.0
                lh = 0
                placed = []
                for sg in content:
                    fm = QFontMetricsF(T.font(sg.size, sg.weight, sg.mono))
                    tw = fm.horizontalAdvance(sg.text)
                    if x + tw > width and x > 0:
                        y += lh + 4
                        x = 18
                        lh = 0
                    sg.rect = QRectF(x, y, tw, fm.height())
                    x += tw
                    lh = max(lh, fm.height())
                    placed.append(sg)
                self._items.append(("line", placed, stage))
                y += lh + 9
            else:
                sg = content
                fm = QFontMetricsF(T.font(sg.size, sg.weight, False))
                br = fm.boundingRect(QRectF(0, 0, width, 2000), int(Qt.TextFlag.TextWordWrap), sg.text)
                sg.rect = QRectF(0, y, width, br.height())
                self._items.append(("para", sg, stage))
                y += br.height() + 8
        if self.bar:
            y += 6
            self._bar_y = y
            y += 34
        self._h = int(y + 4)
        self.setMinimumHeight(self._h)
        self.updateGeometry()

    def resizeEvent(self, e):
        self._layout()

    def _stage_alpha(self, stage: int) -> float:
        if not self.reveal_t0:
            return 1.0
        el = time.perf_counter() - self.reveal_t0
        k = (el - stage * 0.28) / 0.25
        return max(0.0, min(1.0, k))

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QColor(T.TEXT))
        p.setFont(T.font(14, 600))
        p.drawText(QRectF(0, 0, self.width(), 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.title)
        p.setPen(QColor(T.TEXT3))
        p.setFont(T.font(11, 400))
        p.drawText(QRectF(0, 20, self.width(), 16), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self.subtitle)
        for kind, content, stage in getattr(self, "_items", []):
            a = self._stage_alpha(stage)
            if a <= 0:
                continue
            p.setOpacity(a)
            if kind == "line":
                for sg in content:
                    on = sg.key and (sg.key == self.active_key or sg.key == self.hover_key)
                    if on:
                        p.setPen(Qt.PenStyle.NoPen)
                        p.setBrush(T.qc(sg.color, 0.16))
                        p.drawRoundedRect(sg.rect.adjusted(-3, -1, 3, 1), 4, 4)
                    if sg.key and a < 1.0:
                        p.setPen(Qt.PenStyle.NoPen)
                        p.setBrush(T.qc(sg.color, 0.25 * (1 - a)))
                        p.drawRoundedRect(sg.rect.adjusted(-3, -1, 3, 1), 4, 4)
                    p.setFont(T.font(sg.size, sg.weight, sg.mono))
                    p.setPen(QColor(sg.color))
                    p.drawText(sg.rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, sg.text)
                    if sg.key and not on:
                        p.setPen(QPen(T.qc(sg.color, 0.25), 1, Qt.PenStyle.DotLine))
                        p.drawLine(QPointF(sg.rect.left(), sg.rect.bottom() - 1), QPointF(sg.rect.right(), sg.rect.bottom() - 1))
            else:
                sg = content
                p.setFont(T.font(sg.size, sg.weight, False))
                p.setPen(QColor(sg.color))
                p.drawText(sg.rect, int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft), sg.text)
        p.setOpacity(1.0)
        if self.bar:
            old, new, td = self.bar
            a = self._stage_alpha(4)
            y = self._bar_y
            span = max(abs(old), abs(new), 1e-6) * 1.15
            W = self.width() - 2
            def X(v):
                return 1 + W * (0.5 + 0.5 * v / span)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(T.BG4))
            p.drawRoundedRect(QRectF(1, y + 10, W, 4), 2, 2)
            p.setPen(QPen(QColor(T.LINE2), 1))
            p.drawLine(QPointF(X(0), y + 6), QPointF(X(0), y + 18))
            nv = old + (new - old) * a
            col = QColor(T.pos_color() if td >= 0 else T.neg_color())
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.qc(col, 0.5))
            p.drawRoundedRect(QRectF(min(X(old), X(nv)), y + 10, abs(X(nv) - X(old)), 4), 2, 2)
            p.setBrush(QColor(T.VIOLET))
            p.drawEllipse(QPointF(X(old), y + 12), 4, 4)
            p.setBrush(QColor(T.TEXT))
            p.drawEllipse(QPointF(X(nv), y + 12), 5, 5)
            p.setFont(T.font(10.5, 500, True))
            p.setPen(QColor(T.TEXT3))
            p.drawText(QRectF(0, y + 18, W, 14), Qt.AlignmentFlag.AlignLeft, "before " + art.fmt(old, 3))
            p.drawText(QRectF(0, y + 18, W, 14), Qt.AlignmentFlag.AlignRight, "after " + art.fmt(new, 3))

    def _seg_at(self, pos):
        for kind, content, stage in getattr(self, "_items", []):
            if kind == "line":
                for sg in content:
                    if sg.key and sg.rect.adjusted(-3, -2, 3, 2).contains(pos):
                        return sg.key
        return ""

    def mouseMoveEvent(self, e):
        k = self._seg_at(e.position())
        if k != self.hover_key:
            self.hover_key = k
            self.setCursor(Qt.CursorShape.PointingHandCursor if k else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, e):
        self.hover_key = ""
        self.update()

    def mousePressEvent(self, e):
        k = self._seg_at(e.position())
        self.active_key = "" if k == self.active_key else k
        self.term_clicked.emit(self.active_key)
        self.update()


def _cell(rc) -> str:
    return f"({rc[0]},{rc[1]})"
