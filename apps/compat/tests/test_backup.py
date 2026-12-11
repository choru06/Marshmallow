# SPDX-License-Identifier: MIT
import contextlib
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.compat import backup
from apps.compat.core import CompatError
from apps.compat.prefixes import PrefixManager


class BackupTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.manager = PrefixManager(self.base / "prefixes")
        self.store = backup.BackupManager(self.manager, self.base / "backups")
        mock = patch("apps.compat.backup.os.geteuid", return_value=1000)
        mock.start()
        self.addCleanup(mock.stop)
        self.manager.create("work")
        self.source = self.manager.root / "work"
        (self.source / "drive_c").mkdir()
        (self.source / "system.reg").write_bytes(b"system")
        (self.source / "user.reg").write_bytes(b"user")
        (self.source / "drive_c" / "app.exe").write_bytes(b"program")
        (self.source / "drive_c" / "app.exe").chmod(0o700)
        self.saved = self.store.backups.root / "saved"

    def create(self):
        return self.store.create("work", "saved", offline=True)

    def test_roundtrip_no_overwrite(self):
        result = self.create()
        self.assertFalse(result["atomic_source_snapshot"])
        self.assertEqual(self.store.verify("saved")["verification"], "manifest-and-content-hashes")
        self.store.restore("saved", "clone")
        clone = self.manager.root / "clone"
        self.assertEqual((clone / "drive_c" / "app.exe").read_bytes(), b"program")
        self.assertEqual((clone / "drive_c" / "app.exe").stat().st_mode & 0o777, 0o700)
        self.assertEqual((clone / "user.reg").read_bytes(), b"user")
        self.assertEqual((self.source / "user.reg").read_bytes(), b"user")
        with self.assertRaises(CompatError):
            self.store.restore("saved", "work")
        with self.assertRaises(CompatError):
            self.create()

    def test_sparse_backup_and_restore_preserve_hash_and_length(self):
        source = self.source / "drive_c" / "sparse.bin"
        size = backup.CHUNK * 4 + 17
        with source.open("wb") as stream:
            stream.seek(backup.CHUNK)
            stream.write(b"guest")
            stream.truncate(size)
        self.create()
        self.store.verify("saved")
        manifest = json.loads((self.saved / "manifest.json").read_text())
        index, record = next((i, item) for i, item in enumerate(manifest["entries"])
                             if item["path"] == ["drive_c", "sparse.bin"])
        raw = source.read_bytes()
        self.assertEqual(record["sha256"], hashlib.sha256(raw).hexdigest())
        obj = self.saved / "objects" / backup.object_name(index)
        self.assertEqual(obj.read_bytes(), raw)
        self.store.restore("saved", "clone")
        clone = self.manager.root / "clone" / "drive_c" / "sparse.bin"
        self.assertEqual(clone.read_bytes(), raw)

    def test_transfer_skips_zero_chunks_but_hashes_all_bytes(self):
        source = self.base / "source"
        dest = self.base / "dest"
        raw = bytes(backup.CHUNK) + b"x" * backup.CHUNK + bytes(17)
        source.write_bytes(raw)
        with source.open("rb") as src, dest.open("wb") as dst, patch(
                "apps.compat.backup.write_all", wraps=backup.write_all) as write:
            digest = backup.transfer(src.fileno(), len(raw), dst.fileno())
            write.assert_called_once_with(dst.fileno(), b"x" * backup.CHUNK)
        self.assertEqual(digest, hashlib.sha256(raw).hexdigest())
        self.assertEqual(dest.read_bytes(), raw)

    def test_confirmation_no_write(self):
        with self.assertRaises(CompatError):
            self.store.create("work", "saved")
        self.assertFalse(self.store.backups.root.exists())

    def test_links_stored_as_data_approval_required(self):
        (self.source / "dosdevices").mkdir()
        (self.source / "dosdevices" / "c:").symlink_to("../drive_c")
        (self.source / "dosdevices" / "z:").symlink_to("/")
        result = self.create()
        self.assertEqual(result["links"], 2)
        self.assertEqual(result["external_link_hints"], 1)
        self.assertFalse(any(p.is_symlink() for p in self.saved.rglob("*")))
        with self.assertRaises(CompatError):
            self.store.restore("saved", "clone")
        self.assertFalse((self.manager.root / "clone").exists())
        self.store.restore("saved", "clone", allow_links=True)
        self.assertEqual(os.readlink(self.manager.root / "clone" / "dosdevices" / "z:"), "/")

    def test_inspect_link_records_without_reading_blobs(self):
        (self.source / "host-link").symlink_to("/home")
        self.create()
        with patch("apps.compat.backup.transfer") as transfer:
            result = self.store.inspect("saved")
            transfer.assert_not_called()
        self.assertEqual(result["link_records"], [{"path": ["host-link"], "target": "/home", "external_hint": True}])
        self.assertFalse(result["content_hashes_verified"])

    def test_lock_busy(self):
        with self.manager.open_root() as root_fd, self.manager.open_prefix(root_fd, "work") as fd:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            with self.assertRaises(CompatError):
                self.create()

    def test_reject_bound_prefix(self):
        (self.source / ".mallow-engine-required").touch()
        with self.assertRaises(CompatError):
            self.create()
        (self.source / ".mallow-engine-required").unlink()
        (self.manager.root / ".engine-work.json").touch()
        with self.assertRaises(CompatError):
            self.create()

    def test_special_and_hardlink_refused(self):
        fifo = self.source / "fifo"
        os.mkfifo(fifo)
        with self.assertRaises(CompatError):
            self.create()
        fifo.unlink()
        os.link(self.source / "user.reg", self.source / "linked")
        with self.assertRaises(CompatError):
            self.create()
        self.assertFalse(self.saved.exists())
        self.assertEqual(list(self.store.backups.root.iterdir()), [])

    def test_bad_hash_never_publishes(self):
        self.create()
        obj = next((self.saved / "objects").iterdir())
        obj.write_bytes(b"x" * obj.stat().st_size)
        with self.assertRaises(CompatError):
            self.store.verify("saved")
        with self.assertRaises(CompatError):
            self.store.restore("saved", "clone")
        self.assertFalse((self.manager.root / "clone").exists())
        self.assertFalse(any(p.name.startswith(".backup-stage-") for p in self.manager.root.iterdir()))

    def test_manifest_traversal_and_duplicate(self):
        self.create()
        manifest = self.saved / "manifest.json"
        data = json.loads(manifest.read_text())
        data["entries"][0]["path"] = ["..", "escape"]
        manifest.write_text(json.dumps(data))
        with self.assertRaises(CompatError):
            self.store.restore("saved", "clone")
        manifest.write_text('{"version":1,"version":1,"entries":[],"total_bytes":0}')
        with self.assertRaises(CompatError):
            self.store.verify("saved")

    def test_blob_symlink_and_extra_rejected(self):
        self.create()
        objects = self.saved / "objects"
        first = next(objects.iterdir())
        raw = first.read_bytes()
        first.unlink()
        first.symlink_to(self.source / "user.reg")
        with self.assertRaises((CompatError, OSError)):
            self.store.verify("saved")
        first.unlink()
        first.write_bytes(raw)
        first.chmod(0o600)
        (objects / "extra").touch()
        with self.assertRaises(CompatError):
            self.store.verify("saved")

    def test_mutation_during_copy(self):
        original = backup.transfer
        def mutate(src, size, dst=None):
            result = original(src, size, dst)
            (self.source / "new").write_text("changed")
            return result
        with patch("apps.compat.backup.transfer", side_effect=mutate), self.assertRaises(CompatError):
            self.create()
        self.assertFalse(self.saved.exists())

    def test_manifest_mutation_before_publication(self):
        self.create()
        manifest = self.saved / "manifest.json"
        original = backup.check_objects
        def change(objects_fd, record, target_fd=None):
            original(objects_fd, record, target_fd)
            manifest.write_bytes(manifest.read_bytes() + b"\n")
        with patch("apps.compat.backup.check_objects", side_effect=change), self.assertRaises(CompatError):
            self.store.restore("saved", "clone")
        self.assertFalse((self.manager.root / "clone").exists())
        self.assertFalse(any(p.name.startswith(".backup-stage-") for p in self.manager.root.iterdir()))

    def test_link_parent_and_duplicate_path_rejected(self):
        self.create()
        manifest = self.saved / "manifest.json"
        data = json.loads(manifest.read_text())
        data["entries"].append({"path": ["drive_c", "app.exe", "escape"], "type": "directory"})
        manifest.write_text(json.dumps(data))
        with self.assertRaises(CompatError):
            self.store.verify("saved")
        data["entries"].pop()
        data["entries"].append(data["entries"][0])
        manifest.write_text(json.dumps(data))
        with self.assertRaises(CompatError):
            self.store.verify("saved")

    def test_limits_and_unsafe_names(self):
        with patch("apps.compat.backup.MAX_FILE", 2), self.assertRaises(CompatError):
            self.create()
        with patch("apps.compat.backup.MAX_ENTRIES", 2), self.assertRaises(CompatError):
            self.create()
        with self.assertRaises(CompatError):
            self.store.create("work", "../escape", offline=True)
        self.assertFalse(self.saved.exists())

    def test_atomic_publish_failure_preserves_existing(self):
        original = backup.publish
        def collision(root_fd, temporary, final, fd):
            os.mkdir(final, mode=0o700, dir_fd=root_fd)
            original(root_fd, temporary, final, fd)
        with patch("apps.compat.backup.publish", side_effect=collision), self.assertRaises(CompatError):
            self.create()
        self.assertEqual(list(self.saved.iterdir()), [])
        self.assertFalse(any(p.name.startswith(".backup-stage-") for p in self.store.backups.root.iterdir()))

    def test_root_and_overlapping_roots(self):
        with patch("apps.compat.backup.os.geteuid", return_value=0), self.assertRaises(CompatError):
            self.create()
        with self.assertRaises(CompatError):
            backup.BackupManager(self.manager, self.manager.root / "nested")

    def test_cli(self):
        with patch("apps.compat.backup.BackupManager", return_value=self.store), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(backup.main(["create", "work", "saved", "--confirm-offline"]), 0)
            self.assertEqual(backup.main(["inspect", "saved"]), 0)
            self.assertEqual(backup.main(["verify", "saved"]), 0)
            self.assertEqual(backup.main(["restore", "saved", "clone"]), 0)


if __name__ == "__main__":
    unittest.main()
