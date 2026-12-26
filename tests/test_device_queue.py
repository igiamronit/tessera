"""The image writer: what ends up on each key, with a fake keypad that acknowledges slowly
or refuses images."""

import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tessera import device as D  # noqa: E402


class FakeKeypad(D.Keypad):
    """No hidraw: _write records image packets and a thread acknowledges them."""

    def __init__(self, ack_delay=0.0, refuse=None):
        self.on_keys = self.on_page = self.on_lost = lambda *_: None
        self._init_state()
        self.ack_delay = ack_delay
        self.refuse = refuse or (lambda index, jpeg, n: False)
        self.written: list[tuple[int, bytes]] = []   # accepted images in order
        self.attempts: dict = {}
        self._cur = None
        self._writer = threading.Thread(target=self._image_loop, daemon=True)
        self._writer.start()

    def _write_image(self, index, jpeg):
        self._cur = (index, jpeg)
        return super()._write_image(index, jpeg)

    def _write(self, data):
        if data[0] != D.REPORT_VENDOR_OUT:
            return
        index, jpeg = self._cur      # test images fit in one packet: one ack each
        n = self.attempts.get((index, jpeg), 0)
        self.attempts[(index, jpeg)] = n + 1
        refused = self.refuse(index, jpeg, n)

        def ack():
            time.sleep(self.ack_delay)
            if not refused:
                self.written.append((index, jpeg))
            with self._ack_cv:
                self._acks.append((0xFB, 0x00) if refused else D.ACK_ACCEPTED)
                self._ack_cv.notify_all()
        threading.Thread(target=ack, daemon=True).start()

    def stop(self):
        self._stop.set()
        with self._img_lock:
            self._img_lock.notify_all()


def wait_idle(kp, timeout=5.0):
    kp.flush(timeout)


class WriterTest(unittest.TestCase):
    def setUp(self):
        self.kp = None

    def tearDown(self):
        if self.kp:
            self.kp.stop()

    def test_release_while_pressed_image_in_flight(self):
        """Press then release during the write: the key must end on the normal face."""
        kp = self.kp = FakeKeypad(ack_delay=0.15)
        kp.set_image(0, b"normal")
        wait_idle(kp)
        kp.set_image(0, b"pressed")
        time.sleep(0.05)                 # the pressed image is being written now
        kp.set_image(0, b"normal")       # release
        wait_idle(kp)
        self.assertEqual(kp.shown[0], b"normal")
        self.assertEqual(kp.written[-1], (0, b"normal"))

    def test_first_come_first_served(self):
        """A key that keeps changing must not starve the others."""
        kp = self.kp = FakeKeypad(ack_delay=0.03)
        kp.set_image(8, b"key9")
        deadline = time.monotonic() + 0.6
        n = 0
        while time.monotonic() < deadline:
            kp.set_image(0, b"clock%d" % n)
            n += 1
            time.sleep(0.01)
        wait_idle(kp)
        self.assertIn((8, b"key9"), kp.written)
        self.assertEqual(kp.shown[8], b"key9")

    def test_refused_then_accepted(self):
        kp = self.kp = FakeKeypad(refuse=lambda i, j, n: n == 0)
        kp.set_image(3, b"x")
        wait_idle(kp)
        self.assertEqual(kp.shown[3], b"x")

    def test_superseded_refusal_skips_to_newest(self):
        kp = self.kp = FakeKeypad(ack_delay=0.05, refuse=lambda i, j, n: j == b"old")
        kp.set_image(2, b"old")
        time.sleep(0.02)
        kp.set_image(2, b"new")
        wait_idle(kp)
        self.assertEqual(kp.shown[2], b"new")
        self.assertNotIn((2, b"old"), kp.written)

    def test_unchanged_images_are_not_rewritten(self):
        kp = self.kp = FakeKeypad()
        kp.set_image(1, b"a")
        wait_idle(kp)
        for _ in range(5):
            kp.set_image(1, b"a")
        wait_idle(kp)
        self.assertEqual(kp.written.count((1, b"a")), 1)
        kp.set_image(1, b"a", force=True)
        wait_idle(kp)
        self.assertEqual(kp.written.count((1, b"a")), 2)

    def test_writer_survives_bad_image(self):
        kp = self.kp = FakeKeypad()
        kp.set_image(0, b"")             # image_packets raises ValueError
        kp.set_image(1, b"ok")
        wait_idle(kp)
        self.assertEqual(kp.shown[1], b"ok")
        self.assertTrue(kp._writer.is_alive())


if __name__ == "__main__":
    unittest.main()
