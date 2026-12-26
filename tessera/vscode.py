"""Bridge to VS Code through Tessera's small companion extension.

The extension (tessera/data/vscode-extension) runs in every VS Code window. It
reports focus and "is the Claude Code chat the active tab" over D-Bus
(VSCodeState), and listens on a Unix socket so Tessera can run any VS Code
command by its ID, with no keyboard shortcuts involved.
"""

from __future__ import annotations

import glob
import json
import logging
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import time
import zipfile

log = logging.getLogger(__name__)

EXT_DIR = os.path.join(os.path.dirname(__file__), "data", "vscode-extension")
EXT_PUBLISHER = "tessera"
EXT_NAME = "tessera-vscode"
EXT_ID = f"{EXT_PUBLISHER}.{EXT_NAME}"
VSCODE_WINDOW_CLASSES = {"code", "code_code", "code-oss", "vscodium", "codium", "code-insiders", "code-url-handler"}


class VSCodeError(RuntimeError):
    pass


def socket_dirs() -> list[str]:
    # only the private runtime dir: a socket in /tmp could belong to anyone
    return [f"/run/user/{os.getuid()}/tessera-vscode"]


def trusted_socket(path: str) -> bool:
    """A helper socket of ours: in our private dir and owned by us."""
    try:
        real = os.path.realpath(path)
        if os.path.dirname(real) not in [os.path.realpath(d) for d in socket_dirs()]:
            return False
        return os.lstat(real).st_uid == os.getuid()
    except OSError:
        return False


def is_vscode_window(wclass: str, desktop: str = "") -> bool:
    for v in (wclass, desktop):
        v = (v or "").lower().removesuffix(".desktop")
        if v in VSCODE_WINDOW_CLASSES or v.split("_")[0] in VSCODE_WINDOW_CLASSES:
            return True
    return False


def _request(sock_path: str, obj: dict, timeout: float = 3.0) -> dict:
    if not trusted_socket(sock_path):
        raise VSCodeError("not a Tessera helper socket")
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(sock_path)
        pid, uid, gid = struct.unpack("3i", s.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED,
                                                          struct.calcsize("3i")))
        if uid != os.getuid():
            raise VSCodeError("the helper socket belongs to another user")
        s.sendall((json.dumps(obj) + "\n").encode())
        buf = b""
        while b"\n" not in buf:
            chunk = s.recv(65536)
            if not chunk:
                break
            buf += chunk
    finally:
        s.close()
    if not buf:
        raise VSCodeError("VS Code closed the connection")
    return json.loads(buf.split(b"\n", 1)[0])


class Bridge:
    """What Tessera knows about open VS Code windows. Thread-safe."""

    def __init__(self):
        self._lock = threading.Lock()
        self.windows: dict[str, dict] = {}   # socket path -> {"focused","claude","t"}
        self.last_focused: str = ""

    # ---- state from the extension ---------------------------------------
    def report(self, focused: bool, claude: bool, sock_path: str) -> None:
        if not trusted_socket(sock_path):
            log.warning("ignored a VS Code report for an untrusted socket")
            return
        with self._lock:
            self.windows[sock_path] = {"focused": bool(focused), "claude": bool(claude), "t": time.monotonic()}
            if focused:
                self.last_focused = sock_path

    def claude_active(self) -> bool:
        """Is the Claude Code chat the active tab of the VS Code window used last?"""
        with self._lock:
            w = self.windows.get(self.last_focused)
            if w is None and len(self.windows) == 1:
                w = next(iter(self.windows.values()))
            return bool(w and w["claude"])

    def known(self) -> bool:
        with self._lock:
            return bool(self.windows)

    def sockets(self) -> list[str]:
        out = []
        for d in socket_dirs():
            out += glob.glob(os.path.join(d, "*.sock"))
        return out

    def discover(self) -> None:
        """Ask every running helper for its state (after Tessera starts)."""
        live = set()
        for path in self.sockets():
            try:
                r = _request(path, {"op": "state"}, timeout=0.6)
            except (OSError, ValueError, VSCodeError):
                continue
            st = r.get("state") or {}
            live.add(path)
            self.report(st.get("focused", False), st.get("claude", False), path)
        with self._lock:
            for path in list(self.windows):
                if path not in live:
                    self.windows.pop(path, None)

    def forget(self, sock_path: str) -> None:
        with self._lock:
            self.windows.pop(sock_path, None)
            if self.last_focused == sock_path:
                self.last_focused = ""

    def _target(self) -> str | None:
        with self._lock:
            focused = sorted((p for p, w in self.windows.items() if w["focused"]),
                             key=lambda p: -self.windows[p]["t"])
            order = focused + ([self.last_focused] if self.last_focused else [])
        for p in order:
            if os.path.exists(p):
                return p
        self.discover()
        with self._lock:
            if self.last_focused and os.path.exists(self.last_focused):
                return self.last_focused
            live = [p for p in self.windows if os.path.exists(p)]
        return live[0] if len(live) == 1 else None

    def available(self) -> bool:
        return self._target() is not None

    # ---- commands ---------------------------------------------------------
    def run(self, command: str, args=None, wait_ms: int = 1500) -> None:
        target = self._target()
        if target is None:
            raise VSCodeError("VS Code isn't reachable. Open VS Code, and install the Tessera helper "
                              "(Tessera ▸ More ▸ Install VS Code helper) if you haven't.")
        req = {"op": "run", "command": command, "wait_ms": wait_ms}
        if args not in (None, "", []):
            req["args"] = args
        try:
            r = _request(target, req, timeout=wait_ms / 1000 + 2)
        except (OSError, ValueError) as e:
            with self._lock:
                self.windows.pop(target, None)
            raise VSCodeError(f"VS Code didn't answer: {e}") from e
        if not r.get("ok"):
            raise VSCodeError(f"VS Code: {r.get('error') or 'command failed'}")

    def _ask(self, req: dict, timeout: float = 3.0) -> dict:
        err = None
        for _ in range(3):   # a dead window's socket is dropped and the next one tried
            target = self._target()
            if target is None:
                break
            try:
                r = _request(target, req, timeout=timeout)
                break
            except (OSError, ValueError) as e:
                err = e
                self.forget(target)
        else:
            target = None
        if target is None:
            raise VSCodeError(f"VS Code didn't answer: {err}" if err else "VS Code isn't reachable")
        if not r.get("ok"):
            err = r.get("error") or "failed"
            if err == "unknown op":
                err = "the VS Code helper is out of date; reload VS Code (Ctrl+Shift+P ▸ Developer: Reload Window)"
            raise VSCodeError(err)
        return r

    def terminal_info(self) -> dict:
        return self._ask({"op": "terminal_info"})

    def terminal_send(self, pid: int, text: str) -> None:
        self._ask({"op": "terminal_send", "pid": pid, "text": text})

    def has(self, commands: list[str]) -> list[bool] | None:
        target = self._target()
        if target is None:
            return None
        r = _request(target, {"op": "has", "commands": list(commands)}, timeout=3)
        return [bool(x) for x in r.get("has", [])] if r.get("ok") else None


