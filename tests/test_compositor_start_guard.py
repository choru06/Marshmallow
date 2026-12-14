#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Native compositor start-failure recovery: safe-mode retry, failure record, kept logs and notices."""
import importlib.util
import json
import os
from pathlib import Path
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
STANDALONE = ROOT / "companion-shell" / "standalone"
MODULE = STANDALONE / "compositor_start_guard.py"
spec = importlib.util.spec_from_file_location("compositor_start_guard", MODULE)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)
POSIX = os.name == "posix" and shutil.which("sh") is not None

NATIVE = ["/usr/bin/marshmallow-compositor", "--backend", "headless", "--no-autostart",
          "--native-output", "auto", "auto", "--native-gbm", "--transform", "90",
          "--xwayland-satellite", "--spawn", "sh start.sh --run"]


class FakeClock:
    def __init__(self, wall=1_800_000_000.0):
        self.wall_now = wall
        self.mono_now = 100.0

    def wall(self):
        return self.wall_now

    def monotonic(self):
        return self.mono_now


class PureLogicTests(unittest.TestCase):
    def test_classify_separates_logout_session_end_early_failure_and_crash(self):
        self.assertEqual(guard.classify(0, 2.0, False), "clean")
        self.assertEqual(guard.classify(-signal.SIGTERM, 1.0, False), "stopped")
        self.assertEqual(guard.classify(143, 1.0, False), "stopped")
        self.assertEqual(guard.classify(1, 50.0, True), "stopped")
        self.assertEqual(guard.classify(1, 3.0, False), "early")
        self.assertEqual(guard.classify(-signal.SIGSEGV, guard.EARLY_SECONDS, False), "early")
        self.assertEqual(guard.classify(-signal.SIGSEGV, guard.EARLY_SECONDS + 1, False), "crash")

    def test_status_text_names_signals(self):
        self.assertEqual(guard.describe_status(1), "exit 1")
        self.assertEqual(guard.describe_status(-signal.SIGSEGV), "signal SIGSEGV")
        self.assertEqual(guard.describe_status(128 + signal.SIGABRT), "signal SIGABRT")
        self.assertEqual(guard.exit_status(-signal.SIGSEGV), 128 + signal.SIGSEGV)

    def test_plan_goes_safe_after_consecutive_failures_inside_the_hold(self):
        now = 1_800_000_000.0
        record = guard.empty_record()
        self.assertEqual(guard.plan(record, now), ("normal", None))
        self.assertEqual(guard.plan(record, now, force_safe=True), ("safe", "requested"))
        record["normal_failures"] = [now - 60]
        self.assertEqual(guard.plan(record, now), ("normal", None))
        record["normal_failures"] = [now - 120, now - 60]
        self.assertEqual(guard.plan(record, now), ("safe", "repeated"))
        expired = now + guard.SAFE_HOLD_SECONDS + 1
        self.assertEqual(guard.plan(record, expired), ("normal", None))
        # Timestamps far in the future (clock reset) are stale, not a lock-out.
        record["normal_failures"] = [now + 10 * guard.CLOCK_SKEW] * 2
        self.assertEqual(guard.plan(record, now), ("normal", None))

    def test_safe_command_keeps_spawn_and_transform_and_drops_risky_options(self):
        command = guard.safe_command(NATIVE + ["--config", "/home/u/custom.toml"], Path("/s/safe.toml"))
        self.assertEqual(command[:3], [NATIVE[0], "--config", "/s/safe.toml"])
        self.assertNotIn("--xwayland-satellite", command)
        self.assertNotIn("/home/u/custom.toml", command)
        self.assertNotIn("--native-single-output", command)
        self.assertEqual(command[command.index("--spawn") + 1], "sh start.sh --run")
        self.assertEqual(command[command.index("--transform") + 1], "90")
        self.assertEqual(command.count("--config"), 1)
        single = guard.safe_command(NATIVE, Path("/s/safe.toml"), single_output=True)
        self.assertEqual(single.count("--native-single-output"), 1)
        # A --spawn value that looks like an option is still the spawn command.
        odd = guard.safe_command([NATIVE[0], "--spawn", "--xwayland-satellite"], Path("/s"))
        self.assertEqual(odd[-2:], ["--spawn", "--xwayland-satellite"])

    def test_single_output_support_is_read_from_help(self):
        class Result:
            def __init__(self, stdout):
                self.stdout = stdout

        self.assertTrue(guard.offers_single_output("c", run=lambda *a, **k: Result("  --native-single-output  x")))
        self.assertFalse(guard.offers_single_output("c", run=lambda *a, **k: Result("--native-gbm")))

        def missing(*_args, **_kwargs):
            raise FileNotFoundError

        self.assertFalse(guard.offers_single_output("c", run=missing))

    def test_damaged_records_start_fresh(self):
        for raw in (b"", b"{", b"[]", b'{"version": 2}', b'{"version": 1, "normal_failures": "x"}',
                    b'{"version": 1, "normal_failures": [-1], "pending": {"mode": "x"}}',
                    b"[" * 2000 + b"]" * 2000, b"\xff\xfe"):
            with self.subTest(raw=raw):
                record = guard.decode_record(raw)
                self.assertEqual(record["pending"], None)
                self.assertEqual(record["normal_failures"], [])
        record = guard.decode_record(json.dumps({
            "version": 1, "normal_failures": [5, 1, 2, 3, 4],
            "pending": {"mode": "safe", "kind": "both", "status": "exit 1", "seconds": 1, "at": 9,
                        "log": "relative.log"}}).encode())
        self.assertEqual(record["normal_failures"], [3.0, 4.0, 5.0])
        self.assertEqual(record["pending"]["log"], None)

    def test_notice_text(self):
        failure = {"mode": "normal", "kind": "early", "status": "signal SIGSEGV", "seconds": 1.0,
                   "at": 1_800_000_000.0, "log": "/s/compositor.failed-normal.log"}
        summary, body = guard.notice(None, None, failure)
        self.assertEqual(summary, "안전 모드로 시작했어요")
        self.assertIn("signal SIGSEGV", body)
        self.assertIn("/s/compositor.failed-normal.log", body)
        self.assertIn("--reset-recovery", body)
        summary, body = guard.notice(None, "repeated", None)
        self.assertIn("안전 모드", summary)
        self.assertIn("하루", body)
        summary, body = guard.notice(None, "requested", None)
        self.assertNotIn("--reset-recovery", body)
        summary, body = guard.notice(dict(failure, kind="both", mode="safe"), None, None)
        self.assertEqual(summary, "지난번 Marshmallow 세션에 문제가 있었어요")
        self.assertIn("안전 모드로도", body)
        summary, body = guard.notice(dict(failure, kind="crash"), None, None)
        self.assertIn("갑자기 끝났어요", body)
        self.assertIsNone(guard.notice(None, None, None))

    def test_laptop_rollback_hint(self):
        hint = "TTY에서 laptop.py rollback"
        failure = {"mode": "normal", "kind": "early", "status": "exit 1", "seconds": 1.0,
                   "at": 1_800_000_000.0, "log": None}
        self.assertIn(hint, guard.notice(None, None, failure, hint)[1])
        self.assertIn(hint, guard.notice(None, "repeated", None, hint)[1])
        self.assertIn(hint, guard.notice(dict(failure, kind="both", mode="safe"), None, None, hint)[1])
        self.assertNotIn(hint, guard.notice(None, "requested", None, hint)[1])
        self.assertNotIn(hint, guard.notice(dict(failure, kind="crash"), None, None, hint)[1])
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp) / "marshmallow-laptop/marshmallow-standalone"
            module = base / "0.1.0/companion-shell/standalone/compositor_start_guard.py"
            module.parent.mkdir(parents=True)
            module.touch()
            (base / "0.1.0/laptop.py").touch()
            # Only a laptop install that kept an update checkpoint offers the command.
            self.assertIsNone(guard.laptop_rollback_hint(module))
            (base / ".0.1.0.rollback-checkpoint").mkdir()
            line = guard.laptop_rollback_hint(module)
            self.assertIn(str(base / "0.1.0/laptop.py") + " rollback", line)
            self.assertIn("TTY", line)
            other = Path(temp) / "other/marshmallow-standalone/0.1.0/companion-shell/standalone/guard.py"
            other.parent.mkdir(parents=True)
            (other.parents[2] / "laptop.py").touch()
            (other.parents[3] / ".0.1.0.rollback-checkpoint").mkdir()
            self.assertIsNone(guard.laptop_rollback_hint(other))

    def test_notice_waits_for_the_shell_notification_service(self):
        calls = []
        replies = iter(["b false", "b true", ""])

        class Result:
            def __init__(self, stdout):
                self.returncode = 0
                self.stdout = stdout

        def run(argv, **_kwargs):
            calls.append(argv)
            return Result(next(replies))

        clock = iter(range(100))
        self.assertTrue(guard.post_notice(("요약", "본문"), run=run, sleep=lambda _s: None,
                                          clock=lambda: next(clock)))
        self.assertEqual([call[-2:] for call in calls[:2]], [["s", guard.NOTIFICATIONS]] * 2)
        self.assertIn("Notify", calls[2])
        self.assertIn("요약", calls[2])
        self.assertIn("본문", calls[2])
        self.assertNotIn("StartServiceByName", sum(calls, []))

        def no_busctl(*_args, **_kwargs):
            raise FileNotFoundError

        self.assertFalse(guard.post_notice(("a", "b"), run=no_busctl))


class LauncherTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="mm-start-guard-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = guard.Store(self.root / "state" / "marshmallow")
        self.log = self.root / "state" / "marshmallow" / "compositor.log"
        self.clock = FakeClock()
        self.notices = []
        self.calls = []
        self.outcomes = []

    def fake_child(self, command, env, log_fd):
        code, seconds, interrupted = self.outcomes.pop(0)
        self.calls.append((command, env))
        os.write(log_fd, ("run %d\n" % len(self.calls)).encode())
        self.clock.mono_now += seconds
        self.clock.wall_now += seconds
        return code, interrupted

    def login(self, *outcomes, force_safe=False):
        self.outcomes = list(outcomes)
        self.calls = []
        launcher = guard.Launcher(self.store, str(self.log), {"PATH": "/usr/bin"},
                                  run_child=self.fake_child, wall=self.clock.wall,
                                  monotonic=self.clock.monotonic, notifier=self.notices.append,
                                  single_output=lambda _compositor: False)
        code = launcher.run(list(NATIVE), force_safe=force_safe)
        self.assertEqual(self.outcomes, [], "every planned start ran")
        self.clock.wall_now += 600
        return code

    def record(self):
        return self.store.load()

    def test_early_failure_retries_in_safe_mode_and_keeps_the_log(self):
        self.assertEqual(self.login((1, 2.0, False), (0, 3600.0, False)), 0)
        (normal, normal_env), (safe, safe_env) = self.calls
        self.assertEqual(normal, NATIVE)
        self.assertNotIn("MARSHMALLOW_SOFTWARE_CURSOR", normal_env)
        self.assertEqual(safe[1:3], ["--config", str(self.store.directory / "safe-mode.toml")])
        self.assertNotIn("--xwayland-satellite", safe)
        self.assertEqual(safe_env["MARSHMALLOW_SOFTWARE_CURSOR"], "1")
        self.assertEqual(safe_env["MARSHMALLOW_SESSION_SAFE_MODE"], "1")
        self.assertIn("built-in defaults", (self.store.directory / "safe-mode.toml").read_text())
        kept = self.store.directory / "compositor.failed-normal.log"
        self.assertEqual(kept.read_text(), "run 1\n")
        self.assertEqual(self.log.read_text(), "run 2\n")
        self.assertEqual(Path(str(self.log) + ".prev").read_text(), "run 1\n")
        self.assertEqual(oct(kept.stat().st_mode & 0o777), "0o600")
        self.assertEqual(len(self.record()["normal_failures"]), 1)
        self.assertEqual(self.record()["pending"], None)
        (summary, body), = self.notices
        self.assertEqual(summary, "안전 모드로 시작했어요")
        self.assertIn(str(kept), body)
        self.assertIn("exit 1", body)

    def test_one_failure_tries_normal_again_and_success_clears_it(self):
        self.login((1, 2.0, False), (0, 3600.0, False))
        self.notices.clear()
        self.assertEqual(self.login((0, 3600.0, False)), 0)
        self.assertEqual(self.calls[0][0], NATIVE)
        self.assertEqual(self.record()["normal_failures"], [])
        self.assertEqual(self.notices, [])

    def test_repeated_failures_go_straight_to_safe_mode_until_the_hold_ends(self):
        for _ in range(guard.SAFE_AFTER):
            self.login((1, 1.0, False), (0, 3600.0, False))
        self.notices.clear()
        self.login((0, 3600.0, False))
        self.assertIn("--config", self.calls[0][0])
        self.assertEqual(self.notices[0][0], "이번에도 안전 모드로 시작했어요")
        self.clock.wall_now += guard.SAFE_HOLD_SECONDS
        self.login((0, 3600.0, False))
        self.assertEqual(self.calls[0][0], NATIVE)
        self.assertEqual(self.record()["normal_failures"], [])

    def test_safe_failure_returns_to_the_greeter_and_the_next_login_explains(self):
        code = self.login((1, 1.0, False), (-signal.SIGABRT, 1.0, False))
        self.assertEqual(code, -signal.SIGABRT)
        pending = self.record()["pending"]
        self.assertEqual((pending["mode"], pending["kind"], pending["status"]), ("safe", "both", "signal SIGABRT"))
        self.assertEqual(pending["log"], str(self.store.directory / "compositor.failed-safe.log"))
        self.assertTrue((self.store.directory / "compositor.failed-normal.log").is_file())
        self.notices.clear()
        self.assertEqual(self.login((0, 3600.0, False)), 0)
        self.assertEqual(self.calls[0][0], NATIVE)
        (summary, body), = self.notices
        self.assertIn("안전 모드로도", body)
        self.assertIn("compositor.failed-safe.log", body)
        self.assertEqual(self.record()["pending"], None)

    def test_late_crash_is_reported_once_but_does_not_force_safe_mode(self):
        self.assertEqual(self.login((-signal.SIGSEGV, 900.0, False)), -signal.SIGSEGV)
        self.assertEqual(len(self.calls), 1, "a late crash is not retried in the same login")
        self.assertEqual(self.record()["pending"]["kind"], "crash")
        self.assertEqual(self.record()["normal_failures"], [])
        self.login((0, 3600.0, False))
        self.assertIn("갑자기 끝났어요", self.notices[-1][1])
        self.notices.clear()
        self.login((0, 3600.0, False))
        self.assertEqual(self.notices, [])

    def test_session_end_and_logout_are_not_failures(self):
        self.login((-signal.SIGTERM, 1.0, False))
        self.login((1, 1.0, True))
        self.login((0, 1.0, False))
        self.assertEqual(self.record(), guard.empty_record())
        self.assertFalse((self.store.directory / "compositor.failed-normal.log").exists())
        self.assertEqual(self.notices, [])

    def test_requested_safe_mode_does_not_count_as_a_failure(self):
        self.login((0, 3600.0, False), force_safe=True)
        self.assertIn("--config", self.calls[0][0])
        self.assertEqual(self.record()["normal_failures"], [])
        self.assertEqual(self.notices[0][0], "안전 모드로 시작했어요")

    def test_unwritable_record_still_starts_the_compositor(self):
        self.store.directory.mkdir(parents=True)
        (self.store.directory / "session-recovery.lock").mkdir()
        self.assertEqual(self.login((0, 3600.0, False)), 0)
        self.assertEqual(len(self.calls), 1)


