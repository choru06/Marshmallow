"""File sharing targets: matching apps, approved devices, confirmed sends."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.native import share_targets as share
from apps.native.share_targets import ShareError

OPP = "UUID: OBEX Object Push          (00001105-0000-1000-8000-00805f9b34fb)"
AUDIO = "UUID: Audio Sink                (0000110b-0000-1000-8000-00805f9b34fb)"


def info(address="AA:BB:CC:DD:EE:01", name="내 휴대폰", paired="yes", trusted="yes", blocked="no", uuids=(OPP,)):
    lines = [f"Device {address} (public)", f"\tName: {name}", f"\tAlias: {name}", "\tIcon: phone",
             f"\tPaired: {paired}", f"\tTrusted: {trusted}", f"\tBlocked: {blocked}", "\tConnected: no"]
    return "\n".join(lines + [f"\t{uuid}" for uuid in uuids]) + "\n"


def entry(name="Viewer", exec_line="sh %F", types="image/png;image/jpeg;", extra=""):
    return (f"[Desktop Entry]\nType=Application\nName={name}\nName[ko]=보기 {name}\n"
            f"Exec={exec_line}\nMimeType={types}\n{extra}")


NO_LISTS = {"default": {}, "added": {}, "removed": {}}


class FileTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)

    def tearDown(self):
        self.folder.cleanup()

    def write(self, name, data=b"x"):
        path = self.root / name
        path.write_bytes(data)
        return path

    def test_korean_names_with_spaces_and_symlinks_resolve_to_the_real_file(self):
        real = self.write("휴가 사진 1.png")
        link = self.root / "바로 가기"
        link.symlink_to(real)
        ref = share.resolve_file(str(link))
        self.assertEqual(ref["path"], str(real.resolve()))
        self.assertEqual((ref["name"], ref["mime"], ref["size"]), ("휴가 사진 1.png", "image/png", 1))

    def test_directories_special_files_and_unsafe_names_are_refused(self):
        (self.root / "폴더").mkdir()
        os.mkfifo(self.root / "pipe")
        (self.root / "dangling").symlink_to(self.root / "missing")
        cases = {"directory": self.root / "폴더", "not-regular": self.root / "pipe",
                 "missing-file": self.root / "dangling", "invalid-path": self.root / "a‮gnp.exe"}
        for code, path in cases.items():
            with self.subTest(code=code), self.assertRaises(ShareError) as caught:
                share.resolve_file(str(path))
            self.assertEqual(caught.exception.code, code)
        with self.assertRaises(ShareError) as caught:
            share.resolve_file("")
        self.assertEqual(caught.exception.code, "invalid-path")

    def test_the_same_file_twice_and_too_many_files_are_refused(self):
        real = self.write("a.txt")
        (self.root / "b").symlink_to(real)
        for raws, code in (([str(real), str(self.root / "b")], "duplicate-file"), ([], "file-count"),
                           ([str(real)] * (share.MAX_FILES + 1), "file-count")):
            with self.subTest(code=code), self.assertRaises(ShareError) as caught:
                share.resolve_files(raws)
            self.assertEqual(caught.exception.code, code)

    def test_a_changed_or_replaced_file_is_detected(self):
        path = self.write("문서.txt", b"one")
        ref = share.resolve_file(str(path))
        self.assertTrue(share.unchanged(ref))
        share.check_unchanged([ref])
        path.write_bytes(b"three")
        self.assertFalse(share.unchanged(ref))
        with self.assertRaises(ShareError) as caught:
            share.check_unchanged([ref])
        self.assertEqual(caught.exception.code, "file-changed")
        ref = share.resolve_file(str(path))
        replacement = self.write("other.txt", b"three")
        os.replace(replacement, path)
        self.assertFalse(share.unchanged(ref))


class MimeTests(unittest.TestCase):
    def test_guess_mime(self):
        self.assertEqual(share.guess_mime("a.PNG"), "image/png")
        self.assertEqual(share.guess_mime("a.tar.gz"), "application/gzip")
        self.assertEqual(share.guess_mime("README"), share.OCTET)

    def test_families_follow_subclasses_and_intersect_in_order(self):
        parents = share.parse_subclasses("# comment\napplication/x-shellscript text/plain\nbroken\n"
                                         "text/x-python text/plain\n")
        self.assertEqual(parents["application/x-shellscript"], ["text/plain"])
        family = share.mime_family("application/x-shellscript", parents)
        self.assertEqual(family, ["application/x-shellscript", "text/plain", "text/*", share.OCTET])
        png, jpeg = share.mime_family("image/png", {}), share.mime_family("image/jpeg", {})
        self.assertEqual(share.common_types([png, jpeg]), ["image/*", share.OCTET])
        self.assertEqual(share.common_types([png, family]), [share.OCTET])

    def test_subclass_cycles_end(self):
        family = share.mime_family("a/x", {"a/x": ["a/y"], "a/y": ["a/x"]})
        self.assertEqual(family[:2], ["a/x", "a/y"])


class DesktopEntryTests(unittest.TestCase):
    def test_lists_entries_and_exec(self):
        self.assertEqual(share.split_list(r"a;b\;c;;d\s;"), ["a", "b;c", "d "])
        self.assertIsNone(share.parse_desktop_entry("Name=x\n"))
        self.assertIsNone(share.parse_desktop_entry("[Other]\nA=1\n"))
        keys = share.parse_desktop_entry("# c\n[Desktop Entry]\nName=A\nName=B\n[Desktop Action x]\nExec=y\n")
        self.assertEqual(keys, {"Name": "A"})
        self.assertEqual(share.exec_program('"/opt/My App/run" %U'), "/opt/My App/run")
        self.assertIsNone(share.exec_program('"/opt/unterminated %U'))
        self.assertEqual(share.exec_program("viewer --x %f"), "viewer")
        self.assertEqual(share.field_codes("a %F"), "multiple")
        self.assertEqual(share.field_codes("a %u"), "single")
        self.assertIsNone(share.field_codes("a 100%%F"))
        self.assertEqual(share.locale_names("ko_KR.UTF-8:en"), ["ko_KR", "ko", "en"])

    def test_app_records(self):
        found = lambda program: program != "missing"  # noqa: E731
        keys = share.parse_desktop_entry(entry())
        app = share.desktop_app(keys, "viewer.desktop", languages=["ko"], installed=found)
        self.assertEqual(app, {"id": "viewer.desktop", "name": "보기 Viewer", "multiple": True,
                               "types": ["image/png", "image/jpeg"]})
        for extra, expected in (("NoDisplay=true\n", "hidden"), ("Hidden=true\n", "hidden"),
                                ("OnlyShowIn=KDE;\n", "hidden"), ("TryExec=missing\n", None)):
            with self.subTest(extra=extra):
                keys = share.parse_desktop_entry(entry(extra=extra))
                self.assertEqual(share.desktop_app(keys, "v.desktop", desktops=["GNOME"], installed=found), expected)
        for exec_line in ("missing %F", "sh"):
            keys = share.parse_desktop_entry(entry(exec_line=exec_line))
            self.assertIsNone(share.desktop_app(keys, "v.desktop", installed=found))
        single = share.desktop_app(share.parse_desktop_entry(entry(exec_line="sh %f")), "v.desktop", installed=found)
        self.assertFalse(single["multiple"])

    def test_a_users_hidden_copy_hides_the_system_entry(self):
        with tempfile.TemporaryDirectory() as root:
            own, system = Path(root, "own"), Path(root, "system")
            for folder in (own / "applications", system / "applications" / "vendor"):
                folder.mkdir(parents=True)
            (system / "applications" / "viewer.desktop").write_text(entry(), encoding="utf-8")
            (system / "applications" / "vendor" / "tool.desktop").write_text(entry("Tool"), encoding="utf-8")
            (own / "applications" / "viewer.desktop").write_text("[Desktop Entry]\nHidden=true\n", encoding="utf-8")
            apps = share.installed_apps([str(own), str(system)], installed=lambda _: True)
        self.assertEqual(sorted(apps), ["vendor-tool.desktop"])


class AssociationTests(unittest.TestCase):
    apps = {
        "viewer.desktop": {"name": "Viewer", "multiple": True, "types": ["image/png", "image/jpeg"]},
        "paint.desktop": {"name": "Paint", "multiple": False, "types": ["image/*"]},
        "hex.desktop": {"name": "Hex", "multiple": True, "types": [share.OCTET]},
        "text.desktop": {"name": "Text", "multiple": True, "types": ["text/plain"]},
    }

    def families(self, *types):
        return [share.mime_family(kind, {}) for kind in types]

    def test_every_file_must_match_and_defaults_come_first(self):
        lists = share.merge_mimeapps([share.parse_mimeapps(
            "[Default Applications]\nimage/png=gone.desktop;paint.desktop;\nimage/jpeg=paint.desktop\n")])
        rows = share.app_targets(self.apps, self.families("image/png", "image/jpeg"), lists, 2)
        self.assertEqual([(row["id"], row["default"], row["match"], row["ready"]) for row in rows],
                         [("paint.desktop", True, "exact", False), ("viewer.desktop", False, "exact", True),
                          ("hex.desktop", False, "fallback", True)])
        rows = share.app_targets(self.apps, self.families("image/png", "text/plain"), NO_LISTS, 2)
        self.assertEqual([row["id"] for row in rows], ["hex.desktop"])

    def test_a_default_that_differs_between_files_is_not_shown(self):
        lists = share.merge_mimeapps([share.parse_mimeapps(
            "[Default Applications]\nimage/png=viewer.desktop\nimage/jpeg=paint.desktop\n")])
        rows = share.app_targets(self.apps, self.families("image/png", "image/jpeg"), lists, 2)
        self.assertFalse(any(row["default"] for row in rows))

    def test_removed_and_added_associations(self):
        user = share.parse_mimeapps("[Removed Associations]\nimage/png=paint.desktop;\n"
                                    "[Added Associations]\nimage/png=text.desktop;\n")
        system = share.parse_mimeapps("[Added Associations]\nimage/png=paint.desktop;\n")
        lists = share.merge_mimeapps([user, system])
        rows = share.app_targets(self.apps, self.families("image/png"), lists, 1)
        self.assertEqual([row["id"] for row in rows], ["text.desktop", "viewer.desktop", "hex.desktop"])
        self.assertEqual(rows[0]["match"], "exact")

    def test_mimeapps_paths_follow_the_desktop_and_xdg_order(self):
        env = {"HOME": "/home/u", "XDG_CURRENT_DESKTOP": "KDE:Marshmallow", "XDG_DATA_DIRS": "/usr/share"}
        self.assertEqual(share.mimeapps_paths(env)[:3], ["/home/u/.config/kde-mimeapps.list",
                                                         "/home/u/.config/marshmallow-mimeapps.list",
                                                         "/home/u/.config/mimeapps.list"])
        self.assertEqual(share.data_dirs({"XDG_DATA_HOME": "relative", "XDG_DATA_DIRS": "/a:b"}), ["/a"])


class BluetoothTests(unittest.TestCase):
    def test_parsers(self):
        shown = "\x1b[0;94mController 00:11:22:33:44:55 (public)\x1b[0m\n\tPowered: yes\n"
        self.assertEqual(share.parse_bt_show(shown), "ready")
        self.assertEqual(share.parse_bt_show(shown.replace("yes", "no")), "off")
        self.assertIsNone(share.parse_bt_show("No default controller available\n"))
        self.assertEqual(share.parse_bt_devices("Device aa:bb:cc:dd:ee:01 폰\nDevice AA:BB:CC:DD:EE:01 x\n"
                                                "[NEW] Device zz\nDevice AA:BB:CC:DD:EE:02 헤드폰\n"),
                         ["AA:BB:CC:DD:EE:01", "AA:BB:CC:DD:EE:02"])
        row = share.parse_bt_info(info(), "aa:bb:cc:dd:ee:01")
        self.assertEqual((row["name"], row["push"]), ("내 휴대폰", True))
        self.assertTrue(share.approved(row))
        self.assertIsNone(share.parse_bt_info(info(), "AA:BB:CC:DD:EE:09"))
        for changed in ({"trusted": "no"}, {"paired": "no"}, {"blocked": "yes"}, {"uuids": (AUDIO,)}):
            with self.subTest(changed=changed):
                self.assertFalse(share.approved(share.parse_bt_info(info(**changed), "AA:BB:CC:DD:EE:01")))
        unnamed = share.parse_bt_info(info(name="AA-BB-CC-DD-EE-01"), "AA:BB:CC:DD:EE:01")
        self.assertEqual(unnamed["name"], "AA:BB:CC:DD:EE:01")

    def fake(self, replies):
        calls = []

        def run(args):
            calls.append(args[1:])
            return replies.get(" ".join(args[1:]))
        return run, calls

    def test_unknown_states_are_kept_apart_from_an_empty_list(self):
        self.assertEqual(share.bluetooth_targets(which=lambda _: None)["reason"], "tool-missing")
        which = lambda _: "/usr/bin/bluetoothctl"  # noqa: E731
        run, _ = self.fake({})
        self.assertEqual(share.bluetooth_targets(run, which)["reason"], "service-unavailable")
        run, _ = self.fake({"show": (1, "No default controller available\n")})
        self.assertEqual(share.bluetooth_targets(run, which)["reason"], "no-controller")
        run, _ = self.fake({"show": (0, "Controller 00:11:22:33:44:55\n\tPowered: no\n")})
        self.assertEqual(share.bluetooth_targets(run, which), {"state": "off", "reason": "powered-off", "devices": []})

    def test_only_paired_trusted_push_devices_are_listed(self):
        which = lambda _: "/usr/bin/bluetoothctl"  # noqa: E731
        run, calls = self.fake({
            "show": (0, "Controller 00:11:22:33:44:55\n\tPowered: yes\n"),
            "devices Paired": (1, "Invalid command\n"),
            "paired-devices": (0, "Device AA:BB:CC:DD:EE:01 폰\nDevice AA:BB:CC:DD:EE:02 헤드폰\n"
                                  "Device AA:BB:CC:DD:EE:03 노트북\n"),
            "info AA:BB:CC:DD:EE:01": (0, info()),
            "info AA:BB:CC:DD:EE:02": (0, info("AA:BB:CC:DD:EE:02", "헤드폰", uuids=(AUDIO,))),
            "info AA:BB:CC:DD:EE:03": (0, info("AA:BB:CC:DD:EE:03", "노트북", trusted="no")),
        })
        result = share.bluetooth_targets(run, which)
        self.assertEqual(result["state"], "ready")
        self.assertEqual(result["devices"], [{"address": "AA:BB:CC:DD:EE:01", "name": "내 휴대폰", "icon": "phone"}])
        self.assertIn(["paired-devices"], calls)


class FakeError(Exception):
    pass


class FakeBus:
    error = FakeError

    def __init__(self, steps, gone_after=None):
        self.steps, self.gone_after = list(steps), gone_after
        self.calls, self.polls = [], 0

    def create_session(self, address):
        self.calls.append(("create", address))
        return "/org/bluez/obex/client/session3"

    def watch(self, session):
        self.calls.append(("watch", session))

    def send_file(self, session, path):
        self.calls.append(("send", path))
        number = sum(call[0] == "send" for call in self.calls)
        return f"{session}/transfer{number}", {"Status": "queued", "Size": 3, "Name": "a"}

    def last(self, transfer):
        return {}

    def properties(self, transfer):
        self.polls += 1
        if self.gone_after is not None and self.polls > self.gone_after:
            raise FakeError()
        return self.steps.pop(0) if self.steps else {"Status": "complete", "Transferred": 3}

    def cancel(self, transfer):
        self.calls.append(("cancel", transfer))

    def remove_session(self, session):
        self.calls.append(("remove", session))


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        self.refs = []
        for name in ("첫 파일.txt", "둘.txt"):
            (self.root / name).write_bytes(b"abc")
            self.refs.append(share.resolve_file(str(self.root / name)))
        self.events = []

    def tearDown(self):
        self.folder.cleanup()

    def send(self, bus, stopping=lambda: False, clock=None):
        ticks = iter(range(0, 10_000, 30))
        return share.run_device_transfers(bus, "AA:BB:CC:DD:EE:01", self.refs, emit=self.events.append,
                                          stopping=stopping, clock=clock or (lambda: next(ticks)),
                                          sleep=lambda _: None, start_ticks=None)

    def test_each_file_goes_through_one_session_that_is_removed(self):
        bus = FakeBus([{"Status": "active", "Transferred": 1}])
        results = self.send(bus)
        self.assertEqual([row["result"] for row in results], ["complete", "complete"])
        self.assertEqual(bus.calls[0], ("create", "AA:BB:CC:DD:EE:01"))
        self.assertEqual(bus.calls[-1], ("remove", "/org/bluez/obex/client/session3"))
        self.assertEqual([event["event"] for event in self.events][:2], ["session", "transfer"])

    def test_a_cancel_request_cancels_the_running_transfer(self):
        bus = FakeBus([{"Status": "active", "Transferred": 1}] * 5)
        flag = {"polls": 0}

        def stopping():
            flag["polls"] += 1
            return flag["polls"] > 2
        results = self.send(bus, stopping)
        self.assertEqual(results, [{"file": "첫 파일.txt", "transfer": "/org/bluez/obex/client/session3/transfer1",
                                    "result": "cancelled"}])
        self.assertIn(("cancel", "/org/bluez/obex/client/session3/transfer1"), bus.calls)
        self.assertEqual(share.unsent_error({"results": results})["error"], "cancelled")

    def test_a_file_changed_before_its_turn_is_not_sent(self):
        bus = FakeBus([])
        original = bus.properties

        def change_second(transfer):
            (self.root / "둘.txt").write_bytes(b"changed!")
            return original(transfer)
        bus.properties = change_second
        results = self.send(bus)
        self.assertEqual([row["result"] for row in results], ["complete", "changed-before-send"])
        self.assertEqual(sum(call[0] == "send" for call in bus.calls), 1)
        self.assertEqual(share.unsent_error({"results": results})["error"], "file-changed")

    def test_a_silent_receiver_times_out_and_a_vanished_transfer_is_unconfirmed(self):
        bus = FakeBus([{"Status": "queued"}] * 100)
        results = self.send(bus)
        self.assertEqual(results[0]["result"], "stalled")
        bus = FakeBus([], gone_after=0)
        self.assertEqual(self.send(bus)[0]["result"], "unconfirmed")

    def test_transfer_step(self):
        state = {}
        self.assertEqual(share.transfer_step(state, {"Status": "queued"}, 0), "wait")
        self.assertEqual(share.transfer_step(state, {"Status": "queued"}, share.QUEUE_LIMIT), "stalled")
        state = {}
        share.transfer_step(state, {"Status": "active", "Transferred": 1}, 0)
        self.assertEqual(share.transfer_step(state, {"Status": "active", "Transferred": 2}, 59), "wait")
        self.assertEqual(share.transfer_step(state, {"Status": "active", "Transferred": 2}, 59 + share.STALL_LIMIT),
                         "stalled")
        self.assertEqual(share.transfer_step(state, {"Status": "error"}, 0), "error")

    def test_status_reads_the_transfer_with_busctl(self):
        reply = json.dumps({"type": "a{sv}", "data": [{"Status": {"type": "s", "data": "active"},
                                                       "Transferred": {"type": "t", "data": 10},
                                                       "Size": {"type": "t", "data": 20},
                                                       "Name": {"type": "s", "data": "사진‮.png"}}]})
        calls = []

        def run(args):
            calls.append(args)
            return 0, reply
        path = "/org/bluez/obex/client/session1/transfer2"
        value = share.transfer_status(path, run, lambda _: "/usr/bin/busctl")
        self.assertEqual(value, {"status": "active", "transferred": 10, "size": 20, "name": "사진 .png",
                                 "transfer": path})
        self.assertIn("--user", calls[0])
        for bad in ("/org/bluez/obex/client/session1", "/x;rm -rf", None):
            with self.subTest(path=bad), self.assertRaises(ShareError):
                share.transfer_status(bad, run, lambda _: "/usr/bin/busctl")
        with self.assertRaises(ShareError) as caught:
            share.transfer_status(path, lambda _: (1, ""), lambda _: "/usr/bin/busctl")
        self.assertEqual(caught.exception.code, "transfer-gone")


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        root = Path(self.folder.name)
        apps = root / "data" / "applications"
        apps.mkdir(parents=True)
        (apps / "viewer.desktop").write_text(entry(), encoding="utf-8")
        self.env = {"HOME": str(root), "XDG_DATA_HOME": str(root / "data"), "XDG_DATA_DIRS": str(root / "none"),
                    "XDG_CONFIG_HOME": str(root / "config"), "XDG_CONFIG_DIRS": str(root / "none")}
        self.file = root / "사진 1.png"
        self.file.write_bytes(b"png")
        self.refs = share.resolve_files([str(self.file)])

    def tearDown(self):
        self.folder.cleanup()

    def test_without_confirm_only_the_plan_is_returned(self):
        launched = []
        value = share.app_send("viewer.desktop", self.refs, confirm=False, env=self.env, run=launched.append)
        self.assertFalse(value["confirmed"])
        self.assertEqual(value["target"]["id"], "viewer.desktop")
        self.assertRegex(value["planId"], "^[0-9a-f]{32}$")
        self.assertEqual(launched, [])

    def test_confirm_launches_through_gio_with_list_arguments(self):
        seen = []

        class Done:
            returncode = 0

        def run(command, **kwargs):
            seen.append(command)
            return Done()
        plan = share.app_send("viewer.desktop", self.refs, confirm=False, env=self.env)
        with patch.object(share.shutil, "which", lambda name: f"/usr/bin/{name}"):
            value = share.app_send("viewer.desktop", self.refs, confirm=True, expected=plan["planId"],
                                   env=self.env, run=run)
        self.assertTrue(value["launched"])
        self.assertEqual(seen[0][:2], ["/usr/bin/gio", "launch"])
        self.assertTrue(seen[0][2].endswith("viewer.desktop"))
        self.assertEqual(seen[0][3:], [str(self.file.resolve())])

    def test_a_changed_file_or_plan_stops_before_launch(self):
        seen = []
        plan = share.app_send("viewer.desktop", self.refs, confirm=False, env=self.env)
        with patch.object(share.shutil, "which", lambda name: f"/usr/bin/{name}"):
            with self.assertRaises(ShareError) as caught:
                share.app_send("viewer.desktop", self.refs, confirm=True, expected="0" * 32, env=self.env,
                               run=seen.append)
            self.assertEqual(caught.exception.code, "plan-changed")
            self.file.write_bytes(b"another png")
            with self.assertRaises(ShareError) as caught:
                share.app_send("viewer.desktop", self.refs, confirm=True, expected=plan["planId"], env=self.env,
                               run=seen.append)
            self.assertEqual(caught.exception.code, "file-changed")
        self.assertEqual(seen, [])

    def test_unmatched_or_single_file_apps_are_refused(self):
        for app, code in (("other.desktop", "app-not-offered"), ("../x.desktop", "invalid-app")):
            with self.subTest(app=app), self.assertRaises(ShareError) as caught:
                share.app_send(app, self.refs, confirm=False, env=self.env)
            self.assertEqual(caught.exception.code, code)
        second = self.file.with_name("b.jpg")
        second.write_bytes(b"jpg")
        Path(self.env["XDG_DATA_HOME"], "applications", "viewer.desktop").write_text(
            entry(exec_line="sh %f"), encoding="utf-8")
        refs = share.resolve_files([str(self.file), str(second)])
        with self.assertRaises(ShareError) as caught:
            share.app_send("viewer.desktop", refs, confirm=False, env=self.env)
        self.assertEqual(caught.exception.code, "single-file-app")

    def test_devices_must_be_approved_and_plans_do_not_connect(self):
        ready = {"state": "ready", "reason": None,
                 "devices": [{"address": "AA:BB:CC:DD:EE:01", "name": "폰", "icon": "phone"}]}

        def no_bus():
            raise AssertionError("a plan must not open D-Bus")
        value = share.device_send("aa:bb:cc:dd:ee:01", self.refs, confirm=False, bluetooth=lambda: ready,
                                  bus_factory=no_bus)
        self.assertEqual(value["target"], {"kind": "device", "address": "AA:BB:CC:DD:EE:01", "name": "폰"})
        for address, found, code in (("AA:BB:CC:DD:EE:02", ready, "device-not-approved"),
                                     ("AA:BB", ready, "invalid-device"),
                                     ("AA:BB:CC:DD:EE:01", {"state": "unknown", "reason": "tool-missing",
                                                            "devices": []}, "device-unavailable")):
            with self.subTest(code=code), self.assertRaises(ShareError) as caught:
                share.device_send(address, self.refs, confirm=True, bluetooth=lambda found=found: found,
                                  bus_factory=no_bus)
            self.assertEqual(caught.exception.code, code)


class SenderRecordTests(unittest.TestCase):
    def test_records_are_private_and_cancel_needs_a_live_sender(self):
        transfer = "/org/bluez/obex/client/session1/transfer1"
        with tempfile.TemporaryDirectory() as runtime:
            env = {"XDG_RUNTIME_DIR": runtime}
            record = share.register_sender(transfer, 4242, 7, env)
            self.assertEqual(os.stat(record).st_mode & 0o777, 0o600)
            self.assertEqual(os.stat(os.path.dirname(record)).st_mode & 0o777, 0o700)
            self.assertEqual(share.read_sender(transfer, env), {"transfer": transfer, "pid": 4242, "startTicks": 7})
            self.assertIsNone(share.read_sender(transfer.replace("1", "2"), env))
            share.unregister_sender(record)
            with self.assertRaises(ShareError) as caught:
                share.cancel_transfer(transfer, env)
            self.assertEqual(caught.exception.code, "transfer-not-found")
        with self.assertRaises(ShareError) as caught:
            share.cancel_transfer("/org/bluez/obex/client/session1", {})
        self.assertEqual(caught.exception.code, "invalid-transfer")


if __name__ == "__main__":
    unittest.main()
