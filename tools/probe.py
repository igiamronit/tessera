#!/usr/bin/env python3
"""Read-only HID++ 2.0 probe for the Logitech MX Keypad (046d:c354).

Asks the keypad which HID++ features it supports, its name, firmware,
and (if present) its list of programmable keys. Changes no settings.
Optionally listens to raw key reports so we can see what each key sends.

    sudo python3 -I tools/probe.py            # feature list
    sudo python3 -I tools/probe.py --listen   # + 20 s of raw key reports
"""
import glob, os, select, sys, time

VID, PID = 0x046D, 0xC354
LONG = 0x11          # HID++ long report: 1 id + 19 bytes
DEV = 0xFF           # device index for a directly attached (USB) device
SWID = 0x0A

KNOWN = {
    0x0000: "Root", 0x0001: "FeatureSet", 0x0002: "FeatureInfo",
    0x0003: "DeviceFwVersion", 0x0004: "DeviceUnitId", 0x0005: "DeviceName",
    0x0006: "DeviceGroups", 0x0007: "DeviceFriendlyName", 0x0008: "KeepAlive",
    0x0020: "ConfigChange", 0x0021: "UniqueRandomId", 0x0080: "Ping?",
    0x00C2: "DfuControl", 0x00C3: "DfuControlSigned", 0x00D0: "Dfu",
    0x1000: "BatteryStatus", 0x1004: "UnifiedBattery", 0x1010: "ChargingControl",
    0x1300: "LedControl", 0x1801: "ManufacturingMode", 0x1802: "DeviceReset",
    0x1803: "GpioAccess", 0x1805: "OobState", 0x1806: "ConfigurableDeviceProps",
    0x1814: "ChangeHost", 0x1815: "HostsInfo", 0x1981: "Backlight",
    0x1982: "Backlight2", 0x1983: "Backlight3", 0x1990: "IlluminationLight",
    0x1A00: "PresenterControl", 0x1B00: "ReprogControls", 0x1B04: "ReprogControlsV4",
    0x1B05: "ReprogControlsV5?", 0x1BC0: "PersistentRemappableAction",
    0x1C00: "PersistentRemappableAction?", 0x1D4B: "WirelessDeviceStatus",
    0x1DF3: "EquadDjDebug", 0x1E00: "EnableHiddenFeatures",
    0x1E02: "ManageDeactivatableFeatures", 0x1E22: "SpiDirectAccess",
    0x1EB0: "TdeAccess", 0x1F1F: "FirmwareProperties", 0x1F20: "AdcMeasurement",
    0x40A0: "FnInversion", 0x40A2: "NewFnInversion", 0x40A3: "FnInversionHotkey",
    0x4100: "Encryption", 0x4220: "LockKeyState", 0x4301: "SolarDashboard",
    0x4520: "KeyboardLayout", 0x4521: "DisableKeys", 0x4522: "DisableKeysByUsage",
    0x4530: "DualPlatform", 0x4531: "MultiPlatform", 0x4540: "KeyboardLayout2",
    0x4600: "Crown", 0x8010: "GKey", 0x8020: "MKey", 0x8030: "MR",
    0x8040: "BrightnessControl", 0x8060: "ReportRate", 0x8061: "ExtReportRate",
    0x8070: "ColorLedEffects", 0x8071: "RgbEffects", 0x8080: "PerKeyLighting",
    0x8081: "PerKeyLightingV2", 0x8090: "ModeStatus", 0x8100: "OnboardProfiles",
    0x8110: "MouseButtonSpy",
}


def find_hidraw():
    for d in glob.glob("/sys/class/hidraw/hidraw*"):
        ue = open(os.path.join(d, "device/uevent")).read()
        if f"{VID:08X}:{PID:08X}" in ue.upper():
            return "/dev/" + os.path.basename(d)
    sys.exit("MX Keypad not found. Is it plugged in?")


