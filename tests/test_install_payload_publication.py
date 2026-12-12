# SPDX-License-Identifier: MIT
"""Installation success and ownership receipts track the actual staged inode."""
import importlib.util
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

MODULE = Path(__file__).resolve().parents[1] / 'companion-shell/standalone/install_compositor.py'
spec = importlib.util.spec_from_file_location('install_compositor', MODULE)
ic = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ic)


class InstallPayloadPublicationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.prefix = self.root / 'prefix'
        self.bin = self.prefix / 'bin'
        self.share = self.prefix / 'share' / ic.SHARE_NAME
        self.manifest = self.share / ic.MANIFEST_NAME
        self.comp = self.bin / 'marshmallow-compositor'
        self.daemon = self.bin / 'marshmallow-daemon'
        self.payloads = {self.bin / name: (name.encode(), 0o755) for name in (
            'marshmallow-compositor', 'marshmallow-daemon', 'marshmallow-session', 'marshmallow-msg')}
        self.payloads.update({self.share / name: (name.encode(), 0o644)
                              for name in (ic.DESKTOP_NAME, ic.PORTALS_NAME)})

    def install(self):
        ic.install_files(self.prefix, self.payloads)

    def test_stage_replaced_during_sync_is_preserved_and_not_published(self):
        sync = os.fsync
        displaced = self.root / 'original-stage'
        foreign = []

        def swap(fd):
            sync(fd)
            if not foreign and stat.S_ISREG(os.fstat(fd).st_mode):
                stage = next(self.bin.glob('.marshmallow-compositor.*'))
                stage.rename(displaced)
                stage.write_bytes(b'foreign')
                foreign.append(stage)

        with patch.object(ic.os, 'fsync', side_effect=swap):
            with self.assertRaises((OSError, ValueError)):
                self.install()
        self.assertEqual(len(foreign), 1)
        self.assertEqual(foreign[0].read_bytes(), b'foreign')
        self.assertEqual(displaced.read_bytes(), self.payloads[self.comp][0])
        self.assertFalse(self.comp.exists())
        self.assertFalse(self.manifest.exists())

    def test_stage_bytes_modified_during_sync_rejected_before_journal(self):
        sync = os.fsync
        changed = []

        def edit(fd):
            sync(fd)
            if not changed and stat.S_ISREG(os.fstat(fd).st_mode):
                os.pwrite(fd, b'X', 0)
                changed.append(True)

        with patch.object(ic.os, 'fsync', side_effect=edit):
            with self.assertRaises((OSError, ValueError)):
                self.install()
        self.assertEqual(changed, [True])
        self.assertFalse(self.comp.exists())
        self.assertFalse(self.manifest.exists())
        self.assertEqual(list(self.bin.iterdir()), [])

    def test_stage_replaced_during_journal_sync_preserves_foreign_file(self):
        sync = os.fsync
        displaced = self.root / 'original-stage'
        foreign = []

        def swap(fd):
            sync(fd)
            if not foreign and self.manifest.exists() and stat.S_ISDIR(os.fstat(fd).st_mode):
                stage = next(self.bin.glob('.marshmallow-compositor.*'))
                stage.rename(displaced)
                stage.write_bytes(b'foreign')
                foreign.append(stage)

        with patch.object(ic.os, 'fsync', side_effect=swap):
            with self.assertRaises((OSError, ValueError)):
                self.install()
        self.assertEqual(len(foreign), 1)
        self.assertEqual(foreign[0].read_bytes(), b'foreign')
        self.assertEqual(displaced.read_bytes(), self.payloads[self.comp][0])
        self.assertFalse(self.comp.exists())
        self.assertTrue(self.manifest.is_file())
        # Recovery can retry absent installed names; the unrelated file stays.
        self.install()
        self.assertEqual(self.comp.read_bytes(), self.payloads[self.comp][0])
        self.assertEqual(foreign[0].read_bytes(), b'foreign')

    def test_earlier_published_file_replaced_during_later_sync_is_not_success(self):
        sync = os.fsync
        displaced = self.root / 'original-binary'
        replaced = []

        def swap(fd):
            sync(fd)
            if not replaced and self.daemon.exists() and stat.S_ISDIR(os.fstat(fd).st_mode):
                self.comp.rename(displaced)
                self.comp.write_bytes(b'foreign')
                replaced.append(True)

        with patch.object(ic.os, 'fsync', side_effect=swap):
            with self.assertRaises((OSError, ValueError)):
                self.install()
        self.assertEqual(replaced, [True])
        self.assertEqual(self.comp.read_bytes(), b'foreign')
        self.assertEqual(displaced.read_bytes(), self.payloads[self.comp][0])
        self.assertTrue(self.manifest.exists())

    def test_link_time_extra_alias_is_rejected_without_deleting_published_data(self):
        link = os.link
        alias = self.root / 'alias'

        def extra(source, target, **kwargs):
            link(source, target, **kwargs)
            if Path(target).name == self.comp.name:
                link(self.comp, alias)

        with patch.object(ic.os, 'link', side_effect=extra):
            with self.assertRaises((OSError, ValueError)):
                self.install()
        self.assertTrue(os.path.samefile(self.comp, alias))
        self.assertEqual(alias.read_bytes(), self.payloads[self.comp][0])
        self.assertTrue(self.manifest.is_file())

    def test_normal_install_upgrade_and_journal_recovery(self):
        before = len(os.listdir('/proc/self/fd'))
        self.install()
        self.payloads[self.comp] = (b'new compositor', 0o755)
        self.payloads[self.daemon] = (b'new daemon', 0o755)
        replace = os.replace

        def fail(source, target, **kwargs):
            if Path(target).name == self.daemon.name:
                raise PermissionError('fixture')
            replace(source, target, **kwargs)

        with patch.object(ic.os, 'replace', side_effect=fail):
            with self.assertRaises(PermissionError):
                self.install()
        self.install()
        self.install()
        manifest = json.loads(self.manifest.read_bytes())
        for path, (data, mode) in self.payloads.items():
            self.assertEqual(path.read_bytes(), data)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), mode)
            self.assertEqual(path.stat().st_nlink, 1)
            self.assertEqual(len(manifest['ownership'][str(path.relative_to(self.prefix))]), 1)
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)
        self.assertFalse(list(self.bin.glob('.*')))
        self.assertFalse(list(self.share.glob('.*')))


if __name__ == '__main__':
    unittest.main()
