#!/usr/bin/env python3
"""Virtual touch, pen, keyboard, mouse and touchpad devices through /dev/uinput,
standard library only.

Creates the requested devices, waits until udev has tagged them, then runs
commands from --run and/or stdin and acknowledges each one on stdout as a JSON
line, so that a test can drive it through a pipe.

    uinput-devices.py [--run "CMD; CMD; ..."] [--hold] [--udev-timeout S] DEVICE...

DEVICE is KIND or KEY=KIND. KEY is the name commands use (default: KIND).
    touch        direct multitouch screen (INPUT_PROP_DIRECT, 10 slots, 320x200 mm)
    pen          pen tablet without a display (INPUT_PROP_POINTER, 216x135 mm)
    pen-display  pen display (the same axes, INPUT_PROP_DIRECT, 320x200 mm)
    keyboard     keyboard with the keys of a full-size board (codes 1 to 127)
    mouse        relative mouse with three buttons and a wheel
    touchpad     touchpad with two buttons (INPUT_PROP_POINTER, 5 slots, 100x60 mm)

Commands (coordinates and pressure are normalised, 0.0 to 1.0):
    KEY down SLOT X Y      touch: new contact in SLOT
    KEY move SLOT X Y      touch: move the contact in SLOT
    KEY up SLOT            touch: lift the contact in SLOT
    KEY in X Y             pen: tool enters proximity at X Y
    KEY down [PRESSURE]    pen: tip down (default pressure 0.5)
    KEY move X Y [PRESSURE]  pen: move, optionally changing the pressure
    KEY up                 pen: tip up
    KEY out                pen: tool leaves proximity
    KEY button N 0|1       pen: barrel button N (1 or 2) released/pressed
    KEY prime              pen: one proximity in/out cycle (see below)
    KEY key NAME 0|1       keyboard: release/press a key. NAME is the kernel's
                           name without KEY_ (a, 1, leftshift, rightbrace, f1)
                           or an evdev code in hex (0x1e)
    KEY rel DX DY          mouse: relative motion in device units
    KEY button NAME 0|1    mouse: release/press left, right or middle
    KEY wheel CLICKS       mouse: wheel clicks, positive away from the user
    KEY stroke N DX DY     touchpad: N fingers (1 to 4) land together, move by
                           DX DY (fractions of the pad's width and height, right
                           and down positive) and lift together
    sleep SECONDS
    quit

Output: one JSON object per line. {"event":"created",...} per device with the
device node and axis ranges, {"event":"udev",...} with the udev properties and
the time udev took, {"event":"ready"}, then {"event":"ok","cmd":...} or
{"event":"error",...} per command.

Things a test has to know:
  * A device is usable by libinput only after udev processed it; wait for the
    "ready" line (the helper polls /run/udev/data) and then for the compositor
    to announce the device.
  * libinput decides the pen tip state from ABS_PRESSURE when the axis exists,
    so "down" sends pressure together with BTN_TOUCH.
  * Until libinput has seen one real proximity-out from a tablet it forces a
    proximity-out after 50 ms without events. "prime" does one in/out cycle so
    that later pauses inside a stroke do not produce an extra out/in pair.
  * The keyboard and the mouse send exactly what a command says: there is no
    key repeat (the device has no EV_REP) and no acceleration in the helper.
    A key or button that is already in the requested state is an error, since
    the kernel would drop the event and nothing would arrive.
  * Destroying a device (quit, or the end of stdin) while a key is down makes
    the kernel release that key first, as for an unplugged keyboard.
  * libinput reads a touchpad's motion from the timing of its frames, so
    "stroke" paces them itself: all fingers land in one frame, 24 frames of
    motion follow 10 ms apart, and all fingers lift in one frame. The fingers
    lie side by side, 12 mm apart, and the stroke is placed so that it starts
    and ends away from the pad's edges. One finger moves the pointer, two
    scroll, three and four are a swipe. The helper refuses a touchpad that
    udev did not tag as one (ID_INPUT_TOUCHPAD).
"""
import argparse
import fcntl
import glob
import json
import os
import struct
import sys
import time

