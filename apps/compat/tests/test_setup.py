# SPDX-License-Identifier: MIT
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.compat.core import RUNTIMES
from apps.compat.setup import parse_os_release, read_os_release, setup_report, prefix_commands


class SetupTests(unittest.TestCase):
    def report(self, distro, *, present=(), machine="x86_64"):
        return setup_report(distro=distro, machine=machine,
                            lookup=lambda command: "/usr/bin/" + command if command in present else None)

    def row(self, report, engine):
        return next(row for row in report["engines"] if row["engine"] == engine)

    def test_distro_parsing_is_data_only_and_rejects_duplicate_keys(self):
        self.assertEqual(parse_os_release('ID=ubuntu\nVERSION_ID="24.04"\nID_LIKE=debian\n'),
                         {"id": "ubuntu", "version": "24.04", "variant": ""})
        self.assertEqual(parse_os_release('ID=debian\nVARIANT_ID=""\n')["id"], "debian")
        for raw in ('ID=ubuntu\nID=fedora', 'ID=$(touch /tmp/evil)', 'ID=ubuntu;evil'):
            self.assertEqual(parse_os_release(raw)["id"], "unknown")

    def test_all_engines_reported_and_no_subprocess(self):
        with patch("apps.compat.core.subprocess.run") as run, patch("subprocess.Popen") as popen:
            report = self.report({"id": "ubuntu", "version": "24.04", "variant": ""},
                                 present=("apt", "sudo", "wine", "flatpak"))
        self.assertEqual({row["engine"] for row in report["engines"]}, set(RUNTIMES))
        self.assertEqual(self.row(report, "wine")["status"], "command-found")
        self.assertEqual(self.row(report, "wine")["install_argv"], [])
        self.assertEqual(self.row(report, "bottles-flatpak")["status"], "command-found")
        self.assertIn("Bottles", self.row(report, "bottles-flatpak")["preparation"])
        self.assertEqual(self.row(report, "appimage")["status"], "file-required")
        run.assert_not_called()
        popen.assert_not_called()

    def test_curated_install_commands_and_missing_manager(self):
        for distro, manager, expected in (
                ("debian", "apt", ["sudo", "apt", "install", "wine"]),
                ("fedora", "dnf", ["sudo", "dnf", "install", "wine"]),
                ("arch", "pacman", ["sudo", "pacman", "-S", "wine"])):
            with self.subTest(distro=distro):
                info = {"id": distro, "version": "", "variant": ""}
                report = self.report(info, present=(manager, "sudo"))
                self.assertEqual(self.row(report, "wine")["install_argv"], expected)
                self.assertEqual(self.row(report, "dotnet")["install_argv"], [])
                self.assertEqual(self.row(self.report(info), "wine")["install_argv"], [])

    def test_unknown_immutable_and_other_cpu_do_not_guess(self):
        for distro, machine in (({"id": "linuxmint", "variant": "", "version": ""}, "x86_64"),
                                ({"id": "fedora", "variant": "silverblue", "version": "43"}, "x86_64"),
                                ({"id": "ubuntu", "variant": "", "version": "24.04"}, "aarch64")):
            report = self.report(distro, machine=machine, present=("apt", "dnf", "sudo"))
            self.assertEqual(self.row(report, "wine")["install_argv"], [])
            self.assertTrue(self.row(report, "wine")["documentation"])

    def test_os_release_bounded_and_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "missing"
            fallback = Path(tmp) / "release"
            fallback.write_text("ID=debian\n")
            self.assertEqual(read_os_release(missing, fallback)["id"], "debian")
            fallback.write_bytes(b"ID=debian\n" + b"x" * 65536)
            self.assertEqual(read_os_release(missing, fallback)["id"], "unknown")

    def test_prefix_guidance_never_accepts_shell_syntax(self):
        result = prefix_commands("Creative")
        self.assertEqual(result["create"], ["python3", "-B", "-m", "apps.compat", "prefix", "create", "Creative"])
        self.assertEqual(result["initialize"][-2:], ["init", "Creative"])
        for name in ("--help", "a;sh", "a b", "../a"):
            with self.assertRaises(ValueError):
                prefix_commands(name)


if __name__ == "__main__":
    unittest.main()
