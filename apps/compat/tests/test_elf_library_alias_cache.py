"""Canonical alias reuse must preserve per-alias evidence and $ORIGIN."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.compat import elf_libraries as libs
from apps.compat.core import CompatError
from apps.compat.tests.test_elf_libraries import fixture


class AliasCacheTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / 'guest'
        (self.root / 'lib').mkdir(parents=True, mode=0o700)
        (self.root / 'usr/lib').mkdir(parents=True)
        self.target = self.base / 'app'
        self.target.write_bytes(fixture(['libA.so'], kind=2))
        self.lib = self.root / 'lib/libA.so'
        self.lib.write_bytes(fixture())
        self.alias = self.root / 'usr/lib/libA.so'
        self.alias.symlink_to('../../lib/libA.so')

    def report(self, **kwargs):
        return libs.library_report(str(self.target), sysroot=str(self.root), **kwargs)

    def test_same_canonical_file_parsed_once_but_all_probes_retained(self):
        with patch.object(libs, 'read_object', wraps=libs.read_object) as read:
            result = self.report()
        self.assertEqual([str(call.args[0]) for call in read.call_args_list],
                         [str(self.target), str(self.lib)])
        self.assertEqual(result['dependencies'][0]['candidates'], [str(self.lib)])
        self.assertEqual(result['probes'], 8)
        self.assertEqual(result['status'], 'observed')

    def test_changed_content_between_aliases_invalidates_report(self):
        original = libs.read_object
        calls = []
        def read(path):
            item = original(path)
            calls.append(Path(path))
            if Path(path) == self.lib and calls.count(self.lib) == 1:
                before = self.lib.stat()
                self.lib.write_bytes(fixture(['libDifferent.so']))
                # A same-size rewrite can share the original filesystem clock
                # tick. Establish the changed fingerprint this case exercises.
                os.utime(self.lib, ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000_000))
                self.assertNotEqual(self.lib.stat().st_mtime_ns, before.st_mtime_ns)
            return item
        with patch.object(libs, 'read_object', side_effect=read):
            with self.assertRaises(CompatError):
                self.report()
        self.assertGreaterEqual(calls.count(self.lib), 2)

    def test_alias_replaced_during_cache_hit_is_rejected(self):
        replacement = self.root / 'lib/other.so'
        replacement.write_bytes(fixture())
        original = libs.canonical_stamp
        changed = False
        def fingerprint(path):
            nonlocal changed
            result = original(path)
            if Path(path) == self.lib and not changed:
                changed = True
                self.alias.unlink()
                self.alias.symlink_to('../../lib/other.so')
            return result
        with patch.object(libs, 'canonical_stamp', side_effect=fingerprint):
            with self.assertRaises(CompatError):
                self.report()
        self.assertTrue(changed)

    def test_hardlink_names_do_not_share_origin_metadata(self):
        self.alias.unlink()
        os.link(self.lib, self.alias)
        self.lib.write_bytes(fixture(['libB.so'], runpath='$ORIGIN/private'))
        private = self.lib.parent / 'private'
        private.mkdir()
        (private / 'libB.so').write_bytes(fixture())
        with patch.object(libs, 'read_object', wraps=libs.read_object) as read:
            result = self.report()
        seen = [Path(call.args[0]) for call in read.call_args_list]
        self.assertIn(self.lib, seen)
        self.assertIn(self.alias, seen)
        self.assertEqual(result['dependencies'][1]['candidates'], [str(private / 'libB.so')])

    def test_no_cache_across_reports_and_wrong_abi_counts(self):
        self.lib.write_bytes(fixture(machine=183))
        result = self.report()
        self.assertEqual(result['dependencies'][0]['abi_mismatch_count'], 2)
        self.lib.write_bytes(fixture())
        self.assertEqual(self.report()['status'], 'observed')


if __name__ == '__main__':
    unittest.main()