EV_SYN, EV_KEY, EV_REL, EV_ABS = 0x00, 0x01, 0x02, 0x03
SYN_REPORT = 0
REL_X, REL_Y, REL_WHEEL = 0x00, 0x01, 0x08
BTN_LEFT, BTN_RIGHT, BTN_MIDDLE = 0x110, 0x111, 0x112
BTN_TOOL_PEN, BTN_TOOL_RUBBER = 0x140, 0x141
BTN_TOOL_FINGER, BTN_TOOL_DOUBLETAP, BTN_TOOL_TRIPLETAP, BTN_TOOL_QUADTAP = 0x145, 0x14D, 0x14E, 0x14F
BTN_TOUCH, BTN_STYLUS, BTN_STYLUS2 = 0x14A, 0x14B, 0x14C
ABS_X, ABS_Y, ABS_PRESSURE = 0x00, 0x01, 0x18
ABS_MT_SLOT, ABS_MT_POSITION_X, ABS_MT_POSITION_Y, ABS_MT_TRACKING_ID = 0x2F, 0x35, 0x36, 0x39
INPUT_PROP_POINTER, INPUT_PROP_DIRECT = 0x00, 0x01
BUS_USB = 0x03


def _ioc(direction, number, size):
    return (direction << 30) | (size << 16) | (ord("U") << 8) | number


UI_DEV_CREATE = _ioc(0, 1, 0)
UI_DEV_DESTROY = _ioc(0, 2, 0)
UI_DEV_SETUP = _ioc(1, 3, 92)  # struct uinput_setup
UI_ABS_SETUP = _ioc(1, 4, 28)  # struct uinput_abs_setup
UI_SET_EVBIT = _ioc(1, 100, 4)
UI_SET_KEYBIT = _ioc(1, 101, 4)
UI_SET_RELBIT = _ioc(1, 102, 4)
UI_SET_ABSBIT = _ioc(1, 103, 4)
UI_SET_PROPBIT = _ioc(1, 110, 4)
UI_GET_SYSNAME_64 = _ioc(2, 44, 64)

# kind -> (name, product id, property or None, keys, {axis: (min, max, resolution)})
KINDS = {
    "touch": (
        "Marshmallow Test Touchscreen", 0x7001, INPUT_PROP_DIRECT, [BTN_TOUCH],
        {
            ABS_X: (0, 3839, 12), ABS_Y: (0, 2399, 12),
            ABS_MT_SLOT: (0, 9, 0), ABS_MT_TRACKING_ID: (0, 65535, 0),
            ABS_MT_POSITION_X: (0, 3839, 12), ABS_MT_POSITION_Y: (0, 2399, 12),
        },
    ),
    "pen": (
        "Marshmallow Test Pen Tablet", 0x7002, INPUT_PROP_POINTER,
        [BTN_TOOL_PEN, BTN_TOOL_RUBBER, BTN_TOUCH, BTN_STYLUS, BTN_STYLUS2],
        {ABS_X: (0, 21599, 100), ABS_Y: (0, 13499, 100), ABS_PRESSURE: (0, 4095, 0)},
    ),
    "pen-display": (
        "Marshmallow Test Pen Display", 0x7003, INPUT_PROP_DIRECT,
        [BTN_TOOL_PEN, BTN_TOOL_RUBBER, BTN_TOUCH, BTN_STYLUS, BTN_STYLUS2],
        {ABS_X: (0, 31999, 100), ABS_Y: (0, 19999, 100), ABS_PRESSURE: (0, 4095, 0)},
    ),
    # KEY_ESC to KEY_COMPOSE. udev tags a device as a keyboard only when it
    # has every key from 1 to 31.
    "keyboard": ("Marshmallow Test Keyboard", 0x7004, None, list(range(1, 128)), {}),
    # A middle button keeps libinput from emulating one, which would delay
    # left and right presses.
    "mouse": ("Marshmallow Test Mouse", 0x7005, None, [BTN_LEFT, BTN_RIGHT, BTN_MIDDLE], {}),
    # 40 units per mm. BTN_TOOL_FINGER on a device that is not direct is what
    # makes udev tag it as a touchpad.
    "touchpad": (
        "Marshmallow Test Touchpad", 0x7006, INPUT_PROP_POINTER,
        [BTN_LEFT, BTN_RIGHT, BTN_TOUCH, BTN_TOOL_FINGER, BTN_TOOL_DOUBLETAP, BTN_TOOL_TRIPLETAP,
         BTN_TOOL_QUADTAP],
        {
            ABS_X: (0, 3999, 40), ABS_Y: (0, 2399, 40),
            ABS_MT_SLOT: (0, 4, 0), ABS_MT_TRACKING_ID: (0, 65535, 0),
            ABS_MT_POSITION_X: (0, 3999, 40), ABS_MT_POSITION_Y: (0, 2399, 40),
        },
    ),
}
# kind -> the udev tag the device must get before it is used
REQUIRED_TAG = {"touchpad": "ID_INPUT_TOUCHPAD"}
# The tool button that says how many fingers are on a touchpad.
FINGER_TOOLS = {1: BTN_TOOL_FINGER, 2: BTN_TOOL_DOUBLETAP, 3: BTN_TOOL_TRIPLETAP, 4: BTN_TOOL_QUADTAP}
STROKE_FRAMES, STROKE_FRAME_SECONDS, FINGER_SPACING = 24, 0.010, 0.12
# kind -> relative axes
RELATIVE = {"mouse": [REL_X, REL_Y, REL_WHEEL]}

