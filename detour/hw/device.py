"""Low-level driver for the Logitech MX Keypad (USB 046d:c354) over Linux hidraw.

Adapted from Tessera's tessera/device.py (MIT, Copyright (c) 2026 Ronit Ranjan),
which in turn cross-checked hawkish/mx-keypad PROTOCOL.md and asciimoo/maixy
(both MIT). Copied here, not imported, so DETOUR runs on its own.
See NOTICE.md.

Protocol facts (cross-checked against hawkish/mx-keypad PROTOCOL.md and
asciimoo/maixy, both MIT, and against our own probe on 2026-12-26):

* One HID node carries HID++ 2.0 (report 0x11, 20 bytes) and a vendor channel.
* Grid keys arrive on report 0x13:  13 ff 02 00 [seq] 01 [held ids..., 00]
  ids are 1-9, row-major from the top-left; an empty list means all released.
* Key images go out on report 0x14 (4095-byte reports), as baseline JPEG tiles
  of 118x118 placed on a 480x480 panel at (23 + col*158, 6 + row*158).
  The device answers 13 ff 02 2b [part] [status:2]; status 00 01 = accepted.
* Page buttons are HID++ ReprogControlsV4 (0x1b04) controls 0x01a1 / 0x01a2.
  Diverted, they notify as 11 ff [idx] 00 [cid:2]x4 (held set).
* Brightness is HID++ 0x8040; never write 0 (it resets the device).
"""

from __future__ import annotations

import glob
import logging
import os
import select
import struct
import threading
import time
from typing import Callable, Optional

log = logging.getLogger(__name__)

VID, PID = 0x046D, 0xC354
DEV_INDEX = 0xFF
SWID = 0x0A

REPORT_HIDPP_LONG = 0x11
REPORT_VENDOR_IN = 0x13
REPORT_VENDOR_OUT = 0x14
VENDOR_CHANNEL = b"\xff\x02"
FN_GRID = 0x00
FN_IMAGE = 0x2B

PACKET_LEN = 4095
FIRST_HEADER_LEN = 20
NEXT_HEADER_LEN = 5
MAX_SINGLE_JPEG = PACKET_LEN - FIRST_HEADER_LEN  # 4075

KEY_SIZE = 118
KEY_COUNT = 9
PANEL = 480

FEATURE_ROOT = 0x0000
FEATURE_REPROG = 0x1B04
FEATURE_BRIGHTNESS = 0x8040

CID_PAGE_LEFT = 0x01A1
CID_PAGE_RIGHT = 0x01A2
PAGE_BUTTONS = (CID_PAGE_LEFT, CID_PAGE_RIGHT)

ACK_ACCEPTED = (0x00, 0x01)
ACK_TIMEOUT = 2.0
REFUSAL_RETRIES = 4
# The panel acknowledges an image in ~2 ms but then needs ~30 ms to draw it, and refuses (fb 00)
# anything that arrives meanwhile. Measured on firmware U1 66.00: about 30 images/s at best,
# whatever their size. Sending after a pause of PANEL_GAP gets the same rate with no refusals,
# so frames arrive evenly instead of in bursts with 60 ms stalls. The gap adapts a little.
PANEL_GAP = 0.032
PANEL_GAP_MIN = 0.026
PANEL_GAP_MAX = 0.050
LATE_ACK_GRACE = 0.3
QUIET_AFTER_REQUEST = 0.05   # the panel refuses images that arrive right after a HID++ command


class DeviceError(Exception):
    pass


class PermissionDenied(DeviceError):
    pass


class Superseded(DeviceError):
    """A newer image for the same key is waiting; this one doesn't matter any more."""


# --------------------------------------------------------------------------
# Pure protocol helpers (unit-tested without hardware)
# --------------------------------------------------------------------------

def key_origin(index: int) -> tuple[int, int]:
    """Top-left panel pixel of key `index` (0-based, row-major)."""
    if not 0 <= index < KEY_COUNT:
        raise ValueError(f"key index {index} out of range")
    col, row = index % 3, index // 3
    return 23 + col * 158, 6 + row * 158


