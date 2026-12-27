"""Ctrl+K command palette: type a few letters, press Enter."""

from __future__ import annotations

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import QLineEdit, QVBoxLayout, QWidget

from ..core import experiments as X
from ..core import generator
from ..core.agents import algo_label
from . import icons
from . import theme as T
from .controller import TOOLS
from .scene import MODE_LABELS, MODES
from .widgets import rr

ALGOS = ["qlearning", "sarsa", "expected_sarsa", "double_q", "monte_carlo", "sarsa_lambda", "q_lambda", "dyna_q",
         "prioritized_sweeping", "reinforce", "actor_critic", "linear_q", "value_iteration", "policy_iteration",
         "random"]


def commands(win) -> list[tuple[str, str, str, callable]]:
    """(group, title, icon, action)"""
    ctl = win.ctl
    pg = lambda fn: (lambda: (win.go("playground"), fn()))  # noqa: E731
    out = [
        ("Run", "Play / pause", "play", pg(ctl.toggle)),
        ("Run", "Step once", "step", pg(ctl.step_once)),
        ("Run", "Step back", "step_back", pg(ctl.step_back)),
        ("Run", "Run one episode", "episode", pg(ctl.run_episode)),
        ("Run", "Train 100 episodes", "ffwd", pg(lambda: ctl.train(episodes=100))),
        ("Run", "Train 1000 episodes", "ffwd", pg(lambda: ctl.train(episodes=1000))),
        ("Run", "Freeze / unfreeze learning", "freeze", pg(lambda: ctl.set_frozen(not ctl.frozen))),
        ("Run", "Reset episode", "reset", pg(ctl.reset_episode)),
        ("Run", "Reset learning (forget everything)", "reset_all", pg(ctl.reset_learning)),
        ("Time machine", "Back to live", "rewind", pg(ctl.go_live)),
        ("Time machine", "Branch from here", "branch", win.branch),
        ("World", "Undo edit", "undo", pg(ctl.undo)),
        ("World", "Redo edit", "redo", pg(ctl.redo)),
        ("World", "Reset world to the experiment's map", "reset", pg(win.reset_world)),
        ("View", "Hardware view", "keypad", pg(lambda: win.playground.header.view.set_current("hardware", emit=True))),
        ("View", "World view", "grid", pg(lambda: win.playground.header.view.set_current("world", emit=True))),
        ("View", "Presentation mode", "expand", pg(win.toggle_presentation)),
        ("Keypad", "Connect / disconnect keypad", "plug", win.toggle_device),
        ("File", "Save", "save", win.save),
        ("File", "Save as…", "save", lambda: win.save(ask=True)),
        ("File", "Open…", "open", win.open_file),
        ("File", "Export…", "camera", lambda: win.export()),
        ("Go", "Playground", "playground", lambda: win.go("playground")),
        ("Go", "Algorithm Arena", "arena", lambda: win.go("arena")),
        ("Go", "Experiments", "experiments", lambda: win.go("experiments")),
        ("Go", "Challenges", "challenges", lambda: win.go("challenges")),
        ("Go", "Learning Lab", "lab", lambda: win.go("lab")),
        ("Go", "Settings", "settings", lambda: win.go("settings")),
        ("Help", "Welcome tour", "sparkle", win.show_onboarding),
    ]
    for m in MODES:
        out.append(("Visualise", f"Show {MODE_LABELS[m]}", "eye", pg(lambda m=m: ctl.set_mode(m))))
    for key, name, *_ in TOOLS:
        out.append(("Tool", f"Tool: {name}", key if key in icons.names() else "select", pg(lambda k=key: ctl.set_tool(k))))
    for a in ALGOS:
        out.append(("Algorithm", f"Switch to {algo_label(a)}", "robot", pg(lambda a=a: win.set_algorithm(a))))
    for e in X.EXPERIMENTS:
        out.append(("Experiment", f"{e.number:02d} {e.title}", "experiments", lambda e=e: win.open_experiment(e)))
    for k in generator.PRESETS:
        out.append(("World", f"New random world: {k}", "dice", pg(lambda k=k: win.random_world(k))))
    return out


def score(query: str, text: str) -> float:
    """Subsequence match; consecutive letters and word starts count more. 0 = no match."""
    q = query.lower().strip()
    t = text.lower()
    if not q:
        return 1.0
    if q in t:
        return 100.0 - t.index(q) + (20 if t.startswith(q) else 0)
    i = 0
    s = 0.0
    prev = -2
    for j, ch in enumerate(t):
        if i < len(q) and ch == q[i]:
            s += 3 if j == prev + 1 else (2 if j == 0 or t[j - 1] in " :-(" else 1)
            prev = j
            i += 1
    return s if i == len(q) else 0.0


