import errno
import fcntl
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import quote

from apps.native.files_mutations import directory_identity, entry_identity
from apps.native.files_standard_trash import StandardTrashStore, rename_noreplace
from apps.native.files_trash import TrashStore


class StandardTrashTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home"
        self.home.mkdir()
        self.data_home = self.home / "data"
        self.folder = self.home / "assets"
        self.folder.mkdir()
        self.source = self.folder / "  한글 #%.txt "
        self.source.write_bytes(b"source bytes")
        self.source.chmod(0o640)
        self.store = StandardTrashStore(home=self.home, data_home=self.data_home)
        self.root = self.data_home / "Trash"

    def put(self):
        return self.store.put(str(self.source), entry_identity(self.source.stat()),
                              directory_identity(self.folder.stat()))

    def row(self):
        rows, skipped = self.store.list()
        self.assertEqual(skipped, 0)
        self.assertEqual(len(rows), 1)
        return rows[0]

    def test_standard_record_roundtrip_and_exact_name(self):
        before = self.source.stat()
        self.assertEqual(self.put(), "moved")
        self.assertFalse(self.source.exists())
        row = self.row()
        self.assertEqual(row["backend"], "standard")
        self.assertEqual(row["path"], str(self.source))
        self.assertEqual(row["name"], self.source.name)
        self.assertEqual(row["size"], before.st_size)
        info = self.root / "info" / (row["id"] + ".trashinfo")
        lines = info.read_text().splitlines()
        self.assertEqual(lines[0], "[Trash Info]")
        self.assertEqual(lines[1], "Path=" + quote(str(self.source), safe="/"))
        self.assertRegex(lines[2], r"^DeletionDate=\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$")
        self.assertEqual(info.stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.root / "files" / row["id"]).stat().st_ino, before.st_ino)
        self.store = StandardTrashStore(home=self.home, data_home=self.data_home)
        self.assertEqual(self.store.restore(row), "restored")
        self.assertEqual(entry_identity(self.source.stat())[:-1], entry_identity(before)[:-1])
        self.assertEqual(self.source.read_bytes(), b"source bytes")
        self.assertEqual(self.store.list(), ([], 0))

    def test_default_xdg_resolution_and_missing_root_does_not_create(self):
        with patch.dict(os.environ, {"XDG_DATA_HOME": str(self.data_home)}):
            self.assertEqual(StandardTrashStore(home=self.home).list(), ([], 0))
            self.assertFalse(self.data_home.exists())
        with patch.dict(os.environ, {"XDG_DATA_HOME": "relative"}):
            standard = StandardTrashStore(home=self.home)
            self.assertEqual(standard.path, self.home / ".local/share/Trash")
            self.assertEqual(standard.list(), ([], 0))
            self.assertFalse((self.home / ".local").exists())

    def test_private_and_foreign_records_survive_standard_cycle(self):
        private = TrashStore(self.data_home / "marshmallow/files-trash")
        other = self.folder / "private.txt"
        other.write_text("private")
        private.put(str(other), entry_identity(other.stat()), directory_identity(self.folder.stat()))
        private_rows = private.list()

        info = self.root / "info"
        files = self.root / "files"
        info.mkdir(parents=True, mode=0o700)
        self.root.chmod(0o700)
        files.mkdir(mode=0o700)
        foreign_info = info / "desktop.txt.trashinfo"
        foreign_data = files / "desktop.txt"
        foreign_info.write_bytes(b"[Trash Info]\nPath=/elsewhere\nDeletionDate=2026-01-01T00:00:00\n")
        foreign_data.write_bytes(b"desktop payload")
        foreign_before = (entry_identity(foreign_info.stat()), entry_identity(foreign_data.stat()))

        self.assertEqual(self.store.list(), ([], 0))
        self.assertEqual(self.put(), "moved")
        row = self.row()
        with self.assertRaises(ValueError):
            self.store.restore(private_rows[0][0])
        with self.assertRaises(ValueError):
            private.restore(row)
        self.assertEqual(self.store.restore(row), "restored")
        self.assertEqual(private.list(), private_rows)
        self.assertEqual((entry_identity(foreign_info.stat()), entry_identity(foreign_data.stat())), foreign_before)
        self.assertEqual(foreign_data.read_bytes(), b"desktop payload")
        self.assertEqual(private.restore(private_rows[0][0]), "restored")
        self.assertEqual(other.read_text(), "private")

    def test_reservation_skips_existing_info_and_existing_orphan_file(self):
        info = self.root / "info"
        files = self.root / "files"
        info.mkdir(parents=True, mode=0o700)
        self.root.chmod(0o700)
        files.mkdir(mode=0o700)
        claimed = info / ("mallow-" + "a" * 32 + ".trashinfo")
        orphan = files / ("mallow-" + "b" * 32)
        claimed.write_bytes(b"reserved")
        orphan.write_bytes(b"orphan")
        ids = [SimpleNamespace(hex=value * 32) for value in "abc"]
        with patch("apps.native.files_standard_trash.uuid.uuid4", side_effect=ids):
            self.assertEqual(self.put(), "moved")
        self.assertEqual(claimed.read_bytes(), b"reserved")
        self.assertEqual(orphan.read_bytes(), b"orphan")
        self.assertFalse((info / (orphan.name + ".trashinfo")).exists())
        rows, skipped = self.store.list()
        self.assertEqual(skipped, 1)
        self.assertEqual(rows[0]["id"], "mallow-" + "c" * 32)

    def test_restore_collisions_and_replaced_parent_keep_recovery(self):
        self.assertEqual(self.put(), "moved")
        row = self.row()
        self.source.write_bytes(b"existing")
        with self.assertRaises(FileExistsError):
            self.store.restore(row)
        self.assertEqual(self.source.read_bytes(), b"existing")
        self.source.unlink()
        self.source.symlink_to(self.home / "missing")
        with self.assertRaises(FileExistsError):
            self.store.restore(row)
        self.assertTrue(self.source.is_symlink())
        self.source.unlink()
        self.folder.rename(self.home / "old-assets")
        self.folder.mkdir()
        with self.assertRaises(ValueError):
            self.store.restore(row)
        self.assertEqual(self.row(), row)
        self.assertEqual((self.root / "files" / row["id"]).read_bytes(), b"source bytes")

    def test_changed_metadata_and_replaced_payload_cannot_restore(self):
        self.assertEqual(self.put(), "moved")
        old = self.row()
        info = self.root / "info" / (old["id"] + ".trashinfo")
        replacement = info.with_name("replacement")
        replacement.write_bytes(info.read_bytes())
        replacement.chmod(0o600)
        replacement.replace(info)
        with self.assertRaises(ValueError):
            self.store.restore(old)
        current = self.row()
        payload = self.root / "files" / old["id"]
        payload.rename(payload.with_name("held"))
        payload.write_bytes(b"source bytes")
        with self.assertRaises(ValueError):
            self.store.restore(current)
        self.assertEqual(self.store.list(), ([], 1))
        self.assertFalse(self.source.exists())
        self.assertEqual(payload.read_bytes(), b"source bytes")

    def test_rejects_paths_and_links_outside_supported_scope(self):
        outside = self.home.parent / "outside.txt"
        outside.write_bytes(b"outside")
        self.assertEqual(self.store.source_path(str(self.source)), self.source)
        with self.assertRaises(ValueError):
            self.store.source_path(str(outside))
        with self.assertRaises(ValueError):
            self.store.put(str(outside), entry_identity(outside.stat()), directory_identity(outside.parent.stat()))
        with self.assertRaises(ValueError):
            StandardTrashStore(home=self.home, data_home=self.home.parent / "external")
        alias = self.folder / "hardlink"
        os.link(self.source, alias)
        with self.assertRaises(ValueError):
            self.put()
        alias.unlink()
        self.source.unlink()
        self.source.symlink_to(outside)
        with self.assertRaises(ValueError):
            self.store.put(str(self.source), entry_identity(self.source.lstat()),
                           directory_identity(self.folder.stat()))
        self.assertFalse(self.root.exists())
        self.assertEqual(outside.read_bytes(), b"outside")

    def test_rejects_symlink_storage_without_touching_target(self):
        actual = self.home / "actual"
        actual.mkdir()
        self.data_home.mkdir()
        self.root.symlink_to(actual, target_is_directory=True)
        with self.assertRaises(OSError):
            self.put()
        self.assertEqual(list(actual.iterdir()), [])
        self.assertEqual(self.source.read_bytes(), b"source bytes")

    def test_fsync_and_rename_failures_distinguish_commit(self):
        with patch("apps.native.files_standard_trash.os.fsync", side_effect=OSError("sync")):
            with self.assertRaises(OSError):
                self.put()
        with patch("apps.native.files_standard_trash.rename_noreplace",
                   side_effect=OSError(errno.EXDEV, "cross-device")):
            with self.assertRaises(OSError) as failed:
                self.put()
        self.assertEqual(failed.exception.errno, errno.EXDEV)
        self.assertEqual(self.source.read_bytes(), b"source bytes")
        self.assertEqual(self.store.list(), ([], 0))
        with patch("apps.native.files_standard_trash.sync_all", return_value=False):
            self.assertEqual(self.put(), "moved-unsynced")
            row = self.row()
            self.assertEqual(self.store.restore(row), "restored-unsynced")
        self.assertEqual(self.source.read_bytes(), b"source bytes")
        self.assertTrue((self.root / "info" / (row["id"] + ".trashinfo")).is_file())
        self.assertEqual(self.store.list(), ([], 1))

    def test_restore_detects_destination_move_after_publication(self):
        self.assertEqual(self.put(), "moved")
        row = self.row()
        detached = self.home / "detached"

        def race(*args):
            rename_noreplace(*args)
            self.folder.rename(detached)
            self.folder.mkdir()

        with patch("apps.native.files_standard_trash.rename_noreplace", side_effect=race):
            self.assertEqual(self.store.restore(row), "restored-unconfirmed")
        self.assertFalse(self.source.exists())
        self.assertEqual((detached / self.source.name).read_bytes(), b"source bytes")
        self.assertTrue((self.root / "info" / (row["id"] + ".trashinfo")).exists())

    def test_bounded_scan_and_owned_record_capacity(self):
        self.put()
        self.source.write_bytes(b"second")
        with patch("apps.native.files_standard_trash.MAX_ITEMS", 1):
            with self.assertRaises(ValueError):
                self.put()
        (self.root / "info" / "another.trashinfo").touch()
        with patch("apps.native.files_standard_trash.MAX_SCAN", 1):
            with self.assertRaises(ValueError):
                self.store.list()
            with self.assertRaises(ValueError):
                self.put()
        self.assertEqual(self.source.read_bytes(), b"second")

    def test_separate_process_lock_is_nonblocking(self):
        self.put()
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        script = """
import sys
from apps.native.files_standard_trash import StandardTrashStore

try:
    StandardTrashStore(home=sys.argv[1], data_home=sys.argv[2]).list()
except BlockingIOError:
    sys.exit(0)
sys.exit(3)
"""
        subprocess.run([sys.executable, "-B", "-c", script, str(self.home), str(self.data_home)],
                       check=True, timeout=4)
        fcntl.flock(fd, fcntl.LOCK_UN)
        self.assertEqual(self.store.restore(self.row()), "restored")

    def test_child_interruption_after_rename_leaves_recoverable_standard_record(self):
        script = """
import os
import sys
from pathlib import Path
from unittest.mock import patch
from apps.native.files_mutations import directory_identity, entry_identity
from apps.native.files_standard_trash import StandardTrashStore, rename_noreplace

source = Path(sys.argv[3])
def interrupted(*args):
    rename_noreplace(*args)
    os._exit(19)

with patch('apps.native.files_standard_trash.rename_noreplace', side_effect=interrupted):
    StandardTrashStore(home=sys.argv[1], data_home=sys.argv[2]).put(
        str(source), entry_identity(source.stat()), directory_identity(source.parent.stat()))
"""
        interrupted = subprocess.run(
            [sys.executable, "-B", "-c", script, str(self.home), str(self.data_home), str(self.source)],
            check=False, timeout=4)
        self.assertEqual(interrupted.returncode, 19)
        self.assertFalse(self.source.exists())
        self.assertEqual(self.store.restore(self.row()), "restored")
        self.assertEqual(self.source.read_bytes(), b"source bytes")
