#!/bin/sh
# Tessera one-time setup (run as root through pkexec by the app, or: sudo setup/grant-access.sh)
# Lets the logged-in desktop user:
#   * talk to the Logitech MX Keypad (USB 046d:c354) through hidraw
#   * create a virtual keyboard (/dev/uinput) to send shortcuts and type text
# "uaccess" means only the user sitting at this computer gets access, the same
# mechanism Steam and other game-controller software use.
set -e
RULE=/etc/udev/rules.d/70-tessera-mx-keypad.rules
cat > "$RULE" <<'RULES'
# Tessera: Logitech MX Keypad companion app
SUBSYSTEM=="hidraw", ATTRS{idVendor}=="046d", ATTRS{idProduct}=="c354", MODE="0660", TAG+="uaccess"
KERNEL=="uinput", SUBSYSTEM=="misc", MODE="0660", TAG+="uaccess", OPTIONS+="static_node=uinput"
RULES
chmod 644 "$RULE"
modprobe uinput 2>/dev/null || true
if ! grep -qs '^uinput' /etc/modules-load.d/tessera.conf; then
    echo uinput > /etc/modules-load.d/tessera.conf
fi
udevadm control --reload-rules
udevadm trigger --subsystem-match=hidraw --action=change || true
udevadm trigger --subsystem-match=misc --sysname-match=uinput --action=change || true
udevadm settle --timeout=5 || true
echo "Tessera: access granted."
