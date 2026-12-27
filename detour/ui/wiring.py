"""Connect the stage, the keypad logic and the physical keypad (if any)."""

from __future__ import annotations

from PyQt6.QtCore import QTimer

from .keypad_logic import KeypadLogic


def wire(win, settings, simulate: bool = False) -> None:
    ctl = win.ctl
    stage = win.playground.stage

    def cell_at_key(k: int):
        r0, c0 = (win.device.viewport if (win.device is not None and win.device.connected) else stage.viewport)
        w = ctl.session.world
        r, c = divmod(k, 3)
        r, c = r + r0, c + c0
        return w.index(r, c) if w.inside(r, c) else None

    logic = KeypadLogic(ctl, cell_at_key, settings.get("double_ms"), settings.get("hold_ms"),
                        settings.get("keypad_mapping"))
    win.logic = logic

    def sync_banner():
        text, color = logic.banner()
        stage.banner, stage.banner_color = text, color
        stage.update()

    logic.changed.connect(sync_banner)
    ctl.changed.connect(lambda what: sync_banner() if what in ("tool", "lock", "session") else None)
    sync_banner()

    # on-screen twin → the same logic as the hardware
    stage.key_event.connect(logic.key)
    stage.page_event.connect(lambda side, down: _twin_page(logic, side, down))

    def on_cell(s: int, btn: str):
        if btn == "right":
            ctl.select(s)
        else:
            ctl.apply_tool(s)
    stage.cell_clicked.connect(on_cell)

    # picking a drawing tool on the desktop puts the keypad in Edit, so presses on either use it
    def on_tool(what: str):
        if what == "tool" and ctl.tool != "select" and logic.mode != "edit":
            logic.mode = "edit"
            logic.changed.emit()
    ctl.changed.connect(on_tool)

    # acknowledgements on the twin
    def flash(title, color):
        stage.flash_text = (title, color)
        stage.flash_until = _now() + 0.9
        stage.update()
        if win.device is not None:
            win.device.flash(title, color)
    logic.flash.connect(flash)

    def ack(k, color):
        if win.device is not None:
            win.device.ack(k, color)
    logic.key_feedback.connect(ack)

    from .controller import ANIMATED_UP_TO
    from .sounds import Sounds
    win.sound = Sounds(bool(settings.get("sound")), float(settings.get("volume")))
    ctl.stepped.connect(lambda rec: win.sound.on_record(rec, ctl.speed <= ANIMATED_UP_TO))
    ctl.changed.connect(lambda what: win.sound.play("edit") if what == "edit" and not ctl.playing else None)
    logic.flash.connect(lambda *_: win.sound.play("mode"))

    if simulate:
        win.set_device_state("simulator", "Simulator only", False)
        return

    from .device_bridge import DeviceBridge
    dev = DeviceBridge(win, ctl, settings)
    win.device = dev
    dev.keys.connect(lambda held: (logic.keys_held(set(held)), stage.set_hw_pressed(held)))

    def pages(held):
        stage.hw_pages = set(held)
        stage.update()
        logic.pages_held(set(held))
    dev.pages.connect(pages)
    if settings.get("auto_connect"):
        QTimer.singleShot(600, lambda: dev.connect_keypad(quiet=True))


_twin_down = {}


def _twin_page(logic, side: str, down: bool) -> None:
    """The twin's page buttons: a press-and-hold works like the hardware's."""
    held = {s for s, d in _twin_down.items() if d}
    if down:
        held.add(side)
    else:
        held.discard(side)
    _twin_down[side] = down
    logic.pages_held(held)


def _now() -> float:
    import time
    return time.monotonic()
