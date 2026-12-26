"""Protocol tests: no hardware needed."""

import struct
import unittest

from tessera import device as D
from tessera.uinput import parse_combo


def maixy_image_packets(index, jpeg):
    """Reference: asciimoo/maixy (MIT), itself a port of the MIT-licensed
    MXConsoleDefaultImageWriter. Used only to cross-check our encoder."""
    first = bytearray(4095)
    n = min(len(jpeg), 4075)
    first[:5] = bytes([0x14, 0xff, 0x02, 0x2b, 0xa1 | (0x40 if n == len(jpeg) else 0)])
    struct.pack_into('>HHHHHH', first, 5, 0x0100, 0x0100,
                     23 + (index % 3) * 158, 6 + (index // 3) * 158, 118, 118)
    struct.pack_into('>H', first, 18, len(jpeg))
    first[20:20 + n] = jpeg[:n]
    yield bytes(first)
    part = 2
    while n < len(jpeg):
        chunk = jpeg[n:n + 4090]
        n += len(chunk)
        packet = bytearray(4095)
        packet[:5] = bytes([0x14, 0xff, 0x02, 0x2b, part | 0x20 | (0x40 if n == len(jpeg) else 0)])
        packet[5:5 + len(chunk)] = chunk
        yield bytes(packet)
        part += 1


# Frames captured from this keypad by tools/probe.py on 2026-12-26
PROBE_FRAMES = [
    ("13 ff 02 00 c3 01 01", {0}), ("13 ff 02 00 c4 01 00", set()),
    ("13 ff 02 00 c5 01 02", {1}), ("13 ff 02 00 cf 01 07", {6}),
    ("13 ff 02 00 c3 01 09", {8}),
]


class ProtocolTests(unittest.TestCase):
    def test_packets_match_reference(self):
        for size in (1, 900, 4075, 4076, 8165, 8166, 12000):
            jpeg = bytes((i * 7) % 256 for i in range(size))
            for idx in range(9):
                ours = D.image_packets(idx, jpeg)
                ref = list(maixy_image_packets(idx, jpeg))
                self.assertEqual(ours, ref, f"size {size} key {idx}")
                self.assertTrue(all(len(p) == 4095 for p in ours))

    def test_rect_packets_place_any_rectangle(self):
        import struct
        (p,) = D.rect_packets(0, 240, 480, 240, b"\xff\xd8" + bytes(100))
        self.assertEqual(struct.unpack_from(">HHHH", p, 9), (0, 240, 480, 240))
        self.assertEqual(D.rect_packets(23, 6, 118, 118, b"x" * 50), D.image_packets(0, b"x" * 50))

    def test_key_origins(self):
        self.assertEqual(D.key_origin(0), (23, 6))
        self.assertEqual(D.key_origin(4), (181, 164))
        self.assertEqual(D.key_origin(8), (339, 322))
        x, y = D.key_origin(8)
        self.assertLessEqual(x + 118, 480)
        self.assertLessEqual(y + 118, 480)

    def test_grid_frames_from_probe(self):
        for hexs, want in PROBE_FRAMES:
            data = bytes.fromhex(hexs.replace(" ", "")) + bytes(25)
            self.assertEqual(D.parse_grid(data), frozenset(want))

    def test_grid_chord(self):
        data = bytes.fromhex("13ff0200c701030500") + bytes(23)
        self.assertEqual(D.parse_grid(data), frozenset({2, 4}))

    def test_non_grid(self):
        self.assertIsNone(D.parse_grid(bytes.fromhex("13ff022bc10001") + bytes(25)))
        self.assertIsNone(D.parse_grid(bytes.fromhex("11ff0b0001a1") + bytes(14)))

    def test_image_ack(self):
        self.assertEqual(D.parse_image_ack(bytes.fromhex("13ff022bc10001") + bytes(25)), (0, 1))
        self.assertEqual(D.parse_image_ack(bytes.fromhex("13ff022bc1fb00") + bytes(25)), (0xfb, 0))
        self.assertIsNone(D.parse_image_ack(bytes.fromhex("13ff0200c10101") + bytes(25)))

    def test_hidpp_request(self):
        msg = D.hidpp_request(0x0b, 3, struct.pack(">HB", 0x01a1, 3))
        self.assertEqual(msg[:8], bytes([0x11, 0xff, 0x0b, 0x3a, 0x01, 0xa1, 0x03, 0x00]))
        self.assertEqual(len(msg), 20)

    def test_page_notification(self):
        r = bytes([0x11, 0xff, 0x0b, 0x00, 0x01, 0xa1, 0, 0, 0, 0, 0, 0]) + bytes(8)
        self.assertEqual(D.parse_page_notification(r, 0x0b), frozenset({0x01a1}))
        empty = bytes([0x11, 0xff, 0x0b, 0x00]) + bytes(16)
        self.assertEqual(D.parse_page_notification(empty, 0x0b), frozenset())
        self.assertIsNone(D.parse_page_notification(r, None))
        reply = bytes([0x11, 0xff, 0x0b, 0x3a]) + bytes(16)
        self.assertIsNone(D.parse_page_notification(reply, 0x0b))

    def test_shortcuts(self):
        self.assertEqual(parse_combo("Ctrl+Shift+P"), [["leftctrl", "leftshift", "p"]])
        self.assertEqual(parse_combo("Ctrl+K, Ctrl+C"), [["leftctrl", "k"], ["leftctrl", "c"]])
        self.assertEqual(parse_combo("Ctrl+;, A"), [["leftctrl", "semicolon"], ["a"]])
        self.assertEqual(parse_combo("Meta+E"), [["leftmeta", "e"]])
        with self.assertRaises(ValueError):
            parse_combo("Ctrl+Nonsense")


if __name__ == "__main__":
    unittest.main()
