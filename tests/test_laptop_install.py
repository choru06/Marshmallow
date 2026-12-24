# SPDX-License-Identifier: MIT
"""Laptop release checks with an isolated home and no access to a real seat."""
import configparser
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
import venv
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

    def laptop_manage(self, action, *, success=True):
        # Use the laptop wrapper's private bundle root and the user's real
        # XDG menu root. No seat, Qt runtime, or prebuilt payload is needed.
        command = [sys.executable, "-B", "-c",
                   "import laptop, sys; laptop.manage(sys.argv[1], *sys.argv[2:])", action]
        if action in ("install", "update"):
            command.append(str(self.bins))
        result = subprocess.run(command, cwd=ROOT, env=self.env, capture_output=True, text=True, timeout=45)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def laptop_main(self, *args, script=ROOT / "laptop.py", success=True, **env):
        result = subprocess.run([sys.executable, "-B", str(script), *args], cwd=self.home,
                                env={**self.env, **env}, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def checkpoint_before_update(self, *, success=True, **env):
        # The step laptop.py update runs after validation and before replacing the bundle.
        result = subprocess.run([sys.executable, "-B", "-c", "import laptop; laptop.checkpoint_before_update()"],
                                cwd=ROOT, env={**self.env, **env}, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def laptop_paths(self):
        base = self.home / ".local/share/marshmallow-laptop" / ts.STANDALONE_PRODUCT
        return base, base / ts.VERSION, base / ("." + ts.VERSION + ".rollback-checkpoint")

    def binaries(self, value):
        for name in ("marshmallow-compositor", "marshmallow-daemon"):
            self.script(name, value)

    def test_update_checkpoint_follows_each_update_and_rolls_back_from_a_console(self):
        base, bundle, saved = self.laptop_paths()
        compositor = "companion-shell/bin/marshmallow-compositor"
        self.assertIn("이전 설치본이 없어", self.checkpoint_before_update())
        self.assertFalse(saved.exists())
        self.assertIn("복원 지점이 없습니다", self.laptop_main("rollback", success=False))
        self.laptop_manage("install")
        self.assertIn("복원 지점에 보관", self.checkpoint_before_update())
        self.binaries("second")
        self.laptop_manage("update")
        # Each update replaces the checkpoint with the bundle it is about to replace.
        self.assertIn("복원 지점에 보관", self.checkpoint_before_update())
        self.assertIn("echo second", (saved / "bundle" / compositor).read_text())
        self.assertIn("그대로 둡니다", self.checkpoint_before_update())
        self.binaries("third")
        self.laptop_manage("update")
        self.assertEqual(list(base.glob(".rollback-stage-*")), [])
        preview = self.laptop_main("rollback", "--details")
        self.assertIn(compositor, preview)
        self.assertIn("미리보기", preview)
        token = next(line.split()[-1] for line in preview.splitlines() if line.startswith("확인 토큰 "))
        self.assertIn("echo third", (bundle / compositor).read_text())
        self.assertIn("--rollback-token", self.laptop_main("rollback", "--apply", success=False))
        self.laptop_main("rollback", "--rollback-token", "0" * 64, "--apply", success=False)
        self.assertIn("echo third", (bundle / compositor).read_text())
        # Without the distribution folder: the installed laptop.py runs the checkpoint's own tools.
        restored = self.laptop_main("rollback", "--rollback-token", token, "--apply", script=bundle / "laptop.py")
        self.assertIn("이전 복구 도구", restored)
        self.assertIn("되돌렸습니다", restored)
        self.assertIn("echo second", (bundle / compositor).read_text())
        self.assertTrue((saved / "manifest.json").is_file())
        self.assertIn("되돌릴 내용이 없습니다", self.laptop_main("rollback", script=bundle / "laptop.py"))
        self.assertIn("계산기", self.laptop_manage("status"))

    def test_update_keeps_a_good_checkpoint_when_the_install_or_checkpoint_cannot_be_verified(self):
        base, bundle, saved = self.laptop_paths()
        self.laptop_manage("install")
        self.checkpoint_before_update()
        original = (bundle / "laptop.py").read_bytes()
        (bundle / "laptop.py").write_bytes(original + b"# personal edit\n")
        output = self.checkpoint_before_update(success=False)
        self.assertIn("--no-checkpoint", output)
        self.assertIn("업데이트하지 않았습니다", output)
        self.assertEqual((saved / "bundle/laptop.py").read_bytes(), original)
        (bundle / "laptop.py").write_bytes(original)
        self.binaries("second")
        self.laptop_manage("update")
        (saved / "bundle/laptop.py").write_bytes(b"changed")
        output = self.checkpoint_before_update(success=False)
        self.assertIn("교체하지 않고", output)
        self.assertEqual((saved / "bundle/laptop.py").read_bytes(), b"changed")
        self.assertEqual(list(base.glob(".rollback-stage-*")), [])

    def test_update_takes_a_settings_snapshot_with_the_existing_tool(self):
        runtime = self.home / "run"
        runtime.mkdir(mode=0o700)
        settings = self.home / "config/marshmallow-touch.json"
        settings.parent.mkdir(parents=True)
        settings.parent.chmod(0o755)  # The snapshot tool refuses shared-writable settings.
        settings.write_text('{"schemaVersion": 5, "flavour": "Mint"}\n')
        settings.chmod(0o644)
        self.laptop_manage("install")
        output = self.checkpoint_before_update(XDG_RUNTIME_DIR=str(runtime))
        self.assertIn("셸 설정 스냅샷 snap-", output)
        self.assertIn("preview", output)
        snapshot, = (self.home / "config/marshmallow-settings-snapshots").iterdir()
        self.assertEqual(snapshot.read_bytes(), settings.read_bytes())
        # A snapshot is best effort; the bundle checkpoint already succeeded.
        self.assertIn("[확인 필요]", self.checkpoint_before_update(XDG_RUNTIME_DIR=""))

    def test_rollback_arguments(self):
        import laptop
        with patch("os.geteuid", return_value=1000), patch("sys.stderr", new_callable=io.StringIO):
            for args in (["rollback", "--apply"], ["rollback", "--rollback-token", "0" * 64],
                         ["rollback", "--details", "--apply", "--rollback-token", "0" * 64]):
                with self.subTest(args=args), self.assertRaises(SystemExit):
                    laptop.main(args)
        parser = subprocess.run([sys.executable, "-B", str(ROOT / "touch_session.py"), "update", "--standalone",
                                 "--replace-checkpoint"], env=self.env, capture_output=True, text=True)
        self.assertEqual(parser.returncode, 2)
        self.assertIn("checkpoint 전용", parser.stderr)

    def test_menu_keeps_venv_python_as_one_argument(self):
        layout = ts.Layout(self.home / "data", self.home / "config", standalone=True)
        layout.session_bin_dir = self.bins
        for python in ("/home/한글/.venv/bin/python3", "/home/한글 사용자/내 환경/bin/python3"):
            with self.subTest(python=python), patch.dict(os.environ, self.env), patch.object(sys, "executable", python):
                payload = ts.sources(layout, set())
                for app, suffix in (("processes", []), ("files", ["--", "%f"])):
                    entry = configparser.ConfigParser(interpolation=None)
                    entry.read_string(payload[f"org.marshmallow.{app}.desktop"].decode())
                    fields = entry["Desktop Entry"]
                    self.assertEqual(shlex.split(fields["Exec"]),
                                     [python, "-E", "-s", "-B", "-m", "apps.native", app, *suffix])
                    self.assertEqual(fields["TryExec"], python.replace(" ", r"\s"))
                    self.assertEqual(fields["Path"], str(layout.bundle).replace(" ", r"\s"))

    def test_menu_rejects_unsafe_interpreter_paths(self):
        from apps.native.native_package import menu_entries

        for python in ("bin/python3", "/home/한글/../python3", '/한글/python3" -c "x',
                       "/한글/$HOME", "/한글/a;b", "/한글/a\\b", "/한글/%f", "/한글/%U",
                       "/한글/\nExec=other", "/한글/\r", "/한글/\t", "/한글/\0", "/한글/\x7f"):
            with self.subTest(python=python), self.assertRaises(ValueError):
                menu_entries(ROOT, self.bundle, Path(python))

    def test_menu_bundle_requires_files_launch(self):
        from apps.native.native_package import native_sources

        iterdir = Path.iterdir
        missing = ROOT / "apps/native/files_launch.py"
        with patch.object(Path, "iterdir", lambda folder: (p for p in iterdir(folder) if p != missing)):
            with self.assertRaisesRegex(ValueError, r"apps/native/files_launch\.py"):
                native_sources(ROOT)

    def test_laptop_registers_discoverable_apps_and_preserves_personal_entries(self):
        menu = self.home / "data/applications"
        menu.mkdir(parents=True)
        personal = menu / "org.marshmallow.notes.desktop"
        personal.write_text("personal")
        link = menu / "org.marshmallow.video.desktop"
        link.symlink_to(personal)
        mime = self.home / "config/mimeapps.list"
        mime.parent.mkdir()
        mime.write_text("[Default Applications]\ninode/directory=user.desktop\n")
        output = self.laptop_manage("install")
        calculator = menu / "org.marshmallow.calculator.desktop"
        self.assertTrue(calculator.is_file(), output)
        self.assertIn(personal.name, output)
        self.assertIn(link.name, output)
        bundle = self.home / ".local/share/marshmallow-laptop" / ts.STANDALONE_PRODUCT / ts.VERSION
        self.assertFalse((bundle.parent.parent / "applications").exists())
        entry = configparser.ConfigParser(interpolation=None)
        entry.read(calculator)
        app = entry["Desktop Entry"]
        self.assertEqual(app["Name[ko]"], "마시멜로 계산기")
        cwd = Path(app["Path"].replace(r"\s", " "))
        self.assertEqual(cwd, bundle)
        argv = shlex.split(app["Exec"])
        self.assertEqual(argv[-3:], ["-m", "apps.native", "calculator"])
        # Launch the registered interpreter in the published working directory.
        listed = subprocess.run([*argv[:-1], "--list-apps"], cwd=cwd, env=self.env,
                                text=True, capture_output=True, check=True, timeout=10)
        ids = {line.split()[0] for line in listed.stdout.splitlines()}
        self.assertTrue({"files", "photos", "processes", "calculator"} <= ids)
        self.assertEqual({p.name for p in menu.iterdir()}, {f"org.marshmallow.{i}.desktop" for i in ids})
        self.assertIn("image/jpeg", (menu / "org.marshmallow.photos.desktop").read_text())
        self.assertIn("계산기", self.laptop_manage("status"))
        edited = menu / "org.marshmallow.files.desktop"
        edited.write_text("custom")
        hidden = menu / "org.marshmallow.music.desktop"
        hidden.unlink()
        self.script("marshmallow-compositor", "second")
        self.laptop_manage("update")
        self.laptop_manage("update")
        self.assertTrue(calculator.is_file())
        self.assertFalse(hidden.exists())
        self.assertEqual(edited.read_text(), "custom")
        self.laptop_manage("remove")
        self.assertFalse(bundle.exists())
        self.assertEqual(set(menu.iterdir()), {personal, edited, link})
        self.assertTrue(link.is_symlink())
        self.assertEqual(personal.read_text(), "personal")
        self.assertEqual(edited.read_text(), "custom")
        self.assertEqual(mime.read_text(), "[Default Applications]\ninode/directory=user.desktop\n")

    def laptop_apps(self, action, apps, *, success=True):
        # The same wrapper call as laptop.main with --apps/--no-apps.
        command = [sys.executable, "-B", "-c",
                   "import laptop, sys; laptop.manage(sys.argv[1], sys.argv[2], {'on': True, 'off': False}[sys.argv[3]])",
                   action, str(self.bins), apps]
        result = subprocess.run(command, cwd=ROOT, env=self.env, capture_output=True, text=True, timeout=45)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def report(self):
        command = [sys.executable, "-B", "-c", "import laptop; laptop.report_apps()"]
        result = subprocess.run(command, cwd=ROOT, env=self.env, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_pilot_icons_use_xdg_names_and_respect_installer_ownership(self):
        bundle = self.home / ".local/share/marshmallow-laptop" / ts.STANDALONE_PRODUCT / ts.VERSION
        icons = self.home / "data/icons/hicolor/96x96/apps"
        menu = self.home / "data/applications"
        self.laptop_apps("install", "off")
        self.assertFalse(icons.exists())
        self.laptop_apps("update", "on")
        pilot = ("files", "notes", "photos")
        self.assertEqual({path.name for path in icons.iterdir()},
                         {f"org.marshmallow.{app}.png" for app in pilot})
        for app in pilot:
            name = f"org.marshmallow.{app}"
            self.assertIn(f"\nIcon={name}\n", (menu / (name + ".desktop")).read_text())
            self.assertEqual((icons / (name + ".png")).read_bytes(),
                             (ROOT / "apps/native/icons" / (app + ".png")).read_bytes())
            self.assertTrue((bundle / "apps/native/icons" / (app + ".svg")).is_file())
        self.assertIn("\nIcon=office-calendar\n",
                      (menu / "org.marshmallow.calendar.desktop").read_text())

        custom = icons / "org.marshmallow.files.png"
        custom.write_bytes(b"my own icon")
        (icons / "org.marshmallow.notes.png").unlink()
        self.laptop_manage("update")
        self.assertEqual(custom.read_bytes(), b"my own icon")
        self.assertFalse((icons / "org.marshmallow.notes.png").exists())
        self.laptop_apps("update", "off")
        self.assertEqual(list(icons.iterdir()), [custom])
        self.laptop_manage("remove")
        self.assertEqual(custom.read_bytes(), b"my own icon")

    def test_no_apps_is_kept_in_the_receipt_until_turned_on_and_preserves_edits(self):
        menu = self.home / "data/applications"
        receipt = self.home / ".local/share/marshmallow-laptop" / ts.STANDALONE_PRODUCT / ts.RECEIPT
        self.laptop_apps("install", "off")
        self.assertEqual(list(menu.glob("org.marshmallow.*.desktop")) if menu.exists() else [], [])
        record = json.loads(receipt.read_bytes())
        self.assertIs(record["menu_off"], True)
        self.assertEqual(record["menu"], [])
        self.assertIn("앱 메뉴 등록을 껐습니다", self.report())
        self.assertIn("꺼짐", self.laptop_manage("status"))
        # A plain update follows the receipt, even for apps it never offered.
        self.laptop_manage("update")
        self.assertEqual(list(menu.glob("org.marshmallow.*.desktop")) if menu.exists() else [], [])
        # Turning it back on offers every app, the task manager included.
        output = self.laptop_apps("update", "on")
        self.assertIn("앱 메뉴 등록 켬", output)
        processes = menu / "org.marshmallow.processes.desktop"
        entry = configparser.ConfigParser(interpolation=None)
        entry.read(processes)
        self.assertEqual(shlex.split(entry["Desktop Entry"]["Exec"])[-3:], ["-m", "apps.native", "processes"])
        self.assertNotIn("menu_off", json.loads(receipt.read_bytes()))
        report = self.report()
        self.assertIn("작업 관리자", next(line for line in report.splitlines() if line.startswith("[앱 메뉴]")))
        edited = menu / "org.marshmallow.notes.desktop"
        edited.write_text("mine")
        self.assertIn("[앱 메뉴 보존] 마시멜로 메모", self.report())
        # Turning it off again retires only unchanged entries this tool owns.
        self.laptop_apps("update", "off")
        self.assertEqual(set(menu.iterdir()), {edited})
        self.laptop_apps("update", "on")
        self.assertTrue(processes.is_file())
        self.assertEqual(edited.read_text(), "mine")
        self.laptop_manage("remove")
        self.assertEqual(set(menu.iterdir()), {edited})

    def test_menu_choice_cannot_change_on_reinstall_or_without_a_session_payload(self):
        self.laptop_manage("install")
        self.assertIn("update", self.laptop_apps("install", "off", success=False))
        self.assertTrue((self.home / "data/applications/org.marshmallow.calculator.desktop").is_file())
        result = subprocess.run([sys.executable, "-B", str(ROOT / "touch_session.py"), "update",
                                 "--standalone", "--no-menu"], env=self.env, capture_output=True, text=True,
                                timeout=20)
        self.assertEqual(result.returncode, 2)
        self.assertIn("--session-bin-dir", result.stderr)
        receipt = self.home / ".local/share/marshmallow-laptop" / ts.STANDALONE_PRODUCT / ts.RECEIPT
        record = json.loads(receipt.read_bytes())
        for value in ("yes", 1):
            with self.subTest(menu_off=value):
                receipt.write_bytes(ts.json_bytes({**record, "menu_off": value}))
                self.assertIn("예상하지 않은 설치 기록", self.laptop_manage("status", success=False))

    def test_app_options_belong_to_install_and_update_only(self):
        import laptop

        for argv in (["install", "--apps", "--no-apps"], ["check", "--no-apps"], ["status", "--apps"]):
            with self.subTest(argv=argv), patch("sys.stderr", new_callable=io.StringIO), \
                    self.assertRaises(SystemExit) as invalid:
                laptop.main(argv)
            self.assertEqual(invalid.exception.code, 2)

    def test_update_registers_apps_for_a_pre_menu_receipt_and_pins_the_xdg_root(self):
        self.laptop_manage("install")
        base = self.home / ".local/share/marshmallow-laptop" / ts.STANDALONE_PRODUCT
        receipt = base / ts.RECEIPT
        record = json.loads(receipt.read_bytes())
        # A previous laptop release owned the bundle alone.
        old = {key: record[key] for key in ("format", "version", "config")}
        old["units"] = {"bundle": record["units"]["bundle"]}
        receipt.write_bytes(ts.json_bytes(old))
        menu = self.home / "data/applications"
        for path in menu.glob("org.marshmallow.*.desktop"):
            path.unlink()
        self.laptop_manage("update")
        entry = menu / "org.marshmallow.processes.desktop"
        self.assertTrue(entry.is_file())
        other = self.home / "other/applications"
        other.mkdir(parents=True)
        copy = other / entry.name
        copy.write_bytes(entry.read_bytes())
        with patch.dict(self.env, XDG_DATA_HOME=str(other.parent)):
            self.assertIn("XDG_DATA_HOME", self.laptop_manage("remove", success=False))
        self.assertEqual(copy.read_bytes(), entry.read_bytes())
        self.laptop_manage("remove")
        self.assertFalse(entry.exists())
        self.assertTrue(copy.exists())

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
            with patch("sys.stdout", new_callable=io.StringIO) as messages:
                laptop.defaults()
            for chord in ("Super+A", "Super+C", "Super+E"):
                self.assertIn(chord, messages.getvalue())
            conf = self.home / "config/marshmallow/compositor.toml"
            active = [line.strip() for line in conf.read_text().splitlines() if not line.lstrip().startswith("#")]
            self.assertIn('keys = "XF86AudioRaiseVolume"', active)
            self.assertNotIn('keys = "XF86MonBrightnessUp"', active)
            conf.write_text("custom")
            with patch("sys.stdout", new_callable=io.StringIO) as messages:
                laptop.defaults()
            self.assertNotIn("Super+A", messages.getvalue())
            self.assertEqual(conf.read_text(), "custom")

    def first_check(self):
        import laptop
        env = dict(self.env, PATH=str(self.bins), XDG_DATA_DIRS=str(self.home / "share"))
        with patch.dict(os.environ, env, clear=True), patch("sys.stdout", new_callable=io.StringIO) as output:
            laptop.requirements(False, False)
        return output.getvalue()

    def test_optional_lock_commands_and_hangul_profile_checked_without_launching_them(self):
        for command in ("qs", "busctl", "python3"):
            self.script(command, "available")
        initial = self.first_check()
        for package in ("fcitx5", "fcitx5-hangul", "swaylock", "swayidle"):
            with self.subTest(package=package):
                self.assertIn("[선택 누락] " + package, initial)
        self.script("swaylock", "unused")
        self.script("fcitx5", "unused")
        engine = self.home / "share/fcitx5/inputmethod/hangul.conf"
        engine.parent.mkdir(parents=True)
        engine.write_text("[InputMethod]\nName=Hangul\n")
        profile = self.home / "config/fcitx5/profile"
        profile.parent.mkdir(parents=True)
        profile.write_text("[Groups/0]\nName=hangul\n[Groups/0/Items/0]\nName=keyboard-kr\n")
        partial = self.first_check()
        self.assertIn("[선택 누락] swayidle", partial)
        self.assertNotIn("[선택 누락] swaylock", partial)
        self.assertNotIn("[선택 누락] fcitx5-hangul", partial)
        self.assertIn("한글 입력기를 추가", partial)
        self.script("swayidle", "unused")
        registered = "[Groups/0/Items/1]\nName=hangul\nLayout=\n"
        profile.write_text(registered)
        ready = self.first_check()
        self.assertNotIn("[선택 누락] swayidle", ready)
        self.assertIn("한글 입력기 등록 확인", ready)
        self.assertEqual(profile.read_text(), registered)

    def test_missing_application_modules_report_the_affected_apps_and_packages(self):
        for command in ("qs", "busctl", "python3"):
            self.script(command, "available")
        # The desktop interpreter starts with -E -s, not the installer's
        # flags. Give it an empty site regardless of the test runner's Qt.
        bare = self.home / "empty"
        venv.EnvBuilder(with_pip=False, symlinks=True).create(bare)
        result = subprocess.run([bare / "bin/python3", "-B", "-c",
                                 "import laptop; laptop.requirements(False, False)"],
                                env=dict(self.env, PATH=str(self.bins)), cwd=ROOT,
                                text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        for name, package in (("PDF", "pypdfium2"), ("음악", "mutagen"), ("동영상", "PySide6-Addons")):
            self.assertTrue(any(name in line and package in line for line in result.stdout.splitlines()),
                            result.stdout)
        self.assertIn("PySide6", result.stdout)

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

    def test_installed_login_finds_and_preserves_personal_flatpak_export(self):
        export = self.home / "data/flatpak/exports/share"
        entry = export / "applications/org.example.Notebook.desktop"
        entry.parent.mkdir(parents=True)
        original = "[Desktop Entry]\nType=Application\nName=Notebook\nExec=notebook\n"
        entry.write_text(original)
        self.laptop_manage("install")
        _, bundle, _ = self.laptop_paths()

        # Exercise the display-manager wrapper and the installed launcher, but
        # record the hand-off instead of starting a seat or a desktop session.
        for tool in ("qs", "busctl"):
            self.script(tool, "unused")
        guard = self.bins / "python3"
        guard.write_text('#!/bin/sh\nprintf "%s\\n" "$2" "$XDG_DATA_DIRS"\n')
        guard.chmod(0o755)
        prior = str(self.home / "preferred")
        env = dict(self.env, PATH=str(self.bins) + os.pathsep + os.defpath, XDG_DATA_DIRS=prior)
        wrapper = ROOT / "companion-shell/standalone/marshmallow-laptop-session"
        run = subprocess.run(["sh", wrapper], env=env, cwd=self.home, check=True,
                             capture_output=True, text=True, timeout=10)
        script, roots = run.stdout.splitlines()
        installed_guard = bundle / "companion-shell/standalone/compositor_start_guard.py"
        self.assertEqual(Path(script).resolve(), installed_guard.resolve())
        self.assertEqual(roots.split(os.pathsep)[:2], [prior, str(export)])
        self.laptop_manage("remove")
        self.assertEqual(entry.read_text(), original)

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
