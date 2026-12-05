#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Installer orchestration and read-only checks in temporary user profiles."""

import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import start_here as welcome
import touch_session as session


class StartHereTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="marshmallow start ")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "theme source with spaces"
        self.source.mkdir()
        (self.source / "data").mkdir()
        (self.source / "manage.py").write_text("", encoding="utf-8")
        (self.source / "touch_session.py").write_text("", encoding="utf-8")
        (self.source / "companion-shell").mkdir()
        (self.source / "companion-shell/start.sh").write_text("", encoding="utf-8")
        self.env = dict(os.environ, HOME=str(self.root / "user home"),
                        XDG_DATA_HOME=str(self.root / "data with spaces"),
                        XDG_CONFIG_HOME=str(self.root / "config with spaces"),
                        XDG_CURRENT_DESKTOP="KDE", WAYLAND_DISPLAY="", PATH="")
        self.version_runner = Mock(return_value=subprocess.CompletedProcess([], 0, "plasmashell 6.8.3\n", ""))

    def report(self, **kwargs):
        options = dict(root=self.source, env=self.env, platform="linux",
                       which=lambda name: "/bin/" + name, runner=self.version_runner,
                       gui_available=False)
        options.update(kwargs)
        return welcome.inspect_environment(**options)

    def test_read_only_check_never_creates_user_folders(self):
        report = self.report()
        self.assertTrue(report.theme_ready)
        self.assertFalse(report.gui_available)
        self.assertFalse(report.touch_ready)
        self.assertFalse(Path(self.env["HOME"]).exists())
        self.assertFalse(Path(self.env["XDG_DATA_HOME"]).exists())
        self.assertFalse(Path(self.env["XDG_CONFIG_HOME"]).exists())

    def test_missing_plasma_or_wrong_major_blocks_theme(self):
        self.assertFalse(self.report(which=lambda _: None).theme_ready)
        self.version_runner.return_value = subprocess.CompletedProcess([], 0, "plasmashell 5.27.12\n", "")
        self.assertFalse(self.report().theme_ready)

    def test_missing_gui_does_not_block_standard_library_check(self):
        result = subprocess.run([sys.executable, "-B", str(ROOT / "start_here.py"), "--check", "--json"],
                                env=self.env, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("checks", json.loads(result.stdout))
        self.assertFalse(Path(self.env["HOME"]).exists())

    def test_touch_requires_socket_metadata_and_both_commands(self):
        runtime = self.root / "runtime"
        runtime.mkdir()
        (runtime / "wayland-0").touch()
        self.env.update(XDG_RUNTIME_DIR=str(runtime), WAYLAND_DISPLAY="wayland-0")
        self.assertFalse(self.report().touch_ready)
        # The runner can prohibit AF_UNIX sockets. Simulate only the socket
        # metadata; the regular-file case above must still be rejected.
        with patch("start_here.stat.S_ISSOCK", return_value=True):
            self.assertTrue(self.report().touch_ready)
            for missing in ("qs", "python3", "busctl"):
                with self.subTest(missing=missing):
                    self.assertFalse(self.report(which=lambda name: None if name == missing else "/bin/" + name).touch_ready)
            self.env["XDG_CURRENT_DESKTOP"] = "GNOME"
            self.env["KDE_FULL_SESSION"] = "false"
            self.assertFalse(self.report().touch_ready)

    def test_invalid_xdg_paths_block_without_writing(self):
        self.env["XDG_DATA_HOME"] = "relative-path"
        self.assertFalse(self.report().theme_ready)
        with self.assertRaisesRegex(ValueError, "절대 경로"):
            welcome.build_plan("theme-install", root=self.source, env=self.env)

    def test_failed_dry_run_never_applies(self):
        runner = Mock(return_value=subprocess.CompletedProcess([], 1, "사용자가 바꾼 파일이 있어요."))
        plan = welcome.build_plan("theme-install", root=self.source, env=self.env)
        result = welcome.run_plan(plan, apply=True, runner=runner, env=self.env)
        self.assertFalse(result.ok)
        self.assertFalse(result.applied)
        self.assertEqual(result.phase, "preview")
        self.assertEqual(runner.call_count, 1)
        self.assertNotIn("--apply", runner.call_args.args[0])

    def test_apply_gets_fresh_preview_and_propagates_failure(self):
        runner = Mock(side_effect=[subprocess.CompletedProcess([], 0, "미리보기"),
                                   subprocess.CompletedProcess([], 1, "복구 자료 위치")])
        plan = welcome.build_plan("theme-install", root=self.source, env=self.env)
        result = welcome.run_plan(plan, apply=True, runner=runner, env=self.env)
        self.assertFalse(result.ok)
        self.assertEqual(result.phase, "apply")
        self.assertIn("복구", result.output)
        self.assertEqual(runner.call_count, 2)
        self.assertNotIn("--apply", runner.call_args_list[0].args[0])
        self.assertEqual(runner.call_args_list[1].args[0][-1], "--apply")

    def test_paths_with_spaces_work_and_receipt_is_read_again(self):
        (self.source / "manage.py").write_text(
            "import argparse\nfrom pathlib import Path\n"
            "p=argparse.ArgumentParser(); p.add_argument('action'); p.add_argument('--data-home'); p.add_argument('--apply', action='store_true'); a=p.parse_args()\n"
            "if a.apply:\n p=Path(a.data_home); p.mkdir(parents=True); (p/'.marshmallow-0.1.0.receipt.json').write_text('{}')\n"
            "print(a.data_home)\n", encoding="utf-8")
        self.assertFalse(self.report().theme_recorded)
        plan = welcome.build_plan("theme-install", root=self.source, env=self.env)
        result = welcome.run_plan(plan, apply=True, env=self.env)
        self.assertTrue(result.ok, result.output)
        self.assertTrue(result.applied)
        self.assertIn(self.env["XDG_DATA_HOME"], result.output)
        self.assertTrue(self.report().theme_recorded)

    def test_autostart_is_opt_in(self):
        plan = welcome.build_plan("touch-install", root=self.source, env=self.env)
        self.assertNotIn("--autostart", plan.command)
        self.assertNotIn("--desktop-font", plan.command)
        self.assertNotIn("--gtk3", plan.command)
        enabled = welcome.build_plan("touch-install", root=self.source, env=self.env, autostart=True)
        self.assertIn("--autostart", enabled.command)

    def test_removal_needs_acknowledgement_and_remains_receipt_based(self):
        runner = Mock(return_value=subprocess.CompletedProcess([], 0, "제거 미리보기"))
        plan = welcome.build_plan("theme-remove", root=self.source, env=self.env)
        result = welcome.run_plan(plan, apply=True, runner=runner)
        self.assertFalse(result.ok)
        self.assertEqual(result.phase, "confirmation")
        runner.assert_not_called()
        result = welcome.run_plan(plan, apply=True, confirmed_removal=True, runner=runner)
        self.assertTrue(result.ok)
        self.assertEqual(runner.call_count, 2)
        self.assertIn("remove", plan.command)
        self.assertIn("먼저 다른 테마", plan.summary)

    def test_settings_fallback_is_explicit(self):
        self.assertIsNone(welcome.settings_command(lambda _: None))
        self.assertEqual(welcome.settings_command(lambda _: "/bin/kcmshell6"), ["/bin/kcmshell6", "kcm_lookandfeel"])

    def test_desktop_launcher_uses_its_actual_location(self):
        # The Python bootstrap receives %k as one argument, never as shell text.
        desktop = self.source / "start-here.desktop"
        desktop.write_text((ROOT / "start-here.desktop").read_text(encoding="utf-8"), encoding="utf-8")
        (self.source / "start_here.py").write_text("print('correct adjacent script')\n", encoding="utf-8")
        line = next(line[5:] for line in desktop.read_text().splitlines() if line.startswith("Exec="))
        argv = shlex.split(line)
        argv[0] = sys.executable
        for location in (str(desktop), desktop.as_uri()):
            result = subprocess.run([location if arg == "%k" else arg for arg in argv],
                                    cwd=self.root, capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("correct adjacent script", result.stdout)

    def test_update_previews_details_and_restarts_only_on_apply(self):
        runner = Mock(return_value=subprocess.CompletedProcess([], 0, "미리보기입니다."))
        preview = welcome.preview_touch_update(root=self.source, env=self.env, runner=runner)
        self.assertTrue(preview.pending)
        self.assertFalse(preview.applied)
        self.assertEqual(runner.call_count, 1)
        command = runner.call_args.args[0]
        self.assertEqual(command[2:4], [str(self.source / "touch_session.py"), "update"])
        self.assertIn("--details", command)
        self.assertNotIn("--apply", command)
        self.assertNotIn("--restart", command)
        runner.reset_mock()
        welcome.apply_touch_update(root=self.source, env=self.env, runner=runner)
        self.assertEqual(runner.call_count, 2)
        self.assertNotIn("--apply", runner.call_args_list[0].args[0])
        self.assertEqual(runner.call_args_list[1].args[0][-2:], ["--apply", "--restart"])
        with self.assertRaises(ValueError):
            welcome.build_plan("touch-update", root=self.source, env=self.env, autostart=True)

    def test_update_reports_restart_outcome_truthfully(self):
        for marker in (welcome.TOUCH_UNCHANGED, welcome.TOUCH_UPDATED, welcome.TOUCH_RESTARTED):
            self.assertIn(marker, (ROOT / "touch_session.py").read_text(encoding="utf-8"))
        for code, output, ok, applied, words in (
                (0, welcome.TOUCH_UPDATED + "\n" + welcome.TOUCH_RESTARTED, True, True, "다시 시작했어요"),
                (1, welcome.TOUCH_UPDATED + "\n다시 시작 실패", False, True, "다시 시작하지 못했어요"),
                (1, "설치 이후 내용이 변경됐습니다.", False, False, "작업이 끝나지 않았어요")):
            with self.subTest(words=words):
                runner = Mock(side_effect=[subprocess.CompletedProcess([], 0, "미리보기"),
                                           subprocess.CompletedProcess([], code, output)])
                result = welcome.apply_touch_update(root=self.source, env=self.env, runner=runner)
                self.assertEqual((result.ok, result.applied, result.pending), (ok, applied, False))
                self.assertIn(words, result.message)



class StandalonePreflightTests(unittest.TestCase):
    def test_gesture_uses_fixed_ipc_target_and_rejects_unknown_actions(self):
        with tempfile.TemporaryDirectory() as folder:
            bin_dir = Path(folder)
            qs = bin_dir / "qs"
            qs.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\"\n")
            qs.chmod(0o755)
            env = {"PATH": str(bin_dir) + os.pathsep + os.defpath, "MARSHMALLOW_STANDALONE": "1"}
            script = ROOT / "companion-shell/standalone/gesture.sh"
            def call(*args):
                return subprocess.run(["/bin/sh", str(script), *args], env=env, capture_output=True, text=True)
            result = call("windows", "DP-1")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.splitlines(), ["ipc", "--path", str(ROOT / "companion-shell/shell.qml"), "call", "marshmallow", "gesture", "windows", "DP-1"])
            self.assertEqual(call("session").returncode, 2)
            env.pop("MARSHMALLOW_STANDALONE")
            self.assertEqual(call("windows").returncode, 1)

    def test_preflight_rejects_regular_file_and_accepts_session_sockets(self):
        import socket
        with tempfile.TemporaryDirectory(prefix="mm-preflight-") as directory:
            root = Path(directory)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            for name in ("qs", "python3", "busctl", "marshmallow-daemon"):
                path = bin_dir / name
                path.write_text("#!/bin/sh\nexit 99\n")
                path.chmod(0o755)
            env = {"PATH": str(bin_dir) + os.pathsep + os.defpath,
                   "XDG_RUNTIME_DIR": directory, "WAYLAND_DISPLAY": "wayland-0",
                   "MARSHMALLOW_COMPOSITOR": "niri", "NIRI_SOCKET": str(root / "niri")}
            script = ROOT / "companion-shell/standalone/start.sh"
            def check():
                return subprocess.run(["/bin/sh", str(script), "--check"], env=env,
                                      capture_output=True, text=True, check=False)
            (root / "wayland-0").touch()
            self.assertNotEqual(check().returncode, 0)
            (root / "wayland-0").unlink()
            with socket.socket(socket.AF_UNIX) as display, socket.socket(socket.AF_UNIX) as ipc:
                display.bind(str(root / "wayland-0"))
                ipc.bind(str(root / "niri"))
                result = check()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("compositor: niri", result.stdout)
                result = subprocess.run(["/bin/sh", str(script), "--probe"], env=env, capture_output=True, text=True)
                self.assertEqual(result.returncode, 99, result.stderr)
                env["MARSHMALLOW_COMPOSITOR"] = "labwc"
                self.assertEqual(check().returncode, 0)
                env["MARSHMALLOW_COMPOSITOR"] = "unknown"
                self.assertNotEqual(check().returncode, 0)
                env["MARSHMALLOW_COMPOSITOR"] = "hyprland"
                env["HYPRLAND_INSTANCE_SIGNATURE"] = "../bad"
                self.assertNotEqual(check().returncode, 0)
                env["HYPRLAND_INSTANCE_SIGNATURE"] = "fixture"
                ipc_dir = root / "hypr/fixture"
                ipc_dir.mkdir(parents=True)
                with socket.socket(socket.AF_UNIX) as requests, socket.socket(socket.AF_UNIX) as events:
                    requests.bind(str(ipc_dir / ".socket.sock"))
                    events.bind(str(ipc_dir / ".socket2.sock"))
                    result = check()
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn("compositor: hyprland", result.stdout)