def image_packets(index: int, jpeg: bytes) -> list[bytes]:
    """Split a JPEG tile into the vendor-channel packets for key `index`."""
    x, y = key_origin(index)
    return rect_packets(x, y, KEY_SIZE, KEY_SIZE, jpeg)


def rect_packets(x: int, y: int, w: int, h: int, jpeg: bytes) -> list[bytes]:
    """Split a JPEG into the vendor-channel packets that draw it at panel (x, y), size w x h."""
    if not jpeg or len(jpeg) > 0xFFFF:
        raise ValueError("JPEG must be 1..65535 bytes")
    first_len = min(len(jpeg), MAX_SINGLE_JPEG)
    rest = jpeg[first_len:]
    chunks = [rest[i:i + PACKET_LEN - NEXT_HEADER_LEN]
              for i in range(0, len(rest), PACKET_LEN - NEXT_HEADER_LEN)]
    count = 1 + len(chunks)

    def part(i: int) -> int:
        b = i | 0x20
        if i == 1:
            b |= 0x80
        if i == count:
            b |= 0x40
        return b

    first = bytearray(PACKET_LEN)
    first[0:4] = bytes([REPORT_VENDOR_OUT, 0xFF, 0x02, FN_IMAGE])
    first[4] = part(1)
    struct.pack_into(">HHHHHH", first, 5, 0x0100, 0x0100, x, y, w, h)
    first[17] = 0x00
    struct.pack_into(">H", first, 18, len(jpeg))
    first[20:20 + first_len] = jpeg[:first_len]
    packets = [bytes(first)]
    for n, chunk in enumerate(chunks, start=2):
        p = bytearray(PACKET_LEN)
        p[0:4] = bytes([REPORT_VENDOR_OUT, 0xFF, 0x02, FN_IMAGE])
        p[4] = part(n)
        p[5:5 + len(chunk)] = chunk
        packets.append(bytes(p))
    return packets


def parse_grid(report: bytes) -> Optional[frozenset[int]]:
    """Held keys (0-based) from a grid frame, or None if not a grid frame."""
    if len(report) < 6 or report[0] != REPORT_VENDOR_IN or report[1:3] != VENDOR_CHANNEL:
        return None
    if report[3] != FN_GRID or report[5] != 0x01:
        return None
    held = set()
    for b in report[6:]:
        if b == 0:
            break
        if 1 <= b <= KEY_COUNT:
            held.add(b - 1)
    return frozenset(held)


def parse_image_ack(report: bytes) -> Optional[tuple[int, int]]:
    """(status_hi, status_lo) of an image acknowledgement, or None."""
    if len(report) < 7 or report[0] != REPORT_VENDOR_IN or report[1:3] != VENDOR_CHANNEL:
        return None
    if report[3] != FN_IMAGE:
        return None
    return report[5], report[6]


def hidpp_request(feature_index: int, function: int, params: bytes = b"") -> bytes:
    msg = bytes([REPORT_HIDPP_LONG, DEV_INDEX, feature_index, ((function & 0x0F) << 4) | SWID]) + params
    if len(msg) > 20:
        raise ValueError("HID++ params too long")
    return msg.ljust(20, b"\0")


def parse_page_notification(report: bytes, reprog_index: Optional[int]) -> Optional[frozenset[int]]:
    """Held page-button CIDs from a diverted-controls notification, or None."""
    if reprog_index is None or len(report) < 12:
        return None
    if report[0] != REPORT_HIDPP_LONG or report[2] != reprog_index or report[3] != 0x00:
        return None
    cids = set()
    for i in range(4):
        cid = (report[4 + 2 * i] << 8) | report[5 + 2 * i]
        if cid:
            cids.add(cid)
    return frozenset(cids)


def find_hidraw() -> Optional[str]:
    """Path of the keypad's hidraw node, or None if not plugged in."""
    want = f"{VID:08X}:{PID:08X}"
    for d in sorted(glob.glob("/sys/class/hidraw/hidraw*")):
        try:
            with open(os.path.join(d, "device", "uevent")) as f:
                if want in f.read().upper():
                    return "/dev/" + os.path.basename(d)
        except OSError:
            continue
    return None


def device_accessible(path: str) -> bool:
    return os.access(path, os.R_OK | os.W_OK)


# --------------------------------------------------------------------------
# The live device
# --------------------------------------------------------------------------

