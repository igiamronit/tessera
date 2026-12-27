"""Application start-up."""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtGui import QGuiApplication, QIcon
from PyQt6.QtWidgets import QApplication

from ..core import experiments as X
from ..core import store
from . import theme as T
from .controller import Controller
from .settings import Settings

log = logging.getLogger("detour")


def _log_setup():
    d = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "detour"
    d.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=d / "detour.log", level=logging.INFO,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")


def _initial_session(args, settings):
    if args.open:
        return store.load(args.open), None
    last = settings.get("last_experiment")
    auto = store.data_dir() / "autosave.detour"
    if settings.get("first_run_done") and auto.exists() and not os.environ.get("DETOUR_FRESH"):
        try:
            sess = store.load(auto)
            exp = X.BY_KEY.get(last) if last else None
            return sess, exp
        except Exception as e:  # a broken autosave must never stop the app
            log.warning("autosave unreadable: %s", e)
    exp = X.get("break_route")
    return exp.make_session(), exp


def run_app(args) -> int:
    _log_setup()
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    if args.snapshot and not os.environ.get("QT_QPA_PLATFORM"):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    app = QApplication(sys.argv[:1])
    app.setApplicationName("DETOUR")
    app.setDesktopFileName("detour")
    app.setOrganizationName("detour")
    T.load_fonts()
    app.setFont(T.font(13))
    app.setStyleSheet(T.stylesheet())
    settings = Settings()
    T.configure(colorblind=settings.get("colorblind"), reduced_motion=settings.get("reduced_motion"))
    from .main_window import MainWindow
    from .icons import pixmap
    icon_path = Path(__file__).resolve().parent.parent / "assets" / "detour.png"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))
    if not args.snapshot:
        from .single import claim_or_raise
        if not claim_or_raise(connect=bool(getattr(args, "connect", False))):
            print("DETOUR is already running; brought it to the front.")
            return 0
        # lets Tessera's Apps panel show that DETOUR is open (best effort)
        from PyQt6.QtDBus import QDBusConnection
        QDBusConnection.sessionBus().registerService("org.tessera.Detour")
    sess, exp = _initial_session(args, settings)
    ctl = Controller(sess)
    ctl.experiment = exp
    ctl.set_speed(settings.get("speed"))
    win = MainWindow(ctl, settings, simulate=args.simulate or bool(args.snapshot))
    win.playground.stage.view = settings.get("view") if settings.get("view") in ("hardware", "world") else "hardware"
    win.playground.header.view.set_current(win.playground.stage.view, animate=False)
    from .wiring import wire
    wire(win, settings, simulate=args.simulate or bool(args.snapshot))
    if args.size:
        w, h = (int(x) for x in args.size.lower().split("x"))
        win.resize(w, h)
    else:
        scr = app.primaryScreen().availableGeometry()
        win.resize(min(1600, int(scr.width() * 0.9)), min(980, int(scr.height() * 0.9)))
    win.show()
    if args.snapshot:
        return _snapshot(app, win, ctl, args)
    if not settings.get("first_run_done"):
        QTimer.singleShot(400, win.show_onboarding)
    if getattr(args, "connect", False) and win.device is not None:
        QTimer.singleShot(500, lambda: win.device.connected or win.device.connect_keypad())
    return app.exec()


def _snapshot(app, win, ctl, args) -> int:
    """Hidden test hook: drive the app a little, then save a screenshot."""
    page = args.page or "playground"
    parts = page.split(":")
    def setup():
        if parts[0] == "playground":
            for p in parts[1:]:
                if p.startswith("mode="):
                    ctl.set_mode(p[5:])
                elif p.startswith("view="):
                    win.playground.stage.set_view(p[5:])
                    win.playground.header.view.set_current(p[5:], animate=False)
                elif p.startswith("train="):
                    ctl.session.run(episodes=int(p[6:]))
                    ctl._bump("frame")
                elif p.startswith("exp="):
                    win.open_experiment(X.get(p[4:]))
                elif p.startswith("tab="):
                    win.playground.inspector.show_tab(p[4:])
                elif p.startswith("select="):
                    ctl.select(int(p[7:]))
                elif p.startswith("step="):
                    for _ in range(int(p[5:])):
                        ctl.step_once()
                elif p == "wall":
                    ctl.apply_tool(1, "wall")
                elif p.startswith("review="):
                    ctl.review_seek(int(p[7:]))
                elif p == "present":
                    win.toggle_presentation()
                elif p.startswith("level="):
                    win.playground.inspector.level.set_current(p[6:], emit=True)
        elif parts[0] == "onboarding":
            win.show_onboarding()
            if len(parts) > 1:
                from .onboarding import Onboarding
                ob = win.findChild(Onboarding)
                for _ in range(int(parts[1])):
                    ob._go(1)
        elif parts[0] == "palette":
            win.open_palette()
            if len(parts) > 1:
                from .palette import CommandPalette
                win.findChild(CommandPalette).edit.setText(parts[1])
        else:
            win.go(parts[0])
            pg = win._lazy_pages.get(parts[0])
            if pg is not None and hasattr(pg, "snapshot_setup"):
                pg.snapshot_setup(parts[1:])
    QTimer.singleShot(300, setup)
    def grab():
        win.grab().save(args.snapshot)
        app.quit()
    QTimer.singleShot(int(os.environ.get("DETOUR_SNAP_MS", "2500")), grab)
    return app.exec()
