#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
import contextlib
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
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
    return patch.object(ipc, "_bounded_run", return_value=result)


@contextlib.contextmanager
def fake_bin():
    with patch.object(ipc, "find_compositor_bin", return_value=BIN):
        yield


class FindBinaryTests(unittest.TestCase):
    def test_env_override_wins_then_path_then_local(self):
        with patch.dict(ipc.os.environ, {"MARSHMALLOW_COMPOSITOR": "/x/mc"}, clear=True), \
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
            with patch.object(ipc, "_bounded_run", side_effect=OSError("boom")):
                self.assertIn("boom", ipc.status()["error"])

    def test_timeout_is_reported(self):
        timeout = subprocess.TimeoutExpired(["x"], 2.0)
        with fake_bin(), patch.object(ipc, "_bounded_run", side_effect=timeout):
            reply = ipc.status(timeout=2.0)
        self.assertEqual(reply, {"ok": False, "error": "timed out after 2s"})

    def test_oversized_reply_and_long_errors_are_bounded(self):
        big = b" " * (ipc.MAX_OUTPUT_BYTES + 10)
        with fake_bin():
            with run_with(completed(big)):
                self.assertEqual(ipc.status()["error"], "reply too large")
            with run_with(completed(b"", b"x" * 5000, 1)):
                self.assertLessEqual(len(ipc.status()["error"]), ipc.MAX_ERROR_CHARS)

    def test_rejects_nonfinite_or_invalid_timeout_without_running(self):
        with fake_bin(), patch.object(ipc, "_bounded_run") as run:
            for bad in (None, True, -1, float("inf"), float("nan"), "2", 10**400):
                self.assertEqual(ipc.status(timeout=bad), {"ok": False, "error": "invalid timeout"})
        run.assert_not_called()

    def test_rejects_malformed_commands_without_running(self):
        with fake_bin(), patch.object(ipc, "_bounded_run") as run:
            for bad in ([], "status", ["status", 1]):
                self.assertFalse(ipc.query(bad)["ok"])
        run.assert_not_called()


class RealProcessTests(unittest.TestCase):
    def query_script(self, script, timeout=2.0):
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder) / "compositor-fixture"
            binary.write_text(f"#!{sys.executable}\n" + script, encoding="utf-8")
            binary.chmod(0o700)
            real_popen = subprocess.Popen
            children = []

            def capture(*args, **kwargs):
                child = real_popen(*args, **kwargs)
                children.append(child)
                return child

            with patch.object(ipc, "find_compositor_bin", return_value=str(binary)), \
                    patch.object(ipc.subprocess, "Popen", side_effect=capture):
                reply = ipc.status(timeout=timeout)
            self.assertEqual(len(children), 1)
            self.assertIsNotNone(children[0].poll(), "owned child must be reaped")
            return reply

    def test_large_stdout_stops_before_the_child_exits(self):
        script = (f"import os,time\nos.write(1, b'x' * {ipc.MAX_OUTPUT_BYTES + 1})\n"
                  "time.sleep(10)\n")
        self.assertEqual(self.query_script(script, 2), {"ok": False, "error": "reply too large"})

    def test_large_stderr_is_also_bounded_while_running(self):
        script = (f"import os,time\nos.write(2, b'x' * {ipc.MAX_OUTPUT_BYTES + 1})\n"
                  "time.sleep(10)\n")
        self.assertEqual(self.query_script(script, 2), {"ok": False, "error": "error output too large"})

    def test_both_pipes_are_drained_to_exact_limits(self):
        script = (f"import sys\nn={ipc.MAX_OUTPUT_BYTES}\n"
                  "sys.stderr.buffer.write(b'x' * n)\nsys.stderr.flush()\n"
                  "reply=b'{\"ok\":true}'\n"
                  "sys.stdout.buffer.write(reply + b' ' * (n-len(reply)))\n")
        self.assertEqual(self.query_script(script), {"ok": True})

    def test_eof_does_not_remove_the_execution_deadline(self):
        script = "import os,time\nos.close(1)\nos.close(2)\ntime.sleep(10)\n"
        self.assertEqual(self.query_script(script, 0.2), {"ok": False, "error": "timed out after 0.2s"})

    def test_partial_output_does_not_extend_deadline(self):
        script = "import os,time\nfor _ in range(200):\n os.write(1,b' ')\n time.sleep(0.025)\n"
        self.assertEqual(self.query_script(script, 0.2), {"ok": False, "error": "timed out after 0.2s"})

    def test_real_failure_preserves_stderr(self):
        script = "import sys\nprint('msg: could not connect',file=sys.stderr)\nsys.exit(3)\n"
        self.assertEqual(self.query_script(script), {"ok": False, "error": "msg: could not connect"})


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


if __name__ == "__main__":
    unittest.main()
