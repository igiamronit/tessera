#!/bin/sh
# Undo grant-access.sh (run with sudo).
set -e
rm -f /etc/udev/rules.d/70-tessera-mx-keypad.rules /etc/modules-load.d/tessera.conf
udevadm control --reload-rules
udevadm trigger --subsystem-match=hidraw --action=change || true
udevadm trigger --subsystem-match=misc --sysname-match=uinput --action=change || true
echo "Tessera: access rules removed."