class ProcessTests(unittest.TestCase):
    """Run the helper as the session launcher does, with a real child process."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="mm-start-guard-proc-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.env = {**os.environ, "HOME": str(self.root), "XDG_STATE_HOME": str(self.root / "state"),
                    "PATH": os.environ.get("PATH", "/usr/bin:/bin")}
        self.state = self.root / "state" / "marshmallow"
        self.log = self.state / "compositor.log"
        self.trace = self.root / "trace"
        # Fails without --config (the user's settings), works in safe mode.
        self.compositor = self.root / "fake-compositor"
        self.compositor.write_text(
            "#!%s\nimport os, sys\n"
            "with open(%r, 'a') as out: out.write(' '.join(sys.argv[1:]) + '|' + os.environ.get('MARSHMALLOW_SOFTWARE_CURSOR', '') + '\\n')\n"
            "print('fake compositor log line')\n"
            "if '--help' in sys.argv: print('--native-single-output'); raise SystemExit(0)\n"
            "raise SystemExit(0 if '--config' in sys.argv else 3)\n" % (sys.executable, str(self.trace)))
        self.compositor.chmod(0o755)

    def run_guard(self, *args, **kwargs):
        return subprocess.run([sys.executable, "-B", str(MODULE), *args], env=self.env,
                              capture_output=True, text=True, timeout=30, **kwargs)

    def test_cli_run_status_and_reset(self):
        result = self.run_guard("run", "--log", str(self.log), "--", str(self.compositor), "--xwayland-satellite")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("retrying in safe mode", result.stderr)
        lines = self.trace.read_text().splitlines()
        self.assertEqual(lines[0], "--xwayland-satellite|")
        self.assertEqual(lines[1], "--help|")
        self.assertEqual(lines[2], "--config %s --native-single-output|1" % (self.state / "safe-mode.toml"))
        self.assertIn("fake compositor log line", (self.state / "compositor.failed-normal.log").read_text())
        status = json.loads(self.run_guard("status").stdout)
        self.assertEqual((status["next"], status["recentFailures"]), ("normal", 1))
        reset = self.run_guard("reset")
        self.assertEqual(reset.returncode, 0, reset.stderr)
        self.assertEqual(json.loads(self.run_guard("status").stdout)["recentFailures"], 0)

    def test_session_stop_is_forwarded_and_not_recorded(self):
        sleeper = self.root / "sleeper"
        sleeper.write_text("#!%s\nimport signal, sys, time\nprint('ready', flush=True)\ntime.sleep(30)\n"
                           % sys.executable)
        sleeper.chmod(0o755)
        process = subprocess.Popen([sys.executable, "-B", str(MODULE), "run", "--log", str(self.log), "--",
                                    str(sleeper)], env=self.env, stderr=subprocess.PIPE, text=True)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not (self.log.exists() and "ready" in self.log.read_text()):
            time.sleep(0.05)
        process.send_signal(signal.SIGTERM)
        _out, err = process.communicate(timeout=15)
        self.assertEqual(process.returncode, 128 + signal.SIGTERM, err)
        status = json.loads(self.run_guard("status").stdout)
        self.assertEqual((status["recentFailures"], status["pending"]), (0, None))

    def test_unusable_state_directory_falls_back_to_a_plain_start(self):
        self.env["XDG_STATE_HOME"] = str(self.root / "file")
        (self.root / "file").write_text("not a directory")
        log = self.root / "plain.log"
        result = self.run_guard("run", "--log", str(log), "--", str(self.compositor), "--config", "x")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("start recovery unavailable", result.stderr)
        self.assertIn("fake compositor log line", log.read_text())

    def test_explicit_safe_mode_never_runs_user_config_when_state_storage_fails(self):
        invalid = self.root / "file"
        invalid.write_text("not a directory")
        self.env["XDG_STATE_HOME"] = str(invalid)
        result = self.run_guard("run", "--safe-mode", "--", str(self.compositor), "--xwayland-satellite")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.trace.exists(), "must not start with user settings in safe mode")


@unittest.skipUnless(POSIX, "launcher execution requires POSIX sh")
class SessionLauncherTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="mm-session-recovery-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.tools = self.root / "bin"
        self.tools.mkdir()
        for tool in ("dirname", "find", "sed", "cat", "mkdir", "mv", "sh"):
            source = shutil.which(tool)
            if source:
                (self.tools / tool).symlink_to(source)
        (self.tools / "python3").symlink_to(sys.executable)
        self.shell = self.root / "shell dir"
        (self.shell / "standalone").mkdir(parents=True)
        (self.shell / "start.sh").write_text("exit 0\n")
        shutil.copy2(MODULE, self.shell / "standalone" / MODULE.name)
        self.trace = self.root / "trace"
        compositor = self.tools / "marshmallow-compositor"
        compositor.write_text("#!/bin/sh\nprintf '%s\\n' \"$*\" >> " + shlex.quote(str(self.trace)) + "\n"
                              "case \" $* \" in *' --config '*) exit 0 ;; *' --help '*) exit 0 ;; esac\nexit 4\n")
        compositor.chmod(0o755)
        self.env = {"PATH": str(self.tools), "HOME": str(self.root), "XDG_STATE_HOME": str(self.root / "state"),
                    "MARSHMALLOW_SHELL_DIR": str(self.shell), "MARSHMALLOW_DAEMON": "marshmallow-daemon"}

    def launch(self, *args):
        return subprocess.run([shutil.which("sh"), str(STANDALONE / "marshmallow-session.sh"), *args],
                              env=self.env, capture_output=True, text=True, timeout=30)

    def test_dry_run_names_the_guard_and_safe_mode_needs_native(self):
        result = self.launch("--native", "--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("recovery=%s" % (self.shell / "standalone" / MODULE.name), result.stdout)
        self.assertNotIn("safe_mode=", result.stdout)
        self.assertIn("safe_mode=requested", self.launch("--native", "--safe-mode", "--dry-run").stdout)
        self.assertIn("recovery=none", self.launch("--nested", "--dry-run").stdout)
        refused = self.launch("--safe-mode", "--dry-run")
        self.assertEqual(refused.returncode, 2)
        self.assertIn("--safe-mode requires --native", refused.stderr)

    def test_safe_mode_login_entry_arguments_reach_the_guard(self):
        entry = (STANDALONE / "marshmallow-safe-mode.desktop").read_text(encoding="utf-8")
        exec_line = next(line for line in entry.splitlines() if line.startswith("Exec="))
        argv = shlex.split(exec_line.removeprefix("Exec="))
        self.assertEqual(argv, ["marshmallow-session", "--native", "--safe-mode"])
        result = self.launch(*argv[1:], "--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("mode=native", result.stdout)
        self.assertIn("safe_mode=requested", result.stdout)
        self.assertIn("recovery=%s" % (self.shell / "standalone" / MODULE.name), result.stdout)

    def test_native_start_falls_back_to_safe_mode_and_records_it(self):
        result = self.launch("--native", "--no-xwayland")
        self.assertEqual(result.returncode, 0, result.stderr)
        runs = self.trace.read_text().splitlines()
        self.assertNotIn("--config", runs[0])
        self.assertIn("--native-gbm", runs[0])
        self.assertIn("--config %s" % (self.root / "state/marshmallow/safe-mode.toml"), runs[-1])
        self.assertIn("--spawn", runs[-1])
        state = self.root / "state" / "marshmallow"
        self.assertTrue((state / "compositor.log").is_file())
        self.assertTrue((state / "compositor.failed-normal.log").is_file())
        status = self.launch("--recovery-status")
        self.assertEqual(json.loads(status.stdout)["recentFailures"], 1, status.stderr)
        self.assertEqual(self.launch("--reset-recovery").returncode, 0)
        self.assertEqual(json.loads(self.launch("--recovery-status").stdout)["recentFailures"], 0)

    def test_damaged_timestamps_do_not_block_login_status_or_reset(self):
        state = self.root / "state" / "marshmallow"
        state.mkdir(parents=True)
        record = state / "session-recovery.json"
        damaged = json.dumps(dict(guard.empty_record(), normal_failures=[10 ** 400]))
        for args in (("--native",), ("--native", "--safe-mode"), ("--recovery-status",), ("--reset-recovery",)):
            with self.subTest(args=args):
                record.write_text(damaged)
                self.trace.unlink(missing_ok=True)
                result = self.launch(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                if args[0] == "--native":
                    starts = [line for line in self.trace.read_text().splitlines() if line != "--help"]
                    self.assertEqual(len(starts), 1 if "--safe-mode" in args else 2)
                    self.assertIn("--config", starts[-1])
                elif args[0] == "--recovery-status":
                    self.assertEqual(json.loads(result.stdout)["next"], "normal")
                    self.assertEqual(record.read_text(), damaged, "status must not modify recovery state")
                else:
                    self.assertEqual(json.loads(record.read_text()), guard.empty_record())

    def test_bad_notice_fields_do_not_erase_valid_safe_mode_hold(self):
        state = self.root / "state" / "marshmallow"
        state.mkdir(parents=True)
        record = state / "session-recovery.json"
        failures = [time.time()] * guard.SAFE_AFTER
        pending = {"mode": "safe", "kind": "both", "status": "exit 4", "seconds": 1,
                   "at": failures[-1], "log": "/failed.log"}
        for field, value in (("at", 1e200), ("status", "\ud800"), ("log", "/failed-\ud800.log"),
                             ("status", "exit\0"), ("log", "/failed\0.log")):
            with self.subTest(field=field):
                record.write_text(json.dumps({"version": 1, "normal_failures": failures,
                                              "pending": {**pending, field: value}}))
                status = self.launch("--recovery-status")
                self.assertEqual(status.returncode, 0, status.stderr)
                parsed = json.loads(status.stdout)
                self.assertEqual(parsed["next"], "safe")
                self.assertEqual(parsed["pending"], dict(pending, log=None) if field == "log" else None)
                self.trace.unlink(missing_ok=True)
                result = self.launch("--native")
                self.assertEqual(result.returncode, 0, result.stderr)
                starts = [line for line in self.trace.read_text().splitlines() if line != "--help"]
                self.assertEqual(len(starts), 1)
                self.assertIn("--config", starts[0])
                self.assertEqual(json.loads(record.read_text())["normal_failures"], failures)

    def test_reset_reports_lock_and_publication_failures(self):
        state = self.root / "state" / "marshmallow"
        state.mkdir(parents=True)
        record = state / "session-recovery.json"
        failures = json.dumps(dict(guard.empty_record(), normal_failures=[time.time()] * guard.SAFE_AFTER))
        record.write_text(failures)
        lock = state / "session-recovery.lock"
        lock.mkdir()
        with self.subTest(failure="lock"):
            result = self.launch("--reset-recovery")
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("cleared", result.stdout)
            self.assertIn("start recovery unavailable", result.stderr)
            self.assertEqual(record.read_text(), failures)
            self.assertEqual(json.loads(self.launch("--recovery-status").stdout)["next"], "safe")
        lock.rmdir()
        record.unlink()
        record.mkdir()
        with self.subTest(failure="publish"):
            result = self.launch("--reset-recovery")
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("cleared", result.stdout)
            self.assertIn("start recovery unavailable", result.stderr)
            self.assertTrue(record.is_dir())
            self.assertEqual(list(state.glob(".session-recovery.*.tmp")), [])

    def test_guarded_start_logs_missing_xwayland(self):
        warning = "xwayland-satellite not found; X11-only apps will not open"
        log = self.root / "state/marshmallow/compositor.log"
        result = self.launch("--native", "--safe-mode")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(log.read_text().count(warning), 1)
        result = self.launch("--native", "--safe-mode", "--no-xwayland")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(warning, log.read_text())

    def test_requested_safe_mode_starts_once_with_safe_options(self):
        result = self.launch("--native", "--safe-mode")
        self.assertEqual(result.returncode, 0, result.stderr)
        runs = [line for line in self.trace.read_text().splitlines() if line != "--help"]
        self.assertEqual(len(runs), 1)
        self.assertIn("--config", runs[0])

    def test_without_the_guard_the_launcher_starts_directly(self):
        (self.shell / "standalone" / MODULE.name).unlink()
        # A custom shell can include a copied launcher without shipping
        # Marshmallow's managed login bundle.
        shutil.copy2(STANDALONE / "marshmallow-session.sh", self.shell / "standalone")
        result = self.launch("--native")
        self.assertEqual(result.returncode, 4)
        self.assertEqual(len(self.trace.read_text().splitlines()), 1)
        self.assertEqual(self.launch("--native", "--safe-mode").returncode, 1)
        self.assertEqual(self.launch("--recovery-status").returncode, 1)

    def managed_bundle(self, *, trace_guard=False):
        runtime = self.root / "runtime"
        runtime.mkdir(mode=0o700)
        self.env.update(XDG_RUNTIME_DIR=str(runtime), MARSHMALLOW_SESSION_CONTROL="/stale/control")
        standalone = self.shell / "standalone"
        for name in ("session_supervisor.py", "session_start_guard.py", "start.sh"):
            shutil.copy2(STANDALONE / name, standalone / name)
        for name in ("qs", "busctl", "marshmallow-daemon"):
            (self.tools / name).symlink_to("/bin/true")
        if trace_guard:
            # Stop at the guard boundary, before even opening a control socket.
            # The direct compositor stub in setUp also records unguarded starts.
            (standalone / MODULE.name).write_text(
                "import os, sys\nfrom pathlib import Path\n"
                "Path(os.environ['HOME'], 'trace').write_text(' '.join(sys.argv[1:3]))\n")
            return runtime
        # Exercise the actual shell start guard on a user-owned socket, with
        # no desktop, real display, suspend or system-wide service activation.
        (self.shell / "start.sh").write_text(
            'printf "%s\\n" "$MARSHMALLOW_SESSION_CONTROL" "$MARSHMALLOW_SLEEP_GUARD" '
            '"$MARSHMALLOW_SESSION_SAFE_MODE" > "$HOME/shell-env"\n')
        (self.tools / "marshmallow-compositor").write_text("#!" + sys.executable + "\n" + r"""
