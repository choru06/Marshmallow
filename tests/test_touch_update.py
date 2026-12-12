"""Exercise touch-session updates with disposable distributions and XDG roots."""
import errno
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import touch_session as session


class TouchUpdateTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="marshmallow-update-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "새 배포 폴더"
        self.source.mkdir()
        self.profile = self.root / "사용자 프로필"
        self.layout = session.Layout(self.profile / "데이터", self.profile / "별도 설정")
        self.env = {
            "PATH": os.defpath, "LC_ALL": "C.UTF-8", "HOME": str(self.profile),
            "XDG_DATA_HOME": str(self.layout.data), "XDG_CONFIG_HOME": str(self.layout.config),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        # Small realistic payload trees keep fault-injection tests independent of
        # fonts, a running desktop, and the developer's installed session.
        fixture = {
            "companion-shell/start.sh": "#!/bin/sh\necho fixture\n",
            "companion-shell/Fixture.qml": "import QtQuick\nItem {}\n",
            "native-notifications/helper.py": "# fixture\n",
            "apps/styles/Strawberry.qss": "QWidget { color: pink; }\n",
        }
        for name in session.BUNDLE_FILES:
            if name not in {"companion-shell", "native-notifications", "apps/styles", "touch_session.py", "manage.py"}:
                fixture[name] = "fixture: " + name + "\n"
        for flavour in session.FLAVOURS:
            fixture[f"apps/gtk3/themes/Marshmallow-{flavour}/gtk-3.0/gtk.css"] = flavour + "\n"
        for name, value in fixture.items():
            self.write_source(name, value)
        for name in ("touch_session.py", "manage.py"):
            shutil.copy2(ROOT / name, self.source / name)
        (self.source / "companion-shell/start.sh").chmod(0o755)
        patcher = mock.patch.object(session, "SOURCE", self.source)
        patcher.start()
        self.addCleanup(patcher.stop)

    def write_source(self, name, value):
        path = self.source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value, encoding="utf-8")
        return path

    def cli(self, *args, code=0, umask=-1, installed=False):
        directory = self.layout.bundle if installed else self.source
        result = subprocess.run([sys.executable, "-B", str(directory / "touch_session.py"), *args],
                                capture_output=True, text=True, env=self.env, umask=umask)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result

    def snapshot(self, *, metadata=True):
        result = {}
        if not self.profile.exists():
            return result
        for path in [self.profile, *sorted(self.profile.rglob("*"))]:
            info = path.lstat()
            kind = stat.S_IFMT(info.st_mode)
            content = os.readlink(path) if path.is_symlink() else path.read_bytes() if path.is_file() else None
            data = (kind, stat.S_IMODE(info.st_mode), content)
            if metadata:
                data += (info.st_ino, info.st_mtime_ns, info.st_ctime_ns)
            result[str(path.relative_to(self.profile))] = data
        return result

    def install(self, *options):
        self.cli("install", *options, "--apply")

    def receipt(self):
        return json.loads(self.layout.receipt.read_bytes())

    def assert_no_journal(self):
        self.assertFalse(self.layout.journal.exists())
        self.assertFalse(list(self.profile.rglob(".marshmallow-touch-*")))

    def update_plan(self):
        return session.plan(self.layout, "update", set())

    @unittest.skipUnless(shutil.which("kwriteconfig6") and shutil.which("kreadconfig6"), "KDE config tools required")
    def test_plasma_meta_binding_restores_previous_value_and_respects_user_changes(self):
        self.env["XDG_CURRENT_DESKTOP"] = "KDE"
        config = self.layout.config / "kwinrc"
        config.parent.mkdir(parents=True)
        def write(value):
            subprocess.run(["kwriteconfig6", "--file", str(config), "--group", "ModifierOnlyShortcuts",
                            "--key", "Meta", value], check=True, env=self.env)
        def read():
            return subprocess.check_output(["kreadconfig6", "--file", str(config), "--group",
                                            "ModifierOnlyShortcuts", "--key", "Meta"], env=self.env, text=True).rstrip("\n")
        write("old,shortcut")
        # Without the daemon nothing would answer the key: it stays as it was.
        self.install()
        self.assertEqual(read(), "old,shortcut")
        self.assertNotIn("kwin_meta", self.receipt())
        self.cli("remove", "--apply")
        self.assertEqual(read(), "old,shortcut")
        daemon = self.write_source("build/standalone-rust/release/marshmallow-daemon", "binary fixture")
        daemon.chmod(0o755)
        self.install()
        self.assertEqual(read(), session.META_BINDING)
        # A later bundle without the daemon gives the key back.
        daemon.unlink()
        self.cli("update", "--apply")
        self.assertEqual(read(), "old,shortcut")
        self.assertNotIn("kwin_meta", self.receipt())
        daemon = self.write_source("build/standalone-rust/release/marshmallow-daemon", "binary fixture")
        daemon.chmod(0o755)
        self.cli("update", "--apply")
        self.assertEqual(read(), session.META_BINDING)
        self.cli("update", "--apply")
        self.cli("remove", "--apply")
        self.assertEqual(read(), "old,shortcut")
        self.install()
        write("user,changed")
        self.cli("remove", "--apply")
        self.assertEqual(read(), "user,changed")

    def test_release_daemon_is_bundled_and_tracked(self):
        daemon = self.write_source("build/standalone-rust/release/marshmallow-daemon", "binary fixture")
        daemon.chmod(0o755)
        self.install()
        bundled = self.layout.bundle / "companion-shell/bin/marshmallow-daemon"
        self.assertEqual(bundled.read_text(), "binary fixture")
        self.assertEqual(bundled.stat().st_mode & 0o777, 0o755)
        self.cli("update", "--apply")
        self.cli("remove", "--apply")

    def test_status_and_update_without_installation_do_not_create_profile(self):
        output = self.cli("status").stdout
        self.assertIn("설치되지 않음", output)
        self.cli("update", code=1)
        self.cli("update", "--apply", code=1)
        self.assertIn("복구할 중단 작업이 없습니다", self.cli("recover").stdout)
        self.cli("recover", "--apply")
        self.assertFalse(self.profile.exists())

    def test_relative_xdg_values_fall_back_like_qt_instead_of_stopping(self):
        self.install()
        self.env.update(XDG_DATA_HOME="relative/data", XDG_CONFIG_HOME="relative/config")
        result = self.cli("status")
        self.assertIn("설치되지 않음", result.stdout)
        self.env.update(HOME=str(self.root / "elsewhere"))
        self.assertIn("설치되지 않음", self.cli("status").stdout)
        self.cli("status", "--data-home", "relative", code=2)

    def test_installed_status_needs_no_distribution_even_with_all_options(self):
        self.install("--autostart", "--desktop-font", "--gtk3")
        shutil.rmtree(self.source)
        before = self.snapshot()
        result = self.cli("status", "--details", installed=True)
        self.assertIn("설치 파일: 기록과 내용·권한이 일치합니다", result.stdout)
        self.assertIn("새 배포본과 비교하지 않았습니다", result.stdout)
        self.assertNotIn("현재 배포 원본과 같습니다", result.stdout)
        self.assertIn("GTK 3 · Mint", result.stdout)
        for options in ((), ("--apply",)):
            result = self.cli("update", *options, installed=True, code=1)
            self.assertIn("새로 받은 배포 폴더", result.stderr)
            self.assertNotIn("파일이 없습니다", result.stderr)
        self.assertEqual(self.snapshot(), before)
        self.cli("remove", "--apply", installed=True)
        self.assertFalse(self.layout.bundle.exists())
        self.assert_no_journal()

    def test_self_update_rejection_does_not_recover_a_pending_update(self):
        self.install()
        self.write_source("companion-shell/Fixture.qml", "new distribution\n")
        self.interrupt_update("add")
        before = self.snapshot()
        self.assertIn("새로 받은 배포 폴더", self.cli("update", "--apply", installed=True, code=1).stderr)
        self.assertEqual(self.snapshot(), before)
        self.cli("recover", "--apply")
        self.assertEqual((self.layout.bundle / "companion-shell/Fixture.qml").read_text(), "import QtQuick\nItem {}\n")
        self.assert_no_journal()

    def test_status_noop_and_update_preview_leave_every_file_untouched(self):
        self.install("--autostart", "--desktop-font", "--gtk3")
        before = self.snapshot()
        status = self.cli("status").stdout
        self.assertIn("자동 시작", status)
        self.assertIn("사용자 글꼴", status)
        self.assertIn("현재 배포 원본과 같습니다", status)
        self.cli("update")
        self.cli("update", "--apply")
        self.assertEqual(self.snapshot(), before)
        self.write_source("companion-shell/NewTool.qml", "import QtQuick\nItem {}\n")
        status = self.cli("status").stdout
        self.assertIn("업데이트 가능 " + str(self.layout.bundle), status)
        preview = self.cli("update").stdout
        self.assertIn("갱신 " + str(self.layout.bundle), preview)
        self.assertNotIn("갱신 " + str(self.layout.fonts), preview)
        self.assertEqual(self.snapshot(), before)

    def test_updates_only_changed_units_and_preserves_options_and_private_config(self):
        self.install("--autostart", "--desktop-font", "--gtk3")
        settings = self.layout.config / "marshmallow-touch.json"
        settings.write_bytes(b'{"memo":"keep me", "future":true}\n')
        old_settings = settings.read_bytes()
        old_options = set(self.receipt()["units"])
        untouched = {key: session.signature(self.layout.targets[key])
                     for key in old_options if key not in {"bundle", "gtk3-Mint"}}
        self.write_source("companion-shell/Calendar.qml", "import QtQuick\nItem { width: 100 }\n")
        self.write_source("companion-shell/CaptureLogic.js", "function ready() { return true; }\n")
        self.write_source("companion-shell/capture.py", "# new helper\n")
        self.write_source("apps/gtk3/themes/Marshmallow-Mint/gtk-3.0/gtk.css", "mint update\n")
        added, removed, _, _ = self.update_plan()
        self.assertEqual(set(added), {"bundle", "gtk3-Mint"})
        self.assertEqual(set(removed), set(added))
        self.cli("update", "--apply")
        self.assertEqual(set(self.receipt()["units"]), old_options)
        self.assertEqual(settings.read_bytes(), old_settings)
        for key, signature in untouched.items():
            self.assertEqual(session.signature(self.layout.targets[key]), signature, key)
        for name in ("Calendar.qml", "CaptureLogic.js", "capture.py"):
            self.assertEqual((self.layout.bundle / "companion-shell" / name).read_bytes(),
                             (self.source / "companion-shell" / name).read_bytes())
        self.cli("status")
        self.assert_no_journal()
        self.cli("remove", "--apply")
        self.assertFalse(self.layout.bundle.exists())
        self.assertEqual(settings.read_bytes(), old_settings)

    def test_source_executable_mode_only_update_is_reported_and_applied(self):
        source = self.source / "companion-shell/start.sh"
        source.chmod(0o644)
        self.install("--autostart")
        before = self.snapshot()
        source.chmod(0o755)
        self.assertEqual(set(self.update_plan()[0]), {"bundle"})
        for action in ("status", "update"):
            result = self.cli(action, "--details")
            self.assertIn("추가 0 · 수정 0 · 제거 0 · 권한 1", result.stdout)
            self.assertIn('권한 "companion-shell/start.sh" (0644 → 0755)', result.stdout)
        self.assertIn("update", self.cli("install", "--apply", code=1).stderr)
        self.assertEqual(self.snapshot(), before)
        self.cli("update", "--apply")
        self.assertEqual(self.layout.start.stat().st_mode & 0o7777, 0o755)
        self.assertEqual(self.receipt()["units"]["bundle"]["modes"]["companion-shell/start.sh"], 0o755)
        self.assertFalse(self.update_plan()[0])
        self.cli("status")
        self.assert_no_journal()

    def test_source_directory_modes_update_only_affected_units(self):
        self.install("--gtk3", "--desktop-font")
        untouched = {key: session.signature(self.layout.targets[key])
                     for key in self.receipt()["units"] if key not in {"bundle", "gtk3-Mint"}}
        directories = {
            "companion-shell": (self.layout.bundle / "companion-shell", 0o750),
            "apps/gtk3/themes/Marshmallow-Mint": (self.layout.targets["gtk3-Mint"], 0o700),
            "apps/gtk3/themes/Marshmallow-Mint/gtk-3.0": (self.layout.targets["gtk3-Mint"] / "gtk-3.0", 0o710),
        }
        for source, (_, mode) in directories.items():
            (self.source / source).chmod(mode)
        self.assertEqual(set(self.update_plan()[0]), {"bundle", "gtk3-Mint"})
        self.cli("update", "--apply")
        for target, mode in directories.values():
            self.assertEqual(target.stat().st_mode & 0o7777, mode)
        for key, original in untouched.items():
            self.assertEqual(session.signature(self.layout.targets[key]), original)
        self.assertFalse(self.update_plan()[0])
        self.cli("remove", "--apply")
        self.assert_no_journal()

    def test_changed_umask_does_not_update_generated_paths(self):
        options = ("--autostart", "--desktop-font", "--gtk3")
        self.cli("install", *options, "--apply", umask=0o077)
        self.assertEqual(self.layout.bundle.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.layout.autostart.stat().st_mode & 0o777, 0o600)
        before = self.snapshot()
        self.assertIn("현재 배포 원본과 같습니다", self.cli("status", "--details", umask=0o022).stdout)
        self.cli("install", *options, "--apply", umask=0o022)
        self.cli("update", "--apply", umask=0o022)
        self.assertEqual(self.snapshot(), before)

    def test_ignored_bytecode_does_not_enter_mode_inventory(self):
        self.install()
        before = self.snapshot()
        for name in ("companion-shell/__pycache__/helper.pyc", "companion-shell/ignored.pyc",
                     "native-notifications/ignored.pyo", "companion-shell/ignored.pyc/extra"):
            # copytree excludes cache-shaped directories as well as files.
            path = self.source / name
            if path.parent.is_file():
                path.parent.unlink()
            self.write_source(name, "ignored\n").chmod(0o600)
        self.assertFalse(self.update_plan()[0])
        self.assertIn("현재 배포 원본과 같습니다", self.cli("status", "--details").stdout)
        self.cli("update", "--apply")
        self.assertEqual(self.snapshot(), before)

    def test_details_distinguish_inventory_and_permission_changes_without_writes(self):
        self.install()
        self.write_source("companion-shell/Added.qml", "import QtQuick\nItem {}\n")
        (self.source / "companion-shell/Empty").mkdir()
        self.write_source("companion-shell/Fixture.qml", "import QtQuick\nItem { width: 200 }\n")
        (self.source / "native-notifications/helper.py").unlink()
        (self.source / "companion-shell/start.sh").chmod(0o700)
        before = self.snapshot()
        for action in ("status", "update"):
            detailed = self.cli(action, "--details").stdout
            self.assertIn("추가 2 · 수정 1 · 제거 1 · 권한 1", detailed)
            for detail in ('추가 "companion-shell/Added.qml"', '추가 "companion-shell/Empty"',
                           '수정 "companion-shell/Fixture.qml"', '제거 "native-notifications/helper.py"',
                           '권한 "companion-shell/start.sh" (0755 → 0700)'):
                self.assertIn(detail, detailed)
            summary = self.cli(action).stdout
            self.assertIn("추가 2 · 수정 1 · 제거 1 · 권한 1", summary)
            self.assertNotIn('"companion-shell/Added.qml"', summary)
            self.assertIn("--details", summary)
        self.assertEqual(self.snapshot(), before)
        self.cli("update", "--details", "--apply")
        self.assertIn("현재 배포 원본과 같습니다", self.cli("status", "--details").stdout)
        self.assert_no_journal()

    def test_details_report_file_to_directory_replacement(self):
        self.install()
        source = self.source / "companion-shell/Fixture.qml"
        source.unlink()
        self.write_source("companion-shell/Fixture.qml/Child.qml", "import QtQuick\nItem {}\n")
        preview = self.cli("update", "--details").stdout
        self.assertIn('수정 "companion-shell/Fixture.qml"', preview)
        self.assertIn('추가 "companion-shell/Fixture.qml/Child.qml"', preview)
        self.assertNotIn('수정 "companion-shell"', preview)
        self.cli("update", "--apply")
        self.assertTrue((self.layout.bundle / "companion-shell/Fixture.qml/Child.qml").is_file())
        self.cli("status")

    def test_source_mode_change_after_planning_keeps_installed_payload_and_receipt(self):
        self.install()
        self.write_source("companion-shell/Fixture.qml", "next distribution\n")
        added, removed, units, raw = self.update_plan()
        (self.source / "companion-shell/start.sh").chmod(0o700)
        before = self.snapshot(metadata=False)
        with self.assertRaisesRegex(ValueError, "복사 중 원본이 바뀌었습니다"):
            session.transact(self.layout, added, removed, units, raw)
        self.assertEqual(self.snapshot(metadata=False), before)
        self.assert_no_journal()

    def test_update_does_not_enable_optional_units(self):
        self.install()
        self.write_source("companion-shell/Fixture.qml", "import QtQuick\nItem { height: 20 }\n")
        self.cli("update", "--apply")
        self.assertEqual(set(self.receipt()["units"]), {"bundle"})
        self.assertFalse(self.layout.autostart.exists())
        self.assertFalse(self.layout.fonts.exists())
        self.assertFalse((self.layout.data / "themes").exists())
        self.cli("install", "--autostart", "--apply")
        self.assertEqual(set(self.receipt()["units"]), {"bundle", "autostart"})

    def test_update_does_not_require_uninstalled_optional_payloads(self):
        self.install()
        # Only the optional GTK theme trees are absent; the bundle itself now
        # carries apps/gtk3/gtk.css.in for the per-app GTK styles.
        shutil.rmtree(self.source / "apps/gtk3/themes")
        self.write_source("companion-shell/Fixture.qml", "next\n")
        # An uninstalled autostart entry must not be generated or validated.
        with mock.patch.object(session, "desktop_entry", side_effect=AssertionError("not installed")):
            added, removed, units, raw = self.update_plan()
            self.assertEqual(set(added), {"bundle"})
            session.transact(self.layout, added, removed, units, raw)
        self.cli("status")

    def test_previous_bundle_manifest_can_gain_new_document(self):
        previous_files = tuple(name for name in session.BUNDLE_FILES if name != "docs/UPDATES.ko.md")
        with mock.patch.object(session, "BUNDLE_FILES", previous_files):
            added, removed, units, raw = session.plan(self.layout, "install", set())
            session.transact(self.layout, added, removed, units, raw)
        self.assertFalse((self.layout.bundle / "docs/UPDATES.ko.md").exists())
        self.cli("update", "--apply")
        self.assertTrue((self.layout.bundle / "docs/UPDATES.ko.md").is_file())
        self.cli("status")

    def test_partial_legacy_optional_set_stays_partial(self):
        self.install("--gtk3")
        record = self.receipt()
        for flavour in session.FLAVOURS:
            if flavour != "Mint":
                key = "gtk3-" + flavour
                del record["units"][key]
                shutil.rmtree(self.layout.targets[key])
        self.layout.receipt.write_bytes(session.json_bytes(record))
        self.write_source("apps/gtk3/themes/Marshmallow-Mint/gtk-3.0/gtk.css", "next mint\n")
        self.cli("update", "--apply")
        self.assertEqual(set(self.receipt()["units"]), {"bundle", "gtk3-Mint"})
        self.assertFalse(self.layout.targets["gtk3-Cream"].exists())

    def test_option_flags_and_apply_status_are_rejected_before_writes(self):
        for action in ("update", "status", "recover"):
            for flag in ("--autostart", "--desktop-font", "--gtk3"):
                with self.subTest(action=action, flag=flag):
                    self.cli(action, flag, code=2)
        self.cli("status", "--apply", code=2)
        for action in ("install", "remove", "recover"):
            self.cli(action, "--details", "--apply", code=2)
        self.assertFalse(self.profile.exists())

    def test_install_points_changed_distribution_to_update(self):
        self.install()
        self.write_source("companion-shell/Fixture.qml", "changed\n")
        before = self.snapshot()
        result = self.cli("install", "--apply", code=1)
        self.assertIn("update", result.stderr)
        self.assertEqual(self.snapshot(), before)

    def test_edited_missing_symlink_or_permission_changed_installation_is_preserved(self):
        self.install()
        target = self.layout.bundle / "companion-shell/Fixture.qml"
        original = target.read_bytes()
        mode = target.stat().st_mode & 0o7777
        self.write_source("companion-shell/Fixture.qml", "new distribution\n")
        for change in ("edit", "missing", "symlink", "permissions", "extra"):
            with self.subTest(change=change):
                extra = self.layout.bundle / "personal.txt"
                if change == "edit": target.write_bytes(b"personal edit\n")
                elif change == "missing": target.unlink()
                elif change == "symlink":
                    target.unlink()
                    target.symlink_to(self.source / "companion-shell/Fixture.qml")
                elif change == "permissions": target.chmod(mode ^ 0o100)
                else: extra.write_bytes(b"personal notes\n")
                before = self.snapshot()
                expected = {
                    "edit": '수정 "companion-shell/Fixture.qml"',
                    "missing": '제거 "companion-shell/Fixture.qml"',
                    "symlink": "Fixture.qml",
                    "permissions": '권한 "companion-shell/Fixture.qml"',
                    "extra": '추가 "personal.txt"',
                }[change]
                for arguments in (("status", "--details"), ("update", "--apply"), ("remove", "--apply")):
                    self.assertIn(expected, self.cli(*arguments, code=1).stderr)
                self.assertEqual(self.snapshot(), before)
                if target.is_symlink(): target.unlink()
                target.write_bytes(original)
                target.chmod(mode)
                extra.unlink(missing_ok=True)

    def test_installed_drift_report_limits_details_and_preserves_every_file(self):
        self.install()
        for index in range(12):
            (self.layout.bundle / f"personal-{index:02}.txt").write_text("keep me\n")
        before = self.snapshot()
        result = self.cli("status", "--details", installed=True, code=1)
        self.assertIn("추가 12", result.stderr)
        self.assertIn('추가 "personal-07.txt"', result.stderr)
        self.assertNotIn("personal-08.txt", result.stderr)
        self.assertIn("그 밖의 변경 4개", result.stderr)
        self.assertEqual(self.snapshot(), before)

    def test_malformed_receipt_mode_details_still_stop_cleanly_without_writes(self):
        self.install()
        for modes in ({}, [], {".": "invalid"}):
            with self.subTest(modes=modes):
                record = self.receipt()
                record["units"]["bundle"]["modes"] = modes
                self.layout.receipt.write_bytes(session.json_bytes(record))
                before = self.snapshot()
                for arguments in (("status", "--details"), ("update", "--apply"), ("remove", "--apply")):
                    result = self.cli(*arguments, code=1)
                    self.assertIn("중단했습니다", result.stderr)
                    self.assertNotIn("Traceback", result.stderr)
                self.assertEqual(self.snapshot(), before)

    def test_config_mismatch_names_recorded_root_without_writes(self):
        self.install("--autostart")
        wrong_config = str(self.root / "different settings")
        before = self.snapshot()
        result = self.cli("status", "--config-home", wrong_config, code=1)
        self.assertIn("설치 당시 설정 경로", result.stderr)
        self.assertIn("--config-home", result.stderr)
        self.assertIn(str(self.layout.config), result.stderr)
        self.assertEqual(self.snapshot(), before)
        self.write_source("companion-shell/Fixture.qml", "next\n")
        self.interrupt_update("remove")
        before = self.snapshot()
        for arguments in (("status",), ("recover",), ("recover", "--apply")):
            result = self.cli(*arguments, "--config-home", wrong_config, code=1)
            self.assertIn(str(self.layout.config), result.stderr)
            self.assertNotIn(wrong_config, result.stderr)
        self.assertEqual(self.snapshot(), before)
        self.cli("recover", "--apply")
        self.assert_no_journal()

    def test_missing_or_linked_source_does_not_touch_installed_copy(self):
        self.install()
        source = self.source / "source/dark-palettes.json"
        original = source.read_bytes()
        source.unlink()
        before = self.snapshot()
        self.cli("update", "--apply", code=1)
        self.assertEqual(self.snapshot(), before)
        source.symlink_to(self.source / "LICENSE")
        self.cli("update", "--apply", code=1)
        self.assertEqual(self.snapshot(), before)
        source.unlink()
        source.write_bytes(original)

    def test_copy_failure_keeps_previous_payload_and_receipt(self):
        self.install("--desktop-font")
        self.write_source("companion-shell/Fixture.qml", "changed\n")
        before = self.snapshot(metadata=False)
        added, removed, units, raw = self.update_plan()
        original = session.copy_payload
        def fail_copy(payload, destination):
            if destination.name == "companion-shell":
                original(payload, destination)
                raise OSError("simulated disk full")
            return original(payload, destination)
        with mock.patch.object(session, "copy_payload", side_effect=fail_copy):
            with self.assertRaisesRegex(OSError, "disk full"):
                session.transact(self.layout, added, removed, units, raw)
        self.assertEqual(self.snapshot(metadata=False), before)
        self.assert_no_journal()

    def test_move_failure_rolls_back_replaced_payload_and_receipt(self):
        self.install("--gtk3")
        self.write_source("companion-shell/Fixture.qml", "changed\n")
        self.write_source("apps/gtk3/themes/Marshmallow-Mint/gtk-3.0/gtk.css", "changed mint\n")
        before = self.snapshot(metadata=False)
        added, removed, units, raw = self.update_plan()
        original = session.move_new
        failed = False
        def fail_move(source, destination):
            nonlocal failed
            if destination == self.layout.targets["gtk3-Mint"] and not failed:
                failed = True
                raise OSError("simulated move failure")
            return original(source, destination)
        with mock.patch.object(session, "move_new", side_effect=fail_move):
            with self.assertRaisesRegex(OSError, "move failure"):
                session.transact(self.layout, added, removed, units, raw)
        self.assertTrue(failed)
        self.assertEqual(self.snapshot(metadata=False), before)
        self.assert_no_journal()
        self.cli("update", "--apply")

    def interrupt_update(self, boundary, *, action="update", installed=False):
        script = """
import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import touch_session as session
layout = session.Layout(Path(os.environ['XDG_DATA_HOME']), Path(os.environ['XDG_CONFIG_HOME']))
boundary = sys.argv[2]
action = sys.argv[3]
real_move = session.move_new
def move(source, destination):
    real_move(source, destination)
    if ((boundary == 'remove' and source == layout.bundle)
        or (boundary == 'add' and destination == layout.bundle)
        or (boundary == 'receipt' and (source if action == 'remove' else destination) == layout.receipt)):
        os._exit(73)
session.move_new = move
real_publish = session.publish_update
def publish(path, record):
    real_publish(path, record)
    if boundary == 'commit' and record['committed']:
        os._exit(73)
session.publish_update = publish
sys.argv = ['touch_session.py', action, '--apply']
session.run()
"""
        directory = self.layout.bundle if installed else self.source
        result = subprocess.run([sys.executable, "-B", "-c", script, str(directory), boundary, action],
                                env=self.env, text=True, capture_output=True)
        self.assertEqual(result.returncode, 73, result.stdout + result.stderr)

    def test_recover_only_rolls_back_uncommitted_update_without_applying_new_source(self):
        self.install("--autostart", "--desktop-font", "--gtk3")
        old = self.snapshot(metadata=False)
        for boundary in ("remove", "add", "receipt"):
            with self.subTest(boundary=boundary):
                self.write_source("companion-shell/Fixture.qml", boundary + "\n")
                self.interrupt_update(boundary)
                interrupted = self.snapshot()
                preview = self.cli("recover").stdout
                self.assertIn("이전의 설치 상태로 되돌립니다", preview)
                self.assertIn("미리보기", preview)
                pending = self.cli("status", code=1).stderr
                self.assertIn("새로 받은 배포 폴더", pending)
                self.assertIn("touch_session.py recover --apply", pending)
                self.assertIn(str(self.layout.data), pending)
                self.assertIn(str(self.layout.config), pending)
                self.assertEqual(self.snapshot(), interrupted)
                self.cli("recover", "--apply")
                self.assertEqual(self.snapshot(metadata=False), old)
                self.assertIn("업데이트 가능", self.cli("status").stdout)
                self.assert_no_journal()

    def test_recover_only_cleans_committed_update_without_rolling_it_back(self):
        self.install()
        self.write_source("companion-shell/Fixture.qml", "committed update\n")
        self.interrupt_update("commit")
        installed = session.signature(self.layout.bundle)
        receipt = self.layout.receipt.read_bytes()
        before = self.snapshot()
        self.assertIn("완료된 작업의 임시 파일을 정리합니다", self.cli("recover").stdout)
        self.assertEqual(self.snapshot(), before)
        self.cli("recover", "--apply")
        self.assertEqual(session.signature(self.layout.bundle), installed)
        self.assertEqual(self.layout.receipt.read_bytes(), receipt)
        self.assert_no_journal()

    def test_interrupted_installed_remover_recovers_from_external_distribution_only(self):
        self.install("--autostart", "--desktop-font", "--gtk3")
        before = self.snapshot(metadata=False)
        self.interrupt_update("remove", action="remove", installed=True)
        self.assertFalse((self.layout.bundle / "touch_session.py").exists())
        # Recovery is self-contained in the journal, independent of release payloads.
        shutil.rmtree(self.source / "companion-shell")
        shutil.rmtree(self.source / "apps/gtk3")
        interrupted = self.snapshot()
        self.assertIn("이전의 설치 상태로 되돌립니다", self.cli("recover").stdout)
        self.assertEqual(self.snapshot(), interrupted)
        self.cli("recover", "--apply")
        self.assertEqual(self.snapshot(metadata=False), before)
        self.assertIn("새 배포본과 비교하지 않았습니다", self.cli("status", installed=True).stdout)
        self.assert_no_journal()

    def test_recovery_at_remove_receipt_and_commit_boundaries_keeps_private_settings(self):
        self.install("--autostart", "--desktop-font", "--gtk3")
        settings = self.layout.config / "marshmallow-touch.json"
        settings.write_text('{"memo":"keep me"}\n')
        original = self.snapshot(metadata=False)
        for boundary in ("receipt", "commit"):
            with self.subTest(boundary=boundary):
                self.interrupt_update(boundary, action="remove", installed=True)
                self.assertFalse((self.layout.bundle / "touch_session.py").exists())
                before = self.snapshot()
                preview = self.cli("recover").stdout
                self.assertIn("임시 파일을 정리합니다" if boundary == "commit" else "이전의 설치 상태로 되돌립니다", preview)
                self.assertEqual(self.snapshot(), before)
                self.cli("recover", "--apply")
                if boundary == "receipt":
                    self.assertEqual(self.snapshot(metadata=False), original)
                else:
                    self.assertFalse(any(path.exists() for path in self.layout.targets.values()))
                self.assertEqual(settings.read_text(), '{"memo":"keep me"}\n')
                self.assert_no_journal()

    def test_interrupted_update_is_readonly_until_applied_and_resumes(self):
        self.install("--autostart", "--desktop-font", "--gtk3")
        settings = self.layout.config / "marshmallow-touch.json"
        settings.write_text('{"memo":"소중한 메모"}\n', encoding="utf-8")
        private = settings.read_bytes()
        for boundary in ("remove", "add", "receipt", "commit"):
            with self.subTest(boundary=boundary):
                self.write_source("companion-shell/Fixture.qml", boundary + "\n")
                self.interrupt_update(boundary)
                self.assertTrue(self.layout.journal.exists())
                before = self.snapshot()
                self.cli("status", code=1)
                self.cli("update", code=1)
                self.assertEqual(self.snapshot(), before)
                self.cli("update", "--apply")
                self.assertEqual((self.layout.bundle / "companion-shell/Fixture.qml").read_text(), boundary + "\n")
                self.assertEqual(settings.read_bytes(), private)
                self.assert_no_journal()
                self.cli("status")

    def test_update_journal_and_receipt_use_hardened_validation(self):
        # The update/recover commands share main's validation of recovery
        # journals and receipts: malformed records stop before any file moves.
        self.install("--autostart", "--desktop-font", "--gtk3")
        settings = self.layout.config / "marshmallow-touch.json"
        settings.write_text('{"memo":"keep"}\n', encoding="utf-8")
        self.write_source("companion-shell/Fixture.qml", "hardened\n")
        self.interrupt_update("add")
        journal = self.layout.journal.read_bytes()
        record = json.loads(journal)
        tampered = []
        bad_hash = json.loads(journal)
        bad_hash["steps"][0]["item"]["contents"] = {"../escape": "0" * 64}
        tampered.append(("traversal name", bad_hash))
        bad_digest = json.loads(journal)
        first = bad_digest["steps"][0]["item"]
        first["contents"] = "not-a-digest" if isinstance(first["contents"], str) else {
            name: "not-a-digest" for name in first["contents"]}
        tampered.append(("malformed digest", bad_digest))
        duplicate = json.loads(journal)
        duplicate["steps"].append(duplicate["steps"][0])
        tampered.append(("duplicate step", duplicate))
        bad_store = json.loads(journal)
        bad_store["stores"] = {path: [-1, 0] for path in bad_store["stores"]}
        tampered.append(("store identity", bad_store))
        bad_mode = json.loads(journal)
        bad_mode["steps"][0]["item"]["modes"]["."] = 0o70000
        tampered.append(("mode range", bad_mode))
        for label, value in tampered:
            with self.subTest(label):
                self.layout.journal.write_bytes(session.json_bytes(value))
                before = self.snapshot()
                for args in (("recover",), ("recover", "--apply"), ("update", "--apply"), ("status",)):
                    self.cli(*args, code=1)
                    self.assertEqual(self.snapshot(), before, args)
        self.layout.journal.write_bytes(journal)
        self.assertEqual(json.loads(self.layout.journal.read_bytes()), record)
        self.cli("recover", "--apply")
        self.assert_no_journal()
        self.cli("update", "--apply")
        self.assertEqual((self.layout.bundle / "companion-shell/Fixture.qml").read_text(), "hardened\n")
        receipt = self.layout.receipt.read_bytes()
        broken = json.loads(receipt)
        broken["units"]["bundle"]["contents"] = "0" * 63
        self.layout.receipt.write_bytes(session.json_bytes(broken))
        before = self.snapshot()
        for args in (("status",), ("update", "--apply"), ("remove", "--apply")):
            self.cli(*args, code=1)
            self.assertEqual(self.snapshot(), before, args)
        self.layout.receipt.write_bytes(receipt)
        self.cli("status")
        self.assertEqual(settings.read_text(encoding="utf-8"), '{"memo":"keep"}\n')

    def test_recovery_keeps_new_user_collision_and_journal(self):
        self.install()
        self.write_source("companion-shell/Fixture.qml", "next\n")
        self.interrupt_update("remove")
        self.layout.bundle.mkdir()
        collision = self.layout.bundle / "personal.txt"
        collision.write_bytes(b"keep collision\n")
        before = self.snapshot()
        for action in ("recover", "update"):
            self.cli(action, "--apply", code=1)
        self.assertEqual(self.snapshot(), before)
        self.assertTrue(self.layout.journal.exists())
        self.assertEqual(collision.read_bytes(), b"keep collision\n")
        collision.unlink()
        self.layout.bundle.rmdir()
        self.cli("update", "--apply")
        self.assert_no_journal()

    def test_autostart_changed_in_system_settings_is_reported_not_fatal(self):
        # System Settings → Autostart disables an entry by adding Hidden=true,
        # its properties dialog rewrites it, and its Remove button deletes it.
        changes = {
            "hidden": lambda path: path.write_bytes(path.read_bytes() + b"Hidden=true\n"),
            "chmod": lambda path: path.chmod(0o600 if path.stat().st_mode & 0o7777 != 0o600 else 0o644),
            "deleted": lambda path: path.unlink(),
        }
        for label, change in changes.items():
            with self.subTest(label):
                self.install("--autostart", "--desktop-font")
                change(self.layout.autostart)
                edited = self.layout.autostart.read_bytes() if label != "deleted" else None
                before = self.snapshot()
                status = self.cli("status").stdout
                self.assertIn("자동 시작", status)
                self.assertIn("설치 이후 지워진 항목" if label == "deleted" else "설치 이후 바뀐 항목", status)
                self.assertNotIn("기록과 내용·권한이 일치합니다", status)
                self.assertIn(str(self.layout.autostart), status)
                self.assertIn("설치 기록에서 뺌", self.cli("remove").stdout)
                self.assertEqual(self.snapshot(), before)
                self.cli("remove", "--apply")
                self.assertFalse(self.layout.bundle.exists())
                self.assertFalse(self.layout.fonts.exists())
                self.assertFalse(self.layout.receipt.exists())
                if edited is None:
                    self.assertFalse(self.layout.autostart.exists())
                else:
                    self.assertEqual(self.layout.autostart.read_bytes(), edited)
                    self.layout.autostart.unlink()
                self.assert_no_journal()

    def test_deleted_autostart_can_be_reinstalled_or_forgotten(self):
        self.install("--autostart")
        original = self.layout.autostart.read_bytes()
        self.layout.autostart.unlink()
        preview = self.cli("install", "--autostart").stdout
        self.assertIn("다시 설치 " + str(self.layout.autostart), preview)
        self.cli("install", "--autostart", "--apply")
        self.assertEqual(self.layout.autostart.read_bytes(), original)
        self.assertIn("기록과 내용·권한이 일치합니다", self.cli("status").stdout)
        # Without the option, an update with nothing else to do only forgets it.
        self.layout.autostart.unlink()
        self.cli("update", "--apply")
        self.assertEqual(set(self.receipt()["units"]), {"bundle"})
        self.assertIn("기록과 내용·권한이 일치합니다", self.cli("status").stdout)
        self.assert_no_journal()

    def test_update_keeps_modified_optional_unit_and_updates_the_rest(self):
        self.install("--autostart", "--gtk3")
        self.layout.autostart.write_bytes(self.layout.autostart.read_bytes() + b"X-KDE-autostart-phase=2\n")
        edited = self.layout.autostart.read_bytes()
        self.write_source("companion-shell/Fixture.qml", "next\n")
        preview = self.cli("update").stdout
        self.assertIn("갱신 " + str(self.layout.bundle), preview)
        self.assertIn("설치 기록에서 뺌 " + str(self.layout.autostart), preview)
        self.cli("update", "--apply")
        self.assertEqual(self.layout.autostart.read_bytes(), edited)
        self.assertEqual((self.layout.bundle / "companion-shell/Fixture.qml").read_text(), "next\n")
        self.assertNotIn("autostart", self.receipt()["units"])
        # The user's file is now protected like any other existing file.
        self.assertIn("사용자 파일을 보존합니다", self.cli("install", "--autostart", "--apply", code=1).stderr)
        self.cli("remove", "--apply")
        self.assertEqual(self.layout.autostart.read_bytes(), edited)
        self.assert_no_journal()

    def test_deleted_bundle_is_reinstalled_and_removable(self):
        self.install("--desktop-font")
        shutil.rmtree(self.layout.bundle)
        status = self.cli("status").stdout
        self.assertIn("설치 이후 지워진 항목: 터치 셸", status)
        self.assertIn("다시 설치 " + str(self.layout.bundle), self.cli("update").stdout)
        self.cli("update", "--apply")
        self.assertTrue(self.layout.start.is_file())
        self.assertIn("현재 배포 원본과 같습니다", self.cli("status").stdout)
        shutil.rmtree(self.layout.bundle)
        self.cli("remove", "--apply")
        self.assertFalse(self.layout.fonts.exists())
        self.assertFalse(self.layout.receipt.exists())
        self.assert_no_journal()

    def test_receipt_from_earlier_code_is_still_read(self):
        # Receipts written before this change may also carry an "identity".
        self.install("--autostart")
        record = self.receipt()
        record["units"]["bundle"]["identity"] = [1, 2]
        self.layout.receipt.write_bytes(session.json_bytes(record))
        self.assertIn("기록과 내용·권한이 일치합니다", self.cli("status").stdout)
        self.layout.autostart.unlink()
        self.cli("remove", "--apply")
        self.assertFalse(self.layout.bundle.exists())
        self.assert_no_journal()

    def shift_devices(self, record, boot):
        def shift(value):
            return [value[0] + 7, value[1]]
        record["base"] = shift(record["base"])
        record["stores"] = {path: shift(value) for path, value in record["stores"].items()}
        for step in record["steps"]:
            step["item"]["identity"] = shift(step["item"]["identity"])
        if boot is None:
            record.pop("boot", None)
        else:
            record["boot"] = boot
        self.layout.journal.write_bytes(session.json_bytes(record))

    def test_recovery_after_a_reboot_that_renumbers_the_device(self):
        # Btrfs subvolumes get an anonymous device number in mount order.
        self.install("--autostart", "--desktop-font")
        old = self.snapshot(metadata=False)
        for boot in ("00000000-0000-0000-0000-000000000000", None):
            with self.subTest(boot=boot):
                self.write_source("companion-shell/Fixture.qml", str(boot) + "\n")
                self.interrupt_update("add")
                record = json.loads(self.layout.journal.read_bytes())
                self.assertEqual(record["boot"], session.boot_id())
                same_boot = json.loads(json.dumps(record))
                self.shift_devices(same_boot, record["boot"])
                before = self.snapshot()
                self.cli("recover", "--apply", code=1)
                self.assertEqual(self.snapshot(), before)
                self.shift_devices(record, boot)
                self.cli("recover", "--apply")
                self.assertEqual(self.snapshot(metadata=False), old)
                self.assert_no_journal()
        self.write_source("companion-shell/Fixture.qml", "inode\n")
        self.interrupt_update("add")
        record = json.loads(self.layout.journal.read_bytes())
        record["boot"] = "00000000-0000-0000-0000-000000000000"
        record["base"][1] += 1
        self.layout.journal.write_bytes(session.json_bytes(record))
        self.cli("recover", "--apply", code=1)

    def test_empty_journal_has_a_way_out(self):
        self.install("--autostart")
        self.write_source("companion-shell/Fixture.qml", "next\n")
        self.interrupt_update("remove")
        stores = sorted(self.profile.rglob(".marshmallow-touch-*"))
        self.assertTrue(stores)
        self.layout.journal.write_bytes(b"")
        before = self.snapshot()
        for arguments in (("status",), ("recover",), ("recover", "--apply"), ("update", "--apply")):
            result = self.cli(*arguments, code=1)
            self.assertIn("비어 있거나 손상", result.stderr)
            self.assertIn("--discard-damaged-journal", result.stderr)
            self.assertNotIn("Expecting value", result.stderr)
            self.assertEqual(self.snapshot(), before)
        self.cli("recover", "--discard-damaged-journal", code=2)
        result = self.cli("recover", "--apply", "--discard-damaged-journal")
        self.assertIn("손상된 복구 기록을 보관했습니다", result.stdout)
        self.assertFalse(self.layout.journal.exists())
        self.assertTrue(list(self.layout.base.glob(session.JOURNAL + ".damaged-*")))
        # The staging folders may hold the previous installation: keep them.
        self.assertEqual(sorted(self.profile.rglob(".marshmallow-touch-*")), stores)
        self.assertIn("설치 이후 지워진 항목: 터치 셸", self.cli("status").stdout)
        self.cli("update", "--apply")
        self.assertEqual((self.layout.bundle / "companion-shell/Fixture.qml").read_text(), "next\n")
        self.assertEqual(sorted(self.profile.rglob(".marshmallow-touch-*")), stores)
        for store in stores:
            shutil.rmtree(store)
        # A readable journal is never discarded.
        self.write_source("companion-shell/Fixture.qml", "later\n")
        self.interrupt_update("remove")
        self.cli("recover", "--apply", "--discard-damaged-journal", code=1)
        self.assertTrue(self.layout.journal.exists())

    def test_copy_killed_before_the_journal_leaves_no_orphan(self):
        self.install("--desktop-font")
        self.write_source("companion-shell/Fixture.qml", "next\n")
        script = """
import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import touch_session as session
real = session.copy_payload
def copy(payload, dest):
    real(payload, dest)
    os._exit(73)
session.copy_payload = copy
sys.argv = ['touch_session.py', 'update', '--apply']
session.run()
"""
        result = subprocess.run([sys.executable, "-B", "-c", script, str(self.source)],
                                env=self.env, text=True, capture_output=True)
        self.assertEqual(result.returncode, 73, result.stderr)
        self.assertFalse(self.layout.journal.exists())
        orphans = list(self.profile.rglob(".marshmallow-touch-*"))
        self.assertTrue(orphans)
        personal = self.layout.base / (".marshmallow-touch-" + "f" * 32)
        personal.mkdir(mode=0o700)
        (personal / "notes").write_text("keep")
        intent = self.layout.base / (session.INTENT + "f" * 32)
        intent.write_bytes(b"")
        result = self.cli("update", "--apply")
        self.assertIn(str(personal), result.stderr)
        self.assertEqual((personal / "notes").read_text(), "keep")
        self.assertTrue(intent.exists())
        self.assertFalse(any(path.exists() for path in orphans))
        self.assertEqual((self.layout.bundle / "companion-shell/Fixture.qml").read_text(), "next\n")

    def test_metadata_reaches_the_disk_before_it_is_published(self):
        self.install()
        self.write_source("companion-shell/Fixture.qml", "next\n")
        events = []
        real_fsync, real_move, real_replace = os.fsync, session.move_new, os.replace
        real_flush = session.flush_stores
        def flush(layout, stores):
            self.assertIn(self.layout.base, {store.parent for store in stores})
            real_flush(layout, stores)
            events.append(("sync",))
        def fsync(fd):
            events.append(("fsync", os.readlink(f"/proc/self/fd/{fd}")))
            return real_fsync(fd)
        def move(src, dst):
            events.append(("move", str(dst)))
            return real_move(src, dst)
        def replace(src, dst):
            events.append(("replace", str(dst)))
            return real_replace(src, dst)
        added, removed, units, raw = self.update_plan()
        with mock.patch.object(os, "fsync", side_effect=fsync), \
                mock.patch.object(session, "flush_stores", side_effect=flush), \
                mock.patch.object(os, "replace", side_effect=replace), \
                mock.patch.object(session, "move_new", side_effect=move):
            session.transact(self.layout, added, removed, units, raw)
        journal = str(self.layout.journal)
        published = events.index(("move", journal))
        self.assertIn(("sync",), events[:published])
        self.assertTrue(any(e[0] == "fsync" and "new-journal" in e[1] for e in events[:published]))
        receipt_slot = str(session.store_for(self.layout, "receipt", "")) + r"[0-9a-f]{32}/\d+"
        self.assertTrue(any(e[0] == "fsync" and re.fullmatch(receipt_slot, e[1]) for e in events[:published]))
        self.assertEqual(events[published + 1], ("fsync", str(self.layout.base)))
        committed = events.index(("replace", journal))
        self.assertIn(("sync",), events[published + 1:committed])
        self.assertTrue(events[committed - 1][0] == "fsync")
        self.assert_no_journal()

    def test_update_and_remove_refuse_while_the_installed_shell_runs(self):
        self.install("--autostart")
        self.write_source("companion-shell/Fixture.qml", "next\n")
        proc = self.root / "proc"
        def process(pid, *argv):
            (proc / str(pid)).mkdir(parents=True)
            (proc / str(pid) / "cmdline").write_bytes(b"\0".join(os.fsencode(a) for a in argv) + b"\0")
            (proc / str(pid) / "exe").symlink_to(argv[0])
        process(100, "/usr/bin/qs", "--no-duplicate", "--path", str(self.layout.bundle / "companion-shell/shell.qml"))
        process(200, "/usr/bin/kate", str(self.layout.bundle / "companion-shell/shell.qml"))
        process(300, "/usr/bin/qs", "--path", str(self.source / "companion-shell/shell.qml"))
        (proc / "self").mkdir()
        before = self.snapshot()
        # In-process runs must never fall back to the developer's own XDG directories.
        roots = ["--data-home", str(self.layout.data), "--config-home", str(self.layout.config)]
        with mock.patch.object(session, "PROC", proc), mock.patch.dict(os.environ, {
                "HOME": str(self.profile), "XDG_DATA_HOME": str(self.layout.data),
                "XDG_CONFIG_HOME": str(self.layout.config)}):
            self.assertEqual(session.running_shells(self.layout), [100])
            for action in ("update", "remove"):
                with self.subTest(action=action), mock.patch.object(sys, "argv", ["touch_session.py", action, "--apply", *roots]):
                    with self.assertRaisesRegex(ValueError, "PID 100"):
                        session.run()
                    self.assertEqual(self.snapshot(), before)
            # Changes that leave the bundle alone are not blocked.
            self.write_source("companion-shell/Fixture.qml", "import QtQuick\nItem {}\n")
            self.layout.autostart.unlink()
            with mock.patch.object(sys, "argv", ["touch_session.py", "install", "--autostart", "--apply", *roots]):
                session.run()
            self.assertTrue(self.layout.autostart.exists())
        self.write_source("companion-shell/Fixture.qml", "next\n")
        self.cli("update", "--apply")

    def test_restart_without_pidfd_requires_manual_stop(self):
        shell = self.layout.start.with_name("shell.qml")
        with mock.patch.object(session, "shell_pids", return_value=[100]), \
                mock.patch.object(session.os, "pidfd_open", None), \
                mock.patch.object(session.signal, "pidfd_send_signal") as sent:
            with self.assertRaisesRegex(ValueError, "직접 종료"):
                session.stop_shells(shell)
            sent.assert_not_called()

    def test_restart_without_kernel_pidfd_requires_manual_stop(self):
        shell = self.layout.start.with_name("shell.qml")
        with mock.patch.object(session, "shell_pids", return_value=[100]), \
                mock.patch.object(session.os, "pidfd_open", side_effect=OSError(errno.ENOSYS, "unsupported")), \
                mock.patch.object(session.signal, "pidfd_send_signal") as sent:
            with self.assertRaisesRegex(ValueError, "직접 종료"):
                session.stop_shells(shell)
            sent.assert_not_called()

    def test_restart_stops_only_a_quickshell_launch_with_the_exact_config(self):
        proc = self.root / "proc"
        shell = self.layout.start.with_name("shell.qml")

        def process(pid, exe, *args):
            entry = proc / str(pid)
            entry.mkdir(parents=True)
            (entry / "exe").symlink_to(exe)
            (entry / "cmdline").write_bytes(b"\0".join(map(os.fsencode, ("qs", *args))) + b"\0")

        process(100, "/usr/bin/quickshell", "--no-duplicate", "--path", str(shell))
        process(200, "/usr/bin/quickshell", "--path", str(shell.with_name("other.qml")))
        process(300, "/usr/bin/quickshell", "log", "--path", str(shell))
        process(400, "/usr/bin/python3", "--path", str(shell))
        process(500, "/usr/bin/quickshell", "--path", str(self.source / "companion-shell/shell.qml"))
        process(600, "/usr/bin/quickshell", "-p", str(shell.parent))
        fd = os.open(os.devnull, os.O_RDONLY)
        with mock.patch.object(session, "PROC", proc), mock.patch.object(session.os, "pidfd_open", return_value=fd) as pin, \
                mock.patch.object(session.signal, "pidfd_send_signal", side_effect=lambda *_: (proc / "100/cmdline").unlink()) as sent:
            self.assertTrue(session.stop_shells(shell))
            pin.assert_called_once_with(100)
            sent.assert_called_once_with(fd, signal.SIGTERM)
            self.assertEqual(session.running_shells(self.layout), [600])

    def test_restart_update_stops_before_the_transaction_and_relaunches_after_commit(self):
        self.install()
        self.write_source("companion-shell/Fixture.qml", "new contents\n")
        target = self.layout.bundle / "companion-shell/Fixture.qml"
        events = []

        def stop(*args, **kwargs):
            self.assertNotEqual(target.read_text(), "new contents\n")
            self.assertFalse(self.layout.journal.exists())
            events.append("stop")
            return True

        def relaunch(layout):
            self.assertEqual(layout.start, self.layout.start)
            self.assertEqual(target.read_text(), "new contents\n")
            self.assert_no_journal()
            events.append("relaunch")

        with mock.patch.object(sys, "argv", self.restart_args()), mock.patch.dict(os.environ, self.env), \
                mock.patch.object(session, "stop_shells", side_effect=stop), \
                mock.patch.object(session, "relaunch_shell", side_effect=relaunch):
            session.run()
        self.assertEqual(events, ["stop", "relaunch"])

    def restart_args(self):
        return ["touch_session.py", "update", "--apply", "--restart", "--data-home", str(self.layout.data),
                "--config-home", str(self.layout.config)]

    def test_restart_update_keeps_the_committed_update_when_relaunch_fails(self):
        self.install()
        self.write_source("companion-shell/start.sh", "#!/bin/sh\nexit 23\n")
        with mock.patch.object(sys, "argv", self.restart_args()), mock.patch.dict(os.environ, self.env), \
                mock.patch.object(session, "stop_shells", return_value=True):
            with self.assertRaisesRegex(ValueError, "업데이트는 완료했지만.*종료 코드 23"):
                session.run()
        self.assertEqual(self.layout.start.read_text(), "#!/bin/sh\nexit 23\n")
        self.assert_no_journal()

    def test_restart_without_a_running_instance_updates_without_launching(self):
        self.install()
        self.write_source("companion-shell/Fixture.qml", "new contents\n")
        with mock.patch.object(sys, "argv", self.restart_args()), mock.patch.dict(os.environ, self.env), \
                mock.patch.object(session, "stop_shells", return_value=False), \
                mock.patch.object(session, "relaunch_shell") as relaunch:
            session.run()
            relaunch.assert_not_called()
        self.assertEqual((self.layout.bundle / "companion-shell/Fixture.qml").read_text(), "new contents\n")
        self.assert_no_journal()

    def test_restart_requires_update_and_apply(self):
        self.assertIn("--restart", self.cli("update", "--restart", code=2).stderr)
        self.assertIn("--restart", self.cli("install", "--apply", "--restart", code=2).stderr)
        self.assertFalse(self.profile.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
