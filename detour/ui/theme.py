"""The DETOUR design system: colour, type, spacing and colour scales.

Colour has one meaning everywhere:
  agent / greedy ......... ice cyan
  positive / reward ...... mint
  exploration ............ amber
  danger / negative ...... coral
  learning / maths ....... violet
"""

from __future__ import annotations

import math
from pathlib import Path

from PyQt6.QtGui import QColor, QFont, QFontDatabase

ASSETS = Path(__file__).resolve().parent.parent / "assets"

# ---- surfaces -------------------------------------------------------------
BG0 = "#0A0B0D"       # window
BG1 = "#0F1113"       # panels
BG2 = "#14171A"       # raised
BG3 = "#1A1E22"       # controls
BG4 = "#22272C"       # hover
LINE = "#23282D"
LINE2 = "#2E343A"
TEXT = "#ECE7DF"      # warm off-white
TEXT2 = "#A7A198"
TEXT3 = "#6F6A63"
TEXT4 = "#4A4743"

# ---- meaning --------------------------------------------------------------
AGENT = "#62E3EC"
AGENT_DIM = "#2D8C93"
MINT = "#5FE3A1"
AMBER = "#F4B04A"
CORAL = "#FF6A55"
VIOLET = "#A38CFF"
WHITE = "#F6F3EE"

# colourblind-safe alternatives (Okabe-Ito)
CB = {"pos": "#56B4E9", "neg": "#E69F00", "agent": "#F0F0F0", "explore": "#E69F00"}

SANS = "IBM Plex Sans"
MONO = "IBM Plex Mono"

_settings = {"colorblind": False, "reduced_motion": False, "contrast": False}


def configure(**kw) -> None:
    _settings.update(kw)


def setting(name: str):
    return _settings.get(name)


def load_fonts() -> None:
    for f in sorted((ASSETS / "fonts").glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(f))


def font(size: float = 13, weight: int = 400, mono: bool = False, spacing: float = 0.0) -> QFont:
    f = QFont(MONO if mono else SANS)
    f.setPixelSize(max(1, int(round(size))))
    f.setWeight(QFont.Weight(weight))
    if spacing:
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return f


def qc(hex_or_color, alpha: float | None = None) -> QColor:
    c = QColor(hex_or_color)
    if alpha is not None:
        c.setAlphaF(max(0.0, min(1.0, alpha)))
    return c


def mix(a, b, t: float) -> QColor:
    a, b = QColor(a), QColor(b)
    t = max(0.0, min(1.0, t))
    return QColor.fromRgbF(a.redF() + (b.redF() - a.redF()) * t, a.greenF() + (b.greenF() - a.greenF()) * t,
                           a.blueF() + (b.blueF() - a.blueF()) * t, a.alphaF() + (b.alphaF() - a.alphaF()) * t)


def pos_color() -> str:
    return CB["pos"] if _settings["colorblind"] else MINT


def neg_color() -> str:
    return CB["neg"] if _settings["colorblind"] else CORAL


def explore_color() -> str:
    return CB["explore"] if _settings["colorblind"] else AMBER


