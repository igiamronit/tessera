# How Tessera works

Notes for reading or changing the code.

## Layout of the code

| Module | What it does |
|---|---|
| `device.py` | Talks to the keypad over Linux hidraw: key events, page buttons, brightness, key images |
| `render.py` | Draws a key (icon, label, live values, pressed look) into a 118×118 JPEG |
| `engine.py` | The core: picks the layout, handles presses, holds, double-presses, combos and pages, keeps the keys up to date |
| `config.py` | Settings file: defaults, the starter layouts, validation and migration between versions |
| `actions.py` | Runs what a key does, on its own thread: shortcuts, typing, apps, media, KDE actions, VS Code commands |
| `uinput.py` | The virtual keyboard used for shortcuts and typing |
| `system.py` | Desktop integration over D-Bus: KWin, KDE global shortcuts, media players, notifications, screen lock, Tessera's own D-Bus service |
| `live.py` | Live values for keys: clock, CPU, RAM, battery, mic, volume, now playing, command output |
| `vscode.py` + `data/vscode-extension/` | The VS Code helper and the socket Tessera uses to reach it |
| `password.py`, `secret.py` | Where the Password key may type, and where the password is stored |
| `lockscreen.py` | Lock-screen picture and the unlock sequence |
| `horizon.py` | Event Horizon lock feedback and the shared renderer for the clickable preview |
| `study.py` | Midnight Study gaze, writing and goodbye poses using the two included pixel art images |
| `ctl.py` | `tessera ctl` |
| `apps.py`, `gui/apps_panel.py` | The keypad apps: the list, starting them, the Apps panel and tray menu, their hidden desktop entries |
| `gui/` | The window |
| `../whackamole/` | The Whack-a-mole game: rules and screens (`game.py`), key art (`sprites.py`), borrowing the keypad (`keypad.py`), window (`app.py`) |
| `../detour/` | DETOUR, the cat that learns its way across the keys. Its own notes are in [docs/detour](detour/architecture.md) |

## The keypad

The MX Keypad (USB `046d:c354`) is one HID device with two channels:

- **HID++ 2.0** (report `0x11`): device info, brightness (feature `0x8040`), and the two page buttons, which are diverted through ReprogControlsV4 (`0x1b04`) so they reach Tessera instead of acting on their own.
- **A vendor channel** (reports `0x13` in, `0x14` out): key events list the keys held right now; key images go out as baseline JPEGs of at most about 4 KB, placed on the 480×480 panel. The device acknowledges each image, or refuses it when it arrives too soon after another command.

`device.py` keeps one queue of pictures to send, at most one per key, oldest first, so every key gets its turn. It retries refused images, waits briefly after HID++ commands, and drops a picture when a newer one for the same key is waiting. `tools/probe.py` is the read-only probe that maps the device's features.

Event Horizon samples elapsed time on a single-shot Qt timer at up to about 30 fps. It paints one 480 × 480 scene and compares the visible tiles before encoding changes. If more than two images are pending it skips the sample. The timer sleeps while the disk holds its charge, then wakes for the timeout fade. During a successful unlock only the display transition continues after the OS unlock signal. A final normal refresh supersedes pending frames using the same per-key queue.

## Keypad apps and lending the keypad

The **Apps** button and the tray's **Keypad apps** menu start each app as its own process, in a `systemd-run --user --scope` when available so it isn't tied to Tessera's process, with the repository on `PYTHONPATH`. Each app owns a D-Bus name (`org.tessera.WhackAMole`, `org.tessera.Detour`). Tessera uses it to tell whether the app is already open, and a second start just raises the first window. `install.sh` writes `NoDisplay` desktop entries only so the taskbar can match the windows to their icons.

Only one program can drive the keypad at a time. An app (Whack-a-mole here; DETOUR works the same way) calls `Lend(name)` on Tessera's D-Bus service. Tessera closes the device, shows "in use by Whack-a-mole", and stops looking for the keypad. The game then opens the hidraw node itself, reusing `device.py`. `Reclaim()` gives the keypad back, and Tessera also watches the borrower's bus name, so a game that quits or crashes returns it automatically. Lending is refused while the screen is locked, and the game hands the keypad back when the screen locks.

The keypad takes about 30 images a second, so the game sorts its updates. A mole rising, getting hit or exploding goes out at once. The timer bar and idle animation frames (eyes glancing, the bomb's fuse) go out one at a time, only when nothing else is waiting.

## Following windows

On Wayland, apps can't see which window is active. Tessera loads a small KWin script that reports the active window over D-Bus (`ActiveWindowEx` on `org.tessera.Tessera`). If the script stays silent after loading, Tessera reloads it.

Apps started in the background aren't allowed to take focus on Wayland. So after a key opens an app or a link, a one-shot KWin script gives the new window focus, or raises the app's existing window. KWin's own window switcher (`/WindowsRunner`) finds windows by title, for example YouTube Music.

## Typing and the Password key

Shortcuts and text go through a virtual keyboard on `/dev/uinput`. `setup/grant-access.sh` installs a udev rule with `TAG+="uaccess"`, so only the user at the computer can use it and the keypad.

The Password key decides where it may type from the window in front and the process asking:

- the screen locker;
- KDE's polkit dialog;
- a Konsole session whose foreground process is `sudo`/`su` running as root, which gets the password through Konsole's D-Bus `sendText` rather than the keyboard;
- a VS Code terminal in the same state, through the helper.

It checks again right before typing and before Enter. The password is read from KDE Wallet or a mode-600 file when needed and never logged.

## Tests and tools

```sh
QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -t .
python3 tools/trace_keys.py     # check every starter key's action against this system
python3 tools/screenshots.py    # regenerate docs/images
python3 tools/screenshots_apps.py  # the Whack-a-mole and DETOUR pictures (throwaway HOME, no keypad)
python3 tools/detour_verify_experiments.py  # re-check the numbers DETOUR's experiment texts quote
python3 tools/preview_horizon.py study study.mp4  # Midnight Study demo
python3 tools/preview_horizon.py wallpaper.png preview.mp4  # offline demo and JPEG timings, needs ffmpeg
```

The tests run without a keypad: `tests/test_device_queue.py` drives the image queue against a fake device.

## Credits

The keypad protocol notes in [hawkish/mx-keypad](https://github.com/hawkish/mx-keypad) and [asciimoo/maixy](https://github.com/asciimoo/maixy) made the device work much easier to get right.
