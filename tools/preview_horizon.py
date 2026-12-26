"""Render synthetic attempts through the keypad JPEG encoder. Only export needs ffmpeg."""

import argparse
import os
import statistics
import subprocess
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QApplication

from tessera import device as D, horizon as H, lockscreen as LS, render, study
from tessera.gui.horizon_preview import keypad, sample_layout


def frames(panel, studying=False):
    layout = sample_layout()
    previous = [None]*D.KEY_COUNT
    decoded = [None]*D.KEY_COUNT
    durations, sizes = [], []
    attempts = (
        ("wrong", [(18, 0), (30, 5), (40, 7), (48, 4), (55, 2)], 98),
        ("ok", [(3, 6), (15, 1), (25, 4), (35, 0), (41, 8), (47, 3), (55, 2)], 113),
    )
    if studying:
        attempts = [("ok", [(54, 0), (68, 5), (82, 6), (97, 4), (112, 2), (125, 7)], 212)]
    for outcome, events, length in attempts:
        scene = study.Study(panel) if studying else H.EventHorizon(panel)
        if studying:
            scene.press(4, 0, "idle", 0)
        for n in range(length):
            now = n/30
            if events and events[0][0] == n:
                _, index = events.pop(0)
                scene.press(index, scene.count+1, "progress" if events else outcome, now)
            if studying and n == 130:
                scene.press(4, 0, "bye", now)
            start = time.perf_counter()
            tiles = LS.tiles(scene.render(now, layout))
            changes = {i: render.to_jpeg(tile) for i, tile in enumerate(tiles) if tile != previous[i]}
            if changes:
                durations.append(1000*(time.perf_counter()-start))
            previous = tiles
            for i, data in changes.items():
                sizes.append(len(data))
                decoded[i] = QImage.fromData(data)
                if decoded[i].isNull():
                    raise ValueError("Invalid tile JPEG")
            yield keypad(H.panel_from_tiles(decoded))
    print(f"{len(durations)} changed frames, {len(sizes)} tiles, max {max(sizes)} bytes, "
          f"{sum(n > D.MAX_SINGLE_JPEG for n in sizes)} over one report")
    print(f"Render and encode median {statistics.median(durations):.1f} ms, "
          f"95th percentile {statistics.quantiles(durations, n=20)[-1]:.1f} ms")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wallpaper", help="Wallpaper path or study for Midnight Study")
    parser.add_argument("output", help="New .mp4 file")
    args = parser.parse_args()
    app = QApplication([])
    studying = args.wallpaper == "study"
    panel = study.wallpaper() if studying else LS.load_wallpaper(args.wallpaper)
    command = ["ffmpeg", "-loglevel", "error", "-n", "-f", "rawvideo", "-pix_fmt", "rgb24",
               "-s", f"{D.PANEL}x{D.PANEL}", "-r", "30", "-i", "-", "-an", "-c:v", "libx264",
               "-crf", "14", "-pix_fmt", "yuv420p", "-movflags", "+faststart", args.output]
    with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
        for img in frames(panel, studying):
            rgb = img.convertToFormat(QImage.Format.Format_RGB888)
            encoder.stdin.write(rgb.constBits().asstring(rgb.sizeInBytes()))
    return encoder.returncode


if __name__ == "__main__":
    sys.exit(main())
