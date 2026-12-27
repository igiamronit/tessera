"""Start Tessera: one instance per session, tray icon, window, engine, D-Bus service."""

from __future__ import annotations

import argparse
import logging
import logging.handlers
import os
import signal
import sys
import threading

from . import paths


def setup_logging(debug: bool) -> None:
    os.makedirs(paths.STATE_DIR, exist_ok=True)
    handlers = [logging.handlers.RotatingFileHandler(paths.LOG_PATH, maxBytes=1_000_000, backupCount=2)]
    if sys.stderr and sys.stderr.isatty():
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.DEBUG if debug else logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # An exception in a Qt slot would otherwise abort the whole app (PyQt6 default).
    sys.excepthook = lambda t, v, tb: logging.getLogger("tessera").error("unhandled error", exc_info=(t, v, tb))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="tessera", description="Logitech MX Keypad companion for KDE Plasma")
    ap.add_argument("--background", action="store_true", help="start in the tray without opening the window")
    ap.add_argument("--debug", action="store_true", help="verbose log")
    args = ap.parse_args(argv)
    setup_logging(args.debug)
    log = logging.getLogger("tessera")

    from PyQt6.QtCore import Qt, QTimer
    from PyQt6.QtGui import QIcon
    from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon
    from dbus.mainloop.pyqt6 import DBusQtMainLoop
    import dbus

    QApplication.setDesktopFileName("tessera")
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Tessera")
    app.setOrganizationName("tessera")
    app.setQuitOnLastWindowClosed(False)
    DBusQtMainLoop(set_as_default=True)
    from .render import _ensure_icon_theme
    _ensure_icon_theme()

    from . import config as C
    from . import system

    if system.service_running():
        try:
            if not args.background:
                system.remote().Show()
        except dbus.DBusException as e:
            print(f"Tessera is already running but did not answer: {e}", file=sys.stderr)
            return 1
        return 0
    busname = system.claim_name()
    if busname is None:   # another copy started at the same moment and won
        if not args.background:
            try:
                system.remote().Show()
            except dbus.DBusException:
                pass
        return 0

    from .engine import Engine
    from .gui.common import app_icon
    from .gui.main_window import MainWindow

    cfg = C.load()
    try:
        C.backup(cfg)
    except OSError:
        pass
    engine = Engine(cfg)
    win = MainWindow(engine)
    app.setWindowIcon(app_icon())

    def quit_app():
        win.flush()
        win.keep_running_in_tray = False
        app.quit()
    win.on_quit = quit_app

    # tray
    tray = None
    if QSystemTrayIcon.isSystemTrayAvailable():
        tray = QSystemTrayIcon(app_icon(), app)
        tray.setToolTip("Tessera · MX Keypad")
        menu = QMenu()
        menu.addAction(QIcon.fromTheme("configure"), "Open Tessera", lambda: show_window())
        from . import apps as KA
        KA.menu_into(menu.addMenu(QIcon.fromTheme("applications-games"), "Keypad apps"), engine,
                     on_fail=lambda name: tray.showMessage("Tessera", f"Couldn't start {name}."))
        prof_menu = menu.addMenu(QIcon.fromTheme("view-list-icons"), "Profile")
        bright_menu = menu.addMenu(QIcon.fromTheme("brightness-high"), "Brightness")
        for pct in (10, 25, 50, 75, 100):
            bright_menu.addAction(f"{pct} %", lambda p=pct: engine.api_brightness(p))
        bright_menu.addAction("Keys off / on", lambda: engine._brightness_action({"op": "toggle"}))
        menu.addSeparator()
        menu.addAction(QIcon.fromTheme("application-exit"), "Quit", quit_app)

        def fill_profiles():
            prof_menu.clear()
            a = prof_menu.addAction("Automatic (follow windows)", lambda: engine.api_set_profile("auto"))
            a.setCheckable(True)
            a.setChecked(engine.pinned_profile is None)
            prof_menu.addSeparator()
            for p in engine.cfg["profiles"]:
                act = prof_menu.addAction(p["name"], lambda pid=p["id"]: engine.api_set_profile(pid))
                act.setCheckable(True)
                act.setChecked(engine.pinned_profile == p["id"])
        prof_menu.aboutToShow.connect(fill_profiles)
        tray.setContextMenu(menu)

        def tray_activated(reason):
            if reason == QSystemTrayIcon.ActivationReason.Trigger:
                if win.isVisible() and not win.isMinimized():
                    win.hide()
                else:
                    show_window()
        tray.activated.connect(tray_activated)

        def update_tip(*_):
            st = {"connected": "connected", "absent": "not plugged in", "no_permission": "needs permission",
                  "lent": f"in use by {engine.dev_detail}",
                  "error": "error"}.get(engine.dev_state, engine.dev_state)
            tray.setToolTip(f"Tessera · MX Keypad {st}\nProfile: {engine.profile()['name']} › {engine.view_name()}")
        engine.deviceChanged.connect(update_tip)
        engine.viewChanged.connect(update_tip)
        update_tip()
        tray.show()
    else:
        win.keep_running_in_tray = False

    def show_window():
        win.show()
        win.setWindowState(win.windowState() & ~Qt.WindowState.WindowMinimized)
        win.raise_()
        win.activateWindow()

    class Controller:
        def on_active_window(self, wclass, caption, desktop, pid=0):
            system.ACTIVE["class"], system.ACTIVE["caption"] = wclass, caption
            held = system.view_held()
            if held:
                # a key is briefly visiting another window: follow only where focus ends up
                self._pending = (wclass, caption, desktop, pid)
                if not getattr(self, "_pending_timer", False):
                    self._pending_timer = True
                    QTimer.singleShot(int(held * 1000) + 50, self._apply_pending)
                return
            self._pending = None
            self._apply_window(wclass, caption, desktop, pid)

        def _apply_pending(self):
            self._pending_timer = False
            held = system.view_held()
            if held:
                self._pending_timer = True
                QTimer.singleShot(int(held * 1000) + 50, self._apply_pending)
                return
            if getattr(self, "_pending", None):
                args, self._pending = self._pending, None
                self._apply_window(*args)

        def _apply_window(self, wclass, caption, desktop, pid=0):
            engine.own_window_active = wclass.lower() in ("tessera",)
            if engine.own_window_active:
                # editing in Tessera itself: keep the keypad on the app you came from
                win._on_window_seen(wclass, caption, desktop)
                return
            engine.on_active_window(wclass, caption, desktop, pid)

        def show_window(self):
            show_window()

        def on_vscode_state(self, focused, claude, sock_path):
            engine.on_vscode_state(focused, claude, sock_path)

        def __getattr__(self, name):
            if name.startswith("api_"):
                return getattr(engine, name)
            raise AttributeError(name)

        def quit_app(self):
            QTimer.singleShot(0, quit_app)

        def api_reload(self):
            QTimer.singleShot(0, lambda: win._load_cfg(C.load()))

    controller = Controller()
    try:
        app.tessera_service = system.TesseraService(controller, busname)   # kept alive with the app
    except dbus.DBusException as e:
        log.error("cannot register D-Bus service: %s", e)

    def load_tracker(attempt=1):
        started = system._now()
        if system.install_kwin_tracker(paths.STATE_DIR):
            log.info("KWin window tracker loaded")

        def verify():
            # the tracker reports the current window as soon as it runs; silence means it
            # isn't running, and then the keypad wouldn't follow windows at all
            if system.TRACKER["heard"] < started:
                if attempt < 3:
                    log.warning("KWin window tracker didn't report; loading it again")
                    load_tracker(attempt + 1)
                else:
                    log.error("KWin window tracker isn't running; the keypad won't follow windows")
        QTimer.singleShot(3000, verify)
    load_tracker()
    system.watch_kwin_restart(lambda: QTimer.singleShot(1500, load_tracker))
    system.watch_screen_lock(engine.set_locked)
    engine.notice.connect(lambda t, b: system.notify(t, b, "tessera"))

    def on_quit():
        log.info("quitting")
        system.remove_kwin_tracker()
        engine.shutdown()
        try:
            C.save(engine.cfg)
        except OSError:
            pass
    app.aboutToQuit.connect(on_quit)

    # let Ctrl+C / SIGTERM stop the Qt loop cleanly
    signal.signal(signal.SIGINT, lambda *a: app.quit())
    signal.signal(signal.SIGTERM, lambda *a: app.quit())
    pulse = QTimer()
    pulse.start(400)
    pulse.timeout.connect(lambda: None)

    # VS Code helper: install or update it quietly, then learn the open windows' state
    from . import vscode as V

    def vscode_setup():
        try:
            if V.needs_install():
                V.install_extension()
        except Exception as e:  # noqa: BLE001
            log.warning("VS Code helper not installed: %s", e)
    threading.Thread(target=vscode_setup, daemon=True).start()
    QTimer.singleShot(800, engine.refresh_vscode)

    if not args.background:
        show_window()
    log.info("Tessera started (background=%s)", args.background)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
