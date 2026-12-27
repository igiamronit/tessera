#!/usr/bin/env python3
"""Render the application icon (detour/assets/detour.png) from the same painter as the top-bar logo."""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QRectF, Qt                    # noqa: E402
from PyQt6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPen  # noqa: E402
from PyQt6.QtWidgets import QApplication              # noqa: E402

from detour.ui import theme as T                      # noqa: E402
from detour.ui.main_window import paint_logo          # noqa: E402


def render(size: int) -> QImage:
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    m = size * 0.04
    tile = QRectF(m, m, size - 2 * m, size - 2 * m)
    g = QLinearGradient(tile.topLeft(), tile.bottomRight())
    g.setColorAt(0, QColor("#15191D"))
    g.setColorAt(1, QColor(T.BG0))
    p.setBrush(g)
    p.setPen(QPen(QColor("#2A3036"), max(1.0, size / 128)))
    p.drawRoundedRect(tile, size * 0.22, size * 0.22)
    inner = size * 0.6
    o = (size - inner) / 2
    paint_logo(p, QRectF(o, o, inner, inner))
    p.end()
    return img


def svg(size: int = 256) -> str:
    """The same drawing as render(), as SVG: desktops find a scalable icon in folders that already exist."""
    m = size * 0.04
    t = size - 2 * m
    inner = size * 0.6
    o = (size - inner) / 2
    cell = inner / 3.3
    gap = (inner - 3 * cell) / 2

    def ctr(i, j):
        return o + j * (cell + gap) + cell / 2, o + i * (cell + gap) + cell / 2

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 {size} {size}">',
           '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
           f'<stop offset="0" stop-color="#15191D"/><stop offset="1" stop-color="{T.BG0}"/></linearGradient></defs>',
           f'<rect x="{m:.2f}" y="{m:.2f}" width="{t:.2f}" height="{t:.2f}" rx="{size * 0.22:.2f}" fill="url(#g)" '
           f'stroke="#2A3036" stroke-width="{max(1.0, size / 128):.2f}"/>']
    for i in range(3):
        for j in range(3):
            x, y = o + j * (cell + gap), o + i * (cell + gap)
            col = "#2A2F35" if (i, j) == (1, 1) else "#1A1E22"
            out.append(f'<rect x="{x:.2f}" y="{y:.2f}" width="{cell:.2f}" height="{cell:.2f}" '
                       f'rx="{cell * 0.22:.2f}" fill="{col}"/>')
    pts = " ".join(f"{x:.2f},{y:.2f}" for x, y in (ctr(1, 0), ctr(0, 0), ctr(0, 2), ctr(1, 2)))
    out.append(f'<polyline points="{pts}" fill="none" stroke="{T.AGENT}" stroke-width="{max(1.6, inner * 0.09):.2f}" '
               'stroke-linecap="round" stroke-linejoin="round"/>')
    x, y = ctr(1, 2)
    out.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{cell * 0.26:.2f}" fill="{T.MINT}"/>')
    x, y = ctr(1, 0)
    out.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{cell * 0.2:.2f}" fill="{T.TEXT}"/>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


def main() -> int:
    QApplication(sys.argv[:1])
    out = ROOT / "detour" / "assets"
    render(256).save(str(out / "detour.png"))
    (out / "detour.svg").write_text(svg())
    print(out / "detour.png")
    print(out / "detour.svg")
    return 0


if __name__ == "__main__":
    sys.exit(main())
