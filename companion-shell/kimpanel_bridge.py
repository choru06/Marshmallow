# SPDX-License-Identifier: MIT
"""Opt-in Fcitx5 Kimpanel frontend, using the documented session-bus protocol.

No Fcitx configuration edits, replacement/queue of an existing panel, or
persistent candidate text. The name is released when this connection closes.
"""
from contextlib import contextmanager, ExitStack
from itertools import islice
import json
import os
import re
import signal
import sys
import time
import unicodedata

import session_extras as lifecycle

PANEL = "org.kde.impanel"
PANEL2 = "org.kde.impanel2"
PANEL_PATH = "/org/kde/impanel"
INPUT = "org.kde.kimpanel.inputmethod"
INPUT_PATH = "/kimpanel"
FCITX = "org.fcitx.Fcitx5"
MAX_CANDIDATES = 32
MAX_COMMAND_BYTES = 8192


class CommandLines:
    """Bound one logical line, not a read chunk or its trailing fragment."""

    def __init__(self):
        self.buffer = bytearray()
        self.discarding = False

    def feed(self, chunk):
        # Once a line overflows, no suffix can become a new command.
        # Resume only after its delimiter, even across separate reads.
        start = 0
        while start < len(chunk):
            end = chunk.find(b"\n", start)
            complete = end != -1
            if not complete:
                end = len(chunk)
            part = chunk[start:end]
            if not self.discarding:
                if len(self.buffer) + len(part) > MAX_COMMAND_BYTES:
                    self.buffer.clear()
                    self.discarding = True
                else:
                    self.buffer.extend(part)
            if complete:
                if not self.discarding:
                    yield bytes(self.buffer)
                self.buffer.clear()
                self.discarding = False
            start = end + 1



def hangul_type(char):
    code = ord(char)
    if 0x1100 <= code <= 0x115F or 0xA960 <= code <= 0xA97C:
        return "L"
    if 0x1160 <= code <= 0x11A7 or 0xD7B0 <= code <= 0xD7C6:
        return "V"
    if 0x11A8 <= code <= 0x11FF or 0xD7CB <= code <= 0xD7FB:
        return "T"
    if 0xAC00 <= code <= 0xD7A3:
        return "LV" if (code - 0xAC00) % 28 == 0 else "LVT"
    return ""


def regional_indicator(char):
    return 0x1F1E6 <= ord(char) <= 0x1F1FF


def continues_cluster(value, cut):
    """Conservative boundary protection, not a complete UAX #29 segmenter."""
    before, after = value[cut - 1], value[cut]
    code = ord(after)
    # Marks include zero combining-class spacing/enclosing marks and the
    # supplementary variation selectors. Preserve emoji tag sequences too.
    if (unicodedata.category(after).startswith("M") or code in (0x200C, 0x200D, 0xFF9E, 0xFF9F)
            or 0x1F3FB <= code <= 0x1F3FF or 0xE0020 <= code <= 0xE007F
            or before == "\u200d" or (before == "\r" and after == "\n")):
        return True
    left, right = hangul_type(before), hangul_type(after)
    if ((left == "L" and right in ("L", "V", "LV", "LVT"))
            or (left in ("LV", "V") and right in ("V", "T"))
            or (left in ("LVT", "T") and right == "T")):
        return True
    if regional_indicator(before) and regional_indicator(after):
        # Regional indicators pair from the beginning of their contiguous
        # run: keep complete flags, rather than joining an entire flag list.
        start = cut - 1
        while start > 0 and regional_indicator(value[start - 1]):
            start -= 1
        return (cut - start) % 2 == 1
    return False


def bounded(value, maximum=256):
    # QML String.length counts UTF-16 code units, not Python code points.
    # Back up from the UTF-16 cutoff to a protected text boundary.
    value = str(value).replace("\x00", "")
    units = 0
    for cut, char in enumerate(value):
        units += 2 if ord(char) > 0xFFFF else 1
        if units > maximum:
            break
    else:
        return value
    while cut > 0 and continues_cluster(value, cut):
        cut -= 1
    return value[:cut]


