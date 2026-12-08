#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Stream per-output window state from KWin as one JSON object per line on stdout.

windowstate.js runs inside KWin for as long as this helper lives and reports, per
output, whether a visible application window there is maximized or fullscreen.
Show Desktop is read from KWin's own D-Bus property, because it hides windows
without changing their state. The script is unloaded when the helper ends."""
import json
import os
from pathlib import Path
import signal
import sys
import time

SERVICE = "org.marshmallow.WindowState"
OBJECT = "/org/marshmallow/WindowState"
INTERFACE = SERVICE + ".Report1"
SCRIPT_NAME = "org.marshmallow.windowstate"
SCRIPT_PATH = Path(__file__).resolve().with_name("windowstate.js")
REPORT_LIMIT = 64 * 1024


def valid_report(data):
    """A script report: {"screens": {name: {"maximized", "fullscreen", "windows"}}}."""
    if not isinstance(data, dict) or not isinstance(data.get("screens"), dict) or len(data["screens"]) > 64:
        return False
    for name, screen in data["screens"].items():
        if not (isinstance(name, str) and 0 < len(name) <= 128 and isinstance(screen, dict)
                and not any(0xD800 <= ord(char) <= 0xDFFF for char in name)
                and type(screen.get("maximized")) is bool and type(screen.get("fullscreen")) is bool
                and type(screen.get("windows")) is int and 0 <= screen["windows"] < 100000
                and (screen["windows"] > 0 or not (screen["maximized"] or screen["fullscreen"]))):
            return False
    return True


def decode_report(payload):
    """Bound UTF-8 bytes and reject malformed/ambiguous JSON before publication."""
    if not isinstance(payload, str) or len(payload) > REPORT_LIMIT:
        return None
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate report key")
            result[key] = value
        return result
    def invalid_constant(value):
        raise ValueError("nonstandard JSON constant")
    try:
        if len(payload.encode("utf-8")) > REPORT_LIMIT:
            return None
        data = json.loads(payload, object_pairs_hook=unique, parse_constant=invalid_constant)
    except (ValueError, RecursionError):
        return None
    return data if valid_report(data) else None


def combine(report, showing_desktop):
    """What the shell follows. While Show Desktop hides the windows, nothing fills a screen."""
    if type(showing_desktop) is not bool:
        return {"ok": False, "error": "show-desktop-unavailable"}
    screens = {}
    for name, screen in sorted((report or {}).get("screens", {}).items()):
        hidden = bool(showing_desktop)
        screens[name] = {"maximized": screen["maximized"] and not hidden,
                         "fullscreen": screen["fullscreen"] and not hidden,
                         "windows": 0 if hidden else screen["windows"]}
    return {"ok": True, "showingDesktop": bool(showing_desktop), "screens": screens}


def emit(payload):
    try:
        sys.stdout.write(json.dumps(payload, separators=(",", ":"), sort_keys=True) + "\n")
        sys.stdout.flush()
        return True
    except (BrokenPipeError, OSError):
        return False


def die_with_parent():
    # The shell owns this helper. If the shell is killed, unload the script too.
    try:
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        libc.prctl(1, signal.SIGTERM)  # PR_SET_PDEATHSIG
    except (OSError, AttributeError):
        pass


def main():
    try:
        import dbus
        import dbus.service
        from dbus.mainloop.glib import DBusGMainLoop
        from gi.repository import GLib
    except ImportError:
        emit({"ok": False, "error": "dependencies"})
        return 2
    address = os.environ.get("DBUS_SESSION_BUS_ADDRESS")
    if not address or not SCRIPT_PATH.is_file():
        emit({"ok": False, "error": "session"})
        return 2
    parent = os.getppid()
    die_with_parent()
    if os.getppid() != parent:
        return 0
    DBusGMainLoop(set_as_default=True)
    loop = GLib.MainLoop()
    try:
        bus = dbus.bus.BusConnection(address)
    except dbus.DBusException:
        emit({"ok": False, "error": "kwin"})
        return 1

    # One reporter per session. A helper left by a restarting shell lets go in a moment.
    name = None
    for _ in range(30):
        try:
            name = dbus.service.BusName(SERVICE, bus=bus, do_not_queue=True)
            break
        except dbus.exceptions.NameExistsException:
            GLib.usleep(100000)
    if name is None:
        emit({"ok": False, "error": "busy"})
        return 1

    state = {"owner": "", "report": None, "showing": None, "sent": None, "script": False, "generation": 0, "loaded_at": 0.0}

    def send(payload):
        if payload != state["sent"]:
            state["sent"] = payload
            if not emit(payload):
                loop.quit()

    def publish():
        if state["report"] is not None:
            send(combine(state["report"], state["showing"]))

    def fail(error):
        state["report"] = None
        send({"ok": False, "error": error})

    class Receiver(dbus.service.Object):
        @dbus.service.method(INTERFACE, in_signature="s", out_signature="", sender_keyword="sender")
        def Update(self, payload, sender=None):
            if not state["owner"] or sender != state["owner"]:
                raise dbus.exceptions.DBusException(name="org.freedesktop.DBus.Error.AccessDenied")
            data = decode_report(str(payload))
            if data is None:
                # Do not retain fullscreen or maximized state after a corrupt
                # report from the authorized compositor.
                fail("invalid-report")
                return
            state["report"] = data
            publish()

    receiver = Receiver(name, OBJECT)

    def kwin(path, interface):
        return dbus.Interface(bus.get_object(state["owner"], path, introspect=False), interface)

    def showing_value(value):
        # Do not turn an unconfirmed property into "Show Desktop off".
        return bool(value) if isinstance(value, (bool, dbus.Boolean)) else None

    def read_showing():
        try:
            properties = kwin("/KWin", "org.freedesktop.DBus.Properties")
            state["showing"] = showing_value(properties.Get("org.kde.KWin", "showingDesktop", timeout=2))
        except dbus.DBusException:
            state["showing"] = None

    def on_showing(showing, sender=None):
        if sender == state["owner"]:
            state["showing"] = showing_value(showing)
            publish()

    bus.add_signal_receiver(on_showing, signal_name="showingDesktopChanged", dbus_interface="org.kde.KWin",
                            path="/KWin", sender_keyword="sender")

    def unload():
        if not state["owner"]:
            return
        try:
            kwin("/Scripting", "org.kde.kwin.Scripting").unloadScript(SCRIPT_NAME, signature="s", timeout=2)
        except dbus.DBusException:
            pass

    def load():
        """(Re)start the script in the current KWin. False when KWin cannot run it."""
        state["generation"] += 1
        state["script"] = False
        state["report"] = None
        state["loaded_at"] = time.monotonic()
        state["showing"] = None
        state["owner"] = ""
        try:
            state["owner"] = str(bus.get_name_owner("org.kde.KWin"))
            scripting = kwin("/Scripting", "org.kde.kwin.Scripting")
            # Reap a script left by a helper that could not clean up.
            if scripting.isScriptLoaded(SCRIPT_NAME, signature="s", timeout=2):
                scripting.unloadScript(SCRIPT_NAME, signature="s", timeout=2)
                for _ in range(60):
                    if not scripting.isScriptLoaded(SCRIPT_NAME, signature="s", timeout=2):
                        break
                    GLib.usleep(10000)
            state["report"] = None
            read_showing()
            number = int(scripting.loadScript(str(SCRIPT_PATH), SCRIPT_NAME, signature="ss", timeout=3))
            if number < 0:
                return False
            kwin(f"/Scripting/Script{number}", "org.kde.kwin.Script").run(timeout=3)
            state["script"] = True
            GLib.timeout_add(1000, nudge, state["generation"])
            return True
        except dbus.DBusException:
            state["script"] = False
            return False

    def nudge(generation):
        """KWin numbers a script by the count of loaded scripts, so after another script is
        unloaded the number can name an older script and run() reaches that one instead.
        Without a first report, let KWin start every script that is loaded but not running."""
        if generation == state["generation"] and state["report"] is None and state["script"]:
            try:
                kwin("/Scripting", "org.kde.kwin.Scripting").start(timeout=3)
            except dbus.DBusException:
                pass
        return False

    def check():
        """Follow a restarted KWin or a script someone else unloaded; end with the shell."""
        if os.getppid() != parent:
            loop.quit()
            return False
        try:
            owner = str(bus.get_name_owner("org.kde.KWin"))
            loaded = bool(kwin("/Scripting", "org.kde.kwin.Scripting").isScriptLoaded(
                SCRIPT_NAME, signature="s", timeout=2)) if owner == state["owner"] else False
        except dbus.DBusException:
            owner, loaded = "", False
        missing_report = loaded and state["report"] is None and time.monotonic() - state["loaded_at"] >= 10
        if not loaded or missing_report:
            # Invalidate the previous compositor immediately, even if loading
            # its replacement succeeds but the first report is delayed.
            fail("starting")
            if not load():
                fail("scripting")
        elif state["showing"] is None and state["report"] is not None:
            # Reuse the existing health check; healthy feeds stay signal-driven.
            read_showing()
            publish()
        return True

    try:
        from gi.repository import GLibUnix
        add_signal = GLibUnix.signal_add
    except ImportError:
        add_signal = GLib.unix_signal_add
    for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        add_signal(GLib.PRIORITY_HIGH, number, lambda: (loop.quit(), False)[1])
    try:
        if not load():
            fail("scripting")
            return 1
        GLib.timeout_add(1500, check)
        loop.run()
    finally:
        unload()
        receiver.remove_from_connection()
    return 0


if __name__ == "__main__":
    sys.exit(main())
