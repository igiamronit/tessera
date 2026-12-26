#!/usr/bin/env python3
"""Trace what every key in your Tessera config does, without doing it.

Checks against the live system: VS Code commands exist (through the helper),
KDE global actions exist, apps are installed, text can be typed. Then runs
each key's actions through Tessera's real ActionRunner with the keyboard and
VS Code calls recorded instead of sent, and prints the steps.

    python3 tools/trace_keys.py            # your saved config
    python3 tools/trace_keys.py --starter  # the built-in starter layout
"""

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt6.QtWidgets import QApplication  # noqa: E402

from tessera import actions as A  # noqa: E402
from tessera import config as C  # noqa: E402
from tessera import system as S  # noqa: E402
from tessera import vscode as V  # noqa: E402
from tessera.uinput import char_to_key, parse_combo  # noqa: E402

app = QApplication([])


class RecordingKeyboard:
    def __init__(self, log):
        self.log = log

    def shortcut(self, keys):
        parse_combo(keys)
        self.log.append(f"press {keys}")

    def type_text(self, text, delay_ms=6):
        bad = [c for c in text if char_to_key(c) is None]
        if bad:
            raise RuntimeError(f"can't type {bad!r}")
        self.log.append("type " + repr(text.replace("\n", "⏎")))
        return []


def main():
    cfg = C.normalize_config({"profiles": C.starter_profiles()}) if "--starter" in sys.argv else C.load()
    problems = []

    # --- live checks ---------------------------------------------------
    have_kde = {(c, s) for c, _, s, _ in S.list_global_actions()}
    vs_cmds = set()
    for p in cfg["profiles"]:
        for page in p["pages"]:
            for k in page["keys"]:
                for slot in ("press", "hold", "double", "press_off"):
                    stack = [k[slot]]
                    while stack:
                        a = stack.pop()
                        stack += a.get("steps", [])
                        if a["type"] == "vscode":
                            vs_cmds.add(a["command"])
    vs_ok = {}
    if vs_cmds:
        cmds = sorted(vs_cmds)
        res = V.BRIDGE.has(cmds)
        if res is None:
            problems.append("VS Code helper not reachable: VS Code keys use their fallback shortcuts")
        else:
            vs_ok = dict(zip(cmds, res))

    # --- run every key with recording stand-ins ------------------------
    runner = A.ActionRunner()
    steps = []
    runner.keyboard = RecordingKeyboard(steps)

    class FakeBridge:
        def run(self, command, args=None, wait_ms=1500):
            ok = vs_ok.get(command)
            steps.append(f"VS Code {command}" + ("" if ok else "  ← NOT FOUND in VS Code" if ok is False else ""))
            if ok is False:
                problems.append(f"VS Code command missing: {command}")
    real_bridge, V.BRIDGE = V.BRIDGE, FakeBridge()
    A.vscode.BRIDGE = V.BRIDGE

    def record(a):
        t = a["type"]
        if t == "multi":
            for s in a["steps"]:
                record(s)
        elif t == "delay":
            steps.append(f"wait {a['ms']} ms")
        elif t in ("shortcut", "text", "vscode"):
            runner._execute(a, {})
        elif t == "media":
            info = S.MEDIA_ACTIONS[a["op"]]
            if info[1] and (info[1], info[2]) not in have_kde:
                problems.append(f"KDE action missing: {info[1]}/{info[2]}")
            steps.append(f"media: {info[0]}" + (f" ({a.get('url')})" if a.get("url") else ""))
        elif t == "system":
            info = S.SYSTEM_ACTIONS[a["op"]]
            if (info[1], info[2]) not in have_kde:
                problems.append(f"KDE action missing: {info[1]}/{info[2]}")
            steps.append(f"desktop: {info[0]}")
        elif t == "app":
            app_ = A.find_app(a["app"])
            if not app_:
                problems.append(f"app not installed: {a['app']}")
            steps.append(f"open app {app_['name'] if app_ else a['app'] + ' (MISSING)'}")
        elif t == "none":
            pass
        else:
            steps.append(A.describe(a))

    for p in cfg["profiles"]:
        rule = ", ".join(p["match"]["windows"]) or "-"
        if p["match"].get("title"):
            rule += f"  title ~ {p['match']['title']}"
        if p["match"].get("claude_chat"):
            rule += "  + Claude chat is the active VS Code tab"
        default = "  (default)" if p["id"] == cfg["default_profile"] else ""
        print(f"\n=== {p['name']}{default}   [{rule}]")
        for page in p["pages"]:
            for i, k in enumerate(page["keys"]):
                name = k["label"] or k["live"]["type"]
                for slot in ("press", "hold", "double"):
                    a = k[slot]
                    if a["type"] == "none":
                        continue
                    steps.clear()
                    try:
                        record(a)
                    except Exception as e:  # noqa: BLE001
                        steps.append(f"ERROR {e}")
                        problems.append(f"{p['name']} / {name} / {slot}: {e}")
                    tag = "" if slot == "press" else f" [{slot}]"
                    print(f"  {i + 1}. {name}{tag}: " + " → ".join(steps))
                if k["live"]["type"] != "none":
                    print(f"     shows live: {k['live']['type']}")
    V.BRIDGE = real_bridge
    print("\n" + ("PROBLEMS:\n  " + "\n  ".join(sorted(set(problems))) if problems else "All keys check out."))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