def candidate_rows(labels, texts):
    if len(labels) != len(texts):
        return []
    return [{"index": index, "label": bounded(label, 20), "text": bounded(text)}
            for index, (label, text) in enumerate(islice(zip(labels, texts), MAX_CANDIDATES))]


def method_label(value):
    value = str(value)
    if not value.startswith("/Fcitx/im:"):
        return ""
    # Let bounded() see the continuation beyond its cutoff; a regex prefix
    # would already have split a mark or a composed emoji before validation.
    match = re.search(r"(?:^|,)label=([^,:]+)", value.rsplit(":", 1)[-1])
    return bounded(match[1] if match else value.split(":")[1], 24)


def valid_action(payload, revision, visible, rows, previous, following):
    if not isinstance(payload, dict) or type(payload.get("revision")) is not int:
        return False
    if payload["revision"] != revision or not visible:
        return False
    action = payload.get("action")
    if action == "select":
        index = payload.get("index")
        return type(index) is int and any(row["index"] == index and row["label"] for row in rows)
    return (action == "prev" and previous) or (action == "next" and following)


def consume_lookup_action(payload, state):
    """Retire the displayed revision before issuing any candidate/page command."""
    if not valid_action(payload, state["revision"], state["lookup"], state["rows"],
                        state["previous"], state["following"]):
        return None
    action = payload["action"]
    state["revision"] += 1
    state["rows"] = []
    state["cursor"] = -1
    state["previous"] = state["following"] = False
    if action == "select":
        state["lookup"] = False
    return action


class InputOwners:
    """Pin both service owners; poll only until the input method appears."""
    def __init__(self, lookup, ready, stop, clock=time.monotonic):
        self.lookup = lookup
        self.ready = ready
        self.stop = stop
        self.clock = clock
        self.started = clock()
        self.fcitx_owner = None
        self.input_owner = None
        self.closed = False

    def close(self):
        if not self.closed:
            self.closed = True
            self.stop()

    def refresh(self):
        if self.closed:
            return
        fcitx = self.lookup(FCITX)
        if not fcitx or (self.fcitx_owner and fcitx != self.fcitx_owner):
            self.close()
            return
        self.fcitx_owner = fcitx
        owner = self.lookup(INPUT)
        if self.input_owner and owner != self.input_owner:
            self.close()
        elif owner and not self.input_owner:
            self.input_owner = owner
            self.ready()

    def changed(self, name, old, new):
        pinned = self.fcitx_owner if name == FCITX else self.input_owner if name == INPUT else None
        if name not in (FCITX, INPUT) or self.closed:
            return
        # Even a release/reacquire by the same connection invalidates the
        # displayed candidate revision. Do not wait for another round trip.
        if pinned and old == pinned and new != old:
            self.close()
        else:
            self.refresh()

    def tick(self, stopping=False):
        if stopping:
            self.close()
        if not self.closed and not self.input_owner:
            self.refresh()
            if not self.input_owner and self.clock() - self.started > 5:
                self.close()
        return not self.closed

    def matches_input(self, sender):
        return (not self.closed and bool(self.input_owner)
                and sender == self.input_owner and self.lookup(INPUT) == sender)

    def subscribe(self, bus):
        # Subscribe before the first snapshot to avoid losing an owner change
        # between querying the service and entering the main loop.
        for name in (FCITX, INPUT):
            bus.add_signal_receiver(self.changed, signal_name="NameOwnerChanged",
                                    dbus_interface="org.freedesktop.DBus",
                                    bus_name="org.freedesktop.DBus",
                                    path="/org/freedesktop/DBus", arg0=name)
        bus.call_on_disconnection(lambda _connection: self.close())


