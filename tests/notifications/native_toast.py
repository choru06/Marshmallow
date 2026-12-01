#!/usr/bin/env python3
"""Send one notification to the real Plasma service in a private virtual KWin session."""
import argparse
import configparser
import json
import os
from pathlib import Path
import shlex
import shutil
import signal
import subprocess
import tempfile
import time
from xml.sax.saxutils import escape
from contextlib import ExitStack, contextmanager


def wait_for(check, label, seconds=12):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(0.10)
    raise RuntimeError(label)


@contextmanager
def child(name, args):
    with open(f"{name}.log", "wb") as stream:
        proc = subprocess.Popen(args, stdout=stream, stderr=stream, start_new_session=True)
        try:
            yield proc
        finally:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()


def run(*args, timeout=12):
    reply = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if reply.returncode:
        raise RuntimeError(f"{list(args)}: {reply.stderr} {reply.stdout}")
    return reply.stdout.strip()


def write_json(file, obj):
    Path(file).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def profile_environment(profile, package, palette, position):
    os.chdir(profile)
    os.umask(0o077)
    # The process stays in this new profile. This short alias avoids AF_UNIX's
    # path limit while the socket files themselves stay inside the results.
    runtime = f"/proc/{os.getpid()}/cwd/r"
    env = {
        "PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "ko_KR.UTF-8", "LC_ALL": "ko_KR.UTF-8",
        "XDG_CURRENT_DESKTOP": "KDE", "KDE_SESSION_VERSION": "6", "XDG_SESSION_TYPE": "wayland",
        "XDG_CONFIG_DIRS": "/etc/xdg", "XDG_DATA_DIRS": "/usr/local/share:/usr/share",
        "XDG_RUNTIME_DIR": runtime, "DBUS_SESSION_BUS_ADDRESS": f"unix:path={runtime}/bus",
        "DBUS_SYSTEM_BUS_ADDRESS": f"unix:path={runtime}/no-system-bus",
        "PULSE_SERVER": f"unix:{runtime}/no-audio", "PIPEWIRE_REMOTE": "no-audio",
        "QT_QUICK_BACKEND": "software", "LIBGL_ALWAYS_SOFTWARE": "1",
        "QT_LINUX_ACCESSIBILITY_ALWAYS_ON": "1", "GSETTINGS_BACKEND": "memory",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    for key, name in (("HOME", "home"), ("XDG_CONFIG_HOME", "config"), ("XDG_CACHE_HOME", "cache"),
                      ("XDG_DATA_HOME", "data"), ("XDG_STATE_HOME", "state"), ("TMPDIR", "tmp")):
        Path(name).mkdir(mode=0o700)
        env[key] = str(profile / name)
    Path("r").mkdir(mode=0o700)
    os.environ.clear()
    os.environ.update(env)
    services = Path("services")
    services.mkdir()
    for name in ("org.a11y.Bus", "org.kde.ActivityManager"):
        src = Path("/usr/share/dbus-1/services") / (name + ".service")
        shutil.copyfile(src, services / src.name)
    Path("bus.conf").write_text(
        '<busconfig><type>session</type><listen>' + env["DBUS_SESSION_BUS_ADDRESS"] +
        '</listen><auth>EXTERNAL</auth><servicedir>' + escape(str(services.resolve())) + '</servicedir>'
        '<policy context="default"><allow own="*"/><allow send_destination="*"/>'
        '<allow receive_sender="*"/></policy></busconfig>', encoding="utf-8")
    shutil.copytree(package / "data", "data", dirs_exist_ok=True)
    shutil.copyfile(package / f"data/color-schemes/Marshmallow{palette}.colors", "config/kdeglobals")
    fonts = Path("data/fonts")
    fonts.mkdir(exist_ok=True)
    for font in ("NanumSquareRoundR.ttf", "NanumSquareRoundB.ttf"):
        shutil.copyfile(package / "typography/rounded" / font, fonts / font)
    Path("config/plasmarc").write_text("[Theme]\nname=org.marshmallow.soft\n", encoding="utf-8")
    Path("config/spectaclerc").write_text("[General]\nConfigVersion=2\n", encoding="utf-8")
    def setting(file, group, key, value):
        run("kwriteconfig6", "--file", str(profile / "config" / file), "--group", group, "--key", key, value)
    defaults = package / f"data/plasma/look-and-feel/org.marshmallow.{palette.lower()}/contents/defaults"
    icons = run("kreadconfig6", "--file", str(defaults), "--group", "kdeglobals", "--group", "Icons", "--key", "Theme")
    if icons:
        setting("kdeglobals", "Icons", "Theme", icons)
    setting("plasmanotifyrc", "Notifications", "PopupPosition", position)
    setting("kdeglobals", "KDE", "AnimationDurationFactor", "0")
    setting("kwinrc", "KDE", "AnimationDurationFactor", "0")
    setting("kdeglobals", "General", "font", "NanumSquareRound,11,-1,5,400,0,0,0,0,0,0,0,0,0,0,1")
    setting("plasma-welcomerc", "General", "LastSeenVersion", run("plasmashell", "--version", "--platform", "offscreen").split()[-1])


def verify(package, profile, palette, critical, position, layout):
    profile_environment(profile, package, palette, position)
    design = json.loads((package / "source/design.json").read_text(encoding="utf-8"))
    minimum_target = design["geometry"]["minimumTarget"]
    import dbus
    from dbus.mainloop.glib import DBusGMainLoop
    import gi
    gi.require_version("Atspi", "2.0")
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import Atspi, GdkPixbuf, GLib
    DBusGMainLoop(set_as_default=True)
    with ExitStack() as stack:
        stack.enter_context(child("dbus", ["dbus-daemon", "--nofork", "--config-file", str(profile / "bus.conf")]))
        wait_for(lambda: Path("r/bus").is_socket(), "Private bus did not start")
        bus = dbus.bus.BusConnection(os.environ["DBUS_SESSION_BUS_ADDRESS"])
        daemon = dbus.Interface(bus.get_object("org.freedesktop.DBus", "/org/freedesktop/DBus"), "org.freedesktop.DBus")
        kwin_args = ["kwin_wayland", "--virtual", "--width", "1600", "--height", "1000",
                     "--socket", "mm-notify", "--no-lockscreen", "--no-kactivities"]
        if layout != "shell":
            kwin_args.append("--no-global-shortcuts")
        kwin = stack.enter_context(child("kwin", kwin_args))
        wait_for(lambda: Path("r/mm-notify").is_socket() and bus.name_has_owner("org.kde.KWin"), "Virtual KWin did not start")
        if int(daemon.GetConnectionUnixProcessID("org.kde.KWin")) != kwin.pid:
            raise RuntimeError("Unexpected KWin owner")
        os.environ.update(WAYLAND_DISPLAY="mm-notify", QT_QPA_PLATFORM="wayland")
        run("dbus-update-activation-environment", "WAYLAND_DISPLAY", "QT_QPA_PLATFORM")
        ats_bus = dbus.Interface(bus.get_object("org.a11y.Bus", "/org/a11y/bus"), "org.a11y.Bus")
        os.environ["AT_SPI_BUS_ADDRESS"] = str(ats_bus.GetAddress())
        run("dbus-update-activation-environment", "AT_SPI_BUS_ADDRESS")
        registry_service = configparser.ConfigParser(interpolation=None)
        registry_service.read("/usr/share/dbus-1/accessibility-services/org.a11y.atspi.Registry.service")
        registry_path = shlex.split(registry_service["D-BUS Service"]["Exec"])[0]
        stack.enter_context(child("atspi-registry", [registry_path]))
        a11y = dbus.bus.BusConnection(os.environ["AT_SPI_BUS_ADDRESS"])
        wait_for(lambda: a11y.name_has_owner("org.a11y.atspi.Registry"), "Private accessibility registry did not start")
        name = "org.freedesktop.Notifications"
        owner_changes = []
        def owner_changed(service_name, previous, current):
            owner_changes.append({"previous": str(previous), "current": str(current)})
        daemon.connect_to_signal("NameOwnerChanged", owner_changed, arg0=name)
        if layout != "panels":
            # A fresh empty config would let Plasma build its distribution's
            # default panel. Seed exactly one desktop for this private activity.
            activities = dbus.Interface(bus.get_object("org.kde.ActivityManager", "/ActivityManager/Activities"),
                                        "org.kde.ActivityManager.Activities")
            activity = str(activities.CurrentActivity())
            if not activity:
                raise RuntimeError("Could not obtain the private activity ID")
            Path("config/plasma-org.kde.plasma.desktop-appletsrc").write_text(
                "[Containments][1]\n" + f"activityId={activity}\n" +
                "formfactor=0\nimmutability=1\nlastScreen=0\nlocation=0\n"
                "plugin=org.kde.plasma.folder\nwallpaperplugin=org.kde.image\n",
                encoding="utf-8")
        shell = stack.enter_context(child("plasma", ["plasmashell", "--no-respawn"]))
        wait_for(lambda: bus.name_has_owner("org.kde.plasmashell"), "Plasmashell did not start", 35)
        if int(daemon.GetConnectionUnixProcessID("org.kde.plasmashell")) != shell.pid:
            raise RuntimeError("Unexpected Plasma shell owner")
        engine = dbus.Interface(bus.get_object("org.kde.plasmashell", "/PlasmaShell"), "org.kde.PlasmaShell")
        def shell_ready():
            try:
                return int(engine.evaluateScript("print(desktops().length);").strip()) > 0
            except (ValueError, dbus.DBusException):
                return False
        wait_for(shell_ready, "Desktop did not appear", 20)
        def screenshot(label):
            path = profile / (label + ".png")
            run("spectacle", "--background", "--nonotify", "--fullscreen", "--output", str(path))
            if not path.is_file() or path.stat().st_size == 0:
                raise RuntimeError(f"No {label} screenshot")
        layout_log = {}
        def snapshot_layout(stage):
            script = """
                var desktopInfo = desktops().map(function (desktop) {
                    var widgets = desktop.widgets().map(function (w) { return {id: w.id, type: w.type}; });
                    return {id: desktop.id, widgets: widgets};
                });
                print(JSON.stringify({panels: panels().map(function (p) { return p.id; }), desktops: desktopInfo}));
            """
            state = json.loads(engine.evaluateScript(script))
            state["panel_count"] = len(state["panels"])
            state["owner"] = str(bus.get_name_owner(name)) if bus.name_has_owner(name) else None
            state["owner_pid"] = int(daemon.GetConnectionUnixProcessID(name)) if state["owner"] else None
            layout_log[stage] = state
            write_json("layout.json", layout_log)
            if layout != "panels" and (state["panels"] or len(state["desktops"]) != 1):
                raise RuntimeError(f"Panel-free desktop invariant failed at {stage}: {state}")
            return state

        run("plasma-apply-wallpaperimage", str(profile / f"data/wallpapers/org.marshmallow.{palette.lower()}.wallpaper"))
        if layout != "panels":
            time.sleep(.7)
            screenshot("desktop-empty")
        initial_layout = snapshot_layout("before_widget")
        if layout != "panels":
            if initial_layout["desktops"][0]["widgets"]:
                raise RuntimeError(f"Expected an empty private desktop: {initial_layout}")
            if layout == "shell":
                companion = stack.enter_context(child("quickshell", ["qs", "--path", str(package / "companion-shell/shell.qml")]))
            else:
                engine.evaluateScript('desktops()[0].addWidget("org.kde.plasma.notifications", 36, 36, 112, 112)')
        else:
            # All panels here belong to our freshly created package comparison profile.
            engine.evaluateScript("panels().forEach(function(p){p.remove()});")
            template = package / "data/plasma/layout-templates/org.marshmallow.islands/contents/layout.js"
            engine.evaluateScript(template.read_text(encoding="utf-8"))
        wait_for(lambda: bus.name_has_owner(name), "No default notification service", 25)
        owner = str(bus.get_name_owner(name))
        service_pid = int(daemon.GetConnectionUnixProcessID(name))
        if service_pid != shell.pid:
            raise RuntimeError(f"Notification service owner {service_pid} is not the launched Plasma shell {shell.pid}")
        def check_layout(stage):
            state = snapshot_layout(stage)
            if (state["owner"], state["owner_pid"]) != (owner, service_pid):
                raise RuntimeError(f"Notification service changed at {stage}: {state}")
            if layout != "panels" and [w["type"] for w in state["desktops"][0]["widgets"]] != ["org.kde.plasma.notifications"]:
                raise RuntimeError(f"Expected exactly one native notification widget at {stage}: {state}")
        check_layout("service_ready")
        service = dbus.Interface(bus.get_object(name, "/org/freedesktop/Notifications"), name)
        events = []
        service.connect_to_signal("ActionInvoked", lambda nid, action: events.append(["ActionInvoked", int(nid), str(action)]))
        service.connect_to_signal("NotificationClosed", lambda nid, reason: events.append(["NotificationClosed", int(nid), int(reason)]))
        def signal_seen(event):
            context = GLib.MainContext.default()
            while context.pending():
                context.iteration(False)
            return event in events
        def tree(pid=shell.pid):
            desktop = Atspi.get_desktop(0)
            found = []
            def walk(item, depth):
                if depth > 22:
                    return
                try:
                    showing = item.get_state_set().contains(Atspi.StateType.SHOWING)
                    if not showing and depth > 0 and layout != "shell":
                        return
                    name = item.get_name()
                    role = item.get_role().value_nick
                    component = item.get_component_iface()
                    bounds = None
                    if component:
                        rect = component.get_extents(Atspi.CoordType.SCREEN)
                        bounds = [rect.x, rect.y, rect.width, rect.height]
                    action = item.get_action_iface()
                    actions = [] if action is None else [action.get_action_name(i) for i in range(action.get_n_actions())]
                    found.append((item, {"name": name, "role": role, "rect": bounds, "actions": actions, "showing": showing, "depth": depth}))
                    for i in range(item.get_child_count()):
                        child_item = item.get_child_at_index(i)
                        if child_item:
                            walk(child_item, depth + 1)
                except GLib.Error:
                    return
            for i in range(desktop.get_child_count()):
                app = desktop.get_child_at_index(i)
                if app and app.get_process_id() == pid:
                    walk(app, 0)
            return [(item, row) for item, row in found if row["showing"]]
        def outputs():
            return json.loads(run("kscreen-doctor", "--json"))["outputs"]
        def rotate(direction, size):
            display = outputs()[0]
            run("kscreen-doctor", f"output.{display['name']}.rotation.{direction}")
            def ready():
                record = outputs()[0]
                w, h = record["size"]["width"], record["size"]["height"]
                return record if (w, h) == size else None
            record = wait_for(ready, f"Output did not rotate to {size}")
            time.sleep(.65)
            return record
        print("owner", service_pid, owner, service.GetServerInformation(), flush=True)
        time.sleep(1.2)
        screenshot("before-landscape")
        rotate("left", (1000, 1600))
        screenshot("before-portrait")
        landscape = rotate("none", (1600, 1000))
        app, title, body = "파일", "다운로드를 마쳤습니다", "독서 모임 안내.pdf"
        action_key, action_label = "show-folder", "폴더 열기"
        icon = "folder-downloads"
        timeout_ms = 0
        if layout == "shell":
            # Give Plasma a private desktop entry for this test's history policy.
            desktop_file = profile / "data/applications/org.marshmallow.files-test.desktop"
            desktop_file.parent.mkdir(exist_ok=True)
            desktop_file.write_text("[Desktop Entry]\nType=Application\nName=파일\nIcon=folder-downloads\n"
                                    "Exec=/usr/bin/true\nNoDisplay=true\n", encoding="utf-8")

        def notify(replaces_id, urgency):
            hints = dbus.Dictionary({"urgency": dbus.Byte(urgency), "resident": dbus.Boolean(True),
                                     "suppress-sound": dbus.Boolean(True)}, signature="sv")
            if layout == "shell":
                hints["desktop-entry"] = dbus.String("org.marshmallow.files-test")
            return int(service.Notify(app, dbus.UInt32(replaces_id), icon, title, body,
                                      dbus.Array([action_key, action_label], signature="s"), hints,
                                      dbus.Int32(timeout_ms)))

        nid = notify(0, 1)
        if nid == 0:
            raise RuntimeError("Plasma returned an invalid notification ID")

        def popup():
            rows = tree()
            for index, (item, row) in enumerate(rows):
                if row["role"] != "notification" or row["name"] != title:
                    continue
                # AT-SPI's notification is the content item. Its frame is the
                # compositor window, including the Plasma theme's inner margins.
                frame = item
                while frame is not None and frame.get_role() != Atspi.Role.FRAME:
                    frame = frame.get_parent()
                if frame is None:
                    raise RuntimeError("Notification has no accessible frame")
                box = frame.get_component_iface().get_extents(Atspi.CoordType.SCREEN)
                controls = {}
                for child_item, child_row in rows[index + 1:]:
                    if child_row["depth"] <= row["depth"]:
                        break
                    if child_row["role"] == "button" and "Press" in child_row["actions"]:
                        controls[child_row["name"]] = (child_item, child_row)
                if {action_label, "최소화", "닫기"} <= controls.keys():
                    return controls, [box.x, box.y, box.width, box.height], rows
            return None

        frames = {}
        measured_controls = {}
        def measure(label):
            controls, frame, rows = wait_for(popup, "Cannot find the visible controls of the test notification")
            measured_controls[label] = {name: row for name, (_, row) in controls.items()}
            display = outputs()[0]["size"]
            x, y, w, h = frame
            write_json(f"tree-{label}.json", [row for _, row in rows])
            if x < 0 or y < 0 or x + w > display["width"] or y + h > display["height"]:
                screenshot("clipped-" + label)
                raise RuntimeError(f"{position} places the {label} popup outside the {display} output: {frame}")
            for name, record in measured_controls[label].items():
                if min(record["rect"][2:]) < minimum_target:
                    raise RuntimeError(f"{label} {name} misses {minimum_target}: {record['rect']}")
            frames[label] = frame

        def press(label):
            controls, _, _ = wait_for(popup, f"Cannot find {label} on the notification")
            item, row = controls[label]
            if not item.get_action_iface().do_action(row["actions"].index("Press")):
                raise RuntimeError(f"{label} refused accessibility activation")

        measure("landscape")
        screenshot("toast-landscape")
        portrait = rotate("left", (1000, 1600))
        measure("portrait")
        check_layout("after_rotation")
        screenshot("toast-portrait")
        if critical:
            # Plasma rate-limits identical payloads from a sender within one second.
            time.sleep(1.05)
            if notify(nid, 2) != nid:
                raise RuntimeError("Critical update did not retain the original notification ID")
            time.sleep(.4)
            measure("critical")
            screenshot("critical-portrait")
        if layout == "shell":
            def activate(pid, label, *, prefix=False):
                def locate():
                    for item, row in tree(pid):
                        matches = row["name"].startswith(label) if prefix else row["name"] == label
                        if matches and row["role"] == "button" and "Press" in row["actions"]:
                            return item, row
                item, row = wait_for(locate, f"Missing accessible button: {label}")
                if not item.get_action_iface().do_action(row["actions"].index("Press")):
                    raise RuntimeError(f"Could not activate: {label}")
                return row

            press("최소화")
            wait_for(lambda: popup() is None, "Minimized notification still visible")
            status = activate(companion.pid, "제어 센터 열기", prefix=True)
            bell = activate(companion.pid, "알림 센터 열기")
            def visible_title():
                return next((row for _, row in tree() if row["role"] == "heading" and row["name"] == title), None)
            heading = wait_for(visible_title, "The shell did not open the native history entry")
            screenshot("shell-history")
            activate(shell.pid, action_label)
            wait_for(lambda: signal_seen(["ActionInvoked", nid, action_key]), "Missing action from history")
            check_layout("shell_opened_history")
            write_json("shell-result.json", {"status_button": status, "history_button": bell,
                       "heading": heading, "events": events, "layout": layout_log, "owner": owner})
            print("Verified shell startup, native history and history action", flush=True)
            return

        press(action_label)
        wait_for(lambda: signal_seen(["ActionInvoked", nid, action_key]), "Missing ActionInvoked")
        check_layout("after_action")
        press("닫기")
        wait_for(lambda: signal_seen(["NotificationClosed", nid, 2]), "Missing dismissal by user")
        wait_for(lambda: popup() is None, "Dismissed notification is still visible")
        time.sleep(.65)
        screenshot("after-portrait")
        rotate("none", (1600, 1000))
        screenshot("after-landscape")
        check_layout("after_close")
        if any(change["previous"] == owner for change in owner_changes):
            raise RuntimeError(f"The notification service lost its name during the test: {owner_changes}")

        # Compare the entire frame plus the surrounding shadow. A live clock
        # elsewhere on the panel can legitimately change between screenshots.
        changes = {}
        captures = [("landscape", "landscape", landscape), ("portrait", "portrait", portrait)]
        if critical:
            captures.append(("critical", "portrait", portrait))
        for label, orientation, display in captures:
            x, y, w, h = frames[label]
            size = display["size"]
            regions = {}
            for state in ("before", "toast", "after"):
                image = "critical" if state == "toast" and label == "critical" else state
                pixmap = GdkPixbuf.Pixbuf.new_from_file(str(profile / f"{image}-{orientation}.png"))
                if (pixmap.get_width(), pixmap.get_height()) != (size["width"], size["height"]):
                    raise RuntimeError(f"{state}-{orientation} screenshot has the wrong geometry")
                left, top = max(x - 16, 0), max(y - 16, 0)
                right, bottom = min(x + w + 16, pixmap.get_width()), min(y + h + 16, pixmap.get_height())
                pixels, stride, channels = pixmap.get_pixels(), pixmap.get_rowstride(), pixmap.get_n_channels()
                regions[state] = b"".join(pixels[r * stride + left * channels:r * stride + right * channels]
                                          for r in range(top, bottom))
            changed = sum(a != b for a, b in zip(regions["before"], regions["toast"]))
            restored = regions["before"] == regions["after"]
            if not changed or not restored:
                raise RuntimeError(f"{orientation} pixel comparison failed: changes={changed}, restored={restored}")
            changes[label] = {"area": [left, top, right - left, bottom - top],
                                    "changed_channel_values": changed, "restored_exactly": restored}
        font = run("fc-match", "--format", "%{file}", "NanumSquareRound")
        if Path(font).resolve() != profile / "data/fonts/NanumSquareRoundR.ttf":
            raise RuntimeError(f"Unexpected font selected for the test: {font}")
        result = {"notification_id": nid, "owner": owner, "owner_pid": service_pid, "shell_pid": shell.pid,
                  "server": list(service.GetServerInformation()), "capabilities": list(service.GetCapabilities()),
                  "layout": layout, "layout_stages": layout_log, "owner_changes": owner_changes,
                  "palette": palette, "popup_position": position, "font": font, "app": app, "summary": title, "body": body, "icon": icon,
                  "urgencies": [1, 2] if critical else [1], "resident": True, "suppress_sound": True,
                  "timeout_ms": timeout_ms, "input_method": "AT-SPI Press", "events": events,
                  "landscape": landscape, "portrait": portrait, "popup_frames": frames,
                  "controls": measured_controls, "pixel_comparison": changes}
        write_json("results.json", result)
        print("done", events, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_parent", type=Path, help="create a private, fresh profile and evidence directory here")
    parser.add_argument("--package", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--palette", choices=("Strawberry", "Cream", "Lavender", "Mint"), default="Strawberry")
    parser.add_argument("--layout", choices=("desktop", "panels", "shell"), default="desktop",
                        help="desktop tests native toasts; shell opens history through Quickshell; panels compares the panel layout")
    parser.add_argument("--position", choices=("TopLeft", "TopRight", "CloseToWidget"), default="TopRight",
                        help="choose the native popup location in the temporary profile; fail if it clips")
    parser.add_argument("--critical", action="store_true", help="update the same notification ID to critical urgency")
    args = parser.parse_args()
    args.output_parent.mkdir(parents=True, exist_ok=True)
    profile = Path(tempfile.mkdtemp(prefix="run-", dir=args.output_parent.resolve()))
    print(profile, flush=True)
    verify(args.package.resolve(), profile, args.palette, args.critical, args.position, args.layout)


if __name__ == "__main__":
    main()
