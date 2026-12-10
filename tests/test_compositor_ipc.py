#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "compositor_ipc", ROOT / "companion-shell/standalone/compositor_ipc.py"
)
ipc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ipc)

BIN = "/usr/bin/marshmallow-compositor"


def completed(stdout=b"", stderr=b"", code=0):
    return subprocess.CompletedProcess([], code, stdout, stderr)


def run_with(result):
    return patch.object(ipc, "_capture", return_value=result)


@contextlib.contextmanager
def fake_bin():
    with patch.object(ipc, "find_compositor_bin", return_value=BIN):
        yield


class FindBinaryTests(unittest.TestCase):
    def test_env_override_wins_then_path_then_local(self):
        with patch.dict(ipc.os.environ, {"MARSHMALLOW_COMPOSITOR": "/x/mc"}), \
             patch.object(ipc.os.path, "isfile", return_value=True), \
             patch.object(ipc.os, "access", return_value=True):
            self.assertEqual(ipc.find_compositor_bin(), "/x/mc")
        with patch.dict(ipc.os.environ, {}, clear=True), \
             patch.object(ipc.shutil, "which", return_value="/p/mc"):
            self.assertEqual(ipc.find_compositor_bin(), "/p/mc")
        with patch.dict(ipc.os.environ, {"HOME": "/h"}, clear=True), \
             patch.object(ipc.shutil, "which", return_value=None), \
             patch.object(ipc.os.path, "expanduser", return_value="/h"), \
             patch.object(ipc.os.path, "isfile", return_value=True), \
             patch.object(ipc.os, "access", return_value=True):
            self.assertEqual(ipc.find_compositor_bin(), "/h/.local/bin/marshmallow-compositor")

    def test_missing_binary_is_reported_not_raised(self):
        with patch.object(ipc, "find_compositor_bin", return_value=None):
            reply = ipc.status()
        self.assertFalse(reply["ok"])
        self.assertIn("not found", reply["error"])


class QueryTests(unittest.TestCase):
    def test_parses_json_and_builds_argv(self):
        with fake_bin(), run_with(completed(b'{"ok":true,"workspace":2}\n')) as run:
            reply = ipc.status()
        self.assertEqual(reply, {"ok": True, "workspace": 2})
        self.assertEqual(run.call_args.args[0], [BIN, "msg", "status"])

    def test_socket_is_forwarded_before_the_command(self):
        with fake_bin(), run_with(completed(b'{"ok":true}')) as run:
            ipc.query(["action", "workspace-2"], socket="wayland-9", timeout=1.5)
        self.assertEqual(
            run.call_args.args[0], [BIN, "msg", "--socket", "wayland-9", "action", "workspace-2"]
        )
        self.assertEqual(run.call_args.kwargs["timeout"], 1.5)

    def test_convenience_functions_map_to_commands(self):
        cases = [
            (ipc.status, [], ["status"]),
            (ipc.outputs, [], ["outputs"]),
            (ipc.windows, [], ["windows"]),
            (ipc.workspaces, [], ["workspaces"]),
            (ipc.reload, [], ["reload"]),
            (ipc.action, ["focus-next"], ["action", "focus-next"]),
        ]
        for func, args, expected in cases:
            with fake_bin(), run_with(completed(b'{"ok":true}')) as run:
                func(*args)
            self.assertEqual(run.call_args.args[0], [BIN, "msg", *expected])

    def test_errors_are_returned_as_dicts(self):
        with fake_bin():
            with run_with(completed(b"", b"msg: could not connect\n", 1)):
                self.assertEqual(
                    ipc.status(), {"ok": False, "error": "msg: could not connect"}
                )
            with run_with(completed(b"", b"", 3)):
                self.assertEqual(ipc.status()["error"], "exit status 3")
            with run_with(completed(b"not json")):
                self.assertIn("invalid JSON", ipc.status()["error"])
            with run_with(completed(b"[1,2]")):
                self.assertFalse(ipc.status()["ok"])
            with run_with(completed(b"\xff\xfe")):
                self.assertFalse(ipc.status()["ok"])
            with patch.object(ipc, "_capture", side_effect=OSError("boom")):
                self.assertIn("boom", ipc.status()["error"])

    def test_timeout_is_reported(self):
        timeout = subprocess.TimeoutExpired(["x"], 2.0)
        with fake_bin(), patch.object(ipc, "_capture", side_effect=timeout):
            reply = ipc.status(timeout=2.0)
        self.assertEqual(reply, {"ok": False, "error": "timed out after 2s"})

    def test_oversized_reply_and_long_errors_are_bounded(self):
        big = b" " * (ipc.MAX_OUTPUT_BYTES + 10)
        with fake_bin():
            with run_with(completed(big)):
                self.assertEqual(ipc.status()["error"], "reply too large")
            with run_with(completed(b"", b"x" * 5000, 1)):
                self.assertLessEqual(len(ipc.status()["error"]), ipc.MAX_ERROR_CHARS)

    def test_rejects_malformed_commands_without_running(self):
        with fake_bin(), patch.object(ipc, "_capture") as run:
            for bad in ([], "status", ["status", 1]):
                self.assertFalse(ipc.query(bad)["ok"])
        run.assert_not_called()


