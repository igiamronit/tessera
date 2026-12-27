# The MX Keypad in DETOUR

DETOUR drives a Logitech MX Keypad (USB `046d:c354`) directly over Linux hidraw. The physical
keypad is optional: an on-screen twin with the same geometry runs everything in simulator mode.

## The device (`detour/hw/device.py`)

The driver is adapted from Tessera's. It is copied rather than imported, so DETOUR runs without
Tessera installed (see `NOTICE.md`).

- **One hidraw node** carries HID++ 2.0 (report 0x11, 20 bytes) and a vendor channel.
- **Keys** arrive on report 0x13: `13 ff 02 00 [seq] 01 [held ids…, 00]`. IDs 1–9 run row-major
  from the top left, and an empty list means all keys are released. The driver reports the full held
  set; `hw/gestures.py` turns changes into tap, double-press and hold.
- **Key images** go out on report 0x14 (4095-byte reports) as baseline JPEG tiles of 118×118.
  They are placed on a 480×480 panel at `(23 + col·158, 6 + row·158)`. Each tile must fit one
  packet, at most 4075 bytes of JPEG. The device answers `13 ff 02 2b [part] [status:2]`, where
  status `00 01` means accepted.
- **Page buttons** are HID++ ReprogControlsV4 (feature 0x1b04) controls 0x01a1 and 0x01a2. DETOUR
  diverts them while it owns the keypad, so they don't act as system keys. They notify as
  `11 ff [idx] 00 [cid:2]×4`.
- **Brightness** is HID++ feature 0x8040. Writing 0 resets the device, so DETOUR never writes it
  and clamps to 10–100. A borrowed keypad keeps Tessera's brightness, and DETOUR does not change it.
- A reader thread delivers key and page events, and a writer thread sends images. The image queue
  keeps only the newest image per key, so a busy scene never builds a backlog.
- **Throughput.** Measured on firmware U1 66.00: the panel acknowledges an image in about 2 ms,
  then needs about 30 ms to draw it. An image that arrives during that time is refused with status
  `fb 00`. JPEG size makes little difference, and rectangles wider than two keys are refused. So
  the panel takes about 30 key images a second at most. The writer waits `panel_gap` after each
  accepted image before sending the next (32 ms to start). A refusal widens the gap by 3 ms, up to
  50 ms. A run of 40 accepted images narrows it by 1 ms, down to 26 ms. With this pacing, refusals
  dropped from about one image in four to none, at the same throughput, and with no 60–120 ms
  retry stalls.

## Drawing the keys (`detour/hw/lcd.py`)

The whole 480×480 panel is painted with the same scene code as the desktop twin. `KeypadGeom` uses
the real key size and pitch, so a trail drawn from one key to the next lines up across the plastic
gap. Each 118×118 key window is then cropped out and compared with what was last sent to that
key. Only keys whose pixels changed are JPEG-encoded and sent. The encoder steps down a quality
ladder until the tile fits in one packet. On the keypad, decorative animation (the goal's shimmer,
lava, pulsing rings) ticks at 4 Hz, not every frame, so the bandwidth goes to DOT.

On top of the scene, the LCD renderer draws two kinds of hardware-only feedback:

- **Mode cards**, for example "EDIT" or "VALUES". They span the middle row, one word per key, with
  the font shrunk to fit.
- **Acknowledgement rings** on a key that was just pressed. This matters because a tap is only
  decided after the double-press window.

`DeviceBridge` (`detour/ui/device_bridge.py`) lets the keypad set the frame rate. While something
moves, it draws the next frame as soon as the writer has picked up the previous one, up to
`keypad_fps` (Settings, default 20). Each frame sends the keys DOT covers (two while it crosses a
gap), the keys it just left, keys with an acknowledgement ring, and at most one other changed key:
the one that has waited longest. Mode cards and idle scenes send every changed key. When nothing
moves, it checks 10 times a second and refreshes every 4 s. When nothing changes, nothing is sent.