class Dev:
    def __init__(self, path):
        self.fd = os.open(path, os.O_RDWR)

    def read(self, timeout):
        r, _, _ = select.select([self.fd], [], [], timeout)
        return os.read(self.fd, 4096) if r else None

    def call(self, feat_idx, func, *params, timeout=1.0):
        msg = bytes([LONG, DEV, feat_idx, (func << 4) | SWID, *params])
        os.write(self.fd, msg.ljust(20, b"\0"))
        end = time.time() + timeout
        while time.time() < end:
            r = self.read(end - time.time())
            if not r or r[0] != LONG:
                continue
            if r[2] == 0xFF and r[3] == feat_idx and r[4] == (func << 4) | SWID:
                raise RuntimeError(f"HID++ error 0x{r[5]:02x}")
            if r[2] == feat_idx and r[3] == (func << 4) | SWID:
                return r[4:]
        raise TimeoutError("no reply")


def main():
    path = find_hidraw()
    print(f"Device: {path}")
    d = Dev(path)

    ver = d.call(0x00, 1)  # Root.getProtocolVersion
    print(f"HID++ protocol {ver[0]}.{ver[1]}")

    def idx_of(fid):
        r = d.call(0x00, 0, fid >> 8, fid & 0xFF)
        return r[0] or None

    fs = idx_of(0x0001)
    count = d.call(fs, 0)[0]
    feats = {}
    print(f"\n{count + 1} features:")
    print("  idx  id      ver  flags  name")
    for i in range(count + 1):
        r = d.call(fs, 1, i)
        fid, flags, ver = (r[0] << 8) | r[1], r[2], r[3]
        feats[fid] = i
        tag = []
        if flags & 0x80: tag.append("obsolete")
        if flags & 0x40: tag.append("hidden")
        if flags & 0x20: tag.append("engineering")
        name = KNOWN.get(fid, "*** unknown / new ***")
        print(f"  {i:3d}  0x{fid:04X}  v{ver:<2d} {','.join(tag) or '-':12s} {name}")

    if 0x0005 in feats:
        n = feats[0x0005]
        length = d.call(n, 0)[0]
        name = b""
        while len(name) < length:
            name += d.call(n, 1, len(name)).rstrip(b"\0")[: length - len(name)]
        print(f"\nName: {name.decode(errors='replace')}")

    if 0x0003 in feats:
        n = feats[0x0003]
        r = d.call(n, 0)
        print(f"Firmware entities: {r[0]}")
        for e in range(r[0]):
            f = d.call(n, 1, e)
            kind = {0: "main", 1: "bootloader", 2: "hardware"}.get(f[0], f"type{f[0]}")
            pfx = f[1:4].decode(errors="replace").strip("\0")
            print(f"  {kind:10s} {pfx} {f[4]:02x}.{f[5]:02x} build {f[6]:02x}{f[7]:02x}")

    for rc in (0x1B04, 0x1B05, 0x1B00):
        if rc in feats:
            n = feats[rc]
            cnt = d.call(n, 0)[0]
            print(f"\nProgrammable controls (0x{rc:04X}): {cnt}")
            for i in range(cnt):
                r = d.call(n, 1, i)
                cid, tid = (r[0] << 8) | r[1], (r[2] << 8) | r[3]
                print(f"  #{i:2d} cid=0x{cid:04X} task=0x{tid:04X} flags=0x{r[4]:02x} "
                      f"pos={r[5]} group={r[6]} gmask=0x{r[7]:02x} flags2=0x{r[8]:02x}")
            break

    if "--listen" in sys.argv:
        print("\nListening 20 s. Press each key once, left-to-right, top-to-bottom,"
              " then the page buttons...")
        end = time.time() + 20
        while time.time() < end:
            r = d.read(end - time.time())
            if r:
                print(f"  id=0x{r[0]:02x} len={len(r):4d}  {r[:24].hex(' ')}")
    print("\nDone. Nothing on the keypad was changed.")


if __name__ == "__main__":
    main()
