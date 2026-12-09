#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Every test file runs in CI, and the helpers keep to the Python 3.9 grammar doctor.py promises."""
import ast
import fnmatch
from pathlib import Path
import re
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


class CoverageTests(unittest.TestCase):
    def test_every_test_file_runs_in_a_workflow(self):
        patterns = workflow_paths()
        files = sorted(str(path.relative_to(ROOT)) for pattern in ("test_*.py", "test_*.js", "shell_*.py", "verify.py")
                       for path in (ROOT / "tests").glob(pattern))
        self.assertTrue(files)
        missing = [name for name in files if name not in LOCAL_ONLY
                   and not any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns)]
        self.assertEqual(missing, [], "add these to a workflow or to LOCAL_ONLY with a reason")
        for name in LOCAL_ONLY:
            self.assertTrue((ROOT / name).is_file(), name)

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

    def test_helpers_parse_with_the_python_39_grammar(self):
        sources = sorted({path for pattern in HELPERS for path in ROOT.glob(pattern)
                          if "__pycache__" not in path.parts})
        self.assertGreater(len(sources), 10)
        for path in sources:
            with self.subTest(path=str(path.relative_to(ROOT))):
                ast.parse(path.read_text(encoding="utf-8"), str(path), feature_version=(3, 9))


if __name__ == "__main__":
    unittest.main()
