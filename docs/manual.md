# Tessera manual

- [Install](#install)
- [The window](#the-window)
- [How the keypad picks a layout](#how-the-keypad-picks-a-layout)
- [Starter layouts](#starter-layouts)
- [Editing keys](#editing-keys)
- [Layouts for your apps](#layouts-for-your-apps)
- [Music keys](#music-keys)
- [VS Code and Claude Code](#vs-code-and-claude-code)
- [Lock screen and Password key](#lock-screen-and-password-key)
- [Keypad apps](#keypad-apps): Whack-a-mole and DETOUR
- [Command line and scripting](#command-line-and-scripting)
- [Settings](#settings)
- [Troubleshooting](#troubleshooting)
- [Uninstall](#uninstall)

## Install

Tessera needs Python 3.10 or newer, PyQt6 and dbus-python with its PyQt6 main loop.

| Distribution | Packages |
|---|---|
| Ubuntu, Kubuntu, Debian | `sudo apt install python3-pyqt6 python3-dbus python3-dbus.mainloop.pyqt6` |
| Fedora | `sudo dnf install python3-pyqt6 python3-dbus` |
| Arch | `sudo pacman -S python-pyqt6 python-dbus` |

Optional:
- `pactl` / `parec` (from PipeWire or PulseAudio utilities) shows whether browser music is playing.
- `wpctl` (PipeWire) gives the volume and mic keys their live state.
- VS Code's `code` command lets Tessera install its VS Code helper.
- Pillow (`python3-pil`) lets DETOUR export animated GIFs.

Then, from a clone of this repository:

```sh
./install.sh
```

`install.sh` runs as your user. It adds `~/.local/bin/tessera`, an app-menu entry, an icon, and an autostart entry so Tessera starts when you log in. Whack-a-mole and DETOUR get hidden entries (so the taskbar shows their icons); you open them from Tessera's **Apps** button. Tessera runs from the cloned folder, so keep the folder where it is; after `git pull`, quit Tessera and start it again.

The first time Tessera opens, a banner asks to **Allow access**. Click it and enter your password once. That runs [`setup/grant-access.sh`](../setup/grant-access.sh), which adds a udev rule so the user sitting at the computer can use the keypad and create a virtual keyboard (`/dev/uinput`), which is how Tessera sends shortcuts and types text. You can also run it yourself: `sudo setup/grant-access.sh`.

## The window

Open **Tessera** from the app menu or the tray icon. Closing the window keeps Tessera running in the tray.

- **Left:** your layouts. "● on keypad" marks the one the keypad is showing.
- **Middle:** the selected layout's keys, as they look on the keypad. The header says when the layout shows; **change** edits that, and **Show on keypad** keeps it on the keypad until you click **Back to automatic**.
- **Right:** the selected key.
- **Bottom:** what the keypad shows right now, and why.

Every change shows on the keypad immediately. Ctrl+Z undoes. Tessera backs up your settings each time it starts and keeps the last 20 (**More → Restore a backup**).

## How the keypad picks a layout

Each layout can name the apps it is for, and optionally a word that must be in the window title (for example "YouTube Music"). When you switch windows, the keypad shows the first layout in the list that fits. If none fits, it shows **Home**.

The two buttons under the keys are the same on every layout:

- **◀** shows your Home keys.
- **▶** goes back to the keys for the app you're in.

While you're on the Home keys inside an app, the clock key reads "▶ VS Code" (or whichever app), so it's clear where ▶ leads.

On the keypad, a pressed key lights up with a white ring. A small **HOLD** tag means the key only works when held, so a tap can't trigger it by accident.

## Starter layouts

| Layout | Shows when | Keys |
|---|---|---|
| Home | No other layout fits | Clock, Mic mute, Lock screen, Files, Screenshot (pick an area), Terminal, Volume −, YT Music, Volume + |
| Claude | The Claude Code chat is the active tab in VS Code | New chat, Explain, Run tests, Debug this, Model, Terminal, Effort, Subagents, Voice |
| VS Code | VS Code | Claude, Open folder, Open file, Extensions, Git, Terminal, Settings, Desktop, Clipboard |
| ChatGPT | The ChatGPT desktop app | New chat, Temporary chat, Archive (hold), Copy code, Find, Sidebar, Volume −, YT Music, Volume + |
| Terminal | Konsole or Yakuake | Copy, Paste, Stop (Ctrl+C), Previous tab, Password, Next tab, Find, New tab, Clear |
| Password prompt | KDE's "Authentication required" dialog | Password, Cancel |
| Meeting | A Google Meet tab | Camera, Mic, Leave (hold), Chat, Raise hand, People, Volume −, Captions, Volume + |
| Music | A YouTube Music tab | Previous, Mute, Next, Back 10 s, Volume level, Forward 10 s, Volume −, Play/Pause, Volume + |

Keys shared between layouts keep their place: Volume − and + on the bottom corners, Terminal on the right of the middle row. All of these are ordinary layouts; change or delete them as you like.

## Editing keys

Click a key. On the right:

- **Name, icon, colour.** The icon picker has every icon from your icon theme, emoji, or your own picture (as the icon, or filling the whole key).
- **When pressed.** What the key does:
  - press a keyboard shortcut, or type text
  - open an app, a file, a folder or a website
  - media and volume controls
  - lock, sleep, screenshot and other desktop actions
  - any KDE action, the same list as System Settings › Shortcuts
  - a VS Code command
  - run a command
  - go to another page or layout
  - type your password (see below)
  - several of these in a row
- **Do something else when held / on a double-press.** Adds a second or third action to the same key. Keys that have one show a "hold" or "2×" badge in the window.
- **More options.**
  - **Show live information:** a clock, CPU, RAM, battery, mic, volume, now playing, a timer, or a command's output.
  - **Repeat while held:** good for volume.
  - **On/off key:** looks different while "on", and can do something else when turned off.
  - **Turn into a folder:** nine more keys behind this one.
  - **Key ID:** lets scripts change the key.

Drag a key to move it; hold Ctrl while dragging to copy it. Right-click a key to copy, paste or clear it, or to copy it to another layout. Empty keys read "+ Set up".

**Pages.** The **+** next to the page tabs adds nine more keys to a layout; the page buttons then go through the pages.

**Key combos.** **More → Key combos** sets an action for pressing two or more keys together.

## Layouts for your apps

**New layout for an app…** under the list. Choose the app by clicking **Pick a window on screen** and then clicking the app's window (within 15 seconds), or pick it from **Recent apps**. Optionally add a word the window title must contain, and start from empty keys or a copy of another layout.

Right-click a layout to edit, duplicate, reorder, turn off or delete it, or to make it the main layout. Layouts higher in the list win when two fit the same window.

## Music keys

The **YT Music** key on Home plays and pauses YouTube Music from any app:

- When the system's media controls are on YouTube Music, the key shows the song and pauses or plays it directly.
- Browsers attach their media controls to one tab, often the last one that played anything (say, a paused video in another tab). Then Tessera briefly brings the YouTube Music window forward, presses its play/pause key, and returns you to your window.
- If YouTube Music isn't open, the key opens it.

For this to work, YouTube Music has to be the tab showing in a window, so give it a window of its own. If it plays in a background tab, the first press says so; press again to open a new one anyway.

The **Music** layout appears while YouTube Music is in front, and sends YouTube Music's own keyboard shortcuts to it. The Play/Pause key switches the moment you press it, and also follows pausing or playing done in the page itself, by checking whether the browser is actually making sound. Only the sound level is checked; no audio is kept.

## VS Code and Claude Code

VS Code keys run through a small VS Code extension, **Tessera keypad helper**, which Tessera installs and updates by itself (or **More → Troubleshooting → VS Code helper**). It runs VS Code commands directly, so no keyboard shortcuts are involved, and it tells Tessera when the Claude Code chat is the active tab, which is when the Claude layout shows. An update loads the next time each VS Code window reloads.

If the helper isn't running, a VS Code key presses its fallback shortcut instead.

The Claude layout's keys need the [Claude Code](https://marketplace.visualstudio.com/items?itemName=anthropic.claude-code) extension:

- **Explain**, **Run tests** and **Debug this** send a prompt about your selection or the latest error.
- **Model** and **Effort** open Claude's pickers.
- **Subagents** opens `/tasks`.
- **Voice** starts and stops dictation.

**More → Claude Code status key** adds Claude Code hooks, so a key with the Key ID `claude-status` shows when Claude is working, needs you, or is done.

## Lock screen and Password key

Set these up in **Settings → Lock screen & password**.

**Password key.** Types your login password and presses Enter, but only where a password is being asked for: the lock screen, KDE's "Authentication required" dialog, or a `sudo`/`su` prompt in Konsole or in VS Code's terminal. Anywhere else it refuses and says why. Tessera checks right before typing, and again before Enter, that the prompt is still there.

- The password is stored in KDE Wallet. If KDE Wallet is turned off, you can choose a private file that only your account can read.
- It never goes into the settings file, backups or the log.
- On the Claude and VS Code layouts, holding the Terminal key types it.

**While the screen is locked**, the keys show a picture split across all nine keys: your own picture or the built-in aurora. Nothing else on the keypad works while locked.

**Unlock sequence.** Record a secret sequence of 4 to 12 key presses. On the lock screen, the right sequence unlocks the computer without typing your password: Tessera asks the session manager to unlock, the same as `loginctl unlock-session`. If that doesn't work and a password is saved, Tessera types it instead.

- With **Classic** feedback, each press flashes the keys and a wrong sequence flashes red.
- After 5 wrong tries the keypad ignores presses for 30 seconds, then 60, and so on.
- The sequence is stored only as a salted hash.

Anyone who knows the sequence can unlock the computer while the keypad is plugged in, so pick one that's hard to guess. You can also choose an Unlock key that types the saved password, or turn this off.

### Midnight Study

In **Lock screen**, choose **Show a picture across the keys**, **Secret key sequence**, then **Animation → Midnight Study**. This style includes its own pixel artwork. Switching back to Classic or Event Horizon restores the previous picture.

The student writes and blinks between presses. His eyes follow the key you press, then return to his notebook. The middle key makes him look straight at you. Once the desktop reports an unlock, he smiles and waves for about 1.65 seconds, including when you type your password on the laptop. You can use the normal keys immediately. Pressing one ends the wave early.

Use **Preview…** to click the nine keys or play a simulated unlock without entering a real sequence.

### Event Horizon

Open **Lock screen → Animation** and choose **Event Horizon**. It works with a picture and a secret key sequence. For the best alignment, put the black hole near pixel (240, 223) in a 480 × 480 picture, with a radius of about 41 pixels. Tessera keeps your existing picture. Choose **Classic** to return to the default flashes.

Click **Preview…** to try the keys on screen. **Play success** and **Play failure** use simulated presses. They never check your sequence, send anything to the device or change the computer's lock state.

Each press sends light toward the middle key. The glow builds with the number of presses and fades after five seconds of inactivity. A completed attempt produces a gold and blue wave on success or a crimson wave on failure. The unlock request goes out immediately, and the normal layout appears only once the computer unlocks.

## Keypad apps

Tessera comes with two apps that run on the keys themselves. Click **Apps** in the toolbar (or use **Keypad apps** in the tray menu) and pick one. It opens in its own window and borrows the keypad.

![The Apps panel, opened from the toolbar](images/apps.png)

While it's open:

- Tessera shows a blue banner with a **Show** button that brings the app back to the front.
- Close the app, or click **◀ Tessera** in it, and your layouts come back. Tessera also takes the keys back if an app crashes.
- Locking the screen always gives the keys back to Tessera first, so the lock screen works as usual. The app picks the keypad up again after you unlock.
- Clicking an app that is already open just brings its window forward.

Both apps also work without a keypad: click the keys on screen instead.

### Whack-a-mole

- Press **Easy**, **Normal** or **Hard** on the keypad's middle row to start, or press ▶ to start the level that's selected.
- Moles pop out of the nine keys. A mole is worth 10 points, and a golden mole with a crown is worth 30. Hitting a bomb takes 5 seconds off the 60-second clock.
- Every 5 hits in a row raises your score multiplier, up to ×5. Missing, or letting a mole get away, resets it. A mole sticks its tongue out just before it escapes.
- ◀ pauses (press it again to quit), ▶ resumes or plays again. The time left shows as a bar along the bottom of the keys.
- The window shows the score, time and combo, plus a copy of the keypad you can click with the mouse. Number keys 1–9 (laid out like a number pad) or Q W E / A S D / Z X C also work.

Best scores are kept in `~/.local/share/whackamole/best.json`.

### DETOUR

DOT, a small cat, lives on the keypad and wants to reach the crystal. It doesn't know the way at first, so it tries things, bumps into walls and slowly works out the best route. Tap a key to drop a wall on its favourite path and watch it find a detour.

- **Tap** a key to put a wall there (or take it away). **Double-press** to cycle reward → hazard → floor. **Hold** to inspect a cell.
- **◀ / ▶** switch what the keys show. Hold ◀ to change mode (Train, Edit, Teach, Inspect); hold ▶ to play or pause.
- DOT's collar is amber while it tries something new and cyan when it follows what it has learned. It hops when it's happy, puffs up its tail when it bumps into a wall, and curls up to sleep when nothing is happening.
- The window has guided experiments, challenges, side-by-side races and a timeline you can rewind.

Everything about DETOUR is in its own manual: [DETOUR manual](detour/manual.md).

## Command line and scripting

```sh
tessera ctl status                    # device, layout, page and brightness, as JSON
tessera ctl brightness 80
tessera ctl page next|prev|first|back|home|<number>
tessera ctl profile "VS Code"         # keep a layout on the keypad; "auto" to follow windows again
tessera ctl press 5                   # press key 5 as if pressed on the keypad
tessera ctl set build --label Passing --bg "#1f7a4d" --icon dialog-ok-apply
tessera ctl set build --label Failing --bg "#8a2f2f" --blink
tessera ctl clear build
tessera ctl show | reload | quit
```

`set` changes how every key with that Key ID looks, until `clear`. Give a key an ID under **More options → For scripts**. Tessera also answers on D-Bus as `org.tessera.Tessera` at `/Tessera`.

## Settings

**Settings** has brightness, dimming when idle, the hold, double-press and repeat timings, notifications, start at login, and the lock-screen options above. Everything is saved in `~/.config/tessera/config.json`.

## Troubleshooting

- **The keys are dark or look wrong.** Brightness may be very low: `tessera ctl brightness 80`. **More → Troubleshooting → Redraw all keys** sends every picture again.
- **"MX Keypad found, needs permission".** Click **Allow access** in the banner, or run `sudo setup/grant-access.sh`, then unplug and replug the keypad.
- **The layout doesn't follow windows.** Tessera watches windows through a small KWin script, which needs KDE Plasma's KWin. The log says whether it loaded.
- **A VS Code key does nothing.** Reload the VS Code window once after Tessera installs or updates its helper.
- **Anything else.** The log is at `~/.local/state/tessera/tessera.log`. To check every key's action without pressing anything, run `python3 tools/trace_keys.py`.

## Uninstall

```sh
./uninstall.sh                 # launcher, app-menu entries, autostart, VS Code helper
sudo setup/remove-access.sh    # the keypad access rule
```

Your settings stay in `~/.config/tessera` until you delete that folder. Whack-a-mole's best scores are in `~/.local/share/whackamole`, and DETOUR keeps its sessions in `~/.local/share/detour` and settings in `~/.config/detour`.
