"""Whack-a-mole for the Logitech MX Keypad: the window, and the glue between game, keypad and sound."""

from __future__ import annotations

import argparse
import functools
import json
import logging
import os
import signal
import sys
import time

from tessera import paths as TP

DATA_DIR = os.path.join(os.path.expanduser(os.environ.get("XDG_DATA_HOME", "~/.local/share")), "whackamole")
CACHE_DIR = os.path.join(os.path.expanduser(os.environ.get("XDG_CACHE_HOME", "~/.cache")), "whackamole")
BEST_PATH = os.path.join(DATA_DIR, "best.json")
LOG_PATH = os.path.join(TP.STATE_DIR, "whackamole.log")
BUS_NAME = "org.tessera.WhackAMole"
BUS_PATH = "/WhackAMole"

KEYMAP = {}
for _i, _keys in enumerate(("7q", "8w", "9e", "4a", "5s", "6d", "1z", "2x", "3c")):
    for _k in _keys:
        KEYMAP[_k] = _i

log = logging.getLogger("whackamole")


def load_best() -> dict:
    try:
        with open(BEST_PATH) as f:
            data = json.load(f)
        return {k: int(v) for k, v in data.items() if isinstance(v, (int, float))}
    except (OSError, ValueError, AttributeError):
        return {}


