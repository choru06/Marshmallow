#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise independent install/update/remove with a disposable distribution."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import touch_session as session


class StandaloneInstallTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="mm-standalone-install-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "distribution"
        self.data = self.root / "data"
        self.config = self.root / "config"
        self.plasma = session.Layout(self.data, self.config)
        self.standalone = session.Layout(self.data, self.config, standalone=True)
        self.tools = self.root / "bin"
        self.tools.mkdir()
        self.calls = self.root / "kde-calls"
        self.env = {"PATH": str(self.tools) + os.pathsep + os.defpath,
                    "HOME": str(self.root), "XDG_DATA_HOME": str(self.data),
                    "XDG_CONFIG_HOME": str(self.config), "XDG_CURRENT_DESKTOP": "KDE",
                    "PYTHONDONTWRITEBYTECODE": "1", "LC_ALL": "C.UTF-8",
                    "KDE_CALLS": str(self.calls)}
        # Even on a runner with no KDE installed, detect any unintended
        # Plasma config read/write or D-Bus reconfiguration.
        for tool in ("kwriteconfig6", "kreadconfig6", "qdbus6"):
            path = self.tools / tool
            path.write_text('#!/bin/sh\nprintf "%s\\n" "$0" >> "$KDE_CALLS"\nexit 99\n')
            path.chmod(0o755)
        directories = {"companion-shell", "native-notifications", "apps/styles", "apps/lab",
                       "data/plasma/wallpapers/org.marshmallow.lockscreen/contents/ui/weather"}
        for name in session.BUNDLE_FILES + session.STANDALONE_DOCS:
            if name in directories:
                self.write(name + "/fixture", "fixture\n")
            elif name not in ("touch_session.py", "manage.py"):
                self.write(name, "fixture\n")
        for name in ("touch_session.py", "manage.py", "touch_rollback.py"):
            shutil.copy2(ROOT / name, self.source / name)
        shutil.copy2(ROOT / "apps/__init__.py", self.source / "apps/__init__.py")
        for module in ("native", "compat"):
            shutil.copytree(ROOT / "apps" / module, self.source / "apps" / module,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "tests"))
        shutil.copytree(ROOT / "companion-shell/mallow-kit", self.source / "companion-shell/mallow-kit")
        shutil.copy2(ROOT / "source/design.json", self.source / "source/design.json")
        self.write("companion-shell/start.sh", "#!/bin/sh\nexit 0\n", executable=True)
        self.write("companion-shell/standalone/start.sh", "#!/bin/sh\nexit 0\n", executable=True)
        self.daemon = self.source / "build/standalone-rust/release/marshmallow-daemon"

    def write(self, name, value, *, executable=False):
        path = self.source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value, encoding="utf-8")
        if executable:
            path.chmod(0o755)
        return path

    def build(self, content="daemon-v1\n"):
        return self.write(str(self.daemon.relative_to(self.source)), content, executable=True)

    def cli(self, *args, installed=False, code=0):
        script = (self.standalone.bundle if installed else self.source) / "touch_session.py"
        result = subprocess.run([sys.executable, "-B", str(script), *args],
                                env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result

    def test_independent_lifecycle_never_touches_plasma_receipt_or_config(self):
        # Legacy install without a daemon must still be supported.
        self.cli("install", "--apply")
        self.config.mkdir(exist_ok=True)
        kwinrc = self.config / "kwinrc"
        kwinrc.write_text("user-owned configuration\n")
        receipt = self.plasma.receipt.read_bytes()
        self.build()
        preview = self.cli("install", "--standalone")
        self.assertIn(str(self.standalone.bundle), preview.stdout)
        self.assertFalse(self.standalone.base.exists())
        applied = self.cli("install", "--standalone", "--apply")
        self.assertIn("MARSHMALLOW_DAEMON=", applied.stdout)
        self.assertIn("standalone/start.sh", applied.stdout)
        binary = self.standalone.bundle / "companion-shell/bin/marshmallow-daemon"
        self.assertEqual(binary.read_text(), "daemon-v1\n")
        self.assertTrue(os.access(binary, os.X_OK))
        self.assertTrue((self.standalone.bundle / "apps/compat/vm.py").is_file())
        self.assertTrue((self.standalone.bundle / "apps/compat/qcow.py").is_file())
        self.assertTrue((self.standalone.bundle / "apps/compat/vm_backup.py").is_file())
        self.assertFalse((self.standalone.bundle / "apps/compat/tests").exists())
        for name in session.STANDALONE_DOCS:
            self.assertTrue((self.standalone.bundle / name).is_file())
        record = json.loads(self.standalone.receipt.read_bytes())
        self.assertEqual(set(record["units"]), {"bundle"})
        self.assertNotIn("kwin_meta", record)
        self.assertFalse(self.standalone.autostart.exists())
        self.assertIn("설치됨", self.cli("status", installed=True).stdout)
        self.cli("update", "--apply", installed=True, code=1)
        self.build("daemon-v2\n")
        self.cli("update", "--standalone", "--apply")
        self.assertEqual(binary.read_text(), "daemon-v2\n")
        self.cli("recover", "--standalone", "--apply")
        self.cli("remove", "--apply", installed=True)
        self.assertFalse(self.standalone.bundle.exists())
        self.assertFalse(self.standalone.receipt.exists())
        self.assertEqual(self.plasma.receipt.read_bytes(), receipt)
        self.assertTrue(self.plasma.bundle.is_dir())
        self.assertEqual(kwinrc.read_text(), "user-owned configuration\n")
        self.assertFalse(self.calls.exists())

    def test_backup_status_card_and_helper_are_preserved_together(self):
        files = ("companion-shell/FileBackupCard.qml", "companion-shell/standalone/file_backup.py")
        for name in files:
            shutil.copy2(ROOT / name, self.source / name)
        self.build()
        for action in ("install", "update"):
            if action == "update":
                self.build("daemon-v2\n")
            self.cli(action, "--standalone", "--apply")
            for name in files:
                self.assertEqual((self.standalone.bundle / name).read_bytes(), (ROOT / name).read_bytes())
        self.assertFalse((self.config / "systemd/user").exists())

    def test_disk_settings_components_are_installed_and_upgraded(self):
        files = ("companion-shell/DiskSpaceCard.qml", "companion-shell/StorageMeter.qml",
                 "companion-shell/DiskHealthCard.qml", "companion-shell/DiskHealthLogic.js")
        for name in files:
            self.write(name, "// placeholder in the previous distribution\n")
        self.build()
        self.cli("install", "--standalone", "--apply")
        for name in files:
            self.assertEqual((self.standalone.bundle / name).read_bytes(), (self.source / name).read_bytes())
            shutil.copy2(ROOT / name, self.source / name)
        self.cli("update", "--standalone", "--apply")
        for name in files:
            self.assertEqual((self.standalone.bundle / name).read_bytes(), (ROOT / name).read_bytes())

    def test_installed_remover_keeps_its_product_and_default_data_root(self):
        other = self.root / "other-data"
        self.cli("install", "--data-home", str(other), "--apply")
        other_plasma = session.Layout(other, self.config)
        receipt = other_plasma.receipt.read_bytes()
        self.build()
        self.cli("install", "--standalone", "--apply")
        self.env["XDG_DATA_HOME"] = str(other)
        preview = self.cli("remove", installed=True)
        self.assertIn(str(self.standalone.bundle), preview.stdout)
        self.cli("remove", "--apply", installed=True)
        self.assertFalse(self.standalone.receipt.exists())
        self.assertEqual(other_plasma.receipt.read_bytes(), receipt)
        self.assertTrue(other_plasma.bundle.is_dir())

    def test_native_package_and_managed_launcher_lifecycle(self):
        from apps.native.native_package import SHARED_KIT_FILES

        self.build()
        self.cli("install", "--standalone")
        self.assertFalse(self.standalone.task_manager.exists())
        self.assertFalse(self.standalone.base.exists())
        self.cli("install", "--standalone", "--apply")
        bundle = self.standalone.bundle
        self.assertTrue((bundle / "apps/native/qml/Processes.qml").is_file())
        self.assertTrue((bundle / "source/design.json").is_file())
        for name in sorted(SHARED_KIT_FILES):
            self.assertEqual((bundle / name).read_bytes(), (ROOT / name).read_bytes(), name)
        self.assertFalse((bundle / "apps/native/tests").exists())
        self.assertFalse(self.standalone.task_manager.exists())
        self.cli("install", "--standalone", "--task-manager", "--apply")
        entry = self.standalone.task_manager
        self.assertIn("Path=" + str(bundle), entry.read_text())
        self.assertIn("X-Marshmallow-Managed=standalone", entry.read_text())
        receipt = json.loads(self.standalone.receipt.read_bytes())
        self.assertEqual(set(receipt["units"]), {"bundle", "task-manager"})
        self.build("daemon-v2")
        self.cli("update", "--standalone", "--apply")
        self.assertEqual(set(json.loads(self.standalone.receipt.read_bytes())["units"]), {"bundle", "task-manager"})
        self.cli("remove", "--apply", installed=True)
        self.assertFalse(entry.exists())
        self.assertFalse(bundle.exists())

    def test_manual_launcher_conflict_and_user_edits_preserved(self):
        self.build()
        entry = self.standalone.task_manager
        entry.parent.mkdir(parents=True)
        entry.write_text("manual")
        self.cli("install", "--standalone", "--task-manager", "--apply", code=1)
        self.assertEqual(entry.read_text(), "manual")
        self.assertFalse(self.standalone.bundle.exists())
        entry.unlink()
        self.cli("install", "--standalone", "--task-manager", "--apply")
        entry.write_text("edited")
        self.build("daemon-v2")
        self.cli("update", "--standalone", "--apply")
        self.assertEqual(entry.read_text(), "edited")
        self.assertNotIn("task-manager", json.loads(self.standalone.receipt.read_bytes())["units"])
        self.cli("remove", "--apply", installed=True)
        self.assertEqual(entry.read_text(), "edited")

    def test_native_app_guard_blocks_update_and_remove(self):
        from apps.native.native_package import installed_bundle_guard
        self.build()
        self.cli("install", "--standalone", "--task-manager", "--apply")
        receipt = self.standalone.receipt.read_bytes()
        self.build("daemon-v2")
        with installed_bundle_guard(self.standalone.bundle):
            self.cli("update", "--standalone", "--apply", code=1)
            self.cli("remove", "--standalone", "--apply", code=1)
            self.assertEqual(self.standalone.receipt.read_bytes(), receipt)
            self.assertFalse(self.standalone.journal.exists())
        self.cli("update", "--standalone", "--apply")
        self.cli("remove", "--standalone", "--apply")

    def test_missing_native_runtime_and_plasma_option_rejected(self):
        self.build()
        self.cli("install", "--task-manager", "--apply", code=2)
        (self.source / "apps/native/process_intel.py").unlink()
        self.cli("install", "--standalone", "--apply", code=1)
        self.assertFalse(self.data.exists())

    def test_plasma_only_modules_are_not_copied_or_fingerprinted(self):
        omitted = ("companion-shell/NotificationAction.qml", "companion-shell/ClockWindowState.qml",
                   "companion-shell/notification-center/open_history.py",
                   "companion-shell/window-state/ActiveWindowMonitor.qml",
                   "companion-shell/window-state/qmldir", "companion-shell/window-state/windowstate.py",
                   "native-notifications/desktop_history.py")
        retained = ("companion-shell/window-state/WindowStateLogic.js",
                    "companion-shell/window-state/LICENSE.txt", "companion-shell/PairingPanel.qml",
                    "companion-shell/pairing/backend/pairctl.py", "companion-shell/NotifyCenter.qml")
        for name in omitted + retained:
            self.write(name, "original\n")
        # Install the legacy Plasma fixture before adding a daemon: otherwise
        # the installer deliberately tries to configure the Plasma Meta key.
        self.cli("install", "--apply")
        self.build()
        self.cli("install", "--standalone", "--apply")
        for name in omitted:
            self.assertTrue((self.plasma.bundle / name).is_file(), name)
            self.assertFalse((self.standalone.bundle / name).exists(), name)
        for name in retained:
            self.assertEqual((self.standalone.bundle / name).read_text(), "original\n", name)
        receipt = self.standalone.receipt.read_bytes()
        for name in omitted:
            self.write(name, "changed Plasma source\n")
        self.cli("update", "--standalone", "--apply")
        self.assertEqual(self.standalone.receipt.read_bytes(), receipt)
        self.write(retained[0], "changed shared source\n")
        self.cli("update", "--standalone", "--apply")
        self.assertEqual((self.standalone.bundle / retained[0]).read_text(), "changed shared source\n")
        self.assertNotEqual(self.standalone.receipt.read_bytes(), receipt)
        self.assertIn("설치됨", self.cli("status", installed=True).stdout)
        self.cli("remove", "--apply", installed=True)
        self.assertTrue(self.plasma.bundle.is_dir())

    def test_symlinked_window_state_does_not_escape_bundle_selection(self):
        self.build()
        external = self.root / "external-window-state"
        external.mkdir()
        (external / "ActiveWindowMonitor.qml").write_text("external")
        (self.source / "companion-shell/window-state").symlink_to(external, target_is_directory=True)
        self.cli("install", "--standalone", "--apply", code=1)
        self.assertFalse(self.standalone.bundle.exists())
        self.assertEqual((external / "ActiveWindowMonitor.qml").read_text(), "external")

    def test_weather_bundle_uses_companion_source_without_plasma_tree(self):
        mirror = session.PLASMA_WEATHER
        canonical = "companion-shell/weather/WeatherScene.qml"
        self.write(canonical, "canonical-v1\n")
        self.write(mirror + "/WeatherScene.qml", "legacy-mirror\n")
        self.cli("install", "--apply")
        self.build()
        self.cli("install", "--standalone", "--apply")
        self.assertEqual((self.plasma.bundle / mirror / "WeatherScene.qml").read_text(), "legacy-mirror\n")
        self.assertEqual((self.standalone.bundle / canonical).read_text(), "canonical-v1\n")
        self.assertFalse((self.standalone.bundle / "data/plasma").exists())
        receipt = self.standalone.receipt.read_bytes()
        self.write(mirror + "/WeatherScene.qml", "changed mirror\n")
        self.cli("update", "--standalone", "--apply")
        self.assertEqual(self.standalone.receipt.read_bytes(), receipt)
        # A distribution with no Plasma tree can update and freshly install.
        shutil.rmtree(self.source / "data/plasma")
        self.write(canonical, "canonical-v2\n")
        self.cli("update", "--standalone", "--apply")
        self.assertEqual((self.standalone.bundle / canonical).read_text(), "canonical-v2\n")
        self.assertNotEqual(self.standalone.receipt.read_bytes(), receipt)
        self.cli("remove", "--apply", installed=True)
        self.cli("install", "--standalone", "--apply")
        self.assertEqual((self.standalone.bundle / canonical).read_text(), "canonical-v2\n")
        self.assertFalse((self.standalone.bundle / "data/plasma").exists())
        self.assertEqual((self.plasma.bundle / mirror / "WeatherScene.qml").read_text(), "legacy-mirror\n")
        self.assertFalse(self.calls.exists())

    def test_missing_daemon_fails_before_install_or_update_writes(self):
        self.cli("install", "--standalone", "--apply", code=1)
        self.assertFalse(self.data.exists())
        self.build()
        self.cli("install", "--standalone", "--apply")
        binary = self.standalone.bundle / "companion-shell/bin/marshmallow-daemon"
        receipt = self.standalone.receipt.read_bytes()
        self.daemon.unlink()
        self.cli("update", "--standalone", "--apply", code=1)
        self.assertEqual(binary.read_text(), "daemon-v1\n")
        self.assertEqual(self.standalone.receipt.read_bytes(), receipt)
        self.assertFalse(self.standalone.journal.exists())

    def test_prepackaged_daemon_is_tracked_without_rebuilding(self):
        self.write("companion-shell/bin/marshmallow-daemon", "packaged\n", executable=True)
        self.cli("install", "--standalone", "--apply")
        binary = self.standalone.bundle / "companion-shell/bin/marshmallow-daemon"
        self.assertEqual(binary.read_text(), "packaged\n")
        self.assertIn("기록과 내용·권한이 일치", self.cli("status", installed=True).stdout)
        self.cli("remove", "--standalone", "--apply")

    def test_invalid_packaged_daemon_does_not_fall_back_to_build(self):
        self.build()
        shipped = self.write("companion-shell/bin/marshmallow-daemon", "not executable\n")
        self.cli("install", "--standalone", "--apply", code=1)
        self.assertFalse(self.data.exists())
        shipped.unlink()
        shipped.symlink_to(self.daemon)
        self.cli("install", "--standalone", "--apply", code=1)
        self.assertFalse(self.data.exists())

    def test_symlinked_bin_and_missing_launcher_are_rejected(self):
        self.build()
        target = self.root / "external-bin"
        target.mkdir()
        (self.source / "companion-shell/bin").symlink_to(target, target_is_directory=True)
        self.cli("install", "--standalone", "--apply", code=1)
        self.assertFalse(self.data.exists())
        self.assertEqual(list(target.iterdir()), [])
        (self.source / "companion-shell/bin").unlink()
        (self.source / "companion-shell/standalone/start.sh").unlink()
        self.cli("install", "--standalone", "--apply", code=1)
        self.assertFalse(self.data.exists())

    def test_shared_options_and_automatic_restart_are_rejected(self):
        for option in ("--autostart", "--desktop-font", "--gtk3"):
            with self.subTest(option=option):
                self.cli("install", "--standalone", "--apply", option, code=2)
        self.cli("update", "--standalone", "--apply", "--restart", code=2)
        self.assertFalse(self.data.exists())

    def test_checkpoint_and_rollback_preserve_settings_and_launcher(self):
        import touch_rollback
        self.build()
        self.cli("install", "--standalone", "--task-manager", "--apply")
        binary = self.standalone.bundle / "companion-shell/bin/marshmallow-daemon"
        self.config.mkdir(exist_ok=True)
        settings = self.config / "marshmallow-touch.json"
        settings.write_bytes(b'{"schemaVersion":5,"memo":"keep"}')
        entry = self.standalone.task_manager
        entry_before = session.signature(entry)
        old = session.recorded(session.signature(self.standalone.bundle))
        self.assertEqual(json.loads(self.cli("recovery-status", "--standalone").stdout)["next"], "checkpoint")
        self.cli("checkpoint", "--standalone")
        target = touch_rollback.target(self.standalone)
        self.assertFalse(target.exists())
        self.cli("checkpoint", "--standalone", "--apply")
        self.build("daemon-v2")
        self.cli("update", "--standalone", "--apply")
        self.assertEqual(binary.read_text(), "daemon-v2")
        self.assertEqual(json.loads(self.cli("recovery-status", "--standalone").stdout)["next"], "rollback-preview")
        plan = json.loads(self.cli("rollback", "--standalone").stdout)
        self.cli("rollback", "--standalone", "--apply", code=2)
        self.cli("rollback", "--standalone", "--apply", "--rollback-token", "0"*64, code=1)
        self.cli("rollback", "--apply", "--rollback-token", plan["token"], installed=True, code=1)
        self.cli("rollback", "--standalone", "--apply", "--rollback-token", plan["token"])
        self.assertEqual(session.recorded(session.signature(self.standalone.bundle)), old)
        self.assertEqual(binary.read_text(), "daemon-v1\n")
        self.assertEqual(session.signature(entry), entry_before)
        self.assertEqual(settings.read_bytes(), b'{"schemaVersion":5,"memo":"keep"}')
        self.assertTrue(target.is_dir())
        self.assertFalse(self.standalone.journal.exists())
        self.assertEqual(json.loads(self.cli("recovery-status", "--standalone").stdout)["checkpoint"], "identical")
        self.cli("remove", "--standalone", "--apply")
        self.assertTrue(target.is_dir())

    def test_rollback_transaction_failure_restores_current_installation(self):
        import touch_rollback
        self.build()
        self.cli("install", "--standalone", "--apply")
        self.cli("checkpoint", "--standalone", "--apply")
        self.build("daemon-v2")
        self.cli("update", "--standalone", "--apply")
        before = session.recorded(session.signature(self.standalone.bundle))
        receipt = self.standalone.receipt.read_bytes()
        plan = json.loads(self.cli("rollback", "--standalone").stdout)
        stage = session.stage_item
        failed = False
        def fail_once(source, dest, item, strict=True):
            nonlocal failed
            if dest == self.standalone.bundle and not failed:
                failed = True
                raise OSError("fixture interrupted replacement")
            return stage(source, dest, item, strict)
        with mock.patch.object(session, "SOURCE", self.source), session.locks(self.standalone, True):
            with mock.patch.object(session, "stage_item", side_effect=fail_once):
                with self.assertRaises(OSError):
                    touch_rollback.rollback(session, self.standalone, apply=True, token=plan["token"])
        self.assertTrue(failed)
        self.assertEqual(session.recorded(session.signature(self.standalone.bundle)), before)
        self.assertEqual(self.standalone.receipt.read_bytes(), receipt)
        self.assertFalse(self.standalone.journal.exists())
        self.assertTrue(touch_rollback.target(self.standalone).is_dir())

    def test_recovery_status_refuses_damaged_journal_and_bundle_drift(self):
        self.build()
        self.cli("install", "--standalone", "--apply")
        self.cli("checkpoint", "--standalone", "--apply")
        self.standalone.journal.write_text("bad json")
        result = json.loads(self.cli("recovery-status", "--standalone").stdout)
        self.assertEqual(result["journal"], "invalid")
        self.assertEqual(result["next"], "inspect")
        self.cli("rollback", "--standalone", code=1)
        self.assertEqual(self.standalone.journal.read_text(), "bad json")
        self.standalone.journal.unlink()
        binary = self.standalone.bundle / "companion-shell/bin/marshmallow-daemon"
        binary.write_text("personal change")
        result = json.loads(self.cli("recovery-status", "--standalone").stdout)
        self.assertEqual(result["installation"], "invalid")
        self.cli("rollback", "--standalone", code=1)
        self.assertEqual(binary.read_text(), "personal change")

    def test_recovery_hint_selects_independent_receipt(self):
        self.assertIn("--standalone", session.recovery_hint(self.standalone))
        self.assertNotIn("--standalone", session.recovery_hint(self.plasma))
        self.assertIn("--standalone", str(session.damaged_journal(self.standalone)))
        self.assertNotIn("--standalone", str(session.damaged_journal(self.plasma)))


if __name__ == "__main__":
    unittest.main()
