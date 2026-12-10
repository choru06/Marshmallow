#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Malformed service replies must not hide valid windows or report false success."""
import importlib.util
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("bridge_protocol", ROOT / "companion-shell/bridge.py")
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)
FIRST = "0_{11111111-1111-1111-1111-111111111111}"
SECOND = "0_{22222222-2222-2222-2222-222222222222}"


class BridgeProtocolTests(unittest.TestCase):
    def test_standalone_rejects_plasma_actions_before_external_calls(self):
        actions = [["windows"], ["home", ""], ["activate", FIRST], ["close", FIRST],
                   *[["settings", module] for module in bridge.SETTINGS_MODULES], ["shortcut", "Overview"],
                   ["notifier", "shell"], ["notifier", "plasma"], ["dnd", "on"], ["dnd", "off"]]
        for backend in ("kwin", "wayfire", "labwc", "hyprland", "niri", "ext-toplevel"):
            env = {"MARSHMALLOW_STANDALONE": "1", "MARSHMALLOW_COMPOSITOR": backend}
            with patch.dict(os.environ, env, clear=True), \
                 patch.object(bridge, "dbus") as dbus, patch.object(bridge, "output") as output, \
                 patch.object(bridge, "switch_notifier") as notifier, patch.object(bridge.subprocess, "Popen") as launch:
                for args in actions:
                    with self.subTest(backend=backend, args=args), self.assertRaises(bridge.BridgeError) as failure:
                        bridge.main(args)
                    self.assertEqual(failure.exception.code, "plasma-action-unsupported")
                self.assertIsNone(bridge.main(["prepare-notifications"]))
                self.assertIsNone(bridge.dnd())
                for call in (dbus, output, notifier, launch):
                    call.assert_not_called()

    def test_native_backlight_reads_without_process_and_confirms_logind_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, kind, maximum, current in (("raw0","raw",100,80),("firmware0","firmware",200,100)):
                device = root / name
                device.mkdir()
                for key, val in (("type",kind),("max_brightness",maximum),("brightness",current)):
                    (device / key).write_text(str(val))
            with patch.object(bridge,"SYS_BACKLIGHT",root), patch.dict(os.environ,{"MARSHMALLOW_STANDALONE":"1"},clear=True), patch.object(bridge.shutil,"which",return_value="/usr/bin/busctl"):
                with patch.object(bridge,"output") as output:
                    self.assertEqual(bridge.brightness(),50)
                    output.assert_not_called()
                def apply(args, **kwargs):
                    self.assertEqual(args[-4:],["ssu","backlight","firmware0","10"])
                    (root / "firmware0/brightness").write_text("10")
                    return ""
                with patch.object(bridge,"output",side_effect=apply):
                    self.assertEqual(bridge.main(["brightness","0"]),{"brightness":5})
                with patch.object(bridge,"output",return_value="") as output:
                    with self.assertRaises(bridge.BridgeError):
                        bridge.main(["brightness","80"])
                    self.assertEqual(output.call_count,1)
                with patch.object(bridge,"output",side_effect=subprocess.CalledProcessError(1,"busctl")) as output:
                    with self.assertRaises(bridge.BridgeError):
                        bridge.main(["brightness","80"])
                    self.assertEqual(output.call_count,1)

    def test_managed_session_client_reads_fragmented_status_and_rejects_invalid_frames(self):
        with tempfile.TemporaryDirectory() as runtime:
            folder=Path(runtime)/"mm-session-test"
            folder.mkdir(mode=0o700)
            endpoint=folder/"control"
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as server:
                server.bind(str(endpoint)); endpoint.chmod(0o600); server.listen(1)
                server.settimeout(2)
                failures=[]
                def reply():
                    try:
                        for parts in ((b"sta",b"lled\n"),(b"ready\naccepted\n",)):
                            conn,_=server.accept()
                            with conn:
                                conn.settimeout(1)
                                self.assertEqual(conn.recv(32),b"status\n")
                                for part in parts:
                                    conn.sendall(part)
                                    time.sleep(.02)
                    except BaseException as error:
                        failures.append(error)
                worker=threading.Thread(target=reply,daemon=True)
                worker.start()
                with patch.dict(os.environ,{"XDG_RUNTIME_DIR":runtime,"MARSHMALLOW_SESSION_CONTROL":str(endpoint)},clear=True):
                    self.assertEqual(bridge.managed_session_state(),"stalled")
                    self.assertEqual(bridge.managed_session_state(),"unavailable")
                worker.join(3)
                self.assertFalse(worker.is_alive())
                self.assertEqual(failures,[])

    def test_managed_session_logout_is_capability_gated(self):
        env = {"MARSHMALLOW_STANDALONE":"1","MARSHMALLOW_COMPOSITOR":"wayfire"}
        with patch.dict(os.environ,env,clear=True), patch.object(bridge,"standalone_locker",return_value=None), patch.object(bridge,"managed_session_request",side_effect=[True,True,False]) as request:
            self.assertEqual(bridge.capabilities()["session"],["logout"])
            self.assertIsNone(bridge.main(["session","logout"]))
            with self.assertRaises(bridge.BridgeError):
                bridge.main(["session","logout"])
            self.assertEqual([call.args[0] for call in request.call_args_list],["probe","logout","logout"])

    def test_suspend_context_checks_unique_owner_local_session_and_authorization(self):
        path="/org/freedesktop/login1/session/_32"
        with patch.object(bridge,"system_bus_scalar",side_effect=[":1.42",path,True,False,"yes"]) as bus:
            self.assertEqual(bridge.suspend_context(),(":1.42",path))
            self.assertEqual(bus.call_args.args[0][-1],"CanSuspend")
        for replies in ([":1.42",path,False],[":1.42",path,True,True],[":1.42",path,True,False,"challenge"],["org.freedesktop.login1"]):
            with patch.object(bridge,"system_bus_scalar",side_effect=replies):
                self.assertIsNone(bridge.suspend_context())

    def test_suspend_locks_first_and_rechecks_session_without_replaying(self):
        context=(":1.42","/org/freedesktop/login1/session/_32")
        with tempfile.TemporaryDirectory() as tmp:
            env={"MARSHMALLOW_STANDALONE":"1","MARSHMALLOW_SESSION_CONTROL":str(Path(tmp)/"control")}
            with patch.dict(os.environ,env,clear=True), patch.object(bridge,"standalone_locker",return_value=("swaylock","/usr/bin/swaylock")), patch.object(bridge,"managed_session_request",return_value=True):
                with patch.object(bridge,"suspend_context",side_effect=[context,context]),patch.object(bridge,"start_swaylock_for_suspend") as lock,patch.object(bridge,"output") as output:
                    lock.return_value.poll.return_value = None
                    def suspend(args,**kwargs):
                        lock.assert_called_once_with("/usr/bin/swaylock")
                        self.assertEqual(args[-3:],["Suspend","b","false"])
                        self.assertIn(":1.42",args)
                        return ""
                    output.side_effect=suspend
                    bridge.main(["session","suspend"])
                    output.assert_called_once()
                with patch.object(bridge,"suspend_context",side_effect=[context,None]),patch.object(bridge,"start_swaylock_for_suspend") as lock,patch.object(bridge,"output") as output:
                    with self.assertRaises(bridge.BridgeError):
                        bridge.main(["session","suspend"])
                    lock.assert_called_once(); output.assert_not_called()
                with patch.object(bridge,"suspend_context",return_value=context),patch.object(bridge,"start_swaylock_for_suspend",side_effect=bridge.BridgeError("lock-unconfirmed","failed")),patch.object(bridge,"output") as output:
                    with self.assertRaises(bridge.BridgeError):
                        bridge.main(["session","suspend"])
                    output.assert_not_called()

    def test_standalone_pairing_probes_kwin_only_and_retries_pending(self):
        env = {"MARSHMALLOW_STANDALONE": "1", "MARSHMALLOW_COMPOSITOR": "kwin"}
        with patch.dict(os.environ, env, clear=True), patch.object(bridge, "pairing_available", side_effect=[None, True, False]) as pairing, patch.object(bridge, "standalone_locker", return_value=None):
            first = bridge.capabilities()
            self.assertFalse(first["pairing"])
            self.assertEqual(first["pending"], ["pairing"])
            self.assertTrue(bridge.capabilities()["pairing"])
            self.assertFalse(bridge.capabilities()["pairing"])
            os.environ["MARSHMALLOW_COMPOSITOR"] = "wayfire"
            self.assertFalse(bridge.capabilities()["pairing"])
            self.assertEqual(pairing.call_count, 3)

    def test_standalone_lock_selects_only_known_native_locker(self):
        env = {"MARSHMALLOW_STANDALONE": "1", "WAYLAND_DISPLAY": "wayland-0", "MARSHMALLOW_COMPOSITOR": "kwin"}
        context = (":1.42", "/org/freedesktop/login1/session/_32")
        with patch.dict(os.environ, env, clear=True), patch.object(bridge, "local_session", return_value=context), \
             patch.object(bridge, "screensaver_binding", return_value=":1.9"), \
             patch.object(bridge, "dbus", side_effect=[False, False, None, True]) as bus:
            bridge.main(["session", "lock"])
            self.assertEqual([call.args[3] for call in bus.call_args_list], ["GetActive", "GetActive", "Lock", "GetActive"])
            self.assertTrue(all(call.args[0] == ":1.9" for call in bus.call_args_list))
        with patch.dict(os.environ, {**env, "MARSHMALLOW_COMPOSITOR": "wayfire"}, clear=True), patch.object(bridge.shutil, "which", return_value="/usr/bin/swaylock"), patch.object(bridge, "local_session", return_value=None), patch.object(bridge.subprocess, "run") as run:
            self.assertEqual(bridge.capabilities()["session"], ["lock"])
            bridge.main(["session", "lock"])
            self.assertEqual(run.call_args.args[0], ["/usr/bin/swaylock", "--daemonize", "--color", "f9eef1", "--ring-color", "a64368"])
            self.assertTrue(run.call_args.kwargs["check"])
            with self.assertRaisesRegex(bridge.BridgeError, "종료"):
                bridge.main(["session", "shutdown"])
            self.assertEqual(run.call_count, 1)

    def test_screensaver_binding_rejects_other_session_and_invalid_identity(self):
        context = (":1.42", "/org/freedesktop/login1/session/_32")
        for replies, path, expected in (
            ([":1.9", 123], context[1], ":1.9"),
            ([":1.9", 123], "/org/freedesktop/login1/session/_99", None),
            (["org.freedesktop.ScreenSaver"], context[1], None),
            ([":1.9", True], context[1], None),
            ([":1.9", 0], context[1], None),
            ([":1.9", 2**32], context[1], None),
        ):
            with self.subTest(replies=replies, path=path), \
                 patch.object(bridge, "dbus", side_effect=replies) as bus, \
                 patch.object(bridge, "system_bus_scalar", return_value=path) as system:
                self.assertEqual(bridge.screensaver_binding(context), expected)
                self.assertEqual(bus.call_args_list[0].args[3:], ("GetNameOwner", "s", bridge.SCREENSAVER))
                if len(replies) == 2 and type(replies[1]) is int and 0 < replies[1] < 2**32:
                    self.assertEqual(system.call_args.args[0], ["call", context[0], bridge.LOGIN1_PATH,
                                     bridge.LOGIN1_MANAGER, "GetSessionByPID", "u", str(replies[1])])
                else:
                    system.assert_not_called()
        with patch.object(bridge, "dbus") as bus:
            self.assertIsNone(bridge.screensaver_binding(None))
            bus.assert_not_called()

    def test_kwin_suspend_rejects_foreign_replaced_or_unlocked_service(self):
        context = (":1.42", "/org/freedesktop/login1/session/_32")
        with tempfile.TemporaryDirectory() as tmp:
            env = {"MARSHMALLOW_STANDALONE": "1", "MARSHMALLOW_COMPOSITOR": "kwin",
                   "WAYLAND_DISPLAY": "wayland-0", "MARSHMALLOW_SESSION_CONTROL": str(Path(tmp) / "control")}
            for mode in ("foreign", "replaced", "unlocked", "normal"):
                owner, active = ":1.9", True
                calls = []
                def bus(service, path, interface, method, *args):
                    calls.append((service, method))
                    if method == "GetNameOwner":
                        return owner
                    if method == "GetConnectionUnixProcessID":
                        return 123
                    if method == "GetActive":
                        return active
                    raise AssertionError(method)
                def context_after_lock():
                    nonlocal owner, active
                    if mode == "replaced":
                        owner = ":1.10"
                    if mode == "unlocked":
                        active = False
                    return context
                with self.subTest(mode=mode), patch.dict(os.environ, env, clear=True), \
                     patch.object(bridge, "local_session", return_value=context), \
                     patch.object(bridge, "managed_session_request", return_value=True), \
                     patch.object(bridge, "suspend_context") as suspend, \
                     patch.object(bridge, "dbus", side_effect=bus), \
                     patch.object(bridge, "system_bus_scalar", return_value=context[1] if mode != "foreign" else "/org/freedesktop/login1/session/_99"), \
                     patch.object(bridge, "output") as power:
                    # Execute the state transition only on the post-lock query.
                    seen = []
                    def recheck():
                        seen.append(True)
                        return context if len(seen) == 1 else context_after_lock()
                    suspend.side_effect = recheck
                    if mode == "normal":
                        bridge.main(["session", "suspend"])
                        power.assert_called_once()
                        self.assertTrue(all(service == ":1.9" for service, method in calls if method == "GetActive"))
                    else:
                        with self.assertRaises(bridge.BridgeError):
                            bridge.main(["session", "suspend"])
                        power.assert_not_called()
                    if mode == "foreign":
                        self.assertNotIn("GetActive", [method for _, method in calls])

    def test_standalone_lock_unavailable_or_failed_never_reports_success(self):
        env = {"MARSHMALLOW_STANDALONE": "1", "WAYLAND_DISPLAY": "wayland-0", "MARSHMALLOW_COMPOSITOR": "wayfire"}
        with patch.dict(os.environ, {**env, "MARSHMALLOW_LOCKER": "arbitrary-command"}, clear=True), patch.object(bridge, "local_session", return_value=None), patch.object(bridge.subprocess, "run") as run:
            self.assertEqual(bridge.capabilities()["session"], [])
            with self.assertRaises(bridge.BridgeError):
                bridge.main(["session", "lock"])
            run.assert_not_called()
        with patch.dict(os.environ, env, clear=True), patch.object(bridge.shutil, "which", return_value="/usr/bin/swaylock"), patch.object(bridge.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "swaylock")):
            with self.assertRaises(bridge.BridgeError) as error:
                bridge.main(["session", "lock"])
            self.assertEqual(error.exception.code, "lock-unconfirmed")

    def test_disconnect_wifi_validates_exact_activation_and_confirms_removal(self):
        target = "11111111-1111-1111-1111-111111111111"
        other = "22222222-2222-2222-2222-222222222222"
        path = "/org/freedesktop/NetworkManager/ActiveConnection/"
        token = target + "@7"
        remaining = f"{other}:802-3-ethernet:{path}8\n"
        active = f"{target}:802-11-wireless:{path}7\n" + remaining
        rejoined = f"{target}:802-11-wireless:{path}9\n" + remaining
        listing = ["nmcli", "-t", "-f", "UUID,TYPE,ACTIVE-PATH", "connection", "show", "--active"]
        command = ["nmcli", "--wait", "8", "connection", "down", "apath", path + "7"]
        radio = {"enabled": True, "state": "disconnected", "name": ""}
        saved = [{"name": "Home", "active": False}]
        with patch.object(bridge, "output", side_effect=[active, "", remaining]) as run, \
                patch.object(bridge, "wifi", return_value=radio), \
                patch.object(bridge, "wifi_list", return_value=saved):
            self.assertEqual(bridge.main(["wifi-disconnect", token]), {"wifi": radio, "wifiList": saved})
            self.assertEqual([call.args[0] for call in run.call_args_list], [listing, command, listing])

        for observed in (remaining, rejoined, f"{target}:802-3-ethernet:{path}7\n",
                         active + f"{target}:802-11-wireless:{path}9\n",
                         active + f"{other}:802-11-wireless:{path}7\n", "invalid\n"):
            with self.subTest(observed=observed), patch.object(bridge, "output", return_value=observed) as run:
                with self.assertRaises(bridge.BridgeError):
                    bridge.main(["wifi-disconnect", token])
                run.assert_called_once_with(listing)

        for after in (active, rejoined, "invalid\n", OSError("read failed")):
            with self.subTest(after=after), patch.object(bridge, "output", side_effect=[active, "", after]) as run:
                with self.assertRaises(bridge.BridgeError) as error:
                    bridge.main(["wifi-disconnect", token])
                self.assertEqual(error.exception.code, "wifi-disconnect-unconfirmed")
                self.assertEqual(run.call_count, 3)

        with patch.object(bridge, "output", side_effect=[active, subprocess.TimeoutExpired(command, 10)]) as run:
            with self.assertRaises(bridge.BridgeError):
                bridge.main(["wifi-disconnect", token])
            self.assertEqual(run.call_count, 2, "never retry a disconnect")

    def test_invalid_connection_targets_never_reach_a_device_tool(self):
        with patch.object(bridge, "output") as output:
            for name in ("", "a" * 257, "bad\0profile", "bad\nprofile", "bad\rprofile", None):
                with self.subTest(name=name), self.assertRaisesRegex(bridge.BridgeError, "Wi-Fi"):
                    bridge.main(["wifi-connect", name])
            uuid = "11111111-1111-1111-1111-111111111111"
            for target in ("", "--help", "Home", uuid, uuid + "@0", uuid + "@07", uuid + "@٧", uuid + "@7\n", None):
                with self.subTest(target=target), self.assertRaises(bridge.BridgeError):
                    bridge.main(["wifi-disconnect", target])
            for address in ("", "01:23:45:67:89:0G", "01:23:45:67:89:AB\n", "--help", "001122334455", None):
                for verb in ("bt-connect", "bt-disconnect"):
                    with self.subTest(verb=verb, address=address), self.assertRaisesRegex(bridge.BridgeError, "블루투스"):
                        bridge.main([verb, address])
            for verb in ("wifi-list", "bt-list", "sinks"):
                with self.subTest(verb=verb), self.assertRaises(ValueError):
                    bridge.main([verb, "extra"])
            output.assert_not_called()

    def test_settings_launches_only_known_modules_without_waiting_for_the_window(self):
        with patch.object(bridge, "settings_modules", return_value=list(bridge.SETTINGS_MODULES)), \
                patch.object(bridge.subprocess, "Popen") as launch:
            for module in bridge.SETTINGS_MODULES:
                self.assertIsNone(bridge.main(["settings", module]))
                launch.assert_called_with(["systemsettings", module], stdin=subprocess.DEVNULL,
                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                          start_new_session=True)
            launch.reset_mock()
            with self.assertRaises(ValueError):
                bridge.main(["settings", "--help"])
            launch.assert_not_called()

    def test_input_settings_are_discovered_and_rechecked_before_launch(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            apps = root / "applications"
            apps.mkdir()
            modules = ("kcm_keys", "kcm_keyboard", "kcm_mouse", "kcm_touchpad")
            for name in (*modules, "arbitrary"):
                (apps / (name + ".desktop")).touch()
            with patch.dict(os.environ, {"XDG_DATA_DIRS": temp}, clear=True), \
                    patch.object(bridge.shutil, "which", return_value="/usr/bin/systemsettings"), \
                    patch.object(bridge, "shortcut_names", return_value=[]), \
                    patch.object(bridge, "pairing_available", return_value=False), \
                    patch.object(bridge.subprocess, "Popen") as launch:
                self.assertEqual(bridge.capabilities()["modules"], list(modules))
                for name in modules:
                    self.assertIsNone(bridge.main(["settings", name]))
                    launch.assert_called_with(["systemsettings", name], stdin=subprocess.DEVNULL,
                                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                              start_new_session=True)
                launch.reset_mock()
                (apps / "kcm_touchpad.desktop").unlink()
                self.assertNotIn("kcm_touchpad", bridge.capabilities()["modules"])
                with self.assertRaises(bridge.BridgeError) as error:
                    bridge.main(["settings", "kcm_touchpad"])
                self.assertEqual(error.exception.code, "settings-unavailable")
                with self.assertRaises(ValueError):
                    bridge.main(["settings", "arbitrary"])
                launch.assert_not_called()
            with patch.dict(os.environ, {"XDG_DATA_DIRS": temp}, clear=True), \
                    patch.object(bridge.shutil, "which", return_value=None), \
                    patch.object(bridge.subprocess, "Popen") as launch:
                self.assertEqual(bridge.settings_modules(), [])
                with self.assertRaises(bridge.BridgeError):
                    bridge.main(["settings", "kcm_keys"])
                launch.assert_not_called()

    def test_startup_apps_are_profile_local_and_launch_once_per_login(self):
        launches = []
        class App:
            def __init__(self, key, show=True, works=True):
                self.key, self.show, self.works = key, show, works
            def get_id(self): return self.key
            def should_show(self): return self.show
            def get_display_name(self): return self.key
            def get_executable(self): return "fixture"
            def launch(self, files, context):
                launches.append(self.key)
                return self.works
        a, b, hidden = App("a.desktop"), App("b.desktop", works=False), App("hidden.desktop", show=False)
        apps = {app.key:app for app in (a,b,hidden)}
        class Provider:
            class AppInfo:
                @staticmethod
                def get_all(): return list(apps.values())
            class DesktopAppInfo:
                @staticmethod
                def new(key): return apps.get(key)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            config = root / "config"
            config.mkdir(mode=0o700)
            session = root / "mm-session-first"
            session.mkdir(mode=0o700)
            other = root / "other"
            other.mkdir(mode=0o700)
            unrelated = config / "autostart"
            unrelated.mkdir()
            (unrelated / "existing.desktop").write_text("unchanged")
            env = {"MARSHMALLOW_STANDALONE":"1", "MARSHMALLOW_STARTUP_APPS":"1",
                   "XDG_CONFIG_HOME":str(config), "MARSHMALLOW_SESSION_CONTROL":str(session / "control")}
            with patch.dict(os.environ, env, clear=True), patch.object(bridge, "managed_session_request", return_value=True), \
                    patch.object(bridge, "startup_api", return_value=Provider):
                self.assertEqual(bridge.main(["startup-apps"])["selected"], [])
                with self.assertRaises(bridge.BridgeError) as error:
                    bridge.main(["startup-apps","add","a.desktop","[]"])
                self.assertEqual(error.exception.code, "startup-not-ready")
                self.assertEqual(bridge.main(["startup-apps-run"])["failed"], [])
                self.assertEqual(launches, [])
                self.assertEqual(bridge.main(["startup-apps","add","a.desktop","[]"])["selected"][0]["id"], "a.desktop")
                for key, expected in (("b.desktop","[]"),("hidden.desktop",'["a.desktop"]'),("../bad.desktop",'["a.desktop"]')):
                    with self.assertRaises(bridge.BridgeError):
                        bridge.main(["startup-apps","add",key,expected])
                bridge.main(["startup-apps","add","b.desktop",'["a.desktop"]'])
                self.assertTrue(bridge.main(["startup-apps-run"])["alreadyStarted"])
                self.assertEqual(launches, [], "edits never run in the current login")
                # A new supervisor directory represents a new login.
                second = root / "mm-session-second"
                second.mkdir(mode=0o700)
                os.environ["MARSHMALLOW_SESSION_CONTROL"] = str(second / "control")
                self.assertEqual(bridge.main(["startup-apps-run"])["failed"], ["b.desktop"])
                self.assertEqual(launches, ["a.desktop","b.desktop"])
                self.assertTrue(bridge.main(["startup-apps-run"])["alreadyStarted"])
                self.assertEqual(launches, ["a.desktop","b.desktop"])
                del apps["b.desktop"]
                self.assertFalse(bridge.main(["startup-apps"])["selected"][1]["available"])
                bridge.main(["startup-apps","remove","b.desktop",'["a.desktop","b.desktop"]'])
                self.assertEqual(json.loads((config / "marshmallow-startup-apps.json").read_text()), ["a.desktop"])
                self.assertEqual((config / "marshmallow-startup-apps.json").stat().st_mode & 0o777, 0o600)
                self.assertEqual((unrelated / "existing.desktop").read_text(), "unchanged")
                os.environ["XDG_CONFIG_HOME"] = str(other)
                self.assertEqual(bridge.main(["startup-apps"])["selected"], [])
                os.environ["MARSHMALLOW_STARTUP_APPS"] = "0"
                with self.assertRaises(bridge.BridgeError):
                    bridge.main(["startup-apps"])

    def test_startup_run_resolves_only_selected_visible_apps(self):
        opened, launched = [], []
        class App:
            def __init__(self, key, visible=True, executable="fixture"):
                self.key, self.visible, self.executable = key, visible, executable
            def get_id(self): return self.key
            def should_show(self): return self.visible
            def get_executable(self): return self.executable
            def launch(self, files, context):
                launched.append(self.key)
                return True
        apps = {key: App(key) for key in ["a.desktop", "b.desktop"] +
                [f"unused-{index}.desktop" for index in range(100)]}
        apps["hidden.desktop"] = App("hidden.desktop", visible=False)
        apps["broken.desktop"] = App("broken.desktop", executable="")
        class Provider:
            class AppInfo:
                @staticmethod
                def get_all(): return list(apps.values()) + [App(None), App([])]
            class DesktopAppInfo:
                @staticmethod
                def new(key):
                    opened.append(key)
                    return apps.get(key)
        ids = ["b.desktop", "missing.desktop", "hidden.desktop", "broken.desktop", "a.desktop"]
        with tempfile.TemporaryDirectory() as temp:
            session = Path(temp)
            with patch.dict(os.environ, {"MARSHMALLOW_SESSION_CONTROL": str(session / "control")}), \
                    patch.object(bridge, "startup_context", return_value=session), \
                    patch.object(bridge, "startup_read", return_value=ids), \
                    patch.object(bridge, "startup_api", return_value=Provider), \
                    patch.object(bridge, "managed_session_request", return_value=True):
                self.assertEqual(bridge.startup_run(), {"alreadyStarted": False,
                    "failed": ["missing.desktop", "hidden.desktop", "broken.desktop"]})
                self.assertEqual(launched, ["b.desktop", "a.desktop"])
                self.assertEqual(opened, ["a.desktop", "b.desktop", "broken.desktop"])
                self.assertTrue((session / "startup-apps.ready").is_file())
                self.assertTrue(bridge.startup_run()["alreadyStarted"])
                self.assertEqual(launched, ["b.desktop", "a.desktop"])
        # The settings list must still include every eligible unselected app.
        opened.clear()
        catalog = bridge.startup_catalog(Provider)
        self.assertEqual(len(catalog), 102)
        self.assertEqual(len(opened), 103)

    def test_startup_catalog_stops_after_all_selected_apps_are_validated(self):
        from types import SimpleNamespace
        from unittest.mock import Mock

        bad = Mock()
        bad.get_id.return_value = "a.desktop"
        bad.should_show.return_value = False
        good = Mock()
        good.get_id.return_value = "a.desktop"
        good.should_show.return_value = True
        good.get_executable.return_value = "fixture"

        def rows():
            yield bad
            yield good
            self.fail("catalog traversed beyond the last validated selection")

        api = SimpleNamespace(AppInfo=SimpleNamespace(get_all=Mock(side_effect=rows)),
                              DesktopAppInfo=SimpleNamespace(new=Mock(return_value=good)))
        self.assertEqual(bridge.startup_catalog(api, selected=[]), {})
        api.AppInfo.get_all.assert_not_called()
        self.assertEqual(bridge.startup_catalog(api, selected=["a.desktop"]), {"a.desktop": good})
        api.DesktopAppInfo.new.assert_called_once_with("a.desktop")

    def test_startup_snapshot_reads_each_label_once_and_keeps_order_and_limit(self):
        from unittest.mock import Mock

        apps = {}
        for i in range(305):
            app = Mock()
            app.get_display_name.return_value = f"앱 {i:03d}"
            apps[f"app-{i:03d}.desktop"] = app
        ids = ["app-001.desktop", "missing.desktop"]
        result = bridge.startup_snapshot(ids, apps)
        self.assertEqual(result["selected"], [
            {"id": ids[0], "label": "앱 001", "available": True},
            {"id": ids[1], "label": ids[1], "available": False}])
        self.assertEqual(len(result["apps"]), 300)
        self.assertEqual(result["apps"][0]["id"], "app-000.desktop")
        self.assertEqual(result["apps"][-1]["id"], "app-300.desktop")
        self.assertTrue(result["truncated"])
        for app in apps.values():
            app.get_display_name.assert_called_once()

    def test_startup_apps_reject_corrupt_and_linked_storage(self):
        with tempfile.TemporaryDirectory() as temp:
            config = Path(temp)
            target = config / "marshmallow-startup-apps.json"
            target.write_text('["a.desktop","a.desktop"]')
            target.chmod(0o600)
            with self.assertRaises(bridge.BridgeError):
                bridge.startup_read(config)
            target.unlink()
            sentinel = config / "sentinel"
            sentinel.write_text("untouched")
            target.symlink_to(sentinel)
            with self.assertRaises(OSError):
                bridge.startup_read(config)
            self.assertEqual(sentinel.read_text(), "untouched")

    def test_plasma_session_actions_follow_xdg_data_dirs_rules(self):
        # XDG: an empty XDG_DATA_DIRS means the default, and relative entries are
        # ignored rather than resolved against the helper's working directory.
        service = "dbus-1/services/org.kde.LogoutPrompt.service"
        for value, present in (("", "/usr/share/" + service),
                               ("share:/usr/share", "share/" + service)):
            with self.subTest(xdg_data_dirs=value), \
                    patch.dict(os.environ, {"XDG_DATA_DIRS": value}, clear=True), \
                    patch.object(bridge.shutil, "which", return_value=None), \
                    patch.object(bridge, "shortcut_names", return_value=[]), \
                    patch.object(bridge, "pairing_available", return_value=False), \
                    patch.object(bridge.os.path, "isfile", side_effect=lambda path: path == present):
                expected = ["logout", "reboot", "shutdown"] if present.startswith("/") else []
                self.assertEqual(bridge.capabilities()["session"], expected)

    def test_default_app_selection_revalidates_and_never_launches_an_app(self):
        class App:
            def __init__(self, key, label, show=True, uris=True):
                self.key, self.label, self.show, self.uris = key, label, show, uris
            def get_id(self): return self.key
            def get_display_name(self): return self.label
            def should_show(self): return self.show
            def supports_uris(self): return self.uris
            def set_as_default_for_type(self, mime):
                writes.append((mime, self.key))
                current[mime] = self
                return True
        mime = "application/pdf"
        a, b = App("a.desktop", "A"), App("b.desktop", "B")
        hidden = App("hidden.desktop", "Hidden", show=False)
        invalid = App("../unsafe.desktop", "Invalid")
        writes, current = [], {mime: a}
        class Provider:
            @staticmethod
            def get_default_for_type(mime, uris): return current.get(mime)
            @staticmethod
            def get_recommended_for_type(mime): return [a, b, hidden, invalid, b]
        with tempfile.TemporaryDirectory() as tmp, \
                patch.dict(os.environ, {"XDG_RUNTIME_DIR": tmp, "MARSHMALLOW_STANDALONE": "1"}, clear=True), \
                patch.object(bridge, "default_app_api", return_value=Provider):
            result = bridge.main(["default-app", mime])
            self.assertEqual(result["current"]["id"], "a.desktop")
            self.assertEqual([row["id"] for row in result["apps"]], ["a.desktop", "b.desktop"])
            for args in (["set-default-app", mime, "b.desktop", ""],
                         ["set-default-app", mime, "hidden.desktop", "a.desktop"],
                         ["set-default-app", mime, "../unsafe.desktop", "a.desktop"],
                         ["set-default-app", "application/x-executable", "b.desktop", "a.desktop"]):
                with self.subTest(args=args), self.assertRaises(bridge.BridgeError):
                    bridge.main(args)
            self.assertEqual(writes, [])
            result = bridge.main(["set-default-app", mime, "b.desktop", "a.desktop"])
            self.assertEqual(result["current"]["id"], "b.desktop")
            self.assertEqual(writes, [(mime, "b.desktop")])
            bridge.main(["set-default-app", mime, "b.desktop", "b.desktop"])
            self.assertEqual(len(writes), 1)
            with patch.object(a, "set_as_default_for_type", return_value=True):
                with self.assertRaises(bridge.BridgeError) as error:
                    bridge.main(["set-default-app", mime, "a.desktop", "b.desktop"])
                self.assertEqual(error.exception.code, "association-unconfirmed")
            lock = Path(tmp) / "marshmallow-default-apps.lock"
            with lock.open("rb") as fd:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with self.assertRaises(bridge.BridgeError):
                    bridge.main(["set-default-app", mime, "a.desktop", "b.desktop"])
            self.assertEqual(len(writes), 1)
            scheme = "x-scheme-handler/https"
            b.uris = False
            self.assertEqual([row["id"] for row in bridge.main(["default-app", scheme])["apps"]], ["a.desktop"])

    def reply(self, payload):
        with patch.object(bridge, "output", return_value=json.dumps(payload)):
            return bridge.dbus("service", "/path", "interface", "method")

    def test_rejects_invalid_dbus_envelopes(self):
        for payload in (None, 1, "text", [], {}, {"data": None}, {"data": "not a list"}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                self.reply(payload)

    def test_void_and_empty_dbus_replies_are_supported(self):
        self.assertIsNone(self.reply({"type": "", "data": []}))
        with patch.object(bridge, "output", return_value=""):
            self.assertIsNone(bridge.dbus("s", "/p", "i", "m"))

    def test_dbus_preserves_nested_response(self):
        rows = [[FIRST, "문서", "org.kde.kate"]]
        self.assertEqual(self.reply({"type": "a(sss)", "data": [rows]}), rows)

    def test_one_bad_window_does_not_hide_valid_windows(self):
        rows = [None, [], [FIRST], "not a row", [FIRST, 3, "icon"],
                [FIRST, "나 문서", "kate"], [FIRST, "duplicate", "kate"],
                ["not a UUID", "bad id", "icon"], [SECOND, "", ""],
                [SECOND, "가 파일", "dolphin"]]
        with patch.object(bridge, "dbus", return_value=rows):
            result = bridge.windows()
        self.assertEqual([row["id"] for row in result], [SECOND, FIRST])
        self.assertEqual([row["title"] for row in result], ["가 파일", "나 문서"])

    def test_missing_window_icons_are_looked_up_concurrently_by_uuid(self):
        ids = [f"0_{{{i:08x}-1111-1111-1111-111111111111}}" for i in range(1, 7)]
        rows = [[ident, str(9 - i), ""] for i, ident in enumerate(ids[:5])]
        rows.append([ids[5], "0", "existing"])
        barrier = threading.Barrier(4)
        lock = threading.Lock()
        active = peak = 0

        def lookup(ident):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            try:
                if ident in ids[:4]:
                    barrier.wait(timeout=5)
                return "" if ident == ids[2] else "app-" + str(ids.index(ident))
            finally:
                with lock:
                    active -= 1

        with patch.object(bridge, "dbus", return_value=rows), \
                patch.object(bridge, "window_app_id", side_effect=lookup) as query:
            result = bridge.windows()
        self.assertEqual(peak, 4)
        self.assertEqual(query.call_count, 5)
        self.assertEqual({call.args[0] for call in query.call_args_list}, set(ids[:5]))
        self.assertEqual([row["id"] for row in result], list(reversed(ids)))
        self.assertNotIn("appId", result[0])
        self.assertEqual({row["id"]: row["appId"] for row in result[1:]},
                         {ident: "" if i == 2 else "app-" + str(i)
                          for i, ident in enumerate(ids[:5])})

    def test_one_missing_window_icon_needs_no_worker_pool(self):
        with patch.object(bridge, "dbus", return_value=[[FIRST, "one", ""], [SECOND, "two", "icon"]]), \
                patch.object(bridge, "window_app_id", return_value="app") as lookup, \
                patch.object(bridge, "ThreadPoolExecutor") as pool:
            rows = bridge.windows()
        pool.assert_not_called()
        lookup.assert_called_once_with(FIRST)
        self.assertEqual(rows[0]["appId"], "app")
        self.assertNotIn("appId", rows[1])

    def test_invalid_window_collection_is_reported(self):
        for value in (None, {}, "windows"):
            with self.subTest(value=value), patch.object(bridge, "dbus", return_value=value):
                with self.assertRaises(ValueError):
                    bridge.windows()

    def test_missing_app_identity_is_optional(self):
        for value in (None, [], "not a map", {"desktopFile": {"data": None}}):
            with self.subTest(value=value), patch.object(bridge, "dbus", return_value=value):
                self.assertEqual(bridge.window_app_id(FIRST), "")

    def test_variant_app_identity_uses_desktop_filename(self):
        with patch.object(bridge, "dbus", return_value={
                "desktopFile": {"type": "s", "data": "/apps/org.kde.kate.desktop"}}):
            self.assertEqual(bridge.window_app_id(FIRST), "org.kde.kate")

    def test_shortcuts_filter_non_strings(self):
        with patch.object(bridge, "dbus", return_value=[None, "Overview", {}, "Show Desktop"]):
            self.assertEqual(bridge.shortcut_names(), ["Overview", "Show Desktop"])

    def test_workspace_shortcuts_are_allowlisted_and_rechecked(self):
        for name in bridge.WORKSPACE_SHORTCUTS:
            with self.subTest(name=name), patch.object(bridge, "shortcut_names", return_value=[name]), \
                    patch.object(bridge, "dbus", return_value=None) as call:
                bridge.main(["shortcut", name])
                call.assert_called_once_with("org.kde.kglobalaccel", "/component/kwin",
                                             "org.kde.kglobalaccel.Component", "invokeShortcut", "s", name)
            with patch.object(bridge, "shortcut_names", return_value=[]), patch.object(bridge, "dbus") as call:
                with self.assertRaises(ValueError):
                    bridge.main(["shortcut", name])
                call.assert_not_called()
        with patch.object(bridge, "dbus") as call:
            with self.assertRaises(ValueError):
                bridge.main(["shortcut", "arbitrary command"])
            call.assert_not_called()

    def test_invalid_shortcut_list_disables_only_shortcuts(self):
        for value in (None, {}, "Overview"):
            with self.subTest(value=value), patch.object(bridge, "dbus", return_value=value), \
                    patch.object(bridge, "pairing_available", return_value=False), \
                    patch.object(bridge.shutil, "which", return_value=None):
                capabilities = bridge.capabilities()
                self.assertEqual(capabilities["shortcuts"], [])
                self.assertEqual(capabilities["homeAction"], "")
                self.assertIn("notifications", capabilities)

    def test_unanswered_probes_are_pending_not_absent(self):
        busy = subprocess.CalledProcessError(1, ["busctl"])
        for failure, pending in ((busy, ["shortcuts"]), (subprocess.TimeoutExpired(["busctl"], 4), ["shortcuts"]),
                                 (ValueError("Invalid shortcut list"), [])):
            with self.subTest(failure=type(failure).__name__), \
                    patch.object(bridge, "shortcut_names", side_effect=failure), \
                    patch.object(bridge, "pairing_available", return_value=False), \
                    patch.object(bridge.shutil, "which", return_value=None):
                capabilities = bridge.capabilities()
                self.assertEqual(capabilities["shortcuts"], [])
                self.assertEqual(capabilities["pending"], pending)
        with patch.object(bridge, "shortcut_names", return_value=["Overview"]), \
                patch.object(bridge, "pairing_available", return_value=None), \
                patch.object(bridge.shutil, "which", return_value=None):
            capabilities = bridge.capabilities()
            self.assertIs(capabilities["pairing"], False)
            self.assertEqual(capabilities["pending"], ["pairing"])

    def test_pairing_probe_distinguishes_a_silent_kwin(self):
        with patch.dict(bridge.os.environ, {"WAYLAND_DISPLAY": "wayland-0", "DBUS_SESSION_BUS_ADDRESS": "unix:x"}), \
                patch.object(bridge.importlib.util, "find_spec", return_value=object()):
            for failure, expected in ((subprocess.CalledProcessError(1, ["busctl"]), None),
                                      (subprocess.TimeoutExpired(["busctl"], 4), None),
                                      (FileNotFoundError("busctl"), False)):
                with self.subTest(failure=type(failure).__name__), \
                        patch.object(bridge, "output", side_effect=failure):
                    self.assertIs(bridge.pairing_available(), expected)
            with patch.object(bridge, "output", return_value=".loadScript\n.unloadScript\n"):
                self.assertIs(bridge.pairing_available(), True)

    def test_home_never_invokes_a_shortcut_from_a_string_reply(self):
        with patch.object(bridge, "dbus", return_value="Show Desktop") as call:
            with self.assertRaises(ValueError):
                bridge.main(["home", ""])
            self.assertEqual(call.call_count, 1)

    def test_plasma_helper_failure_propagates(self):
        with tempfile.TemporaryDirectory() as folder:
            shell = Path(folder)
            (shell / "notification-center").mkdir()
            (shell / "notification-center/open_history.py").write_text("", encoding="utf-8")
            failure = subprocess.CalledProcessError(2, ["helper"])
            with patch.object(bridge, "SHELL_DIR", shell), \
                    patch.object(bridge.subprocess, "run", side_effect=failure) as run:
                with self.assertRaises(subprocess.CalledProcessError):
                    bridge.switch_notifier("plasma")
                self.assertTrue(run.call_args.kwargs["check"])

    def test_missing_notification_helper_is_reported(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(bridge, "SHELL_DIR", Path(folder)):
            with self.assertRaises(ValueError):
                bridge.switch_notifier("plasma")

    def test_failed_plasma_restart_is_not_reported_as_success(self):
        with patch.object(bridge, "notifier", return_value="plasma"), \
                patch.object(bridge, "dbus", return_value='{"status":"ready","removed":1,"panels":0}'), \
                patch.object(bridge, "quiet", return_value="active\n"), \
                patch.object(bridge.subprocess, "run", side_effect=subprocess.CalledProcessError(1, ["systemctl"])) as run:
            with self.assertRaises(subprocess.CalledProcessError):
                bridge.switch_notifier("shell")
            self.assertTrue(run.call_args.kwargs["check"])

    def notifier_switch(self, script_reply, *, startup, active="active\n"):
        with patch.object(bridge, "notifier", return_value="plasma"), \
                patch.object(bridge, "dbus", return_value=script_reply) as call, \
                patch.object(bridge, "quiet", return_value=active), \
                patch.object(bridge.subprocess, "run") as run:
            try:
                bridge.switch_notifier("shell", startup=startup)
                error = None
            except bridge.BridgeError as err:
                error = err
        self.assertEqual(call.call_args.args[3], "evaluateScript")
        self.assertEqual(call.call_args.args[-1], bridge.DROP_PLASMA_WIDGETS)
        return run, error

    @staticmethod
    def dropped(removed, panels=0, status="ready"):
        return json.dumps({"status": status, "removed": removed, "panels": panels})

    def test_startup_restarts_plasma_only_when_a_widget_was_removed(self):
        for reply in (self.dropped(0, 1), self.dropped(0), self.dropped(0, 0, "unmanaged"),
                      None, "", "unexpected", '{"status":"ready"}'):
            with self.subTest(reply=reply):
                run, error = self.notifier_switch(reply, startup=True)
                run.assert_not_called()
                self.assertIsNone(error)
        run, error = self.notifier_switch(self.dropped(1), startup=True)
        self.assertEqual(run.call_args.args[0], ["systemctl", "--user", "restart", "plasma-plasmashell.service"])
        run, error = self.notifier_switch(self.dropped(1), startup=True, active="inactive\n")
        run.assert_not_called()
        self.assertIsNone(error)

    def test_switch_names_the_panel_tray_instead_of_a_useless_restart(self):
        run, error = self.notifier_switch(self.dropped(0, 1), startup=False)
        run.assert_not_called()
        self.assertEqual(error.code, "plasma-panel")
        self.assertIn("시스템 트레이", error.message)
        # Without panels a restart releases a service kept from an earlier removal.
        run, error = self.notifier_switch(self.dropped(0), startup=False)
        self.assertIsNone(error)
        run.assert_called_once_with(["systemctl", "--user", "restart", "plasma-plasmashell.service"],
                                    capture_output=True, timeout=30, check=True)

    def test_switch_outside_systemd_reports_instead_of_a_silent_no_op(self):
        run, error = self.notifier_switch(self.dropped(1), startup=False, active="inactive\n")
        run.assert_not_called()
        self.assertEqual(error.code, "plasma-not-systemd")

    def test_user_widget_blocks_the_switch_without_a_restart(self):
        # The script removed nothing: the user's own widget keeps its settings.
        run, error = self.notifier_switch(self.dropped(0, 0, "unmanaged"), startup=False)
        run.assert_not_called()
        self.assertEqual(error.code, "plasma-user-widget")
        self.assertIn("위젯", error.message)

    def test_unreadable_widget_handoff_reply_never_restarts_plasma(self):
        for reply in (None, "", "[]", "null", "false", "{}", '{"status":"unknown","removed":0,"panels":0}',
                      '{"status":"ready","removed":"1","panels":0}', '{"status":"ready","removed":true,"panels":0}',
                      's "1 0"'):
            with self.subTest(reply=reply):
                run, error = self.notifier_switch(reply, startup=False)
                run.assert_not_called()
                self.assertEqual(error.code, "plasma-widget-unknown")

    def test_bridge_errors_reach_the_shell_as_json(self):
        reply = json.dumps({"type": "s", "data": [self.dropped(0, 2)]})
        script = (f"import runpy, sys; sys.argv = [{str(ROOT / 'companion-shell/bridge.py')!r}, 'notifier', 'shell'];"
                  "import subprocess; real = subprocess.Popen\n"
                  "def fake(args, **kw):\n"
                  "    assert args[0] == 'busctl', args\n"
                  f"    payload = 'Comm=plasmashell\\n' if 'status' in args else {reply!r}\n"
                  "    return real([sys.executable, '-B', '-c', 'import sys; sys.stdout.write(' + repr(payload) + ')'], **kw)\n"
                  "subprocess.Popen = fake\n"
                  "runpy.run_path(sys.argv[0], run_name='__main__')")
        import sys as _sys
        env = {key: value for key, value in os.environ.items()
               if key not in ("MARSHMALLOW_STANDALONE", "MARSHMALLOW_SESSION_CONTROL")}
        result = subprocess.run([_sys.executable, "-B", "-c", script], capture_output=True,
                                text=True, env=env, timeout=10)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stderr, "")
        reply = json.loads(result.stdout)
        self.assertEqual(reply["error"], "plasma-panel")
        self.assertFalse(reply["ok"])
        self.assertIn("시스템 트레이", reply["message"])


    def test_bridge_errors_reach_the_shell_as_json_with_isolated_cli(self):
        # The production output() now uses bounded Popen, not subprocess.run.
        # Run the actual CLI against a private executable on PATH, never the
        # runner's D-Bus or systemd session. No in-process implementation mock.
        import sys
        with tempfile.TemporaryDirectory(prefix="mm-notifier-cli-") as directory:
            root = Path(directory)
            log = root / "calls.jsonl"
            helper = root / "helper.py"
            helper.write_text(
                'import json, os, sys\n'
                'from pathlib import Path\n'
                'args = sys.argv[1:]\n'
                'with Path(os.environ["MM_FIXTURE_LOG"]).open("a") as out:\n'
                '    out.write(json.dumps(args) + "\\n")\n'
                'if args == ["--user", "--auto-start=no", "status", "org.freedesktop.Notifications"]:\n'
                '    print("Comm=" + os.environ["MM_FIXTURE_OWNER"])\n'
                'elif args[:8] == ["--user", "--auto-start=no", "--json=short", "call", '
                '"org.kde.plasmashell", "/PlasmaShell", "org.kde.PlasmaShell", "evaluateScript"]:\n'
                '    print(os.environ["MM_FIXTURE_REPLY"])\n'
                'else:\n'
                '    sys.exit(97)\n', encoding="utf-8")
            busctl = root / "busctl"
            busctl.write_text('#!/bin/sh\nexec "$MM_FIXTURE_PYTHON" -B "$MM_FIXTURE_HELPER" "$@"\n',
                              encoding="utf-8")
            busctl.chmod(0o700)
            env = {"PATH": str(root), "HOME": str(root), "MM_FIXTURE_LOG": str(log),
                   "MM_FIXTURE_PYTHON": sys.executable, "MM_FIXTURE_HELPER": str(helper)}
            command = [sys.executable, "-B", str(ROOT / "companion-shell/bridge.py"), "notifier", "shell"]

            def invoke(owner, value, standalone=False):
                log.unlink(missing_ok=True)
                reply = json.dumps({"type": "s", "data": [value]})
                result = subprocess.run(command, capture_output=True, text=True, timeout=12,
                                        env={**env, "MM_FIXTURE_OWNER": owner, "MM_FIXTURE_REPLY": reply,
                                             "MARSHMALLOW_STANDALONE": "1" if standalone else "0"})
                self.assertEqual(result.stderr, "")
                response = json.loads(result.stdout)
                calls = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
                return result.returncode, response, calls

            status_call = ["--user", "--auto-start=no", "status", "org.freedesktop.Notifications"]
            drop_call = ["--user", "--auto-start=no", "--json=short", "call",
                         "org.kde.plasmashell", "/PlasmaShell", "org.kde.PlasmaShell", "evaluateScript",
                         "s", bridge.DROP_PLASMA_WIDGETS]
            for value, code, message in (
                (self.dropped(0, 2), "plasma-panel", "시스템 트레이"),
                (self.dropped(0, 0, "unmanaged"), "plasma-user-widget", "위젯"),
                ("not a widget reply", "plasma-widget-unknown", "확인하지 못해"),
            ):
                with self.subTest(code=code):
                    status, reply, calls = invoke("plasmashell", value)
                    self.assertEqual(status, 1)
                    self.assertFalse(reply["ok"])
                    self.assertEqual(reply["error"], code)
                    self.assertIn(message, reply["message"])
                    self.assertEqual(calls, [status_call, drop_call])
            status, reply, calls = invoke("quickshell", self.dropped(0))
            self.assertEqual(status, 0)
            self.assertTrue(reply["ok"])
            self.assertEqual(calls, [status_call, status_call])
            status, reply, calls = invoke("plasmashell", self.dropped(0), standalone=True)
            self.assertEqual(status, 1)
            self.assertEqual(reply["error"], "plasma-action-unsupported")
            self.assertFalse(reply["ok"])
            self.assertEqual(calls, [])


class AutoLockTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = patch.dict(os.environ, {"MARSHMALLOW_STANDALONE": "1",
            "MARSHMALLOW_SESSION_CONTROL": str(Path(self.tmp.name) / "control")}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.context = (":1.2", "/org/freedesktop/login1/session/_1")
        self.locker = ("swaylock", "/usr/bin/swaylock")
        self.locked = False
        self.sleeping = False
        self.shutdown = False
        self.calls = []
        self.token = "auto-fixture-1"
        self.authorization = True
        self.auth_checks = []
        self.real_authorize = bridge.auto_lock_authorized
        self.real_lock_standalone = bridge.lock_standalone
        for name, kwargs in (
            ("managed_session_request", {"return_value": True}),
            ("local_session", {"side_effect": lambda: self.context}),
            ("standalone_locker", {"side_effect": lambda: self.locker}),
            ("system_bus_scalar", {"side_effect": self.property}),
            ("lock_standalone", {"side_effect": self.dispatch}),
            ("auto_lock_authorized", {"side_effect": self.authorize}),
        ):
            mock = patch.object(bridge, name, **kwargs)
            mock.start()
            self.addCleanup(mock.stop)

    def dispatch(self, *, before_lock=None, **kwargs):
        if before_lock is not None:
            before_lock()
        self.calls.append(kwargs)

    def authorize(self, token, deadline):
        self.auth_checks.append((token, deadline))
        return self.authorization

    def property(self, args, signature):
        self.assertEqual(signature, "b")
        return {"PreparingForSleep": self.sleeping, "PreparingForShutdown": self.shutdown,
                "LockedHint": self.locked}[args[-1]]

    def test_check_does_not_lock_and_apply_reuses_verified_locker(self):
        self.assertEqual(bridge.main(["auto-lock-check"]), {"available": True})
        self.assertEqual(self.calls, [])
        self.assertEqual(self.auth_checks, [])
        self.assertEqual(bridge.main(["auto-lock", self.token]), {"requested": True, "alreadyLocked": False})
        self.assertEqual(self.calls, [{"locker": self.locker, "context": self.context}])
        self.assertEqual([token for token, _ in self.auth_checks], [self.token])

    def test_locked_hint_only_suppresses_duplicate(self):
        self.locked = True
        self.assertEqual(bridge.auto_lock_request(True, self.token), {"requested": False, "alreadyLocked": True})
        self.assertEqual(self.calls, [])
        self.assertEqual(self.auth_checks, [])

    def test_not_active_sleep_shutdown_or_unsupported_never_locks(self):
        for field, value in (("context", None), ("sleeping", True), ("shutdown", True),
                             ("locker", None), ("locked", "unknown")):
            previous = getattr(self, field)
            setattr(self, field, value)
            with self.subTest(field=field), self.assertRaises(bridge.BridgeError):
                bridge.auto_lock_request(True, self.token)
            setattr(self, field, previous)
        with patch.object(bridge, "managed_session_request", return_value=False), self.assertRaises(bridge.BridgeError):
            bridge.auto_lock_request(True, self.token)
        os.environ["MARSHMALLOW_STANDALONE"] = "0"
        with self.assertRaises(bridge.BridgeError):
            bridge.auto_lock_request(True, self.token)
        self.assertEqual(self.calls, [])

    def test_context_change_and_expired_preflight_never_lock(self):
        with patch.object(bridge, "local_session", side_effect=[self.context, (":1.3", self.context[1])]):
            with self.assertRaises(bridge.BridgeError) as error:
                bridge.auto_lock_request(True, self.token)
            self.assertEqual(error.exception.code, "auto-lock-changed")
        with patch.object(bridge, "_command_clock", side_effect=[0, 6]):
            with self.assertRaises(bridge.BridgeError) as error:
                bridge.auto_lock_request(True, self.token)
            self.assertEqual(error.exception.code, "auto-lock-expired")
        self.assertEqual(self.calls, [])

    def test_auto_lock_deadline_includes_suspend_and_has_exact_boundary(self):
        for end in (104.999, 105.0, 135.0):
            self.calls.clear()
            with self.subTest(end=end), \
                 patch.object(bridge.time, "monotonic", return_value=100.0), \
                 patch.object(bridge.time, "clock_gettime", side_effect=[100.0, end, end]) as clock:
                if end < 105.0:
                    self.assertEqual(bridge.auto_lock_request(True, self.token), {"requested": True, "alreadyLocked": False})
                    self.assertEqual(len(self.calls), 1)
                else:
                    with self.assertRaises(bridge.BridgeError) as error:
                        bridge.auto_lock_request(True, self.token)
                    self.assertEqual(error.exception.code, "auto-lock-expired")
                    self.assertEqual(self.calls, [])
                self.assertEqual([call.args for call in clock.call_args_list],
                                 [(time.CLOCK_BOOTTIME,)] * (3 if end < 105.0 else 2))

    def test_lock_contention_and_symlink_fail_closed(self):
        import fcntl
        lock = Path(self.tmp.name) / "auto-lock.lock"
        with lock.open("wb") as fd:
            lock.chmod(0o600)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(bridge.BridgeError):
                bridge.auto_lock_request(True, self.token)
        lock.unlink()
        sentinel = Path(self.tmp.name) / "sentinel"
        sentinel.write_text("unchanged")
        lock.symlink_to(sentinel)
        with self.assertRaises(bridge.BridgeError):
            bridge.auto_lock_request(True, self.token)
        self.assertEqual(sentinel.read_text(), "unchanged")
        self.assertEqual(self.calls, [])


    def test_missing_or_invalid_token_never_probes_or_locks(self):
        with patch.object(bridge, "auto_lock_context") as context:
            for token in (None, "", "--", "other-1", "auto-!", "auto-" + "a" * 124, 12):
                with self.subTest(token=token), self.assertRaises(bridge.BridgeError) as error:
                    bridge.auto_lock_request(True, token)
                self.assertEqual(error.exception.code, "auto-lock-retired")
            for args in (["auto-lock"], ["auto-lock", self.token, "extra"]):
                with self.assertRaises(bridge.BridgeError) as error:
                    bridge.main(args)
                self.assertEqual(error.exception.code, "auto-lock-retired")
            context.assert_not_called()
        self.assertEqual(self.calls, [])

    def test_retired_observation_cannot_lock(self):
        self.authorization = False
        with self.assertRaises(bridge.BridgeError) as error:
            bridge.auto_lock_request(True, self.token)
        self.assertEqual(error.exception.code, "auto-lock-retired")
        self.assertEqual([token for token, _ in self.auth_checks], [self.token])
        self.assertEqual(self.calls, [])

    def test_deadline_expiring_during_authorization_cannot_lock(self):
        with patch.object(bridge, "_command_clock", side_effect=[100, 104, 105]):
            with self.assertRaises(bridge.BridgeError) as error:
                bridge.auto_lock_request(True, self.token)
        self.assertEqual(error.exception.code, "auto-lock-expired")
        self.assertEqual(self.auth_checks, [(self.token, 105)])
        self.assertEqual(self.calls, [])

    def test_kwin_activity_during_backend_probe_retires_before_lock(self):
        self.locker = ("kwin", ":1.42")
        def active(owner):
            self.assertEqual(owner, self.locker[1])
            self.authorization = False
            return False
        with patch.object(bridge, "lock_standalone", self.real_lock_standalone), \
             patch.object(bridge, "screensaver_binding", return_value=self.locker[1]), \
             patch.object(bridge, "screensaver_active", side_effect=active), \
             patch.object(bridge, "dbus") as dbus:
            with self.assertRaises(bridge.BridgeError) as error:
                bridge.auto_lock_request(True, self.token)
            self.assertEqual(error.exception.code, "auto-lock-retired")
            dbus.assert_not_called()
        self.assertEqual([token for token, _ in self.auth_checks], [self.token])

    def test_kwin_backend_probe_can_expire_before_authorization(self):
        self.locker = ("kwin", ":1.42")
        clock = [100.0]
        def active(owner):
            clock[0] = 105.0
            return False
        with patch.object(bridge, "lock_standalone", self.real_lock_standalone), \
             patch.object(bridge, "screensaver_binding", return_value=self.locker[1]), \
             patch.object(bridge, "screensaver_active", side_effect=active), \
             patch.object(bridge, "_command_clock", side_effect=lambda: clock[0]), \
             patch.object(bridge, "dbus") as dbus:
            with self.assertRaises(bridge.BridgeError) as error:
                bridge.auto_lock_request(True, self.token)
            self.assertEqual(error.exception.code, "auto-lock-expired")
            dbus.assert_not_called()
        self.assertEqual(self.auth_checks, [])

    def test_kwin_dispatch_order_and_manual_lock_compatibility(self):
        self.locker = ("kwin", ":1.42")
        events = []
        def binding(context):
            events.append("binding")
            return self.locker[1]
        def active(owner):
            events.append("active")
            return False
        def authorize(token, deadline):
            events.append("authorize")
            return True
        def lock(*args):
            self.assertEqual(args, (self.locker[1], "/ScreenSaver", bridge.SCREENSAVER, "Lock"))
            events.append("lock")
        with patch.object(bridge, "lock_standalone", self.real_lock_standalone), \
             patch.object(bridge, "screensaver_binding", side_effect=binding), \
             patch.object(bridge, "screensaver_active", side_effect=active), \
             patch.object(bridge, "auto_lock_authorized", side_effect=authorize), \
             patch.object(bridge, "screensaver_confirmed", return_value=True), \
             patch.object(bridge, "dbus", side_effect=lock):
            self.assertEqual(bridge.auto_lock_request(True, self.token), {"requested": True, "alreadyLocked": False})
            self.assertEqual(events, ["binding", "active", "authorize", "lock"])
            events.clear()
            self.real_lock_standalone(locker=self.locker, context=self.context)
            self.assertEqual(events, ["binding", "active", "lock"])

    def test_swaylock_dispatch_requires_authorization_but_manual_does_not(self):
        with patch.object(bridge, "lock_standalone", self.real_lock_standalone), \
             patch.object(bridge.subprocess, "run") as run:
            self.authorization = False
            with self.assertRaises(bridge.BridgeError) as error:
                bridge.auto_lock_request(True, self.token)
            self.assertEqual(error.exception.code, "auto-lock-retired")
            run.assert_not_called()
            self.authorization = True
            self.assertEqual(bridge.auto_lock_request(True, self.token), {"requested": True, "alreadyLocked": False})
            run.assert_called_once()
            run.reset_mock()
            self.real_lock_standalone(locker=self.locker, context=self.context)
            run.assert_called_once()
        self.assertEqual([token for token, _ in self.auth_checks], [self.token, self.token])

    def test_authorization_requires_exact_reply_and_remaining_budget(self):
        argv = ["qs", "ipc", "--path", str(bridge.SHELL_DIR / "shell.qml"),
                "call", "marshmallow", "autoLockAuthorized", self.token]
        for reply, accepted in (("authorized\n", True), ("retired", False), ("", False),
                                ("authorized\nretired", False), ("not authorized", False)):
            with self.subTest(reply=reply), patch.object(bridge, "_command_clock", return_value=104.75), \
                 patch.object(bridge, "output", return_value=reply) as output:
                self.assertEqual(self.real_authorize(self.token, 105), accepted)
                output.assert_called_once_with(argv, timeout=0.25)
        with patch.object(bridge, "_command_clock", return_value=100), \
             patch.object(bridge, "output", side_effect=subprocess.TimeoutExpired(argv, 1)) as output:
            self.assertFalse(self.real_authorize(self.token, 105))
            output.assert_called_once_with(argv, timeout=1.0)
        with patch.object(bridge, "_command_clock", return_value=105), patch.object(bridge, "output") as output:
            self.assertFalse(self.real_authorize(self.token, 105))
            output.assert_not_called()


class TimeSettingsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = patch.dict(os.environ, {"XDG_RUNTIME_DIR": self.tmp.name, "MARSHMALLOW_STANDALONE": "1"}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.zone, self.ntp, self.can, self.sync = "UTC", "yes", "yes", "no"
        self.zones = "UTC\nAsia/Seoul\nAmerica/New_York\n"
        self.writes = []
        self.observe = True
        self.deny = False
        self.mock = patch.object(bridge, "output", side_effect=self.reply)
        self.mock.start()
        self.addCleanup(self.mock.stop)

    def reply(self, args, **kwargs):
        if "show" in args:
            return f"Timezone={self.zone}\nCanNTP={self.can}\nNTP={self.ntp}\nNTPSynchronized={self.sync}\n"
        if args[-1] == "list-timezones":
            return self.zones
        self.assertEqual(args[0:2], ["timedatectl", "--no-ask-password"])
        self.writes.append(args[-2:])
        if self.deny:
            raise subprocess.CalledProcessError(1, args)
        if self.observe:
            if args[-2] == "set-timezone":
                self.zone = args[-1]
            elif args[-2] == "set-ntp":
                self.ntp = "yes" if args[-1] == "true" else "no"
        return ""

    def test_reads_and_distinguishes_enabled_from_synchronized(self):
        result = bridge.main(["time-settings"])
        self.assertEqual(result, {"zone":"UTC", "canNtp":True, "ntp":True, "synchronized":False,
                                  "zones":["America/New_York", "Asia/Seoul", "UTC"]})
        self.assertEqual(self.writes, [])

    def test_set_zone_and_ntp_only_after_revalidation(self):
        self.assertEqual(bridge.main(["time-settings", "zone", "Asia/Seoul", "UTC"])["zone"], "Asia/Seoul")
        self.assertFalse(bridge.main(["time-settings", "ntp", "off", "on"])["ntp"])
        self.assertEqual(self.writes, [["set-timezone", "Asia/Seoul"], ["set-ntp", "false"]])

    def test_bad_zone_stale_request_and_unsupported_ntp_do_not_write(self):
        for requested, expected in (("--help", "UTC"), ("Europe/Paris", "UTC"), ("Asia/Seoul", "America/New_York")):
            with self.assertRaises(bridge.BridgeError):
                bridge.time_settings("zone", requested, expected)
        self.can = "no"
        with self.assertRaises(bridge.BridgeError):
            bridge.time_settings("ntp", "off", "on")
        self.assertEqual(self.writes, [])

    def test_denied_or_unconfirmed_change_is_not_success(self):
        self.deny = True
        with self.assertRaises(bridge.BridgeError) as error:
            bridge.time_settings("zone", "Asia/Seoul", "UTC")
        self.assertEqual(error.exception.code, "time-write")
        self.assertEqual(error.exception.value["zone"], "UTC")
        self.deny = False
        self.observe = False
        with self.assertRaises(bridge.BridgeError) as error:
            bridge.time_settings("zone", "Asia/Seoul", "UTC")
        self.assertEqual(error.exception.code, "time-unconfirmed")
        self.assertEqual(error.exception.value["zone"], "UTC")

    def test_bad_status_and_catalog_fail_closed(self):
        self.ntp = "unknown"
        with self.assertRaises(bridge.BridgeError):
            bridge.time_settings()
        self.ntp = "yes"
        self.zones += "--help\n"
        with self.assertRaises(bridge.BridgeError):
            bridge.time_settings()
        self.assertEqual(self.writes, [])

    def test_shared_runtime_lock_and_link_are_refused(self):
        import fcntl
        lock = Path(self.tmp.name) / "marshmallow-time-settings.lock"
        with lock.open("wb") as stream:
            lock.chmod(0o600)
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(bridge.BridgeError):
                bridge.time_settings("zone", "Asia/Seoul", "UTC")
        lock.unlink()
        target = Path(self.tmp.name) / "sentinel"
        target.write_text("unchanged")
        lock.symlink_to(target)
        with self.assertRaises(bridge.BridgeError):
            bridge.time_settings("zone", "Asia/Seoul", "UTC")
        self.assertEqual(target.read_text(), "unchanged")
        self.assertEqual(self.writes, [])

    def test_plasma_and_missing_runtime_are_not_allowed_to_write(self):
        os.environ["MARSHMALLOW_STANDALONE"] = "0"
        with self.assertRaises(bridge.BridgeError):
            bridge.time_settings("zone", "Asia/Seoul", "UTC")
        os.environ["MARSHMALLOW_STANDALONE"] = "1"
        del os.environ["XDG_RUNTIME_DIR"]
        with self.assertRaises(bridge.BridgeError):
            bridge.time_settings("zone", "Asia/Seoul", "UTC")
        self.assertEqual(self.writes, [])

    def test_snapshot_reads_state_and_catalog_concurrently(self):
        barrier = threading.Barrier(2)

        def reply(args, **kwargs):
            try:
                barrier.wait(timeout=2)
            except threading.BrokenBarrierError as error:
                raise subprocess.TimeoutExpired(args, 2) from error
            return self.reply(args, **kwargs)

        with patch.object(bridge, "output", side_effect=reply):
            result = bridge.time_settings()
        self.assertEqual(result["zone"], "UTC")
        self.assertEqual(result["zones"], ["America/New_York", "Asia/Seoul", "UTC"])
        self.assertEqual(self.writes, [])

    def test_parallel_reads_finish_before_write_and_refresh_after_write(self):
        completed = []
        lock = threading.Lock()

        def reply(args, **kwargs):
            if args[-1] in ("show", "list-timezones"):
                value = self.reply(args, **kwargs)
                with lock:
                    completed.append(args[-1])
                return value
            with lock:
                self.assertCountEqual(completed, ["show", "list-timezones"])
                completed.clear()
            value = self.reply(args, **kwargs)
            # The post-write read must use a fresh catalog too.
            self.zones += "Europe/Paris\n"
            return value

        with patch.object(bridge, "output", side_effect=reply):
            result = bridge.time_settings("zone", "Asia/Seoul", "UTC")
        self.assertCountEqual(completed, ["show", "list-timezones"])
        self.assertEqual(result["zone"], "Asia/Seoul")
        self.assertIn("Europe/Paris", result["zones"])
        self.assertEqual(self.writes, [["set-timezone", "Asia/Seoul"]])

    def test_failed_read_prevents_write_even_if_other_read_succeeds(self):
        for failed in ("show", "list-timezones"):
            with self.subTest(failed=failed):
                def reply(args, **kwargs):
                    if args[-1] == failed:
                        raise subprocess.TimeoutExpired(args, 4)
                    return self.reply(args, **kwargs)
                with patch.object(bridge, "output", side_effect=reply):
                    with self.assertRaises(bridge.BridgeError) as error:
                        bridge.time_settings("zone", "Asia/Seoul", "UTC")
                self.assertEqual(error.exception.code, "time-unavailable")
                self.assertEqual(self.writes, [])


class MagnifierTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = patch.dict(os.environ, {
            "MARSHMALLOW_STANDALONE": "1", "MARSHMALLOW_COMPOSITOR": "hyprland",
            "MARSHMALLOW_MAGNIFIER_RESET": "1", "MARSHMALLOW_HYPRLAND_FORMAT": "lua",
            "HYPRLAND_INSTANCE_SIGNATURE": "fixture", "WAYLAND_DISPLAY": "wayland-1",
            "MARSHMALLOW_SESSION_CONTROL": str(Path(self.tmp.name) / "control"),
        }, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.factor = 1
        self.read_override = None
        self.writes = []
        self.reply = "ok"
        self.observe = True
        for name, kwargs in (
            ("managed_session_request", {"return_value": True}),
            ("output", {"side_effect": self.command}),
        ):
            mock = patch.object(bridge, name, **kwargs)
            mock.start()
            self.addCleanup(mock.stop)

    def command(self, args, **kwargs):
        if args[:3] == ["hyprctl", "-j", "getoption"]:
            expected = "cursor.zoom_factor" if os.environ["MARSHMALLOW_HYPRLAND_FORMAT"] == "lua" else "cursor:zoom_factor"
            self.assertEqual(args[-1], expected)
            return self.read_override if self.read_override is not None else json.dumps({"float": self.factor})
        self.writes.append(args)
        if self.observe:
            if args[1] == "eval":
                self.factor = float(args[-1].split("zoom_factor = ")[1].split(" ")[0])
            else:
                self.factor = float(args[-1])
        return self.reply

    def test_read_and_apply_both_parsers(self):
        self.assertEqual(bridge.main(["magnifier"]), {"factor": 1})
        self.assertEqual(self.writes, [])
        self.assertEqual(bridge.main(["magnifier", "1.25", "1"]), {"factor": 1.25})
        self.assertEqual(self.writes[-1], ["hyprctl", "eval", "hl.config({ cursor = { zoom_factor = 1.25 } })"])
        os.environ["MARSHMALLOW_HYPRLAND_FORMAT"] = "conf"
        self.assertEqual(bridge.main(["magnifier", "3", "1.25"]), {"factor": 3})
        self.assertEqual(self.writes[-1], ["hyprctl", "keyword", "cursor:zoom_factor", "3"])
        self.assertEqual(bridge.main(["magnifier", "1", "3"]), {"factor": 1})
        self.assertEqual(bridge.main(["magnifier", "1", "1"]), {"factor": 1})
        self.assertEqual(len(self.writes), 3)

    def test_unmanaged_or_other_compositor_never_queries_or_writes(self):
        for key, value in (("MARSHMALLOW_MAGNIFIER_RESET", "0"), ("MARSHMALLOW_COMPOSITOR", "niri"),
                           ("MARSHMALLOW_STANDALONE", "0"), ("HYPRLAND_INSTANCE_SIGNATURE", ""),
                           ("WAYLAND_DISPLAY", ""), ("MARSHMALLOW_HYPRLAND_FORMAT", "unknown")):
            with self.subTest(key=key), patch.dict(os.environ, {key: value}), patch.object(bridge, "output") as command:
                with self.assertRaises(bridge.BridgeError):
                    bridge.magnifier_request("2", "1")
                command.assert_not_called()
        with patch.object(bridge, "managed_session_request", return_value=False), patch.object(bridge, "output") as command:
            with self.assertRaises(bridge.BridgeError):
                bridge.magnifier_request()
            command.assert_not_called()

    def test_reject_invalid_or_stale_changes(self):
        for target, expected in (("2;exec", "1"), ("4", "1"), ("nan", "1"), ("2", "NaN"), ("2", "1.25")):
            with self.subTest(target=target, expected=expected), self.assertRaises(bridge.BridgeError):
                bridge.magnifier_request(target, expected)
        self.assertEqual(self.writes, [])
        self.factor = 5
        self.assertEqual(bridge.magnifier_request("1", "5"), {"factor": 1})

    def test_unconfirmed_and_rejected_responses_report_observed_state(self):
        self.observe = False
        with self.assertRaises(bridge.BridgeError) as err:
            bridge.magnifier_request("2", "1")
        self.assertEqual(err.exception.code, "magnifier-unconfirmed")
        self.assertEqual(err.exception.value, {"factor": 1})
        self.observe = True
        self.reply = "error"
        with self.assertRaises(bridge.BridgeError) as err:
            bridge.magnifier_request("2", "1")
        self.assertEqual(err.exception.code, "magnifier-write")
        self.assertEqual(err.exception.value, {"factor": 2})

    def test_malformed_observations_fail_closed(self):
        for raw in ('{"float":true}', '{"float":"2"}', '{"float":NaN}', '{"float":0}', '{"float":101}', '[]', 'oops'):
            self.read_override = raw
            with self.subTest(raw=raw), self.assertRaises(bridge.BridgeError):
                bridge.magnifier_request()
        self.assertEqual(self.writes, [])

    def test_reuses_display_lock_and_refuses_symlink(self):
        import fcntl
        lock = Path(self.tmp.name) / "output.lock"
        with lock.open("wb") as stream:
            lock.chmod(0o600)
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(bridge.BridgeError):
                bridge.magnifier_request("2", "1")
        lock.unlink()
        sentinel = Path(self.tmp.name) / "sentinel"
        sentinel.write_text("untouched")
        lock.symlink_to(sentinel)
        with self.assertRaises(bridge.BridgeError):
            bridge.magnifier_request("2", "1")
        self.assertEqual(sentinel.read_text(), "untouched")
        self.assertEqual(self.writes, [])


class NetworkAddressTests(unittest.TestCase):
    def test_network_addresses_are_read_only_and_include_non_wifi_interfaces(self):
        data = [
            {"ifname": "lo", "flags": ["UP", "LOOPBACK"], "addr_info": []},
            {"ifname": "enp2s0", "flags": ["UP"], "addr_info": [
                {"family": "inet", "local": "192.0.2.5", "prefixlen": 24, "scope": "global"},
                {"family": "inet6", "local": "2001:0db8::5", "prefixlen": 64, "scope": "global"},
                {"family": "inet6", "local": "fe80::1", "prefixlen": 64, "scope": "link"},
                {"family": "inet6", "local": "2001:db8::6", "prefixlen": 64, "scope": "global", "tentative": True}]},
            {"ifname": "wg0", "flags": ["UP"], "addr_info": []},
        ]
        with patch.object(bridge.shutil, "which", return_value="/usr/bin/ip"), \
                patch.object(bridge, "output", return_value=json.dumps(data)) as output:
            self.assertEqual(bridge.main(["network-addresses"]), {"interfaces": [
                {"name": "enp2s0", "linkState": "unknown", "addresses": [
                    {"family": 4, "address": "192.0.2.5", "prefix": 24},
                    {"family": 6, "address": "2001:db8::5", "prefix": 64},
                    {"family": 6, "address": "fe80::1", "prefix": 64}]},
                {"name": "wg0", "linkState": "unknown", "addresses": []}]})
            output.assert_called_once_with(["ip", "-j", "address", "show", "up"], timeout=3)

    def test_network_addresses_distinguish_empty_unsupported_and_failed(self):
        with patch.object(bridge.shutil, "which", return_value=None), patch.object(bridge, "output") as output:
            with self.assertRaises(bridge.BridgeError) as failure:
                bridge.main(["network-addresses"])
            self.assertEqual(failure.exception.code, "network-unavailable")
            output.assert_not_called()
        with patch.object(bridge.shutil, "which", return_value="/usr/bin/ip"):
            with patch.object(bridge, "output", return_value="[]"):
                self.assertEqual(bridge.main(["network-addresses"]), {"interfaces": []})
            for raw in ("{}", "not json", json.dumps([{"ifname": "eth0", "flags": ["UP"], "addr_info": [
                    {"family": "inet", "local": "::1", "prefixlen": 24, "scope": "global"}]}]),
                    json.dumps([{"ifname": "eth0\n", "flags": ["UP"], "addr_info": []}]),
                    " " * 524289):
                with self.subTest(raw=raw[:80]), patch.object(bridge, "output", return_value=raw):
                    with self.assertRaises(bridge.BridgeError) as failure:
                        bridge.main(["network-addresses"])
                    self.assertEqual(failure.exception.code, "network-unconfirmed")
            with patch.object(bridge, "output", side_effect=subprocess.TimeoutExpired("ip", 3)):
                with self.assertRaises(bridge.BridgeError) as failure:
                    bridge.main(["network-addresses"])
                self.assertEqual(failure.exception.code, "network-unconfirmed")


    def test_network_link_state_is_independent_of_assigned_addresses(self):
        data = [
            {"ifname": "eth0", "flags": ["UP", "NO-CARRIER"], "operstate": "DOWN", "addr_info": [
                {"family": "inet", "local": "192.0.2.5", "prefixlen": 24, "scope": "global"}]},
            {"ifname": "wlan0", "flags": ["UP", "LOWER_UP"], "operstate": "UP", "addr_info": []},
            {"ifname": "wg0", "flags": ["UP", "LOWER_UP"], "operstate": "UNKNOWN", "addr_info": []},
            {"ifname": "vlan0", "flags": ["UP"], "operstate": "LOWERLAYERDOWN", "addr_info": []},
            {"ifname": "wlan1", "flags": ["UP"], "operstate": "DORMANT", "addr_info": []},
            {"ifname": "future0", "flags": ["UP"], "operstate": "FUTURE", "addr_info": []},
        ]
        with patch.object(bridge.shutil, "which", return_value="/usr/bin/ip"), \
                patch.object(bridge, "output", return_value=json.dumps(data)):
            rows = bridge.main(["network-addresses"])["interfaces"]
        self.assertEqual({row["name"]: row.get("linkState") for row in rows}, {
            "eth0": "down", "wlan0": "up", "wg0": "unknown", "vlan0": "down",
            "wlan1": "pending", "future0": "unknown"})
        self.assertEqual(rows[0]["addresses"][0]["address"], "192.0.2.5")


class NetworkRoutingTests(unittest.TestCase):
    def test_default_routes_include_direct_and_multiple_gateways(self):
        v4 = [{"dst": "default", "gateway": "192.0.2.1", "dev": "eth0", "metric": 100},
              {"dst": "default", "dev": "wg0"}]
        v6 = [{"dst": "default", "metric": 50, "nexthops": [
            {"gateway": "fe80::1", "dev": "eth0"}, {"gateway": "2001:db8::1", "dev": "eth1"}]}]
        with patch.object(bridge.shutil, "which", return_value="/usr/bin/ip"), \
                patch.object(bridge, "output", side_effect=lambda args, **_: json.dumps(
                    {"-4": v4, "-6": v6}[args[2]])) as output, \
                patch.object(bridge, "network_dns_servers", return_value=["127.0.0.53"]):
            result = bridge.main(["network-routing"])
        self.assertEqual(result, {"ipv4": [
            {"device": "eth0", "gateway": "192.0.2.1", "metric": 100},
            {"device": "wg0", "gateway": None, "metric": None}], "ipv6": [
            {"device": "eth0", "gateway": "fe80::1", "metric": 50},
            {"device": "eth1", "gateway": "2001:db8::1", "metric": 50}], "dns": ["127.0.0.53"]})
        self.assertCountEqual([call.args[0] for call in output.call_args_list], [
            ["ip", "-j", "-4", "route", "show", "table", "main", "default"],
            ["ip", "-j", "-6", "route", "show", "table", "main", "default"]])

    def test_routing_reads_overlap_without_mixing_sources(self):
        barrier = threading.Barrier(3)

        def together(value):
            try:
                barrier.wait(timeout=2)
            except threading.BrokenBarrierError:
                return None
            return value

        def routes(family):
            return together([{"device": "eth0", "gateway": "192.0.2.1" if family == 4 else "fe80::1",
                              "metric": None}])

        with patch.object(bridge.shutil, "which", return_value="/usr/bin/ip"), \
                patch.object(bridge, "network_default_routes", side_effect=routes), \
                patch.object(bridge, "network_dns_servers", side_effect=lambda: together(["127.0.0.53"])):
            result = bridge.main(["network-routing"])
        self.assertEqual(result, {"ipv4": [{"device": "eth0", "gateway": "192.0.2.1", "metric": None}],
                                  "ipv6": [{"device": "eth0", "gateway": "fe80::1", "metric": None}],
                                  "dns": ["127.0.0.53"]})

    def test_routing_sources_fail_independently(self):
        def observe(args, *, timeout):
            if args[2] == "-4":
                raise subprocess.TimeoutExpired("ip", timeout)
            return "[]"

        with patch.object(bridge.shutil, "which", return_value="/usr/bin/ip"), \
                patch.object(bridge, "output", side_effect=observe), \
                patch.object(bridge, "network_dns_servers", return_value=None):
            self.assertEqual(bridge.main(["network-routing"]), {"ipv4": None, "ipv6": [], "dns": None})

    def test_missing_ip_does_not_start_route_probes(self):
        with patch.object(bridge.shutil, "which", return_value=None), \
                patch.object(bridge, "network_default_routes") as routes, \
                patch.object(bridge, "network_dns_servers", return_value=["192.0.2.53"]):
            self.assertEqual(bridge.main(["network-routing"]), {"ipv4": None, "ipv6": None, "dns": ["192.0.2.53"]})
            routes.assert_not_called()

    def test_unsupported_route_is_not_reported_as_direct(self):
        for row in ({"dst": "default", "nhid": 7, "dev": "eth0"},
                    {"dst": "default", "type": "blackhole"},
                    {"dst": "default", "gateway": "::1", "dev": "eth0"}):
            with self.subTest(row=row), patch.object(bridge, "output", return_value=json.dumps([row])):
                self.assertIsNone(bridge.network_default_routes(4))

    def test_dns_reads_only_nameservers_and_distinguishes_empty_invalid_missing(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "resolv.conf"
            self.assertIsNone(bridge.network_dns_servers(path))
            path.write_text("search private.example\noptions edns0\n# comment\n")
            self.assertEqual(bridge.network_dns_servers(path), [])
            path.write_text("nameserver 127.0.0.53 # stub\nnameserver 2001:0db8::53\nnameserver fe80::53%eth0\n")
            self.assertEqual(bridge.network_dns_servers(path), ["127.0.0.53", "2001:db8::53", "fe80::53%eth0"])
            path.write_text("nameserver not-an-address\n")
            self.assertIsNone(bridge.network_dns_servers(path))
            path.write_text("#" * 65537)
            self.assertIsNone(bridge.network_dns_servers(path))


class NetworkConnectivityTests(unittest.TestCase):
    def test_explicit_check_reports_independent_results(self):
        def observe(args, *, timeout):
            if args[0] == "nmcli":
                self.assertEqual(args, ["nmcli", "--wait", "8", "networking", "connectivity", "check"])
                self.assertEqual(timeout, 9)
                return "portal\n"
            self.assertEqual(args, ["getent", "ahosts", "example.com."])
            self.assertEqual(timeout, 5)
            return "192.0.2.5 STREAM example.com\n"
        with patch.object(bridge.shutil, "which", return_value="/usr/bin/tool"), \
                patch.object(bridge, "output", side_effect=observe):
            self.assertEqual(bridge.main(["network-connectivity-check"]),
                             {"connectivity": "portal", "resolution": "resolved"})

    def test_resolution_failure_does_not_hide_connectivity(self):
        def observe(args, *, timeout):
            if args[0] == "nmcli":
                return "full\n"
            raise subprocess.CalledProcessError(2, args)
        with patch.object(bridge.shutil, "which", return_value="/usr/bin/tool"), \
                patch.object(bridge, "output", side_effect=observe):
            self.assertEqual(bridge.main(["network-connectivity-check"]),
                             {"connectivity": "full", "resolution": "unresolved"})

    def test_missing_timeout_and_invalid_results_are_unknown(self):
        with patch.object(bridge.shutil, "which", return_value=None), \
                patch.object(bridge, "output") as output:
            self.assertEqual(bridge.main(["network-connectivity-check"]),
                             {"connectivity": "unavailable", "resolution": "unavailable"})
            output.assert_not_called()
        for bad in ("unexpected\n", "", subprocess.TimeoutExpired("tool", 5)):
            with self.subTest(bad=bad), patch.object(bridge.shutil, "which", return_value="/usr/bin/tool"), \
                    patch.object(bridge, "output", side_effect=lambda *a, **k: (_ for _ in ()).throw(bad)
                                 if isinstance(bad, Exception) else bad):
                self.assertEqual(bridge.main(["network-connectivity-check"]),
                                 {"connectivity": "unknown", "resolution": "unknown"})


if __name__ == "__main__":
    unittest.main()
