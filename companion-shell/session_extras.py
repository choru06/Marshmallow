# SPDX-License-Identifier: MIT
"""Optional session helpers; no settings writes, shell interpolation or clipboard files."""
import colorsys
from collections import Counter
import ctypes
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys
import time
from urllib.parse import unquote, urlsplit

PROFILES = ("power-saver", "balanced", "performance")
MAX_TEXT = 32768


def emit(value):
    print(json.dumps(value, ensure_ascii=True), flush=True)


def command(args, timeout=5):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          text=True, encoding="utf-8", errors="replace", timeout=timeout,
                          env={**os.environ, "LC_ALL": "C"}).stdout


def parse_profiles(listing, active):
    names = []
    for line in listing.splitlines():
        match = re.fullmatch(r"\s*\*?\s*(power-saver|balanced|performance):\s*", line)
        if match and match[1] not in names:
            names.append(match[1])
    active = active.strip()
    if active not in names:
        raise ValueError("Unrecognized power profile")
    return {"profiles": [name for name in PROFILES if name in names], "active": active}


def power_status():
    if not shutil.which("powerprofilesctl"):
        return {"profiles": [], "active": ""}
    return parse_profiles(command(["powerprofilesctl", "list"]), command(["powerprofilesctl", "get"]))


def set_power(name):
    if name not in power_status()["profiles"]:
        raise ValueError("Unavailable power profile")
    command(["powerprofilesctl", "set", name])
    current = power_status()
    if current["active"] != name:
        raise ValueError("Profile did not change")
    return current


def clipboard_event():
    # Fail closed for unknown, nil, clear and sensitive states. Not all apps
    # mark passwords as sensitive: the UI explicitly warns before recording.
    if os.environ.get("CLIPBOARD_STATE") != "data":
        return
    raw = sys.stdin.buffer.read(MAX_TEXT + 1)
    if not raw or len(raw) > MAX_TEXT or b"\x00" in raw:
        return
    try:
        value = raw.decode("utf-8")
    except UnicodeDecodeError:
        return
    if value.strip():
        emit({"text": value})


class StopRequested(BaseException):
    pass


stopping = False


def stop_requested(*_):
    global stopping
    stopping = True


def parent_guard():
    # Linux-only shell; do not leave a lease/watcher alive after a shell crash.
    parent = os.getppid()
    if parent <= 1:
        raise StopRequested()
    signal.signal(signal.SIGTERM, stop_requested)
    signal.signal(signal.SIGINT, stop_requested)
    if ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGTERM, 0, 0, 0) != 0:
        raise OSError("Cannot guard helper lifetime")
    if os.getppid() != parent:
        raise StopRequested()


