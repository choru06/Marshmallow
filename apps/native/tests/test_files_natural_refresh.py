"""Natural ordering and refresh cache lifetime on real project files."""
import gzip
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.native.files import filter_rows, scan_directory
from apps.native.files_open import validate_open
from apps.native.files_preview import read_preview
from apps.native.files_tabs import BrowserTabs
from test_files_blend_preview import fixture


class NaturalRefreshTests(unittest.TestCase):
    def test_numbered_assets_in_all_orders_and_search(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('take10', 'take2'):
                (root / name).mkdir()
            names = ['Cafe\u0301_작업1_take2.blend', 'Café_작업01_take2.blend',
                     'Café_작업1_take10.blend', 'Café_작업2_take1.blend',
                     'Café_작업10_take1.blend']
            # Equal timestamps and byte sizes force natural name tie-breaks.
            data = gzip.compress(fixture(), mtime=0)
            for name in reversed(names):
                path = root / name
                path.write_bytes(data)
                os.utime(path, ns=(1000000000, 1000000000))
            (root / '.Café_작업3.blend').write_bytes(data)
            (root / 'link2.blend').symlink_to(root / names[0])
            tab = BrowserTabs().active
            tab.commit(scan_directory(tmp), 'open')
            for order in ('name', 'size', 'modified'):
                tab.query = 'CAFÉ_작업'
                self.assertEqual([r['name'] for r in tab.visible_rows(order)], names)
                tab.query = ''
                self.assertEqual([r['name'] for r in tab.visible_rows(order)[:2]], ['take2', 'take10'])
            tab.query = 'CAFÉ_작업'
            tab.hidden = True
            self.assertEqual(len(tab.visible_rows('name')), 6)

    def test_identical_view_refresh_keeps_cache_but_replaces_file_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / 'shot2.blend'
            data = gzip.compress(fixture(), mtime=0)
            path.write_bytes(data)
            tabs = BrowserTabs()
            tab = tabs.active
            before = scan_directory(tmp)
            tab.commit(before, 'open')
            tab.query = 'shot'
            tab.visible_rows('size')
            tab.visible_rows('modified')
            self.assertTrue(tabs.new())
            other = tabs.active
            old_identity = before['identities'][str(path)]
            replacement = root / 'replacement.blend'
            replacement.write_bytes(data)
            os.utime(replacement, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns))
            replacement.replace(path)
            after = scan_directory(tmp)
            self.assertEqual(before['rows'], after['rows'])
            self.assertNotEqual(old_identity, after['identities'][str(path)])
            tab.commit(after, 'refresh')
            self.assertIs(tab.snapshot['rows'], before['rows'])
            self.assertIs(tab.snapshot['identities'], after['identities'])
            self.assertIs(tab.snapshot['mutationIdentities'], after['mutationIdentities'])
            self.assertIs(other.snapshot, before)
            with patch('apps.native.files_tabs.filter_rows', wraps=filter_rows) as filtered, \
                    patch('apps.native.files_tabs.index_names', side_effect=AssertionError('reindexed')):
                for order in ('size', 'modified'):
                    self.assertEqual(tab.visible_rows(order)[0]['path'], str(path))
                self.assertTrue(all(call.args[3] == 'name' for call in filtered.call_args_list))
            for operation in (validate_open, read_preview):
                with self.assertRaises(ValueError):
                    operation(str(path), old_identity)
            fresh = tab.snapshot['identities'][str(path)]
            self.assertEqual(validate_open(str(path), fresh), str(path))
            self.assertEqual(read_preview(str(path), fresh)['blendCompression'], 'gzip')
            self.assertEqual(tab.back, [])

    def test_changed_rows_refresh_rebuilds_both_caches(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = root / 'render10.txt'
            old.write_text('a')
            tab = BrowserTabs().active
            tab.commit(scan_directory(tmp), 'open')
            tab.query = 'render'
            tab.visible_rows('size')
            tab.visible_rows('modified')
            (root / 'render2.txt').write_text('longer')
            old.unlink()
            after = scan_directory(tmp)
            tab.commit(after, 'refresh')
            self.assertIs(tab.snapshot['rows'], after['rows'])
            for order in ('name', 'size', 'modified'):
                self.assertEqual([r['name'] for r in tab.visible_rows(order)], ['render2.txt'])
            tab.query = 'render10'
            self.assertEqual(tab.visible_rows('size'), [])