@contextmanager
def stop_wakeup(glib, stop):
    """Wake the GLib loop for the parent guard's SIGTERM/SIGINT."""
    with ExitStack() as stack:
        reader, writer = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
        stack.callback(os.close, reader)
        stack.callback(os.close, writer)
        previous = signal.set_wakeup_fd(writer, warn_on_full_buffer=False)
        stack.callback(signal.set_wakeup_fd, previous)

        def receive(_source, condition):
            if condition & (glib.IO_HUP | glib.IO_ERR):
                stop()
                return True
            try:
                data = os.read(reader, 4096)
            except BlockingIOError:
                return True
            # Handle the byte even if the Python handler has not yet run.
            if lifecycle.stopping or any(sig in data for sig in (signal.SIGTERM, signal.SIGINT)):
                stop()
            return True

        source = glib.io_add_watch(reader, glib.IO_IN | glib.IO_HUP | glib.IO_ERR, receive)
        stack.callback(glib.source_remove, source)
        yield


def run():
    lifecycle.parent_guard()
    import dbus
    import dbus.bus
    import dbus.service
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib

    DBusGMainLoop(set_as_default=True)
    bus = dbus.SessionBus(private=True)
    loop = GLib.MainLoop()
    # Do not activate a new input method, nor displace Plasma's panel.
    if not bus.name_has_owner(FCITX) or bus.name_has_owner(PANEL):
        lifecycle.emit({"error": "busy-or-unavailable"})
        bus.close()
        return 1
    state = {"revision": 0, "rows": [], "cursor": -1, "lookup": False,
             "previous": False, "following": False, "aux": "", "preedit": "",
             "auxVisible": False, "preeditVisible": False,
             "rect": [0, 0, 0, 0], "label": "", "labelRevision": 0}
    queued = False
    owners = None

    def flush():
        nonlocal queued
        queued = False
        if not lifecycle.stopping and owners is not None and not owners.closed:
            lifecycle.emit({"state": state})
        return False

    def publish():
        nonlocal queued
        if not queued:
            queued = True
            GLib.idle_add(flush)

    def from_input(sender):
        return owners is not None and owners.matches_input(sender)

    class Panel(dbus.service.Object):
        @dbus.service.method(PANEL2, in_signature="iiii", out_signature="", sender_keyword="sender")
        def SetSpotRect(self, x, y, w, h, sender=None):
            if not from_input(sender):
                return
            state["rect"] = [max(-65536, min(65536, int(x))), max(-65536, min(65536, int(y))),
                             max(0, min(4096, int(w))), max(0, min(4096, int(h)))]
            publish()

        # Do not advertise relative-rect methods: the compositor, not this
        # shell, knows the surface-local transform. Fcitx falls back to its
        # Classic UI for KDE native Wayland and XWayland contexts it handles.
        @dbus.service.method(PANEL2, in_signature="asasasbbii", out_signature="", sender_keyword="sender")
        def SetLookupTable(self, labels, texts, attributes, previous, following, cursor, layout, sender=None):
            if not from_input(sender):
                return
            state["revision"] += 1
            state["rows"] = candidate_rows(labels, texts)
            state["cursor"] = int(cursor)
            state["previous"] = bool(previous)
            state["following"] = bool(following)
            publish()

        @dbus.service.signal(PANEL2, signature="")
        def PanelCreated2(self):
            pass

        @dbus.service.signal(PANEL, signature="i")
        def SelectCandidate(self, index):
            pass

        @dbus.service.signal(PANEL, signature="")
        def LookupTablePageUp(self):
            pass

        @dbus.service.signal(PANEL, signature="")
        def LookupTablePageDown(self):
            pass

    panel = Panel(bus, PANEL_PATH)

    def show_lookup(visible):
        state["lookup"] = bool(visible)
        if not visible:
            state["rows"] = []
            state["revision"] += 1
            state["previous"] = state["following"] = False
        publish()

    def show_text(key, visible):
        state[key + "Visible"] = bool(visible)
        if not visible:
            state[key] = ""
        publish()

    def update_text(key, value, attributes):
        state[key] = bounded(value)
        publish()

    def update_cursor(cursor):
        state["cursor"] = int(cursor)
        publish()

    def update_property(value):
        label = method_label(value)
        if label and label != state["label"]:
            # The initial method does not pop up on every new focus.
            if state["label"]:
                state["labelRevision"] += 1
            state["label"] = label
            publish()

    def register_properties(values):
        for value in values:
            update_property(value)

    def enabled(value):
        if not value:
            show_lookup(False)
            show_text("aux", False)
            show_text("preedit", False)

    receivers = {"ShowLookupTable": show_lookup,
                 "UpdateLookupTableCursor": update_cursor,
                 "ShowAux": lambda visible: show_text("aux", visible),
                 "ShowPreedit": lambda visible: show_text("preedit", visible),
                 "UpdateAux": lambda value, attrs: update_text("aux", value, attrs),
                 "UpdatePreeditText": lambda value, attrs: update_text("preedit", value, attrs),
                 "UpdateProperty": update_property, "RegisterProperties": register_properties,
                 "Enable": enabled}
    def pinned_receiver(callback):
        def receive(*args, sender=None):
            if (owners is not None and not owners.closed and owners.input_owner
                    and sender == owners.input_owner):
                callback(*args)
        return receive

    for name, callback in receivers.items():
        bus.add_signal_receiver(pinned_receiver(callback), signal_name=name, dbus_interface=INPUT,
                                bus_name=INPUT, path=INPUT_PATH, sender_keyword="sender")

    # Atomic name acquisition: a race with another panel never queues or
    # replaces it. The private connection owns the name for its lifetime.
    reply = bus.request_name(PANEL, dbus.bus.NAME_FLAG_DO_NOT_QUEUE)
    if reply != dbus.bus.REQUEST_NAME_REPLY_PRIMARY_OWNER:
        lifecycle.emit({"error": "busy-or-unavailable"})
        bus.close()
        return 1
    def lookup(name):
        try:
            return bus.get_name_owner(name)
        except dbus.DBusException:
            return None

    def ready():
        panel.PanelCreated2()
        lifecycle.emit({"ready": True})
        publish()

    owners = InputOwners(lookup, ready, loop.quit)

    startup_source = None

    def check():
        nonlocal startup_source
        # Owner changes and disconnects already have subscriptions. Once
        # ready, the only remaining timer work would be checking stop intent.
        keep = owners.tick(lifecycle.stopping) and owners.input_owner is None
        if not keep:
            startup_source = None
        return keep

    # Commands come only from our parent over stdin. They are bounded,
    # revision-checked and mapped to exactly three allowed signals.
    fd = sys.stdin.fileno()
    os.set_blocking(fd, False)
    lines = CommandLines()

    def read_input(_source, condition):
        if condition & (GLib.IO_HUP | GLib.IO_ERR):
            loop.quit()
            return False
        try:
            chunk = os.read(fd, 4096)
        except BlockingIOError:
            return True
        if not chunk:
            loop.quit()
            return False
        for line in lines.feed(chunk):
            try:
                payload = json.loads(line)
            except (ValueError, UnicodeError, RecursionError):
                continue
            # A restarted input method must never receive an old selection.
            if (not from_input(owners.input_owner)
                    or lookup(FCITX) != owners.fcitx_owner):
                owners.close()
                return False
            action = consume_lookup_action(payload, state)
            if action is None:
                continue
            publish()
            if action == "select":
                panel.SelectCandidate(payload["index"])
            elif action == "prev":
                panel.LookupTablePageUp()
            else:
                panel.LookupTablePageDown()
        return True

    try:
        owners.subscribe(bus)
        with stop_wakeup(GLib, owners.close):
            GLib.io_add_watch(fd, GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR, read_input)
            try:
                if check():
                    startup_source = GLib.timeout_add(200, check)
                if not owners.closed:
                    loop.run()
            finally:
                if startup_source is not None:
                    GLib.source_remove(startup_source)
    finally:
        try:
            bus.release_name(PANEL)
        finally:
            bus.close()
    return 0 if owners.input_owner else 1


if __name__ == "__main__":
    try:
        sys.exit(run())
    except lifecycle.StopRequested:
        sys.exit(0)
    except Exception:
        # Never log composing text or candidate data.
        lifecycle.emit({"error": "unavailable"})
        sys.exit(1)
