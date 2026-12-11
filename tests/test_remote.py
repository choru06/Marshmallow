#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Unit tests for companion-shell/remote.py without live RDP or KDE sessions."""

import importlib.util
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import threading
from collections import deque
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("remote", ROOT / "companion-shell/remote.py")
remote = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(remote)

KSCREEN_SAMPLE = """\
Output: 1 DP-1 uuid-dp1
\tenabled
\tconnected
\tpriority 2
\tDisplayPort
\tModes:  1:1920x1080@100.00!  3:1920x1080@60.00*
\tGeometry: 0,0 1920x1080
\tScale: 1
\tHDR: incapable
\tBrightness control: supported, set to 100% and dimming to 30%
Output: 2 eDP-2 uuid-edp2
\tenabled
\tconnected
\tpriority 1
\tPanel
\tModes:  17:1920x1200@120.00*!
\tGeometry: 159,1080 1600x1000
\tScale: 1.2
\tHDR: incapable
\tBrightness control: supported, set to 100% and dimming to 30%
"""

SDL_MONITOR_SAMPLE = """\
listing 2 monitors:
     * [3] [내장 화면] 1600x1000\t+159+1080
       [4] [LG Electronics LG FHD] 1920x1080\t+0+0
"""


class RemoteProbeTests(unittest.TestCase):
    def test_monitor_probes_overlap_and_preserve_matching(self):
        barrier = threading.Barrier(2)
        def run(args, **kwargs):
            self.assertEqual(kwargs["timeout"], 4)
            try:
                barrier.wait(timeout=2)
            except threading.BrokenBarrierError:
                return subprocess.CompletedProcess(args, 1, "", "")
            if args[0] == "kscreen-doctor":
                self.assertEqual(kwargs["env"]["LC_ALL"], "C")
                return subprocess.CompletedProcess(args, 0, KSCREEN_SAMPLE, "")
            self.assertEqual(args, ["sdl-freerdp3", "/list:monitor"])
            self.assertEqual(kwargs["env"]["SDL_VIDEODRIVER"], "wayland")
            return subprocess.CompletedProcess(args, 0, SDL_MONITOR_SAMPLE, "")
        with patch.object(remote.shutil, "which", side_effect=lambda name: name), \
                patch.object(remote.subprocess, "run", side_effect=run) as commands:
            actual = remote.detect_monitors()
        expected = remote.merge_monitors(remote.parse_kscreen_outputs(KSCREEN_SAMPLE),
                                         remote.parse_sdl_monitors(SDL_MONITOR_SAMPLE))
        self.assertEqual(actual, expected)
        self.assertEqual(commands.call_count, 2)

    def test_monitor_probe_missing_or_timed_out_tool_keeps_other_provider(self):
        for missing in ("kscreen-doctor", "sdl-freerdp3"):
            for timeout in (False, True):
                with self.subTest(missing=missing, timeout=timeout):
                    def run(args, **kwargs):
                        if args[0] == missing:
                            raise subprocess.TimeoutExpired(args, 4)
                        sample = KSCREEN_SAMPLE if args[0] == "kscreen-doctor" else SDL_MONITOR_SAMPLE
                        return subprocess.CompletedProcess(args, 0, sample, "")
                    with patch.object(remote.shutil, "which", side_effect=lambda name: name if timeout or name != missing else None), \
                            patch.object(remote.subprocess, "run", side_effect=run) as commands:
                        actual = remote.detect_monitors()
                    expected = remote.merge_monitors(
                        [] if missing == "kscreen-doctor" else remote.parse_kscreen_outputs(KSCREEN_SAMPLE),
                        [] if missing == "sdl-freerdp3" else remote.parse_sdl_monitors(SDL_MONITOR_SAMPLE))
                    self.assertEqual(actual, expected)
                    self.assertEqual(commands.call_count, 2 if timeout else 1)

    def test_probe_reads_one_legacy_pair_per_server_without_caching_across_requests(self):
        profiles = [{"id": str(index), "server": "pc.local", "username": "alice" if index % 2 == 0 else "bob"}
                    for index in range(11)] + [{"id": "other", "server": "other.local", "username": "alice"}]
        stored_user = "alice"
        def lookup(server, field, namespace):
            if server == "other.local":
                return None
            if namespace == "win-rdp":
                return {"user": stored_user, "pass": "fixture-password"}.get(field, "")
            return ""
        with patch.object(remote, "detect_monitors", return_value=[]), \
                patch.object(remote, "load_profiles", return_value=profiles), \
                patch.object(remote.shutil, "which", return_value="/fixture/tool"), \
                patch.object(remote, "secret_lookup", side_effect=lookup) as reads:
            first = remote.cmd_probe()
            self.assertEqual(reads.call_count, 6)  # 5 legacy lookups + 1 unavailable server
            stored_user = "bob"
            reads.reset_mock()
            second = remote.cmd_probe()
            self.assertEqual(reads.call_count, 6)
        for snapshot, user in ((first, "alice"), (second, "bob")):
            self.assertEqual([row["id"] for row in snapshot["profiles"]], [row["id"] for row in profiles])
            for row in snapshot["profiles"]:
                self.assertEqual(row["hasStoredSecret"], row["server"] == "pc.local")
                self.assertEqual(row["hasSecret"], row["server"] == "pc.local" and row["username"] == user)
            self.assertNotIn("fixture-password", json.dumps(snapshot))
        self.assertTrue(all("hasSecret" not in row for row in profiles))

    def test_probe_overlaps_monitor_and_keyring_without_parallel_secret_reads(self):
        profiles = [{"server": "one.local", "username": "alice"},
                    {"server": "one.local", "username": "bob"},
                    {"server": "two.local", "username": "alice"}]
        barrier = threading.Barrier(2)
        caller = threading.get_ident()
        monitor_rows = [{"output": "eDP-1"}]
        secret_calls = []

        def monitors():
            barrier.wait(timeout=2)
            return monitor_rows

        def credentials(server):
            self.assertEqual(threading.get_ident(), caller)
            secret_calls.append(server)
            if server == "one.local":
                barrier.wait(timeout=2)
                return "alice", "fixture-password"
            return "", ""

        with patch.object(remote, "detect_monitors", side_effect=monitors), \
                patch.object(remote, "load_profiles", return_value=profiles), \
                patch.object(remote.shutil, "which", return_value="/fixture/tool"), \
                patch.object(remote, "secret_credentials", side_effect=credentials):
            snapshot = remote.cmd_probe()
        self.assertEqual(snapshot["monitors"], monitor_rows)
        self.assertEqual(secret_calls, ["one.local", "two.local"])
        self.assertEqual([row["hasStoredSecret"] for row in snapshot["profiles"]], [True, True, False])
        self.assertEqual([row["hasSecret"] for row in snapshot["profiles"]], [True, False, False])
        self.assertNotIn("fixture-password", json.dumps(snapshot))

    def test_probe_skips_worker_without_keyring_work(self):
        for profiles, keyring in (([], True), ([{"server": "one.local", "username": "alice"}], False)):
            with self.subTest(profiles=profiles, keyring=keyring), \
                    patch.object(remote, "detect_monitors", return_value=[]) as monitors, \
                    patch.object(remote, "load_profiles", return_value=profiles), \
                    patch.object(remote.shutil, "which", return_value="/fixture/tool" if keyring else None), \
                    patch.object(remote, "secret_credentials") as credentials, \
                    patch.object(remote, "ThreadPoolExecutor") as pool:
                snapshot = remote.cmd_probe()
                monitors.assert_called_once_with()
                credentials.assert_not_called()
                pool.assert_not_called()
                self.assertEqual(snapshot["keyringAvailable"], keyring)
                self.assertEqual(len(snapshot["profiles"]), len(profiles))

    def test_probe_no_keyring_never_reads_secrets(self):
        profiles = [{"server": "pc.local", "username": "alice"}]
        with patch.object(remote, "detect_monitors", return_value=[]), \
                patch.object(remote, "load_profiles", return_value=profiles), \
                patch.object(remote.shutil, "which", return_value=None), \
                patch.object(remote, "secret_credentials") as reads:
            snapshot = remote.cmd_probe()
        reads.assert_not_called()
        self.assertFalse(snapshot["keyringAvailable"])
        self.assertFalse(snapshot["profiles"][0]["hasSecret"])
        self.assertFalse(snapshot["profiles"][0]["hasStoredSecret"])


class RemoteHelperTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="mm-remote-test-")
        self.addCleanup(self.temp.cleanup)
        self.env_patch = patch.dict(os.environ, {"XDG_CONFIG_HOME": self.temp.name})
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)

    def test_monitor_parsing_and_sdl_matching(self):
        ks = remote.parse_kscreen_outputs(KSCREEN_SAMPLE)
        sdl = remote.parse_sdl_monitors(SDL_MONITOR_SAMPLE)
        merged = remote.merge_monitors(ks, sdl)
        self.assertEqual(len(merged), 2)
        self.assertEqual(merged[0]["output"], "eDP-2")
        self.assertTrue(merged[0]["primary"])
        self.assertEqual(merged[0]["sdlId"], "3")
        self.assertEqual(merged[0]["label"], "내장 화면")
        self.assertEqual(merged[0]["width"], 1920)
        self.assertEqual(merged[0]["height"], 1200)
        self.assertEqual(merged[0]["recommendedDpi"], 125)
        self.assertEqual(merged[0]["brightness"], 100)
        self.assertEqual(merged[0]["outputIdentity"], "uuid-edp2")
        self.assertEqual(merged[1]["outputIdentity"], "uuid-dp1")
        self.assertEqual(merged[1]["output"], "DP-1")
        self.assertEqual(merged[1]["sdlId"], "4")
        self.assertEqual(merged[1]["recommendedDpi"], 100)

    def test_server_and_username_validation_rejects_injection(self):
        self.assertEqual(remote.validate_server("192.168.1.50:3389"), "192.168.1.50:3389")
        self.assertEqual(remote.validate_server("pc.local"), "pc.local")
        self.assertEqual(remote.validate_server("[::1]:3389"), "[::1]:3389")
        for bad in ("", "-v:evil", "/v:evil", "host with space", "host:99999", "host:0", "host:²", "host:１２３", "host\n/p:x"):
            with self.subTest(bad=bad), self.assertRaises(remote.RemoteError):
                remote.validate_server(bad)
        for bad_user in ("/u:evil", "bad\nuser"):
            with self.subTest(bad_user=bad_user), self.assertRaises(remote.RemoteError):
                remote.validate_username(bad_user)

    def test_nonfinite_profile_numbers_use_safe_defaults(self):
        for number in (float("inf"), float("-inf"), float("nan")):
            with self.subTest(number=number):
                clean = remote.sanitize_profile({"server": "pc.local", "dpiScale": number,
                                                 "hdrBrightness": number})
                self.assertEqual(clean["dpiScale"], 0)
                self.assertEqual(clean["hdrBrightness"], 65)
                self.assertEqual(remote.recommended_dpi(number), 100)

    def test_cancelled_preflight_never_launches_or_changes_brightness(self):
        monitor = remote.parse_kscreen_outputs(KSCREEN_SAMPLE)[0]
        body = {"profile": {"server": "pc.local", "username": "tester",
                            "monitor": "eDP-2", "hdrBrightness": 60}, "password": "pw"}
        for boundary in ("before", "payload", "network", "monitors"):
            with self.subTest(boundary=boundary), \
                 patch.object(remote, "STOP_REQUESTED", boundary == "before"), \
                 patch.object(remote.shutil, "which", return_value="/usr/bin/sdl-freerdp3"), \
                 patch.object(remote, "read_stdin_json") as payload, \
                 patch.object(remote, "require_reachable") as reach, \
                 patch.object(remote, "detect_monitors") as detect, \
                 patch.object(remote, "apply_brightness") as dim, \
                 patch.object(remote.subprocess, "Popen") as popen, \
                 patch.object(remote, "emit") as emit:
                def at(name, result):
                    if boundary == name:
                        remote.handle_stop(None, None)
                    return result
                payload.side_effect = lambda: at("payload", body)
                reach.side_effect = lambda *args: at("network", None)
                detect.side_effect = lambda: at("monitors", [monitor])
                self.assertEqual(remote.cmd_connect(), 0)
                dim.assert_not_called()
                popen.assert_not_called()
                self.assertEqual(emit.call_count, 1)
                self.assertEqual(emit.call_args.args[0]["code"], "disconnected")
                self.assertEqual(emit.call_args.args[0]["brightnessRestoreStatus"], "not-applied")

    def test_cancel_during_brightness_or_connecting_event_restores_without_launch(self):
        monitor = remote.parse_kscreen_outputs(KSCREEN_SAMPLE)[0]
        body = {"profile": {"server": "pc.local", "username": "tester",
                            "monitor": "eDP-2", "hdrBrightness": 60}, "password": "pw"}
        for boundary in ("brightness", "emit"):
            with self.subTest(boundary=boundary), \
                 patch.object(remote, "STOP_REQUESTED", False), \
                 patch.object(remote.shutil, "which", return_value="/usr/bin/sdl-freerdp3"), \
                 patch.object(remote, "read_stdin_json", return_value=body), \
                 patch.object(remote, "require_reachable"), \
                 patch.object(remote, "detect_monitors", return_value=[monitor]), \
                 patch.object(remote, "apply_brightness") as dim, \
                 patch.object(remote, "restore_brightness", return_value="restored") as restore, \
                 patch.object(remote.subprocess, "Popen") as popen, \
                 patch.object(remote, "emit") as emit:
                def apply(*args):
                    if boundary == "brightness":
                        remote.handle_stop(None, None)
                    return 100
                def event(message):
                    if boundary == "emit" and message["event"] == "connecting":
                        remote.handle_stop(None, None)
                dim.side_effect = apply
                emit.side_effect = event
                self.assertEqual(remote.cmd_connect(), 0)
                popen.assert_not_called()
                restore.assert_called_once_with(monitor, 100, 60)
                final = emit.call_args.args[0]
                self.assertEqual(final["code"], "disconnected")
                self.assertTrue(final["brightnessRestored"])

    def test_cancel_during_spawn_skips_password_and_restores(self):
        monitor = remote.parse_kscreen_outputs(KSCREEN_SAMPLE)[0]
        body = {"profile": {"server": "pc.local", "username": "tester",
                            "monitor": "eDP-2", "hdrBrightness": 60}, "password": "pw"}
        process = MagicMock()
        process.stderr = None
        process.poll.return_value = 0
        process.returncode = 0
        def spawn(*args, **kwargs):
            remote.handle_stop(None, None)
            return process
        with patch.object(remote, "STOP_REQUESTED", False), \
             patch.object(remote.shutil, "which", return_value="/usr/bin/sdl-freerdp3"), \
             patch.object(remote, "read_stdin_json", return_value=body), \
             patch.object(remote, "require_reachable"), \
             patch.object(remote, "detect_monitors", return_value=[monitor]), \
             patch.object(remote, "apply_brightness", return_value=100), \
             patch.object(remote, "restore_brightness", return_value="restored") as restore, \
             patch.object(remote.subprocess, "Popen", side_effect=spawn), \
             patch.object(remote, "emit") as emit:
            self.assertEqual(remote.cmd_connect(), 0)
            process.stdin.write.assert_not_called()
            process.stdin.close.assert_called_once()
            restore.assert_called_once_with(monitor, 100, 60)
            self.assertEqual(emit.call_args.args[0]["code"], "disconnected")

    def test_brightness_restored_if_connecting_event_cannot_be_written(self):
        monitor = remote.parse_kscreen_outputs(KSCREEN_SAMPLE)[0]
        before = [monitor]
        after = [{**monitor, "brightness": 60}]
        body = {"profile": {"server": "pc.local", "username": "tester",
                            "monitor": "eDP-2", "hdrBrightness": 60}, "password": "pw"}
        with patch.object(remote.shutil, "which", return_value="/usr/bin/sdl-freerdp3"), \
             patch.object(remote, "read_stdin_json", return_value=body), \
             patch.object(remote, "require_reachable"), \
             patch.object(remote, "detect_monitors", return_value=[monitor]), \
             patch.object(remote, "read_kscreen_outputs", side_effect=[before, after]), \
             patch.object(remote, "set_output_brightness", return_value=True) as brightness, \
             patch.object(remote, "emit", side_effect=BrokenPipeError), \
             patch.object(remote.subprocess, "Popen") as popen:
            with self.assertRaises(BrokenPipeError):
                remote.cmd_connect()
        self.assertEqual([call.args for call in brightness.call_args_list],
                         [("eDP-2", 60), ("eDP-2", 100)])
        popen.assert_not_called()

    def test_profile_persistence_keeps_0600_and_never_stores_password(self):
        payload = {
            "profile": {
                "name": "작업용 윈도우",
                "server": "192.168.0.20:3389",
                "username": "tester",
                "monitor": "eDP-2",
                "codec": "rfx",
                "hdrCompensate": True,
                "hdrBrightness": 60,
            },
            "password": "super-secret-password",
            "savePassword": False,
        }
        with patch.dict(os.environ, {"MARSHMALLOW_RDP_PAYLOAD": json.dumps(payload)}), \
             patch.object(remote, "detect_monitors", return_value=[]), \
             patch.object(remote.shutil, "which", return_value=None):
            result = remote.cmd_save_profile()
        self.assertEqual(len(result["profiles"]), 1)
        self.assertEqual(result["savedId"], result["profiles"][0]["id"])
        stored_path = remote.config_path()
        self.assertEqual(stat.S_IMODE(stored_path.stat().st_mode), 0o600)
        raw_text = stored_path.read_text(encoding="utf-8")
        self.assertNotIn("super-secret-password", raw_text)
        self.assertIn("192.168.0.20:3389", raw_text)

    def test_save_without_id_updates_target_and_keeps_colliding_profile(self):
        original = remote.sanitize_profile({"server": "pc.local", "name": "Original"})
        remote.write_profiles([original])
        profile = {"id": "", "server": "pc-local", "name": "New target"}
        with patch.object(remote, "read_stdin_json", return_value={"profile": profile}), \
             patch.object(remote, "detect_monitors", return_value=[]), \
             patch.object(remote.shutil, "which", return_value=None):
            created = remote.cmd_save_profile()
            self.assertNotEqual(created["savedId"], original["id"])
            profile["name"] = "Updated target"
            updated = remote.cmd_save_profile()
        self.assertEqual(updated["savedId"], created["savedId"])
        self.assertEqual([(p["id"], p["name"]) for p in updated["profiles"]],
                         [(created["savedId"], "Updated target"), (original["id"], "Original")])

    def test_build_command_applies_codec_dpi_monitor_and_keyboard_grab(self):
        monitors = remote.merge_monitors(
            remote.parse_kscreen_outputs(KSCREEN_SAMPLE),
            remote.parse_sdl_monitors(SDL_MONITOR_SAMPLE),
        )
        profile = remote.sanitize_profile({
            "server": "192.168.0.20:3389",
            "username": "tester",
            "monitor": "eDP-2",
            "fullscreen": True,
            "dpiScale": 0,
            "codec": "rfx",
            "grabKeyboard": True,
            "clipboard": True,
            "audio": True,
        })
        cmd, dpi = remote.build_freerdp_command("/usr/bin/sdl-freerdp3", profile, monitors[0])
        self.assertEqual(dpi, 125)
        self.assertIn("/gfx:RFX", cmd)
        self.assertIn("/scale-desktop:125", cmd)
        self.assertIn("+grab-keyboard", cmd)
        self.assertIn("+multitouch", cmd)
        self.assertIn("-gestures", cmd)
        self.assertIn("+dynamic-resolution", cmd)
        self.assertIn("+f", cmd)
        self.assertIn("/monitors:3", cmd)
        self.assertIn("/sound:sys:pulse", cmd)

        profile["codec"] = "avc444"
        profile["fullscreen"] = False
        profile["grabKeyboard"] = False
        profile["multitouch"] = False
        cmd_win, _ = remote.build_freerdp_command("/usr/bin/sdl-freerdp3", profile, monitors[0])
        self.assertIn("/gfx:AVC444", cmd_win)
        self.assertIn("-grab-keyboard", cmd_win)
        self.assertIn("-multitouch", cmd_win)
        self.assertNotIn("+f", cmd_win)
        self.assertIn("/w:1440", cmd_win)
        self.assertIn("/h:900", cmd_win)

    def test_stderr_drain_does_not_block_verbose_child_and_keeps_bounded_tail(self):
        tail = deque(maxlen=16)
        child = subprocess.Popen(
            [sys.executable, "-c",
             "import sys; sys.stderr.write('x' * 1048576 + 'final error')"],
            stderr=subprocess.PIPE, text=True, encoding="utf-8")
        reader = threading.Thread(target=remote.drain_stderr, args=(child.stderr, tail),
                                  daemon=True)
        reader.start()
        try:
            self.assertEqual(child.wait(timeout=5), 0)
            reader.join(timeout=2)
            self.assertFalse(reader.is_alive())
            self.assertLessEqual(len("".join(tail)), 65536)
            self.assertTrue("".join(tail).endswith("final error"))
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=2)

    def test_running_client_does_not_claim_authentication_success(self):
        payload = {"profile": {"server": "pc.local", "username": "tester",
                               "hdrCompensate": False}, "password": "pw"}
        fake_proc = MagicMock()
        fake_proc.stdin = io.StringIO()
        fake_proc.stderr = io.StringIO("STATUS_LOGON_FAILURE")
        fake_proc.poll.side_effect = [None, None, 1, 1, 1]
        fake_proc.returncode = 1
        out = io.StringIO()
        with patch.dict(os.environ, {"MARSHMALLOW_RDP_PAYLOAD": json.dumps(payload)}), \
             patch.object(remote.shutil, "which", return_value="/usr/bin/sdl-freerdp3"), \
             patch.object(remote, "require_reachable"), \
             patch.object(remote, "detect_monitors", return_value=[]), \
             patch.object(remote.subprocess, "Popen", return_value=fake_proc), \
             patch.object(remote.time, "monotonic", side_effect=[0, 2]), \
             patch.object(remote.time, "sleep"), \
             patch.object(remote.sys, "stdout", out):
            self.assertEqual(remote.cmd_connect(), 1)
        events = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual([event["event"] for event in events], ["connecting", "client-running", "finished"])
        self.assertNotIn("connected", [event["event"] for event in events])
        self.assertFalse(events[-1]["ok"])
        self.assertEqual(events[-1]["code"], "auth-failed")

    def test_connect_applies_and_restores_hdr_brightness_and_strips_payload_env(self):
        monitors = remote.merge_monitors(
            remote.parse_kscreen_outputs(KSCREEN_SAMPLE),
            remote.parse_sdl_monitors(SDL_MONITOR_SAMPLE),
        )
        payload = {
            "profile": {
                "server": "192.168.0.20:3389",
                "username": "tester",
                "monitor": "eDP-2",
                "fullscreen": True,
                "codec": "rfx",
                "hdrCompensate": True,
                "hdrBrightness": 60,
            },
            "password": "pw123",
            "savePassword": False,
        }
        brightness_calls = []
        fake_proc = MagicMock()
        fake_proc.pid = 99999
        fake_proc.stdin = io.StringIO()
        fake_proc.stderr = io.StringIO("")
        fake_proc.poll.return_value = 0
        fake_proc.returncode = 0
        fake_proc.wait.return_value = 0
        captured_env = {}

        def fake_popen(cmd, **kwargs):
            captured_env.update(kwargs.get("env") or {})
            return fake_proc

        out = io.StringIO()
        with patch.dict(os.environ, {"MARSHMALLOW_RDP_PAYLOAD": json.dumps(payload)}), \
             patch.object(remote.shutil, "which", return_value="/usr/bin/sdl-freerdp3"), \
             patch.object(remote, "require_reachable"), \
             patch.object(remote, "detect_monitors", return_value=monitors), \
             patch.object(remote, "read_kscreen_outputs", side_effect=[monitors, [{**monitors[0], "brightness": 60}, monitors[1]]]), \
             patch.object(remote, "set_output_brightness", side_effect=lambda o, p: brightness_calls.append((o, p)) or True), \
             patch.object(remote.subprocess, "Popen", side_effect=fake_popen), \
             patch.object(remote.sys, "stdout", out):
            code = remote.cmd_connect()
        self.assertEqual(code, 0)
        self.assertEqual(brightness_calls, [("eDP-2", 60), ("eDP-2", 100)])
        self.assertEqual(captured_env.get("SDL_VIDEODRIVER"), "wayland")
        self.assertNotIn("MARSHMALLOW_RDP_PAYLOAD", captured_env)
        self.assertNotIn("SDL_ALLOW_ALT_TAB_WHILE_GRABBED", captured_env)
        events = [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]
        self.assertEqual(events[0]["event"], "connecting")
        self.assertEqual(events[0]["brightnessApplied"], 60)
        self.assertEqual(events[-1]["event"], "finished")
        self.assertTrue(events[-1]["brightnessRestored"])
        self.assertEqual(events[-1]["brightnessRestoreStatus"], "restored")

    def test_connect_keeps_user_brightness_and_reports_restore_status(self):
        monitor = remote.parse_kscreen_outputs(KSCREEN_SAMPLE)[0]
        body = {"profile": {"server": "pc.local", "username": "tester",
                            "monitor": monitor["output"], "hdrBrightness": 60}, "password": "pw"}
        for outputs, expected, message in [
            ([{**monitor, "brightness": 45}], "changed", "변경된 화면 밝기는 유지했습니다."),
            ([], "unverified", "밝기 설정을 확인하세요."),
        ]:
            with self.subTest(expected=expected):
                process = MagicMock()
                process.stdin = io.StringIO()
                process.stderr = io.StringIO("")
                process.poll.return_value = 0
                process.returncode = 0
                out = io.StringIO()
                with patch.object(remote.shutil, "which", return_value="/usr/bin/sdl-freerdp3"), \
                     patch.object(remote, "read_stdin_json", return_value=body), \
                     patch.object(remote, "require_reachable"), \
                     patch.object(remote, "detect_monitors", return_value=[monitor]), \
                     patch.object(remote, "read_kscreen_outputs", side_effect=[[monitor], outputs]), \
                     patch.object(remote, "set_output_brightness", return_value=True) as write, \
                     patch.object(remote.subprocess, "Popen", return_value=process), \
                     patch.object(remote.sys, "stdout", out):
                    self.assertEqual(remote.cmd_connect(), 0)
                write.assert_called_once_with(monitor["output"], 60)
                finished = json.loads(out.getvalue().splitlines()[-1])
                self.assertEqual(finished["event"], "finished")
                self.assertFalse(finished["brightnessRestored"])
                self.assertEqual(finished["brightnessRestoreStatus"], expected)
                self.assertIn(message, finished["message"])

    def test_brightness_restore_preserves_changed_or_unverified_output(self):
        target = remote.parse_kscreen_outputs(KSCREEN_SAMPLE)[0]
        for label, outputs, expected in [
            ("user changed", [{**target, "brightness": 45}], "changed"),
            ("already original", [target], "changed"),
            ("new monitor", [{**target, "outputIdentity": "replacement", "brightness": 60}], "unverified"),
            ("renamed", [{**target, "output": "DP-5", "brightness": 60}], "unverified"),
            ("disconnected", [{**target, "connected": False, "brightness": 60}], "unverified"),
            ("unknown reading", [{**target, "brightness": None}], "unverified"),
            ("missing identity", [{**target, "outputIdentity": "", "brightness": 60}], "unverified"),
            ("duplicate connector", [{**target, "brightness": 60}, {**target, "brightness": 60}], "unverified"),
            ("query failed", [], "unverified"),
        ]:
            with self.subTest(label=label), \
                 patch.object(remote, "read_kscreen_outputs", return_value=outputs), \
                 patch.object(remote, "set_output_brightness") as write:
                self.assertEqual(remote.restore_brightness(target, 100, 60), expected)
                write.assert_not_called()

    def test_brightness_apply_rechecks_identity_and_fresh_value(self):
        target = remote.parse_kscreen_outputs(KSCREEN_SAMPLE)[0]
        for outputs in ([], [{**target, "outputIdentity": "other"}],
                        [{**target, "brightness": None}], [{**target, "hdr": "enabled"}],
                        [{**target, "brightness": 50}], [{**target, "connected": False}]):
            with self.subTest(outputs=outputs), \
                 patch.object(remote, "read_kscreen_outputs", return_value=outputs), \
                 patch.object(remote, "set_output_brightness") as write:
                self.assertIsNone(remote.apply_brightness(target, 60))
                write.assert_not_called()
        with patch.object(remote, "read_kscreen_outputs", return_value=[{**target, "brightness": 83}]), \
             patch.object(remote, "set_output_brightness", return_value=True) as write:
            self.assertEqual(remote.apply_brightness(target, 60), 83)
            write.assert_called_once_with("eDP-2", 60)
        with patch.object(remote, "read_kscreen_outputs", return_value=[target]), \
             patch.object(remote, "set_output_brightness", return_value=False):
            self.assertIsNone(remote.apply_brightness(target, 60))

    def test_brightness_missing_identity_and_invalid_reading_fail_closed(self):
        sample = KSCREEN_SAMPLE.replace(" uuid-edp2", "").replace("set to 100%", "set to 101%")
        target = remote.parse_kscreen_outputs(sample)[0]
        self.assertEqual(target["output"], "eDP-2")
        self.assertEqual(target["outputIdentity"], "")
        self.assertIsNone(target["brightness"])
        with patch.object(remote, "read_kscreen_outputs") as read:
            self.assertIsNone(remote.apply_brightness(target, 60))
            self.assertEqual(remote.restore_brightness(target, 100, 60), "unverified")
            read.assert_not_called()

    def test_brightness_restore_write_failure_is_not_reported_as_restored(self):
        target = remote.parse_kscreen_outputs(KSCREEN_SAMPLE)[0]
        with patch.object(remote, "read_kscreen_outputs", return_value=[{**target, "brightness": 60}]), \
             patch.object(remote, "set_output_brightness", return_value=False) as write:
            self.assertEqual(remote.restore_brightness(target, 100, 60), "failed")
            write.assert_called_once_with("eDP-2", 100)

    def test_brightness_restore_reads_kscreen_only(self):
        with patch.object(remote.shutil, "which", return_value="/usr/bin/kscreen-doctor"), \
             patch.object(remote, "run_cmd_stdout", return_value=KSCREEN_SAMPLE) as run:
            self.assertEqual(remote.read_kscreen_outputs()[0]["outputIdentity"], "uuid-edp2")
            self.assertEqual(run.call_args.args[0], ["/usr/bin/kscreen-doctor", "-o"])
            self.assertEqual(run.call_args.kwargs["timeout"], 4)
            self.assertEqual(run.call_args.kwargs["env"]["LC_ALL"], "C")