def save_best(best: dict) -> None:
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(BEST_PATH + ".tmp", "w") as f:
            json.dump(best, f)
        os.replace(BEST_PATH + ".tmp", BEST_PATH)
    except OSError as e:
        log.warning("best scores not saved: %s", e)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="whackamole", description="Whack-a-mole on the Logitech MX Keypad")
    ap.add_argument("--install", action="store_true", help="install its (hidden) desktop entry and icon, then exit")
    ap.add_argument("--debug", action="store_true")
    ap.add_argument("--snapshot", help=argparse.SUPPRESS)   # save the window as a PNG after 3 s (docs)
    args = ap.parse_args(argv)
    if args.install:
        from .install import install
        install()
        return 0

    os.makedirs(TP.STATE_DIR, exist_ok=True)
    logging.basicConfig(level=logging.DEBUG if args.debug else logging.INFO,
                        handlers=[logging.FileHandler(LOG_PATH), logging.StreamHandler()],
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer
    from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath
    from PyQt6.QtWidgets import (QApplication, QButtonGroup, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                                 QVBoxLayout, QWidget)
    from dbus.mainloop.pyqt6 import DBusQtMainLoop
    import dbus
    import dbus.service

    QApplication.setDesktopFileName("whackamole")
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Whack-a-mole")
    DBusQtMainLoop(set_as_default=True)
    sys.excepthook = lambda t, v, tb: log.error("unhandled error", exc_info=(t, v, tb))

    from tessera import device as D
    from tessera import render as R
    from tessera import system

    try:
        bus_name = dbus.service.BusName(BUS_NAME, system.session_bus(), do_not_queue=True)
    except dbus.exceptions.NameExistsException:
        # already open (e.g. Tessera's Apps button clicked again): bring that window forward
        try:
            dbus.Interface(system.session_bus().get_object(BUS_NAME, BUS_PATH), BUS_NAME).Raise()
        except dbus.DBusException:
            pass
        print("Whack-a-mole is already running; brought it to the front.", file=sys.stderr)
        return 0

    from . import sprites
    from .game import LEVELS, Game, cosmetic_change
    from .keypad import KeypadLink
    from .sound import Sounds

    game = Game(best=load_best())
    sounds = Sounds(CACHE_DIR)
    link = KeypadLink()

    @functools.lru_cache(maxsize=800)
    def key_jpeg(spec):
        return R.to_jpeg(sprites.render(spec, D.KEY_SIZE))

    # ------------------------------------------------------------------
    class Board(QWidget):
        """The keypad, drawn: a dark slab with nine keys and the two page buttons."""

        def __init__(self):
            super().__init__()
            self.specs = game.specs()
            self.flash = {}
            self.setMinimumSize(360, 400)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            self.setCursor(Qt.CursorShape.PointingHandCursor)

        def geometry_(self):
            w, h = self.width(), self.height()
            side = min(w, h / 1.25)
            tile = side * .27
            gap = side * .045
            grid = tile * 3 + gap * 2
            x0 = (w - grid) / 2
            y0 = (h - side * 1.25) / 2 + side * .07
            return tile, gap, x0, y0, grid, side

        def key_rect(self, i):
            tile, gap, x0, y0, *_ = self.geometry_()
            return QRectF(x0 + (i % 3) * (tile + gap), y0 + (i // 3) * (tile + gap), tile, tile)

        def page_rects(self):
            tile, gap, x0, y0, grid, side = self.geometry_()
            y = y0 + grid + gap * 1.3
            bw, bh = tile * .8, tile * .34
            return {"left": QRectF(x0 + grid / 2 - bw - gap / 2, y, bw, bh),
                    "right": QRectF(x0 + grid / 2 + gap / 2, y, bw, bh)}

        def paintEvent(self, _):
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            tile, gap, x0, y0, grid, side = self.geometry_()
            slab = QRectF(x0 - gap * 1.4, y0 - gap * 1.4, grid + gap * 2.8, grid + gap * 2.8 + tile * .55)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 70))
            p.drawRoundedRect(slab.translated(0, 8), 26, 26)
            p.setBrush(QColor("#1c1f24"))
            p.drawRoundedRect(slab, 26, 26)
            p.setBrush(QColor("#0b0c0e"))
            p.drawRoundedRect(QRectF(x0 - gap * .6, y0 - gap * .6, grid + gap * 1.2, grid + gap * 1.2), 14, 14)
            px = max(24, round(tile))
            for i, spec in enumerate(self.specs):
                r = self.key_rect(i)
                path = QPainterPath()
                path.addRoundedRect(r, tile * .07, tile * .07)
                p.save()
                p.setClipPath(path)
                p.drawImage(r, sprites.render(spec, px))
                p.restore()
            for side_, r in self.page_rects().items():
                p.setBrush(QColor("#2d3139" if not self.flash.get(side_) else "#4a505c"))
                p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
                p.setPen(QColor("#c9ced6"))
                f = QFont("Noto Sans")
                f.setPixelSize(max(10, int(r.height() * .5)))
                f.setBold(True)
                p.setFont(f)
                p.drawText(r, Qt.AlignmentFlag.AlignCenter, "◀" if side_ == "left" else "▶")
                p.setPen(Qt.PenStyle.NoPen)

        def mousePressEvent(self, e):
            pos = e.position()
            for i in range(9):
                if self.key_rect(i).contains(pos):
                    react(game.press(i, time.monotonic()))
                    return
            for side_, r in self.page_rects().items():
                if r.contains(pos):
                    self.flash[side_] = True
                    QTimer.singleShot(120, lambda s=side_: (self.flash.pop(s, None), self.update()))
                    react(game.page(side_, time.monotonic()))
                    return

    # ------------------------------------------------------------------
    win = QWidget()
    win.setWindowTitle("Whack-a-mole")
    win.setObjectName("root")
    icon_path = os.path.join(os.path.dirname(__file__), "data", "whackamole.svg")
    win.setWindowIcon(QIcon(icon_path))
    app.setWindowIcon(QIcon(icon_path))
    win.setStyleSheet("""
        #root { background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #1f4a2a, stop:1 #12301b); }
        QLabel { color: #f6f0e4; }
        #title { font: 900 30px 'Noto Sans'; color: #ffffff; }
        #status { font: 600 14px 'Noto Sans'; color: #b9d8b0; }
        #pill { background: #fffaf0; border-radius: 16px; }
        #pillLabel { color: #7d6553; font: 700 13px 'Noto Sans'; }
        #pillValue { color: #2b1a0f; font: 900 28px 'Noto Sans'; }
        #hint { color: #9fc296; font: 600 14px 'Noto Sans'; }
        QPushButton { background: #2f6c35; color: #ffffff; border: 0; border-radius: 14px;
                      font: 800 15px 'Noto Sans'; padding: 10px 18px; min-height: 24px; }
        QPushButton:hover { background: #3a7f41; }
        QPushButton:checked { background: #fffaf0; color: #2b1a0f; }
        QPushButton#go { background: #ff5a36; font: 900 18px 'Noto Sans'; padding: 10px 26px; }
        QPushButton#go:hover { background: #ff6d4d; }
        QPushButton#back { background: rgba(255,255,255,0.10); font: 700 13px 'Noto Sans'; padding: 6px 12px;
                           border-radius: 12px; min-height: 18px; }
        QPushButton#back:hover { background: rgba(255,255,255,0.18); }
    """)
    outer = QVBoxLayout(win)
    outer.setContentsMargins(22, 16, 22, 16)
    outer.setSpacing(12)

    head = QHBoxLayout()
    back_btn = QPushButton("◀  Tessera")
    back_btn.setObjectName("back")
    back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    back_btn.setToolTip("Back to Tessera: give the keys back and close the game")
    back_btn.setVisible(system.service_running())
    head.addWidget(back_btn, 0, Qt.AlignmentFlag.AlignVCenter)
    title = QLabel("Whack-a-mole")
    title.setObjectName("title")
    status = QLabel("")
    status.setObjectName("status")
    status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    status.setWordWrap(True)
    head.addWidget(title)
    head.addWidget(status, 1)
    outer.addLayout(head)

    hud = QHBoxLayout()
    hud.setSpacing(10)
    values = {}
    for name in ("Score", "Time", "Combo"):
        box = QWidget()
        box.setObjectName("pill")
        box.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QVBoxLayout(box)
        lay.setContentsMargins(14, 6, 14, 8)
        lay.setSpacing(0)
        lab = QLabel(name)
        lab.setObjectName("pillLabel")
        lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
        val = QLabel("0")
        val.setObjectName("pillValue")
        val.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(lab)
        lay.addWidget(val)
        values[name] = (lab, val)
        hud.addWidget(box, 1)
    outer.addLayout(hud)

    board = Board()
    outer.addWidget(board, 1)

    controls = QHBoxLayout()
    controls.setSpacing(8)
    group = QButtonGroup(win)
    level_btns = {}
    for lv in LEVELS:
        b = QPushButton(lv.capitalize())
        b.setCheckable(True)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        group.addButton(b)
        level_btns[lv] = b
        controls.addWidget(b)
        b.clicked.connect(lambda _=False, l=lv: choose_level(l))
    controls.addStretch(1)
    sound_btn = QPushButton("Sound on")
    sound_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    pause_btn = QPushButton("Pause")
    pause_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    go_btn = QPushButton("Play")
    go_btn.setObjectName("go")
    go_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    for b in (sound_btn, pause_btn, go_btn):
        controls.addWidget(b)
    outer.addLayout(controls)

    hint = QLabel("Whack the moles on the keypad keys. ◀ pauses, ▶ starts. Golden moles score triple, bombs cost 5 seconds.")
    hint.setObjectName("hint")
    hint.setWordWrap(True)
    hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
    outer.addWidget(hint)

    # ------------------------------------------------------------------
    sent: list = [None] * 9
    last_hud = {}

    def react(names):
        for n in names:
            sounds.play(n)
        push()

    def choose_level(lv):
        if game.state in ("ready", "over"):
            game.level = lv
            push()
        else:
            level_btns[game.level].setChecked(True)

    def toggle_sound():
        sounds.muted = not sounds.muted
        sound_btn.setText("Sound off" if sounds.muted else "Sound on")
    sound_btn.clicked.connect(toggle_sound)

    def back_to_tessera():
        app.quit()                      # on_quit gives the keys back
        try:
            system.remote().Show()
        except dbus.DBusException:
            pass
    back_btn.clicked.connect(back_to_tessera)

    class Front(dbus.service.Object):
        @dbus.service.method(BUS_NAME)
        def Raise(self):
            win.showNormal()
            win.raise_()
            win.activateWindow()
    front = Front(system.session_bus(), BUS_PATH)
    pause_btn.clicked.connect(lambda: react(game.page("left", time.monotonic())))
    go_btn.clicked.connect(lambda: react(game.start() if game.state in ("ready", "over") else
                                         game.page("right", time.monotonic())))

    def set_hud(name, label, value, colour="#2b1a0f"):
        key = (label, value, colour)
        if last_hud.get(name) == key:
            return
        last_hud[name] = key
        lab, val = values[name]
        lab.setText(label)
        val.setText(value)
        val.setStyleSheet(f"color: {colour};")

    def push():
        specs = game.specs()
        if link.dev:
            idle = link.dev.pending_images() == 0
            for i, spec in enumerate(specs):
                if spec == sent[i]:
                    continue
                if cosmetic_change(sent[i], spec):
                    if not idle:
                        continue           # wait until the keypad has nothing urgent to draw
                    idle = False           # one cosmetic image per tick
                link.show(i, key_jpeg(spec))
                sent[i] = spec
        if specs != board.specs:
            board.specs = specs
            board.update()
        s = game.stats
        st = game.state
        if st == "ready":
            set_hud("Score", f"Best on {game.level.capitalize()}", str(game.best.get(game.level, 0)))
        else:
            set_hud("Score", "Score", str(s.score))
        secs = int(game.left + .999) if st in ("play", "paused", "over") else 60
        set_hud("Time", "Time", str(secs), "#ff5a36" if st == "play" and game.left <= 10 else "#2b1a0f")
        set_hud("Combo", f"Combo {s.combo}" if s.combo > 1 else "Combo", f"×{s.mult}",
                "#ff5a36" if s.mult >= 3 else "#2b1a0f")
        if not level_btns[game.level].isChecked():
            level_btns[game.level].setChecked(True)
        for b in level_btns.values():
            b.setEnabled(st in ("ready", "over"))
        go_btn.setText({"ready": "Play", "over": "Play again", "paused": "Resume"}.get(st, "Play"))
        go_btn.setEnabled(st in ("ready", "over", "paused"))
        pause_btn.setText("Quit" if st == "paused" else "Pause")
        pause_btn.setEnabled(st in ("play", "countdown", "paused"))
        if game.best_changed:
            game.best_changed = False
            save_best(game.best)

    def tick():
        react(game.update(time.monotonic()))

    timer = QTimer()
    timer.setTimerType(Qt.TimerType.PreciseTimer)
    timer.timeout.connect(tick)
    timer.start(25)

    # keypad input: act on keys going down
    held = {"keys": frozenset(), "page": frozenset()}

    def on_keys(now_held):
        now = time.monotonic()
        for i in sorted(now_held - held["keys"]):
            react(game.press(i, now))
        held["keys"] = now_held
    link.keys.connect(on_keys)

    def on_page(cids):
        now = time.monotonic()
        for cid in cids - held["page"]:
            side = "left" if cid == D.CID_PAGE_LEFT else "right"
            react(game.page(side, now))
        held["page"] = cids
    link.page.connect(on_page)

    def on_link(state, msg):
        status.setText(msg)
        sent[:] = [None] * 9
        held["keys"], held["page"] = frozenset(), frozenset()
        if state != "connected":
            react(game.pause())
        push()
    link.changed.connect(on_link)

    locked = {"now": False}

    def on_lock(is_locked):
        locked["now"] = is_locked
        if is_locked:
            react(game.pause())
            if link.dev or link.borrowed:
                link.release("locked")   # the keys belong to the lock screen now
        else:
            QTimer.singleShot(500, link.acquire)
    system.watch_screen_lock(on_lock)

    def retry():
        if not locked["now"] and link.dev is None and link.state in ("absent", "busy", "error", "off"):
            link.acquire()
    poll = QTimer()
    poll.timeout.connect(retry)
    poll.start(3000)
    if not locked["now"]:
        link.acquire()

    def keyPress(e):
        k = e.text().lower()
        if k in KEYMAP:
            react(game.press(KEYMAP[k], time.monotonic()))
        elif e.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Right):
            react(game.page("right", time.monotonic()))
        elif e.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Left, Qt.Key.Key_P):
            react(game.page("left", time.monotonic()))
        elif e.key() == Qt.Key.Key_M:
            toggle_sound()
    win.keyPressEvent = keyPress
    win.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def on_quit():
        timer.stop()
        poll.stop()
        if game.best_changed:
            save_best(game.best)
        link.release()
        log.info("bye")
    app.aboutToQuit.connect(on_quit)
    signal.signal(signal.SIGINT, lambda *a: app.quit())
    signal.signal(signal.SIGTERM, lambda *a: app.quit())
    pulse = QTimer()
    pulse.start(400)
    pulse.timeout.connect(lambda: None)

    win.resize(620, 820)
    win.show()
    if args.snapshot:
        QTimer.singleShot(3000, lambda: (win.grab().save(args.snapshot), app.quit()))
    push()
    _keep = (bus_name, board, front)   # noqa: F841  keep the bus name for the app's lifetime
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
