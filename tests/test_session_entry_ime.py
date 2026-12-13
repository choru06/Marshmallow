# SPDX-License-Identifier: MIT
"""Session desktop entry validation, fcitx5 IME propagation and starter defaults."""

import importlib.util
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

STANDALONE = Path(__file__).resolve().parents[1] / "companion-shell" / "standalone"
spec = importlib.util.spec_from_file_location("install_compositor", STANDALONE / "install_compositor.py")
ic = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ic)
POSIX = os.name == "posix" and shutil.which("sh") is not None


class SessionEntryTests(unittest.TestCase):
    def test_generated_entry_is_valid_and_points_at_the_installed_session(self):
        text = ic.desktop_text("/opt/mm")
        self.assertEqual(ic.session_entry_problems(text, "/opt/mm"), [])
        self.assertIn("Exec=/opt/mm/bin/marshmallow-session --native", text)
        self.assertIn("DesktopNames=marshmallow", text)

    def test_prefix_with_spaces_is_quoted_and_still_valid(self):
        text = ic.desktop_text("/opt/my mm")
        self.assertIn('Exec="/opt/my mm/bin/marshmallow-session" --native', text)
        self.assertEqual(ic.session_entry_problems(text, "/opt/my mm"), [])

    def test_validator_reports_every_broken_contract(self):
        good = ic.desktop_text("/opt/mm")
        cases = {
            "header": good.replace("[Desktop Entry]\n", ""),
            "TryExec": re.sub(r"TryExec=.*\n", "", good),
            "DesktopNames": re.sub(r"DesktopNames=.*\n", "", good),
            "Type": good.replace("Type=Application", "Type=Service"),
            "marshmallow-session": good.replace("marshmallow-session", "other"),
            "--native": good.replace(" --native", ""),
            "install prefix": ic.desktop_text("/elsewhere"),
        }
        for needle, text in cases.items():
            with self.subTest(needle=needle):
                problems = ic.session_entry_problems(text, "/opt/mm")
                self.assertTrue(any(needle in problem for problem in problems), problems)

    def test_shipped_desktop_file_matches_the_login_session_contract(self):
        text = (STANDALONE / "marshmallow.desktop").read_text(encoding="utf-8")
        self.assertEqual(ic.session_entry_problems(text), [])

    def test_shipped_safe_mode_entry_matches_the_login_session_contract(self):
        text = (STANDALONE / "marshmallow-safe-mode.desktop").read_text(encoding="utf-8")
        self.assertEqual(ic.session_entry_problems(text, safe_mode=True), [])
        self.assertIn("Name[ko]=Marshmallow (안전 모드)", text)

    def test_generated_safe_mode_entry_is_valid_and_requires_the_flag(self):
        for prefix in ("/opt/mm", "/opt/my mm"):
            with self.subTest(prefix=prefix):
                text = ic.safe_desktop_text(prefix)
                self.assertEqual(ic.session_entry_problems(text, prefix, safe_mode=True), [])
                session = (Path(prefix) / "bin" / "marshmallow-session").as_posix()
                if " " in session:
                    session = '"%s"' % session
                self.assertIn("Exec=%s --native --safe-mode\n" % session, text)
                self.assertIn("Name=Marshmallow (Safe Mode)\n", text)
                self.assertIn("Name[ko]=Marshmallow (안전 모드)\n", text)
                self.assertIn("DesktopNames=marshmallow\n", text)
        # The normal entry is not a safe mode entry.
        problems = ic.session_entry_problems(ic.desktop_text("/opt/mm"), "/opt/mm", safe_mode=True)
        self.assertTrue(any("--safe-mode" in problem for problem in problems), problems)

    def test_ime_constants_match_fcitx(self):
        self.assertEqual(dict(ic.IME_ENV), {
            "GTK_IM_MODULE": "fcitx", "QT_IM_MODULE": "fcitx", "XMODIFIERS": "@im=fcitx"})


class StarterConfigTests(unittest.TestCase):
    def test_starter_enables_gestures_and_documents_adaptive_sync_without_enabling_it(self):
        starter = ic.STARTER_CONFIG
        self.assertRegex(starter, r"(?m)^touchpad_gestures = true$")
        # The first table header must come after every top-level key.
        self.assertLess(starter.index("touchpad_gestures"), starter.index("[appearance]"))
        self.assertRegex(starter, r'(?m)^# adaptive_sync = "fullscreen"$')
        self.assertNotRegex(starter, r"(?m)^adaptive_sync")
        self.assertNotRegex(starter, r"(?m)^\[\[output\]\]")


@unittest.skipUnless(POSIX, "launcher execution requires POSIX sh")
class ImeLauncherTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="mm-ime-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.tools = self.root / "bin"
        self.tools.mkdir()
        for tool in ("dirname", "find", "sed", "cat", "mkdir", "mv"):
            source = shutil.which(tool)
            if source:
                (self.tools / tool).symlink_to(source)
        self.env = {**os.environ, "PATH": str(self.tools), "HOME": str(self.root),
                    "XDG_DATA_HOME": str(self.root / "data"), "XDG_STATE_HOME": str(self.root / "state")}
        for name in ("MARSHMALLOW_SHELL_DIR", "MARSHMALLOW_COMPOSITOR_BIN", "MARSHMALLOW_DAEMON",
                     "GTK_IM_MODULE", "QT_IM_MODULE", "XMODIFIERS"):
            self.env.pop(name, None)

    def spawn(self, *flags):
        result = subprocess.run([shutil.which("sh"), str(STANDALONE / "marshmallow-session.sh"),
                                 *flags, "--no-xwayland", "--dry-run"],
                                env=self.env, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        line = next(line for line in result.stdout.splitlines() if line.startswith("command:"))
        command = shlex.split(line[len("command:"):])
        return command[command.index("--spawn") + 1]

    def install_fcitx5(self):
        tool = self.tools / "fcitx5"
        tool.write_text("#!/bin/sh\nexit 0\n")
        tool.chmod(0o755)

    def test_native_session_publishes_ime_variables_when_fcitx5_is_installed(self):
        self.install_fcitx5()
        spawn = self.spawn("--native")
        names = "GTK_IM_MODULE QT_IM_MODULE XMODIFIERS"
        self.assertIn("DISPLAY XCURSOR_SIZE %s >/dev/null" % names, spawn)
        self.assertEqual(spawn.count(names), 2, "both D-Bus and systemd import lists")

    def test_ime_is_skipped_without_fcitx5_and_in_nested_sessions(self):
        self.assertNotIn("IM_MODULE", self.spawn("--native"))
        self.install_fcitx5()
        spawn = self.spawn("--nested")
        self.assertNotIn("IM_MODULE", spawn)
        self.assertNotIn("dbus-update-activation-environment", spawn)

    def test_script_defaults_never_override_user_values(self):
        script = (STANDALONE / "marshmallow-session.sh").read_text(encoding="utf-8")
        for name, value in ic.IME_ENV:
            self.assertIn('%s="${%s:-%s}"' % (name, name, value), script)
        self.assertIn("export GTK_IM_MODULE QT_IM_MODULE XMODIFIERS", script)

    def test_installed_session_script_keeps_ime_block(self):
        self.assertIn('XMODIFIERS="${XMODIFIERS:-@im=fcitx}"', ic.session_script_text("/opt/mm"))


if __name__ == "__main__":
    unittest.main()