class CliTests(unittest.TestCase):
    def run_main(self, argv, reply):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(ipc, "query", return_value=reply) as query, \
             contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ipc.main(argv)
        return code, out.getvalue(), err.getvalue(), query

    def test_success_prints_json_and_exits_zero(self):
        code, out, _, query = self.run_main(["status"], {"ok": True, "workspace": 1})
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), {"ok": True, "workspace": 1})
        query.assert_called_once_with(["status"], socket=None)

    def test_failure_exits_one(self):
        code, out, _, _ = self.run_main(["windows"], {"ok": False, "error": "nope"})
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out)["error"], "nope")

    def test_action_and_socket_arguments(self):
        code, _, _, query = self.run_main(
            ["--socket", "wayland-1", "action", "workspace-3"], {"ok": True}
        )
        self.assertEqual(code, 0)
        query.assert_called_once_with(["action", "workspace-3"], socket="wayland-1")

    def test_usage_errors_exit_two(self):
        for argv in ([], ["bogus"], ["action"], ["status", "extra"], ["--socket"]):
            code, out, err, query = self.run_main(argv, {"ok": True})
            self.assertEqual(code, 2, argv)
            self.assertIn("usage:", err)
            self.assertEqual(out, "")
            query.assert_not_called()


class IPCBoundsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.program = self.root / 'compositor'
        self.pidfile = self.root / 'pid'

    def run_child(self, body, timeout=2):
        self.program.write_text('#!' + sys.executable + '\nimport os, time\n'
                                + f'open({str(self.pidfile)!r}, "w").write(str(os.getpid()))\n' + body)
        self.program.chmod(0o700)
        before = len(os.listdir('/proc/self/fd'))
        with patch.object(ipc, 'find_compositor_bin', return_value=str(self.program)):
            result = ipc.status(timeout=timeout)
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)
        self.assertFalse(Path('/proc').joinpath(self.pidfile.read_text()).exists())
        return result

    def test_stdout_is_rejected_before_child_finishes(self):
        # A finite burst above the limit, followed by a long wait. The old
        # implementation buffers the reply and returns a timeout instead.
        reply = self.run_child(f'os.write(1, b"x" * {ipc.MAX_OUTPUT_BYTES + 1})\ntime.sleep(10)\n')
        self.assertEqual(reply, {'ok': False, 'error': 'reply too large'})

    def test_stderr_is_bounded_before_child_finishes(self):
        reply = self.run_child(f'os.write(2, b"x" * {ipc.MAX_OUTPUT_BYTES + 1})\ntime.sleep(10)\n')
        self.assertEqual(reply, {'ok': False, 'error': 'error output too large'})

    def test_nested_json_is_a_recoverable_error(self):
        reply = self.run_child('os.write(1, b\'{"ok":true,"nested":\' + b"[" * 2000 + b"0" + b"]" * 2000 + b"}")\n')
        self.assertFalse(reply['ok'])
        self.assertIn('invalid JSON', reply['error'])

    def test_both_pipes_and_exact_stdout_boundary(self):
        prefix = b'{"ok":true}'
        reply = self.run_child(f'os.write(2, b"x" * {ipc.MAX_OUTPUT_BYTES})\n'
                               f'os.write(1, {prefix!r} + b" " * {ipc.MAX_OUTPUT_BYTES-len(prefix)})\n')
        self.assertEqual(reply, {'ok': True})

    def test_non_json_numbers_and_unpaired_surrogates_are_rejected(self):
        for raw in (b'{"ok":true,"value":NaN}', b'{"ok":true,"value":Infinity}',
                    b'{"ok":true,"value":-Infinity}', b'{"ok":true,"value":1e9999}',
                    b'{"ok":true,"value":"\\ud800"}', b'{"ok":true,"\\udfff":1}'):
            with self.subTest(raw=raw):
                result = self.run_child(f'os.write(1, {raw!r})\n')
                self.assertFalse(result['ok'])
                self.assertIn('invalid JSON', result['error'])

    def test_escaped_quotes_braces_and_surrogate_pairs_remain_valid(self):
        label = '"\\' + '[{' * 100 + '😀'
        raw = json.dumps({'ok': True, 'value': label, 'ratio': 1.25}).encode('ascii')
        result = self.run_child(f'os.write(1, {raw!r})\n')
        self.assertEqual(result, {'ok': True, 'value': label, 'ratio': 1.25})

    def test_suspend_during_pipe_wait_expires_response(self):
        # Advance only the boot-time clock: CLOCK_MONOTONIC excludes suspend.
        actual_clock = time.clock_gettime
        actual_select = ipc.selectors.DefaultSelector.select
        offset = 0

        def clock(clock_id):
            return actual_clock(clock_id) + (offset if clock_id == time.CLOCK_BOOTTIME else 0)

        def select(selector, timeout=None):
            nonlocal offset
            ready = actual_select(selector, timeout)
            if ready:
                offset = 60
            return ready

        with patch.object(ipc.time, 'clock_gettime', side_effect=clock), \
             patch.object(ipc.selectors.DefaultSelector, 'select', select):
            reply = self.run_child("os.write(1, b'{\"ok\":true}')\n")
        self.assertEqual(reply, {'ok': False, 'error': 'timed out after 2s'})

    def test_suspend_after_eof_before_exit_expires_response(self):
        actual_clock = time.clock_gettime
        actual_wait = ipc.subprocess.Popen.wait
        offset = 0

        def clock(clock_id):
            return actual_clock(clock_id) + (offset if clock_id == time.CLOCK_BOOTTIME else 0)

        def wait(process, *args, **kwargs):
            nonlocal offset
            code = actual_wait(process, *args, **kwargs)
            offset = 60
            return code

        with patch.object(ipc.time, 'clock_gettime', side_effect=clock), \
             patch.object(ipc.subprocess.Popen, 'wait', wait):
            reply = self.run_child("os.write(1, b'{\"ok\":true}')\nos.close(1)\nos.close(2)\n")
        self.assertEqual(reply, {'ok': False, 'error': 'timed out after 2s'})

    def test_closed_pipes_do_not_disable_deadline(self):
        reply = self.run_child('os.close(1)\nos.close(2)\ntime.sleep(10)\n', timeout=1)
        self.assertEqual(reply, {'ok': False, 'error': 'timed out after 1s'})


if __name__ == "__main__":
    unittest.main()
