# SPDX-License-Identifier: MIT
"""laptop.py session-entry against a temporary system root and a fake pkexec."""
import contextlib
import io
import json
import os
from pathlib import Path
import shlex
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import touch_session as ts

WRAPPER = ROOT / "companion-shell/standalone/marshmallow-laptop-session"
DESKTOP = ROOT / "companion-shell/standalone/marshmallow-laptop.desktop"
TARGETS = ("usr/local/bin/marshmallow-laptop-session", "usr/share/wayland-sessions/marshmallow-laptop.desktop")


class SessionEntry(unittest.TestCase):
    def setUp(self):
        import laptop

        self.laptop = laptop
        directory = tempfile.TemporaryDirectory(prefix="mm-session-entry ")
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.root = self.base / "root"
        self.root.mkdir()
        self.bin = self.base / "bin"
        self.bin.mkdir()
        self.log = self.base / "pkexec.log"
        self.installed = self.base / "home/bundle"
        self.replace(patch.object(laptop, "SYSTEM_ROOT", self.root))
        self.replace(patch.object(laptop, "INSTALLED", self.installed))
        self.replace(patch("os.geteuid", return_value=1000))
        self.replace(patch.dict(os.environ, PATH=str(self.bin) + os.pathsep + "/usr/bin:/bin"))
        self.runtime = [{"name": "qs", "ok": True, "required": True, "detail": ""},
                        {"name": "seatd/logind", "ok": False, "required": True, "detail": ""},
                        {"name": "grim", "ok": False, "required": False, "detail": ""}]
        self.report = self.replace(patch.object(laptop.ic, "collect_report",
                                                side_effect=lambda **_: ([], self.runtime)))

    def replace(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def fake_pkexec(self, status=0):
        # Record the delegated command line, then run it as the caller would as root.
        script = self.bin / "pkexec"
        run = 'exec "$@"' if status == 0 else f"exit {status}"
        script.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{self.log}"\n{run}\n')
        script.chmod(0o755)

    def calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def run_main(self, *args, success=True):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            if success:
                self.laptop.main(["session-entry", *args])
            else:
                with self.assertRaises(ValueError) as failure:
                    self.laptop.main(["session-entry", *args])
                out.write(str(failure.exception))
        return out.getvalue()

    def status(self):
        return json.loads(self.run_main("--json"))

    def session_file(self, directory, name, text):
        path = self.root / directory.lstrip("/") / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def test_status_reports_states_fallback_sessions_display_manager_and_packages(self):
        self.session_file("usr/share/wayland-sessions", "plasma.desktop",
                          "[Desktop Entry]\nName=Plasma (Wayland)\nName[ko]=플라스마\nExec=startplasma-wayland\n")
        self.session_file("usr/share/xsessions", "xfce.desktop", "[Desktop Entry]\nName=Xfce Session\nExec=startxfce4\n")
        self.session_file("usr/share/wayland-sessions", "marshmallow.desktop",
                          "[Desktop Entry]\nName=Marshmallow (Wayland Prototype)\nDesktopNames=marshmallow\n")
        self.session_file("usr/share/wayland-sessions", "notes.txt", "not a session")
        (self.root / "usr/share/wayland-sessions/broken.desktop").mkdir()
        unit = self.root / "etc/systemd/system/display-manager.service"
        unit.parent.mkdir(parents=True)
        unit.symlink_to("/usr/lib/systemd/system/sddm.service")
        value = self.status()
        self.assertEqual(value["name"], "Marshmallow (Laptop Beta)")
        self.assertEqual([row["state"] for row in value["files"]], ["absent", "absent"])
        self.assertEqual([row["path"] for row in value["files"]], ["/" + name for name in TARGETS])
        self.assertFalse(value["registered"] or value["launcher"]["ok"] or value["user_install"]["ok"])
        self.assertFalse(value["default_session_changed"])
        sessions = {row["name"]: row for row in value["other_sessions"]}
        self.assertEqual(set(sessions), {"Plasma (Wayland)", "Xfce Session", "Marshmallow (Wayland Prototype)"})
        self.assertEqual(sessions["Xfce Session"]["kind"], "x11")
        self.assertTrue(sessions["Marshmallow (Wayland Prototype)"]["marshmallow"])
        self.assertTrue(value["fallback_available"])
        self.assertEqual(value["display_manager"],
                         {"unit": "sddm.service", "name": "SDDM", "reads_session_files": True})
        need = value["requirements"]
        self.assertFalse(need["ok"])
        self.assertEqual([row["name"] for row in need["missing_required"]], ["seatd/logind"])
        self.assertIn("grim", [row["name"] for row in need["missing_optional"]])
        self.assertIn("seatd", need["install_hints"]["arch"])
        self.report.assert_called_with(native=True, runtime_only=True)
        text = self.run_main()
        for expected in ("[없음] /usr/local/bin/marshmallow-laptop-session", "Plasma (Wayland) (Wayland)",
                         "Xfce Session (X11)", "SDDM (sddm.service)", "[필수 누락] seatd/logind",
                         "[선택 누락] grim", "기본 로그인 세션은 바꾸지 않습니다", "session-entry --plan"):
            self.assertIn(expected, text)
        self.assertEqual(list(self.root.rglob("*marshmallow-laptop*")), [])

    def test_display_manager_without_session_files_or_detection_is_called_out(self):
        unit = self.root / "etc/systemd/system/display-manager.service"
        unit.parent.mkdir(parents=True)
        unit.symlink_to("/usr/lib/systemd/system/greetd.service")
        self.assertIsNone(self.status()["display_manager"]["reads_session_files"])
        self.assertIn("greeter", self.run_main())
        unit.unlink()
        legacy = self.root / "etc/X11/default-display-manager"
        legacy.parent.mkdir(parents=True)
        legacy.write_text("/usr/sbin/gdm3\n")
        self.assertEqual(self.status()["display_manager"]["name"], "GDM")
        legacy.unlink()
        value = self.status()
        self.assertIsNone(value["display_manager"]["unit"])
        self.assertFalse(value["fallback_available"])
        text = self.run_main()
        self.assertIn("디스플레이 관리자를 찾지 못했습니다", text)
        self.assertIn("다른 데스크톱 세션 파일을 찾지 못했습니다", text)

    def test_plan_prints_only_the_needed_commands_and_changes_nothing(self):
        text = self.run_main("--plan")
        commands = [line for line in text.splitlines() if line.startswith("sudo ")]
        # The temporary root has a space: the printed commands stay copyable.
        self.assertEqual(commands, [
            shlex.join(["sudo", "install", "-D", "-m", "0755", "-T", "--", str(WRAPPER), str(self.root / TARGETS[0])]),
            shlex.join(["sudo", "install", "-D", "-m", "0644", "-T", "--", str(DESKTOP), str(self.root / TARGETS[1])]),
        ])
        value = json.loads(self.run_main("--plan", "--json"))
        self.assertEqual(value["plan"], commands)
        self.assertEqual(value["refused"], [])
        self.assertIn("실행할 명령이 없습니다", self.run_main("--plan", "--remove"))
        self.assertFalse((self.root / "usr").exists())

    def test_apply_installs_through_pkexec_verifies_and_is_idempotent(self):
        self.fake_pkexec()
        text = self.run_main("--apply")
        self.assertEqual(self.calls(), [
            f"/usr/bin/install -D -m 0755 -T -- {WRAPPER} {self.root / TARGETS[0]}",
            f"/usr/bin/install -D -m 0644 -T -- {DESKTOP} {self.root / TARGETS[1]}",
        ])
        for source, target, mode in zip((WRAPPER, DESKTOP), TARGETS, (0o755, 0o644)):
            self.assertEqual((self.root / target).read_bytes(), source.read_bytes())
            self.assertEqual((self.root / target).stat().st_mode & 0o777, mode)
        self.assertIn("다시 읽어 확인했습니다", text)
        self.assertIn("설치본이 없습니다", text)
        self.assertIn("기본 로그인 세션은 바꾸지 않았습니다", text)
        value = self.status()
        self.assertTrue(value["registered"] and value["launcher"]["ok"])
        self.assertEqual(value["launcher"]["path"], "/usr/local/bin/marshmallow-laptop-session")
        self.assertIn("바꿀 것이 없습니다", self.run_main("--apply"))
        self.assertEqual(len(self.calls()), 2)
        # A changed mode alone is ours to fix without --replace.
        (self.root / TARGETS[1]).chmod(0o600)
        self.assertEqual(self.status()["files"][1]["state"], "mode")
        self.run_main("--apply")
        self.assertTrue(self.calls()[-1].endswith(" " + str(self.root / TARGETS[1])))
        self.assertEqual((self.root / TARGETS[1]).stat().st_mode & 0o777, 0o644)

    def test_edited_or_old_entries_are_kept_without_replace(self):
        self.fake_pkexec()
        edited = self.session_file("usr/share/wayland-sessions", "marshmallow-laptop.desktop",
                                   "[Desktop Entry]\nName=My Marshmallow\nExec=/opt/mine\n")
        value = self.status()
        self.assertEqual(value["files"][1]["state"], "different")
        self.assertEqual(value["launcher"]["path"], "/opt/mine")
        self.assertFalse(value["launcher"]["ok"])
        text = self.run_main("--apply", success=False)
        self.assertIn("--replace", text)
        self.assertIn("아무것도 바꾸지 않았습니다", text)
        self.assertEqual(self.calls(), [])
        self.assertFalse((self.root / TARGETS[0]).exists())
        self.run_main("--remove", "--apply", success=False)
        self.assertTrue(edited.exists())
        plan = json.loads(self.run_main("--plan", "--json"))
        self.assertEqual(plan["refused"], ["/" + TARGETS[1]])
        self.assertEqual(len(plan["plan"]), 1)
        self.run_main("--apply", "--replace")
        self.assertEqual(edited.read_bytes(), DESKTOP.read_bytes())
        # A directory in place of the entry is never replaced.
        edited.unlink()
        edited.mkdir()
        self.assertEqual(self.status()["files"][1]["state"], "unexpected")
        self.assertIn("직접 확인", self.run_main("--apply", "--replace", success=False))

    def test_symlinked_target_counts_as_different_and_is_not_followed(self):
        self.fake_pkexec()
        elsewhere = self.base / "elsewhere"
        elsewhere.write_bytes(WRAPPER.read_bytes())
        link = self.root / TARGETS[0]
        link.parent.mkdir(parents=True)
        link.symlink_to(elsewhere)
        self.assertEqual(self.status()["files"][0]["state"], "different")
        self.run_main("--apply", "--replace")
        self.assertFalse(link.is_symlink())
        self.assertEqual(elsewhere.read_bytes(), WRAPPER.read_bytes())

    def test_remove_deletes_only_matching_files_through_pkexec(self):
        self.fake_pkexec()
        self.run_main("--apply")
        before = len(self.calls())
        text = self.run_main("--remove", "--apply")
        self.assertEqual(self.calls()[before:], [f"/usr/bin/rm -f -- {self.root / TARGETS[1]}",
                                                 f"/usr/bin/rm -f -- {self.root / TARGETS[0]}"])
        self.assertIn("제거했습니다", text)
        self.assertEqual([row["state"] for row in self.status()["files"]], ["absent", "absent"])
        self.assertTrue((self.root / "usr/share/wayland-sessions").is_dir())

    def test_without_pkexec_or_authorization_nothing_changes(self):
        text = self.run_main("--apply", success=False)
        self.assertIn("sudo install -D -m 0755", text)
        self.assertIn("pkexec이 없어", text)
        self.assertFalse((self.root / "usr").exists())
        self.fake_pkexec(status=126)
        text = self.run_main("--apply", success=False)
        self.assertIn("아무것도 바꾸지 않았습니다", text)
        self.assertEqual(len(self.calls()), 1)
        self.assertFalse((self.root / "usr").exists())

    def test_verification_failure_after_pkexec_is_reported(self):
        # pkexec "succeeds" but writes nothing: the re-read must catch it.
        script = self.bin / "pkexec"
        script.write_text("#!/bin/sh\nexit 0\n")
        script.chmod(0o755)
        text = self.run_main("--apply", success=False)
        self.assertIn("예상과 다릅니다", text)

    def test_arguments_and_root_are_refused_before_any_check(self):
        for args in (["--remove"], ["--replace"], ["--apply", "--json"], ["--plan", "--apply"]):
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    self.laptop.main(["session-entry", *args])
        with patch("os.geteuid", return_value=0), self.assertRaisesRegex(ValueError, "sudo 없이"):
            self.laptop.main(["session-entry"])
        self.report.assert_not_called()

    def test_bundled_entry_runs_this_versions_install(self):
        self.assertIn("Exec=/usr/local/bin/marshmallow-laptop-session\n", DESKTOP.read_text())
        self.assertIn("TryExec=/usr/local/bin/marshmallow-laptop-session\n", DESKTOP.read_text())
        self.assertIn(f"/.local/share/marshmallow-laptop/{ts.STANDALONE_PRODUCT}/{ts.VERSION}/", WRAPPER.read_text())
        self.assertEqual([target for _, target, _ in self.laptop.SESSION_ENTRY], ["/" + name for name in TARGETS])


if __name__ == "__main__":
    unittest.main()
