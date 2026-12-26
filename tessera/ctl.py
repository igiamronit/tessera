"""`tessera ctl …`: control a running Tessera from scripts and hooks."""

from __future__ import annotations

import argparse
import json
import sys

USAGE = """examples:
  tessera ctl set build --label "Passing" --bg "#1f7a4d" --icon dialog-ok-apply
  tessera ctl set claude-status --label "Needs you" --blink
  tessera ctl set cpu-temp --big "71°" --merge
  tessera ctl clear build
  tessera ctl profile "VS Code"       (pin a profile; 'auto' to follow windows again)
  tessera ctl page next | prev | first | back | 2
  tessera ctl press 5                 (press key 5 as if pressed on the keypad)
  tessera ctl brightness 60
  tessera ctl status
"""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="tessera ctl", description="Control a running Tessera.",
                                 epilog=USAGE, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("set", help="change how a key with this Key ID looks (until cleared)")
    s.add_argument("id")
    s.add_argument("--label")
    s.add_argument("--icon", help="theme icon name, image path, or char:<emoji>")
    s.add_argument("--bg", help="background colour, e.g. '#1f7a4d'")
    s.add_argument("--fg", help="text colour")
    s.add_argument("--big", help="large text, replaces the icon")
    s.add_argument("--progress", type=float, help="0-100 bar along the bottom")
    s.add_argument("--image", help="picture filling the key")
    s.add_argument("--blink", action="store_true", help="blink an attention ring")
    s.add_argument("--merge", action="store_true", help="keep earlier overrides not given now")
    c = sub.add_parser("clear", help="undo 'set' for a key")
    c.add_argument("id")
    p = sub.add_parser("profile", help="pin a profile by name, or 'auto'")
    p.add_argument("name")
    g = sub.add_parser("page", help="next, prev, first, back, home or a number")
    g.add_argument("op")
    k = sub.add_parser("press", help="press key 1-9")
    k.add_argument("n", type=int)
    b = sub.add_parser("brightness", help="1-100")
    b.add_argument("percent", type=int)
    sub.add_parser("status", help="print the current state as JSON")
    sub.add_parser("show", help="open the Tessera window")
    sub.add_parser("reload", help="re-read the config file")
    sub.add_parser("quit", help="stop Tessera")
    args = ap.parse_args(argv)

    import dbus
    from . import system
    try:
        r = system.remote()
        if args.cmd == "set":
            props = {f: getattr(args, f) for f in ("label", "icon", "bg", "fg", "big", "progress", "image")
                     if getattr(args, f) is not None}
            if args.blink:
                props["blink"] = True
            if args.merge:
                props["merge"] = True
            out = r.SetKey(args.id, json.dumps(props))
        elif args.cmd == "clear":
            out = r.ClearKey(args.id)
        elif args.cmd == "profile":
            out = r.SetProfile(args.name)
        elif args.cmd == "page":
            out = r.Page(args.op)
        elif args.cmd == "press":
            out = r.Press(args.n)
        elif args.cmd == "brightness":
            out = r.Brightness(args.percent)
        elif args.cmd == "status":
            out = json.dumps(json.loads(r.Status()), indent=2)
        elif args.cmd == "show":
            r.Show()
            out = ""
        elif args.cmd == "reload":
            r.Reload()
            out = ""
        else:
            r.Quit()
            out = ""
    except dbus.DBusException as e:
        if "ServiceUnknown" in str(e.get_dbus_name()):
            print("Tessera is not running. Start it with: tessera", file=sys.stderr)
        else:
            print(f"tessera ctl: {e.get_dbus_message()}", file=sys.stderr)
        return 1
    if out and out != "ok":
        print(out)
    return 0
