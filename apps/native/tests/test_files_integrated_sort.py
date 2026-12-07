"""Exercise sorting, cache lifetime and real filesystem mutations together."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.native.files import filter_rows, scan_directory
from apps.native.files_mutations import rename_entry
from apps.native.files_operation_tabs import invalidate_operation_snapshots
from apps.native.files_tabs import BrowserTabs


class IntegratedSortTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        for name in ('폴더10', '폴더2'):
            (self.path / name).mkdir()
        for name in ('shot1_take10.blend', 'shot01_take2.blend', 'shot1_take2.blend',
                     'shot2_take1.blend', '.shot3.blend', 'Cafe\u0301.txt'):
            file = self.path / name
            file.write_bytes(b'x')
            os.utime(file, (100, 100))
        (self.path / 'link').symlink_to(self.path / 'shot1_take2.blend')
        os.mkfifo(self.path / 'fifo')
        self.tabs = BrowserTabs()
        self.tabs.active.commit(scan_directory(str(self.path)), 'open')

    def names(self, order):
        return [row['name'] for row in self.tabs.active.visible_rows(order)]

    def test_natural_order_and_identity_preserved(self):
        expected = ['폴더2', '폴더10', 'Cafe\u0301.txt', 'shot1_take2.blend',
                    'shot01_take2.blend', 'shot1_take10.blend', 'shot2_take1.blend', 'fifo', 'link']
        for order in ('name', 'size', 'modified'):
            # Name sort does not move special items as a group, but in this
            # fixture their names are known; metadata sort moves them last.
            wanted = expected if order != 'name' else expected[:3] + ['fifo', 'link'] + expected[3:7]
            self.assertEqual(self.names(order), wanted)
        snapshot = self.tabs.active.snapshot
        self.assertIn(str(self.path / 'shot1_take2.blend'), snapshot['identities'])
        self.assertIn(str(self.path / 'shot1_take2.blend'), snapshot['mutationIdentities'])
        self.assertNotIn(str(self.path / 'link'), snapshot['mutationIdentities'])
        self.assertNotIn(str(self.path / 'fifo'), snapshot['identities'])

    def test_cache_filters_without_reordering_and_tabs_are_independent(self):
        first = self.tabs.active
        rows = first.snapshot['rows']
        with patch('apps.native.files_tabs.filter_rows', wraps=filter_rows) as calls:
            for order in ('size', 'modified', 'name', 'modified', 'size'):
                for query, hidden in (('', False), ('shot', True), ('CAFÉ', False), ('', True)):
                    first.query, first.hidden = query, hidden
                    self.assertEqual(first.visible_rows(order), filter_rows(rows, query, hidden, order))
            expensive = [call.args[3] for call in calls.call_args_list if call.args[3] != 'name']
            self.assertEqual(expensive, ['size', 'modified'])
        first.query = 'shot'
        self.assertTrue(self.tabs.new())
        second = self.tabs.active
        self.assertIs(first.snapshot, second.snapshot)
        self.assertNotEqual(first.visible_rows('size'), second.visible_rows('size'))
        self.assertEqual(second.query, '')

    def test_mutation_invalidates_cache_and_refresh_sees_new_path(self):
        first = self.tabs.active
        self.tabs.new()
        second = self.tabs.active
        for tab in (first, second):
            tab.visible_rows('size')
            tab.visible_rows('modified')
        original = first.snapshot
        source = str(self.path / 'shot1_take2.blend')
        rename_entry(str(self.path), original['directoryIdentity'], 'shot1_take2.blend',
                     original['mutationIdentities'][source], 'shot10_take2.blend')
        invalidate_operation_snapshots(self.tabs.tabs)
        for tab in (first, second):
            self.assertIsNone(tab.snapshot['directoryIdentity'])
            self.assertEqual(tab.snapshot['mutationIdentities'], {})
            self.assertEqual(tab._ordered_rows, {})
            self.assertIs(tab.snapshot['rows'], original['rows'])
        self.assertIsNotNone(original['directoryIdentity'])
        second.commit(scan_directory(str(self.path)), 'refresh')
        for order in ('name', 'size', 'modified'):
            self.assertNotIn('shot1_take2.blend', self.names(order))
            self.assertIn('shot10_take2.blend', self.names(order))
        self.assertIn(source, first.snapshot['identities'])
        self.assertNotIn(source, second.snapshot['identities'])

    def test_invalid_order_and_same_path_refresh(self):
        tab = self.tabs.active
        with self.assertRaises(ValueError):
            tab.visible_rows('invalid')
        self.assertEqual(tab._ordered_rows, {})
        tab.visible_rows('size')
        (self.path / 'new.txt').write_bytes(b'new')
        tab.commit(scan_directory(str(self.path)), 'refresh')
        self.assertEqual(tab._ordered_rows, {})
        self.assertEqual(self.names('size')[2], 'new.txt')