class ReachabilityTests(unittest.TestCase):
    def test_server_endpoint_defaults_and_ipv6(self):
        self.assertEqual(remote.server_endpoint("pc.local"), ("pc.local", 3389))
        self.assertEqual(remote.server_endpoint("192.168.1.50:3390"), ("192.168.1.50", 3390))
        self.assertEqual(remote.server_endpoint("[::1]"), ("::1", 3389))
        self.assertEqual(remote.server_endpoint("[fe80::1]:3391"), ("fe80::1", 3391))

    def test_unreachable_server_fails_before_freerdp_or_brightness(self):
        monitor = {"output": "eDP-2", "label": "Panel", "primary": True,
                   "brightness": 100, "hdr": "incapable", "recommendedDpi": 125,
                   "sdlId": "3", "width": 1920, "height": 1200}
        body = {"profile": {"server": "127.0.0.1:3391", "username": "tester"}, "password": "pw"}
        with patch.object(remote.shutil, "which", return_value="/usr/bin/sdl-freerdp3"), \
             patch.object(remote, "read_stdin_json", return_value=body), \
             patch.object(remote.subprocess, "run", side_effect=subprocess.CalledProcessError(1, ["probe"])) as connect, \
             patch.object(remote, "detect_monitors", return_value=[monitor]) as monitors, \
             patch.object(remote, "set_output_brightness") as brightness, \
             patch.object(remote, "emit") as emit, \
             patch.object(remote.subprocess, "Popen") as popen:
            with self.assertRaises(remote.RemoteError) as caught:
                remote.cmd_connect()
        self.assertEqual(caught.exception.code, "connect-failed")
        self.assertEqual(connect.call_args.args[0][-3:], ["127.0.0.1", "3391", "5"])
        popen.assert_not_called()
        brightness.assert_not_called()
        monitors.assert_not_called()
        emit.assert_not_called()

    def test_reachable_server_closes_the_probe_socket(self):
        import socket
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            listener.listen()
            listener.settimeout(2)
            remote.require_reachable('127.0.0.1:' + str(listener.getsockname()[1]), timeout=2)
            conn, _ = listener.accept()
            with conn:
                conn.settimeout(2)
                self.assertEqual(conn.recv(1), b'')

    def test_refusal(self):
        import socket
        with socket.socket() as closed:
            closed.bind(('127.0.0.1', 0))
            with self.assertRaises(remote.RemoteError) as caught:
                remote.require_reachable('127.0.0.1:' + str(closed.getsockname()[1]), timeout=2)
            self.assertEqual(caught.exception.code, 'connect-failed')

    def test_aggregate_deadline_kills_stalled_probe(self):
        import time
        with patch.object(remote, '_REACHABILITY_PROBE', 'import time; time.sleep(30)'):
            start = time.monotonic()
            with self.assertRaises(remote.RemoteError) as caught:
                remote.require_reachable('localhost', timeout=.2)
            self.assertEqual(caught.exception.code, 'connect-failed')
            self.assertLess(time.monotonic() - start, 3)

    def test_worker_alarm(self):
        import signal
        # Simulate a stuck DNS operation after installing the real-time alarm.
        code = remote._REACHABILITY_PROBE.replace(
            'with socket.create_connection((host, int(port)), timeout=timeout):\n    pass',
            'import time\ntime.sleep(30)')
        run = subprocess.run([sys.executable, '-I', '-B', '-c', code,
                              'localhost', '3389', '.2'], timeout=3)
        self.assertEqual(run.returncode, -signal.SIGALRM)


