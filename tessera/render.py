"""Draw key faces (118x118) with QPainter and encode them as keypad JPEGs.

A *face* is a plain dict:
    bg, fg            colours ("#rrggbb")
    icon              theme icon name, file path, or "char:<text>" for a glyph/emoji
    image             optional picture file drawn edge to edge
    label             caption text
    label_pos         bottom | top | center | hidden
    font_size         caption size in px
    big               optional large text (live values), replaces the icon
    progress          optional 0..100 bar along the bottom
    pressed           draw the pressed state
    highlight         draw an attention ring (blinking keys)
"""

from __future__ import annotations

import functools
import os

from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QRect, QRectF, QSize, Qt
from PyQt6.QtGui import (QColor, QFont, QFontMetrics, QIcon, QImage, QLinearGradient, QPainter,
                         QPainterPath, QPen, QPixmap)

from .device import KEY_SIZE, MAX_SINGLE_JPEG

_icon_theme_checked = False


def _ensure_icon_theme() -> None:
    global _icon_theme_checked
    if _icon_theme_checked:
        return
    _icon_theme_checked = True
    paths = list(QIcon.themeSearchPaths())
    data_dirs = [os.path.expanduser("~/.local/share")] + \
        os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":")
    for d in data_dirs:
        p = os.path.join(d, "icons")
        if os.path.isdir(p) and p not in paths:
            paths.append(p)
    QIcon.setThemeSearchPaths(paths)
    if not QIcon.themeName() or QIcon.themeName() == "hicolor":
        from PyQt6.QtGui import QGuiApplication
        dark = QGuiApplication.palette().window().color().lightness() < 128
        QIcon.setThemeName("breeze-dark" if dark else "breeze")
    if not QIcon.fallbackThemeName():
        QIcon.setFallbackThemeName("breeze")


_ICON_INDEX: dict | None = None
_SIZE_RANK = {"scalable": 0, "64": 1, "48": 2, "96": 3, "128": 4, "256": 5, "32": 6, "24": 7, "22": 8, "16": 9}


def _icon_index() -> dict:
    """name -> best file, preferring Breeze Dark (light glyphs read well on dark keys)."""
    global _ICON_INDEX
    if _ICON_INDEX is not None:
        return _ICON_INDEX
    idx: dict = {}
    bases = [os.path.expanduser("~/.local/share/icons")] + \
        [os.path.join(d, "icons") for d in os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":")]
    for prio, theme in enumerate(("breeze-dark", "breeze", "hicolor")):
        for base in bases:
            root = os.path.join(base, theme)
            if not os.path.isdir(root):
                continue
            for dirpath, _dirs, files in os.walk(root):
                parts = os.path.relpath(dirpath, root).split(os.sep)
                size = next((p.split("x")[0].split("@")[0] for p in parts if p.split("x")[0].split("@")[0] in _SIZE_RANK), None)
                rank = (prio, _SIZE_RANK.get(size, 10))
                for f in files:
                    if not f.endswith((".svg", ".png")):
                        continue
                    name = f.rsplit(".", 1)[0]
                    cur = idx.get(name)
                    if cur is None or rank < cur[0]:
                        idx[name] = (rank, os.path.join(dirpath, f))
    # last resort: plain app icons in pixmaps folders (e.g. /usr/share/pixmaps/chatgpt.png)
    for base in bases:
        pix = os.path.join(os.path.dirname(base), "pixmaps")
        if os.path.isdir(pix):
            for f in os.listdir(pix):
                name, _, ext = f.rpartition(".")
                if ext in ("svg", "png") and name not in idx:
                    idx[name] = ((9, 0), os.path.join(pix, f))
    _ICON_INDEX = {k: v[1] for k, v in idx.items()}
    return _ICON_INDEX


@functools.lru_cache(maxsize=512)
@functools.lru_cache(maxsize=32)
def app_icon(spec: str) -> str:
    """"app:code_code,code" -> the icon of the first of those installed apps (a theme
    name or a file), or "" if none is installed."""
    from .actions import find_app
    for app_id in spec[4:].split(","):
        info = find_app(app_id.strip())
        if info and info.get("icon"):
            return info["icon"]
    return ""


