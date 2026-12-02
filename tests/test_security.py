"""Security and failure-path regressions without a running desktop session."""
from datetime import datetime
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import manage
import touch_session as touch


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


bridge = module("marshmallow_bridge", "companion-shell/bridge.py")


class DeviceBridgeTests(unittest.TestCase):
    def test_status_commands_use_stable_labels_without_changing_parent_locale(self):
        with patch.dict(os.environ, {"LC_ALL": "ko_KR.UTF-8", "LANG": "ko_KR.UTF-8"}):
            with patch.object(bridge.subprocess, "run") as run:
                run.return_value.stdout = "enabled\n"
                self.assertEqual(bridge.output(["nmcli", "radio"]), "enabled\n")
            options = run.call_args.kwargs
            self.assertEqual(options["env"]["LC_ALL"], "C")
            self.assertEqual(options["encoding"], "utf-8")
            self.assertEqual(os.environ["LC_ALL"], "ko_KR.UTF-8")

    def test_machine_locale_keeps_korean_text(self):
        self.assertEqual(bridge.output([sys.executable, "-c", "print('한글 네트워크')"]).strip(),
                         "한글 네트워크")

    def test_wifi_unescapes_colons_and_backslashes(self):
        with patch.object(bridge.shutil, "which", return_value="nmcli"):
            with patch.object(bridge, "quiet", side_effect=["enabled\n", r"wifi:connected:작업실\:NAS\\공유" + "\n"]):
                self.assertEqual(bridge.wifi(), {"enabled": True, "name": "작업실:NAS\\공유"})

    def test_malformed_volume_does_not_break_other_status_fields(self):
        with patch.object(bridge.shutil, "which", return_value="wpctl"):
            for value in ("Volume: ...", "Volume: " + "9" * 400):
                with self.subTest(value=value[:30]), patch.object(bridge, "output", return_value=value):
                    self.assertIsNone(bridge.volume())

    def test_dnd_rejects_nonfinite_and_invalid_dates(self):
        with patch.object(bridge.shutil, "which", return_value="config-tool"):
            for value in ("inf,1,1,0,0,0", "NaN,1,1,0,0,0", "2026,13,1,0,0,0", "bad", ""):
                with self.subTest(value=value), patch.object(bridge, "quiet", return_value=value):
                    self.assertEqual(bridge.dnd(), {"enabled": False})

    def test_dnd_accepts_kconfig_and_iso_timestamps(self):
        with patch.object(bridge.shutil, "which", return_value="config-tool"):
            for value in ("9999,1,1,0,0,0", "9999-01-01T00:00:00", "9999-01-01T00:00:00+09:00"):
                with self.subTest(value=value), patch.object(bridge, "quiet", return_value=value):
                    self.assertEqual(bridge.dnd(), {"enabled": True})

    def test_invalid_capture_arguments_have_no_side_effect(self):
        with patch.object(bridge, "capture") as capture:
            with self.assertRaises(ValueError):
                bridge.main(["capture", "unexpected"])
            capture.assert_not_called()


class CaptureTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="marshmallow-capture-test-")
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name) / "Screenshots"
        self.folder.mkdir()
        self.clock = self.enterContext(patch.object(bridge, "datetime"))
        self.clock.now.return_value = datetime(2026, 12, 2, 12, 0, 0)
        self.enterContext(patch.object(bridge.shutil, "which", return_value="installed"))
        self.enterContext(patch.object(bridge, "quiet", return_value=str(self.folder.parent)))

    def write_capture(self, args, **kwargs):
        target = Path(args[-1])
        self.assertTrue(target.is_file())
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        target.write_bytes(b"capture")
        return subprocess.CompletedProcess(args, 0)

    def test_same_second_captures_are_unique_and_preserve_existing_files(self):
        old = self.folder / "marshmallow-20261202-120000.png"
        old.write_bytes(b"previous capture")
        with patch.object(bridge.subprocess, "run", side_effect=self.write_capture):
            first = bridge.main(["capture", ""])
            second = bridge.main(["capture", ""])
        self.assertNotEqual(first["file"], second["file"])
        self.assertEqual(old.read_bytes(), b"previous capture")
        self.assertEqual((self.folder / first["file"]).read_bytes(), b"capture")
        self.assertEqual((self.folder / second["file"]).read_bytes(), b"capture")

    def test_predictable_symlink_target_is_not_followed(self):
        victim = self.folder.parent / "keep.txt"
        victim.write_bytes(b"user document")
        (self.folder / "marshmallow-20261202-120000.png").symlink_to(victim)
        with patch.object(bridge.subprocess, "run", side_effect=self.write_capture):
            bridge.capture()
        self.assertEqual(victim.read_bytes(), b"user document")

    def test_failed_or_empty_captures_remove_reserved_files(self):
        def fail(args, **kwargs):
            Path(args[-1]).write_bytes(b"incomplete")
            raise subprocess.CalledProcessError(1, args)

        for response in (fail, lambda args, **kwargs: subprocess.CompletedProcess(args, 0)):
            with self.subTest(response=response), patch.object(bridge.subprocess, "run", side_effect=response):
                with self.assertRaises((ValueError, subprocess.CalledProcessError)):
                    bridge.capture()
            self.assertEqual(list(self.folder.iterdir()), [])


class RecoveryValidationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="marshmallow-recovery-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def journal(self):
        layout = touch.Layout(self.root / "data", self.root / "config")
        layout.base.mkdir(parents=True)
        token = "a" * 32
        steps, stores, saved_paths = [], {}, []
        for index, key in enumerate(("bundle", "desktop-font")):
            store = touch.store_for(layout, key, token)
            store.mkdir(parents=True, exist_ok=True)
            saved = store / str(index)
            saved.write_text("keep this staged content", encoding="utf-8")
            steps.append({"key": key, "direction": "remove", "item": touch.signature(saved)})
            stores[str(store)] = manage.identity(store)
            saved_paths.append(saved)
        record = {"format": "marshmallow-touch-transaction-1", "token": token,
                  "base": manage.identity(layout.base), "config": str(layout.config),
                  "steps": steps, "stores": stores, "committed": True}
        return layout, record, saved_paths

    def test_malformed_later_step_cannot_delete_earlier_staged_files(self):
        layout, record, saved = self.journal()
        record["steps"][1]["item"]["modes"] = []
        layout.journal.write_bytes(touch.json_bytes(record))
        before = layout.journal.read_bytes()
        with self.assertRaises(ValueError):
            touch.recover(layout)
        self.assertEqual(layout.journal.read_bytes(), before)
        self.assertTrue(all(path.read_text() == "keep this staged content" for path in saved))

    def test_malformed_token_or_target_is_rejected_before_recovery(self):
        layout, record, saved = self.journal()
        for key, value in (("token", int("1" * 32)), ("key", [])):
            bad = json.loads(json.dumps(record))
            if key == "token":
                bad[key] = value
            else:
                bad["steps"][0][key] = value
            layout.journal.write_bytes(touch.json_bytes(bad))
            with self.subTest(key=key), self.assertRaises(ValueError):
                touch.recover(layout)
            self.assertTrue(all(path.is_file() for path in saved))

    def test_duplicate_recovery_operations_are_rejected(self):
        layout, record, saved = self.journal()
        record["steps"].append(record["steps"][0])
        layout.journal.write_bytes(touch.json_bytes(record))
        with self.assertRaises(ValueError):
            touch.recover(layout)
        self.assertTrue(all(path.is_file() for path in saved))

    def test_valid_committed_cleanup_still_completes(self):
        layout, record, saved = self.journal()
        layout.journal.write_bytes(touch.json_bytes(record))
        touch.recover(layout)
        self.assertFalse(layout.journal.exists())
        self.assertFalse(any(path.exists() for path in saved))

    def test_directory_modes_must_cover_exact_fingerprint_paths(self):
        directory = self.root / "payload"
        (directory / "empty").mkdir(parents=True)
        (directory / "file").write_bytes(b"file")
        item = touch.signature(directory)
        self.assertTrue(touch.valid_item(item, transaction=True))
        self.assertTrue(touch.valid_item(touch.recorded(item)))
        del item["modes"]["empty"]
        self.assertFalse(touch.valid_item(item, transaction=True))

    def test_native_journal_validates_every_item(self):
        stage = self.root / "stage"
        stage.mkdir()
        items = {str(path): {"identity": [1, 2], "contents": "a" * 64}
                 for path in [*manage.UNITS, Path(manage.RECEIPT)]}
        journal = {"format": "marshmallow-transaction-1", "root": manage.identity(self.root),
                   "stage": manage.identity(stage), "action": "remove", "items": items}
        items[str(manage.UNITS[-1])]["contents"] = {"..": "a" * 64}
        (stage / manage.JOURNAL).write_text(json.dumps(journal), encoding="utf-8")
        with self.assertRaises(ValueError):
            manage.read_journal(self.root, stage, manage.JOURNAL)


if __name__ == "__main__":
    unittest.main()