import json, os, signal, socket, subprocess, sys
from pathlib import Path
if '--help' in sys.argv:
    raise SystemExit(0)
home = Path(os.environ["HOME"])
endpoint = os.environ.get("MARSHMALLOW_SESSION_CONTROL")
with (home / "trace").open("a") as trace:
    print(json.dumps(endpoint), file=trace)
if os.environ.get("FAIL_FIRST") and "--config" not in sys.argv:
    raise SystemExit(7)
with socket.socket(socket.AF_UNIX) as display:
    display.bind(os.path.join(os.environ["XDG_RUNTIME_DIR"], "wayland-test"))
    os.environ["WAYLAND_DISPLAY"] = "wayland-test"
    subprocess.run(["/bin/sh", "-c", sys.argv[sys.argv.index("--spawn") + 1]], check=True)
if endpoint and endpoint != "/stale/control":
    signal.signal(signal.SIGTERM, lambda *_: None)
    for request in (b"probe\n", b"logout\n"):
        with socket.socket(socket.AF_UNIX) as peer:
            peer.settimeout(2)
            peer.connect(endpoint)
            peer.sendall(request)
            with (home / "replies").open("ab") as replies:
                replies.write(peer.recv(32))
""")
        return runtime

    def test_incomplete_shipped_bundle_never_downgrades_to_direct_login(self):
        self.managed_bundle(trace_guard=True)
        standalone = self.shell / "standalone"
        for name in ("marshmallow-session.sh", "marshmallow-safe-mode.desktop"):
            shutil.copy2(STANDALONE / name, standalone / name)
        for name in (MODULE.name, "session_supervisor.py", "session_start_guard.py", "start.sh"):
            helper = standalone / name
            original = self.root / name
            helper.rename(original)
            try:
                for damage in ("missing", "empty", "directory"):
                    if damage == "empty":
                        helper.touch()
                    elif damage == "directory":
                        helper.unlink()
                        helper.mkdir()
                    for extra in ((), ("--safe-mode",)):
                        with self.subTest(helper=name, damage=damage, flags=extra):
                            self.trace.unlink(missing_ok=True)
                            result = self.launch("--native", "--no-xwayland", *extra)
                            self.assertFalse(self.trace.exists(), result.stderr)
                            self.assertEqual(result.returncode, 1, result.stderr)
                            self.assertIn(name, result.stderr)
            finally:
                if helper.is_dir():
                    helper.rmdir()
                original.rename(helper)

    def test_managed_login_checks_shell_dependencies_before_display_takeover(self):
        self.managed_bundle(trace_guard=True)
        for name in ("qs", "python3", "busctl", "marshmallow-daemon"):
            tool = self.tools / name
            hidden = self.root / name
            tool.rename(hidden)
            try:
                for extra in ((), ("--safe-mode",)):
                    with self.subTest(missing=name, flags=extra):
                        self.trace.unlink(missing_ok=True)
                        result = self.launch("--native", "--no-xwayland", *extra)
                        self.assertFalse(self.trace.exists(), result.stderr)
                        self.assertEqual(result.returncode, 1, result.stderr)
                        self.assertIn(name, result.stderr)
            finally:
                hidden.rename(tool)
        self.trace.unlink(missing_ok=True)
        ready = self.launch("--native", "--no-xwayland")
        self.assertEqual(ready.returncode, 0, ready.stderr)
        self.assertEqual(self.trace.read_text(), "run --managed")

    def test_managed_login_rejects_unusable_daemon_override_in_check_and_run(self):
        self.managed_bundle(trace_guard=True)
        disabled = self.root / "non-executable daemon"
        disabled.write_text("#!/bin/sh\nexit 0\n")
        disabled.chmod(0o600)
        for path in (self.root / "missing daemon", self.tools, disabled):
            with self.subTest(override=path):
                self.trace.unlink(missing_ok=True)
                self.env["MARSHMALLOW_DAEMON"] = str(path)
                checked = self.launch("--check")
                self.assertEqual(checked.returncode, 1, checked.stdout)
                self.assertIn("required: marshmallow-daemon: missing", checked.stdout)
                result = self.launch("--native", "--no-xwayland")
                self.assertFalse(self.trace.exists(), result.stderr)
                self.assertEqual(result.returncode, 1)
                self.assertIn(str(path), result.stderr)
        self.env["MARSHMALLOW_DAEMON"] = str(disabled)
        disabled.chmod(0o700)
        ready = self.launch("--native", "--safe-mode", "--no-xwayland")
        self.assertEqual(ready.returncode, 0, ready.stderr)
        self.assertEqual(self.trace.read_text(), "run --managed")

    def test_native_login_owns_control_socket_and_starts_guarded_shell(self):
        runtime = self.managed_bundle()
        result = self.launch("--native", "--no-xwayland")
        self.assertEqual(result.returncode, 0, result.stderr)
        endpoint, guard, safe = (self.root / "shell-env").read_text().splitlines()
        self.assertEqual(Path(endpoint).parent.parent, runtime)
        self.assertEqual((guard, safe), ("1", ""))
        self.assertEqual((self.root / "replies").read_bytes(), b"ready\naccepted\n")
        self.assertFalse(Path(endpoint).parent.exists())
        self.assertTrue(list(runtime.glob("mm-start-*")), "the guarded shell must run")
        self.assertEqual(len(self.trace.read_text().splitlines()), 1)

    def test_native_retry_gets_fresh_control_and_respects_sleep_guard_opt_out(self):
        self.managed_bundle()
        self.env.update(FAIL_FIRST="1", MARSHMALLOW_SLEEP_GUARD="0")
        result = self.launch("--native", "--no-xwayland")
        self.assertEqual(result.returncode, 0, result.stderr)
        first, retry = map(json.loads, self.trace.read_text().splitlines())
        self.assertNotEqual(first, retry)
        self.assertFalse(Path(first).exists())
        self.assertEqual((self.root / "shell-env").read_text().splitlines(), [retry, "0", "1"])
        self.assertEqual((self.root / "replies").read_bytes(), b"ready\naccepted\n")

    def test_nested_never_inherits_host_session_control(self):
        self.managed_bundle()
        self.env["MARSHMALLOW_SLEEP_GUARD"] = "1"
        result = self.launch("--nested", "--no-xwayland")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / "shell-env").read_text().splitlines()[:2], ["", ""])

    def test_native_refuses_public_runtime_before_starting_compositor(self):
        self.managed_bundle().chmod(0o755)
        result = self.launch("--native", "--no-xwayland")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.trace.exists())


if __name__ == "__main__":
    unittest.main()
