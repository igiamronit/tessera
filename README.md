<div align="center">

![Tessera logo](docs/images/logo.png)

# Tessera

**The Logitech MX Keypad, finally at home on Linux.**

Per-app layouts, live keys, a lock screen and games, for KDE Plasma 6.

![KDE Plasma 6](https://img.shields.io/badge/KDE_Plasma-6-1d99f3)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab)
![License: MIT](https://img.shields.io/badge/license-MIT-2e9e5b)

[Features](#features) · [Keypad apps](#keypad-apps) · [Getting started](#getting-started) · [Manual](docs/manual.md)

</div>

![The Tessera window, editing the VS Code layout](docs/images/window.png)

The MX Keypad is a 3×3 grid of keys, each with its own little screen. Logitech only supports it on Windows and macOS, so on Linux it just sits there. Tessera brings it to life: it draws every key, runs what you give each key, and switches layouts as you move between apps. No Logitech account, no cloud, no Logitech software.

## Features

- **A layout for every app.** VS Code keys in VS Code, call controls in Google Meet, playback in YouTube Music. The keypad follows the window you're in, and eight ready-made layouts get you going.
- **Keys that show things.** A clock, mic and volume state, what's playing, CPU, battery, timers, or the output of any command.
- **Any action.** Shortcuts, typed text, apps, files, websites, media keys, KDE actions, VS Code commands, or several in a row, with extra actions on hold and double-press.
- **Apps open in front.** Whatever a key opens comes to the front, even on Wayland.
- **A lock screen on the keys.** One picture split across all nine keys, with animated styles (Midnight Study, Event Horizon), and an optional secret key sequence that unlocks the computer.
- **Password key.** Types your login password, but only at the lock screen, KDE's password dialog or a `sudo` prompt.
- **Scriptable.** `tessera ctl set build --label Passing --bg "#1f7a4d"` changes a key from any script or CI job.

![Three of the starter layouts: Home, VS Code and Music](docs/images/layouts.png)

## Keypad apps

Click **Apps** in Tessera's toolbar to turn the keypad into something else for a while. Each app opens in its own window and borrows the keys. Close it, and your layouts come back.

### Whack-a-mole

<img src="docs/images/whackamole.png" alt="Whack-a-mole in the middle of a game" width="300" align="right">

Moles pop out of the nine keys. Bonk them before they duck back down.

- Three levels, and a 60-second clock.
- Golden moles are worth triple. Bombs cost you time.
- Hit moles in a row to build a combo, up to ×5.
- Best scores are saved for each level.
- No keypad? Click the holes on screen.

<br clear="right">

### DETOUR

Meet **DOT**, a small cat who lives on your keypad and really wants the crystal. DOT doesn't know the way at first. It wanders, bumps into walls and gets a little smarter every time it reaches it. Then you change the world: tap a key to drop a wall on its favourite path, and watch it find a detour.

![DETOUR: DOT the cat, just after a wall went up on its usual route](docs/images/detour.png)

- **Play with its world.** Walls, lava, mud, ice and bonus treats, straight from the keys.
- **Watch it learn.** See which cells DOT likes, which way it wants to go, and how its route changes.
- **Guided experiments and challenges.** Thirteen short experiments, plus games like *You vs Machine* and *Sabotage*.
- **Rewind.** Scrub back through every move, or race several cats side by side.
- **Expressive.** DOT wags its tail, puffs up when it hits a wall, celebrates with hearts and naps when you leave it alone.

## Getting started

You need KDE Plasma 6, Python 3.10+, PyQt6 and dbus-python. On Ubuntu or Kubuntu:

```sh
sudo apt install python3-pyqt6 python3-dbus python3-dbus.mainloop.pyqt6
git clone https://github.com/igiamronit/tessera.git && cd tessera
./install.sh
```

Open **Tessera** from the app menu. The first time, click **Allow access** and enter your password once, so your account can use the keypad. After that, Tessera starts when you log in.

Fedora and Arch packages are listed in the [manual](docs/manual.md#install).

## Documentation

- [Manual](docs/manual.md): layouts, editing keys, music, VS Code, the lock screen, keypad apps, scripting, troubleshooting
- [DETOUR manual](docs/detour/manual.md): everything DOT can do, its experiments and keypad controls
- [How it works](docs/how-it-works.md): the code, the keypad protocol, and how windows and focus are handled

## Status

Tested on Kubuntu with Plasma 6 on Wayland, with the MX Keypad (USB ID `046d:c354`). Other Plasma 6 distributions should work. Other desktops aren't supported, because following windows relies on KWin.

Tessera is an independent project, not affiliated with or endorsed by Logitech.

## License

[MIT](LICENSE)
