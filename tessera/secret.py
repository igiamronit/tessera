"""Where the password for the Password key is kept.

1. KDE Wallet (preferred): encrypted, unlocked with your session.
2. A private file, only if you choose it in Settings while KDE Wallet is off:
   ~/.local/share/tessera/password (folder 0700, file 0600). It is NOT
   encrypted, only scrambled so it doesn't show up in a casual search.

The password is never written to config.json, logs or backups, and is only
read at the moment the key is pressed.
"""

from __future__ import annotations

import base64
import logging
import os

import dbus

from . import system

log = logging.getLogger(__name__)

APP_ID = "Tessera"
FOLDER = "Tessera"
ENTRY = "login-password"
FILE_DIR = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "tessera")
FILE_PATH = os.path.join(FILE_DIR, "password")


class SecretError(RuntimeError):
    pass


# --------------------------------------------------------------------------
# KDE Wallet
# --------------------------------------------------------------------------

def _wallet():
    w = system._iface("org.kde.kwalletd6", "/modules/kwalletd6", "org.kde.KWallet")
    return w


def wallet_available() -> bool:
    """KDE Wallet is switched on and its service starts."""
    try:
        return bool(_wallet().isEnabled(timeout=10))
    except dbus.DBusException:
        return False


def _wallet_handle():
    w = _wallet()
    name = str(w.networkWallet(timeout=10))
    # may show KDE's "allow Tessera to use the wallet" prompt: wait for the user
    handle = int(w.open(name, dbus.Int64(0), APP_ID, timeout=300))
    if handle < 0:
        raise SecretError("KDE Wallet didn't open (cancelled?)")
    return w, handle


def _wallet_read() -> str | None:
    w, h = _wallet_handle()
    if not bool(w.hasEntry(h, FOLDER, ENTRY, APP_ID, timeout=30)):
        return None
    return str(w.readPassword(h, FOLDER, ENTRY, APP_ID, timeout=30))


def _wallet_write(value: str) -> None:
    w, h = _wallet_handle()
    if not bool(w.hasFolder(h, FOLDER, APP_ID, timeout=30)):
        w.createFolder(h, FOLDER, APP_ID, timeout=30)
    if int(w.writePassword(h, FOLDER, ENTRY, value, APP_ID, timeout=30)) != 0:
        raise SecretError("KDE Wallet refused to save it")


def _wallet_remove() -> None:
    w, h = _wallet_handle()
    if bool(w.hasEntry(h, FOLDER, ENTRY, APP_ID, timeout=30)):
        w.removeEntry(h, FOLDER, ENTRY, APP_ID, timeout=30)


# --------------------------------------------------------------------------
# Private file (fallback the user opts into)
# --------------------------------------------------------------------------

def _mask() -> bytes:
    try:
        with open("/etc/machine-id", "rb") as f:
            return f.read().strip() or b"tessera"
    except OSError:
        return b"tessera"


def _scramble(data: bytes) -> bytes:
    m = _mask()
    return bytes(b ^ m[i % len(m)] for i, b in enumerate(data))


def _file_write(value: str) -> None:
    os.makedirs(FILE_DIR, mode=0o700, exist_ok=True)
    os.chmod(FILE_DIR, 0o700)
    fd = os.open(FILE_PATH + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(base64.b64encode(_scramble(value.encode())))
    os.replace(FILE_PATH + ".tmp", FILE_PATH)


def _file_read() -> str | None:
    try:
        st = os.stat(FILE_PATH)
    except FileNotFoundError:
        return None
    if st.st_mode & 0o077 or st.st_uid != os.getuid():
        raise SecretError(f"{FILE_PATH} is readable by others; refusing to use it")
    with open(FILE_PATH, "rb") as f:
        return _scramble(base64.b64decode(f.read())).decode()


def _file_remove() -> None:
    try:
        os.remove(FILE_PATH)
    except FileNotFoundError:
        pass


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------

def where_saved(settings: dict) -> str:
    """'wallet', 'file' or '' (from the non-secret flag in settings)."""
    return settings.get("password_store", "") or ""


def save(value: str, store: str) -> None:
    if not value:
        raise SecretError("the password is empty")
    if store == "wallet":
        _wallet_write(value)
        _file_remove()
    elif store == "file":
        _file_write(value)
    else:
        raise SecretError(f"unknown store {store}")


def read(store: str) -> str:
    value = _wallet_read() if store == "wallet" else _file_read() if store == "file" else None
    if not value:
        raise SecretError("No password saved. Set it in Tessera ▸ Settings ▸ Password key.")
    return value


def remove(store: str) -> None:
    if store == "wallet":
        try:
            _wallet_remove()
        except dbus.DBusException as e:
            log.warning("could not remove the wallet entry: %s", e)
    _file_remove()
