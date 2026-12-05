"""Security and failure-path regressions without a running desktop session."""
from datetime import datetime
import hashlib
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


class DesktopShortcutTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.desktop = self.home / "Desktop"
        self.desktop.mkdir()
        self.applications = self.home / "data" / "applications"
        self.applications.mkdir(parents=True)
        self.source = self.applications / "org.example.App.desktop"
        self.source.write_text("[Desktop Entry]\nType=Application\nExec=example\nName=Example\n", encoding="utf-8")
        self.addCleanup(patch.stopall)
        patch.object(bridge.Path, "home", return_value=self.home).start()
        patch.dict(os.environ, {"XDG_DATA_HOME": str(self.home / "data"), "XDG_DATA_DIRS": str(self.home / "system")}).start()
        self.read = patch.object(bridge, "output", return_value=str(self.desktop) + "\n").start()

    def test_links_without_overwriting_existing_item(self):
        self.assertEqual(bridge.desktop_shortcut("org.example.App"), {"created": True})
        link = self.desktop / "Marshmallow-org.example.App.desktop"
        self.assertTrue(link.is_symlink())
        self.assertEqual(link.resolve(), self.source)
        with self.assertRaises(bridge.BridgeError):
            bridge.desktop_shortcut("org.example.App.desktop")
        self.assertEqual(link.resolve(), self.source)

    def test_rejects_paths_and_disabled_desktop(self):
        for value in ("../bad", "/tmp/test", "--help", ""):
            with self.subTest(value=value), self.assertRaises(bridge.BridgeError):
                bridge.desktop_shortcut(value)
        self.read.return_value = str(self.home) + "\n"
        with self.assertRaises(bridge.BridgeError):
            bridge.desktop_shortcut("org.example.App")
        self.assertEqual(list(self.desktop.iterdir()), [])

    def test_hidden_entry_refused(self):
        self.source.write_text("[Desktop Entry]\nType=Application\nHidden=true\n", encoding="utf-8")
        with self.assertRaises(bridge.BridgeError):
            bridge.desktop_shortcut("org.example.App")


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
            with patch.object(bridge, "quiet", side_effect=["enabled:enabled\n", r"wifi:connected:작업실\:NAS\\공유" + "\n", "full\n"]):
                self.assertEqual(bridge.wifi(), {"enabled": True, "name": "작업실:NAS\\공유",
                                                 "state": "connected", "connectivity": "full"})

    def test_malformed_volume_does_not_break_other_status_fields(self):
        with patch.object(bridge.shutil, "which", return_value="wpctl"):
            for value in ("Volume: ...", "Volume: " + "9" * 400):
                with self.subTest(value=value[:30]), patch.object(bridge, "output", return_value=value):
                    self.assertIsNone(bridge.volume())

    def test_dnd_rejects_nonfinite_and_invalid_dates(self):
        with patch.object(bridge.shutil, "which", return_value="config-tool"):
            for value in ("inf,1,1,0,0,0", "NaN,1,1,0,0,0", "2026,13,1,0,0,0",
                          "9999.5,1,1,0,0,0", "9999,1,1",
                          "9999,1,1,0,0", "9999,1,1,0,0,0,123", "9999,1.5,1,0,0,0",
                          "9999,1,1,0,0,1e1", "9999,1,1,0,0,60.5", "9999,1,1,0,0,.5", "bad", ""):
                with self.subTest(value=value), patch.object(bridge, "output", return_value=value):
                    self.assertEqual(bridge.dnd(), {"enabled": False})

    def test_dnd_failed_read_is_unknown_not_off(self):
        with patch.object(bridge.shutil, "which", return_value="config-tool"):
            for error in (OSError("missing"), subprocess.TimeoutExpired("kreadconfig6", 4),
                          subprocess.CalledProcessError(1, "kreadconfig6")):
                with self.subTest(error=error), patch.object(bridge, "output", side_effect=error):
                    self.assertIsNone(bridge.dnd())

    def test_dnd_accepts_kconfig_and_iso_timestamps(self):
        with patch.object(bridge.shutil, "which", return_value="config-tool"):
            for value in ("9999,1,1,0,0,0", "9999,1,1,0,0,12.345", "9999-01-01T00:00:00", "9999-01-01T00:00:00+09:00"):
                with self.subTest(value=value), patch.object(bridge, "output", return_value=value):
                    self.assertEqual(bridge.dnd(), {"enabled": True})

    def test_capture_is_not_a_bridge_command(self):
        # capture.py is the only capture implementation; the bridge never runs Spectacle.
        with patch.object(bridge.subprocess, "run") as run:
            for args in (["capture"], ["capture", ""], ["capture", "unexpected"]):
                with self.subTest(args=args), self.assertRaises(ValueError):
                    bridge.main(args)
            run.assert_not_called()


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

    def test_missing_renameat2_fails_without_moving_or_overwriting_files(self):
        source = self.root / "source"
        target = self.root / "target"
        source.write_bytes(b"source")
        target.write_bytes(b"target")
        with patch.object(manage.ctypes, "CDLL", return_value=object()):
            with self.assertRaisesRegex(OSError, "renameat2"):
                manage.move_new(source, target)
        self.assertEqual(source.read_bytes(), b"source")
        self.assertEqual(target.read_bytes(), b"target")

    def test_fingerprint_streams_files_without_changing_receipt_hash(self):
        path = self.root / "large-file"
        contents = b"marshmallow" * 200000
        path.write_bytes(contents)
        with patch.object(Path, "read_bytes", side_effect=AssertionError("must stream file")):
            self.assertEqual(manage.fingerprint(path), hashlib.sha256(contents).hexdigest())

    def test_fingerprint_rejects_fifo_replacing_regular_file_before_open(self):
        path = self.root / "changed"
        path.write_bytes(b"original")
        original_open = os.open

        def replace_then_open(target, flags, *args, **kwargs):
            path.unlink()
            os.mkfifo(path)
            return original_open(target, flags, *args, **kwargs)

        with patch.object(manage.os, "open", side_effect=replace_then_open):
            with self.assertRaises(ValueError):
                manage.fingerprint(path)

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
