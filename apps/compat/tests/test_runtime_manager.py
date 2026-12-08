# SPDX-License-Identifier: MIT
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.compat.core import CompatError
from apps.compat.setup import setup_report, install_plan, runtime_version, target_setup


class RuntimeManagerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.binary = self.root / "runtime"
        self.binary.write_bytes(b"fixture")
        self.binary.chmod(0o700)
        self.distro = {"id": "ubuntu", "version": "24.04", "variant": ""}

    def report(self, present=()):
        return setup_report(distro=self.distro, machine="x86_64", immutable=False,
                            lookup=lambda name: "/usr/bin/" + name if name in ("apt", "sudo", *present) else None)

    def test_batch_install_deduplicates_aliases_and_keeps_manual_rows(self):
        with patch("subprocess.Popen") as popen:
            plan = install_plan(["flatpak-system", "flatpak-user", "wine", "dotnet", "appimage", "ruby"], self.report())
        popen.assert_not_called()
        self.assertEqual(plan["packages"], ["flatpak", "ruby", "wine"])
        self.assertEqual(plan["argv"], ["sudo", "apt", "install", "flatpak", "ruby", "wine"])
        self.assertEqual(plan["manual"], ["appimage", "dotnet"])
        self.assertEqual(plan["verification"], "plan-only")
        self.assertTrue(plan["requires_user_action"])

    def test_present_engines_are_not_reinstalled(self):
        plan = install_plan(["wine", "ruby"], self.report(("wine", "ruby")))
        self.assertEqual(plan["packages"], [])
        self.assertEqual(plan["argv"], [])
        self.assertEqual(plan["present"], ["ruby", "wine"])

    def test_batch_rejects_bad_ids_and_never_installs_on_unknown_host(self):
        for engines in ([], ["--help"], ["wine;sh"], ["unknown"], ["wine"] * 65, "wine"):
            with self.subTest(engines=engines), self.assertRaises(CompatError):
                install_plan(engines, self.report())
        report = setup_report(distro={"id": "unknown"}, machine="aarch64",
                              lookup=lambda _: "/usr/bin/fake", immutable=True)
        self.assertEqual(install_plan(["wine"], report)["argv"], [])

    def test_version_uses_fixed_args_and_bounded_runner(self):
        calls = []
        def runner(argv, **kwargs):
            calls.append((argv, kwargs))
            return "ok", "Python 3.12.2\n"
        with patch("apps.compat.setup.os.geteuid", return_value=1000):
            result = runtime_version("python", lookup=lambda _: str(self.binary), runner=runner)
        self.assertEqual(result["version"], "Python 3.12.2")
        self.assertEqual(calls[0][0], (str(self.binary), "--version"))
        self.assertEqual(calls[0][1]["timeout"], 3.0)
        self.assertEqual(calls[0][1]["limit"], 4096)
        self.assertEqual(result["verification"], "reported-version-only")

    def test_version_unsupported_missing_and_root_do_not_start(self):
        def fail(*args, **kwargs):
            self.fail("unexpected process")
        with patch("apps.compat.setup.os.geteuid", return_value=1000):
            self.assertEqual(runtime_version("steam", runner=fail)["status"], "unsupported")
            self.assertEqual(runtime_version("wine", lookup=lambda _: None, runner=fail)["status"], "command-missing")
            with self.assertRaises(CompatError):
                runtime_version("--help", runner=fail)
        with patch("apps.compat.setup.os.geteuid", return_value=0):
            self.assertEqual(runtime_version("wine", lookup=lambda _: str(self.binary), runner=fail)["status"], "root-refused")

    def test_version_rejects_controls_wrong_output_and_changed_engine(self):
        with patch("apps.compat.setup.os.geteuid", return_value=1000):
            for raw in ("hello", "Python 3.12\x1b[0m", "Python 3.12\nother", "Python 3.12\x0b", "Python 3.12\u202e", "Python " + "1" * 300):
                result = runtime_version("python", lookup=lambda _: str(self.binary),
                                         runner=lambda *a, **k: ("ok", raw))
                self.assertIsNone(result["version"])
                self.assertEqual(result["status"], "unrecognized-version")
            def changed(*args, **kwargs):
                self.binary.write_bytes(b"replacement")
                return "ok", "Python 3.12"
            self.assertEqual(runtime_version("python", lookup=lambda _: str(self.binary), runner=changed)["status"],
                             "engine-changed")

    def test_target_setup_selects_recommended_engine_only_and_preserves_ambiguity(self):
        target = self.root / "tool.rb"
        target.write_text("puts 1")
        report = self.report()
        with patch("subprocess.Popen") as popen:
            result = target_setup(str(target), report, lookup=lambda _: None)
            self.assertEqual(result["recommendation"]["engine"], "ruby")
            self.assertEqual(result["install_plan"]["packages"], ["ruby"])
            ambiguous = self.root / "app.exe"
            ambiguous.write_bytes(b"MZ")
            result = target_setup(str(ambiguous), report, lookup=lambda _: None)
            self.assertIsNone(result["recommendation"]["engine"])
            self.assertIsNone(result["install_plan"])
            self.assertEqual({r["engine"] for r in result["candidates"]}, {"wine", "mono", "dosbox"})
        popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
