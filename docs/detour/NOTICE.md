# Notices

DETOUR is MIT-licensed (see `LICENSE`). It includes or adapts the following.

## Keypad driver (`detour/hw/device.py`)

Adapted from Tessera's `tessera/device.py`, MIT License, Copyright (c) 2026 Ronit Ranjan.
The code is copied, not imported: DETOUR runs without Tessera installed. When Tessera is running,
DETOUR only talks to it over its public D-Bus methods `Lend`, `Reclaim` and `Status`.

Tessera's driver was itself cross-checked against two MIT-licensed protocol references for the
Logitech MX Keypad (USB 046d:c354):

- hawkish/mx-keypad, `PROTOCOL.md` (MIT)
- asciimoo/maixy (MIT)

No code from those projects is included. Only protocol facts (report IDs, key-image placement,
HID++ feature numbers) were used.

## Fonts (`detour/assets/fonts`)

IBM Plex Sans and IBM Plex Mono, Copyright 2017-2018 IBM Corporation, with Reserved Font Name
"Plex", under the SIL Open Font License 1.1. The full licence is in `detour/assets/fonts/OFL.txt`.
The font files are unmodified. "IBM" and "IBM Plex" are trademarks of IBM Corp.

## Algorithms

The learning algorithms follow their textbook descriptions, mainly Sutton & Barto,
*Reinforcement Learning: An Introduction* (2nd ed., 2018). Dyna-Q+ is from §8.3, the blocking-maze
experiment is adapted from Example 8.2, and cliff walking is from Example 6.6. Potential-based
reward shaping, mentioned in the Reward Hacking experiment, is from Ng, Harada & Russell (1999).
All code was written for DETOUR.

## Trademarks

Logitech and MX Keypad are trademarks of Logitech. DETOUR is not affiliated with or endorsed by
Logitech.
