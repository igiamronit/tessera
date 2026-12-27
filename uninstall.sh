#!/bin/sh
# Remove Tessera's launcher, menu entry, icon, autostart and VS Code helper. Your settings in
# ~/.config/tessera are kept. To also remove the keypad access rule:
#   sudo setup/remove-access.sh
set -e
cd "$(dirname "$0")"
~/.local/bin/tessera ctl quit >/dev/null 2>&1 || true
PYTHONPATH="$(pwd)" "${PYTHON:-python3}" -c "from tessera import paths; paths.uninstall_desktop_files()"
PYTHONPATH="$(pwd)" "${PYTHON:-python3}" -c "from tessera import vscode as V; V.uninstall_extension()" 2>/dev/null || true
PYTHONPATH="$(pwd)" "${PYTHON:-python3}" -c "from tessera import apps; apps.uninstall()" 2>/dev/null || true
command -v kbuildsycoca6 >/dev/null 2>&1 && kbuildsycoca6 >/dev/null 2>&1 || true
echo "Tessera removed (settings kept in ~/.config/tessera)."
