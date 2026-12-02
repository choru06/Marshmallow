"""Recovery-journal regression checks; no desktop session is modified."""
import copy
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "pairctl", ROOT / "companion-shell/pairing/backend/pairctl.py")
pairctl = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pairctl)


class PairingJournalTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="marshmallow-pairing-")
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.path = self.directory / "journal.json"
        self.ids = ["00000000-0000-0000-0000-000000000001",
                    "00000000-0000-0000-0000-000000000002"]
        frame = {"x": 10.5, "y": 40, "width": 300, "height": 200}
        scope = {"output": "Virtual-1", "desktop": "desktop-1", "activity": "",
                 "screen": {"x": 0, "y": 0, "width": 1200, "height": 800},
                 "area": {"x": 0, "y": 32, "width": 1200, "height": 768}}
        self.state = {"owner": ":1.42", "allowed": self.ids, "scope": scope,
                      "disabled": {}, "active": {
                          "ids": self.ids, "scope": scope, "before": [frame, frame],
                          "hints": [[100, 100, 10000, 10000, 0, 0]] * 2,
                          "ratio": "2:1", "swapped": False}}

    def raw(self, data):
        self.path.write_text(json.dumps(data), encoding="utf-8")
        self.path.chmod(0o600)

    def test_round_trip_private_atomic_record(self):
        pairctl.write_state(self.path, self.state)
        self.assertEqual(pairctl.read_state(self.path, ":1.42"), self.state)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(list(self.directory.glob(".pending-*")), [])

    def test_missing_journal_is_empty(self):
        self.assertEqual(pairctl.read_state(self.path, ":1.42"),
                         {"owner": ":1.42", "allowed": [], "active": None})

    def test_other_kwin_owner_cannot_restore_old_windows(self):
        self.raw(self.state)
        original = self.path.read_bytes()
        self.assertIsNone(pairctl.read_state(self.path, ":1.43")["active"])
        self.assertEqual(self.path.read_bytes(), original)

    def test_malformed_state_is_rejected_without_replacing_it(self):
        for data in ([], None, {}, {"owner": ":1.42", "allowed": "bad", "active": None}):
            with self.subTest(data=data):
                self.raw(data)
                original = self.path.read_bytes()
                with self.assertRaises(ValueError):
                    pairctl.read_state(self.path, ":1.42")
                self.assertEqual(self.path.read_bytes(), original)

    def test_deeply_nested_json_returns_a_storage_error_and_preserves_the_file(self):
        original = b"[" * 2000 + b"null" + b"]" * 2000
        self.path.write_bytes(original)
        self.path.chmod(0o600)
        with self.assertRaises(ValueError):
            pairctl.read_state(self.path, ":1.42")
        self.assertEqual(self.path.read_bytes(), original)

    def test_invalid_recovery_fields_are_rejected(self):
        variants = []
        for field, value in (("ids", [self.ids[0]] * 2), ("before", []),
                             ("hints", [[1, 2]] * 2), ("ratio", "3:1"),
                             ("swapped", "false"), ("scope", {})):
            data = copy.deepcopy(self.state)
            data["active"][field] = value
            variants.append(data)
        for number in (float("nan"), float("inf"), True, 10 ** 1000):
            data = copy.deepcopy(self.state)
            data["active"]["before"][0]["width"] = number
            variants.append(data)
        for data in variants:
            with self.subTest(active=data["active"]):
                self.raw(data)
                with self.assertRaises(ValueError):
                    pairctl.read_state(self.path, ":1.42")

    def test_invalid_list_scope_and_disabled_rows_are_rejected(self):
        for field, value in (("scope", {}), ("disabled", {self.ids[0]: []}),
                             ("allowed", [self.ids[0]] * 2)):
            data = copy.deepcopy(self.state)
            data[field] = value
            with self.subTest(field=field):
                self.raw(data)
                with self.assertRaises(ValueError):
                    pairctl.read_state(self.path, ":1.42")

    def test_symlink_is_not_followed(self):
        target = self.directory / "other.json"
        pairctl.write_state(target, self.state)
        original = target.read_bytes()
        self.path.symlink_to(target)
        with self.assertRaises(OSError):
            pairctl.read_state(self.path, ":1.42")
        self.assertEqual(target.read_bytes(), original)

    def test_fifo_is_rejected_without_waiting_for_a_writer(self):
        os.mkfifo(self.path, 0o600)
        with self.assertRaises(ValueError):
            pairctl.read_state(self.path, ":1.42")

    def test_public_and_oversized_files_are_rejected(self):
        self.raw(self.state)
        self.path.chmod(0o644)
        with self.assertRaises(ValueError):
            pairctl.read_state(self.path, ":1.42")
        self.path.chmod(0o600)
        self.path.write_bytes(b" " * (pairctl.STATE_LIMIT + 1))
        with self.assertRaises(ValueError):
            pairctl.read_state(self.path, ":1.42")

    def test_invalid_write_preserves_previous_recovery(self):
        pairctl.write_state(self.path, self.state)
        original = self.path.read_bytes()
        bad = copy.deepcopy(self.state)
        bad["active"]["ids"] = [self.ids[0]]
        with self.assertRaises(ValueError):
            pairctl.write_state(self.path, bad)
        self.assertEqual(self.path.read_bytes(), original)
        bad = copy.deepcopy(self.state)
        bad["unused"] = "x" * pairctl.STATE_LIMIT
        with self.assertRaises(ValueError):
            pairctl.write_state(self.path, bad)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.directory.glob(".pending-*")), [])


if __name__ == "__main__":
    unittest.main()
