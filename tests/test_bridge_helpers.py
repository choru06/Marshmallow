#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""bridge.py with fake device tools: slow or broken CLIs still give one JSON reply."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = ROOT / "companion-shell/bridge.py"
sys.path.insert(0, str(BRIDGE.parent))


def fake(folder, name, body):
    path = folder / name
    path.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
    path.chmod(0o755)


class BridgeHelperTests(unittest.TestCase):
    def run_bridge(self, tools, *args):
        with tempfile.TemporaryDirectory() as folder:
            bin_dir = Path(folder) / "bin"
            bin_dir.mkdir()
            for name, body in tools.items():
                fake(bin_dir, name, body)
            env = {"PATH": str(bin_dir), "HOME": folder, "XDG_CONFIG_HOME": folder, "LANG": "C"}
            started = time.monotonic()
            result = subprocess.run([sys.executable, "-B", str(BRIDGE), *args], env=env,
                                    capture_output=True, text=True, timeout=30)
            return result, time.monotonic() - started

    def test_home_storage_counts_available_not_reserved_blocks_and_never_paths(self):
        from types import SimpleNamespace
        spec = importlib.util.spec_from_file_location("bridge_storage", BRIDGE)
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        info = SimpleNamespace(f_frsize=4096, f_bsize=8192, f_blocks=1000, f_bfree=250, f_bavail=200)
        with patch.object(bridge.Path, "home", return_value=Path("/fixture/home")), \
                patch.object(bridge.os, "statvfs", return_value=info) as probe:
            self.assertEqual(bridge.main(["storage"]), {"total":4096000, "available":819200})
            probe.assert_called_once_with(Path("/fixture/home"))
            info.f_bavail = 0
            self.assertEqual(bridge.home_storage()["available"], 0)
            info.f_frsize = 0
            self.assertEqual(bridge.home_storage()["total"], 8192000)
            for total, available in ((0, 0), (100, -1), (100, 101), (2**53, 1)):
                info.f_blocks, info.f_bavail = total, available
                with self.assertRaises(bridge.BridgeError):
                    bridge.home_storage()
        with patch.object(bridge.os, "statvfs", side_effect=OSError):
            with self.assertRaises(bridge.BridgeError) as failed:
                bridge.home_storage()
            self.assertEqual(failed.exception.code, "storage-unavailable")

    def test_home_storage_bridge_needs_no_external_tools(self):
        result, _ = self.run_bridge({}, "storage")
        self.assertEqual(result.returncode, 0, result.stderr)
        value = json.loads(result.stdout)["value"]
        self.assertEqual(set(value), {"total", "available"})
        self.assertGreater(value["total"], 0)
        self.assertTrue(0 <= value["available"] <= value["total"])


    def test_storage_breakdown_counts_allocated_bytes_without_following_links(self):
        spec = importlib.util.spec_from_file_location("bridge_breakdown", BRIDGE)
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            home = root / "home"
            home.mkdir()
            outside = root / "outside"
            outside.mkdir()
            (outside / "private").write_bytes(b"x" * 65536)
            work = home / "프로젝트 #1"
            work.mkdir()
            first = work / "asset"
            first.write_bytes(b"x" * 8192)
            os.link(first, work / "duplicate")
            (work / "outside").symlink_to(outside, target_is_directory=True)
            (work / "loop").symlink_to(work, target_is_directory=True)
            os.mkfifo(work / "pipe")
            direct = home / "document"
            direct.write_bytes(b"x" * 4096)
            result = bridge.home_storage_breakdown(home)
            self.assertFalse(result["partial"])
            rows = {(row["kind"],row["name"]):row["bytes"] for row in result["rows"]}
            self.assertEqual(rows, {("folder","프로젝트 #1"):first.stat().st_blocks*512,
                                    ("files",""):direct.stat().st_blocks*512})
            self.assertEqual(first.read_bytes(), b"x"*8192)
            self.assertEqual((outside/"private").stat().st_size, 65536)
            self.assertNotIn(str(home), json.dumps(result))
            limited = bridge.home_storage_breakdown(home,max_entries=1)
            self.assertTrue(limited["partial"])
            self.assertEqual(limited["scanned"],1)
            expired = bridge.home_storage_breakdown(home,seconds=0)
            self.assertTrue(expired["partial"])
            self.assertEqual(expired["scanned"],0)
            root_alias = root / "root-alias"
            root_alias.symlink_to("/", target_is_directory=True)
            with self.assertRaises(bridge.BridgeError):
                bridge.home_storage_breakdown(root_alias)

    def test_storage_breakdown_counts_direct_files_before_large_subtree(self):
        from contextlib import contextmanager
        spec = importlib.util.spec_from_file_location("bridge_breakdown_budget", BRIDGE)
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            cache = home / "00-cache"
            cache.mkdir()
            for index in range(8):
                (cache / str(index)).write_bytes(b"x" * 4096)
            direct = home / "zz-model.blend"
            direct.write_bytes(b"x" * 8192)
            scan = os.scandir

            @contextmanager
            def ordered(fd):
                with scan(fd) as stream:
                    yield iter(sorted(stream, key=lambda entry: entry.name))

            with patch.object(bridge.os, "scandir", ordered):
                result = bridge.home_storage_breakdown(home, max_entries=5)
            self.assertTrue(result["partial"])
            self.assertEqual(result["scanned"], 5)
            self.assertEqual([row["bytes"] for row in result["rows"] if row["kind"] == "files"],
                             [direct.stat().st_blocks * 512])

    def test_storage_breakdown_ranks_only_eight_groups_and_is_explicit(self):
        spec = importlib.util.spec_from_file_location("bridge_breakdown_rank", BRIDGE)
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            for index in range(10):
                directory = home / str(index)
                directory.mkdir()
                (directory / "data").write_bytes(b"x" * ((index+1)*4096))
            with patch.object(bridge.Path,"home",return_value=home):
                result = bridge.main(["storage-breakdown"])
            self.assertFalse(result["partial"])
            self.assertEqual(len(result["rows"]),8)
            self.assertEqual([row["bytes"] for row in result["rows"]],
                             sorted([row["bytes"] for row in result["rows"]],reverse=True))
            self.assertEqual(result["scanned"],20)

    def test_storage_group_open_revalidates_identity_and_never_follows_symlinks(self):
        spec = importlib.util.spec_from_file_location("bridge_storage_open", BRIDGE)
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            home = root / "home"
            home.mkdir()
            work = home / "프로젝트 # %"
            work.mkdir()
            (work / "asset").write_bytes(b"x" * 8192)
            (home / "direct").write_bytes(b"x" * 4096)
            outside = root / "outside"
            outside.mkdir()
            rows = {row["kind"]: row for row in bridge.home_storage_breakdown(home)["rows"]}
            with patch.object(bridge, "launch_file_manager", return_value={"requested": True}) as launch:
                for kind, target in (("folder", work), ("files", home)):
                    row = rows[kind]
                    self.assertEqual(bridge.open_storage_group(kind, row["name"], row["openToken"], home=home),
                                     {"requested": True})
                    self.assertEqual(launch.call_args.args[:2], (target.as_uri(), target.as_uri()))
                launch.reset_mock()
                row = rows["folder"]
                for name in ("../outside", "/tmp", ".", "..", "other", ""):
                    with self.assertRaises(bridge.BridgeError):
                        bridge.open_storage_group("folder", name, row["openToken"], home=home)
                with self.assertRaises(bridge.BridgeError):
                    bridge.open_storage_group("folder", row["name"], "0" * 64, home=home)
                work.rename(home / "old")
                work.symlink_to(outside, target_is_directory=True)
                with self.assertRaises(bridge.BridgeError):
                    bridge.open_storage_group("folder", row["name"], row["openToken"], home=home)
                work.unlink()
                work.mkdir()
                with self.assertRaises(bridge.BridgeError):
                    bridge.open_storage_group("folder", row["name"], row["openToken"], home=home)
                launch.assert_not_called()

    def test_file_place_only_resolves_fixed_existing_user_directories(self):
        from urllib.parse import unquote, urlsplit
        reply, calls = self.bridge({}, "file-place", "home")
        self.assertTrue(reply["ok"], reply)
        self.assertEqual(calls, [])
        self.assertTrue(reply["value"]["url"].startswith("file:///"))
        for invalid in ("/etc", "trash", "https://example.com", "DOWNLOAD"):
            reply, calls = self.bridge({}, "file-place", invalid)
            self.assertEqual(reply["error"], "place-invalid")
            self.assertEqual(calls, [])
        body = 'case "$1" in DOWNLOAD) mkdir -p "$HOME/다운로드 #1"; printf "%s\\n" "$HOME/다운로드 #1";; *) exit 1;; esac'
        # The fixture PATH intentionally excludes system tools.
        body = body.replace("mkdir", "/usr/bin/mkdir")
        reply, calls = self.bridge({"xdg-user-dir":body}, "file-place", "downloads")
        self.assertTrue(reply["ok"], reply)
        self.assertEqual(calls, ["xdg-user-dir DOWNLOAD"])
        url = urlsplit(reply["value"]["url"])
        self.assertEqual(url.scheme, "file")
        self.assertEqual(url.fragment, "")
        self.assertTrue(unquote(url.path).endswith("/다운로드 #1"))
        for body in ('printf "%s\\n" "$HOME"', 'echo relative', 'echo /nonexistent-marshmallow-fixture',
                     'echo /etc', 'printf "%s\\n" "$HOME/../.."'):
            reply, _ = self.bridge({"xdg-user-dir":body}, "file-place", "downloads")
            self.assertEqual(reply["error"], "place-unavailable")
        reply, _ = self.bridge({}, "file-place", "downloads")
        self.assertEqual(reply["error"], "place-unavailable")


    def test_literal_folder_path_is_confined_to_home_and_read_only(self):
        spec = importlib.util.spec_from_file_location("bridge_folder", BRIDGE)
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            home = root / "home"
            home.mkdir()
            outside = root / "outside"
            outside.mkdir()
            target = home / "Work" / "블렌더 #1 %20"
            target.mkdir(parents=True)
            (home / "file").write_text("untouched")
            (home / "escape").symlink_to(outside, target_is_directory=True)
            (home / "alias").symlink_to(target, target_is_directory=True)
            with patch.object(bridge.Path, "home", return_value=home):
                for value in ("~/Work/블렌더 #1 %20", str(target), "~/alias"):
                    self.assertEqual(bridge.main(["file-folder", value]), {"url": target.as_uri()})
                self.assertEqual(bridge.main(["file-folder", "~/"]), {"url": home.as_uri()})
                for value in ("~/missing", "~/file", "~/escape", str(outside), str(home)+"-other",
                              "~/work/블렌더 #1 %20", "~/Work/%2e%2e"):
                    with self.assertRaises(bridge.BridgeError):
                        bridge.main(["file-folder", value])
                for value in ("../outside", "~/../outside", "~/Work/../file", "file:///tmp", "~other/a",
                              "//etc", "~/a//b", "~/a\\b", "~/a\nb", "~/a\u202eb", "~/a\0b"):
                    with self.assertRaises(bridge.BridgeError) as failed:
                        bridge.main(["file-folder", value])
                    self.assertEqual(failed.exception.code, "place-invalid")
            self.assertFalse((home / "missing").exists())
            self.assertEqual((home / "file").read_text(), "untouched")

    def test_external_storage_only_reads_visible_external_filesystems(self):
        spec = importlib.util.spec_from_file_location("bridge_external_storage", BRIDGE)
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        service = "org.freedesktop.UDisks2"
        drive_path = "/org/freedesktop/UDisks2/drives/fixture"
        prefix = "/org/freedesktop/UDisks2/block_devices/"
        def field(kind, value):
            return {"type":kind, "data":value}
        def block(label, mounts, system=False, ignore=False, drive=drive_path):
            return {service+".Block":{"HintSystem":field("b",system),"HintIgnore":field("b",ignore),
                "Drive":field("o",drive),"IdLabel":field("s",label)},
                service+".Filesystem":{"MountPoints":field("aay",mounts)}}
        def mount(path):
            return list(path.encode("utf-8")) + [0]
        objects = {drive_path:{service+".Drive":{"ConnectionBus":field("s","usb"),
                    "Removable":field("b",False),"MediaAvailable":field("b",True)}},
            prefix+"sdb1":block("USB <테스트>",[mount("/run/media/test/USB #1")]),
            prefix+"sdb2":block("Empty",[]),
            prefix+"sdb3":block("Other",[mount("/run/media/other/Private")]),
            prefix+"sdb4":block("System",[mount("/")],system=True),
            prefix+"sdb5":block("Hidden",[],ignore=True),
            prefix+"sdb6":block("No drive",[],drive="/")}
        result = bridge.external_storage_rows(objects,"test")
        rows = {row["device"]:row for row in result["rows"]}
        self.assertEqual(set(rows),{"sdb1","sdb2","sdb3"})
        self.assertEqual(rows["sdb1"]["url"],"file:///run/media/test/USB%20%231")
        self.assertTrue(rows["sdb1"]["mounted"])
        self.assertFalse(rows["sdb2"]["mounted"])
        self.assertTrue(rows["sdb3"]["mounted"])
        self.assertEqual(rows["sdb3"]["url"],"")
        self.assertEqual(bridge.external_storage_rows({},"test"),{"rows":[],"truncated":False})
        envelope = {"type":"a{oa{sa{sv}}}","data":[objects]}
        with patch.object(bridge,"output",return_value=json.dumps(envelope)) as call, \
             patch.object(bridge.pwd,"getpwuid",return_value=type("User",(),{"pw_name":"test"})()):
            self.assertEqual(bridge.main(["external-storage"]),result)
            call.assert_called_once_with(["busctl","--system","--auto-start=no","--json=short","call",
                service,"/org/freedesktop/UDisks2","org.freedesktop.DBus.ObjectManager","GetManagedObjects"])
        reply, calls = self.bridge({}, "external-storage")
        self.assertEqual(reply["error"],"storage-unavailable")
        self.assertEqual(calls,[])
        objects[prefix+"sdb1"] = block("Bad", [[1,2]])
        with self.assertRaises(ValueError):
            bridge.external_storage_rows(objects,"test")
        # A mount path with a bidi override or control character is listed but never opened.
        for odd in ("/run/media/test/\u202eUSB", "/run/media/test/a\nb"):
            odd_rows = bridge.external_storage_rows({drive_path:objects[drive_path],
                prefix+"sdc1":block("Odd",[mount(odd)])},"test")["rows"]
            self.assertEqual(odd_rows[0]["url"],"")
            self.assertTrue(odd_rows[0]["mounted"])

    def test_external_storage_open_rechecks_mount_and_only_hands_off_to_file_manager(self):
        spec = importlib.util.spec_from_file_location("bridge_external_open", BRIDGE)
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        token = "a" * 64
        listing = {"rows":[{"device":"sdb1","label":"USB","mounted":True,"url":"file:///run/media/test/USB%20%231","openToken":token},
                           {"device":"sdb2","label":"Other","mounted":True,"url":""}],"truncated":False}
        tools = {"gio":"/usr/bin/gio","kioclient6":None,"kioclient":None}
        with patch.object(bridge,"external_storage",return_value=listing), \
             patch.object(bridge.shutil,"which",side_effect=tools.get), \
             patch.dict(os.environ,{"XDG_CURRENT_DESKTOP":"niri"}), \
             patch.object(bridge.os.path,"ismount",return_value=True) as ismount, \
             patch.object(bridge,"handoff_file_manager") as run:
            self.assertEqual(bridge.main(["open-external-storage","sdb1",token]),{"requested":True})
            ismount.assert_called_once_with(Path("/run/media/test/USB #1"))
            run.assert_called_once_with(["/usr/bin/gio","open","file:///run/media/test/USB%20%231"])
            run.reset_mock()
            for device in ("sdb2","sdb9"):
                with self.assertRaises(bridge.BridgeError) as caught:
                    bridge.main(["open-external-storage",device,token])
                self.assertEqual(caught.exception.code,"storage-changed")
            for stale in ("b" * 64, "c" * 64):
                with self.assertRaises(bridge.BridgeError) as caught:
                    bridge.main(["open-external-storage","sdb1",stale])
                self.assertEqual(caught.exception.code,"storage-changed")
            ismount.return_value = False
            with self.assertRaises(bridge.BridgeError) as caught:
                bridge.main(["open-external-storage","sdb1",token])
            self.assertEqual(caught.exception.code,"storage-changed")
            with self.assertRaises(bridge.BridgeError) as caught:
                bridge.main(["open-external-storage","../sdb1",token])
            self.assertEqual(caught.exception.code,"storage-device")
            run.assert_not_called()
        reply, calls = self.bridge({"busctl":"exit 1","gio":"exit 0"},"open-external-storage","sdb1",token)
        self.assertEqual(reply["error"],"storage-unavailable")
        self.assertEqual(calls,["busctl --system --auto-start=no --json=short call org.freedesktop.UDisks2 "
                                "/org/freedesktop/UDisks2 org.freedesktop.DBus.ObjectManager GetManagedObjects"])
        # The home hand-off uses the same detached launcher and never waits on the file manager.
        started = time.monotonic()
        reply, calls = self.bridge({"gio":"/bin/sleep 9 &\nexit 0"},"open-file-manager",env={"XDG_CURRENT_DESKTOP":"niri"})
        self.assertTrue(reply["ok"],reply)
        self.assertLess(time.monotonic()-started,5)
        self.assertEqual(len(calls),1)
        self.assertTrue(calls[0].startswith("gio open file:///"),calls)
        reply, calls = self.bridge({},"open-file-manager")
        self.assertEqual(reply["error"],"file-manager-unavailable")

    def test_external_storage_mount_requires_identity_and_observed_user_mount(self):
        spec = importlib.util.spec_from_file_location("bridge_external_mount", BRIDGE)
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        service = bridge.UDISKS
        drive_path = "/org/freedesktop/UDisks2/drives/fixture"
        path = bridge.STORAGE_PREFIX + "sdb1"
        def field(kind, value):
            return {"type":kind,"data":value}
        drive = {service+".Drive":{"ConnectionBus":field("s","usb"),"Removable":field("b",False),
                  "MediaAvailable":field("b",True),"Id":field("s","fixture-drive")}}
        block = {"HintSystem":field("b",False),"HintIgnore":field("b",False),"Drive":field("o",drive_path),
                 "IdLabel":field("s","USB"),"Id":field("s","fixture-block"),"IdUUID":field("s","fixture-fs"),
                 "DeviceNumber":field("t",2049)}
        def listing(points, **override):
            objects = {drive_path:drive, path:{service+".Block":{**block,**override},
                       service+".Filesystem":{"MountPoints":field("aay",[list(p.encode())+[0] for p in points])}}}
            return bridge.external_storage_rows(objects,"test")
        original = listing([])
        token = original["rows"][0]["mountToken"]
        self.assertRegex(token,r"^[a-f0-9]{64}$")
        self.assertNotIn("fixture-fs",json.dumps(original))
        mounted = listing(["/run/media/test/USB"])
        self.assertNotIn("mountToken",mounted["rows"][0])
        for changed in (mounted, listing([],IdUUID=field("s","other")), listing([],Id=field("s","")),
                        {"rows":[],"truncated":False}):
            with patch.object(bridge,"external_storage",return_value=changed), patch.object(bridge,"output") as call:
                with self.assertRaises(bridge.BridgeError) as caught:
                    bridge.mount_external_storage("sdb1",token)
                self.assertEqual(caught.exception.code,"storage-changed")
                call.assert_not_called()
        with patch.object(bridge,"external_storage",side_effect=[original,mounted]), patch.object(bridge,"output") as call:
            self.assertEqual(bridge.main(["mount-external-storage","sdb1",token]),mounted)
            call.assert_called_once_with(["busctl","--system","--auto-start=no","--allow-interactive-authorization=no",
                "call",service,path,service+".Filesystem","Mount","a{sv}","1","auth.no_user_interaction","b","true"],timeout=20)
        for observed in (original, listing(["/run/media/other/USB"]), listing(["/run/media/test/USB","/mnt/second"]),
                         listing(["/run/media/test/USB"],IdUUID=field("s","other")), {"rows":[],"truncated":False}):
            with patch.object(bridge,"external_storage",side_effect=[original,observed]), patch.object(bridge,"output") as call:
                with self.assertRaises(bridge.BridgeError) as caught:
                    bridge.mount_external_storage("sdb1",token)
                self.assertEqual(caught.exception.code,"storage-mount-unconfirmed")
                call.assert_called_once()
        with patch.object(bridge,"external_storage",return_value=original), patch.object(bridge,"output",side_effect=subprocess.TimeoutExpired("busctl",20)) as call:
            with self.assertRaises(bridge.BridgeError) as caught:
                bridge.mount_external_storage("sdb1",token)
            self.assertEqual(caught.exception.code,"storage-mount-failed")
            call.assert_called_once()
        with patch.object(bridge,"external_storage") as read, patch.object(bridge,"output") as call:
            with self.assertRaises(bridge.BridgeError):
                bridge.mount_external_storage("../sdb1",token)
            read.assert_not_called()
            call.assert_not_called()

    def test_external_storage_unmount_requires_identity_and_verified_single_user_mount(self):
        spec = importlib.util.spec_from_file_location("bridge_external_unmount", BRIDGE)
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        service = bridge.UDISKS
        drive_path = "/org/freedesktop/UDisks2/drives/fixture"
        path = bridge.STORAGE_PREFIX + "sdb1"
        def field(kind, value):
            return {"type": kind, "data": value}
        def mount(value):
            return list(value.encode()) + [0]
        drive = {service+".Drive":{"ConnectionBus":field("s","usb"),"Removable":field("b",False),
                  "MediaAvailable":field("b",True),"Id":field("s","fixture-drive")}}
        block = {"HintSystem":field("b",False),"HintIgnore":field("b",False),"Drive":field("o",drive_path),
                 "IdLabel":field("s","USB"),"Id":field("s","fixture-block"),"IdUUID":field("s","fixture-fs"),
                 "DeviceNumber":field("t",2049)}
        def listing(points, **override):
            objects = {drive_path:drive, path:{service+".Block":{**block,**override},
                       service+".Filesystem":{"MountPoints":field("aay",points)}}}
            return bridge.external_storage_rows(objects,"test")
        original = listing([mount("/run/media/test/USB")])
        row = original["rows"][0]
        token = row["unmountToken"]
        self.assertRegex(token, r"^[a-f0-9]{64}$")
        self.assertNotIn("fixture-fs", json.dumps(original))
        unmounted = listing([])
        self.assertEqual(unmounted["rows"][0]["storageIdentity"],row["storageIdentity"])
        self.assertNotIn("unmountToken",unmounted["rows"][0])
        self.assertNotIn("openToken",unmounted["rows"][0])
        self.assertRegex(row["openToken"],r"^[a-f0-9]{64}$")
        self.assertNotEqual(row["openToken"],token)
        for changed in (listing([mount("/run/media/test/Other")]),
                        listing([mount("/run/media/test/USB")],IdUUID=field("s","replacement"))):
            self.assertNotEqual(changed["rows"][0].get("openToken"),row["openToken"])
        for changed in (listing([mount("/run/media/test/USB")],IdUUID=field("s","other")),
                        listing([mount("/run/media/test/USB2")]), listing([mount("/run/media/other/USB")]),
                        listing([mount("/run/media/test/USB"),mount("/mnt/second")]),
                        listing([mount("/run/media/test/USB")],Id=field("s",""))):
            self.assertNotEqual(changed["rows"][0].get("unmountToken"),token)
            with patch.object(bridge,"external_storage",return_value=changed), patch.object(bridge,"output") as call:
                with self.assertRaises(bridge.BridgeError) as caught:
                    bridge.unmount_external_storage("sdb1",token)
                self.assertEqual(caught.exception.code,"storage-changed")
                call.assert_not_called()
        with patch.object(bridge,"external_storage",side_effect=[original,unmounted]), patch.object(bridge,"output") as call:
            self.assertEqual(bridge.main(["unmount-external-storage","sdb1",token]),unmounted)
            call.assert_called_once_with(["busctl","--system","--auto-start=no","--allow-interactive-authorization=no",
                "call",service,path,service+".Filesystem","Unmount","a{sv}","1","auth.no_user_interaction","b","true"],timeout=20)
        for observed in (original, {"rows":[],"truncated":False}, listing([],IdUUID=field("s","other"))):
            with patch.object(bridge,"external_storage",side_effect=[original,observed]), patch.object(bridge,"output") as call:
                with self.assertRaises(bridge.BridgeError) as caught:
                    bridge.unmount_external_storage("sdb1",token)
                self.assertEqual(caught.exception.code,"storage-unmount-unconfirmed")
                call.assert_called_once()
        with patch.object(bridge,"external_storage",return_value=original), \
             patch.object(bridge,"output",side_effect=subprocess.TimeoutExpired("busctl",20)) as call:
            with self.assertRaises(bridge.BridgeError) as caught:
                bridge.unmount_external_storage("sdb1",token)
            self.assertEqual(caught.exception.code,"storage-unmount-failed")
            call.assert_called_once()
        with patch.object(bridge,"external_storage") as read, patch.object(bridge,"output") as call:
            for device, bad in (("../sdb1",token),("sdb1","bad")):
                with self.assertRaises(bridge.BridgeError):
                    bridge.unmount_external_storage(device,bad)
            read.assert_not_called()
            call.assert_not_called()

    def test_trash_open_uses_only_fixed_virtual_location_and_no_fallback(self):
        for desktop, tools, expected in (
                ("KDE", {"kioclient6":"exit 0","gio":"exit 99"}, "kioclient6 exec trash:/"),
                ("KDE", {"kioclient":"exit 0"}, "kioclient exec trash:/"),
                ("GNOME", {"kioclient":"exit 99","gio":"exit 0"}, "gio open trash:///"),
                ("niri", {"kioclient":"exit 0"}, "kioclient exec trash:/")):
            reply, calls = self.bridge(tools,"open-trash",env={"XDG_CURRENT_DESKTOP":desktop})
            self.assertTrue(reply["ok"],reply)
            self.assertEqual(reply["value"],{"requested":True})
            self.assertEqual(calls,[expected])
        reply, calls = self.bridge({"kioclient6":"exit 1","gio":"exit 0"},"open-trash",
                                   env={"XDG_CURRENT_DESKTOP":"KDE"})
        self.assertEqual(reply["error"],"trash-open-failed")
        self.assertEqual(calls,["kioclient6 exec trash:/"])
        # A file manager that outlives the launcher must not hold the reply.
        started = time.monotonic()
        reply, calls = self.bridge({"gio":"/bin/sleep 9 &\nexit 0"},"open-trash",env={"XDG_CURRENT_DESKTOP":"niri"})
        self.assertTrue(reply["ok"],reply)
        self.assertLess(time.monotonic()-started,5)
        reply, calls = self.bridge({},"open-trash")
        self.assertEqual(reply["error"],"trash-unavailable")
        self.assertEqual(calls,[])
        reply, calls = self.bridge({"gio":"exit 0"},"open-trash","/etc/passwd")
        self.assertFalse(reply["ok"])
        self.assertEqual(calls,[])

    def test_long_lived_file_manager_survives_bridge_reply(self):
        # Unlike a launcher that forks a background app and exits, this
        # executable itself remains alive until after the bridge has replied.
        for tool, desktop in (("gio", "niri"), ("kioclient6", "KDE")):
            for action in ("open-trash", "open-file-manager"):
                with self.subTest(tool=tool, action=action), tempfile.TemporaryDirectory() as folder:
                    root = Path(folder)
                    fake(root, tool,
                         'i=0; while [ ! -e "$FIXTURE/release" ] && [ "$i" -lt 100 ]; do '
                         '/bin/sleep .1; i=$((i+1)); done\n'
                         '[ -e "$FIXTURE/release" ] && : > "$FIXTURE/done"')
                    env = {"PATH": folder, "HOME": folder, "LANG": "C",
                           "XDG_CURRENT_DESKTOP": desktop, "FIXTURE": folder}
                    started = time.monotonic()
                    try:
                        reply = subprocess.run([sys.executable, "-B", str(BRIDGE), action],
                                               env=env, capture_output=True, text=True, timeout=12)
                        elapsed = time.monotonic() - started
                    finally:
                        (root / "release").touch()
                    deadline = time.monotonic() + 3
                    while not (root / "done").exists() and time.monotonic() < deadline:
                        time.sleep(.02)
                    self.assertTrue((root / "done").exists(), "opener was terminated before completion")
                    self.assertEqual(reply.returncode, 0, reply.stdout)
                    self.assertEqual(json.loads(reply.stdout), {"ok": True, "value": {"requested": True}})
                    self.assertLess(elapsed, 5, "reply must not wait for the file manager to exit")

    def test_slow_tools_are_probed_side_by_side(self):
        # Two tools that each take 3 s: sequential probing took 6 s or more.
        tools = {
            "bluetoothctl": "case \"$1\" in show) /usr/bin/sleep 3; echo '\tPowered: yes';; *) exit 99;; esac",
            "nmcli": "case \"$*\" in *radio) echo enabled:enabled;; *device) /usr/bin/sleep 3; echo 'wifi:connected:집 와이파이';; *) exit 99;; esac",
            "wpctl": "echo 'Volume: 0.40 [MUTED]'",
        }
        started = time.monotonic()
        reply, calls = self.bridge(tools, "status")
        elapsed = time.monotonic() - started
        self.assertTrue(reply["ok"], reply)
        self.assertCountEqual(calls, ["bluetoothctl show", "wpctl get-volume @DEFAULT_AUDIO_SINK@",
                                     "nmcli -t -f WIFI-HW,WIFI radio", "nmcli -t -f TYPE,STATE,CONNECTION device",
                                     "nmcli -t -f CONNECTIVITY general status", "wpctl get-volume @DEFAULT_AUDIO_SOURCE@"])
        self.assertEqual(reply["value"]["mic"], {"available": True, "muted": True, "value": 40})
        self.assertEqual(reply["value"]["sound"], {"value": 40, "muted": True})
        self.assertEqual(reply["value"]["bluetooth"], {"enabled": True})
        # The connectivity read failed (exit 99), so that optional field is omitted.
        self.assertEqual(reply["value"]["wifi"], {"enabled": True, "name": "집 와이파이", "state": "connected"})
        self.assertLess(elapsed, 5.5, "slow probes overlap instead of adding up")

    def test_missing_tools_report_null_not_failure(self):
        result, _ = self.run_bridge({}, "status")
        reply = json.loads(result.stdout)
        self.assertTrue(reply["ok"])
        for key in ("sound", "brightness", "wifi", "bluetooth", "dnd"):
            self.assertIsNone(reply["value"][key], key)

    def test_device_writes_probe_only_the_changed_control(self):
        tools = {
            "wpctl": 'if [ "$1" = get-volume ]; then echo "Volume: 0.52 [MUTED]"; fi',
            "brightnessctl": 'if [ "$1" = -m ] || [ "$1" = -l ]; then echo "fixture,backlight,50,50%,100"; fi; exit 0',
            "nmcli": 'case "$*" in *WIFI-HW*) echo enabled:enabled;; *device) echo wifi:connected:Network;; esac',
            "bluetoothctl": 'if [ "$1" = show ]; then echo "Powered: yes"; fi',
            "kreadconfig6": "exit 0",
            "kwriteconfig6": "exit 0",
            "busctl": "exit 99",
        }
        for verb, arg, key, programs in (
                ("sound", "mute", "sound", {"wpctl"}), ("volume", "52", "sound", {"wpctl"}),
                ("brightness", "50", "brightness", {"brightnessctl"}), ("wifi", "on", "wifi", {"nmcli"}),
                ("bluetooth", "on", "bluetooth", {"bluetoothctl"}),
                ("dnd", "off", "dnd", {"kwriteconfig6", "kreadconfig6"})):
            with self.subTest(verb=verb):
                reply, calls = self.bridge(tools, verb, arg)
                self.assertTrue(reply["ok"], reply)
                self.assertEqual(set(reply["value"]), {key})
                self.assertEqual({call.split()[0] for call in calls}, programs)

    def test_wifi_on_verifies_hardware_and_radio_even_when_the_command_exits_zero(self):
        for status, exit_code in (("disabled:enabled", 0), ("enabled:disabled", 0), ("disabled:disabled", 1)):
            with self.subTest(status=status, exit_code=exit_code):
                body = (f'case "$*" in "radio wifi on") exit {exit_code};; *WIFI-HW*) echo {status};; '
                        '*device) echo wifi:unavailable:;; esac')
                reply, calls = self.bridge({"nmcli": body}, "wifi", "on")
                self.assertFalse(reply["ok"])
                self.assertEqual(reply["error"], "wifi-blocked")
                self.assertIn("무선 차단", reply["message"])
                self.assertEqual(reply["value"], {"wifi": {"enabled": False, "name": "", "state": "blocked", "blocked": True}})
                self.assertEqual(calls[0], "nmcli radio wifi on")
                self.assertEqual(calls[1], "nmcli -t -f WIFI-HW,WIFI radio")

    def test_wifi_profiles_decode_nmcli_escapes_and_sort_active_first(self):
        tools = {"nmcli": r"""
[ "$LC_ALL" = C ] || exit 1
[ "$*" = '-t -f NAME,TYPE,ACTIVE,UUID,ACTIVE-PATH connection show' ] || exit 1
printf '%s\n' \
    'Studio:802-11-wireless:no' 'alpha:802-11-wireless:no' \
    '집\:5G\\mesh:802-11-wireless:yes' 'Studio:802-11-wireless:yes' \
    'Studio:802-11-wireless:no' 'Wired:802-3-ethernet:yes' \
    'bad:extra:802-11-wireless:yes' 'broken\q:802-11-wireless:yes'
"""}
        expected = [{"name": "Studio", "active": True}, {"name": "집:5G\\mesh", "active": True},
                    {"name": "alpha", "active": False}]
        for args in (("wifi-list",), ("wifi-list", "")):
            with self.subTest(args=args):
                reply, calls = self.bridge(tools, *args, env={"LC_ALL": "C.UTF-8"})
                self.assertEqual(reply, {"ok": True, "value": {"wifiList": expected}})
                self.assertCountEqual(calls, ["nmcli -t -f NAME,TYPE,ACTIVE,UUID,ACTIVE-PATH connection show",
                                         "nmcli -t -f SSID,SIGNAL device wifi list --rescan no"])
        reply, calls = self.bridge({}, "wifi-list")
        self.assertEqual(reply, {"ok": True, "value": {"wifiList": []}})
        self.assertEqual(calls, [])

    def test_wifi_list_offers_disconnect_only_for_unambiguous_active_profiles(self):
        first = "11111111-1111-1111-1111-111111111111"
        second = "22222222-2222-2222-2222-222222222222"
        third = "33333333-3333-3333-3333-333333333333"
        path = "/org/freedesktop/NetworkManager/ActiveConnection/"
        body = f'''case "$*" in
"-t -f NAME,TYPE,ACTIVE,UUID,ACTIVE-PATH connection show") printf '%s\\n' \
    'Home:802-11-wireless:yes:{first}:{path}7' \
    'Duplicate:802-11-wireless:yes:{second}:{path}8' \
    'Duplicate:802-11-wireless:yes:{third}:{path}9' \
    'Saved:802-11-wireless:no:{third}:--' \
    'Incomplete:802-11-wireless:yes:{third}:--';;
*) exit 1;;
esac'''
        reply, _ = self.bridge({"nmcli": body}, "wifi-list")
        self.assertTrue(reply["ok"], reply)
        rows = {row["name"]: row for row in reply["value"]["wifiList"]}
        self.assertEqual(rows["Home"]["disconnectId"], first + "@7")
        for name in ("Duplicate", "Saved", "Incomplete"):
            self.assertNotIn("disconnectId", rows[name])

    def test_wifi_list_reads_overlap_without_changing_timeout_or_rescan(self):
        import threading
        spec = importlib.util.spec_from_file_location("bridge_wifi_parallel", BRIDGE)
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        barrier = threading.Barrier(2)
        profile = ["nmcli", "-t", "-f", "NAME,TYPE,ACTIVE,UUID,ACTIVE-PATH", "connection", "show"]
        signal = ["nmcli", "-t", "-f", "SSID,SIGNAL", "device", "wifi", "list", "--rescan", "no"]
        def read(args, *, timeout=4):
            # Both readers must start before either can finish. Unlike a
            # wall-clock benchmark, this fails even on a fast serial runner.
            try:
                barrier.wait(timeout=2)
            except threading.BrokenBarrierError:
                return ""
            return "Home:802-11-wireless:no" if args == profile else "Home:80"
        with patch.object(bridge, "output", side_effect=read) as output:
            self.assertEqual(bridge.wifi_list(), [{"name": "Home", "active": False}])
        from unittest.mock import call
        output.assert_has_calls([call(profile), call(signal, timeout=1)], any_order=True)
        self.assertEqual(output.call_count, 2)

    def test_wifi_list_rejects_repeated_disconnect_identity_across_names(self):
        spec = importlib.util.spec_from_file_location("bridge_wifi_identity", BRIDGE)
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        uuid = "11111111-1111-1111-1111-111111111111"
        path = "/org/freedesktop/NetworkManager/ActiveConnection/"
        listing = "\n".join([
            f"A:802-11-wireless:yes:{uuid}:{path}7",
            f"B:802-11-wireless:yes:{uuid}:{path}7",
            f"C:802-11-wireless:yes:{uuid}:{path}8",
            f"D:802-11-wireless:yes:{uuid}:{path}9",
            f"D:802-11-wireless:yes:{uuid}:{path}9",
            "E:802-11-wireless:yes",
        ])
        def read(args, *, timeout=4):
            return listing if "connection" in args else ""
        with patch.object(bridge, "output", side_effect=read):
            rows = bridge.wifi_list()
        self.assertEqual([row["name"] for row in rows], list("ABCDE"))
        self.assertEqual([row.get("disconnectId") for row in rows],
                         [None, None, uuid + "@8", None, None])

    def test_wifi_profiles_prioritize_visible_signal_and_fall_back(self):
        profiles = "'Offline:802-11-wireless:no' 'Weak:802-11-wireless:no' " \
                   "'Fast\\:net\\\\mesh:802-11-wireless:no' 'Active:802-11-wireless:yes' " \
                   "'Another:802-11-wireless:no'"
        for scan in ("printf '%s\\n' 'Weak:30' 'Fast\\:net\\\\mesh:25' 'Fast\\:net\\\\mesh:90' 'Another:30'",
                     "exit 1", "exit 0"):
            with self.subTest(scan=scan):
                body = f'''case "$*" in
"-t -f NAME,TYPE,ACTIVE,UUID,ACTIVE-PATH connection show") printf '%s\\n' {profiles};;
"-t -f SSID,SIGNAL device wifi list --rescan no") {scan};;
*) exit 1;;
esac'''
                reply, _ = self.bridge({"nmcli": body}, "wifi-list")
                names = (["Active", "Fast:net\\mesh", "Another", "Weak", "Offline"] if scan.startswith("printf")
                         else ["Active", "Another", "Fast:net\\mesh", "Offline", "Weak"])
                self.assertEqual(reply["value"]["wifiList"],
                                 [{"name": name, "active": name == "Active"} for name in names])

    def test_wifi_connect_resolves_literal_name_then_verifies_exact_uuid(self):
        tools = {"nmcli": r"""
[ -n "$PROFILE" ] || PROFILE='--ask\:집 네트워크'
UUID=11111111-1111-4111-8111-111111111111
case "$*" in
"-t -e yes -f UUID,TYPE,NAME connection show") printf '%s\n' "$UUID:802-11-wireless:$PROFILE";;
"connection up uuid $UUID")
    [ "$#" = 4 ] && [ "$4" = "$UUID" ] && [ -z "$FAIL" ];;
*radio) echo enabled:enabled;;
*device) printf '%s\n' "wifi:connected:$PROFILE";;
*NAME,TYPE,ACTIVE,UUID,ACTIVE-PATH*) printf '%s\n' "$PROFILE:802-11-wireless:yes:$UUID:/org/freedesktop/NetworkManager/ActiveConnection/7";;
*) exit 99;;
esac
"""}
        args = ("wifi-connect", "--ask:집 네트워크")
        target = "11111111-1111-4111-8111-111111111111"
        reply, calls = self.bridge(tools, *args)
        self.assertEqual(reply, {"ok": True, "value": {
            "wifi": {"enabled": True, "name": args[1], "state": "connected"},
            "wifiList": [{"name": args[1], "active": True, "disconnectId": target + "@7"}]
        }})
        self.assertEqual(calls[:2], ["nmcli -t -e yes -f UUID,TYPE,NAME connection show",
                                     "nmcli connection up uuid " + target])
        radio_calls = ["nmcli -t -f WIFI-HW,WIFI radio",
                       "nmcli -t -f TYPE,STATE,CONNECTION device",
                       "nmcli -t -f CONNECTIVITY general status"]
        self.assertEqual([call for call in calls[2:] if call in radio_calls], radio_calls)
        self.assertCountEqual(calls[2:], radio_calls + [
            "nmcli -t -f NAME,TYPE,ACTIVE,UUID,ACTIVE-PATH connection show",
            "nmcli -t -f SSID,SIGNAL device wifi list --rescan no"])
        for env in ({"PROFILE": "Other"}, {"FAIL": "1"}):
            with self.subTest(env=env):
                reply, calls = self.bridge(tools, *args, env=env)
                self.assertFalse(reply["ok"])
                self.assertEqual(reply["error"], "wifi-connect-failed")
                self.assertIn("Wi-Fi", reply["message"])
                self.assertEqual(len(calls), 1 if "PROFILE" in env else 2)

    def test_connect_refresh_reads_overlap_only_after_write(self):
        import threading
        spec = importlib.util.spec_from_file_location("bridge_wifi_refresh", BRIDGE)
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        from wifi_nearby import PROFILES
        target = "11111111-1111-4111-8111-111111111111"
        barrier = threading.Barrier(2)
        written = threading.Event()
        radio = {"enabled": True, "name": "Other", "state": "connected"}
        profiles = [{"name": "Home", "active": True, "disconnectId": target + "@7"}]

        def write(args, *, timeout):
            if args == PROFILES:
                self.assertEqual(timeout, 3)
                self.assertFalse(written.is_set())
                return target + ":802-11-wireless:Home\n"
            self.assertEqual(args, ["nmcli", "connection", "up", "uuid", target])
            self.assertEqual(timeout, 20)
            written.set()

        def read(value):
            self.assertTrue(written.is_set())
            try:
                barrier.wait(timeout=2)
            except threading.BrokenBarrierError:
                self.fail("current and saved Wi-Fi reads did not overlap")
            return value

        with patch.object(bridge, "output", side_effect=write) as command, \
                patch.object(bridge, "wifi", side_effect=lambda: read(radio)) as current, \
                patch.object(bridge, "wifi_list", side_effect=lambda: read(profiles)) as saved:
            self.assertEqual(bridge.connect_wifi("Home"), {"wifi": radio, "wifiList": profiles})
            self.assertEqual(command.call_count, 2)
            current.assert_called_once_with()
            saved.assert_called_once_with()

    def test_failed_wifi_write_never_starts_refresh(self):
        spec = importlib.util.spec_from_file_location("bridge_wifi_write_failure", BRIDGE)
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        target = "11111111-1111-4111-8111-111111111111"
        with patch.object(bridge, "output", side_effect=[target + ":802-11-wireless:Home\n", subprocess.TimeoutExpired("nmcli", 20)]) as command, \
                patch.object(bridge, "wifi") as current, patch.object(bridge, "wifi_list") as saved:
            with self.assertRaises(bridge.BridgeError) as caught:
                bridge.connect_wifi("Home")
            self.assertEqual(caught.exception.code, "wifi-connect-failed")
            self.assertEqual(command.call_count, 2)
            current.assert_not_called()
            saved.assert_not_called()

    def test_unconfirmed_wifi_connection_remains_failure(self):
        spec = importlib.util.spec_from_file_location("bridge_wifi_unconfirmed", BRIDGE)
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        target = "11111111-1111-4111-8111-111111111111"
        radio = {"enabled": True, "name": "Other", "state": "connected"}
        profiles = [{"name": "Home", "active": False}]
        with patch.object(bridge, "output", side_effect=[target + ":802-11-wireless:Home\n", ""]), \
                patch.object(bridge, "wifi", return_value=radio), patch.object(bridge, "wifi_list", return_value=profiles):
            with self.assertRaises(bridge.BridgeError) as caught:
                bridge.connect_wifi("Home")
            self.assertEqual(caught.exception.code, "wifi-connect-failed")
            self.assertEqual(caught.exception.value, {"wifi": radio, "wifiList": profiles})

    def test_bluetooth_list_reads_paired_and_connected_concurrently(self):
        import threading
        spec = importlib.util.spec_from_file_location("bridge_bt_parallel", BRIDGE)
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        barrier = threading.Barrier(2)

        def response(args, **kwargs):
            self.assertEqual(args[:2], ["bluetoothctl", "devices"])
            try:
                barrier.wait(timeout=2)
            except threading.BrokenBarrierError as error:
                raise subprocess.TimeoutExpired(args, 2) from error
            if args[-1] == "Paired":
                return "Device 00:11:22:aa:bb:cc 헤드폰\nDevice 00:11:22:33:44:55 Audio\n"
            self.assertEqual(args[-1], "Connected")
            return "Device 00:11:22:AA:BB:CC 헤드폰\nDevice 00:11:22:33:44:77 Unpaired\n"

        with patch.object(bridge.shutil, "which", return_value="/bin/bluetoothctl"), \
                patch.object(bridge, "output", side_effect=response) as run:
            self.assertEqual(bridge.bt_devices(), [
                {"address": "00:11:22:AA:BB:CC", "name": "헤드폰", "connected": True},
                {"address": "00:11:22:33:44:55", "name": "Audio", "connected": False}])
        self.assertCountEqual([call.args[0][-1] for call in run.call_args_list], ["Paired", "Connected"])

    def test_bluetooth_list_failure_does_not_publish_partial_rows(self):
        spec = importlib.util.spec_from_file_location("bridge_bt_failure", BRIDGE)
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        for failed in ("Paired", "Connected"):
            with self.subTest(failed=failed):
                def response(args, **kwargs):
                    if args[-1] == failed:
                        raise subprocess.TimeoutExpired(args, 4)
                    return "Device 00:11:22:33:44:55 Audio\n"

                with patch.object(bridge.shutil, "which", return_value="/bin/bluetoothctl"), \
                        patch.object(bridge, "output", side_effect=response) as run:
                    with self.assertRaises(bridge.BridgeError) as error:
                        bridge.bt_devices()
                self.assertEqual(error.exception.code, "bt-list-failed")
                self.assertCountEqual([call.args[0][-1] for call in run.call_args_list], ["Paired", "Connected"])

    def test_bluetooth_mutation_verifies_before_refresh(self):
        spec = importlib.util.spec_from_file_location("bridge_bt_verify", BRIDGE)
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        address = "00:11:22:33:44:55"
        verified = False
        calls = []

        def response(args, **kwargs):
            nonlocal verified
            calls.append(args[1:])
            if args[1] == "connect":
                self.assertEqual(kwargs["timeout"], 20)
                return ""
            if args[1] == "info":
                verified = True
                return "  Connected: yes\n"
            self.assertTrue(verified)
            if args[1] == "show":
                return "  Powered: yes\n"
            self.assertEqual(args[1], "devices")
            return "Device " + address + " Audio\n"

        with patch.object(bridge.shutil, "which", return_value="/bin/bluetoothctl"), \
                patch.object(bridge, "output", side_effect=response):
            self.assertEqual(bridge.change_bt_connection("connect", address), {
                "bluetooth": {"enabled": True},
                "btDevices": [{"address": address, "name": "Audio", "connected": True}]})
        self.assertEqual(calls[:2], [["connect", address], ["info", address]])
        self.assertCountEqual(calls[2:], [["show"], ["devices", "Paired"], ["devices", "Connected"]])

    def test_bluetooth_lists_paired_devices_and_verifies_connect_and_disconnect(self):
        address = "00:11:22:AA:BB:CC"
        tools = {"bluetoothctl": r"""
case "$*" in
"devices Paired") printf '%s\n' \
    'Device 00:11:22:aa:bb:cc 헤드폰' 'Device 00:11:22:33:44:55 Audio' \
    'Device 00:11:22:33:44:66 Keyboard' 'Device 00:11:22:99:88:GG bad address';;
"devices Connected")
    if [ ! -f "$HOME/disconnected" ]; then printf '%s\n' 'Device 00:11:22:AA:BB:CC 헤드폰'; fi
    printf '%s\n' 'Device 00:11:22:33:44:77 Unpaired';;
"connect 00:11:22:AA:BB:CC") exit 0;;
"disconnect 00:11:22:AA:BB:CC")
    if [ -z "$FAIL" ]; then : > "$HOME/disconnected"; fi;;
"info 00:11:22:AA:BB:CC")
    if [ -f "$HOME/disconnected" ]; then echo '  Connected: no'; else echo '  Connected: yes'; fi;;
"show") echo '  Powered: yes';;
*) exit 99;;
esac
"""}
        headphones = {"address": address, "name": "헤드폰", "connected": True}
        others = [{"address": "00:11:22:33:44:55", "name": "Audio", "connected": False},
                  {"address": "00:11:22:33:44:66", "name": "Keyboard", "connected": False}]
        for args in (("bt-list",), ("bt-list", "")):
            reply, calls = self.bridge(tools, *args)
            self.assertEqual(reply, {"ok": True, "value": {"btDevices": [headphones, *others]}})
            self.assertCountEqual(calls, ["bluetoothctl devices Paired", "bluetoothctl devices Connected"])
        for verb, connected in (("connect", True), ("disconnect", False)):
            with self.subTest(verb=verb):
                reply, calls = self.bridge(tools, f"bt-{verb}", address)
                devices = [headphones, *others] if connected else [*others, {**headphones, "connected": False}]
                self.assertEqual(reply, {"ok": True, "value": {"bluetooth": {"enabled": True}, "btDevices": devices}})
                self.assertEqual(calls[:2], [f"bluetoothctl {verb} {address}", f"bluetoothctl info {address}"])
        reply, _ = self.bridge(tools, "bt-disconnect", address, env={"FAIL": "1"})
        self.assertFalse(reply["ok"])
        self.assertEqual(reply["error"], "bt-disconnect-failed")
        self.assertIn("블루투스 연결을 끊지 못했습니다", reply["message"])
        reply, _ = self.bridge({}, "bt-list")
        self.assertEqual(reply, {"ok": True, "value": {"btDevices": []}})

    def test_audio_sink_listing_switch_and_microphone_controls(self):
        body = """case "$1" in
status)
    default=44
    if [ -f "$HOME/sink" ]; then read -r default < "$HOME/sink"; fi
    printf '%s\n' 'PipeWire' 'Audio' ' ├─ Sinks:'
    for id in 44 72; do
        if [ "$id" = "$default" ]; then printf ' │  * '; else printf ' │    '; fi
        case "$id" in
            44) echo '44. Internal speakers [vol: 0.42]';;
            72) echo '72. USB DAC [vol: 0.85 MUTED]';;
        esac
    done
    printf '%s\n' ' ├─ Sources:' ' │  * 73. Internal mic [vol: 1.00]' 'Video'
    ;;
set-default) echo "$2" > "$HOME/sink";;
get-volume) [ "$2" = '@DEFAULT_AUDIO_SOURCE@' ] && echo 'Volume: 0.63 [MUTED]';;
esac"""
        tools = {"wpctl": body}
        reply, calls = self.bridge(tools, "sinks")
        outputs = [{"id": 44, "name": "Internal speakers"}, {"id": 72, "name": "USB DAC"}]
        self.assertEqual(reply["value"], {"sinks": outputs, "defaultSink": 44})
        self.assertEqual(calls, ["wpctl status"])
        self.assertEqual(self.bridge(tools, "sinks", ""), (reply, calls))
        reply, calls = self.bridge(tools, "set-sink", "72")
        self.assertEqual(reply["value"], {"sinks": outputs, "defaultSink": 72})
        self.assertEqual(calls, ["wpctl status", "wpctl set-default 72", "wpctl status"])
        reply, calls = self.bridge(tools, "set-sink", "73")
        self.assertEqual(reply["error"], "sink-unavailable")
        self.assertEqual(calls, ["wpctl status"])
        for bad in ("--help", "1;id", "-1", "00"):
            reply, calls = self.bridge(tools, "set-sink", bad)
            self.assertFalse(reply["ok"])
            self.assertEqual(calls, [])
        for action, arg in (("mute", "1"), ("unmute", "0"), ("toggle", "toggle")):
            reply, calls = self.bridge(tools, "mic", action)
            self.assertEqual(reply["value"], {"mic": {"available": True, "muted": True, "value": 63}})
            self.assertEqual(calls, [f"wpctl set-mute @DEFAULT_AUDIO_SOURCE@ {arg}",
                                     "wpctl get-volume @DEFAULT_AUDIO_SOURCE@"])
        reply, _ = self.bridge({}, "mic")
        self.assertEqual(reply["value"], {"mic": {"available": False, "muted": False}})

    def test_microphone_level_is_absolute_and_preserves_mute(self):
        body = """case "$1" in
set-volume)
    [ "$2" = '-l' ] && [ "$3" = '1' ] && [ "$4" = '@DEFAULT_AUDIO_SOURCE@' ] || exit 99
    printf '%s' "$5" > "$HOME/mic-level";;
get-volume)
    [ "$2" = '@DEFAULT_AUDIO_SOURCE@' ] || exit 99
    level=0.30
    if [ -f "$HOME/mic-level" ]; then read -r level < "$HOME/mic-level" || true; fi
    echo "Volume: $level [MUTED]";;
esac"""
        for arg, expected in (("0", "0.00"), ("65", "0.65"), ("100", "1.00")):
            with self.subTest(arg=arg):
                reply, calls = self.bridge({"wpctl": body}, "mic-volume", arg)
                self.assertEqual(reply, {"ok": True, "value": {"mic": {
                    "available": True, "muted": True, "value": int(arg)}}})
                self.assertEqual(calls, [f"wpctl set-volume -l 1 @DEFAULT_AUDIO_SOURCE@ {expected}",
                                         "wpctl get-volume @DEFAULT_AUDIO_SOURCE@"])
        for bad in ("-1", "101", "NaN", "1.5", "--help"):
            reply, calls = self.bridge({"wpctl": body}, "mic-volume", bad)
            self.assertFalse(reply["ok"])
            self.assertEqual(calls, [])

    def test_microphone_level_failure_reports_actual_state(self):
        body = """case "$1" in
set-volume) exit 0;;
get-volume) echo 'Volume: 0.30';;
esac"""
        reply, calls = self.bridge({"wpctl": body}, "mic-volume", "80")
        self.assertFalse(reply["ok"])
        self.assertEqual(reply["error"], "mic-volume-unconfirmed")
        self.assertEqual(reply["value"], {"mic": {"available": True, "muted": False, "value": 30}})
        self.assertEqual(len(calls), 2)
        reply, _ = self.bridge({"wpctl": "exit 1"}, "mic-volume", "80")
        self.assertFalse(reply["ok"])
        self.assertEqual(reply["value"], {"mic": {"available": False, "muted": False}})
        reply, _ = self.bridge({}, "status")
        self.assertEqual(reply["value"]["mic"], {"available": False, "muted": False})

    def test_notifier_refusal_keeps_its_user_facing_reason_in_cli_reply(self):
        response = json.dumps({"type": "s", "data": [json.dumps({"status": "unmanaged", "removed": 0, "unmanaged": 1, "panels": 0})]})
        tools = {
            "busctl": "case \"$3\" in status) echo 'Comm=plasmashell';; *) printf '%s\\n' '" + response + "';; esac",
            "systemctl": "case \"$*\" in *is-active*) echo active;; *) exit 99;; esac",
        }
        result, _ = self.run_bridge(tools, "notifier", "shell")
        reply = json.loads(result.stdout)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(reply["error"], "plasma-user-widget")
        self.assertFalse(reply["ok"])
        self.assertIn("위젯과 설정을 지키기", reply["message"])

    def test_unexpected_errors_still_reply_with_json(self):
        # Any exception type outside the expected list used to end in a bare
        # traceback; force one (TypeError) through the real entry point.
        code = ("import runpy, sys; sys.argv = ['bridge.py', 'status'];"
                "import concurrent.futures as f;"
                "f.ThreadPoolExecutor = None;"
                f"runpy.run_path({str(BRIDGE)!r}, run_name='__main__')")
        with tempfile.TemporaryDirectory() as folder:
            result = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True,
                                    env={"PATH": folder, "HOME": folder}, timeout=30)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout), {"ok": False, "error": "internal"})

    def bridge(self, tools, *args, env=None):
        """Run with logging fakes; returns (reply, [argv of every fake call])."""
        with tempfile.TemporaryDirectory() as folder:
            bin_dir = Path(folder) / "bin"
            bin_dir.mkdir()
            log = Path(folder) / "calls"
            for name, body in tools.items():
                fake(bin_dir, name, f'printf "%s\\n" "{name} $*" >> "{log}"\n' + body)
            environment = {"PATH": str(bin_dir), "HOME": folder, "XDG_CONFIG_HOME": folder, "LANG": "C",
                           **(env or {})}
            result = subprocess.run([sys.executable, "-B", str(BRIDGE), *args], env=environment,
                                    capture_output=True, text=True, timeout=30)
            calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
            return json.loads(result.stdout), calls

    def test_failed_dnd_read_is_unknown_not_off(self):
        writer = {"kwriteconfig6": "exit 0"}
        for body, expected in (("exit 1", None), ("exit 0", {"enabled": False}),
                               ("echo 2999,1,1,0,0,0", {"enabled": True}), ("echo 2001,1,1,0,0,0", {"enabled": False})):
            with self.subTest(body=body):
                reply, _ = self.bridge({"kreadconfig6": body, **writer}, "glance")
                self.assertEqual(reply["value"]["dnd"], expected)

    def test_wifi_needs_hardware_and_reads_every_connected_state(self):
        def nmcli(radio, devices):
            return f'case "$*" in *radio*) echo {radio};; *) printf "%s\\n" {devices};; esac'
        cases = (
            (nmcli("enabled:enabled", "'lo:connected (externally):lo'"), None),
            (nmcli("missing:enabled", "'wifi:disconnected:'"), None),
            (nmcli("enabled:enabled", "'wifi:connected (externally):Home\\:5G'"),
             {"enabled": True, "name": "Home:5G", "state": "connected"}),
            (nmcli("enabled:disabled", "'wifi:unavailable:'"), {"enabled": False, "name": "", "state": "disconnected"}),
            (nmcli("disabled:enabled", "'wifi:unavailable:'"), {"enabled": False, "name": "", "state": "blocked"}),
        )
        for body, expected in cases:
            with self.subTest(body=body):
                reply, _ = self.bridge({"nmcli": body}, "glance")
                self.assertEqual(reply["value"]["wifi"], expected)

    def test_wifi_reports_connection_state_and_connectivity(self):
        def nmcli(radio, devices, connectivity="full"):
            return (f'case "$*" in *radio*) echo {radio};; "-t -f CONNECTIVITY general status") echo {connectivity};; '
                    f'*device) printf "%s\\n" {devices};; *) exit 99;; esac')
        cases = (
            (nmcli("enabled:enabled", "'wifi:connected:Home'"),
             {"enabled": True, "name": "Home", "state": "connected", "connectivity": "full"}),
            (nmcli("enabled:enabled", "'wifi:connected:Cafe'", "portal"),
             {"enabled": True, "name": "Cafe", "state": "connected", "connectivity": "portal"}),
            (nmcli("enabled:enabled", "'wifi:connected:Cafe'", "limited"),
             {"enabled": True, "name": "Cafe", "state": "connected", "connectivity": "limited"}),
            (nmcli("enabled:enabled", "'wifi:connected:Cafe'", "none"),
             {"enabled": True, "name": "Cafe", "state": "connected", "connectivity": "none"}),
            (nmcli("enabled:enabled", "'wifi:connected:Cafe'", "bogus"),
             {"enabled": True, "name": "Cafe", "state": "connected"}),
            (nmcli("enabled:enabled", "'wifi:connecting (need authentication):Cafe'"),
             {"enabled": True, "name": "", "state": "connecting"}),
            (nmcli("enabled:enabled", "'wifi:disconnected:' 'wifi:connecting (prepare):Lab'"),
             {"enabled": True, "name": "", "state": "connecting"}),
            (nmcli("enabled:enabled", "'wifi:connecting (prepare):Lab' 'wifi:connected:Home'"),
             {"enabled": True, "name": "Home", "state": "connected", "connectivity": "full"}),
            (nmcli("enabled:enabled", "'wifi:disconnected:'"), {"enabled": True, "name": "", "state": "disconnected"}),
            (nmcli("disabled:disabled", "'wifi:unavailable:'"), {"enabled": False, "name": "", "state": "blocked"}),
        )
        for body, expected in cases:
            with self.subTest(body=body):
                reply, calls = self.bridge({"nmcli": body}, "glance")
                self.assertEqual(reply["value"]["wifi"], expected)
                # Connectivity is only read for a joined network.
                self.assertEqual("nmcli -t -f CONNECTIVITY general status" in calls, expected["state"] == "connected")

    def test_capture_check_reports_only_the_capture_tools(self):
        for env, tools, expected in (
                ({}, {"spectacle": "exit 0"}, True),
                ({}, {"grim": "exit 0", "slurp": "exit 0"}, False),
                ({"MARSHMALLOW_STANDALONE": "1"}, {"grim": "exit 0", "slurp": "exit 0"}, True),
                ({"MARSHMALLOW_STANDALONE": "1"}, {"grim": "exit 0"}, False),
                ({"MARSHMALLOW_STANDALONE": "1", "MARSHMALLOW_COMPOSITOR": "kwin"}, {"spectacle": "exit 0"}, True),
                ({"MARSHMALLOW_STANDALONE": "1", "MARSHMALLOW_COMPOSITOR": "kwin"}, {"grim": "exit 0", "slurp": "exit 0"}, False)):
            with self.subTest(env=env, tools=sorted(tools)):
                reply, calls = self.bridge(tools, "capture-check", env=env)
                self.assertEqual(reply, {"ok": True, "value": {"capture": expected}})
                self.assertEqual(calls, [], "presence is checked without running the tools")

    def test_dead_capture_command_is_gone(self):
        reply, calls = self.bridge({"spectacle": "exit 0"}, "capture")
        self.assertEqual(reply, {"ok": False, "error": "ValueError"})
        self.assertEqual(calls, [])

    def test_capabilities_reuses_one_session_and_pins_permission_queries(self):
        spec = importlib.util.spec_from_file_location("bridge_capabilities", BRIDGE)
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        path = "/org/freedesktop/login1/session/_32"
        for backend in ("hyprland", "kwin"):
            with self.subTest(backend=backend):
                calls = []
                def scalar(command, signature):
                    method = command[4]
                    calls.append(method)
                    if method == "GetNameOwner":
                        return ":1.42"
                    self.assertEqual(command[1], ":1.42")
                    return {"GetSessionByPID": path, "Active": True, "Remote": False,
                            "CanSuspend": "yes", "CanReboot": "challenge", "CanPowerOff": "yes"}[method]

                def dbus(service, object_path, interface, method, *args):
                    return {"GetNameOwner": ":1.77", "GetConnectionUnixProcessID": 123,
                            "GetActive": False}[method]

                env = {"MARSHMALLOW_STANDALONE": "1", "MARSHMALLOW_COMPOSITOR": backend,
                       "WAYLAND_DISPLAY": "fixture"}
                with patch.dict(os.environ, env, clear=True), \
                        patch.object(bridge, "system_bus_scalar", side_effect=scalar), \
                        patch.object(bridge, "dbus", side_effect=dbus), \
                        patch.object(bridge, "managed_session_request", return_value=True), \
                        patch.object(bridge, "pairing_available", return_value=None), \
                        patch.object(bridge, "capture_available", return_value=True), \
                        patch.object(bridge.shutil, "which", return_value="/fixture/swaylock"):
                    result = bridge.capabilities()
                self.assertEqual(result["session"], ["lock", "logout", "suspend", "poweroff"])
                self.assertEqual(result["nativeSuspend"], backend != "kwin")
                self.assertEqual(result["pending"], ["pairing"] if backend == "kwin" else [])
                self.assertEqual(calls.count("GetNameOwner"), 1)
                self.assertEqual(calls.count("GetSessionByPID"), 2 if backend == "kwin" else 1)
                self.assertEqual(calls.count("Active"), 1)
                self.assertEqual(calls.count("Remote"), 1)
                self.assertCountEqual([method for method in calls if method.startswith("Can")],
                                      ["CanSuspend", "CanReboot", "CanPowerOff"])

    def test_capabilities_fails_closed_and_never_checks_unmanaged_suspend(self):
        spec = importlib.util.spec_from_file_location("bridge_capabilities_denied", BRIDGE)
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        env = {"MARSHMALLOW_STANDALONE": "1", "MARSHMALLOW_COMPOSITOR": "kwin",
               "WAYLAND_DISPLAY": "fixture"}
        for context, managed in ((None, True), ((":1.42", "/org/freedesktop/login1/session/_32"), False)):
            with self.subTest(context=context, managed=managed), \
                    patch.dict(os.environ, env, clear=True), \
                    patch.object(bridge, "local_session", return_value=context) as session, \
                    patch.object(bridge, "screensaver_binding", return_value=None) as locker, \
                    patch.object(bridge, "managed_session_request", return_value=managed), \
                    patch.object(bridge, "pairing_available", return_value=False), \
                    patch.object(bridge, "capture_available", return_value=False), \
                    patch.object(bridge, "system_bus_scalar", side_effect=subprocess.TimeoutExpired("busctl", 4)) as bus:
                result = bridge.capabilities()
                self.assertEqual(result["session"], ["logout"] if managed else [])
                self.assertFalse(result["nativeSuspend"])
                session.assert_called_once_with()
                locker.assert_called_once_with(context)
                self.assertCountEqual([call.args[0][4] for call in bus.call_args_list],
                                      [] if context is None else ["CanReboot", "CanPowerOff"])

    def test_capabilities_probes_independent_power_permissions_concurrently(self):
        import threading
        spec = importlib.util.spec_from_file_location("bridge_capabilities_parallel", BRIDGE)
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        context = (":1.42", "/org/freedesktop/login1/session/_32")
        barrier = threading.Barrier(3)
        def scalar(command, signature):
            self.assertEqual(command[1], context[0])
            try:
                barrier.wait(timeout=2)
            except threading.BrokenBarrierError:
                return "no"
            return "yes"
        env = {"MARSHMALLOW_STANDALONE": "1", "MARSHMALLOW_COMPOSITOR": "hyprland"}
        with patch.dict(os.environ, env, clear=True), \
                patch.object(bridge, "local_session", return_value=context), \
                patch.object(bridge, "managed_session_request", return_value=True), \
                patch.object(bridge, "capture_available", return_value=False), \
                patch.object(bridge, "system_bus_scalar", side_effect=scalar):
            result = bridge.capabilities()
        self.assertEqual(result["session"], ["logout", "reboot", "poweroff"])
        self.assertTrue(result["nativeSuspend"])

    def test_plasma_capabilities_overlap_without_moving_capture_off_caller(self):
        import threading
        spec = importlib.util.spec_from_file_location("bridge_plasma_capabilities", BRIDGE)
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        caller = threading.get_ident()
        barrier = threading.Barrier(2)
        def shortcuts():
            self.assertEqual(threading.get_ident(), caller)
            barrier.wait(timeout=2)
            return ["Overview", "Show Desktop", "Grid View"]
        def pairing():
            self.assertNotEqual(threading.get_ident(), caller)
            barrier.wait(timeout=2)
            return True
        def capture():
            self.assertEqual(threading.get_ident(), caller)
            return True
        with patch.dict(os.environ, {}, clear=True), \
                patch.object(bridge, "shortcut_names", side_effect=shortcuts), \
                patch.object(bridge, "pairing_available", side_effect=pairing), \
                patch.object(bridge, "settings_modules", return_value=["kcm_keys"]), \
                patch.object(bridge, "capture_available", side_effect=capture), \
                patch.object(bridge.shutil, "which", return_value=None), \
                patch.object(bridge.os.path, "isfile", return_value=False):
            result = bridge.capabilities()
        self.assertEqual(result["shortcuts"], ["Overview", "Grid View"])
        self.assertEqual(result["homeAction"], "Show Desktop")
        self.assertEqual(result["modules"], ["kcm_keys"])
        self.assertTrue(result["pairing"])
        self.assertTrue(result["capture"])
        self.assertEqual(result["pending"], [])

    def test_plasma_capability_pending_and_shared_logout_check(self):
        spec = importlib.util.spec_from_file_location("bridge_plasma_pending", BRIDGE)
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        env = {"XDG_DATA_DIRS": "relative:/fixture/one:/fixture/two"}
        for error, expected in ((subprocess.TimeoutExpired("busctl", 4), ["shortcuts", "pairing"]),
                                (OSError("missing"), ["shortcuts", "pairing"]),
                                (ValueError("bad reply"), ["pairing"])):
            with self.subTest(error=error), patch.dict(os.environ, env, clear=True), \
                    patch.object(bridge, "shortcut_names", side_effect=error), \
                    patch.object(bridge, "pairing_available", return_value=None), \
                    patch.object(bridge, "settings_modules", return_value=[]), \
                    patch.object(bridge, "capture_available", return_value=False), \
                    patch.object(bridge.shutil, "which", return_value=None), \
                    patch.object(bridge.os.path, "isfile", side_effect=lambda path: path.startswith("/fixture/two/")) as probe:
                result = bridge.capabilities()
            self.assertEqual(result["pending"], expected)
            self.assertEqual(result["shortcuts"], [])
            self.assertFalse(result["pairing"])
            self.assertEqual(result["session"], ["logout", "reboot", "shutdown"])
            self.assertEqual(probe.call_count, 2)

    def test_capabilities_overlaps_independent_startup_reads(self):
        import threading
        spec = importlib.util.spec_from_file_location("bridge_capabilities_startup", BRIDGE)
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        context = (":1.42", "/org/freedesktop/login1/session/_32")
        barrier = threading.Barrier(4)
        permissions_ready = threading.Event()
        caller = threading.get_ident()

        def together(value, fallback):
            try:
                barrier.wait(timeout=2)
            except threading.BrokenBarrierError:
                return fallback
            return value

        def capture():
            # The portal's synchronous Gio connection stays on the caller.
            self.assertEqual(threading.get_ident(), caller)
            return together(True, False) and permissions_ready.wait(timeout=2)

        def permissions(observed, *, include_suspend):
            if observed == context and include_suspend:
                permissions_ready.set()
                return ["suspend", "poweroff"]
            return []

        env = {"MARSHMALLOW_STANDALONE": "1", "MARSHMALLOW_COMPOSITOR": "kwin"}
        with patch.dict(os.environ, env, clear=True), \
                patch.object(bridge, "managed_session_request", side_effect=lambda command: together(command == "probe", False)) as managed, \
                patch.object(bridge, "local_session", side_effect=lambda: together(context, None)) as session, \
                patch.object(bridge, "pairing_available", side_effect=lambda: together(None, False)) as pairing, \
                patch.object(bridge, "standalone_locker", side_effect=lambda *, session_probe: ("kwin", ":1.77") if session_probe() == context else None), \
                patch.object(bridge, "capability_power_actions", side_effect=permissions), \
                patch.object(bridge, "capture_available", side_effect=capture):
            result = bridge.capabilities()
        self.assertEqual(result["session"], ["lock", "logout", "suspend", "poweroff"])
        self.assertTrue(result["capture"])
        self.assertEqual(result["pending"], ["pairing"])
        self.assertFalse(result["nativeSuspend"])
        managed.assert_called_once_with("probe")
        session.assert_called_once_with()
        pairing.assert_called_once_with()

    def test_kwin_locker_and_power_permission_reads_overlap(self):
        import threading
        spec = importlib.util.spec_from_file_location("bridge_parallel_locker", BRIDGE)
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        context = (":1.42", "/org/freedesktop/login1/session/_32")
        barrier = threading.Barrier(2)

        def locker(*, session_probe):
            self.assertEqual(session_probe(), context)
            barrier.wait(timeout=2)
            return ("kwin", ":1.77")

        def permissions(observed, *, include_suspend):
            self.assertEqual(observed, context)
            self.assertTrue(include_suspend)
            barrier.wait(timeout=2)
            return ["suspend", "poweroff"]

        env = {"MARSHMALLOW_STANDALONE": "1", "MARSHMALLOW_COMPOSITOR": "kwin"}
        with (
            patch.dict(os.environ, env, clear=True),
            patch.object(bridge, "local_session", return_value=context) as session,
            patch.object(bridge, "managed_session_request", return_value=True),
            patch.object(bridge, "standalone_locker", side_effect=locker),
            patch.object(bridge, "capability_power_actions", side_effect=permissions),
            patch.object(bridge, "pairing_available", return_value=False),
            patch.object(bridge, "capture_available", return_value=False),
        ):
            result = bridge.capabilities()
        self.assertEqual(result["session"], ["lock", "logout", "suspend", "poweroff"])
        session.assert_called_once_with()

    def test_power_actions_overlaps_permission_reads_on_one_session(self):
        import threading
        spec = importlib.util.spec_from_file_location("bridge_power_reads", BRIDGE)
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        context = (":1.42", "/org/freedesktop/login1/session/_32")
        barrier = threading.Barrier(2)

        def permission(observed, method):
            self.assertEqual(observed, context)
            barrier.wait(timeout=2)
            return method == "PowerOff"

        with patch.object(bridge, "local_session", return_value=context) as session, \
                patch.object(bridge, "can_power", side_effect=permission) as can:
            self.assertEqual(bridge.power_actions(), ["poweroff"])
            session.assert_called_once_with()
            self.assertCountEqual([call.args for call in can.call_args_list],
                                  [(context, "Reboot"), (context, "PowerOff")])
        with patch.object(bridge, "local_session", return_value=None), \
                patch.object(bridge, "can_power") as can:
            self.assertEqual(bridge.power_actions(), [])
            can.assert_not_called()

    def test_standalone_power_checks_session_and_noninteractive_authorization(self):
        def bus(remote, allowed):
            return f"""case "$*" in
                *GetNameOwner*) echo '{{"type":"s","data":[":1.42"]}}';;
                *GetSessionByPID*) echo '{{"type":"o","data":["/org/freedesktop/login1/session/_32"]}}';;
                *Active) echo '{{"type":"b","data":true}}';;
                *Remote) echo '{{"type":"b","data":{remote}}}';;
                *Can*) echo '{{"type":"s","data":["{allowed}"]}}';;
                *'b false') exit 0;; *) exit 1;; esac"""
        env = {"MARSHMALLOW_STANDALONE":"1"}
        for action, method in (("reboot","Reboot"), ("poweroff","PowerOff")):
            for remote, allowed, ok in (("false","yes",True), ("true","yes",False), ("false","challenge",False)):
                reply, calls = self.bridge({"busctl":bus(remote, allowed)}, "session", action, env=env)
                self.assertEqual(reply["ok"], ok, reply)
                self.assertEqual(any(call.endswith(method + " b false") for call in calls), ok)
                if ok:
                    self.assertIn(":1.42", calls[-1])
                    self.assertTrue(calls[-2].endswith("Can" + method))

    def test_kwin_suspend_waits_for_confirmed_lock(self):
        spec = importlib.util.spec_from_file_location("bridge", BRIDGE)
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        with tempfile.TemporaryDirectory() as folder:
            env = {"MARSHMALLOW_STANDALONE":"1", "MARSHMALLOW_COMPOSITOR":"kwin",
                   "MARSHMALLOW_SESSION_CONTROL":folder + "/control", "WAYLAND_DISPLAY":"test"}
            for active in (True, False):
                context = (":1.42", "/org/freedesktop/login1/session/_32")
                replies = [False, False, None, active] + ([True] if active else [])
                with patch.dict(os.environ, env, clear=True), patch.object(bridge, "managed_session_request", return_value=True), \
                     patch.object(bridge, "local_session", return_value=context), \
                     patch.object(bridge, "screensaver_binding", return_value=":1.9"), \
                     patch.object(bridge, "suspend_context", return_value=context), \
                     patch.object(bridge, "dbus", side_effect=replies) as screen, patch.object(bridge, "output") as power, \
                     patch.object(bridge.time, "monotonic", side_effect=[0,1,5]), patch.object(bridge.time, "sleep"):
                    if active:
                        bridge.main(["session","suspend"])
                        self.assertEqual(power.call_args.args[0][-3:], ["Suspend","b","false"])
                    else:
                        with self.assertRaises(bridge.BridgeError):
                            bridge.main(["session","suspend"])
                        power.assert_not_called()
                    methods = [call.args[3] for call in screen.call_args_list]
                    self.assertEqual(methods, ["GetActive", "GetActive", "Lock", "GetActive"] + (["GetActive"] if active else []))
                    self.assertTrue(all(call.args[0] == ":1.9" for call in screen.call_args_list))

    def test_standalone_lock_accepts_only_hex_theme_colors(self):
        env = {"MARSHMALLOW_STANDALONE":"1","MARSHMALLOW_COMPOSITOR":"niri","WAYLAND_DISPLAY":"wayland-test"}
        reply, calls = self.bridge({"swaylock":"exit 0"}, "session", "lock", "#102030", "abcDEF", env=env)
        self.assertTrue(reply["ok"])
        self.assertEqual(calls, ["swaylock --daemonize --color 102030 --ring-color abcDEF"])
        reply, calls = self.bridge({"swaylock":"exit 0"}, "session", "lock", "--image", "#abcdef", env=env)
        self.assertFalse(reply["ok"])
        self.assertEqual(calls, [])

    def test_lock_uses_the_session_id_then_the_screensaver(self):
        failing_bare = 'case "$*" in "lock-session") exit 1;; esac; exit 0'
        reply, calls = self.bridge({"loginctl": failing_bare, "busctl": "exit 0"}, "session", "lock",
                                   env={"XDG_SESSION_ID": "3"})
        self.assertTrue(reply["ok"])
        self.assertEqual(calls, ["loginctl lock-session 3"])
        reply, calls = self.bridge({"loginctl": failing_bare, "busctl": "exit 0"}, "session", "lock")
        self.assertTrue(reply["ok"])
        self.assertEqual(calls, ["busctl --user call org.freedesktop.ScreenSaver /ScreenSaver "
                                 "org.freedesktop.ScreenSaver Lock"])
        reply, calls = self.bridge({"loginctl": failing_bare, "busctl": "exit 1"}, "session", "lock")
        self.assertFalse(reply["ok"])
        self.assertEqual(calls[-1], "loginctl lock-session")

    def test_brightness_drives_the_backlight_kde_would_pick(self):
        listing = "printf '%s\\n' 'mm_test_video0,backlight,5,50%,10' 'mm_test_backlight,backlight,300,30%,1000'"
        body = f'case "$*" in *-l*) {listing};; *-m*) echo "${{2}},backlight,300,30%,1000";; esac'
        reply, calls = self.bridge({"brightnessctl": body}, "brightness", "40")
        self.assertTrue(reply["ok"])
        # /sys/class/backlight is not faked: without type files the listing order decides.
        sets = [call for call in calls if " set " in call]
        self.assertEqual(sets, ["brightnessctl -q -d mm_test_video0 set 40%"])
        import importlib.util
        spec = importlib.util.spec_from_file_location("bridge_backlight", BRIDGE)
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        with tempfile.TemporaryDirectory() as folder:
            for name, kind in (("acpi_video0", "raw"), ("intel_backlight", "firmware")):
                (Path(folder) / name).mkdir()
                (Path(folder) / name / "type").write_text(kind + "\n")
            from unittest import mock
            with mock.patch.object(bridge, "SYS_BACKLIGHT", Path(folder)), mock.patch.object(
                    bridge, "quiet", return_value="acpi_video0,backlight,5,50%,10\nintel_backlight,backlight,300,30%,1000\n"):
                self.assertEqual(bridge.backlight_device(), "intel_backlight")

    def test_bluetooth_that_stays_off_is_reported(self):
        blocked = ('case "$1" in power) echo "Failed to set power on: org.bluez.Error.Blocked"; exit 0;; '
                   'show) printf "\\tPowered: no\\n";; esac')
        reply, _ = self.bridge({"bluetoothctl": blocked}, "bluetooth", "on")
        self.assertEqual(reply["error"], "bluetooth-blocked")
        self.assertIn("블루투스", reply["message"])
        working = 'case "$1" in show) printf "\\tPowered: yes\\n";; esac'
        reply, _ = self.bridge({"bluetoothctl": working}, "bluetooth", "on")
        self.assertTrue(reply["ok"])
        self.assertEqual(reply["value"]["bluetooth"], {"enabled": True})

    def test_relative_xdg_config_is_ignored_like_qt_does(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / ".config").mkdir()
            (Path(folder) / ".config/marshmallow-touch.json").write_text('{"shellNotifications": true}')
            code = ("import importlib.util, sys;"
                    f"spec = importlib.util.spec_from_file_location('b', {str(BRIDGE)!r});"
                    "b = importlib.util.module_from_spec(spec); spec.loader.exec_module(b);"
                    "print(b.shell_notifications())")
            result = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True,
                                    cwd=folder, env={"HOME": folder, "XDG_CONFIG_HOME": "relative"}, timeout=30)
            self.assertEqual(result.stdout.strip(), "True", result.stderr)

    def test_activate_validates_with_one_kwin_call(self):
        window = "0_{11111111-1111-1111-1111-111111111111}"
        present = ('case "$*" in *getWindowInfo*) echo \'{"type":"a{sv}","data":[{"caption":{"type":"s","data":"x"}}]}\';; '
                   '*) echo \'{"type":"","data":[]}\';; esac')
        reply, calls = self.bridge({"busctl": present}, "activate", window)
        self.assertTrue(reply["ok"])
        self.assertEqual(len(calls), 2)
        self.assertIn("getWindowInfo", calls[0])
        self.assertIn("Run", calls[1])
        gone = 'echo \'{"type":"a{sv}","data":[{}]}\''
        reply, calls = self.bridge({"busctl": gone}, "close", window)
        self.assertEqual(reply["error"], "window-closed")
        self.assertEqual(len(calls), 1)


