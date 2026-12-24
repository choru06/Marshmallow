#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Every test file runs in CI, and the helpers keep to the Python 3.9 grammar doctor.py promises."""
import ast
import fnmatch
from pathlib import Path, PurePosixPath
import re
import shlex
import unittest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github/workflows"
# Files that need a desktop runtime the hosted runners do not have.
LOCAL_ONLY = {
    "tests/shell_smoke.py": "needs Quickshell and kwin_wayland",
}
# Python that runs on the user's machine: the touch shell helpers and the installers.
HELPERS = ("manage.py", "touch_session.py", "companion-shell/**/*.py", "apps/**/*.py",
           "native-notifications/**/*.py")


def workflow_paths():
    paths = set()
    for workflow in WORKFLOWS.glob("*.yml"):
        paths.update(re.findall(r"tests/[A-Za-z0-9_*.-]+\.(?:py|js)", workflow.read_text(encoding="utf-8")))
    return paths


def native_test_commands(source):
    # The workflow uses literal shell blocks. Only count test invocations
    # in run steps, not paths mentioned in triggers, comments or diagnostics.
    for block in re.findall(r"^        run: \|\n((?:          .*\n)+)", source, re.MULTILINE):
        for line in block.splitlines():
            command = line.strip()
            if command.startswith(("node --test ", "python3 -B ", '"$RUNNER_TEMP/')):
                yield shlex.split(command)


