#!/bin/sh
# Install Tessera for the current user: launcher, app-menu entry, icon and start at login.
# Needs no root. The first time Tessera opens, it asks once for your password to allow
# access to the keypad (see setup/grant-access.sh).
set -e
cd "$(dirname "$0")"
REPO="$(pwd)"
PY="${PYTHON:-python3}"

case "${XDG_CURRENT_DESKTOP:-}" in
    *KDE*) ;;
    *) echo "Note: Tessera is made for KDE Plasma 6. Window-based layouts need KWin." ;;
esac

if ! "$PY" -c "import PyQt6.QtWidgets, dbus, dbus.mainloop.pyqt6" 2>/dev/null; then
    echo "Tessera needs PyQt6 and dbus-python (with its PyQt6 main loop)."
    if command -v apt >/dev/null 2>&1; then
        echo "  sudo apt install python3-pyqt6 python3-dbus python3-dbus.mainloop.pyqt6"
    elif command -v dnf >/dev/null 2>&1; then
        echo "  sudo dnf install python3-pyqt6 python3-dbus"
    elif command -v pacman >/dev/null 2>&1; then
        echo "  sudo pacman -S python-pyqt6 python-dbus"
    fi
    exit 1
fi

PYTHONPATH="$REPO" "$PY" - <<'PY'
from tessera import paths
paths.install_desktop_files()
paths.set_autostart(True)
print("Installed:")
for p in (paths.LAUNCHER, paths.DESKTOP_FILE, paths.AUTOSTART_FILE, paths.ICON_DST):
    print("  ", p)
PY
echo "Keypad apps (open them from Tessera's Apps button):"
PYTHONPATH="$REPO" "$PY" -c "from tessera import apps; [print('  ', p) for p in apps.install()]"
command -v kbuildsycoca6 >/dev/null 2>&1 && kbuildsycoca6 >/dev/null 2>&1 || true
# running KDE programs look for new icons again (otherwise the taskbar may show none until next login)
command -v dbus-send >/dev/null 2>&1 && \
    dbus-send --session --type=signal /KIconLoader org.kde.KIconLoader.iconChanged int32:0 >/dev/null 2>&1 || true
if command -v code >/dev/null 2>&1; then
    PYTHONPATH="$REPO" "$PY" -c "from tessera import vscode as V; V.install_extension(); print('   VS Code helper', V.installed_version())" \
        || echo "   (VS Code helper not installed; Tessera tries again when it starts)"
fi
echo
echo "Done. Open Tessera from the app menu, or run: ~/.local/bin/tessera"
