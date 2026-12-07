import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.native.files import scan_directory, filter_rows
from apps.native.files_mutations import rename_entry
from apps.native.files_operation_tabs import invalidate_operation_snapshots
from apps.native.files_tabs import BrowserTabs


class CacheIntegrationTests(unittest.TestCase):
    def test_replaced_rows_retire_both_caches_without_navigation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = root / 'Cafe\u0301.txt'
            original.write_text('old')
            tab = BrowserTabs().active
            tab.commit(scan_directory(tmp), 'open')
            tab.query = 'café'
            self.assertEqual(tab.visible_rows('size')[0]['path'], str(original))
            (root / 'new.txt').write_text('new')
            original.unlink()
            # A fresh immutable mapping can be installed without history changes.
            tab.snapshot = scan_directory(tmp)
            self.assertEqual(tab.visible_rows('size'), [])
            tab.query = 'new'
            self.assertEqual(tab.visible_rows('name')[0]['path'], str(root / 'new.txt'))
            self.assertEqual(tab.visible_rows('size'), filter_rows(tab.snapshot['rows'], 'new', False, 'size'))
            self.assertEqual(tab.back, [])

    def test_rename_invalidates_approval_preserves_read_cache_until_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = root / 'Cafe\u0301.txt'
            original.write_text('old')
            tabs = BrowserTabs()
            first = tabs.active
            snapshot = scan_directory(tmp)
            first.commit(snapshot, 'open')
            first.query = 'café'
            first.visible_rows('modified')
            self.assertTrue(tabs.new())
            second = tabs.active
            second.query = 'café'
            second.visible_rows('modified')
            rename_entry(tmp, snapshot['directoryIdentity'], original.name,
                         snapshot['mutationIdentities'][str(original)], 'renamed.txt')
            invalidate_operation_snapshots(tabs.tabs)
            for tab in tabs.tabs:
                self.assertIsNone(tab.snapshot['directoryIdentity'])
                self.assertEqual(tab.snapshot['mutationIdentities'], {})
                self.assertIs(tab.snapshot['rows'], snapshot['rows'])
            with patch('apps.native.files_tabs.filter_rows', wraps=filter_rows) as filtered:
                self.assertEqual(first.visible_rows('modified')[0]['path'], str(original))
                self.assertEqual(second.visible_rows('modified')[0]['path'], str(original))
                self.assertTrue(all(call.args[3] == 'name' for call in filtered.call_args_list))
            second.commit(scan_directory(tmp), 'refresh')
            self.assertEqual(second.visible_rows('modified'), [])
            second.query = 'renamed'
            self.assertEqual(second.visible_rows('modified')[0]['path'], str(root / 'renamed.txt'))
            self.assertIsNotNone(second.snapshot['directoryIdentity'])
            self.assertIsNone(first.snapshot['directoryIdentity'])
            self.assertEqual(first.visible_rows('modified')[0]['path'], str(original))
            self.assertFalse(original.exists())
            self.assertEqual((root / 'renamed.txt').read_text(), 'old')