class CoverageTests(unittest.TestCase):
    def test_every_test_file_runs_in_a_workflow(self):
        patterns = workflow_paths()
        files = sorted(path.relative_to(ROOT).as_posix() for pattern in ("test_*.py", "test_*.js", "shell_*.py", "verify.py")
                       for path in (ROOT / "tests").glob(pattern))
        self.assertTrue(files)
        missing = [name for name in files if name not in LOCAL_ONLY
                   and not any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns)]
        self.assertEqual(missing, [], "add these to a workflow or to LOCAL_ONLY with a reason")
        for name in LOCAL_ONLY:
            self.assertTrue((ROOT / name).is_file(), name)

    def test_native_workflow_discovers_and_triggers_on_its_tests(self):
        source = (WORKFLOWS / "native-apps.yml").read_text(encoding="utf-8")
        native = ROOT / "apps/native/tests"
        expected = {path for suffix in ("py", "js") for path in native.glob(f"test_*.{suffix}")}
        selected = set()
        for command in native_test_commands(source):
            args = command[2:]
            if command[:2] == ["node", "--test"]:
                for pattern in args:
                    selected.update(ROOT.glob(pattern))
            elif command[1:2] == ["-B"]:
                if args[:3] == ["-m", "unittest", "discover"] and "-k" not in args:
                    directory = ROOT / args[args.index("-s") + 1]
                    selected.update(directory.glob(args[args.index("-p") + 1]))
                elif args and args[0].startswith("tests/"):
                    selected.add(ROOT / args[0])

        with self.subTest(contract="full module execution"):
            self.assertEqual(sorted(p.name for p in expected - selected), [])
        paths = {p.relative_to(ROOT).as_posix() for p in selected | expected}
        for event in ("push", "pull_request"):
            block = re.search(rf"^  {event}:\n((?:    .*\n)+)", source, re.MULTILINE).group(1)
            filters = re.findall(r"^      - '([^']+)'$", block, re.MULTILINE)
            covered = set()
            for pattern in filters:
                if pattern.endswith("/**"):
                    covered.update(p for p in paths if p.startswith(pattern[:-2]))
                else:
                    covered.update(p for p in paths if PurePosixPath("/" + p).match("/" + pattern))
            with self.subTest(event=event):
                self.assertEqual(sorted(paths - covered), [])

    def test_mallowkit_template_runs_in_native_ci(self):
        source = (WORKFLOWS / "native-apps.yml").read_text(encoding="utf-8")
        self.assertEqual(source.count("      - 'examples/mallowkit/**'"), 2)
        steps = list(native_test_commands(source))
        self.assertIn(['$RUNNER_TEMP/mallowkit-qt/bin/python', '-B', 'examples/mallowkit/smoke.py'], steps)

    def test_primary_ci_uses_pr_lane_and_preserves_main_tag_manual_checks(self):
        # The checked-in event block is intentionally simple YAML; no new
        # dependency is needed to check its explicit event/path contract.
        primary = ("check.yml", "everyday-tools.yml", "runtime-recovery.yml", "native-apps.yml", "mallow-ai-foundation.yml", "mallow-compat.yml", "compositor.yml", "mallow-compat-gui.yml", "standalone-rust.yml")
        for name in primary:
            with self.subTest(workflow=name):
                source = (WORKFLOWS / name).read_text(encoding="utf-8")
                match = re.search(r'^(?:"on"|on):\n([\s\S]*?)(?=^(?:permissions|concurrency|env|jobs):)',
                                  source, re.MULTILINE)
                self.assertIsNotNone(match)
                triggers = match.group(1)
                self.assertEqual(re.findall(r"^  (\w+):\s*$", triggers, re.MULTILINE),
                                 ["push", "pull_request", "workflow_dispatch"])
                push, pr = re.search(r"^  push:\n([\s\S]*?)^  pull_request:\n([\s\S]*?)^  workflow_dispatch:",
                                     triggers, re.MULTILINE).groups()
                self.assertRegex(push, r"(?m)^    branches: \[main\]$")
                self.assertRegex(push, r"(?m)^    tags: \['\*\*'\]$")
                self.assertEqual(re.findall(r"^      - (.*)$", push, re.MULTILINE),
                                 re.findall(r"^      - (.*)$", pr, re.MULTILINE))
                self.assertNotRegex(pr, r"(?m)^    branches:")
        check = (WORKFLOWS / "check.yml").read_text(encoding="utf-8")
        self.assertIn("if: github.event_name == 'pull_request' || (github.event_name == 'push' && github.ref == 'refs/heads/main')", check)
        self.assertIn("format('main-{0}', github.run_id)", check)

    def test_private_session_suites_are_required_steps(self):
        # A trigger mentioning the test alone is not evidence that it runs.
        workflow = (WORKFLOWS / "folder-nested.yml").read_text(encoding="utf-8")
        steps = workflow.split("      - name: ")
        suites = {
            "tests/test_candidate_install.py -v": ("prepare",),
            "tests/test_installed_candidate.py -v": ("native_build",),
            "tests/test_quit_nested.py -v": ("native_build",),
            "tests/test_output_panel_unit.py -v": ("prepare",),
            'tests/test_output_panel.py -v | tee "$receipt"': ("native_build", "recovery_fixture", "panel_fixture"),
            'tests/test_panel_retirement.py -v | tee "$receipt"': ("native_build", "recovery_fixture", "panel_fixture"),
            "tests/test_recovery_login.py -v": ("prepare",),
            "tests/test_recovery_loss.py -v": ("prepare",),
            "tests/test_recovery_editor.py -v": ("prepare",),
            "-m unittest -v test_recovery_preview.PreviewUnitTests": ("prepare",),
            "tests/test_recovery_nested.py -v": ("native_build", "recovery_fixture"),
            'tests/test_recovery_preview.py -v | tee "$receipts"': ("native_build", "recovery_fixture"),
        }
        for suite, prerequisites in suites.items():
            with self.subTest(suite=suite):
                command = "          /usr/bin/python3 -B " + suite
                matches = [step for step in steps if command in step.splitlines()]
                self.assertEqual(len(matches), 1)
                step = matches[0]
                guard = "".join(f" && steps.{name}.outcome == 'success'" for name in prerequisites)
                self.assertIn("        if: ${{ !cancelled()" + guard + " }}", step.splitlines())
                if prerequisites == ("prepare",) and "test_recovery_" in suite:
                    self.assertIn("        id: recovery_fixture", step.splitlines())
                if "test_output_panel_unit.py" in suite:
                    self.assertIn("        id: panel_fixture", step.splitlines())
                if "test_output_panel.py" in suite:
                    marker = "PASS nested panel: pointer opened windows, activated original draft, new edit received"
                    self.assertIn(f"""test "$(grep -Fxc '{marker}' "$receipt")" -eq 1""", step)
                if "test_panel_retirement.py" in suite:
                    marker = "PASS headless retirement: surviving panel activated original draft, new edit, fresh second output"
                    self.assertIn(f"""test "$(grep -Fxc '{marker}' "$receipt")" -eq 1""", step)
                self.assertIn("runuser -u nested -- env -i ", step)
                self.assertIn("/bin/bash -euo pipefail", step)
                self.assertNotIn("continue-on-error", step)

    def test_live_preview_requires_both_controls_and_all_three_decisions(self):
        steps = (WORKFLOWS / "folder-nested.yml").read_text().split("      - name: ")
        step, = (s for s in steps if "tests/test_recovery_preview.py -v" in s)
        loop = step.split('tests/test_recovery_preview.py -v | tee "$receipts"')[1]
        names = loop.split("for case_name in ")[1].split("; do")[0]
        self.assertCountEqual(shlex.split(names.replace("\\\n", " ")), [
            "test_untouched_first_keys", "test_settings_close_without_apply", "test_lost_owner_reverts",
            "test_unanswered_preview_expires", "test_explicit_keep_persists",
        ])
        self.assertIn('test "$(grep -Fxc "PASS headless: $case_name" "$receipts")" -eq 1', loop)

    def test_recovery_changes_trigger_the_private_wayland_checks(self):
        source = (WORKFLOWS / "folder-nested.yml").read_text(encoding="utf-8")
        pr = re.search(r"^  pull_request:\n((?:    .*\n)+)", source, re.MULTILINE).group(1)
        patterns = re.findall(r"^      - '([^']+)'$", pr, re.MULTILINE)
        for path in ("tests/test_output_panel_unit.py", "tests/test_output_panel.py", "companion-shell/Windows.qml",
                     "tests/test_panel_retirement.py", "tests/panel_retirement.rs",
                     "companion-shell/WindowSearchLogic.js", "companion-shell/WindowSearchTool.qml",
                     "tests/recovery_login.py", "tests/recovery_loss.py", "tests/recovery_editor.py",
                     "tests/recovery_preview.py", "tests/test_recovery_login.py", "tests/test_recovery_editor.py",
                     "tests/test_recovery_loss.py", "tests/test_recovery_nested.py", "tests/test_recovery_preview.py",
                     "companion-shell/Controls.qml", "companion-shell/Surface.qml", "companion-shell/ScreenShell.qml",
                     "companion-shell/standalone/marshmallow-session.sh",
                     "companion-shell/standalone/compositor_start_guard.py",
                     "companion-shell/standalone/session_start_guard.py",
                     "companion-shell/standalone/session_supervisor.py",
                     "companion-shell/standalone/StandaloneWindowMonitor.qml",
                     "companion-shell/standalone/NativeSwitcher.qml",
                     "companion-shell/standalone/recovery_ui.py",
                     "companion-shell/standalone/rust/src/output_control.rs",
                     "companion-shell/standalone/rust/src/virtual_keyboard.rs",
                     "companion-shell/standalone/rust/src/virtual_keymap.rs",
                     "protocols/virtual-keyboard-unstable-v1.xml",
                     "compositor/src/main.rs", "compositor/src/shell.rs", "compositor/src/wm/focus.rs",
                     "compositor/src/handlers/layer.rs", "compositor/src/handlers/output_management.rs",
                     "compositor/src/spawn.rs"):
            with self.subTest(path=path):
                self.assertTrue(any(PurePosixPath("/" + path).match("/" + p) for p in patterns))

    def test_session_actions_recheck_wake_and_installed_rollback(self):
        path = "companion-shell/standalone/rust/src/session_actions.rs"
        for name, event in (("compositor.yml", "push"), ("compositor.yml", "pull_request"),
                            ("folder-nested.yml", "pull_request")):
            with self.subTest(workflow=name, event=event):
                source = (WORKFLOWS / name).read_text(encoding="utf-8")
                block = re.search(rf"^  {event}:\n((?:    .*\n)+)", source, re.MULTILINE)
                self.assertIsNotNone(block)
                paths = re.search(r"^    paths:\n((?:      - .*\n)+)", block.group(1), re.MULTILINE)
                self.assertIsNotNone(paths)
                self.assertIn(f"      - '{path}'", paths.group(1).splitlines())

    def test_candidate_changes_recheck_the_compositor_and_apps(self):
        for name in ("folder-nested.yml", "compositor.yml", "native-apps.yml"):
            source = (WORKFLOWS / name).read_text(encoding="utf-8")
            pr = re.search(r"^  pull_request:\n((?:    .*\n)+)", source, re.MULTILINE).group(1)
            patterns = re.findall(r"^      - '([^']+)'$", pr, re.MULTILINE)
            for path in ("candidate_install.py", "candidate_session.py", "candidate_launch.py",
                         "candidate_launch.qml", "candidate_files.py", "test_candidate_install.py",
                         "test_installed_candidate.py"):
                with self.subTest(workflow=name, helper=path):
                    self.assertTrue(any(fnmatch.fnmatchcase("tests/" + path, p) for p in patterns))

    def test_helpers_parse_with_the_python_39_grammar(self):
        sources = sorted({path for pattern in HELPERS for path in ROOT.glob(pattern)
                          if "__pycache__" not in path.parts})
        self.assertGreater(len(sources), 10)
        for path in sources:
            with self.subTest(path=str(path.relative_to(ROOT))):
                ast.parse(path.read_text(encoding="utf-8"), str(path), feature_version=(3, 9))


if __name__ == "__main__":
    unittest.main()
