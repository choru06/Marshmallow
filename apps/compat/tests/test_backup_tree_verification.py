# SPDX-License-Identifier: MIT
"""Backup source revalidation must not retain a second tree."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.compat import backup


class TreeVerificationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / 'drive_c').mkdir()
        (self.root / 'drive_c/empty').mkdir()
        (self.root / 'drive_c/app.exe').write_bytes(b'program')
        (self.root / 'system.reg').write_bytes(b'system')
        (self.root / 'user.reg').write_bytes(b'user')
        (self.root / 'link').symlink_to('drive_c')
        self.fd = os.open(self.root, backup.DIR)
        self.addCleanup(os.close, self.fd)

    def test_recheck_retains_no_duplicate_records_or_identities(self):
        records, identities, total = backup.scan_tree(self.fd)
        self.assertEqual(len(records), 6)
        original = dict(identities)
        self.assertEqual(backup.scan_tree(self.fd, expected=identities), ([], {}, total))
        self.assertEqual(identities, original)
        # Copy mode cannot use verification-only output.
        with self.assertRaises(ValueError):
            backup.scan_tree(self.fd, self.fd, expected=identities)

    def test_changed_removed_added_and_missing_expected_entries_fail(self):
        _, identities, _ = backup.scan_tree(self.fd)
        for key in ((), ('drive_c', 'app.exe'), ('drive_c', 'empty')):
            incomplete = dict(identities)
            del incomplete[key]
            with self.subTest(key=key), self.assertRaises(backup.CompatError):
                backup.scan_tree(self.fd, expected=incomplete)
        with self.assertRaises(backup.CompatError):
            backup.scan_tree(self.fd, expected={**identities, ('absent',): identities[()]})
        def change_same_size_file():
            path = self.root / 'drive_c/app.exe'
            original = path.stat()
            path.write_bytes(b'changed')
            # Make the timestamp change observable even on coarse filesystems.
            os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns + 1_000_000_000))

        for mutate in (change_same_size_file,
                       lambda: (self.root / 'user.reg').unlink(),
                       lambda: (self.root / 'new').touch()):
            _, current, _ = backup.scan_tree(self.fd)
            mutate()
            with self.assertRaises(backup.CompatError):
                backup.scan_tree(self.fd, expected=current)

    def test_existing_walk_limits_and_link_validation_still_apply(self):
        _, identities, _ = backup.scan_tree(self.fd)
        with patch.object(backup, 'MAX_ENTRIES', 2), self.assertRaises(backup.CompatError):
            backup.scan_tree(self.fd, expected=identities)
        with patch.object(backup, 'MAX_TOTAL', 1), self.assertRaises(backup.CompatError):
            backup.scan_tree(self.fd, expected=identities)
        with patch.object(backup, 'link_target', wraps=backup.link_target) as checked:
            backup.scan_tree(self.fd, expected=identities)
        checked.assert_called_once_with('drive_c')
