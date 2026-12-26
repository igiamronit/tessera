"""Key faces: dark keys stay dark, presses are obvious, long labels stay readable."""

import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt6.QtGui import QColor, QFontMetrics  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from tessera import render as R  # noqa: E402
from tessera.device import MAX_SINGLE_JPEG  # noqa: E402

app = QApplication.instance() or QApplication([])


def lum(img, x, y):
    c = QColor(img.pixel(x, y))
    return (c.red() + c.green() + c.blue()) / 3


class RenderTest(unittest.TestCase):
    def test_black_keys_are_pure_black(self):
        img = R.render_face({"bg": "#000000"})
        self.assertEqual(max(lum(img, x, y) for x in range(0, 118, 9) for y in range(0, 118, 9)), 0)

    def test_pressed_is_clearly_different(self):
        base = {"bg": "#2e3238", "label": "Files"}
        a, b = R.render_face(base), R.render_face({**base, "pressed": True})
        # the whole key gets lighter, not darker (dark-on-dark was hard to see)
        self.assertGreater(lum(b, 59, 30), lum(a, 59, 30) + 20)
        # and a ring sits inside the rim, where it is visible on the panel
        self.assertGreater(lum(b, 7, 59), 200)

    def test_hold_tag_is_drawn(self):
        base = {"bg": "#2e3238", "label": "Lock"}
        a, b = R.render_face(base), R.render_face({**base, "tag": "HOLD"})
        diff = sum(1 for x in range(70, 112) for y in range(4, 24) if a.pixel(x, y) != b.pixel(x, y))
        self.assertGreater(diff, 40)

    def test_long_label_is_shortened_not_shrunk(self):
        text, font, _h = R._fit_label("Run the whole integration test suite again please", 106, 2, 18, min_px=12)
        self.assertGreaterEqual(font.pixelSize(), 12)
        self.assertTrue(text.endswith("…"))
        fm = QFontMetrics(font)
        self.assertTrue(all(fm.horizontalAdvance(w) <= 106 for w in text.split()))
        short, _f, _h = R._fit_label("Files", 106, 2, 18)
        self.assertEqual(short, "Files")

    def test_every_face_fits_one_image(self):
        for face in ({"bg": "#000000"}, {"bg": "#7a1f1a", "label": "YT Music", "icon": "library-music-symbolic",
                                         "tag": "HOLD", "pressed": True, "progress": 0.4}):
            self.assertLessEqual(len(R.face_jpeg(face)), MAX_SINGLE_JPEG)


if __name__ == "__main__":
    unittest.main()