class TouchUpdateFlowTests(unittest.TestCase):
    """The real touch_session.py, run on a disposable distribution and profile."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="marshmallow start update ")
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.source = root / "새 배포 폴더"
        folders = {"companion-shell": "start.sh", "native-notifications": "helper.py", "apps/styles": "a.qss"}
        for name in session.BUNDLE_FILES:
            path = self.source / name / folders[name] if name in folders else self.source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            if name in ("touch_session.py", "manage.py"):
                shutil.copy2(ROOT / name, path)
            else:
                path.write_text("fixture\n", encoding="utf-8")
        self.data = root / "data"
        self.env = {"PATH": os.defpath, "LC_ALL": "C.UTF-8", "HOME": str(root / "home"),
                    "XDG_DATA_HOME": str(self.data), "XDG_CONFIG_HOME": str(root / "config")}

    def check(self):
        return welcome.check_touch_update(root=self.source, env=self.env)

    def test_check_preview_and_apply(self):
        state = self.check()
        self.assertEqual((state.installed, state.pending, state.preview), (False, False, None))
        self.assertFalse(self.data.exists())
        install = welcome.build_plan("touch-install", root=self.source, env=self.env)
        result = welcome.run_plan(install, apply=True, env=self.env)
        self.assertTrue(result.ok, result.output)
        state = self.check()
        self.assertTrue(state.installed and state.preview.ok, state.preview.output)
        self.assertFalse(state.pending)

        (self.source / "companion-shell/New.qml").write_text("new\n", encoding="utf-8")
        installed = self.data / "marshmallow-touch" / welcome.TOUCH_VERSION / "companion-shell/New.qml"
        state = self.check()
        self.assertTrue(state.pending, state.preview.output)
        self.assertIn("New.qml", state.preview.output)
        self.assertFalse(installed.exists())
        result = welcome.apply_touch_update(root=self.source, env=self.env)
        self.assertTrue(result.ok and result.applied, result.output)
        self.assertIn(welcome.TOUCH_UPDATED, result.output)
        # Nothing was running, so nothing is started on the user's behalf.
        self.assertIn("다음에 열 때부터", result.message)
        self.assertTrue(installed.is_file())
        self.assertFalse(self.check().pending)

    def test_changed_installed_shell_is_preserved(self):
        install = welcome.build_plan("touch-install", root=self.source, env=self.env)
        self.assertTrue(welcome.run_plan(install, apply=True, env=self.env).ok)
        mine = self.data / "marshmallow-touch" / welcome.TOUCH_VERSION / "companion-shell/start.sh"
        mine.write_text("my edit\n", encoding="utf-8")
        result = welcome.apply_touch_update(root=self.source, env=self.env)
        self.assertEqual((result.ok, result.applied, result.phase), (False, False, "preview"))
        self.assertEqual(mine.read_text(encoding="utf-8"), "my edit\n")


if __name__ == "__main__":
    unittest.main()