def watch_clipboard(minutes=30):
    if minutes not in (0, 15, 30, 60):
        raise ValueError("Invalid recording duration")
    parent_guard()
    clock = lambda: time.clock_gettime(time.CLOCK_BOOTTIME)
    deadline = clock() + minutes * 60 if minutes else None
    child = None
    try:
        child = subprocess.Popen(
            ["wl-paste", "--type", "text", "--watch", sys.executable,
             str(Path(__file__).resolve()), "clipboard-event"],
            stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        if not stopping:
            emit({"ready": True})
        while not stopping:
            if deadline is not None and clock() >= deadline:
                emit({"expired": True})
                return 0
            try:
                return child.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                pass
        return 0
    finally:
        if child is not None:
            # Include a clipboard-event child still waiting for its input.
            try:
                os.killpg(child.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                child.wait(timeout=1)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                child.wait()


POWER_SERVICES = (
    ("org.freedesktop.UPower.PowerProfiles", "/org/freedesktop/UPower/PowerProfiles"),
    ("net.hadess.PowerProfiles", "/net/hadess/PowerProfiles"),
)


def power_signal_relevant(interface, changed, invalidated):
    return any(interface == name for name, _ in POWER_SERVICES) and any(
        field in changed or field in invalidated
        for field in ("ActiveProfile", "Profiles", "PerformanceDegraded", "PerformanceInhibited"))


def watch_power():
    """Forward only power-service changes while a control panel is open."""
    parent_guard()
    import dbus
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib
    DBusGMainLoop(set_as_default=True)
    bus = dbus.SystemBus()
    loop = GLib.MainLoop()
    pending = False

    def flush():
        nonlocal pending
        pending = False
        if not stopping:
            emit({"changed": True})
        return False

    def schedule():
        nonlocal pending
        if not pending and not stopping:
            pending = True
            GLib.timeout_add(100, flush)

    def properties(interface, changed, invalidated):
        if power_signal_relevant(interface, changed, invalidated):
            schedule()

    def owner_changed(name, old, new):
        schedule()

    for service, path in POWER_SERVICES:
        bus.add_signal_receiver(properties, signal_name="PropertiesChanged",
                                dbus_interface="org.freedesktop.DBus.Properties",
                                bus_name=service, path=path, arg0=service)
        bus.add_signal_receiver(owner_changed, signal_name="NameOwnerChanged",
                                dbus_interface="org.freedesktop.DBus",
                                bus_name="org.freedesktop.DBus",
                                path="/org/freedesktop/DBus", arg0=service)

    def check_stop():
        if stopping:
            loop.quit()
            return False
        return True

    GLib.timeout_add(250, check_stop)
    if not stopping:
        emit({"ready": True})
        loop.run()


def keep_awake(minutes):
    if minutes not in (0, 15, 30, 60):
        raise ValueError("Invalid lease duration")
    parent_guard()
    import dbus  # Optional Plasma/system python3-dbus, never installed automatically.
    bus = dbus.SessionBus()
    service = "org.freedesktop.ScreenSaver"
    owner = bus.get_name_owner(service)
    interface = dbus.Interface(bus.get_object(owner, "/ScreenSaver"),
                               service)
    cookie = interface.Inhibit("Marshmallow", "User requested screen idle inhibition", timeout=5)
    try:
        if not stopping:
            emit({"ready": True})
        next_check = time.monotonic() + 5
        # CLOCK_BOOTTIME includes time spent suspended on Linux.
        clock = lambda: time.clock_gettime(time.CLOCK_BOOTTIME)
        deadline = clock() + minutes * 60 if minutes else None
        while not stopping and (deadline is None or clock() < deadline):
            time.sleep(0.25)
            # Compare the unique bus owner; a restarted service has lost its lease.
            if time.monotonic() >= next_check:
                if not bus.name_has_owner(service) or bus.get_name_owner(service) != owner:
                    break
                next_check = time.monotonic() + 5
    finally:
        try:
            interface.UnInhibit(cookie, timeout=3)
        except dbus.DBusException:
            pass


def local_path(url):
    parsed = urlsplit(url)
    if parsed.scheme != "file" or parsed.netloc not in ("", "localhost") or parsed.query or parsed.fragment:
        raise ValueError("Only local files are supported")
    path = Path(unquote(parsed.path))
    if not path.is_absolute():
        raise ValueError("Absolute file required")
    return path


def palette_from_pixels(pixels):
    # Bounded histogram of hue/saturation/lightness, weighted toward colored
    # midtones; a neutral image still yields a neutral seed. Not CAM16/HCT.
    bins = Counter()
    for r, g, b, a in pixels:
        if a < 160:
            continue
        h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
        hue = int(h * 24) % 24 if s > .08 else 0
        key = (hue, int(s * 8), int(l * 8))
        weight = 0.1 + s * (1 - abs(2 * l - 1))
        bins[key] += weight
    if not bins:
        raise ValueError("No visible pixels")
    hbin, sbin, lbin = max(bins, key=bins.get)
    hue = (hbin + .5) / 24
    saturation = min(.65, (sbin + .5) / 8)
    if sbin == 0:
        saturation = 0

    def color(lightness, sat):
        return "#" + "".join(f"{round(c * 255):02X}" for c in colorsys.hls_to_rgb(hue, lightness, sat))

    return {"accent": color(.38, saturation), "tint": color(.88, saturation * .72)}


def image_palette(path):
    from PIL import Image, ImageOps
    Image.MAX_IMAGE_PIXELS = 20_000_000
    # Check the opened descriptor rather than a potentially replaced path.
    descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > 64 * 1024 * 1024:
            raise ValueError("Unsupported image file")
        with Image.open(stream, formats=["PNG", "JPEG", "WEBP", "BMP", "GIF"]) as source:
            if source.width * source.height > Image.MAX_IMAGE_PIXELS:
                raise ValueError("Image too large")
            image = ImageOps.exif_transpose(source)
            image.thumbnail((64, 64))
            return palette_from_pixels(image.convert("RGBA").getdata())


def main(args):
    if args == ["power"]:
        return power_status()
    if len(args) == 2 and args[0] == "power-set":
        return set_power(args[1])
    if args == ["palette-pick"]:
        selected = command(["kdialog", "--getopenfilename", str(Path.home()),
                            "Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif)"], timeout=100).rstrip("\n")
        if not selected:
            raise ValueError("No image selected")
        return image_palette(Path(selected))
    if len(args) == 2 and args[0] == "palette-file":
        return image_palette(local_path(args[1]))
    raise ValueError("Unknown command")


if __name__ == "__main__":
    try:
        args = sys.argv[1:]
        if args == ["clipboard-event"]:
            clipboard_event()
        elif len(args) == 2 and args[0] == "clipboard-watch":
            sys.exit(watch_clipboard(int(args[1])))
        elif args == ["power-watch"]:
            watch_power()
        elif len(args) == 2 and args[0] == "keep-awake":
            keep_awake(int(args[1]))
        else:
            emit({"ok": True, "value": main(args)})
    except StopRequested:
        sys.exit(0)
    except Exception:
        # Never echo file paths, clipboard content or subprocess output.
        emit({"ok": False, "error": "unavailable"})
        sys.exit(1)