class RemoteCredentialTests(unittest.TestCase):
    def setUp(self):
        self.items = {}
        self.calls = []

        def run(command, **kwargs):
            self.calls.append((command, kwargs))
            start = command.index("app")
            attrs = dict(zip(command[start::2], command[start + 1::2]))
            key = attrs["app"], attrs["field"]
            if command[1] == "lookup":
                return subprocess.CompletedProcess(command, 0 if key in self.items else 1,
                                                   self.items.get(key, ""), "")
            if command[1] == "store":
                self.items[key] = kwargs["input"]
            if command[1] == "clear":
                self.items.pop(key, None)
            return subprocess.CompletedProcess(command, 0, "", "")

        for mock in (
            patch.object(remote.shutil, "which", return_value="/fake/tool"),
            patch.object(remote.subprocess, "run", side_effect=run),
            patch.object(remote, "detect_monitors", return_value=[]),
            patch.object(remote, "load_profiles", return_value=[{"server": "pc.local", "username": "bob"}]),
            patch.object(remote, "require_reachable", side_effect=RuntimeError("network reached")),
        ):
            mock.start()
            self.addCleanup(mock.stop)

    def connect(self, username, password=""):
        body = {"profile": {"server": "pc.local", "username": username}, "password": password}
        with patch.object(remote, "read_stdin_json", return_value=body):
            return remote.cmd_connect()

    def test_other_username_never_uses_saved_password(self):
        self.items.update({("marshmallow-rdp", "user"): "alice", ("marshmallow-rdp", "pass"): "old"})
        profile = remote.cmd_probe()["profiles"][0]
        self.assertFalse(profile["hasSecret"])
        self.assertTrue(profile["hasStoredSecret"])
        with self.assertRaises(remote.RemoteError) as error:
            self.connect("bob")
        self.assertEqual(error.exception.code, "missing-credentials")

    def test_mixed_namespace_never_creates_a_pair(self):
        self.items.update({("marshmallow-rdp", "user"): "bob", ("win-rdp", "pass"): "old"})
        with self.assertRaises(remote.RemoteError):
            self.connect("bob")

    def test_matching_legacy_and_explicit_password_still_work(self):
        self.items.update({("win-rdp", "user"): "bob", ("win-rdp", "pass"): "pw"})
        self.assertTrue(remote.cmd_probe()["profiles"][0]["hasSecret"])
        with self.assertRaisesRegex(RuntimeError, "network reached"):
            self.connect("bob")
        with self.assertRaisesRegex(RuntimeError, "network reached"):
            self.connect("alice", "explicit")

    def test_new_pair_is_one_store_and_overrides_legacy(self):
        self.items.update({("win-rdp", "user"): "bob", ("win-rdp", "pass"): "legacy"})
        remote.secret_store("pc.local", "alice", "new")
        stores = [command for command, _ in self.calls if command[1] == "store"]
        self.assertEqual(len(stores), 1)
        self.assertEqual(json.loads(self.items["marshmallow-rdp", "credentials-v2"]),
                         {"username": "alice", "password": "new"})
        with self.assertRaises(remote.RemoteError):
            self.connect("bob")
        with self.assertRaisesRegex(RuntimeError, "network reached"):
            self.connect("alice")
        remote.secret_clear("pc.local")
        self.assertEqual(self.items, {})

    def test_malformed_new_record_does_not_fall_back(self):
        self.items.update({("marshmallow-rdp", "credentials-v2"): "{bad",
                           ("win-rdp", "user"): "bob", ("win-rdp", "pass"): "legacy"})
        with self.assertRaises(remote.RemoteError):
            self.connect("bob")

class RemoteDeletionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='mm-remote-delete-')
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, {'XDG_CONFIG_HOME': temp.name})
        env.start()
        self.addCleanup(env.stop)
        self.target = {"id": "rdp-a", "server": "pc.local"}
        self.other = {"id": "rdp-b", "server": "other.local"}
        self.profiles = [self.target, self.other]
        self.events = []
        self.items = {("marshmallow-rdp", "credentials-v2"), ("win-rdp", "pass")}
        self.fail_field = None

        def write(profiles):
            self.events.append("write")
            self.profiles = profiles

        def clear(command, **kwargs):
            self.events.append("clear")
            key = command[3], command[-1]
            if key[1] == self.fail_field:
                raise subprocess.TimeoutExpired(command, 3)
            existed = key in self.items
            self.items.discard(key)
            return subprocess.CompletedProcess(command, 0 if existed else 1, b"", b"")

        for mock in (
            patch.object(remote, "load_profiles", side_effect=lambda: self.profiles[:]),
            patch.object(remote, "write_profiles", side_effect=write),
            patch.object(remote, "cmd_probe", side_effect=lambda: {"profiles": self.profiles[:]}),
            patch.object(remote.shutil, "which", return_value="/fake/secret-tool"),
            patch.object(remote.subprocess, "run", side_effect=clear),
        ):
            mock.start()
            self.addCleanup(mock.stop)

    def test_last_profile_clears_credentials_before_removing_profile(self):
        result = remote.cmd_delete_profile("rdp-a")
        self.assertEqual(self.items, set())
        self.assertEqual(result["profiles"], [self.other])
        self.assertEqual(self.events, ["clear"] * 5 + ["write"])

    def test_keyring_timeout_preserves_profile_for_retry(self):
        self.fail_field = "credentials-v2"
        with self.assertRaises(remote.RemoteError) as error:
            remote.cmd_delete_profile("rdp-a")
        self.assertEqual(error.exception.code, "keyring-clear-failed")
        self.assertEqual(self.profiles, [self.target, self.other])
        self.assertNotIn("write", self.events)
        self.fail_field = None
        self.assertEqual(remote.cmd_delete_profile("rdp-a")["profiles"], [self.other])
        self.assertEqual(self.items, set())

    def test_missing_keyring_preserves_last_profile(self):
        with patch.object(remote.shutil, "which", return_value=None):
            with self.assertRaises(remote.RemoteError) as error:
                remote.cmd_delete_profile("rdp-a")
        self.assertEqual(error.exception.code, "no-keyring")
        self.assertEqual(self.profiles, [self.target, self.other])
        self.assertEqual(self.events, [])

    def test_shared_server_preserves_credentials_even_without_keyring(self):
        self.other["server"] = self.target["server"]
        with patch.object(remote.shutil, "which", return_value=None):
            result = remote.cmd_delete_profile("rdp-a")
        self.assertEqual(result["profiles"], [self.other])
        self.assertEqual(len(self.items), 2)
        self.assertEqual(self.events, ["write"])

    def test_missing_profile_is_not_reported_as_deleted(self):
        with self.assertRaises(remote.RemoteError) as error:
            remote.cmd_delete_profile("rdp-missing")
        self.assertEqual(error.exception.code, "invalid-profile")
        self.assertEqual(self.events, [])

    def test_profile_write_failure_after_clear_reports_partial_result(self):
        with patch.object(remote, "write_profiles", side_effect=OSError("disk full")):
            with self.assertRaises(remote.RemoteError) as error:
                remote.cmd_delete_profile("rdp-a")
        self.assertEqual(error.exception.code, "profile-delete-failed")
        self.assertEqual(self.profiles, [self.target, self.other])
        self.assertEqual(self.items, set())


