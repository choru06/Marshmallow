#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Installer orchestration and read-only checks in temporary user profiles."""

import contextlib
import io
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

    def test_markers_match_the_installers_own_words(self):
        theme = (ROOT / "manage.py").read_text(encoding="utf-8")
        touch = (ROOT / "touch_session.py").read_text(encoding="utf-8")
        for text, markers in ((theme, (welcome.INTERRUPTED["theme"], welcome.DAMAGED["theme"])),
                              (touch, (welcome.INTERRUPTED["touch"], welcome.DAMAGED["touch"], welcome.TOUCH_STOPPED))):
            for marker in markers:
                self.assertIn(marker, text)
        for text in (theme, touch):
            self.assertIn(welcome.NOTHING_TO_RECOVER, text)
            self.assertIn(welcome.CLI_TRAILER, text)

    def test_interrupted_preview_is_recoverable_and_a_damaged_journal_is_not(self):
        for action in ("theme-install", "theme-remove", "touch-install", "touch-update", "touch-remove"):
            kind = action.partition("-")[0]
            self.assertEqual(welcome.recovery_action(action), kind + "-recover")
            plan = welcome.build_plan(action, root=self.source, env=self.env)
            for output, recoverable, words in (
                    ("중단했습니다. " + welcome.INTERRUPTED[kind] + " /stage", True, "중단된 작업 복구하기"),
                    ("중단했습니다. " + welcome.DAMAGED[kind] + " /stage", False, "직접 복구"),
                    ("중단했습니다. 같은 이름의 기존 항목이 있습니다.", False, "멈췄어요")):
                with self.subTest(action=action, words=words):
                    runner = Mock(return_value=subprocess.CompletedProcess([], 1, output))
                    result = welcome.run_plan(plan, apply=True, confirmed_removal=True, runner=runner, env=self.env)
                    self.assertEqual((result.ok, result.applied, result.recoverable), (False, False, recoverable))
                    self.assertIn(words, result.message)
                    self.assertEqual(runner.call_count, 1)
        # Only a dry run names a leftover the recover action can undo.
        runner = Mock(side_effect=[subprocess.CompletedProcess([], 0, "미리보기"),
                                   subprocess.CompletedProcess([], 1, welcome.INTERRUPTED["theme"])])
        plan = welcome.build_plan("theme-install", root=self.source, env=self.env)
        self.assertFalse(welcome.run_plan(plan, apply=True, runner=runner, env=self.env).recoverable)

    def test_recover_actions_only_recover(self):
        theme = welcome.build_plan("theme-recover", root=self.source, env=self.env)
        self.assertEqual(theme.command[2:], (str(self.source / "manage.py"), "recover",
                                             "--data-home", self.env["XDG_DATA_HOME"]))
        touch = welcome.build_plan("touch-recover", root=self.source, env=self.env)
        self.assertEqual(touch.command[2:], (str(self.source / "touch_session.py"), "recover",
                                             "--data-home", self.env["XDG_DATA_HOME"],
                                             "--config-home", self.env["XDG_CONFIG_HOME"]))
        self.assertEqual((theme.apply_flags, touch.apply_flags), (("--apply",), ("--apply",)))
        with self.assertRaises(ValueError):
            welcome.build_plan("touch-recover", root=self.source, env=self.env, gtk3=True)
        for outputs, apply, ok, pending, words in (
                (["복구 기록 /stage\n"], False, True, True, "되돌릴 수 있어요"),
                ([welcome.NOTHING_TO_RECOVER + "\n"], False, True, False, "복구할 중단 작업이 없어요"),
                (["복구 기록 /stage\n", "중단 작업의 복구를 완료했습니다.\n"], True, True, False, "복구했어요"),
                (["복구 기록 /stage\n", "중단했습니다. 복구 경로에 다른 항목이 있습니다.\n"], True, False, False, "복구하지 못했어요"),
                (["중단했습니다. " + welcome.DAMAGED["theme"] + "\n"], True, False, False, "직접 복구")):
            with self.subTest(words=words):
                runner = Mock(side_effect=[subprocess.CompletedProcess([], 0 if ok or index < len(outputs) - 1 else 1, text)
                                           for index, text in enumerate(outputs)])
                result = welcome.run_plan(theme, apply=apply, runner=runner, env=self.env)
                self.assertEqual((result.ok, result.pending, result.recoverable), (ok, pending, False))
                self.assertEqual(result.applied, apply and ok)
                self.assertIn(words, result.message)

    def test_touch_removal_stops_a_running_shell_itself(self):
        plan = welcome.build_plan("touch-remove", root=self.source, env=self.env)
        self.assertEqual(plan.apply_flags, ("--apply", "--stop-shell"))
        self.assertEqual(welcome.build_plan("theme-remove", root=self.source, env=self.env).apply_flags, ("--apply",))
        self.assertIn("실행 중이면 먼저 종료", plan.summary)
        for output, words in ((welcome.TOUCH_STOPPED + "\n제거를 완료했습니다.\n", "종료하고 제거했어요"),
                              ("제거를 완료했습니다.\n", "작업을 마쳤어요")):
            runner = Mock(side_effect=[subprocess.CompletedProcess([], 0, "제거 미리보기\n"),
                                       subprocess.CompletedProcess([], 0, output)])
            result = welcome.run_plan(plan, apply=True, confirmed_removal=True, runner=runner, env=self.env)
            self.assertTrue(result.ok and result.applied)
            self.assertIn(words, result.message)
            self.assertNotIn("--stop-shell", runner.call_args_list[0].args[0])
            self.assertEqual(runner.call_args_list[1].args[0][-2:], ["--apply", "--stop-shell"])

    def test_running_touch_shell_is_reported_without_writing(self):
        self.assertFalse(self.report().touch_running)
        self.assertTrue(self.report(touch_running=True).touch_running)
        data = Path(self.env["XDG_DATA_HOME"])
        shell = data / "marshmallow-touch" / welcome.TOUCH_VERSION / "companion-shell/shell.qml"
        proc = self.root / "proc"
        (proc / "100").mkdir(parents=True)
        (proc / "100/exe").symlink_to("/usr/bin/qs")
        (proc / "100/cmdline").write_bytes(b"\0".join(map(os.fsencode, ("qs", "--no-duplicate", "--path", str(shell)))) + b"\0")
        with patch.object(session, "PROC", proc):
            self.assertTrue(self.report().touch_running)
            self.assertFalse(self.report(platform="darwin").touch_running)
            (proc / "100/cmdline").write_bytes(b"qs\0--path\0/elsewhere/shell.qml\0")
            self.assertFalse(self.report().touch_running)
        self.assertFalse(data.exists())
        self.assertIn("touch_running", json.loads(json.dumps(welcome.asdict(self.report()))))

    def test_terminal_only_apply_advice_is_left_out_of_the_window(self):
        for trailer in ("미리보기입니다. 변경하려면 --apply를 추가하세요.", "미리보기입니다. 실행하려면 --apply를 추가하세요.",
                        "미리보기입니다. 복구만 적용하려면 recover --apply를 실행하세요."):
            self.assertTrue(trailer.startswith(welcome.CLI_TRAILER))
            runner = Mock(return_value=subprocess.CompletedProcess([], 0, "추가 icons/MarshmallowPaper\n" + trailer + "\n"))
            plan = welcome.build_plan("theme-install", root=self.source, env=self.env)
            result = welcome.run_plan(plan, runner=runner, env=self.env)
            self.assertEqual(result.output, "추가 icons/MarshmallowPaper\n")
        # Guidance that carries a command the user needs is kept.
        hint = "중단했습니다. 복구하세요:\n  python3 touch_session.py recover --apply --discard-damaged-journal\n"
        runner = Mock(return_value=subprocess.CompletedProcess([], 1, hint))
        self.assertEqual(welcome.run_plan(plan, runner=runner, env=self.env).output, hint)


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
                   "MARSHMALLOW_COMPOSITOR": "niri", "NIRI_SOCKET": str(root / "niri"),
                   # Without this, a daemon built in this checkout replaces the fixture.
                   "MARSHMALLOW_DAEMON": str(bin_dir / "marshmallow-daemon")}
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

    def install(self):
        plan = welcome.build_plan("touch-install", root=self.source, env=self.env)
        result = welcome.run_plan(plan, apply=True, env=self.env)
        self.assertTrue(result.ok, result.output)

    def interrupt(self, module, function, *arguments):
        """Run the real installer and leave it between two moves, with no exception cleanup."""
        code = ("import os, sys\nsys.path.insert(0, sys.argv[1])\nimport " + module + " as tool\n"
                "real = tool." + function + "\n"
                "def cut(*args, **kwargs):\n    real(*args, **kwargs)\n    os._exit(73)\n"
                "tool." + function + " = cut\nsys.argv = sys.argv[1:]\ntool.run()\n")
        result = subprocess.run([sys.executable, "-B", "-c", code, str(self.source), *arguments],
                                env=self.env, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 73, result.stderr)

    def test_interrupted_touch_install_is_recovered_from_the_window_actions(self):
        roots = ("--data-home", str(self.data), "--config-home", self.env["XDG_CONFIG_HOME"])
        self.interrupt("touch_session", "stage_item", "install", "--apply", *roots)
        journal = self.data / "marshmallow-touch" / session.JOURNAL
        self.assertTrue(journal.is_file())
        install = welcome.build_plan("touch-install", root=self.source, env=self.env)
        stuck = welcome.run_plan(install, env=self.env)
        self.assertEqual((stuck.ok, stuck.recoverable, stuck.phase), (False, True, "preview"))
        self.assertTrue(journal.is_file())
        recover = welcome.build_plan("touch-recover", root=self.source, env=self.env)
        preview = welcome.run_plan(recover, env=self.env)
        self.assertTrue(preview.ok and preview.pending and journal.is_file(), preview.output)
        self.assertNotIn("--apply", preview.output)
        result = welcome.run_plan(recover, apply=True, env=self.env)
        self.assertTrue(result.ok and result.applied, result.output)
        self.assertFalse(journal.exists())
        self.assertFalse((self.data / welcome.TOUCH_RECEIPT).exists())
        again = welcome.run_plan(recover, apply=True, env=self.env)
        self.assertTrue(again.ok and not again.pending)
        self.assertIn("복구할 중단 작업이 없어요", again.message)
        self.install()

    def test_damaged_touch_journal_needs_manual_recovery(self):
        roots = ("--data-home", str(self.data), "--config-home", self.env["XDG_CONFIG_HOME"])
        self.interrupt("touch_session", "stage_item", "install", "--apply", *roots)
        journal = self.data / "marshmallow-touch" / session.JOURNAL
        journal.write_bytes(b"")
        for action in ("touch-install", "touch-recover"):
            result = welcome.run_plan(welcome.build_plan(action, root=self.source, env=self.env),
                                      apply=True, env=self.env)
            self.assertEqual((result.ok, result.applied, result.recoverable), (False, False, False), action)
            self.assertIn("직접 복구", result.message)
            self.assertIn("--discard-damaged-journal", result.output)
        self.assertEqual(journal.read_bytes(), b"")

    def test_remove_stops_a_running_shell_and_leaves_it_closed(self):
        self.install()
        bundle = self.data / "marshmallow-touch" / welcome.TOUCH_VERSION
        argv = ["touch_session.py", "remove", "--apply", "--stop-shell",
                "--data-home", str(self.data), "--config-home", self.env["XDG_CONFIG_HOME"]]
        output = io.StringIO()

        def stop(shell, **options):
            self.assertEqual(shell, bundle / "companion-shell/shell.qml")
            self.assertTrue(bundle.is_dir())  # Stopped before the files move.
            return True

        with patch.object(sys, "argv", argv), patch.dict(os.environ, self.env), \
                patch.object(session, "stop_shells", side_effect=stop) as stopped, \
                patch.object(session, "relaunch_shell") as relaunch, contextlib.redirect_stdout(output):
            session.run()
        stopped.assert_called_once()
        relaunch.assert_not_called()
        self.assertIn(welcome.TOUCH_STOPPED, output.getvalue().splitlines())
        self.assertFalse(bundle.exists())
        for arguments in (("remove", "--stop-shell"), ("install", "--apply", "--stop-shell"),
                          ("update", "--apply", "--stop-shell")):
            result = subprocess.run([sys.executable, "-B", str(ROOT / "touch_session.py"), *arguments, *argv[4:]],
                                    env=self.env, capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 2, arguments)
            self.assertIn("--stop-shell", result.stderr)

    def test_window_removal_works_with_no_shell_running(self):
        self.install()
        plan = welcome.build_plan("touch-remove", root=self.source, env=self.env)
        result = welcome.run_plan(plan, apply=True, confirmed_removal=True, env=self.env)
        self.assertTrue(result.ok and result.applied, result.output)
        self.assertNotIn(welcome.TOUCH_STOPPED, result.output)
        self.assertFalse((self.data / welcome.TOUCH_RECEIPT).exists())