# ---- perceptual colour scales (OKLab interpolation) -------------------------
def _srgb_to_lin(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _lin_to_srgb(c):
    c = max(0.0, min(1.0, c))
    return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def _to_oklab(col: QColor):
    r, g, b = (_srgb_to_lin(x) for x in (col.redF(), col.greenF(), col.blueF()))
    l = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
    m = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    s = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b
    l, m, s = (math.copysign(abs(x) ** (1 / 3), x) for x in (l, m, s))
    return (0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
            1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
            0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s)


def _from_oklab(L, A, B) -> QColor:
    l = (L + 0.3963377774 * A + 0.2158037573 * B) ** 3
    m = (L - 0.1055613458 * A - 0.0638541728 * B) ** 3
    s = (L - 0.0894841775 * A - 1.2914855480 * B) ** 3
    r = 4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s
    g = -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s
    b = -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s
    return QColor.fromRgbF(_lin_to_srgb(r), _lin_to_srgb(g), _lin_to_srgb(b))


class Scale:
    """A colour ramp through OKLab stops; ``at(t)`` for t in [0, 1]."""

    def __init__(self, stops):
        self.stops = [_to_oklab(QColor(c)) for c in stops]
        self._cache: dict = {}

    def at(self, t: float) -> QColor:
        t = 0.0 if t != t else max(0.0, min(1.0, t))
        k = int(t * 255)
        hit = self._cache.get(k)
        if hit is not None:
            return QColor(hit)
        n = len(self.stops) - 1
        x = k / 255 * n
        i = min(int(x), n - 1)
        f = x - i
        a, b = self.stops[i], self.stops[i + 1]
        c = _from_oklab(*(a[j] + (b[j] - a[j]) * f for j in range(3)))
        self._cache[k] = QColor(c)
        return c


_scales: dict = {}


def diverging() -> Scale:
    """Negative → neutral graphite → positive."""
    key = ("div", _settings["colorblind"])
    if key not in _scales:
        if _settings["colorblind"]:
            _scales[key] = Scale(["#E69F00", "#7A5A22", "#24272B", "#2B5C7A", "#56B4E9"])
        else:
            _scales[key] = Scale(["#FF6A55", "#8A3A31", "#23272B", "#2C7556", "#6BF0AE"])
    return _scales[key]


def sequential() -> Scale:
    """Low → high (visits, magnitudes): graphite → violet → ice."""
    key = ("seq", _settings["colorblind"])
    if key not in _scales:
        if _settings["colorblind"]:
            _scales[key] = Scale(["#1A1D21", "#2E3F6B", "#6A7A8F", "#C9B85A", "#FDE96A"])
        else:
            _scales[key] = Scale(["#16181B", "#2B2559", "#5B47C9", "#8FA4F5", "#C7F6FF"])
    return _scales[key]


def value_color(v: float, lo: float, hi: float) -> QColor:
    """Diverging colour for a signed value with zero at the neutral midpoint."""
    span = max(abs(lo), abs(hi), 1e-9)
    return diverging().at(0.5 + 0.5 * v / span)


def stylesheet() -> str:
    return f"""
    QWidget {{ background: transparent; color: {TEXT}; }}
    QComboBox, QLineEdit, QMenu, QCheckBox, QListWidget {{ font-family: "{SANS}"; font-size: 13px; }}
    QMainWindow, #Root {{ background: {BG0}; }}
    QToolTip {{ background: {BG3}; color: {TEXT}; border: 1px solid {LINE2}; padding: 6px 8px;
                border-radius: 6px; font-size: 12px; }}
    QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
    QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}
    QScrollBar::handle:vertical {{ background: {LINE2}; border-radius: 3px; min-height: 24px; }}
    QScrollBar::handle:vertical:hover {{ background: {TEXT4}; }}
    QScrollBar:horizontal {{ background: transparent; height: 8px; margin: 2px; }}
    QScrollBar::handle:horizontal {{ background: {LINE2}; border-radius: 3px; min-width: 24px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
    QLineEdit, QPlainTextEdit, QTextEdit {{ background: {BG2}; border: 1px solid {LINE2}; border-radius: 7px;
                padding: 6px 9px; selection-background-color: {AGENT_DIM}; }}
    QLineEdit:focus, QPlainTextEdit:focus {{ border-color: {AGENT_DIM}; }}
    QComboBox {{ background: {BG3}; border: 1px solid {LINE2}; border-radius: 7px; padding: 5px 10px;
                 min-height: 18px; }}
    QComboBox:hover {{ border-color: {TEXT4}; }}
    QComboBox::drop-down {{ border: none; width: 18px; }}
    QComboBox QAbstractItemView {{ background: {BG2}; border: 1px solid {LINE2}; border-radius: 8px;
                 selection-background-color: {BG4}; outline: none; padding: 4px; }}
    QMenu {{ background: {BG2}; border: 1px solid {LINE2}; border-radius: 9px; padding: 5px; }}
    QMenu::item {{ padding: 7px 22px 7px 12px; border-radius: 6px; }}
    QMenu::item:selected {{ background: {BG4}; }}
    QMenu::item:disabled {{ color: {TEXT4}; }}
    QMenu::separator {{ height: 1px; background: {LINE}; margin: 5px 6px; }}
    QDialog {{ background: {BG1}; }}
    QCheckBox {{ spacing: 8px; }}
    QListWidget {{ background: {BG2}; border: 1px solid {LINE}; border-radius: 8px; outline: none; }}
    QListWidget::item {{ padding: 7px 9px; border-radius: 6px; }}
    QListWidget::item:selected {{ background: {BG4}; color: {TEXT}; }}
    """


def ink_for(bg) -> str:
    """Readable text colour on top of ``bg`` (dark ink on bright fills)."""
    c = QColor(bg)
    lum = 0.2126 * c.redF() ** 2.2 + 0.7152 * c.greenF() ** 2.2 + 0.0722 * c.blueF() ** 2.2
    return "#0E1012" if lum > 0.22 else WHITE