class CommandPalette(QWidget):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.cmds = commands(win)
        self.sel = 0
        self.matches = []
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.edit = QLineEdit(self)
        self.edit.setPlaceholderText("Type a command, an experiment, an algorithm…")
        self.edit.setFont(T.font(15))
        self.edit.setStyleSheet(f"QLineEdit {{ background: transparent; border: none; color: {T.TEXT}; "
                                f"padding: 0 0 0 44px; }}")
        self.edit.textChanged.connect(self._filter)
        self.edit.installEventFilter(self)
        self._filter("")

    def popup(self):
        self.setGeometry(self.win.rect())
        self.show()
        self.raise_()
        self.edit.setFocus()

    def _box(self) -> QRectF:
        w = min(640, self.width() - 80)
        return QRectF((self.width() - w) / 2, self.height() * 0.14, w, 56 + 44 * min(9, max(1, len(self.matches))) + 12)

    def resizeEvent(self, e):
        b = self._box()
        self.edit.setGeometry(int(b.left()), int(b.top()), int(b.width()), 56)

    def _filter(self, text):
        scored = [(score(text, f"{g} {t}"), i) for i, (g, t, _, _) in enumerate(self.cmds)]
        scored = [x for x in scored if x[0] > 0]
        if text.strip():
            scored.sort(key=lambda x: -x[0])
        self.matches = [self.cmds[i] for _, i in scored][:60]
        self.sel = 0
        self.resizeEvent(None)
        self.update()

    def eventFilter(self, obj, e):
        if obj is self.edit and e.type() == e.Type.KeyPress:
            k = e.key()
            if k == Qt.Key.Key_Down:
                self.sel = min(len(self.matches) - 1, self.sel + 1)
                self.update()
                return True
            if k == Qt.Key.Key_Up:
                self.sel = max(0, self.sel - 1)
                self.update()
                return True
            if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._run(self.sel)
                return True
            if k == Qt.Key.Key_Escape:
                self.close()
                return True
        return super().eventFilter(obj, e)

    def _run(self, i):
        if 0 <= i < len(self.matches):
            fn = self.matches[i][3]
            self.close()
            fn()

    def mousePressEvent(self, e):
        b = self._box()
        if not b.contains(e.position()):
            self.close()
            return
        i = self._row_at(e.position().y())
        if i is not None:
            self._run(i)

    def _first_row(self):
        return max(0, self.sel - 8)

    def _row_at(self, y):
        b = self._box()
        i = int((y - b.top() - 62) // 44)
        if 0 <= i < 9:
            j = self._first_row() + i
            return j if j < len(self.matches) else None
        return None

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(0, 0, 0, 140))
        b = self._box()
        p.setPen(QPen(QColor(T.LINE2), 1))
        p.setBrush(QColor(T.BG2))
        p.drawPath(rr(b, 14))
        icons.paint(p, "search", QRectF(b.left() + 16, b.top() + 18, 20, 20), QColor(T.TEXT3))
        p.setPen(QPen(QColor(T.LINE), 1))
        p.drawLine(int(b.left()), int(b.top() + 56), int(b.right()), int(b.top() + 56))
        if not self.matches:
            p.setPen(QColor(T.TEXT3))
            p.setFont(T.font(13))
            p.drawText(QRectF(b.left(), b.top() + 62, b.width(), 44), Qt.AlignmentFlag.AlignCenter, "Nothing matches")
            return
        first = self._first_row()
        for row, (g, t, ic, _) in enumerate(self.matches[first:first + 9]):
            i = first + row
            r = QRectF(b.left() + 6, b.top() + 62 + row * 44, b.width() - 12, 40)
            if i == self.sel:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(T.qc(T.AGENT, 0.12))
                p.drawPath(rr(r, 8))
            icons.paint(p, ic if ic in icons.names() else "command", QRectF(r.left() + 12, r.top() + 11, 18, 18),
                        QColor(T.AGENT if i == self.sel else T.TEXT2))
            p.setPen(QColor(T.TEXT))
            p.setFont(T.font(13.5, 500))
            p.drawText(QRectF(r.left() + 42, r.top(), r.width() - 160, r.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, t)
            p.setPen(QColor(T.TEXT3))
            p.setFont(T.font(11.5))
            p.drawText(QRectF(r.right() - 140, r.top(), 128, r.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, g)
