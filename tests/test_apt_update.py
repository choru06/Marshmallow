#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""The shared CI index refresh keeps Ubuntu's archive and sets third-party sources aside."""
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / ".github/scripts/apt-update.sh"


class AptUpdateSetAsideTests(unittest.TestCase):
    def run_script(self, etc):
        return subprocess.run(["/bin/bash", str(SCRIPT)], capture_output=True, text=True, timeout=30,
                              env=dict(os.environ, APT_UPDATE_ETC=str(etc), APT_UPDATE_SET_ASIDE_ONLY="1"))

    def test_sets_aside_by_host_in_both_formats(self):
        with TemporaryDirectory() as directory:
            etc = Path(directory)
            parts = etc / "sources.list.d"
            parts.mkdir()
            mirrors = etc / "apt-mirrors.txt"
            mirrors.write_text("http://azure.archive.ubuntu.com/ubuntu/\tpriority:1\n"
                               "http://archive.ubuntu.com/ubuntu/\tpriority:2\n")
            (etc / "sources.list").write_text(
                "# keep comments\n"
                "deb [arch=amd64 signed-by=/k.gpg] https://packages.microsoft.com/ubuntu/24.04/prod noble main\n"
                "deb http://archive.ubuntu.com/ubuntu noble main\n")
            ubuntu = (f"Types: deb\nURIs: mirror+file:{mirrors}\nSuites: noble noble-updates\nComponents: main\n\n"
                      "Types: deb\nURIs: http://security.ubuntu.com/ubuntu\nSuites: noble-security\nComponents: main\n")
            (parts / "ubuntu.sources").write_text(ubuntu)
            (parts / "renamed-vendor.sources").write_text(
                "Types: deb\nURIs: https://packages.microsoft.com/repos/azure-cli/\nSuites: noble\n"
                "Components: main\nEnabled: yes\n")
            (parts / "ppa.list").write_text("deb https://ppa.launchpadcontent.net/git-core/ppa/ubuntu noble main\n")
            (parts / "vendor.list").write_text("deb https://download.example.com/linux/ubuntu noble stable\n")
            (parts / "local.list").write_text("deb [trusted=yes] file:/srv/repo ./\n")

            result = self.run_script(etc)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("set aside packages.microsoft.com from", result.stdout)
            self.assertIn("set aside download.example.com from", result.stdout)
            self.assertIn("3 third-party source(s) set aside", result.stdout)

            main = (etc / "sources.list").read_text().splitlines()
            self.assertEqual(main[0], "# keep comments")
            self.assertTrue(main[1].startswith("# set aside by apt-update.sh: deb [arch=amd64"))
            self.assertEqual(main[2], "deb http://archive.ubuntu.com/ubuntu noble main")
            self.assertEqual((parts / "ubuntu.sources").read_text(), ubuntu)
            vendor = (parts / "renamed-vendor.sources").read_text().splitlines()
            self.assertEqual(vendor[0], "Enabled: no")
            self.assertEqual([line for line in vendor if line.startswith("Enabled:")], ["Enabled: no"])
            self.assertIn("deb https://ppa.launchpadcontent.net", (parts / "ppa.list").read_text())
            self.assertTrue((parts / "vendor.list").read_text().startswith("# set aside by apt-update.sh: "))
            self.assertEqual((parts / "local.list").read_text(), "deb [trusted=yes] file:/srv/repo ./\n")

            again = self.run_script(etc)
            self.assertEqual(again.returncode, 0, again.stderr)
            self.assertIn("0 third-party source(s) set aside", again.stdout)

    def test_mixed_stanza_and_lookalike_host_are_set_aside(self):
        with TemporaryDirectory() as directory:
            etc = Path(directory)
            (etc / "sources.list.d").mkdir()
            source = etc / "sources.list.d/mixed.sources"
            source.write_text("Types: deb\nURIs: http://archive.ubuntu.com/ubuntu\n"
                              " https://ubuntu.com.example.net/ubuntu\nSuites: noble\nComponents: main\n")
            result = self.run_script(etc)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(source.read_text().splitlines()[0], "Enabled: no")


class WorkflowRefreshTests(unittest.TestCase):
    def test_workflows_refresh_through_the_shared_script(self):
        # A bare `apt-get update` dies on the runner image's third-party sources.
        calls = 0
        for workflow in sorted((ROOT / ".github/workflows").glob("*.yml")):
            for number, line in enumerate(workflow.read_text(encoding="utf-8").splitlines(), 1):
                if re.search(r"\bapt(?:-get)?\s+update\b", line) and not line.lstrip().startswith("#"):
                    with self.subTest(workflow=workflow.name, line=number):
                        self.fail("use bash .github/scripts/apt-update.sh instead: " + line.strip())
                calls += "/.github/scripts/apt-update.sh" in "/" + line
        self.assertGreater(calls, 0)


if __name__ == "__main__":
    unittest.main()