class ThemeRecoveryFlowTests(unittest.TestCase):
    """The real manage.py and its packaged data, on a disposable profile."""

    def test_interrupted_theme_install_is_recovered_from_the_window_actions(self):
        temp = tempfile.TemporaryDirectory(prefix="marshmallow start recover ")
        self.addCleanup(temp.cleanup)
        data = Path(temp.name) / "data"
        env = {"PATH": os.defpath, "LC_ALL": "C.UTF-8", "HOME": str(Path(temp.name) / "home"),
               "XDG_DATA_HOME": str(data), "XDG_CONFIG_HOME": str(Path(temp.name) / "config")}
        code = ("import os, sys\nsys.path.insert(0, sys.argv[1])\nimport manage\nreal = manage.move_new\n"
                "def cut(src, dst):\n    real(src, dst)\n"
                "    if dst.name == manage.UNITS[0].name:\n        os._exit(73)\n"
                "manage.move_new = cut\nsys.argv = ['manage.py', 'install', '--apply']\nmanage.run()\n")
        cut = subprocess.run([sys.executable, "-B", "-c", code, str(ROOT)], env=env, capture_output=True, text=True)
        self.assertEqual(cut.returncode, 73, cut.stderr)
        stage, = data.glob(".marshmallow-stage-*")
        install = welcome.build_plan("theme-install", env=env)
        stuck = welcome.run_plan(install, apply=True, env=env)
        self.assertEqual((stuck.ok, stuck.applied, stuck.recoverable, stuck.phase), (False, False, True, "preview"))
        self.assertTrue(stage.exists())
        result = welcome.run_plan(welcome.build_plan("theme-recover", env=env), apply=True, env=env)
        self.assertTrue(result.ok and result.applied and not result.recoverable, result.output)
        self.assertFalse(list(data.glob(".marshmallow-*")))
        self.assertFalse(welcome.inspect_environment(env=env, gui_available=False).theme_recorded)
        result = welcome.run_plan(install, apply=True, env=env)
        self.assertTrue(result.ok and result.applied, result.output)
        self.assertTrue((data / welcome.THEME_RECEIPT).is_file())


if __name__ == "__main__":
    unittest.main()
