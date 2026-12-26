<div align="center">

![Tessera logo](docs/images/logo.png)

# Tessera

</div>

<p align="center">
  Set up the Logitech MX Keypad on Linux.<br>
  Per-app layouts, live keys and a lock screen, for KDE Plasma 6.
</p>

<div align="center">

![KDE Plasma 6](https://img.shields.io/badge/KDE_Plasma-6-1d99f3)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab)
![License: MIT](https://img.shields.io/badge/license-MIT-2e9e5b)

</div>

![The Tessera window, editing the VS Code layout](docs/images/window.png)

## The problem

The Logitech MX Keypad is a 3×3 grid of keys, each with its own small screen, plus two page buttons. Logitech sets it up through Logi Options+, which runs only on Windows and macOS. On Linux nothing drives it: the screens show nothing useful and the keys can't be set up.

Tessera fills that gap. It talks to the keypad directly over USB, draws each key's picture, and runs what you give each key, from a normal desktop app. You don't need a Logitech account, a cloud service or Logitech's software.

## What it does

- **A layout for every app.** The keypad switches as you change windows: VS Code keys in VS Code, call controls in Google Meet, playback keys in YouTube Music. Eight ready-made layouts are included.
- **Keys that show things.** Clock, mic and volume state, what's playing, CPU, battery, timers, or any command's output. A key looks pressed when you press it, and keys that only work when held are marked.
- **Any action.** Shortcuts, typing text, apps, files, websites, media keys, any KDE action, VS Code commands, or several in a row, with separate actions for hold and double-press.
- **Apps open in front.** Apps and links opened from a key come to the front, even on Wayland.
- **Lock screen.** While the screen is locked, the keys show one picture split across them, and a secret key sequence can unlock the computer.
- **Password key.** Types your login password, but only at the lock screen, KDE's password dialog or a `sudo` prompt.
- **Scriptable.** `tessera ctl set build --label Passing --bg "#1f7a4d"` changes a key from any script or CI hook.

![Three of the starter layouts: Home, VS Code and Music](docs/images/layouts.png)

## Getting started

Tessera needs KDE Plasma 6, Python 3.10+, PyQt6 and dbus-python. On Ubuntu or Kubuntu:

```sh
sudo apt install python3-pyqt6 python3-dbus python3-dbus.mainloop.pyqt6
```

Then clone this repository and run the installer from it:

```sh
cd tessera
./install.sh
```

Open **Tessera** from the app menu. The first time, click **Allow access** and enter your password once; this lets your user account use the keypad. After that it starts when you log in.

Packages for Fedora and Arch, and everything else, are in the [manual](docs/manual.md).

## Documentation

- [Manual](docs/manual.md): layouts, editing keys, music, VS Code, the lock screen, scripting, troubleshooting
- [How it works](docs/how-it-works.md): the code, the keypad protocol, and how windows and focus are handled

## Status

Tested on Kubuntu with Plasma 6 on Wayland, with the MX Keypad (USB ID `046d:c354`). Other Plasma 6 distributions should work; other desktops aren't supported, because following windows relies on KWin.

Tessera is an independent project, not affiliated with or endorsed by Logitech.

## License

[MIT](LICENSE)