class RemotePasswordPipeTests(unittest.TestCase):
    def test_oversized_or_unencodable_credentials_never_reach_network_or_keyring(self):
        import select
        profile = {"server": "pc.local", "username": "tester", "hdrCompensate": False}
        for password in ("x" * select.PIPE_BUF, "가" * (select.PIPE_BUF // 3 + 1), "\ud800"):
            for stored in (False, True):
                with self.subTest(stored=stored, length=len(password)), \
                     patch.object(remote, "STOP_REQUESTED", False), \
                     patch.object(remote.shutil, "which", return_value="/fake/client"), \
                     patch.object(remote, "read_stdin_json", return_value={
                         "profile": profile, "password": "" if stored else password, "savePassword": True}), \
                     patch.object(remote, "secret_credentials", return_value=("tester", password)), \
                     patch.object(remote, "secret_store") as save, \
                     patch.object(remote, "require_reachable", side_effect=AssertionError("network dispatched")) as reach, \
                     patch.object(remote, "detect_monitors") as detect, \
                     patch.object(remote.subprocess, "Popen") as spawn:
                    with self.assertRaises(remote.RemoteError) as caught:
                        remote.cmd_connect()
                    self.assertEqual(caught.exception.code, "invalid-password")
                    save.assert_not_called()
                    reach.assert_not_called()
                    detect.assert_not_called()
                    spawn.assert_not_called()

    def test_invalid_saved_password_does_not_modify_profile(self):
        import select
        password = "x" * select.PIPE_BUF
        body = {"profile": {"server": "pc.local", "username": "tester"},
                "password": password, "savePassword": True}
        with patch.object(remote, "read_stdin_json", return_value=body), \
             patch.object(remote, "profile_transaction") as transaction, \
             patch.object(remote, "secret_store") as save:
            with self.assertRaises(remote.RemoteError) as caught:
                remote.cmd_save_profile()
            self.assertEqual(caught.exception.code, "invalid-password")
            transaction.assert_not_called()
            save.assert_not_called()
    def test_invalid_password_never_reaches_direct_keyring_store(self):
        import select
        password = "x" * select.PIPE_BUF
        with patch.object(remote.shutil, "which", return_value="/fake/keyring"), \
             patch.object(remote.subprocess, "run") as run:
            with self.assertRaises(remote.RemoteError) as caught:
                remote.secret_store("pc.local", "tester", password)
            self.assertEqual(caught.exception.code, "invalid-password")
            run.assert_not_called()

    def test_maximum_utf8_record_delivered_to_real_child(self):
        import select
        count, remainder = divmod(select.PIPE_BUF - 1, 3)
        password = "가" * count + "x" * remainder
        body = {"profile": {"server": "pc.local", "username": "tester", "hdrCompensate": False},
                "password": password}
        original = subprocess.Popen
        with tempfile.TemporaryDirectory() as tmp:
            receipt = Path(tmp) / "receipt"
            children = []

            def spawn(*args, **kwargs):
                child = original([sys.executable, "-c",
                    "import sys; from pathlib import Path; Path(sys.argv[1]).write_bytes(sys.stdin.buffer.read())",
                    str(receipt)], **kwargs)
                children.append(child)
                return child

            try:
                with patch.object(remote, "STOP_REQUESTED", False), \
                     patch.object(remote.shutil, "which", return_value="/fake/client"), \
                     patch.object(remote, "read_stdin_json", return_value=body), \
                     patch.object(remote, "require_reachable"), \
                     patch.object(remote, "detect_monitors", return_value=[]), \
                     patch.object(remote.subprocess, "Popen", side_effect=spawn), \
                     patch.object(remote, "emit"):
                    self.assertEqual(remote.cmd_connect(), 0)
                self.assertEqual(receipt.read_bytes(), (password + "\n").encode("utf-8"))
            finally:
                for child in children:
                    if child.poll() is None:
                        child.kill()
                        child.wait(timeout=2)

    def test_maximum_record_does_not_block_stop_with_unread_pipe(self):
        import select
        body = {"profile": {"server": "pc.local", "username": "tester", "hdrCompensate": False},
                "password": "x" * (select.PIPE_BUF - 1)}
        original = subprocess.Popen
        children = []
        timers = []

        def spawn(*args, **kwargs):
            child = original([sys.executable, "-c", "import time; time.sleep(30)"], **kwargs)
            children.append(child)
            timer = threading.Timer(.05, lambda: setattr(remote, "STOP_REQUESTED", True))
            timers.append(timer)
            timer.start()
            return child

        try:
            with patch.object(remote, "STOP_REQUESTED", False), \
                 patch.object(remote.shutil, "which", return_value="/fake/client"), \
                 patch.object(remote, "read_stdin_json", return_value=body), \
                 patch.object(remote, "require_reachable"), \
                 patch.object(remote, "detect_monitors", return_value=[]), \
                 patch.object(remote.subprocess, "Popen", side_effect=spawn), \
                 patch.object(remote, "emit"):
                self.assertEqual(remote.cmd_connect(), 0)
                self.assertTrue(remote.STOP_REQUESTED)
            self.assertEqual(len(children), 1)
            self.assertIsNotNone(children[0].poll())
        finally:
            for timer in timers:
                timer.cancel()
                timer.join(timeout=2)
            for child in children:
                if child.poll() is None:
                    child.kill()
                    child.wait(timeout=2)


if __name__ == "__main__":
    unittest.main()