# Kernel key names without the KEY_ prefix -> evdev code.
KEY_NAMES = {
    "esc": 1, "minus": 12, "equal": 13, "backspace": 14, "tab": 15, "leftbrace": 26,
    "rightbrace": 27, "enter": 28, "leftctrl": 29, "semicolon": 39, "apostrophe": 40,
    "grave": 41, "leftshift": 42, "backslash": 43, "comma": 51, "dot": 52, "slash": 53,
    "rightshift": 54, "leftalt": 56, "space": 57, "capslock": 58, "f11": 87, "f12": 88,
    "rightctrl": 97, "rightalt": 100, "home": 102, "up": 103, "pageup": 104, "left": 105,
    "right": 106, "end": 107, "down": 108, "pagedown": 109, "insert": 110, "delete": 111,
    "leftmeta": 125, "rightmeta": 126, "compose": 127,
}
KEY_NAMES.update({name: 2 + index for index, name in enumerate("1234567890")})
KEY_NAMES.update({"f%d" % number: 58 + number for number in range(1, 11)})
for _first, _row in ((16, "qwertyuiop"), (30, "asdfghjkl"), (44, "zxcvbnm")):
    KEY_NAMES.update({name: _first + index for index, name in enumerate(_row)})
BUTTON_NAMES = {"left": BTN_LEFT, "right": BTN_RIGHT, "middle": BTN_MIDDLE}


def say(**fields):
    print(json.dumps(fields), flush=True)