def _load_icon_pixmap(icon: str, size: int) -> QPixmap | None:
    _ensure_icon_theme()
    if icon.startswith("app:"):
        icon = app_icon(icon) or "applications-development"
    if not icon:
        return None
    path = os.path.expanduser(icon)
    if path.startswith("/"):
        if not os.path.exists(path):
            return None
        if path.lower().endswith(".svg"):
            pm = QIcon(path).pixmap(QSize(size, size))
        else:
            pm = QPixmap(path)
            if not pm.isNull():
                pm = pm.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        return None if pm.isNull() else pm
    found = _icon_index().get(icon)
    if found:
        ic = QIcon(found)
    else:
        ic = QIcon.fromTheme(icon)
        if ic.isNull():
            return None
    pm = ic.pixmap(QSize(size, size))
    if not pm.isNull() and pm.width() < size and found and found.endswith(".png"):
        pm = pm.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    return None if pm.isNull() else pm


@functools.lru_cache(maxsize=64)
def _load_picture(path: str) -> QImage | None:
    path = os.path.expanduser(path)
    if not path or not os.path.exists(path):
        return None
    img = QImage(path)
    return None if img.isNull() else img


def clear_caches() -> None:
    _load_icon_pixmap.cache_clear()
    _load_picture.cache_clear()


def _font(px: int, bold: bool = True, mono: bool = False) -> QFont:
    f = QFont("Noto Sans Mono" if mono else "Noto Sans")
    f.setPixelSize(max(6, int(px)))
    f.setWeight(QFont.Weight.Bold if bold else QFont.Weight.DemiBold)
    return f


def _fit_text(text: str, width: int, max_lines: int, px: int, min_px: int = 9, mono=False):
    """Largest font (<= px) at which `text` wraps into max_lines within width."""
    flags = int(Qt.AlignmentFlag.AlignHCenter) | int(Qt.TextFlag.TextWordWrap)
    for size in range(int(px), min_px - 1, -1):
        f = _font(size, mono=mono)
        fm = QFontMetrics(f)
        r = fm.boundingRect(QRect(0, 0, width, 1000), flags, text)
        lines = max(1, round(r.height() / max(1, fm.lineSpacing())))
        longest_word = max((fm.horizontalAdvance(w) for w in text.split()), default=0)
        if r.width() <= width and lines <= max_lines and longest_word <= width:
            return f, r.height()
    f = _font(min_px, mono=mono)
    return f, QFontMetrics(f).lineSpacing() * max_lines


def _fit_label(text: str, width: int, max_lines: int, px: int, min_px: int = 12):
    """Like _fit_text, but never smaller than min_px: text that still doesn't fit is
    shortened with "…" (a readable start beats an unreadable whole)."""
    f, h = _fit_text(text, width, max_lines, px, min_px=min_px)
    flags = int(Qt.AlignmentFlag.AlignHCenter) | int(Qt.TextFlag.TextWordWrap)
    fm = QFontMetrics(f)

    def fits(t):
        r = fm.boundingRect(QRect(0, 0, width, 1000), flags, t)
        longest = max((fm.horizontalAdvance(w) for w in t.split()), default=0)
        lines = max(1, round(r.height() / max(1, fm.lineSpacing())))   # same rule as _fit_text
        return lines <= max_lines and longest <= width
    if fits(text):
        return text, f, h
    words = text.split()
    while words:
        words.pop()
        cand = " ".join(words).rstrip(" ·-–,") + "…"
        if words and fits(cand):
            return cand, f, fm.boundingRect(QRect(0, 0, width, 1000), flags, cand).height()
    cand = fm.elidedText(text, Qt.TextElideMode.ElideRight, width)
    return cand, f, fm.lineSpacing()


