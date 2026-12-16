#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Negative controls for the nested Super+E check; no live display or key input."""
from contextlib import ExitStack, nullcontext
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from folder_nested_input import _Display, _isolated_env
from folder_nested_profile import check_receipt, configure_manager
from folder_nested_window import validate

FILES = "org.marshmallow.files"


def snapshot(opened):
    status = dict(ok=True, socket="wayland-19", backend="winit", workspace=1,
                  window_count=int(opened), output_count=1, locked=False,
                  focused_app_id=FILES if opened else None)
    window = dict(id=1, app_id=FILES, focused=True, minimized=False, scratchpad=False,
                  workspace=1, width=800, height=600)
    return dict(status=status, windows=dict(ok=True, windows=[window] if opened else []))


class NestedFolderTests(unittest.TestCase):
    def test_failed_snapshot_reports_stage_and_exits_without_replaying_input(self):
        commands = ("status", "windows") * 3
        for configured in (False, True):
            for failure, command in enumerate(commands):
                stage = ("before", "focus", "settled")[failure // 2]
                with self.subTest(configured=configured, stage=stage, command=command):
                    self._check_snapshot_failure(configured, stage, list(commands[:failure + 1]))

    def _check_snapshot_failure(self, configured, stage, expected_calls):
        import folder_nested as nested

        command = expected_calls[-1]
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            work = Path(tmp)
            env = nested.build_env(work, work / "bin")
            env["MARSHMALLOW_COMPOSITOR_BIN"] = "compositor"
            display = Mock(environment={})
            children = [Mock(poll=Mock(return_value=None)) for _ in range(3)]
            compositor = children[1]
            calls = []

            def read(argv, **kwargs):
                calls.append(argv[-1])
                if len(calls) == len(expected_calls):
                    if command == "windows":
                        compositor.poll.return_value = 7
                    raise subprocess.CalledProcessError(1, argv)
                sample = snapshot(display.send_super_e.called)
                sample["status"]["socket"] = nested.SOCKET
                return json.dumps(sample[argv[-1]]).encode()

            stack.enter_context(patch.object(nested, "prepare", return_value=(env, "cfg", "shell")))
            processes = [nullcontext(child) for child in children]
            stack.enter_context(patch.object(nested, "running", side_effect=processes))
            stack.enter_context(patch.object(nested, "start_display", return_value=nullcontext(display)))
            stack.enter_context(patch.object(Path, "is_socket", return_value=True))
            stack.enter_context(patch.object(nested.time, "sleep"))
            ready = Mock(returncode=0, stdout="target marshmallow")
            stack.enter_context(patch.object(subprocess, "run", return_value=ready))
            stack.enter_context(patch.object(subprocess, "check_output", side_effect=read))
            with self.assertRaises(RuntimeError) as caught:
                nested.scenario(work, {"dbus-daemon": "dbus"}, configured)
            self.assertIsInstance(caught.exception.__cause__, subprocess.CalledProcessError)
            self.assertEqual(calls, expected_calls)
            self.assertEqual(display.send_super_e.call_count, int(stage != "before"))
            for part in ("route=configured" if configured else "route=fallback",
                         f"stage={stage}", f"msg {command}", "dbus=running", "qs=running",
                         "key_sent=no" if stage == "before" else "key_sent=yes",
                         "compositor=exit(7)" if command == "windows" else "compositor=running"):
                self.assertIn(part, str(caught.exception))

    def test_profile_and_display_do_not_inherit_the_desktop(self):
        from folder_nested import build_env
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
                "HOME": "/not-the-test", "DISPLAY": ":999", "XAUTHORITY": "/not-the-test/xauth",
                "WAYLAND_SOCKET": "9", "WAYLAND_DISPLAY": "wayland-42",
                "XDG_DATA_HOME": "/not-the-test/data", "XDG_CONFIG_DIRS": "/not-the-test/config",
                "DBUS_SESSION_BUS_ADDRESS": "unix:path=/not-the-test/bus",
                "QT_QPA_PLATFORM": "offscreen"}):
            work = Path(tmp).resolve()
            env = build_env(work, work / "bin")
            for name in ("DISPLAY", "XAUTHORITY", "WAYLAND_SOCKET", "WAYLAND_DISPLAY"):
                self.assertNotIn(name, env)
                self.assertNotIn(name, _isolated_env())
            for name in ("HOME", "XDG_CONFIG_HOME", "XDG_CONFIG_DIRS", "XDG_DATA_HOME",
                         "XDG_DATA_DIRS", "XDG_RUNTIME_DIR", "XDG_STATE_HOME", "XDG_CACHE_HOME"):
                self.assertIn(work, Path(env[name]).resolve().parents)
            self.assertEqual(env["DBUS_SESSION_BUS_ADDRESS"], "unix:path=" + str(work / "bus"))
            self.assertEqual(env["QT_QPA_PLATFORM"], "wayland")
            self.assertEqual(env["PATH"], str(work / "bin"))

    def test_manager_requires_exactly_one_home_path_only_in_configured_profile(self):
        from folder_nested import build_env
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            env = build_env(work, work / "bin")
            with self.assertRaises(ValueError):
                configure_manager(work, {**env, "HOME": str(work.parent)}, work)
            check_receipt(work, env, configured=False)
            with self.assertRaises(ValueError):
                check_receipt(work, env)
            delivery = b"1\0" + os.fsencode(env["HOME"]) + b"\0"
            receipt = work / "manager.argv"
            receipt.write_bytes(delivery)
            check_receipt(work, env)
            with self.assertRaises(ValueError):
                check_receipt(work, env, configured=False)
            for wrong in (b"", delivery * 2, b"1\0/other\0", b"2\0" + delivery[2:] + b"/other\0"):
                with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                    receipt.write_bytes(wrong)
                    check_receipt(work, env)

    def test_visible_files_window_alone_does_not_prove_the_launch_arguments(self):
        from folder_nested import build_env, check_files_argv
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            env = build_env(work, work / "bin")
            receipt = work / "files.argv"
            args = b"-E\0-s\0-B\0-m\0apps.native\0files\0--\0"
            expected = args + os.fsencode(env["HOME"]) + b"\0"
            with self.assertRaises(ValueError):
                check_files_argv(work, env)
            receipt.write_bytes(expected)
            check_files_argv(work, env)
            for wrong in (b"", args, expected * 2, args + b"/other\0", expected + b"--extra\0"):
                with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                    receipt.write_bytes(wrong)
                    check_files_argv(work, env)

    def test_cannot_accept_a_dirty_baseline_or_a_late_duplicate(self):
        before, after = snapshot(False), snapshot(True)
        self.assertEqual(validate(before, after, deepcopy(after), FILES)["app_id"], FILES)
        with self.assertRaises(ValueError):
            validate(after, after, after, FILES)
        extra = deepcopy(after)
        extra["windows"]["windows"].append(dict(extra["windows"]["windows"][0], id=2))
        extra["status"]["window_count"] = 2
        with self.assertRaises(ValueError):
            validate(before, after, extra, FILES)
        with self.assertRaises(ValueError):
            validate(before, after, before, FILES)

    def test_inconsistent_or_invisible_window_is_not_evidence(self):
        before, after = snapshot(False), snapshot(True)
        for key, bad in (("focused", False), ("focused", 1), ("workspace", 2),
                         ("app_id", "wrong"), ("minimized", True), ("scratchpad", True),
                         ("width", 0), ("height", True)):
            with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                changed = deepcopy(after)
                changed["windows"]["windows"][0][key] = bad
                validate(before, changed, after, FILES)
        for key, bad in (("ok", False), ("backend", "headless"), ("socket", "wayland-20"),
                         ("locked", True), ("window_count", 2), ("focused_app_id", "wrong")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                changed = deepcopy(after)
                changed["status"][key] = bad
                validate(before, after, changed, FILES)

    def test_session_input_revalidates_ownership_and_never_refocuses_a_lost_window(self):
        display = _Display(Mock(poll=Mock(return_value=None)), 19, Path("/test/xauth"))
        compositor = Mock(pid=81, poll=Mock(return_value=None))
        answers = {"search": "23", "getwindowpid": "81", "windowfocus": "",
                   "getwindowfocus": "23", "key": ""}
        with patch.object(display, "_run", side_effect=lambda cmd, *args: answers[cmd]) as run:
            display.session_key(compositor, "prompt")
            for name, changed in (("getwindowfocus", "24"), ("getwindowpid", "82"),
                                  ("search", "23\n24")):
                with patch.dict(answers, {name: changed}), self.assertRaises(RuntimeError):
                    display.session_key(compositor, "emergency")
            self.assertEqual([c.args for c in run.call_args_list if c.args[0] == "key"],
                             [("key", "Super_L+Shift_L+e")])
            self.assertEqual(sum(c.args[0] == "windowfocus" for c in run.call_args_list), 1)

    @patch("folder_nested_input.subprocess.run", side_effect=AssertionError("unexpected process"))
    def test_one_chord_only_on_a_fresh_matching_display(self, unused):
        for windows, pid, focus, poll, valid in (
                ("23", "81", "23", [None, None], True),
                ("23\n24", "81", "23", [None], False),
                ("23", "90", "23", [None], False),
                ("23", "81", "24", [None], False),
                ("23", "81", "23", [1], False),
                ("23", "81", "23", [None, 1], False)):
            with self.subTest(windows=windows, pid=pid, focus=focus, poll=poll):
                compositor = Mock(pid=81, poll=Mock(side_effect=poll))
                server = Mock(poll=Mock(return_value=None))
                display = _Display(server, 19, Path("/test/xauth"))
                replies = {"search": windows, "getwindowpid": pid, "windowfocus": "",
                           "getwindowfocus": focus, "key": ""}
                with patch.object(display, "_run", side_effect=lambda cmd, *args: replies[cmd]) as run:
                    if valid:
                        display.send_super_e(compositor)
                        with self.assertRaises(RuntimeError):
                            display.send_super_e(compositor)
                    else:
                        with self.assertRaises(RuntimeError):
                            display.send_super_e(compositor)
                    keys = [c.args for c in run.call_args_list if c.args[0] == "key"]
                    self.assertEqual(keys, [("key", "Super_L+e")] if valid else [])


if __name__ == "__main__":
    unittest.main()
