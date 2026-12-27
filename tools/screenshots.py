#!/usr/bin/env python3
"""Render the images used in the README and docs (docs/images/).

Runs the real window and key renderer offscreen with the starter layouts, so the
pictures match the app without screenshotting anyone's desktop:

    python3 tools/screenshots.py
"""

import os
import sys
from unittest import mock

os.environ["QT_QPA_PLATFORM"] = "offscreen"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
OUT = os.path.join(ROOT, "docs", "images")

from PyQt6.QtCore import QRectF, Qt  # noqa: E402
from PyQt6.QtGui import QColor, QFont, QImage, QPainter, QPalette  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])
app.setStyle("Breeze")


def breeze_dark() -> QPalette:
    """Plasma 6's Breeze Dark colours, so the window grab looks like a dark desktop."""
    pal = QPalette()
    R_ = QPalette.ColorRole
    for role, color in {
        R_.Window: "#202326", R_.WindowText: "#fcfcfc", R_.Base: "#141618",
        R_.AlternateBase: "#1d1f22", R_.Text: "#fcfcfc", R_.Button: "#292c30",
        R_.ButtonText: "#fcfcfc", R_.Highlight: "#3daee9", R_.HighlightedText: "#fcfcfc",
        R_.ToolTipBase: "#292c30", R_.ToolTipText: "#fcfcfc", R_.PlaceholderText: "#a1a9b1",
        R_.Link: "#1d99f3", R_.BrightText: "#ffffff", R_.Light: "#40454b",
        R_.Midlight: "#33373c", R_.Mid: "#25282c", R_.Dark: "#121416", R_.Shadow: "#0a0b0c",
    }.items():
        pal.setColor(role, QColor(color))
    for role in (R_.WindowText, R_.Text, R_.ButtonText):
        pal.setColor(QPalette.ColorGroup.Disabled, role, QColor("#6e7378"))
    return pal


app.setPalette(breeze_dark())

from tessera import apps as KA  # noqa: E402
from tessera import config as C  # noqa: E402
from tessera import render as R  # noqa: E402
from tessera import vscode as V  # noqa: E402
from tessera.engine import Engine  # noqa: E402
from tessera.gui.main_window import MainWindow  # noqa: E402

KEY, GAP = 118, 40           # the panel's key size and spacing (device.py)


def engine() -> Engine:
    cfg = C.normalize_config({"profiles": C.starter_profiles(), "default_profile": "home"})
    e = Engine(cfg, use_device=False)
    # live keys show plausible values instead of this machine's state
    e.sources.values.update(volume={"volume": 45, "muted": False}, mic={"muted": False},
                            nowplaying=None, browser_audio=True)
    return e


def keypad(e: Engine, profile: str) -> QImage:
    """One layout on a drawing of the keypad: 3 x 3 keys and the two page buttons."""
    e.api_set_profile(profile)
    pad, w = 26, 3 * KEY + 2 * GAP
    img = QImage(w + 2 * pad, w + 2 * pad + 56, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#1b1d21"))
    p.drawRoundedRect(QRectF(0, 0, img.width(), img.height()), 30, 30)
    for i, key in enumerate(e.visible_keys()):
        x, y = pad + (i % 3) * (KEY + GAP), pad + (i // 3) * (KEY + GAP)
        p.drawImage(x, y, R.render_face(e.compute_face(key, i)))
    p.setBrush(QColor("#2c3036"))
    by = pad + w + 18
    for x in (pad, pad + w - 150):
        p.drawRoundedRect(QRectF(x, by, 150, 22), 11, 11)
    p.end()
    return img


def layouts(e: Engine) -> None:
    names = ["Home", "VS Code", "Music"]
    pads = [keypad(e, n) for n in names]
    gap, label_h = 48, 46
    w = sum(i.width() for i in pads) + gap * (len(pads) - 1)
    sheet = QImage(w, pads[0].height() + label_h, QImage.Format.Format_ARGB32)
    sheet.fill(Qt.GlobalColor.transparent)
    p = QPainter(sheet)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    f = QFont()
    f.setPixelSize(24)
    f.setWeight(QFont.Weight.DemiBold)
    p.setFont(f)
    p.setPen(QColor("#8b929c"))
    x = 0
    for name, img in zip(names, pads):
        p.drawImage(x, 0, img)
        p.drawText(QRectF(x, img.height(), img.width(), label_h), int(Qt.AlignmentFlag.AlignCenter), name)
        x += img.width() + gap
    p.end()
    sheet.save(os.path.join(OUT, "layouts.png"))


def window(e: Engine) -> None:
    e.api_set_profile("auto")
    e.on_active_window("code", "main.py - project - Visual Studio Code", "code")   # as if VS Code is in front
    win = MainWindow(e)
    win.resize(1280, 800)
    win.show()
    win._on_device("connected", "")
    win._profile_selected("vscode")
    win.select(0)
    for _ in range(5):
        app.processEvents()
    win.grab().save(os.path.join(OUT, "window.png"))
    win.close()


def apps(e: Engine) -> None:
    """The window with the Apps panel open under its button (the popup is a separate window, so paint it on)."""
    from PyQt6.QtCore import QPoint
    from tessera.gui.apps_panel import AppsPanel
    e.api_set_profile("home")
    win = MainWindow(e)
    win.resize(1280, 800)
    win.show()
    win._on_device("connected", "")
    for _ in range(5):
        app.processEvents()
    shot = win.grab().toImage()
    panel = AppsPanel(e, win)
    panel.adjustSize()
    for _ in range(5):
        app.processEvents()
    pimg = panel.grab().toImage()
    btn = win.apps_btn
    at = btn.mapTo(win, QPoint(0, btn.height() + 4))
    x = min(at.x(), shot.width() - pimg.width() - 16)
    p = QPainter(shot)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    for k in range(14, 0, -2):                       # soft shadow
        p.setBrush(QColor(0, 0, 0, 14))
        p.drawRoundedRect(QRectF(x - k / 2, at.y() + 4 - k / 2, pimg.width() + k, pimg.height() + k), 10 + k, 10 + k)
    p.drawImage(x, at.y(), pimg)
    p.end()
    shot.save(os.path.join(OUT, "apps.png"))
    panel.close()
    win.close()


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    with mock.patch.object(C, "save", lambda cfg: None), \
            mock.patch.object(V, "socket_dirs", return_value=[]), \
            mock.patch.object(KA, "is_open", return_value=False):
        e = engine()
        try:
            layouts(e)
            window(e)
            apps(e)
        finally:
            e.shutdown()
    print("wrote", ", ".join(sorted(os.listdir(OUT))))


if __name__ == "__main__":
    main()
