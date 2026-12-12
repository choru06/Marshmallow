# SPDX-License-Identifier: MIT
"""Laptop release checks with an isolated home and no access to a real seat."""
import io
import json
import os
from pathlib import Path
import shlex
import socket
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import touch_session as ts


class LaptopBenchmark(unittest.TestCase):
    def setUp(self):
        import laptop
        from source import benchmark_compositors as bench

        self.laptop = laptop
        self.bench = bench
        self.installed = Path("/home/test/laptop")
        self.ipc = Path("/run/user/1000/marshmallow-compositor-wayland-7.sock")
        self.replace(patch.dict(os.environ, XDG_RUNTIME_DIR="/run/user/1000", WAYLAND_DISPLAY="wayland-7"))
        self.replace(patch.object(laptop, "INSTALLED", self.installed))
        self.replace(patch("os.geteuid", return_value=1000))
        self.peer = self.replace(patch("socket.socket")).return_value.__enter__.return_value
        self.peer.getsockopt.return_value = struct.pack("iII", 4321, 1000, 1000)
        self.replace(patch.object(Path, "is_symlink", return_value=False))
        self.samefile = self.replace(patch("os.path.samefile", return_value=True))
        self.request = self.replace(patch.object(bench, "compositor_request"))
        self.sample = self.replace(patch.object(bench, "sample"))
        self.sleep = self.replace(patch.object(bench.time, "sleep"))
        self.out = self.replace(patch("sys.stdout", new_callable=io.StringIO))
        self.replace(patch("sys.stderr", new_callable=io.StringIO))

    def replace(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def test_benchmark_measures_only_the_current_peer_and_prints_json(self):
        for args, seconds in [([], 15), (["--duration", "2.5"], 2.5)]:
            with self.subTest(seconds=seconds):
                self.out.seek(0)
                self.out.truncate()
                self.request.side_effect = [{"ok": True}, {"ok": True, "window_ms": int(seconds * 1000), "outputs": []}]
                self.sample.side_effect = [
                    {"started": 3, "ticks": 10, "pssKiB": 80, "sampledAtNs": 0},
                    {"started": 3, "ticks": 60, "pssKiB": 90, "sampledAtNs": 1_000_000_000},
                ]
                with patch.object(self.bench.time, "monotonic", side_effect=[0, seconds]), \
                        patch("os.sysconf", return_value=100):
                    self.laptop.main(["benchmark", *args])
                self.peer.connect.assert_called_with(str(self.ipc))
                self.peer.getsockopt.assert_called_with(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
                self.samefile.assert_called_with(Path("/proc/4321/exe"),
                                                 self.installed / "companion-shell/bin/marshmallow-compositor")
                self.assertEqual([c.args for c in self.request.call_args_list[-2:]],
                                 [(self.ipc, "stats reset"), (self.ipc, "stats")])
                self.sleep.assert_called_with(seconds)
                value = json.loads(self.out.getvalue())
                process, = value["processes"]
                self.assertEqual((process["role"], process["pid"]), ("compositor", 4321))
                self.assertEqual((process["cpuPercent"], process["pssEndKiB"]), (50, 90))
                self.assertEqual(value["compositorFrames"]["windowMs"], int(seconds * 1000))

    def test_benchmark_rejects_other_peers_before_stats_reset(self):
        for pid, uid, matches in [(4321, 1000, False), (4321, 1001, True), (0, 1000, True)]:
            with self.subTest(pid=pid, uid=uid, matches=matches):
                self.peer.getsockopt.return_value = struct.pack("iII", pid, uid, 1000)
                self.samefile.return_value = matches
                with self.assertRaisesRegex(ValueError, "컴포지터"):
                    self.laptop.main(["benchmark"])
        self.request.assert_not_called()
        self.sample.assert_not_called()

    def test_benchmark_explains_missing_session(self):
        self.peer.connect.side_effect = ConnectionRefusedError()
        with self.assertRaisesRegex(ValueError, "Marshmallow"):
            self.laptop.main(["benchmark"])
        with patch.dict(os.environ, {}, clear=True), self.assertRaisesRegex(ValueError, "Marshmallow"):
            self.laptop.main(["benchmark"])
        self.request.assert_not_called()

    def test_benchmark_propagates_measurement_failure_without_json(self):
        self.request.side_effect = OSError("disconnected")
        with self.assertRaisesRegex(ValueError, "측정"):
            self.laptop.main(["benchmark", "--duration", "15"])
        self.assertEqual(self.out.getvalue(), "")
        self.sample.assert_not_called()

    def test_benchmark_warns_about_reset(self):
        with self.assertRaises(SystemExit) as help_exit:
            self.laptop.main(["benchmark", "--help"])
        self.assertEqual(help_exit.exception.code, 0)
        self.assertIn("stats reset", " ".join(self.out.getvalue().split()))
        self.peer.connect.assert_not_called()

    def test_benchmark_rejects_pid_override_and_bad_duration_before_connecting(self):
        for option, value in [("--pid", "123"), ("--duration", "0"), ("--duration", "301"), ("--duration", "nan")]:
            with self.subTest(option=option, value=value), self.assertRaises(SystemExit) as invalid:
                self.laptop.main(["benchmark", option, value])
            self.assertNotEqual(invalid.exception.code, 0)
        self.peer.connect.assert_not_called()


class LaptopInstallation(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="laptop 한글 ")
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.bins = self.home / "release"
        self.bins.mkdir()
        self.env = dict(os.environ, HOME=str(self.home), XDG_DATA_HOME=str(self.home / "data"),
                        XDG_CONFIG_HOME=str(self.home / "config"))
        self.bundle = self.home / "data" / ts.STANDALONE_PRODUCT / ts.VERSION
        for name in ("marshmallow-compositor", "marshmallow-daemon"):
            self.script(name, "first")

    def script(self, name, value):
        path = self.bins / name
        path.write_text("#!/bin/sh\necho " + value + "\n")
        path.chmod(0o755)

    def manage(self, action, *, success=True):
        script = ROOT / "touch_session.py"
        cmd = [sys.executable, "-B", str(script), action, "--standalone", "--apply"]
        if action in ("install", "update"):
            cmd.extend(["--session-bin-dir", str(self.bins)])
        result = subprocess.run(cmd, env=self.env, capture_output=True, text=True, timeout=45)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result

    def test_paired_upgrade_and_remove_leave_the_existing_desktop_alone(self):
        desktop = self.home / "config/autostart/example.desktop"
        desktop.parent.mkdir(parents=True)
        desktop.write_text("mine")
        self.manage("install")
        installed = self.bundle / "companion-shell/bin"
        self.assertTrue((self.bundle / "laptop.py").is_file())
        for name in ("marshmallow-compositor", "marshmallow-daemon"):
            self.assertEqual((installed / name).read_bytes(), (self.bins / name).read_bytes())
            self.script(name, "second")
        self.manage("update")
        for name in ("marshmallow-compositor", "marshmallow-daemon"):
            self.assertEqual((installed / name).read_bytes(), (self.bins / name).read_bytes())
        self.bins.rename(self.home / "gone")
        run = subprocess.run(["sh", str(self.bundle / "companion-shell/standalone/marshmallow-session.sh"),
                              "--nested", "--dry-run"], cwd=self.home,
                             env={k: v for k, v in self.env.items() if not k.startswith("MARSHMALLOW_")},
                             text=True, capture_output=True, check=True)
        command = shlex.split(run.stdout.split("command: ", 1)[1])
        self.assertEqual(Path(command[0]).resolve(), installed / "marshmallow-compositor")
        self.assertIn(str(self.bundle / "companion-shell"), run.stdout)
        self.assertTrue((self.bundle / "tests/shell_smoke.py").is_file())
        self.assertIn("--no-autostart", run.stdout)
        self.manage("remove")
        self.assertFalse(self.bundle.exists())
        self.assertEqual(desktop.read_text(), "mine")

    def test_missing_or_linked_binary_cannot_start_an_install(self):
        path = self.bins / "marshmallow-compositor"
        path.unlink()
        self.manage("install", success=False)
        self.assertFalse(self.bundle.parent.exists())
        path.symlink_to(self.bins / "marshmallow-daemon")
        self.manage("install", success=False)
        self.assertFalse(self.bundle.parent.exists())

    def test_refuse_unpaired_update_and_keep_both_installed_binaries(self):
        self.manage("install")
        self.script("marshmallow-compositor", "second")
        (self.bins / "marshmallow-daemon").chmod(0o600)
        self.manage("update", success=False)
        for name in ("marshmallow-compositor", "marshmallow-daemon"):
            self.assertIn("first", (self.bundle / "companion-shell/bin" / name).read_text())

    def test_prebuilt_integrity_and_architecture_checked_before_execution(self):
        import hashlib
        import laptop
        sums = self.bins / "SHA256SUMS"
        sums.write_text("".join(hashlib.sha256(p.read_bytes()).hexdigest() + "  " + p.name + "\n"
                                for p in sorted(self.bins.iterdir())))
        with patch("platform.machine", return_value="x86_64"):
            laptop.verify_prebuilt(self.bins)
            self.script("marshmallow-daemon", "modified")
            with self.assertRaisesRegex(ValueError, "marshmallow-daemon"):
                laptop.verify_prebuilt(self.bins)
        with patch("platform.machine", return_value="aarch64"):
            with self.assertRaisesRegex(ValueError, "--build"):
                laptop.verify_prebuilt(self.bins)

    def test_config_keeps_user_edits_and_enables_only_available_media_keys(self):
        import laptop
        with patch.dict(os.environ, self.env), patch("shutil.which", side_effect=lambda cmd: cmd == "wpctl"):
            laptop.defaults()
            conf = self.home / "config/marshmallow/compositor.toml"
            active = [line.strip() for line in conf.read_text().splitlines() if not line.lstrip().startswith("#")]
            self.assertIn('keys = "XF86AudioRaiseVolume"', active)
            self.assertNotIn('keys = "XF86MonBrightnessUp"', active)
            conf.write_text("custom")
            laptop.defaults()
            self.assertEqual(conf.read_text(), "custom")

    def test_native_session_cannot_replace_a_graphical_or_remote_login(self):
        import laptop
        for key in ("DISPLAY", "WAYLAND_DISPLAY", "SSH_CONNECTION"):
            with self.subTest(key=key), patch.dict(os.environ, {key: "active"}, clear=True):
                with self.assertRaisesRegex(ValueError, "TTY"):
                    laptop.require_local_console()

    def test_default_shortcuts_and_terminal_do_not_replace_existing_window_keys(self):
        import laptop
        import tomllib
        with patch("shutil.which", side_effect=lambda cmd: cmd in ("konsole", "wpctl", "brightnessctl", "fcitx5")):
            conf = tomllib.loads(laptop.starter().decode())
        cmds = {row["keys"]: row["command"] for row in conf["binding"]}
        self.assertEqual(len(cmds), len(conf["binding"]))
        self.assertEqual(cmds["Super+A"], conf["super_tap_command"])
        self.assertEqual(cmds["Super+L"][-1], "lockScreen")
        self.assertEqual(cmds["Super+Return"], ["konsole"])
        self.assertIn(["fcitx5", "-d"], conf["autostart"])
        self.assertFalse({"Super+D", "Super+V", "Alt+Tab", "Super+Tab"} & cmds.keys())
        self.assertIn("XF86MonBrightnessDown", cmds)

    def test_optional_login_runs_only_the_current_users_installed_script(self):
        launch = ROOT / "companion-shell/standalone/marshmallow-laptop-session"
        entry = launch.with_name("marshmallow-laptop.desktop").read_text()
        self.assertIn("Exec=/usr/local/bin/marshmallow-laptop-session\n", entry)
        self.assertNotEqual(subprocess.run(["sh", launch], env=self.env, capture_output=True).returncode, 0)
        script = self.home / ".local/share/marshmallow-laptop" / ts.STANDALONE_PRODUCT / ts.VERSION / "companion-shell/standalone/marshmallow-session.sh"
        script.parent.mkdir(parents=True)
        script.write_text('printf "%s\\n" "$@"\n')
        result = subprocess.run(["sh", launch], env=self.env, capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.splitlines(), ["--native"])

    def test_gpu_report_distinguishes_outputs_wired_to_different_cards(self):
        import laptop
        for card, port, status in [("card1", "eDP-1", "connected"), ("card1", "DP-1", "disconnected"),
                                   ("card0", "DP-2", "connected")]:
            connector = self.home / f"{card}-{port}"
            connector.mkdir()
            (connector / "status").write_text(status + "\n")
        self.assertEqual(laptop.connected_outputs(self.home), {"card0": ["DP-2"], "card1": ["eDP-1"]})

    def test_standalone_flush_uses_local_filesystem_and_reports_write_errors(self):
        import ctypes
        import errno
        from unittest.mock import Mock
        layout = ts.Layout(self.home / "data", self.home / "config", standalone=True)
        layout.base.mkdir(parents=True)
        stores = {layout.base / "stage", layout.data / "applications/stage"}
        (layout.data / "applications").mkdir()
        sync = Mock(return_value=0)
        with patch("ctypes.CDLL", return_value=Mock(syncfs=sync)), patch.object(ts, "flush_to_disk") as full:
            ts.flush_stores(layout, stores)
            sync.assert_called_once()
            full.assert_not_called()
            layout.standalone = False
            ts.flush_stores(layout, stores)
            full.assert_not_called()
            sync.return_value = -1
            with patch.object(ctypes, "get_errno", return_value=errno.ENOSPC):
                with self.assertRaises(OSError) as failure:
                    ts.flush_stores(layout, stores)
            self.assertEqual(failure.exception.errno, errno.ENOSPC)
        with patch("ctypes.CDLL", return_value=object()), patch.object(ts, "flush_to_disk") as full:
            ts.flush_stores(layout, stores)
            full.assert_called_once()


if __name__ == "__main__":
    unittest.main()