BRIDGE = Bridge()


# --------------------------------------------------------------------------
# Installing the extension
# --------------------------------------------------------------------------

def ext_version() -> str:
    with open(os.path.join(EXT_DIR, "package.json")) as f:
        return json.load(f)["version"]


def code_cli() -> str | None:
    for name in ("code", "code-oss", "codium"):
        p = shutil.which(name)
        if p:
            return p
    return None


def installed_version() -> str | None:
    best = None
    for d in glob.glob(os.path.expanduser(f"~/.vscode*/extensions/{EXT_ID}-*")):
        try:
            with open(os.path.join(d, "package.json")) as f:
                v = json.load(f).get("version")
        except (OSError, ValueError):
            continue
        if v and (best is None or tuple(map(int, v.split("."))) > tuple(map(int, best.split(".")))):
            best = v
    return best


def build_vsix(out_path: str) -> str:
    version = ext_version()
    manifest = f"""<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011" xmlns:d="http://schemas.microsoft.com/developer/vsx-schema-design/2011">
  <Metadata>
    <Identity Language="en-US" Id="{EXT_NAME}" Version="{version}" Publisher="{EXT_PUBLISHER}" />
    <DisplayName>Tessera keypad helper</DisplayName>
    <Description xml:space="preserve">Lets the Tessera MX Keypad app run VS Code commands.</Description>
    <Categories>Other</Categories>
    <GalleryFlags>Public</GalleryFlags>
    <Properties>
      <Property Id="Microsoft.VisualStudio.Code.Engine" Value="^1.80.0" />
      <Property Id="Microsoft.VisualStudio.Code.ExtensionKind" Value="ui" />
    </Properties>
  </Metadata>
  <Installation>
    <InstallationTarget Id="Microsoft.VisualStudio.Code" />
  </Installation>
  <Dependencies />
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true" />
  </Assets>
</PackageManifest>
"""
    content_types = ('<?xml version="1.0" encoding="utf-8"?>'
                     '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                     '<Default Extension=".json" ContentType="application/json" />'
                     '<Default Extension=".js" ContentType="application/javascript" />'
                     '<Default Extension=".vsixmanifest" ContentType="text/xml" />'
                     '</Types>')
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("extension.vsixmanifest", manifest)
        for name in ("package.json", "extension.js"):
            z.write(os.path.join(EXT_DIR, name), f"extension/{name}")
    return out_path


def install_extension() -> str:
    """Install or update the helper. Returns a message for the user."""
    cli = code_cli()
    if not cli:
        raise VSCodeError("The `code` command wasn't found, so VS Code's helper can't be installed.")
    with tempfile.TemporaryDirectory() as tmp:
        vsix = build_vsix(os.path.join(tmp, f"{EXT_NAME}-{ext_version()}.vsix"))
        r = subprocess.run([cli, "--install-extension", vsix, "--force"], capture_output=True, text=True, timeout=180)
    if r.returncode != 0:
        raise VSCodeError((r.stderr or r.stdout or "install failed").strip()[-400:])
    log.info("VS Code helper installed: %s", (r.stdout or "").strip()[-200:])
    return "Installed. VS Code windows that were already open pick it up after a reload " \
           "(Ctrl+Shift+P ▸ Developer: Reload Window) or a restart."


def uninstall_extension() -> None:
    cli = code_cli()
    if cli:
        subprocess.run([cli, "--uninstall-extension", EXT_ID], capture_output=True, timeout=120)


def needs_install() -> bool:
    v = installed_version()
    return code_cli() is not None and (v is None or v != ext_version())
