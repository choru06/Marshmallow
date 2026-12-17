# SPDX-License-Identifier: MIT
"""Local controls for the disposable login. No display, bus or fault injection."""
from contextlib import ExitStack, redirect_stdout
import io
import os
from pathlib import Path
import select
import shlex
import subprocess
import sys
import tempfile
import traceback
import unittest
from unittest.mock import Mock, patch

import recovery_login as login


class LoginSafety(unittest.TestCase):
    def test_focus_trace_reports_only_private_complete_target_kinds(self):
        # tracing_subscriber format for non-terminal compositor stderr.
        header = b"2026-12-17T04:44:03.038024Z DEBUG marshmallow_compositor::shell: keyboard focus target="
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "login.log"
            session = login._Login(None, Path(tmp), {}, None, None)
            log.write_bytes(b"private child text " + header + b"Some(Lock(secret))\n"
                            + header + b"Some(Window(WlSurface { id: private }))\n"
                            + header.replace(b"::shell", b"::other") + b"None\n"
                            + header + b"Some(Layer(private))\n"
                            + header + b"None\n"
                            + header + b"Some(Lock(private))")
            self.assertEqual(session.focus_trace(), ("window", "layer", "none"))
            with log.open("ab") as stream:
                stream.write(b"\n")
            self.assertEqual(session.focus_trace(), ("window", "layer", "none", "lock"))
            with patch.object(login, "_MAX_LOG_BYTES", 16), self.assertRaisesRegex(RuntimeError, "limit"):
                session.focus_trace()
            session.display = Mock()
            with self.assertRaisesRegex(RuntimeError, "headless"):
                session.focus_trace()

    def test_snapshot_relays_only_the_exact_retry_acknowledgment(self):
        session = login._Login(None, None, {"MARSHMALLOW_COMPOSITOR_BIN": "/private/staged"}, None, None)
        notice = b"marshmallow-compositor msg: outputs reset before response; retrying once"
        for stderr, emitted in (
            (notice + b"\nother private stderr", notice.decode() + "\n"),
            (b" " + notice + b"\n" + notice + b" partial\n", ""),
            (notice.replace(b"outputs", b"status") + b"\n", ""),
            ((notice + b"\n") * 2, ""),
            (notice, ""),
        ):
            with self.subTest(emitted=bool(emitted)), patch.object(login.subprocess, "run") as run:
                run.return_value = subprocess.CompletedProcess([], 0, b'{"ok":true}', stderr)
                with redirect_stdout(io.StringIO()) as capture:
                    self.assertEqual(session.msg("outputs"), {"ok": True})
                run.assert_called_once()  # no Python-level retries
                self.assertEqual(run.call_args.args[0], ["/private/staged", "msg", "--socket", "mm-recovery", "outputs"])
                self.assertIs(run.call_args.kwargs["capture_output"], True)
                self.assertEqual(capture.getvalue(), emitted)

    def test_snapshot_failure_never_discloses_args_or_partial_output(self):
        session = login._Login(None, None, {"MARSHMALLOW_COMPOSITOR_BIN": "/private/staged"}, None, None)
        fixtures = (
            (subprocess.CompletedProcess([], 1, b"private partial stdout", b"private stderr"), "observation failed"),
            (subprocess.CompletedProcess([], 0, b"non-json private stdout", b""), "invalid private"),
            (subprocess.CompletedProcess([], 0, b"[1]", b""), "invalid private"),
            (subprocess.TimeoutExpired(["/private/staged"], 5, output=b"private partial"), "timed out"),
            (OSError("private path"), "could not start"),
        )
        for result, reason in fixtures:
            with self.subTest(reason=reason), patch.object(login.subprocess, "run") as run, \
                    redirect_stdout(io.StringIO()) as capture:
                if isinstance(result, Exception):
                    run.side_effect = result
                else:
                    run.return_value = result
                with self.assertRaisesRegex(RuntimeError, reason) as caught:
                    try:
                        session.msg("outputs")
                    except RuntimeError:
                        diagnostic = traceback.format_exc()
                        raise
                self.assertTrue(caught.exception.__suppress_context__ or not caught.exception.__context__)
                self.assertNotIn("/private/staged", diagnostic)
                self.assertNotIn("private partial", diagnostic)
                self.assertNotIn("private stderr", diagnostic)
                self.assertEqual(capture.getvalue(), "")
                run.assert_called_once()

    @patch("recovery_login.subprocess.run")
    def test_snapshot_observer_does_not_accept_a_write(self, run):
        session = login._Login(None, None, {}, None, None)
        for command in ("action quit", "reload", "stats reset", "output", "windows\noutputs"):
            with self.subTest(command=command), self.assertRaisesRegex(ValueError, "read-only"):
                session.msg(command)
        run.assert_not_called()

    def test_native_plan_but_never_native_output_or_host_activation(self):
        with tempfile.TemporaryDirectory(prefix="mm login '") as tmp:
            work = Path(tmp).resolve()
            paths = dict.fromkeys(("qs", "sh", "gio", "busctl", "marshmallow-compositor",
                                   "marshmallow-daemon"), Path("/usr/bin/true"))
            paths["sh"] = Path("/bin/sh")
            with patch.dict(os.environ, {"WAYLAND_DISPLAY": "parent", "DISPLAY": ":1",
                                         "MARSHMALLOW_SESSION_CONTROL": "/not-ours"}):
                env, config, shell = login.prepare(work, paths, False)
            for key in ("DISPLAY", "WAYLAND_DISPLAY", "WAYLAND_SOCKET", "MARSHMALLOW_SESSION_CONTROL",
                        "MARSHMALLOW_PROFILE_SHORTCUTS"):
                self.assertNotIn(key, env)
            login._tools(work)
            for display, backend in ((None, "headless"), (Mock(environment={"DISPLAY": ":222"}), "winit")):
                args = login._command(work, env, config, shell, display)
                self.assertIn("--managed", args)
                self.assertEqual(args[args.index("--backend")+1], backend)
                self.assertEqual(shlex.split(args[args.index("--spawn")+1]),
                                 ["exec", "sh", str(shell.parent / "standalone/start.sh"), "--run"])
                self.assertTrue(set(args).isdisjoint({"--native", "--native-output", "--input-auto",
                                                      "--render-node", "systemctl", "--xwayland-satellite"}))

    def test_child_requires_owned_parent_executable_arguments_and_runtime(self):
        # Only our own stdin-bound process, naturally exiting on EOF.
        args = ["-B", "-c", 'import sys; print("ready", flush=True); sys.stdin.read()']
        env = {"XDG_RUNTIME_DIR": "/private"}
        with ExitStack() as stack:
            child = stack.enter_context(subprocess.Popen([sys.executable, *args], env=env,
                                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE))
            self.assertTrue(select.select([child.stdout], [], [], 4)[0], "child did not start")
            self.assertEqual(child.stdout.readline(), b"ready\n")
            # Feed only our known child even when task/*/children is absent
            # (some sandboxes). PPid, argv, exe, runtime and pidfd are real.
            stack.enter_context(patch.object(login, "_children", return_value=[child.pid]))
            session = login._Login(stack, None, env, None, None)
            parent = Mock(pid=os.getpid(), poll=Mock(return_value=None))
            self.assertIsNone(session._pin(parent, "/bin/sh", args))
            self.assertIsNone(session._pin(parent, sys.executable, [*args, "other"]))
            env["XDG_RUNTIME_DIR"] = "/other"
            self.assertIsNone(session._pin(parent, sys.executable, args))
            env["XDG_RUNTIME_DIR"] = "/private"
            actual = session._pin(parent, sys.executable, args)
            self.assertEqual(actual.pid, child.pid)
            self.assertIsNone(actual.poll())
            self.assertIsNone(session._pin(child, sys.executable, args))
            child.communicate(timeout=4)
            self.assertIsNotNone(actual.poll())

    def test_guard_teardown_holds_all_later_daemon_handles(self):
        with ExitStack() as stack:
            session = login._Login(stack, None, {}, None, None)
            guard, daemon = Mock(), Mock()
            session.guard = guard
            stack.callback(session._stop_guard)
            session.daemons.add(daemon)
            for child in (guard, daemon):
                child.poll.return_value = 1
                session.handles.callback(child.poll.assert_called_once_with)

    @patch("signal.pidfd_send_signal")
    def test_faults_reject_stale_replaced_and_non_target_children(self, send):
        session = login._Login(None, None, {}, None, None)
        session.check = Mock()
        pinned = Mock(pid=123, poll=Mock(return_value=None))
        session.find = Mock(return_value=pinned)
        for role in ("compositor", "guard", "fallback", "arbitrary"):
            with self.assertRaises(ValueError):
                session.crash(role, pinned)
        with self.assertRaises(RuntimeError):
            session.crash("shell", Mock(pid=123, poll=Mock(return_value=None)))
        pinned.poll.return_value = 1
        with self.assertRaises(RuntimeError):
            session.crash("daemon", pinned)
        session.check.side_effect = RuntimeError("login changed")
        with self.assertRaisesRegex(RuntimeError, "login changed"):
            session.crash("daemon", pinned)
        send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
