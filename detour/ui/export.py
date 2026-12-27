"""Export: screenshot, animated episode (GIF / MP4), CSV data, the definition, and a summary."""

from __future__ import annotations

import io
import shutil
import subprocess
from pathlib import Path

from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QImage, QPainter
from PyQt6.QtWidgets import QCheckBox, QDialog, QFileDialog, QHBoxLayout, QVBoxLayout

from ..core import store
from . import art
from . import theme as T
from .scene import MODE_LABELS, WorldGeom, paint_scene
from .widgets import Button, label

ITEMS = [
    ("png", "Screenshot of the stage (PNG, 2×)", True),
    ("gif", "DOT's latest episode, animated (GIF)", True),
    ("mp4", "The same as video (MP4, needs ffmpeg)", False),
    ("metrics", "Learning curve per episode (CSV)", True),
    ("qtable", "Q-table (CSV)", False),
    ("transitions", "Every recorded transition and update (CSV)", False),
    ("definition", "Experiment definition: world, algorithm, seed (JSON)", True),
    ("summary", "Plain-language summary (Markdown)", True),
]


def render_episode_frames(ctl, size: int = 480, mode: str = "") -> list[QImage]:
    """Frames of DOT walking its latest finished episode, over its current values."""
    f = ctl.frame()
    w = f.world
    sess = ctl.session
    path = sess.stats.last_path or ([sess.shown_pos] if sess.shown_pos is not None else [w.start])
    mode = mode or (ctl.mode if ctl.mode in ("world", "values", "policy", "q", "paths") else "world")
    gap = 4.0
    cell = (size - 32 - gap * (max(w.rows, w.cols) - 1)) / max(w.rows, w.cols)
    gw, gh = cell * w.cols + gap * (w.cols - 1), cell * w.rows + gap * (w.rows - 1)
    h = int(gh + 32 + 30)
    geom = WorldGeom(w, (size - gw) / 2, 16, cell, gap)
    frames = []
    sub = 3
    for i in range(len(path)):
        for k in range(sub if i < len(path) - 1 else 6):
            a = path[i]
            b = path[min(i + 1, len(path) - 1)]
            t = k / sub if i < len(path) - 1 else 0.0
            ra, ca = w.rc(a)
            rb, cb = w.rc(b)
            img = QImage(size, h, QImage.Format.Format_RGB32)
            img.fill(QColor(T.BG0))
            p = QPainter(img)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            f.traj = path[:i + 1]
            pose = art.Pose(antenna="greedy", mood="happy" if (i == len(path) - 1 and w.kind(b) == "goal")
                            else "neutral")
            paint_scene(p, geom, f, mode, i * 0.1, (ra + (rb - ra) * t, ca + (cb - ca) * t, pose))
            art.text(p, QRectF(16, h - 28, size - 32, 20),
                     f"DETOUR · {sess.name} · {MODE_LABELS.get(mode, mode)} · step {i}/{len(path) - 1}", 11,
                     T.TEXT3, 500, mono=False, align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                     shadow=False)
            p.end()
            frames.append(img)
    return frames


def _png_bytes(img: QImage) -> bytes:
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    buf.close()
    return bytes(ba)


def write_gif(frames: list[QImage], path: Path, fps: int = 12) -> bool:
    try:
        from PIL import Image
    except ImportError:
        Image = None
    if Image is not None:
        ims = [Image.open(io.BytesIO(_png_bytes(f))).convert("P", palette=Image.Palette.ADAPTIVE, colors=128)
               for f in frames]
        ims[0].save(path, save_all=True, append_images=ims[1:], duration=int(1000 / fps), loop=0, optimize=True)
        return True
    return _ffmpeg(frames, path, fps, ["-vf", "split[a][b];[a]palettegen[p];[b][p]paletteuse"])


def _ffmpeg(frames, path: Path, fps: int, extra: list) -> bool:
    exe = shutil.which("ffmpeg")
    if not exe:
        return False
    cmd = [exe, "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(fps), "-i", "-", *extra, str(path)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for f in frames:
        proc.stdin.write(_png_bytes(f))
    proc.stdin.close()
    return proc.wait(timeout=120) == 0


def write_mp4(frames, path: Path, fps: int = 24) -> bool:
    return _ffmpeg(frames, path, fps, ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-vf",
                                       "pad=ceil(iw/2)*2:ceil(ih/2)*2"])


class ExportDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Export")
        self.setMinimumWidth(460)
        self.setStyleSheet(f"QDialog {{ background: {T.BG1}; }} QCheckBox {{ color: {T.TEXT}; font-size: 13px; "
                           f"spacing: 10px; padding: 3px 0; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(8)
        lay.addWidget(label("Export", 20, T.TEXT, 600))
        lay.addWidget(label(f"From “{win.ctl.session.name}”. Files go into one folder, named after the experiment.",
                            12.5, T.TEXT2, wrap=True))
        lay.addSpacing(6)
        self.boxes = {}
        has_ffmpeg = shutil.which("ffmpeg") is not None
        for key, text, on in ITEMS:
            cb = QCheckBox(text)
            cb.setChecked(on)
            if key == "mp4" and not has_ffmpeg:
                cb.setEnabled(False)
                cb.setText(text + " — ffmpeg not found")
            self.boxes[key] = cb
            lay.addWidget(cb)
        lay.addSpacing(10)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = Button("Cancel", None, "ghost", height=32)
        cancel.clicked.connect(self.reject)
        go = Button("Choose folder and export", "camera", "primary", height=32)
        go.clicked.connect(self._export)
        row.addWidget(cancel)
        row.addWidget(go)
        lay.addLayout(row)

    def _export(self):
        folder = QFileDialog.getExistingDirectory(self, "Export to folder", str(store.data_dir() / "exports"))
        if not folder:
            return
        written = export_all(self.win, Path(folder), {k for k, cb in self.boxes.items() if cb.isChecked()})
        self.accept()
        self.win.toast.show_message("ok", f"Exported {len(written)} files to {folder}.")


def export_all(win, folder: Path, which: set) -> list[Path]:
    ctl = win.ctl
    sess = ctl.session
    folder.mkdir(parents=True, exist_ok=True)
    base = "".join(ch if ch.isalnum() or ch in "-_ " else "-" for ch in sess.name).strip().replace(" ", "_") or "detour"
    out = []

    def put(suffix, data):
        p = folder / f"{base}{suffix}"
        if isinstance(data, bytes):
            p.write_bytes(data)
        else:
            p.write_text(data)
        out.append(p)

    if "png" in which:
        stage = win.playground.stage
        img = QImage(stage.width() * 2, stage.height() * 2, QImage.Format.Format_ARGB32)
        img.setDevicePixelRatio(2)
        stage.render(img)
        p = folder / f"{base}.png"
        img.save(str(p))
        out.append(p)
    frames = None
    if "gif" in which or "mp4" in which:
        frames = render_episode_frames(ctl)
    if "gif" in which and frames and write_gif(frames, folder / f"{base}.gif"):
        out.append(folder / f"{base}.gif")
    if "mp4" in which and frames and write_mp4(frames, folder / f"{base}.mp4"):
        out.append(folder / f"{base}.mp4")
    if "metrics" in which:
        put("_episodes.csv", store.metrics_csv(sess))
    if "qtable" in which:
        put("_qtable.csv", store.qtable_csv(sess))
    if "transitions" in which:
        put("_transitions.csv", store.transitions_csv(sess))
    if "definition" in which:
        put(".json", store.experiment_json(sess))
    if "summary" in which:
        put("_summary.md", store.summary_markdown(sess))
    return out