class Device:
    def __init__(self, key, kind):
        self.key, self.kind = key, kind
        self.name, product, prop, keys, self.axes = KINDS[kind]
        self.contacts = {}  # slot -> tracking id (touch)
        self.next_tracking_id = 1
        self.pointer_slot = None  # contact mirrored on ABS_X/ABS_Y
        self.down = set()  # keys and buttons held (keyboard, mouse)
        relative = RELATIVE.get(kind, [])
        path = "/dev/uinput" if os.path.exists("/dev/uinput") else "/dev/input/uinput"
        self.fd = os.open(path, os.O_WRONLY | os.O_NONBLOCK)
        event_types = [EV_SYN, EV_KEY]
        if self.axes:
            event_types.append(EV_ABS)
        if relative:
            event_types.append(EV_REL)
        for ev in event_types:
            fcntl.ioctl(self.fd, UI_SET_EVBIT, ev)
        for code in keys:
            fcntl.ioctl(self.fd, UI_SET_KEYBIT, code)
        for code in relative:
            fcntl.ioctl(self.fd, UI_SET_RELBIT, code)
        if prop is not None:
            fcntl.ioctl(self.fd, UI_SET_PROPBIT, prop)
        fcntl.ioctl(self.fd, UI_DEV_SETUP,
                    struct.pack("HHHH80sI", BUS_USB, 0x1209, product, 1, self.name.encode(), 0))
        for code, (low, high, resolution) in self.axes.items():
            fcntl.ioctl(self.fd, UI_SET_ABSBIT, code)
            fcntl.ioctl(self.fd, UI_ABS_SETUP,
                        struct.pack("HHiiiiii", code, 0, 0, low, high, 0, 0, resolution))
        self.created = time.monotonic()
        fcntl.ioctl(self.fd, UI_DEV_CREATE)
        sysname = bytearray(64)
        fcntl.ioctl(self.fd, UI_GET_SYSNAME_64, sysname)
        self.sysname = sysname.split(b"\0", 1)[0].decode()
        self.syspath = "/sys/devices/virtual/input/" + self.sysname
        self.event_name = self.devnode = self.devnum = None

    def find_event_node(self, deadline):
        while time.monotonic() < deadline:
            nodes = glob.glob(self.syspath + "/event*")
            if nodes:
                self.event_name = os.path.basename(nodes[0])
                self.devnode = "/dev/input/" + self.event_name
                with open(nodes[0] + "/dev") as handle:
                    self.devnum = handle.read().strip()
                if os.path.exists(self.devnode):
                    return True
            time.sleep(0.002)
        return False

    def udev_properties(self):
        """ID_INPUT*, ID_INTEGRATION and LIBINPUT_* properties udev stored for the
        event node, or None while udev has not processed it."""
        try:
            with open("/run/udev/data/c" + self.devnum) as handle:
                lines = handle.read().splitlines()
        except OSError:
            return None
        found = dict(line[2:].split("=", 1) for line in lines
                     if line.startswith(("E:ID_INPUT", "E:ID_INTEGRATION", "E:LIBINPUT_")))
        return found if found.get("ID_INPUT") == "1" else None

    def describe(self):
        return {
            "event": "created", "key": self.key, "kind": self.kind, "name": self.name,
            "sysname": self.sysname, "devnode": self.devnode,
            "abs": {format(code, "#04x"): list(limits) for code, limits in self.axes.items()},
            "node_ms": round((time.monotonic() - self.created) * 1000, 1),
            "created_monotonic": round(self.created, 4),
        }

    def emit(self, events):
        data = b"".join(struct.pack("llHHi", 0, 0, kind, code, value) for kind, code, value in events)
        os.write(self.fd, data + struct.pack("llHHi", 0, 0, EV_SYN, SYN_REPORT, 0))

    def scale(self, axis, value):
        low, high, _ = self.axes[axis]
        value = float(value)
        if not 0.0 <= value <= 1.0:
            raise ValueError("coordinate outside 0..1: %r" % value)
        return low + round(value * (high - low))

    def command(self, action, args):
        handlers = {"touch": self.touch, "keyboard": self.keyboard, "mouse": self.mouse,
                    "touchpad": self.touchpad}
        handlers.get(self.kind, self.pen)(action, args)

    def touch(self, action, args):
        slot = int(args[0])
        if not 0 <= slot <= self.axes[ABS_MT_SLOT][1]:
            raise ValueError("no such slot: %d" % slot)
        events = [(EV_ABS, ABS_MT_SLOT, slot)]
        if action in ("down", "move"):
            x = self.scale(ABS_MT_POSITION_X, args[1])
            y = self.scale(ABS_MT_POSITION_Y, args[2])
            if action == "down":
                if slot in self.contacts:
                    raise ValueError("slot %d is already down" % slot)
                self.contacts[slot] = self.next_tracking_id
                events.append((EV_ABS, ABS_MT_TRACKING_ID, self.next_tracking_id))
                self.next_tracking_id = self.next_tracking_id % 65535 + 1
                if self.pointer_slot is None:
                    self.pointer_slot = slot
                    events.append((EV_KEY, BTN_TOUCH, 1))
            elif slot not in self.contacts:
                raise ValueError("slot %d is not down" % slot)
            events += [(EV_ABS, ABS_MT_POSITION_X, x), (EV_ABS, ABS_MT_POSITION_Y, y)]
            if self.pointer_slot == slot:
                events += [(EV_ABS, ABS_X, x), (EV_ABS, ABS_Y, y)]
        elif action == "up":
            if slot not in self.contacts:
                raise ValueError("slot %d is not down" % slot)
            del self.contacts[slot]
            events.append((EV_ABS, ABS_MT_TRACKING_ID, -1))
            if self.pointer_slot == slot:
                self.pointer_slot = None
            if not self.contacts:
                events.append((EV_KEY, BTN_TOUCH, 0))
        else:
            raise ValueError("unknown touch action: " + action)
        self.emit(events)

    def pen(self, action, args):
        if action == "in":
            self.emit([(EV_ABS, ABS_X, self.scale(ABS_X, args[0])),
                       (EV_ABS, ABS_Y, self.scale(ABS_Y, args[1])),
                       (EV_ABS, ABS_PRESSURE, 0), (EV_KEY, BTN_TOOL_PEN, 1)])
        elif action == "down":
            pressure = self.scale(ABS_PRESSURE, args[0] if args else 0.5)
            self.emit([(EV_ABS, ABS_PRESSURE, pressure), (EV_KEY, BTN_TOUCH, 1)])
        elif action == "move":
            events = [(EV_ABS, ABS_X, self.scale(ABS_X, args[0])),
                      (EV_ABS, ABS_Y, self.scale(ABS_Y, args[1]))]
            if len(args) > 2:
                events.append((EV_ABS, ABS_PRESSURE, self.scale(ABS_PRESSURE, args[2])))
            self.emit(events)
        elif action == "up":
            self.emit([(EV_ABS, ABS_PRESSURE, 0), (EV_KEY, BTN_TOUCH, 0)])
        elif action == "out":
            self.emit([(EV_KEY, BTN_TOOL_PEN, 0)])
        elif action == "button":
            code = {"1": BTN_STYLUS, "2": BTN_STYLUS2}[args[0]]
            self.emit([(EV_KEY, code, int(args[1]))])
        elif action == "prime":
            self.pen("in", ["0.5", "0.5"])
            time.sleep(0.02)
            self.pen("out", [])
            time.sleep(0.02)
        else:
            raise ValueError("unknown pen action: " + action)

    def switch(self, code, value):
        """One key or button edge. The kernel drops an event that does not
        change the state, so asking for one is an error."""
        if value not in ("0", "1"):
            raise ValueError("state must be 0 or 1: %r" % value)
        if (value == "1") == (code in self.down):
            raise ValueError("code %d is already %s" % (code, "down" if value == "1" else "up"))
        self.down.symmetric_difference_update({code})
        self.emit([(EV_KEY, code, int(value))])

    def keyboard(self, action, args):
        if action != "key":
            raise ValueError("unknown keyboard action: " + action)
        name = args[0].lower()
        code = int(name, 16) if name.startswith("0x") else KEY_NAMES[name]
        if not 1 <= code <= 127:
            raise ValueError("the keyboard has no key %d" % code)
        self.switch(code, args[1])

    def mouse(self, action, args):
        if action == "rel":
            dx, dy = int(args[0]), int(args[1])
            if dx == 0 and dy == 0:
                raise ValueError("no motion")
            self.emit([(EV_REL, axis, value) for axis, value in ((REL_X, dx), (REL_Y, dy)) if value])
        elif action == "button":
            self.switch(BUTTON_NAMES[args[0]], args[1])
        elif action == "wheel":
            clicks = int(args[0])
            if clicks == 0:
                raise ValueError("no wheel motion")
            self.emit([(EV_REL, REL_WHEEL, clicks)])
        else:
            raise ValueError("unknown mouse action: " + action)

    def touchpad(self, action, args):
        if action != "stroke":
            raise ValueError("unknown touchpad action: " + action)
        fingers, dx, dy = int(args[0]), float(args[1]), float(args[2])
        if fingers not in FINGER_TOOLS:
            raise ValueError("a stroke takes 1 to 4 fingers: %d" % fingers)
        if dx == 0 and dy == 0:
            raise ValueError("no motion")
        # The middle of the hand starts so that the stroke is centred on the
        # pad; the fingers lie side by side around it.
        offsets = [(index - (fingers - 1) / 2) * FINGER_SPACING for index in range(fingers)]
        start_x, start_y = 0.5 - dx / 2, 0.5 - dy / 2
        for x in (start_x + offsets[0], start_x + offsets[-1] + dx, start_x + offsets[0] + dx,
                  start_x + offsets[-1]):
            if not 0.1 <= x <= 0.9:
                raise ValueError("the stroke leaves the middle of the pad: x %.2f" % x)
        for y in (start_y, start_y + dy):
            if not 0.1 <= y <= 0.9:
                raise ValueError("the stroke leaves the middle of the pad: y %.2f" % y)

        def positions(progress):
            events = []
            for slot, offset in enumerate(offsets):
                x = self.scale(ABS_MT_POSITION_X, start_x + offset + dx * progress)
                y = self.scale(ABS_MT_POSITION_Y, start_y + dy * progress)
                events += [(EV_ABS, ABS_MT_SLOT, slot), (EV_ABS, ABS_MT_POSITION_X, x),
                           (EV_ABS, ABS_MT_POSITION_Y, y)]
                if slot == 0:
                    events += [(EV_ABS, ABS_X, x), (EV_ABS, ABS_Y, y)]
            return events

        landing = []
        for slot in range(fingers):
            landing += [(EV_ABS, ABS_MT_SLOT, slot), (EV_ABS, ABS_MT_TRACKING_ID, self.next_tracking_id)]
            self.next_tracking_id = self.next_tracking_id % 65535 + 1
        self.emit(landing + positions(0.0) + [(EV_KEY, BTN_TOUCH, 1), (EV_KEY, FINGER_TOOLS[fingers], 1)])
        for frame in range(1, STROKE_FRAMES + 1):
            time.sleep(STROKE_FRAME_SECONDS)
            self.emit(positions(frame / STROKE_FRAMES))
        time.sleep(STROKE_FRAME_SECONDS)
        lifting = []
        for slot in range(fingers):
            lifting += [(EV_ABS, ABS_MT_SLOT, slot), (EV_ABS, ABS_MT_TRACKING_ID, -1)]
        self.emit(lifting + [(EV_KEY, BTN_TOUCH, 0), (EV_KEY, FINGER_TOOLS[fingers], 0)])

    def destroy(self):
        try:
            fcntl.ioctl(self.fd, UI_DEV_DESTROY)
        finally:
            os.close(self.fd)