def _contrast_shadow(c: QColor) -> QColor:
    return QColor(0, 0, 0, 140) if c.lightness() > 128 else QColor(0, 0, 0, 0)


def render_face(face: dict, size: int = KEY_SIZE) -> QImage:
    img = QImage(size, size, QImage.Format.Format_RGB32)
    bg = QColor(face.get("bg") or "#1c1d21")
    if not bg.isValid():
        bg = QColor("#1c1d21")
    fg = QColor(face.get("fg") or "#ffffff")
    if not fg.isValid():
        fg = QColor("#ffffff")
    img.fill(bg)
    p = QPainter(img)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing |
                     QPainter.RenderHint.SmoothPixmapTransform)
    s = size / KEY_SIZE  # scale factor for previews drawn larger/smaller
    pad = round(7 * s)

    # subtle top light, so flat colours look like a lit screen (not on black: blank keys stay dark)
    if bg.name() != "#000000":
        grad = QLinearGradient(0, 0, 0, size)
        grad.setColorAt(0, QColor(255, 255, 255, 26))
        grad.setColorAt(0.55, QColor(255, 255, 255, 0))
        p.fillRect(0, 0, size, size, grad)

    picture = _load_picture(face["image"]) if face.get("image") else None
    if picture is not None:
        scaled = picture.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                Qt.TransformationMode.SmoothTransformation)
        p.drawImage((size - scaled.width()) // 2, (size - scaled.height()) // 2, scaled)

    label = (face.get("label") or "").strip()
    pos = face.get("label_pos") or "bottom"
    if pos == "hidden":
        label = ""
    big = (face.get("big") or "").strip()
    icon = face.get("icon") or ""
    fsize = int(face.get("font_size") or 15) * s

    # regions
    label_h = 0
    label_font = None
    if label and pos in ("bottom", "top"):
        label, label_font, label_h = _fit_label(label, size - 2 * pad, 2, fsize, min_px=int(12 * s))
    content = QRect(pad, pad, size - 2 * pad, size - 2 * pad)
    if pos == "bottom" and label_h:
        content.setBottom(size - pad - label_h - round(3 * s))
    elif pos == "top" and label_h:
        content.setTop(pad + label_h + round(3 * s))
    if face.get("progress") is not None:
        content.setBottom(content.bottom() - round(5 * s))

    if picture is not None and label:
        shade = QLinearGradient(0, size * 0.45, 0, size)
        shade.setColorAt(0, QColor(0, 0, 0, 0))
        shade.setColorAt(1, QColor(0, 0, 0, 170))
        if pos == "top":
            shade = QLinearGradient(0, size * 0.55, 0, 0)
            shade.setColorAt(0, QColor(0, 0, 0, 0))
            shade.setColorAt(1, QColor(0, 0, 0, 170))
        p.fillRect(0, 0, size, size, shade)

    p.setPen(fg)
    if big:
        f, _ = _fit_text(big, content.width(), 2, min(content.height() * 0.62, 34 * s), min_px=int(10 * s))
        p.setFont(f)
        p.drawText(content, int(Qt.AlignmentFlag.AlignCenter) | int(Qt.TextFlag.TextWordWrap), big)
    elif icon.startswith("char:"):
        glyph = icon[5:]
        f, _ = _fit_text(glyph, content.width(), 1, min(content.height() * 0.8, 60 * s), min_px=int(10 * s))
        p.setFont(f)
        p.drawText(content, int(Qt.AlignmentFlag.AlignCenter), glyph)
    elif icon:
        side = int(min(content.width(), content.height()) * (0.74 if label_h else 0.8))
        if pos == "center" and label:
            side = int(min(content.width(), content.height()) * 0.8)
        pm = _load_icon_pixmap(icon, max(8, side))
        if pm is not None:
            x = content.x() + (content.width() - pm.width() // max(1, int(pm.devicePixelRatio()))) // 2
            y = content.y() + (content.height() - pm.height() // max(1, int(pm.devicePixelRatio()))) // 2
            if pos == "center" and label:
                p.setOpacity(0.3)
            p.drawPixmap(x, y, pm)
            p.setOpacity(1.0)

    if label:
        flags = int(Qt.AlignmentFlag.AlignHCenter) | int(Qt.TextFlag.TextWordWrap)
        if pos == "center":
            f, h = _fit_text(label, size - 2 * pad, 3, fsize * 1.35, min_px=int(9 * s))
            rect = QRect(pad, (size - h) // 2, size - 2 * pad, h + 2)
        elif pos == "top":
            f = label_font
            rect = QRect(pad, pad, size - 2 * pad, label_h + 2)
        else:
            f = label_font
            bottom = size - pad - (round(5 * s) if face.get("progress") is not None else 0)
            rect = QRect(pad, bottom - label_h, size - 2 * pad, label_h + 2)
        p.setFont(f)
        if picture is None and not big and not icon and pos == "bottom":
            # label-only key: centre it rather than leaving the top empty
            f, h = _fit_text(label, size - 2 * pad, 3, fsize * 1.3, min_px=int(9 * s))
            p.setFont(f)
            rect = QRect(pad, (size - h) // 2, size - 2 * pad, h + 2)
        p.drawText(rect, flags, label)

    prog = face.get("progress")
    if prog is not None:
        try:
            prog = max(0.0, min(100.0, float(prog)))
        except (TypeError, ValueError):
            prog = 0.0
        bar = QRectF(pad, size - pad - 3 * s, size - 2 * pad, 3 * s)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 60))
        p.drawRoundedRect(bar, 1.5 * s, 1.5 * s)
        p.setBrush(fg)
        p.drawRoundedRect(QRectF(bar.x(), bar.y(), bar.width() * prog / 100, bar.height()), 1.5 * s, 1.5 * s)

    if face.get("highlight"):
        pen = QPen(QColor("#3daee9"), 5 * s)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QRectF(2.5 * s, 2.5 * s, size - 5 * s, size - 5 * s))

    tag = face.get("tag")
    if tag:
        f = _font(10 * s)
        p.setFont(f)
        w = QFontMetrics(f).horizontalAdvance(tag) + 10 * s
        r = QRectF(size - pad - w, pad, w, 15 * s)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 150))
        p.drawRoundedRect(r, 4 * s, 4 * s)
        p.setPen(QColor(255, 255, 255, 230))
        p.drawText(r, int(Qt.AlignmentFlag.AlignCenter), tag)

    if face.get("pressed"):
        # lighter, with a ring well inside the edge (the key's rim hides the outermost pixels)
        p.fillRect(0, 0, size, size, QColor(255, 255, 255, 70))
        pen = QPen(QColor(255, 255, 255, 235), 4 * s)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(7 * s, 7 * s, size - 14 * s, size - 14 * s), 8 * s, 8 * s)
    p.end()
    return img


def to_jpeg(img: QImage) -> bytes:
    """Baseline JPEG that fits in one image packet."""
    data = b""
    for q in (90, 82, 74, 65, 55, 45, 35):
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(buf, "JPG", q)
        buf.close()
        data = bytes(ba)
        if len(data) <= MAX_SINGLE_JPEG:
            return data
    return data


def face_jpeg(face: dict) -> bytes:
    return to_jpeg(render_face(face, KEY_SIZE))


def face_pixmap(face: dict, size: int) -> QPixmap:
    return QPixmap.fromImage(render_face(face, size))


def solid_jpeg(w: int, h: int, color: str = "#000000") -> bytes:
    """A one-packet JPEG of a single colour, any size."""
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor(color))
    return to_jpeg(img)


def blank_jpeg() -> bytes:
    return face_jpeg({"bg": "#000000"})


def rounded_preview(face: dict, size: int, radius: int = 10) -> QPixmap:
    """Preview pixmap with rounded corners, as the key looks under its cap."""
    src = render_face(face, size)
    out = QPixmap(size, size)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, size, size), radius, radius)
    p.setClipPath(path)
    p.drawImage(0, 0, src)
    p.end()
    return out