At 8 moves a second, a move would get about one frame on the keys. So while the keypad is
connected, animated play is capped at the **keypad pace** (Settings: Calm 1.5, Smooth 2.5 (the
default), Brisk 4 moves a second, or No limit). The speed label turns amber and shows the pace in
effect. Fast training (30/s and up) is never capped. Measured at Smooth: about 13 frames a second
on the keys, about 5 frames per move, 28–29 images a second, no refusals.

## Sharing the keypad with Tessera (`detour/hw/link.py`)

Tessera, the desktop app for the keypad, keeps the device open all the time. Opening the node
a second time works, but then both programs would draw on the keys and read the presses. DETOUR
therefore follows this order when you click **Connect**:

1. **Is a keypad plugged in?** If not, DETOUR explains and stays in the simulator. Tessera is not
   contacted.
2. **Can this user open it?** If not, DETOUR points to Tessera's `setup/grant-access.sh`. DETOUR
   uses the same udev access and does not install a rule of its own.
3. **Is Tessera running?** DETOUR checks the session bus for `org.tessera.Tessera` at `/Tessera`.
   - If Tessera offers `Lend`, DETOUR calls `Lend("DETOUR")`:
     - `ok`: Tessera stops drawing and closes the device. DETOUR opens it.
     - `locked`: the screen is locked. Tessera's keys unlock the computer, so DETOUR waits.
     - `busy`: the keypad is already lent to another app, and DETOUR names it.
   - If Tessera is an older version without `Lend`, DETOUR does not touch the device. It explains
     how to quit Tessera from its tray icon. It never stops Tessera itself.
4. **Does any other process have the node open?** DETOUR scans `/proc/*/fd`, names the process and
   waits.
5. DETOUR opens the device and diverts the page buttons.

**Giving it back.** Disconnect, quit, losing the device or a screen lock all close the device and
then call `Reclaim()` on Tessera. If DETOUR crashes, Tessera notices its bus name disappear and takes
the keypad back by itself. Without Tessera, DETOUR blanks the keys when it lets go. With Tessera,
it leaves them for Tessera to redraw.

**Screen lock and suspend.** DETOUR listens to `org.freedesktop.ScreenSaver.ActiveChanged` and
logind's `PrepareForSleep`. On lock or sleep it releases the keypad and pauses training. After
unlock or wake it reconnects if you were connected before. DETOUR never unlocks anything, types
passwords or sends input to other applications.

**Unplugging.** If the keypad disappears mid-run, DETOUR switches to the simulator without losing
any learning. It checks every 2 s and offers a **Reconnect** button when the keypad is back.

## Input mapping

| Input | Train | Edit | Teach / Inspect |
|---|---|---|---|
| Tap | Wall on/off (floor only) | Apply the current tool | Select the cell |
| Double-press | Reward → hazard → floor | Place the goal | Select the cell |
| Hold (520 ms) | Inspect the cell | Cycle the cell type | Select the cell |
| Page ◀ / ▶ | Previous / next visualisation | Previous / next tool | Teach: ✗ / ✓ feedback |
| Hold page ◀ | Next mode (Train → Edit → Teach → Inspect) | | |
| Hold page ▶ | Play / pause | | |

The alternative mapping (Settings → Keypad) makes a tap inspect, a double-press toggle a wall and a
hold cycle rewards, for people who mostly want to look. The double-press window (default 260 ms) and
hold time are adjustable. A single tap is reported only after the double window has passed, so a
double press never also fires a tap. The acknowledgement ring makes the wait visible. With the
window set to 0, taps are immediate and double-presses are off.

Worlds larger than 3×3 show a 3×3 window on the keys that follows DOT. The world view outlines the
window ("ON KEYPAD").

## Testing without hardware

`tests/test_detour_hw.py` covers:

- Gestures and LCD tiling, including single-packet JPEG limits for every view.
- Every ownership decision, using a mocked D-Bus and `/proc`.
- The bridge with a `FakeKeypad`: connect, physical taps, unplug and reconnect, lock and unlock,
  disconnect.

The tests check, for example, that a borrowed keypad's brightness is never written and that Tessera
is never asked anything when no keypad is present.

Real-hardware testing status is tracked in `PROGRESS.md`.
