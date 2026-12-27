"""The main window: top bar, navigation rail and pages."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (QColor, QKeySequence, QLinearGradient, QPainter, QPainterPath, QPen, QShortcut)
from PyQt6.QtWidgets import (QFileDialog, QHBoxLayout, QInputDialog, QLabel, QMainWindow, QMenu, QMessageBox,
                             QStackedWidget, QVBoxLayout, QWidget)

from ..core import experiments as X
from ..core import store
from ..core.agents import ALGORITHMS
from ..core.session import Session
from . import art, icons
from . import theme as T
from .controller import TOOLS, Controller
from .controls import ControlBar
from .inspector import Inspector
from .scene import MODE_HELP, MODE_LABELS, MODES
from .stage import Stage
from .widgets import Button, Chip, Divider, IconButton, Segmented, Toast, label

NAV = [("playground", "Playground", "playground"), ("arena", "Arena", "arena"),
       ("experiments", "Experiments", "experiments"), ("challenges", "Challenges", "challenges"),
       ("lab", "Lab", "lab")]
TOOL_ICONS = {"select": "select", "start": "start", "goal": "goal", "wall": "wall", "lava": "lava",
              "reward": "reward", "hazard": "hazard", "terrain": "terrain", "ice": "ice", "conveyor": "conveyor",
              "eraser": "eraser"}
TOOL_KEYS = {"select": "V", "start": "S", "goal": "G", "wall": "W", "lava": "L", "reward": "B", "hazard": "H",
             "terrain": "T", "ice": "I", "conveyor": "C", "eraser": "X"}


class Logo(QWidget):
    """The DETOUR mark: a 3×3 grid whose path bends around a block."""

    def __init__(self, size=26, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint_logo(p, QRectF(self.rect()))


def paint_logo(p: QPainter, r: QRectF):
    s = r.width()
    cell = s / 3.3
    gap = (s - 3 * cell) / 2
    def c(i, j):
        return QRectF(r.left() + j * (cell + gap), r.top() + i * (cell + gap), cell, cell)
    for i in range(3):
        for j in range(3):
            p.setPen(Qt.PenStyle.NoPen)
            col = QColor("#2A2F35") if (i, j) == (1, 1) else QColor("#1A1E22")
            p.setBrush(col)
            p.drawRoundedRect(c(i, j), cell * 0.22, cell * 0.22)
    path = QPainterPath(c(1, 0).center())
    path.lineTo(c(0, 0).center())
    path.lineTo(c(0, 2).center())
    path.lineTo(c(1, 2).center())
    p.setPen(QPen(QColor(T.AGENT), max(1.6, s * 0.09), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                  Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(path)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(T.MINT))
    p.drawEllipse(c(1, 2).center(), cell * 0.26, cell * 0.26)
    p.setBrush(QColor(T.TEXT))
    p.drawEllipse(c(1, 0).center(), cell * 0.2, cell * 0.2)


class TopBar(QWidget):
    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win
        self.setFixedHeight(48)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 0, 12, 0)
        lay.setSpacing(10)
        self.back_btn = Button("Tessera", "chev_left", "ghost", height=30,
                               tip="Back to Tessera: give the keys back and close DETOUR (your session is saved)")
        self.back_btn.clicked.connect(win.back_to_tessera)
        self.back_btn.setVisible(False)
        lay.addWidget(self.back_btn)
        lay.addWidget(Logo(24))
        word = QLabel("DETOUR")
        word.setFont(T.font(14, 700, spacing=3.2))
        word.setStyleSheet(f"color: {T.TEXT};")
        lay.addWidget(word)
        lay.addSpacing(10)
        lay.addWidget(Divider(vertical=True))
        lay.addSpacing(6)
        self.name = QLabel("")
        self.name.setFont(T.font(13.5, 500))
        self.name.setStyleSheet(f"color: {T.TEXT};")
        self.name.setToolTip("Double-click to rename this experiment")
        self.name.mouseDoubleClickEvent = lambda e: win.rename()
        lay.addWidget(self.name)
        self.algo = Chip("", T.VIOLET)
        lay.addWidget(self.algo)
        lay.addStretch(1)
        self.palette_btn = Button("Search commands", "search", "ghost", tip="Command palette", shortcut="Ctrl+K",
                                  height=30)
        self.palette_btn.clicked.connect(win.open_palette)
        lay.addWidget(self.palette_btn)
        lay.addSpacing(4)
        self.device_chip = Chip("Simulator", T.TEXT2, dot=True)
        self.device_chip.setToolTip("Where DOT's world is shown")
        lay.addWidget(self.device_chip)
        self.connect_btn = Button("Connect keypad", "plug", "secondary", height=30,
                                  tip="Show DETOUR on the MX Keypad (asks Tessera to lend it)")
        self.connect_btn.clicked.connect(win.toggle_device)
        lay.addWidget(self.connect_btn)
        self.save_btn = IconButton("save", "Save experiment", 32, shortcut="Ctrl+S")
        self.save_btn.clicked.connect(win.save)
        lay.addWidget(self.save_btn)
        self.settings_btn = IconButton("settings", "Settings", 32, shortcut="Ctrl+,")
        self.settings_btn.clicked.connect(lambda: win.go("settings"))
        lay.addWidget(self.settings_btn)

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(T.BG1))
        p.setPen(QPen(QColor(T.LINE), 1))
        p.drawLine(0, self.height() - 1, self.width(), self.height() - 1)


class NavRail(QWidget):
    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win
        self.setFixedWidth(80)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 12, 2, 12)
        lay.setSpacing(8)
        self.buttons = {}
        for key, text, icon in NAV:
            b = IconButton(icon, text, 44, checkable=True, label=text, icon_size=20)
            b.setFixedSize(76, 62)
            b.clicked.connect(lambda _=False, k=key: win.go(k))
            lay.addWidget(b, 0, Qt.AlignmentFlag.AlignHCenter)
            self.buttons[key] = b
        lay.addStretch(1)
        b = IconButton("settings", "Settings", 44, checkable=True, label="Settings", icon_size=20)
        b.setFixedSize(76, 62)
        b.clicked.connect(lambda: win.go("settings"))
        lay.addWidget(b, 0, Qt.AlignmentFlag.AlignHCenter)
        self.buttons["settings"] = b

    def set_current(self, key):
        for k, b in self.buttons.items():
            b.setChecked(k == key)

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(T.BG1))
        p.setPen(QPen(QColor(T.LINE), 1))
        p.drawLine(self.width() - 1, 0, self.width() - 1, self.height())


class ToolColumn(QWidget):
    def __init__(self, ctl: Controller):
        super().__init__()
        self.ctl = ctl
        self.setFixedWidth(52)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 12, 8, 12)
        lay.setSpacing(4)
        self.buttons = {}
        for key, text, _, _ in TOOLS:
            b = IconButton(TOOL_ICONS[key], text, 36, checkable=True, shortcut=TOOL_KEYS[key], icon_size=18)
            b.clicked.connect(lambda _=False, k=key: ctl.set_tool(k))
            lay.addWidget(b)
            self.buttons[key] = b
            if key == "start":
                lay.addSpacing(6)
        lay.addSpacing(8)
        self.undo = IconButton("undo", "Undo world edit", 36, shortcut="Ctrl+Z")
        self.undo.clicked.connect(ctl.undo)
        self.redo = IconButton("redo", "Redo world edit", 36, shortcut="Ctrl+Shift+Z")
        self.redo.clicked.connect(ctl.redo)
        self.lock = IconButton("unlock", "Lock editing: presses only inspect", 36, checkable=True, shortcut="Ctrl+L",
                               accent=T.AMBER)
        self.lock.toggled.connect(self._lock)
        self.dice = IconButton("dice", "Random world…", 36)
        self.dice.clicked.connect(self._random_menu)
        for b in (self.undo, self.redo, self.lock, self.dice):
            lay.addWidget(b)
        lay.addStretch(1)
        ctl.changed.connect(self.sync)
        self.sync()

    def _lock(self, on):
        self.ctl.edit_locked = on
        self.lock.set_icon("lock" if on else "unlock")
        self.ctl._bump("lock")

    def _random_menu(self):
        from ..core import generator
        m = QMenu(self)
        for key, text in generator.PRESETS.items():
            a = m.addAction(text)
            a.triggered.connect(lambda _=False, k=key: self.window().random_world(k))
        m.exec(self.dice.mapToGlobal(self.dice.rect().topRight()))

    def sync(self, what=""):
        for k, b in self.buttons.items():
            b.setChecked(k == self.ctl.tool)
        self.undo.setEnabled(bool(self.ctl.session.undo_stack))
        self.redo.setEnabled(bool(self.ctl.session.redo_stack))
        if self.lock.isChecked() != self.ctl.edit_locked:
            self.lock.blockSignals(True)
            self.lock.setChecked(self.ctl.edit_locked)
            self.lock.set_icon("lock" if self.ctl.edit_locked else "unlock")
            self.lock.blockSignals(False)

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(T.BG1))
        p.setPen(QPen(QColor(T.LINE), 1))
        p.drawLine(self.width() - 1, 0, self.width() - 1, self.height())


class StageHeader(QWidget):
    def __init__(self, ctl: Controller, stage: Stage, win):
        super().__init__()
        self.ctl, self.stage = ctl, stage
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 10, 16, 0)
        lay.setSpacing(10)
        self.view = Segmented([("hardware", "Hardware", "keypad", "The keypad's digital twin, gaps and all (M)"),
                               ("world", "World", "grid", "The whole world as one continuous map (M)")],
                              stage.view, height=30)
        self.view.changed.connect(stage.set_view)
        lay.addWidget(self.view)
        lay.addStretch(1)
        self.modes = Segmented([(m, MODE_LABELS[m] if m not in ("q",) else "Q", None,
                                 f"{MODE_LABELS[m]} ({(i + 1) % 10}): {MODE_HELP[m]}") for i, m in enumerate(MODES)],
                               ctl.mode, height=30, small=True)
        self.modes.changed.connect(ctl.set_mode)
        lay.addWidget(self.modes)
        lay.addStretch(1)
        self.present = IconButton("expand", "Presentation mode", 30, shortcut="P")
        self.present.clicked.connect(win.toggle_presentation)
        lay.addWidget(self.present)
        ctl.changed.connect(self.sync)

    def sync(self, what=""):
        if what == "mode":
            self.modes.set_current(self.ctl.mode)


class Playground(QWidget):
    def __init__(self, ctl: Controller, win):
        super().__init__()
        self.ctl = ctl
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.tools = ToolColumn(ctl)
        lay.addWidget(self.tools)
        center = QVBoxLayout()
        center.setContentsMargins(0, 0, 0, 0)
        center.setSpacing(0)
        self.stage = Stage(ctl)
        self.header = StageHeader(ctl, self.stage, win)
        holder = QWidget()
        holder.setObjectName("Root")
        hl = QVBoxLayout(holder)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(0)
        hl.addWidget(self.stage)
        self.header.setParent(holder)
        self.header.raise_()
        center.addWidget(holder, 1)
        self.controls = ControlBar(ctl)
        center.addWidget(self.controls)
        lay.addLayout(center, 1)
        self.inspector = Inspector(ctl)
        lay.addWidget(self.inspector)
        self._holder = holder
        holder.resizeEvent = lambda e: self.header.setGeometry(0, 0, holder.width(), 44)


class MainWindow(QMainWindow):
    def __init__(self, ctl: Controller, settings, simulate: bool = False):
        super().__init__()
        self.ctl = ctl
        self.settings = settings
        self.simulate = simulate
        self.device = None
        self.save_path: Optional[Path] = None
        self.presenting = False
        self.setWindowTitle("DETOUR")
        self.setMinimumSize(1180, 700)
        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        v = QVBoxLayout(root)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.top = TopBar(self)
        v.addWidget(self.top)
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        v.addLayout(body, 1)
        self.nav = NavRail(self)
        body.addWidget(self.nav)
        self.pages = QStackedWidget()
        body.addWidget(self.pages, 1)
        self.playground = Playground(ctl, self)
        self.page_index = {"playground": self.pages.addWidget(self.playground)}
        self._lazy_pages = {}
        self.toast = Toast(root)
        ctl.toast.connect(lambda lvl, txt: self.toast.show_message(lvl, txt))
        ctl.changed.connect(self._sync_top)
        self.playground.controls.branch_requested.connect(self.branch)
        self._shortcuts()
        self.go("playground")
        self._sync_top()

    # ---- pages ---------------------------------------------------------------
    def go(self, key: str) -> None:
        if key not in self.page_index:
            page = self._make_page(key)
            if page is None:
                return
            self.page_index[key] = self.pages.addWidget(page)
            self._lazy_pages[key] = page
        self.pages.setCurrentIndex(self.page_index[key])
        self.nav.set_current(key)
        page = self._lazy_pages.get(key)
        if page is not None and hasattr(page, "activated"):
            page.activated()

    def _make_page(self, key):
        if key == "experiments":
            from .pages import ExperimentsPage
            return ExperimentsPage(self)
        if key == "arena":
            from .arena_page import ArenaPage
            return ArenaPage(self)
        if key == "challenges":
            from .challenges import ChallengesPage
            return ChallengesPage(self)
        if key == "lab":
            from .pages import LabPage
            return LabPage(self)
        if key == "settings":
            from .pages import SettingsPage
            return SettingsPage(self)
        return None

    def current_page(self) -> str:
        i = self.pages.currentIndex()
        for k, v in self.page_index.items():
            if v == i:
                return k
        return "playground"

    # ---- top bar ------------------------------------------------------------
    def _sync_top(self, what: str = ""):
        sess = self.ctl.session
        self.top.name.setText(sess.name)
        label = ALGORITHMS[sess.algo].label if sess.algo in ALGORITHMS else sess.algo
        self.top.algo.set(label, T.VIOLET if sess.agent.model_based else T.AGENT)
        self.setWindowTitle(f"{sess.name} — DETOUR")

    def set_device_state(self, state: str, text: str, connected: bool, button: str = "") -> None:
        col = {"connected": T.MINT, "absent": T.TEXT3, "busy": T.AMBER, "locked": T.AMBER, "error": T.CORAL,
               "simulator": T.TEXT2, "returned": T.AGENT, "tessera_old": T.AMBER,
               "no_permission": T.CORAL}.get(state, T.TEXT2)
        self.top.device_chip.set(text, col)
        self.top.connect_btn.setText(button or ("Disconnect" if connected else "Connect keypad"))
        self.top.connect_btn.adjustSize()
        self.top.connect_btn.updateGeometry()
        self.playground.stage.hw_live = connected
        self.playground.stage.update()

    def back_to_tessera(self):
        """Close DETOUR (saving the session and returning the keys) and bring Tessera's window forward."""
        from PyQt6.QtDBus import QDBusConnection, QDBusInterface
        iface = QDBusInterface("org.tessera.Tessera", "/Tessera", "org.tessera.Tessera", QDBusConnection.sessionBus())
        self.close()
        if iface.isValid():
            iface.asyncCall("Show")

    def toggle_device(self):
        if self.simulate:
            self.toast.show_message("info", "Simulator mode (--simulate): the keypad is not touched. "
                                            "Start DETOUR without --simulate to use it.")
            return
        if self.device is None:
            self.toast.show_message("warn", "Keypad support is not available.")
            return
        self.device.toggle()

    # ---- experiments ---------------------------------------------------------
    def open_experiment(self, exp, seed: int = 0) -> None:
        sess = exp.make_session(seed)
        self.ctl.set_session(sess, exp)
        self.playground.stage.viewport = (0, 0)
        self.playground.stage.follow = True
        self.playground.inspector.show_tab("adapt" if exp.guide else "live")
        self.go("playground")
        self.toast.show_message("info", f"{exp.title}: {exp.blurb}")

    def reset_world(self):
        exp = self.ctl.experiment
        if exp is None:
            self.toast.show_message("info", "This world wasn't opened from an experiment. Use undo to roll back edits.")
            return
        self.ctl.session.replace_world(exp.make_world(), "World reset to the original map")
        self.ctl._bump("edit")

    def random_world(self, preset: str):
        import random as _r
        from ..core import generator
        w = generator.generate(preset, seed=_r.randrange(1_000_000))
        sess = Session(w, self.ctl.session.algo, self.ctl.session.params.copy(), seed=self.ctl.session.seed,
                       name=w.name)
        self.ctl.set_session(sess)
        self.toast.show_message("info", f"{generator.PRESETS[preset]} Validated: the goal is reachable.")

    def branch(self):
        sess = self.ctl.session
        if self.ctl.review is not None and self.ctl._review_state is not None:
            ep = self.ctl._review_state.episode
        else:
            ep = sess.episode
        snaps = sorted(k for k in sess.history.snapshots if k <= ep)
        if not snaps:
            self.toast.show_message("warn", "Run at least one episode before branching.")
            return
        self.go("arena")
        page = self._lazy_pages.get("arena")
        if page is not None:
            page.branch_from(sess, snaps[-1])

    # ---- files ------------------------------------------------------------------
    def save(self, ask: bool = False):
        path = self.save_path
        if path is None or ask:
            default = store.experiments_dir() / (self.ctl.session.name.replace("/", "-") + ".detour")
            fn, _ = QFileDialog.getSaveFileName(self, "Save experiment", str(default), "DETOUR experiments (*.detour)")
            if not fn:
                return
            path = Path(fn)
        try:
            self.save_path = store.save(self.ctl.session, path)
            self.toast.show_message("ok", f"Saved {self.save_path.name}: world, values, seeds and recent history.")
        except OSError as e:
            self.toast.show_message("error", f"Could not save: {e}")

    def open_file(self, path: Optional[str] = None):
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, "Open experiment", str(store.experiments_dir()),
                                                  "DETOUR files (*.detour *.json)")
            if not path:
                return
        try:
            sess = store.load(path) if str(path).endswith(".detour") else store.load_definition(path)
        except (OSError, ValueError, KeyError) as e:
            self.toast.show_message("error", f"Could not open that file: {e}")
            return
        self.ctl.set_session(sess)
        self.save_path = Path(path) if str(path).endswith(".detour") else None
        self.go("playground")
        self.toast.show_message("ok", f"Opened {sess.name}: {len(sess.episodes)} episodes. Press Play to continue training.")

    def rename(self):
        name, ok = QInputDialog.getText(self, "Rename experiment", "Name:", text=self.ctl.session.name)
        if ok and name.strip():
            self.ctl.session.name = name.strip()
            self._sync_top()

    # ---- presentation -------------------------------------------------------
    def toggle_presentation(self):
        self.presenting = not self.presenting
        pg = self.playground
        for w in (self.top, self.nav, pg.tools, pg.inspector, pg.controls, pg.header):
            w.setVisible(not self.presenting)
        pg.stage.presenting = self.presenting
        if self.presenting:
            self.showFullScreen()
            self.toast.show_message("info", "Presentation mode. Space plays, 1–0 switch views, Esc leaves.")
        else:
            self.showNormal()
        pg.stage.update()

    def show_onboarding(self):
        from .onboarding import Onboarding
        Onboarding(self).popup()

    def set_algorithm(self, key: str):
        insp = self.playground.inspector
        i = insp.algo_box.findData(key)
        if i >= 0:
            insp.algo_box.setCurrentIndex(i)
            insp._algo_changed(i)

    def export(self):
        from .export import ExportDialog
        ExportDialog(self).exec()

    def open_palette(self):
        from .palette import CommandPalette
        CommandPalette(self).popup()

    # ---- shortcuts ---------------------------------------------------------
    def _shortcuts(self):
        ctl = self.ctl
        def sc(keys, fn, ctx=Qt.ShortcutContext.WindowShortcut):
            s = QShortcut(QKeySequence(keys), self)
            s.setContext(ctx)
            s.activated.connect(fn)
            return s
        def pg(fn):
            return lambda: fn() if self.current_page() == "playground" else None
        sc("Space", pg(ctl.toggle))
        sc("Right", pg(ctl.step_once))
        sc(".", pg(ctl.step_once))
        sc("Left", pg(ctl.step_back))
        sc("E", pg(ctl.run_episode))
        sc("R", pg(ctl.reset_episode))
        sc("F", pg(lambda: ctl.set_frozen(not ctl.frozen)))
        sc("M", pg(lambda: self.playground.header.view.set_current(
            "world" if self.playground.stage.view == "hardware" else "hardware", emit=True)))
        sc("P", pg(self.toggle_presentation))
        sc("Escape", lambda: self.toggle_presentation() if self.presenting else ctl.go_live())
        sc("F11", lambda: self.showNormal() if self.isFullScreen() else self.showFullScreen())
        sc("Ctrl+K", self.open_palette)
        sc("Ctrl+S", self.save)
        sc("Ctrl+Shift+S", lambda: self.save(ask=True))
        sc("Ctrl+O", self.open_file)
        sc("Ctrl+E", self.export)
        sc("Ctrl+Z", pg(ctl.undo))
        sc("Ctrl+Shift+Z", pg(ctl.redo))
        sc("Ctrl+L", pg(lambda: self.playground.tools.lock.toggle()))
        sc("Ctrl+,", lambda: self.go("settings"))
        sc("=", pg(lambda: ctl.feedback(True)))
        sc("+", pg(lambda: ctl.feedback(True)))
        sc("-", pg(lambda: ctl.feedback(False)))
        for i, m in enumerate(MODES):
            sc(str((i + 1) % 10), pg(lambda m=m: ctl.set_mode(m)))
        for key, k in TOOL_KEYS.items():
            sc(k, pg(lambda key=key: ctl.set_tool(key)))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        from .onboarding import Onboarding
        from .palette import CommandPalette
        for ov in self.findChildren(QWidget):
            if isinstance(ov, (Onboarding, CommandPalette)) and ov.isVisible():
                ov.setGeometry(self.rect())
        if self.toast.isVisible():
            self.toast.move(int((self.width() - self.toast.width()) / 2), 58)

    def closeEvent(self, e):
        try:
            if self.device is not None:
                self.device.shutdown()
        finally:
            self.ctl.timer.stop()
            try:
                store.save(self.ctl.session, store.data_dir() / "autosave.detour", max_records=20000)
                self.settings.set("last_experiment", self.ctl.experiment.key if self.ctl.experiment else None)
            except Exception:
                pass
        super().closeEvent(e)
