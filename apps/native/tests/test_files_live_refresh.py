"""Refresh queue, selection and cache contracts without Qt."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.native.files import filter_rows, scan_directory
from apps.native.files_tabs import BrowserTabs, RefreshQueue, retains_selection


class LiveRefreshTests(unittest.TestCase):
    def test_events_during_scan_retire_result_and_coalesce(self):
        queue = RefreshQueue()
        queue.reset('/a', catch_up=True)
        token = queue.take()
        self.assertTrue(queue.current(token))
        self.assertFalse(queue.request('/other'))
        self.assertTrue(queue.current(token))
        for _ in range(100):
            self.assertTrue(queue.request('/a'))
        self.assertFalse(queue.current(token))
        self.assertEqual(queue.generation, token[0] + 1)
        latest = queue.take()
        self.assertTrue(queue.current(latest))
        self.assertIsNone(queue.take())
        queue.reset('/a', catch_up=True)
        self.assertFalse(queue.current(latest))
        self.assertTrue(queue.current(queue.take()))

    def test_modal_blocks_and_requeues_in_flight_refresh(self):
        queue = RefreshQueue()
        queue.reset('/a', catch_up=True)
        token = queue.take()
        queue.set_blocked(True, in_flight=True)
        self.assertFalse(queue.current(token))
        self.assertTrue(queue.pending)
        self.assertIsNone(queue.take())
        queue.request('/a')
        queue.set_blocked(False)
        latest = queue.take()
        self.assertTrue(queue.current(latest))
        self.assertFalse(queue.current(token))
        queue.invalidate(requeue=True)
        self.assertFalse(queue.current(latest))
        self.assertTrue(queue.pending)
        queue.reset('/b')
        self.assertIsNone(queue.take())
        self.assertFalse(queue.request('/a'))
        queue.reset('', catch_up=True)
        self.assertFalse(queue.pending)

    def test_real_refresh_preserves_selection_only_for_unchanged_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            chosen = root / 'render10.txt'
            chosen.write_text('abc')
            tab = BrowserTabs().active
            before = scan_directory(tmp)
            tab.commit(before, 'open')
            tab.query = 'render'
            tab.visible_rows('size')
            (root / 'render2.txt').write_text('abc')
            after = scan_directory(tmp)
            self.assertTrue(retains_selection(before, after, str(chosen)))
            tab.commit(after, 'refresh')
            self.assertEqual([r['name'] for r in tab.visible_rows('name')], ['render2.txt', 'render10.txt'])
            self.assertEqual(tab.back, [])
            replacement = root / 'replacement.txt'
            replacement.write_text('xyz')
            os.utime(replacement, ns=(chosen.stat().st_atime_ns, chosen.stat().st_mtime_ns))
            replacement.replace(chosen)
            fresh = scan_directory(tmp)
            self.assertEqual(after['rows'], fresh['rows'])
            self.assertFalse(retains_selection(after, fresh, str(chosen)))
            tab.visible_rows('size')
            tab.commit(fresh, 'refresh')
            self.assertIs(tab.snapshot['rows'], after['rows'])
            self.assertIs(tab.snapshot['mutationIdentities'], fresh['mutationIdentities'])
            self.assertIs(tab.snapshot['selectionIdentities'], fresh['selectionIdentities'])
            with patch('apps.native.files_tabs.filter_rows', wraps=filter_rows) as filtered:
                tab.visible_rows('size')
                self.assertTrue(all(call.args[3] == 'name' for call in filtered.call_args_list))