def run_command(devices, line):
    """Returns False for quit."""
    words = line.split()
    if not words or words[0].startswith("#"):
        return True
    if words[0] == "quit":
        return False
    try:
        if words[0] == "sleep":
            time.sleep(float(words[1]))
        else:
            devices[words[0]].command(words[1], words[2:])
        say(event="ok", cmd=line, monotonic=round(time.monotonic(), 4))
    except (KeyError, IndexError, ValueError, OSError) as error:
        say(event="error", cmd=line, error="%s: %s" % (type(error).__name__, error))
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("devices", nargs="+", metavar="DEVICE", help="KIND or KEY=KIND")
    parser.add_argument("--run", default="", help="commands separated by ';', run before stdin")
    parser.add_argument("--hold", action="store_true", help="after --run, keep reading commands from stdin")
    parser.add_argument("--udev-timeout", type=float, default=5.0,
                        help="seconds to wait for udev to tag each device (0: do not wait)")
    options = parser.parse_args()

    specs = {}
    for spec in options.devices:
        key, _, kind = spec.rpartition("=")
        if kind not in KINDS:
            parser.error("unknown device kind %r (one of %s)" % (kind, ", ".join(KINDS)))
        key = key or kind
        if key in specs or key in ("sleep", "quit"):
            parser.error("device key %r is taken" % key)
        specs[key] = kind
    devices = {}
    try:
        for key, kind in specs.items():
            devices[key] = Device(key, kind)
        for device in devices.values():
            if not device.find_event_node(device.created + 5.0):
                say(event="error", key=device.key, error="no event node under " + device.syspath)
                return 1
            say(**device.describe())
        for device in devices.values():
            properties = None
            deadline = device.created + options.udev_timeout
            while options.udev_timeout > 0:
                properties = device.udev_properties()
                if properties is not None or time.monotonic() >= deadline:
                    break
                time.sleep(0.002)
            if options.udev_timeout > 0:
                say(event="udev", key=device.key, tagged=properties is not None, properties=properties or {},
                    udev_ms=round((time.monotonic() - device.created) * 1000, 1))
                required = REQUIRED_TAG.get(device.kind)
                if required and (properties or {}).get(required) != "1":
                    say(event="error", key=device.key, error="udev did not tag the device with " + required)
                    return 1
        say(event="ready", monotonic=round(time.monotonic(), 4))
        alive = True
        for line in options.run.split(";"):
            alive = alive and run_command(devices, line.strip())
        if alive and (options.hold or not options.run):
            for line in sys.stdin:
                if not run_command(devices, line.strip()):
                    break
    finally:
        for device in devices.values():
            device.destroy()
    return 0


if __name__ == "__main__":
    sys.exit(main())
