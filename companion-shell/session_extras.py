# SPDX-License-Identifier: MIT
"""Optional session helpers; no settings writes, shell interpolation or clipboard files."""
import colorsys
import math
from cam16_hct import hct_from_rgb, solve_hct
from collections import Counter
from contextlib import ExitStack
import ctypes
import json
import os
from pathlib import Path
import re
import shutil
import select
import signal
import stat
import subprocess
import sys
import time
from urllib.parse import unquote, urlsplit
from portal_picker import pick_image
from clipboard_event import clipboard_event as _clipboard_event

PROFILES = ("power-saver", "balanced", "performance")


def emit(value):
    print(json.dumps(value, ensure_ascii=True), flush=True)


def command(args, timeout=5):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          text=True, encoding="utf-8", errors="replace", timeout=timeout,
                          env={**os.environ, "LC_ALL": "C"}).stdout


def parse_profiles(listing, active=None):
    names, marked = [], []
    for line in listing.splitlines():
        match = re.fullmatch(r"\s*(\*)?\s*([a-z][a-z0-9-]*):\s*", line)
        if not match:
            continue
        marker, name = match.groups()
        if marker:
            marked.append(name)
        if name in PROFILES and name not in names:
            names.append(name)
    if not names or len(marked) > 1:
        raise ValueError("Unrecognized power profile")
    if active is None:
        # Older or compatible providers without a selection marker need get.
        if not marked:
            return None
        active = marked[0]
    active = active.strip()
    if active not in names or (marked and active != marked[0]):
        raise ValueError("Unrecognized power profile")
    return {"profiles": [name for name in PROFILES if name in names], "active": active}


def power_status():
    if not shutil.which("powerprofilesctl"):
        return {"profiles": [], "active": ""}
    listing = command(["powerprofilesctl", "list"])
    # list already includes the active profile. Avoid a second process and
    # a separate observation unless the provider omits the marker.
    snapshot = parse_profiles(listing)
    if snapshot is not None:
        return snapshot
    return parse_profiles(listing, command(["powerprofilesctl", "get"]))


def set_power(name):
    if name not in power_status()["profiles"]:
        raise ValueError("Unavailable power profile")
    command(["powerprofilesctl", "set", name])
    current = power_status()
    if current["active"] != name:
        raise ValueError("Profile did not change")
    return current


def clipboard_event():
    # Preserve the original CLI and reuse the minimal worker's validation.
    _clipboard_event(emit)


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


def wait_clipboard(child, clock, deadline):
    # As in sleep_guard, wait on the owned child and a signal wakeup pipe.
    # The latter also covers the parent-death SIGTERM and the check/wait race.
    with ExitStack() as stack:
        try:
            child_fd = os.pidfd_open(child.pid)
            stack.callback(os.close, child_fd)
            reader, writer = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
            stack.callback(os.close, reader)
            stack.callback(os.close, writer)
            poller = select.poll()
            for fd in (child_fd, reader):
                poller.register(fd, select.POLLIN)
            previous_fd = signal.set_wakeup_fd(writer, warn_on_full_buffer=False)
            stack.callback(signal.set_wakeup_fd, previous_fd)
        except (AttributeError, OSError, ValueError):
            pass  # Older kernels/Python or a restricted pidfd syscall.
        else:
            timeout = None
            if deadline is not None:
                # A BOOTTIME timer includes suspend. Python before 3.13 or
                # restricted timerfd support uses a bounded poll instead.
                timeout = 500
                try:
                    timer = os.timerfd_create(time.CLOCK_BOOTTIME, flags=os.TFD_CLOEXEC)
                    stack.callback(os.close, timer)
                    os.timerfd_settime(timer, flags=os.TFD_TIMER_ABSTIME, initial=deadline)
                    poller.register(timer, select.POLLIN)
                    timeout = None
                except (AttributeError, OSError, ValueError):
                    pass
            while not stopping:
                if deadline is not None and clock() >= deadline:
                    emit({"expired": True})
                    return 0
                code = child.poll()
                if code is not None:
                    return code
                for fd, events in poller.poll(timeout):
                    if events & (select.POLLERR | select.POLLNVAL):
                        raise OSError("Clipboard wait descriptor failed")
                    if fd == reader:
                        try:
                            os.read(reader, 4096)
                        except BlockingIOError:
                            pass
            return 0
    while not stopping:
        if deadline is not None and clock() >= deadline:
            emit({"expired": True})
            return 0
        try:
            return child.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            pass
    return 0