class StorageFairnessTests(unittest.TestCase):
    def ordered(self, fd):
        from contextlib import contextmanager

        @contextmanager
        def ordered_entries():
            with self.scan(fd) as stream:
                yield iter(sorted(stream, key=lambda entry: entry.name))
        return ordered_entries()

    def setUp(self):
        spec = importlib.util.spec_from_file_location("bridge_storage_fairness", BRIDGE)
        self.bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.bridge)
        self.scan = os.scandir
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)

    def make(self, name, size=4096):
        p = self.home / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b'x' * size)
        return p

    def test_storage_breakdown_shares_budget_across_home_groups(self):
        for index in range(20):
            self.make(f'00-cache/{index:02}.png')
        work = self.make('10-work/hero.blend', 32768)
        archive = self.make('20-archive/texture.png', 8192)
        with patch.object(self.bridge.os, 'scandir', self.ordered):
            value = self.bridge.home_storage_breakdown(self.home, max_entries=10)
        rows = {row['name']: row['bytes'] for row in value['rows']}
        self.assertEqual(value['scanned'], 10)
        self.assertTrue(value['partial'])
        self.assertEqual(rows.get('10-work'), work.stat().st_blocks * 512)
        self.assertEqual(rows.get('20-archive'), archive.stat().st_blocks * 512)

    def test_storage_breakdown_reserves_budget_for_later_batches(self):
        for index in range(64):
            self.make(f'00-cache/{index:02}.png')
        for index in range(1, 33):
            self.make(f'{index:02}-small/data')
        final = self.make('33-work/hero.blend', 65536)
        with patch.object(self.bridge.os, 'scandir', self.ordered):
            value = self.bridge.home_storage_breakdown(self.home, max_entries=68)
        self.assertTrue(value['partial'])
        self.assertLessEqual(value['scanned'], 68)
        self.assertIn(('33-work', final.stat().st_blocks * 512),
                      [(row['name'], row['bytes']) for row in value['rows']])

    def test_storage_breakdown_exact_limit_and_cleanup(self):
        for index in range(32):
            self.make(f'{index:02}-work/data')
        before = len(os.listdir('/proc/self/fd'))
        for _ in range(3):
            value = self.bridge.home_storage_breakdown(self.home, max_entries=64)
            self.assertFalse(value['partial'])
            self.assertEqual(value['scanned'], 64)
            self.assertEqual(len(os.listdir('/proc/self/fd')), before)
            value = self.bridge.home_storage_breakdown(self.home, max_entries=35)
            self.assertTrue(value['partial'])
            self.assertEqual(value['scanned'], 35)
            self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_storage_breakdown_adapts_to_process_fd_limit(self):
        import resource

        for index in range(32):
            self.make(f'{index:02}-work/data')
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        if soft != resource.RLIM_INFINITY and soft < 48:
            self.skipTest('requires at least 48 available descriptor slots')
        before = len(os.listdir('/proc/self/fd'))
        try:
            resource.setrlimit(resource.RLIMIT_NOFILE, (48, hard))
            value = self.bridge.home_storage_breakdown(self.home, max_entries=64)
        finally:
            resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))
        self.assertFalse(value['partial'])
        self.assertEqual(value['scanned'], 64)
        self.assertEqual(len(value['rows']), 8)
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_storage_breakdown_revalidates_queued_ancestors(self):
        from contextlib import contextmanager
        self.make('work/assets/deep/model.blend')
        outside_tmp = tempfile.TemporaryDirectory()
        self.addCleanup(outside_tmp.cleanup)
        outside = Path(outside_tmp.name)
        (outside / 'secret.blend').write_bytes(b'x' * 65536)
        assets = self.home / 'work/assets'
        ino = assets.stat().st_ino
        replaced = []

        @contextmanager
        def replace(fd):
            with self.scan(fd) as stream:
                yield stream
            if os.fstat(fd).st_ino == ino and not replaced:
                assets.rename(assets.with_name('old-assets'))
                assets.symlink_to(outside, target_is_directory=True)
                replaced.append(True)

        with patch.object(self.bridge.os, 'scandir', replace):
            value = self.bridge.home_storage_breakdown(self.home)
        self.assertEqual(replaced, [True])
        self.assertTrue(value['partial'])
        self.assertEqual(value['rows'], [])

    def test_storage_breakdown_reuses_verified_ancestor_descriptors(self):
        for group in range(2):
            for branch in range(4):
                self.make(f'work-{group}/{branch}/' + 'deep/' * 12 + 'model.blend')
        expected = self.bridge.home_storage_breakdown(self.home)
        with patch.object(self.bridge.os, 'open', wraps=os.open) as opened:
            value = self.bridge.home_storage_breakdown(self.home)
        self.assertEqual(value, expected)
        self.assertFalse(value['partial'])
        # A full root-to-leaf reopen on each of the 106 directories needs
        # hundreds of opens. A bounded pinned prefix avoids that work.
        self.assertLess(opened.call_count, 200)

    def test_storage_breakdown_cached_prefix_rejects_replaced_directory(self):
        from contextlib import contextmanager
        self.make('work/assets/deep/model.blend')
        assets = self.home / 'work/assets'
        ino = assets.stat().st_ino
        replaced = []

        @contextmanager
        def replace(fd):
            with self.scan(fd) as stream:
                yield stream
            if os.fstat(fd).st_ino == ino and not replaced:
                assets.rename(assets.with_name('old-assets'))
                self.make('work/assets/deep/unrelated.blend', 65536)
                replaced.append(True)

        before = len(os.listdir('/proc/self/fd'))
        with patch.object(self.bridge.os, 'scandir', replace):
            value = self.bridge.home_storage_breakdown(self.home)
        self.assertEqual(replaced, [True])
        self.assertTrue(value['partial'])
        self.assertEqual(value['rows'], [])
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_storage_breakdown_prefix_cache_respects_low_fd_limit(self):
        import resource

        for group in range(2):
            for branch in range(3):
                self.make(f'work-{group}/{branch}/' + 'deep/' * 22 + 'model.blend')
        expected = self.bridge.home_storage_breakdown(self.home)
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        if soft != resource.RLIM_INFINITY and soft < 48:
            self.skipTest('requires a descriptor limit of at least 48')
        before = len(os.listdir('/proc/self/fd'))
        try:
            resource.setrlimit(resource.RLIMIT_NOFILE, (48, hard))
            for _ in range(3):
                self.assertEqual(self.bridge.home_storage_breakdown(self.home), expected)
                self.assertEqual(len(os.listdir('/proc/self/fd')), before)
        finally:
            resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))

    def test_storage_breakdown_preserves_hardlink_symlink_and_direct_contract(self):
        first = self.make('work/asset', 8192)
        os.link(first, first.parent/'duplicate')
        (first.parent/'loop').symlink_to(first.parent, target_is_directory=True)
        os.mkfifo(first.parent/'pipe')
        direct = self.make('document')
        result = self.bridge.home_storage_breakdown(self.home)
        self.assertFalse(result['partial'])
        self.assertEqual({(row['kind'], row['name']): row['bytes'] for row in result['rows']},
                         {('folder','work'): first.stat().st_blocks*512, ('files',''): direct.stat().st_blocks*512})
        self.assertEqual(self.bridge.home_storage_breakdown(self.home, seconds=0)['scanned'], 0)

    def test_storage_breakdown_keeps_observed_children_after_iteration_error(self):
        from contextlib import contextmanager
        model = self.make('work/assets/model.blend', 65536)
        cache = self.make('cache/texture.png', 8192)
        ino = (self.home / 'work').stat().st_ino
        before = len(os.listdir('/proc/self/fd'))
        failed = []

        @contextmanager
        def interrupted(fd):
            with self.scan(fd) as stream:
                if os.fstat(fd).st_ino != ino:
                    yield stream
                    return
                def entries():
                    yield next(stream)
                    failed.append(True)
                    raise OSError('injected directory iteration error')
                yield entries()

        with patch.object(self.bridge.os, 'scandir', interrupted):
            value = self.bridge.home_storage_breakdown(self.home)
        self.assertEqual(failed, [True])
        self.assertTrue(value['partial'])
        self.assertEqual(value['scanned'], 5)
        self.assertEqual({row['name']: row['bytes'] for row in value['rows']},
                         {'work': model.stat().st_blocks * 512,
                          'cache': cache.stat().st_blocks * 512})
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_storage_breakdown_exact_budget_with_trailing_empty_groups(self):
        self.make('00-work/data')
        for index in range(1, 33):
            (self.home / f'{index:02}-empty').mkdir()
        with patch.object(self.bridge.os, 'scandir', self.ordered):
            expected = self.bridge.home_storage_breakdown(self.home)
            value = self.bridge.home_storage_breakdown(self.home, max_entries=34)
        self.assertEqual(value, expected)
        self.assertEqual(value['scanned'], 34)
        self.assertFalse(value['partial'])
        self.make('32-empty/model.blend')
        with patch.object(self.bridge.os, 'scandir', self.ordered):
            limited = self.bridge.home_storage_breakdown(self.home, max_entries=34)
        self.assertTrue(limited['partial'])
        self.assertEqual(limited['scanned'], 34)
        self.assertEqual(limited['rows'], expected['rows'])

    def test_storage_breakdown_exact_budget_with_only_empty_group(self):
        (self.home / 'empty').mkdir()
        value = self.bridge.home_storage_breakdown(self.home, max_entries=1)
        self.assertEqual(value, {'rows': [], 'partial': False, 'scanned': 1})

    def test_storage_breakdown_failed_stats_consume_budget(self):
        for index in range(4):
            self.make(f'work-{index}/data')
        inspected = []

        class Entry:
            def __init__(self, entry):
                self.name = entry.name
                self.entry = entry

            def stat(self, *, follow_symlinks):
                inspected.append(self.name)
                if self.name == 'data':
                    raise OSError('injected stat error')
                return self.entry.stat(follow_symlinks=follow_symlinks)

        from contextlib import contextmanager

        @contextmanager
        def tracked(fd):
            with self.scan(fd) as entries:
                yield (Entry(entry) for entry in entries)

        with patch.object(self.bridge.os, 'scandir', tracked):
            value = self.bridge.home_storage_breakdown(self.home, max_entries=6)
        self.assertEqual(len(inspected), 6)
        self.assertEqual(value['scanned'], 6)
        self.assertTrue(value['partial'])
        self.assertEqual(value['rows'], [])


if __name__ == "__main__":
    unittest.main()