class Keypad:
    """An open keypad. Callbacks run on the reader thread; keep them short."""

    def __init__(self, path: str,
                 on_keys: Callable[[frozenset], None],
                 on_page: Callable[[frozenset], None],
                 on_lost: Callable[[str], None]):
        self.path = path
        self.on_keys, self.on_page, self.on_lost = on_keys, on_page, on_lost
        try:
            self.fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
        except PermissionError as e:
            raise PermissionDenied(str(e)) from e
        except OSError as e:
            raise DeviceError(str(e)) from e
        self._init_state()
        self._reader = threading.Thread(target=self._read_loop, name="keypad-reader", daemon=True)
        self._reader.start()
        self._writer = threading.Thread(target=self._image_loop, name="keypad-writer", daemon=True)
        self._writer.start()
        self.firmware = ""

    def _init_state(self) -> None:
        self._wlock = threading.Lock()
        self._reply_cv = threading.Condition()
        self._replies: list[bytes] = []
        self._ack_cv = threading.Condition()
        self._acks: list[tuple[int, int]] = []
        self._stop = threading.Event()
        self._closed = False
        self._lost_reported = False
        self._feature_cache: dict[int, Optional[int]] = {}
        self.reprog_index: Optional[int] = None
        self.page_diverted = False
        self._tx = threading.RLock()           # one transaction (image+ack or request+reply) at a time
        self._quiet_until = 0.0
        self._panel_ready = 0.0                # when the panel can take the next image
        self.panel_gap = PANEL_GAP
        self._accepted_run = 0
        self._brightness_range: Optional[tuple[int, int]] = None
        self._img_lock = threading.Condition()
        self._img_queue: dict[int, tuple[bytes, bool]] = {}   # insertion-ordered: first come, first served
        self._inflight: Optional[tuple[int, bytes]] = None
        self.shown: list[Optional[bytes]] = [None] * KEY_COUNT

    # ---- io -------------------------------------------------------------
    def _write(self, data: bytes) -> None:
        with self._wlock:
            deadline = time.monotonic() + 2.0
            while True:
                try:
                    n = os.write(self.fd, data)
                    if n != len(data):
                        raise DeviceError(f"short write {n}/{len(data)}")
                    return
                except BlockingIOError:
                    if time.monotonic() > deadline:
                        raise DeviceError("write timed out")
                    select.select([], [self.fd], [], 0.05)
                except OSError as e:
                    self._lost(str(e))
                    raise DeviceError(str(e)) from e

    def _read_loop(self) -> None:
        while not self._stop.is_set():
            try:
                r, _, _ = select.select([self.fd], [], [], 0.25)
                if not r:
                    continue
                data = os.read(self.fd, 4096)
            except (OSError, ValueError) as e:
                if self._stop.is_set():
                    return
                if isinstance(e, BlockingIOError):
                    continue
                self._lost(str(e))
                return
            if not data:
                continue
            try:
                self._dispatch(data)
            except Exception:  # never let a callback kill the reader
                log.exception("error handling report %s", data[:12].hex())

    def _dispatch(self, data: bytes) -> None:
        held = parse_grid(data)
        if held is not None:
            self.on_keys(held)
            return
        ack = parse_image_ack(data)
        if ack is not None:
            with self._ack_cv:
                self._acks.append(ack)
                self._ack_cv.notify_all()
            return
        if data[0] == REPORT_HIDPP_LONG:
            cids = parse_page_notification(data, self.reprog_index if self.page_diverted else None)
            if cids is not None:
                self.on_page(cids)
                return
            if len(data) >= 4 and (data[3] & 0x0F) == SWID or (len(data) >= 5 and data[2] == 0xFF):
                with self._reply_cv:
                    self._replies.append(bytes(data))
                    self._reply_cv.notify_all()
            return
        log.debug("unhandled report %s", data[:16].hex(" "))

    def _lost(self, why: str) -> None:
        if not self._lost_reported and not self._closed:
            self._lost_reported = True
            self._stop.set()
            log.info("keypad lost: %s", why)
            try:
                self.on_lost(why)
            except Exception:
                log.exception("on_lost failed")

    # ---- HID++ ----------------------------------------------------------
    def request(self, feature_index: int, function: int, params: bytes = b"", timeout: float = 1.0) -> bytes:
        msg = hidpp_request(feature_index, function, params)
        fn_byte = msg[3]
        with self._tx:
            try:
                with self._reply_cv:
                    self._replies.clear()
                self._write(msg)
                deadline = time.monotonic() + timeout
                with self._reply_cv:
                    while True:
                        for r in self._replies:
                            if r[2] == 0xFF and len(r) >= 6 and r[3] == feature_index and r[4] == fn_byte:
                                self._replies.remove(r)
                                raise DeviceError(f"HID++ error 0x{r[5]:02x} "
                                                  f"(feature idx {feature_index}, fn {function})")
                            if r[2] == feature_index and r[3] == fn_byte:
                                self._replies.remove(r)
                                return r[4:]
                        left = deadline - time.monotonic()
                        if left <= 0:
                            raise DeviceError("HID++ request timed out")
                        self._reply_cv.wait(left)
            finally:
                self._quiet_until = time.monotonic() + QUIET_AFTER_REQUEST

    def feature_index(self, feature_id: int) -> Optional[int]:
        if feature_id not in self._feature_cache:
            r = self.request(0x00, 0, bytes([feature_id >> 8, feature_id & 0xFF]))
            self._feature_cache[feature_id] = r[0] or None
        return self._feature_cache[feature_id]

    def set_brightness(self, percent: int) -> None:
        idx = self.feature_index(FEATURE_BRIGHTNESS)
        if idx is None:
            return
        if self._brightness_range is None:
            info = self.request(idx, 0)
            self._brightness_range = ((info[4] << 8) | info[5], (info[0] << 8) | info[1])
        mn, mx = self._brightness_range
        percent = max(1, min(100, int(percent)))
        level = mn + -(-(max(mx - mn, 0) * percent) // 100)
        level = max(max(mn, 1), min(level, max(mx, 1)))
        self.request(idx, 2, struct.pack(">H", level))
        log.info("brightness %d%% (level %d of %d-%d)", percent, level, mn, mx)

    def divert_page_buttons(self, divert: bool) -> None:
        idx = self.feature_index(FEATURE_REPROG)
        if idx is None:
            return
        self.reprog_index = idx
        flags = 0b11 if divert else 0b10
        for cid in PAGE_BUTTONS:
            self.request(idx, 3, struct.pack(">HB", cid, flags))
        self.page_diverted = divert

    def read_firmware(self) -> str:
        try:
            idx = self.feature_index(0x0003)
            if idx is None:
                return ""
            n = self.request(idx, 0)[0]
            for e in range(n):
                f = self.request(idx, 1, bytes([e]))
                if f[0] == 0:
                    pfx = f[1:4].decode(errors="replace").strip("\0")
                    self.firmware = f"{pfx} {f[4]:02x}.{f[5]:02x} build {f[6]:02x}{f[7]:02x}"
                    return self.firmware
        except DeviceError:
            pass
        return ""

    # ---- images ---------------------------------------------------------
    def pending_images(self) -> int:
        """Snapshot for animation pacing only. Never wait for a transaction."""
        with self._img_lock:
            return len(self._img_queue) + int(self._inflight is not None)

    def queued_images(self) -> int:
        """Images waiting behind the one being written (frame pacing: draw the next frame meanwhile)."""
        with self._img_lock:
            return len(self._img_queue)

    def set_image(self, index: int, jpeg: bytes, force: bool = False) -> None:
        """Queue a key image; the newest image per key wins.

        Only the writer decides whether an image is already on the key: it
        compares at write time, so an image that is still being written can't
        make a newer request look redundant."""
        with self._img_lock:
            queued = self._img_queue.get(index)
            busy = self._inflight is not None and self._inflight[0] == index
            if not force and queued is None and not busy and self.shown[index] == jpeg:
                return
            self._img_queue[index] = (jpeg, force or (queued is not None and queued[1]))
            self._img_lock.notify()

    def _image_loop(self) -> None:
        while not self._stop.is_set():
            with self._img_lock:
                while not self._img_queue and not self._stop.is_set():
                    self._img_lock.wait(0.5)
                if self._stop.is_set():
                    return
                index = next(iter(self._img_queue))
                jpeg, force = self._img_queue.pop(index)
                if not force and self.shown[index] == jpeg:
                    continue
                self._inflight = (index, jpeg)
            ok = False
            try:
                self._write_image(index, jpeg)
                ok = True
            except Superseded:
                pass
            except DeviceError as e:
                if self._stop.is_set():
                    return
                log.warning("key %d image failed: %s", index + 1, e)
            except Exception:  # noqa: BLE001  (the writer must never die)
                log.exception("key %d image failed", index + 1)
            with self._img_lock:
                self.shown[index] = jpeg if ok else None
                self._inflight = None
                self._img_lock.notify_all()

    def _newer_queued(self, index: int) -> bool:
        with self._img_lock:
            return index in self._img_queue

    def write_rect(self, x: int, y: int, w: int, h: int, jpeg: bytes) -> None:
        """Draw a one-packet JPEG anywhere on the panel, synchronously (e.g. to clear it)."""
        packets = rect_packets(x, y, w, h, jpeg)
        if len(packets) != 1:
            raise ValueError("write_rect takes JPEGs that fit in one packet")
        self._send(packets, None, f"rect {w}x{h} at ({x}, {y})")

    def _write_image(self, index: int, jpeg: bytes) -> None:
        self._send(image_packets(index, jpeg), index, f"key {index + 1}")

    def _send(self, packets: list[bytes], index: Optional[int], what: str) -> None:
        for attempt in range(REFUSAL_RETRIES + 1):
            with self._tx:
                wait = max(self._quiet_until, self._panel_ready) - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
                with self._ack_cv:
                    self._acks.clear()
                for p in packets:
                    self._write(p)
                deadline = time.monotonic() + ACK_TIMEOUT
                status = None
                with self._ack_cv:
                    while not self._acks:
                        left = deadline - time.monotonic()
                        if left <= 0 or self._stop.is_set():
                            break
                        self._ack_cv.wait(left)
                    if self._acks:
                        status = self._acks.pop(0)
                if status is None:
                    # a late acknowledgement must not be credited to the next image
                    time.sleep(LATE_ACK_GRACE)
                    with self._ack_cv:
                        self._acks.clear()
                    raise DeviceError("no image acknowledgement")
            now = time.monotonic()
            if status == ACK_ACCEPTED:
                self._panel_ready = now + self.panel_gap
                self._accepted_run += 1
                if self._accepted_run >= 40 and self.panel_gap > PANEL_GAP_MIN:
                    self.panel_gap = max(PANEL_GAP_MIN, self.panel_gap - 0.001)
                    self._accepted_run = 0
                log.debug("%s shown (attempt %d)", what, attempt + 1)
                return
            self._accepted_run = 0
            self.panel_gap = min(PANEL_GAP_MAX, self.panel_gap + 0.003)
            self._panel_ready = now + self.panel_gap
            # the panel often turns down the first try while it is still busy; only repeated refusals are news
            (log.debug if attempt == 0 else log.info)("%s refused (%02x %02x), attempt %d", what, *status, attempt + 1)
            if index is not None and self._newer_queued(index):
                raise Superseded("superseded")
        raise DeviceError("keypad refused the image")

    def flush(self, timeout: float = 3.0) -> None:
        """Wait until every queued image, and the one being written, is done."""
        deadline = time.monotonic() + timeout
        with self._img_lock:
            while (self._img_queue or self._inflight) and time.monotonic() < deadline:
                self._img_lock.wait(0.05)

    # ---- teardown ---------------------------------------------------------
    def close(self, blank_jpeg: Optional[bytes] = None) -> None:
        if self._closed:
            return
        if not self._lost_reported:
            try:
                if blank_jpeg:
                    for i in range(KEY_COUNT):
                        self.set_image(i, blank_jpeg)
                    self.flush(3.0)
                if self.page_diverted:
                    self.divert_page_buttons(False)
            except DeviceError:
                pass
        self._closed = True
        self._stop.set()
        with self._img_lock:
            self._img_lock.notify_all()
        with self._ack_cv:
            self._ack_cv.notify_all()
        self._reader.join(1.0)
        self._writer.join(1.0)
        try:
            os.close(self.fd)
        except OSError:
            pass