def watch_clipboard(minutes=30):
    if minutes not in (0, 15, 30, 60):
        raise ValueError("Invalid recording duration")
    parent_guard()
    clock = lambda: time.clock_gettime(time.CLOCK_BOOTTIME)
    deadline = clock() + minutes * 60 if minutes else None
    child = None
    try:
        child = subprocess.Popen(
            ["wl-paste", "--type", "text", "--watch", sys.executable, "-B",
             str(Path(__file__).resolve().with_name("clipboard_event.py"))],
            stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        if not stopping:
            emit({"ready": True})
        return wait_clipboard(child, clock, deadline)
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


def wait_awake(bus, service, owner, clock, deadline):
    next_check = time.monotonic() + 5
    with ExitStack() as stack:
        poller = None
        try:
            reader, writer = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
            stack.callback(os.close, reader)
            stack.callback(os.close, writer)
            candidate = select.poll()
            candidate.register(reader, select.POLLIN)
            previous_fd = signal.set_wakeup_fd(writer, warn_on_full_buffer=False)
            stack.callback(signal.set_wakeup_fd, previous_fd)
            poller = candidate
        except (AttributeError, OSError, ValueError):
            stack.close()  # Keep the bounded polling fallback.
        timer_ready = False
        if poller is not None and deadline is not None:
            try:
                timer = os.timerfd_create(time.CLOCK_BOOTTIME, flags=os.TFD_CLOEXEC)
                stack.callback(os.close, timer)
                os.timerfd_settime(timer, flags=os.TFD_TIMER_ABSTIME, initial=deadline)
                poller.register(timer, select.POLLIN)
                timer_ready = True
            except (AttributeError, OSError, ValueError):
                pass  # Older Python or restricted timerfd; check every 250ms.
        while not stopping:
            if deadline is not None and clock() >= deadline:
                return True
            remaining = next_check - time.monotonic()
            if remaining <= 0:
                # Preserve the five-second unique-owner validation.
                if not bus.name_has_owner(service) or bus.get_name_owner(service) != owner:
                    return False
                next_check = time.monotonic() + 5
                continue
            if poller is None:
                time.sleep(0.25)
                continue
            timeout = math.ceil(remaining * 1000)
            if deadline is not None and not timer_ready:
                timeout = min(timeout, 250)
            for fd, events in poller.poll(timeout):
                if events & (select.POLLERR | select.POLLNVAL | select.POLLHUP):
                    raise OSError("Idle inhibition wait descriptor failed")
                if fd == reader:
                    try:
                        os.read(reader, 4096)
                    except BlockingIOError:
                        pass
        return False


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
    expired = False
    try:
        if not stopping:
            emit({"ready": True})
        # CLOCK_BOOTTIME includes time spent suspended on Linux.
        clock = lambda: time.clock_gettime(time.CLOCK_BOOTTIME)
        deadline = clock() + minutes * 60 if minutes else None
        expired = wait_awake(bus, service, owner, clock, deadline)
    finally:
        try:
            interface.UnInhibit(cookie, timeout=3)
        except dbus.DBusException:
            pass
    if expired and not stopping:
        emit({"expired": True})


def local_path(url):
    parsed = urlsplit(url)
    if parsed.scheme != "file" or parsed.netloc not in ("", "localhost") or parsed.query or parsed.fragment:
        raise ValueError("Only local files are supported")
    path = Path(unquote(parsed.path))
    if not path.is_absolute():
        raise ValueError("Absolute file required")
    return path


def relative_luminance(rgb):
    def linear(c):
        return c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4
    return sum(weight * linear(c) for weight, c in zip((.2126, .7152, .0722), rgb))


def pastel_pair(hue, saturation):
    saturation = min(.65, max(0, saturation))
    # Keep the tinted surface pastel but make the foreground usable even for
    # high-luminance yellow/green seeds. Quantize before checking contrast.
    def channels(lightness, sat):
        return tuple(round(c * 255) for c in colorsys.hls_to_rgb(hue, lightness, sat))

    def luminance(rgb):
        return relative_luminance(tuple(c / 255 for c in rgb))

    def hex_color(rgb):
        return "#" + "".join(f"{c:02X}" for c in rgb)

    tint = channels(.88, saturation * .72)
    lightness = .38
    accent = channels(lightness, saturation)
    while (luminance(tint) + .05) / (luminance(accent) + .05) < 4.5 and lightness > .05:
        lightness -= .015
        accent = channels(lightness, saturation)
    return {"accent": hex_color(accent), "tint": hex_color(tint)}


def hct_pair(hue, chroma):
    chroma = min(48., max(0., chroma))
    tint = solve_hct(hue, min(22., chroma * .55), 92.)
    def lum(rgb):
        return relative_luminance(tuple(value / 255 for value in rgb))
    def hex_color(rgb):
        return "#" + "".join(f"{value:02X}" for value in rgb)
    for tone in (40., 35., 30., 25.):
        accent = solve_hct(hue, chroma, tone)
        if (lum(tint) + .05) / (lum(accent) + .05) >= 4.5:
            return {"accent": hex_color(accent), "tint": hex_color(tint)}
    # Defensive contrast fallback (also covers malformed numeric inputs).
    return pastel_pair((hue % 360) / 360, min(.58, chroma / 80))


def palette_from_pixels(pixels):
    # Quantize identical pixels once, then score CAM16 hue/chroma and L*.
    # The image helper samples at most 64x64 pixels. No external packages
    # other than the existing optional image decoder are needed.
    histogram = Counter((r, g, b, a) for r, g, b, a in pixels if a >= 160)
    bins = Counter()
    vectors = {}
    neutral_weight = 0.
    # HCT depends on RGB only. Keep the RGBA iteration and individual alpha
    # weights unchanged so floating-point accumulation and ranking stay exact.
    converted = {}
    for (r, g, b, a), count in histogram.items():
        rgb = (r, g, b)
        if rgb not in converted:
            converted[rgb] = hct_from_rgb(rgb)
        hue, chroma, tone = converted[rgb]
        opacity = a / 255 * count
        if chroma < 8 or tone < 5 or tone > 97:
            neutral_weight += .1 * opacity
            continue
        family = int(hue / 15) % 24
        weight = opacity * (.1 + min(1., chroma / 80) * (1 - abs(2 * tone / 100 - 1)))
        bins[family] += weight
        x, y, c = vectors.get(family, (0., 0., 0.))
        angle = math.radians(hue)
        vectors[family] = (x + weight * math.cos(angle), y + weight * math.sin(angle), c + weight * chroma)
    if not bins:
        if not neutral_weight:
            raise ValueError("No visible pixels")
        neutral = hct_pair(0, 0)
        return {**neutral, "alternatives": [neutral], "method": "hct"}
    choices = []
    selected = []
    ranked = sorted(bins, key=lambda hue: (-bins[hue], hue))
    peak = bins[ranked[0]]
    for family in ranked:
        if bins[family] < peak * .12:
            break
        if any(min(abs(family - other), 24 - abs(family - other)) < 3 for other in selected):
            continue
        selected.append(family)
        x, y, chroma_sum = vectors[family]
        hue = math.degrees(math.atan2(y, x)) % 360
        choices.append(hct_pair(hue, chroma_sum / bins[family]))
        if len(choices) == 3:
            break
    if len(choices) < 3 and neutral_weight >= peak * .35:
        choices.append(hct_pair(0, 0))
    return {**choices[0], "alternatives": choices, "method": "hct"}

def _palette_stamp(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


def image_palette(path):
    from PIL import Image, ImageOps
    Image.MAX_IMAGE_PIXELS = 20_000_000
    # Preserve explicitly selected symlink targets, but pin the inode before
    # opening its contents so a device or FIFO cannot be opened for reading.
    pinned = os.open(path, os.O_PATH | os.O_CLOEXEC)
    try:
        info = os.fstat(pinned)
        if not stat.S_ISREG(info.st_mode) or info.st_size > 64 * 1024 * 1024:
            raise ValueError("Unsupported image file")
        stamp = _palette_stamp(info)
        descriptor = os.open(f"/proc/self/fd/{pinned}", os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(descriptor, "rb") as stream:
            if _palette_stamp(os.fstat(stream.fileno())) != stamp:
                raise ValueError("Image changed before decoding")
            with Image.open(stream, formats=["PNG", "JPEG", "WEBP", "BMP", "GIF"]) as source:
                if source.width * source.height > Image.MAX_IMAGE_PIXELS:
                    raise ValueError("Image too large")
                # Keep the bounded sample and JPEG decoder downsampling.
                source.thumbnail((64, 64))
                image = ImageOps.exif_transpose(source)
                result = palette_from_pixels(image.convert("RGBA").getdata())
            if (_palette_stamp(os.fstat(stream.fileno())) != stamp
                    or _palette_stamp(os.stat(path)) != stamp):
                raise ValueError("Image changed during palette extraction")
            return result
    finally:
        os.close(pinned)


def paste_key(key, issued_at):
    # The UI's two-second focus-return lease also bounds helper startup and
    # execution. Check elapsed boot time as well as the wall-clock envelope
    # once inside the helper, so a suspend during X11 validation cannot
    # revive an expired request.
    if not isinstance(issued_at, str) or not re.fullmatch(r"[1-9][0-9]{0,15}", issued_at):
        raise ValueError("Invalid paste lease")
    issued = int(issued_at)
    boot = time.clock_gettime_ns(time.CLOCK_BOOTTIME)
    wall = time.time_ns() // 1_000_000
    if not issued <= wall < issued + 2000:
        raise ValueError("Expired paste lease")
    boot_deadline = boot + (issued + 2000 - wall) * 1_000_000

    def remaining():
        wall = time.time_ns() // 1_000_000
        boot = time.clock_gettime_ns(time.CLOCK_BOOTTIME)
        if wall < issued or wall >= issued + 2000 or boot >= boot_deadline:
            raise ValueError("Expired paste lease")
        return min(1, (issued + 2000 - wall) / 1000, (boot_deadline - boot) / 1_000_000_000)
    # Only an explicit QML focus-return gate invokes this helper. No clipboard
    # content is passed on argv, no new input daemon or elevated rights.
    if os.environ.get("XDG_SESSION_TYPE", "").lower() == "x11":
        if not re.fullmatch(r"[0-9]+|0x[0-9a-fA-F]+", key):
            raise ValueError("Invalid X11 window")
        expected = int(key, 16 if key.startswith("0x") else 10)
        current = int(command(["xdotool", "getwindowfocus"], timeout=remaining()).strip())
        if expected != current:
            raise ValueError("Focus changed")
        command(["xdotool", "key", "--window", str(expected), "ctrl+v"], timeout=remaining())
    elif os.environ.get("WAYLAND_DISPLAY"):
        if not re.fullmatch(r"\{?[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}\}?", key):
            raise ValueError("Invalid Wayland window")
        # ydotool is optional and uses an already configured input service.
        # It cannot target a window atomically; the QML gate is fail-closed
        # on observed focus changes, but a compositor race remains possible.
        command(["ydotool", "key", "29:1", "47:1", "47:0", "29:0"], timeout=remaining())
    else:
        raise ValueError("No supported session")
    return {"sent": True}


def pick_palette_image():
    # Standalone uses the shared portal/Zenity picker; keep Plasma's
    # existing chooser and never retry a cancelled or failed selection.
    if os.environ.get("MARSHMALLOW_STANDALONE") == "1":
        return image_palette(pick_image("palette"))
    argv = ["kdialog", "--getopenfilename", str(Path.home()),
            "Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif)"]
    selected = command(argv, timeout=100).rstrip("\n")
    path = Path(selected)
    if not selected or not path.is_absolute():
        raise ValueError("No local image selected")
    return image_palette(path)


def main(args):
    if len(args) == 3 and args[0] == "paste-key":
        return paste_key(args[1], args[2])
    if args == ["power"]:
        return power_status()
    if len(args) == 2 and args[0] == "power-set":
        return set_power(args[1])
    if args == ["palette-pick"]:
        return pick_palette_image()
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
