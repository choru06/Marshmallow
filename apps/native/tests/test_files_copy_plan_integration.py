"""Selection plans must retain approved identities across live refreshes."""
import tempfile
import unittest
from pathlib import Path
from threading import Event

from apps.native.files import scan_directory
from apps.native.files_batch_copy import BatchItem, copy_batch
from apps.native.files_copy_selection import CopySelection, make_plan
from apps.native.files_folder_copy import copy_folder
from apps.native.files_operation_tabs import invalidate_operation_snapshots
from apps.native.files_progress import CopyProgress
from apps.native.files_tabs import BrowserTabs


class CopyPlanIntegrationTests(unittest.TestCase):
    def test_confirmed_batch_never_adopts_replaced_source_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a, b = root / 'a.txt', root / 'b.txt'
            a.write_text('first')
            b.write_text('second')
            dest = root / 'backup'
            dest.mkdir()
            tab = BrowserTabs().active
            tab.commit(scan_directory(tmp), 'open')
            tab.query = '.txt'
            rows = tab.visible_rows('name')
            selection = CopySelection(tab.snapshot, rows)
            self.assertTrue(selection.select_all_files())
            plan = make_plan(tab.snapshot, rows, selection.paths)
            replacement = root / 'replacement'
            replacement.write_text('changed')
            replacement.replace(b)
            tab.commit(scan_directory(tmp), 'refresh')
            self.assertNotEqual(plan.items[1].expected, tab.snapshot['identities'][str(b)])
            target = scan_directory(str(dest))
            items = tuple(BatchItem(item.path, item.expected) for item in plan.items)
            progress = CopyProgress(plan.total)
            result = copy_batch(items, str(dest), target['directoryIdentity'], Event(), progress.report)
            self.assertEqual(result.status, 'check-required')
            self.assertEqual(result.completed, items[:1])
            self.assertEqual(result.stopped, items[1])
            self.assertLess(progress.percent, 100)
            self.assertEqual((dest / a.name).read_text(), 'first')
            self.assertFalse((dest / b.name).exists())
            self.assertEqual(b.read_text(), 'changed')

    def test_folder_plan_survives_tab_switch_and_requires_fresh_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / 'project'
            project.mkdir()
            (project / 'scene.blend').write_bytes(b'project')
            (project / 'empty').mkdir()
            dest = root / 'backup'
            dest.mkdir()
            tabs = BrowserTabs()
            source_tab = tabs.active
            source_tab.commit(scan_directory(tmp), 'open')
            plan = make_plan(source_tab.snapshot, source_tab.visible_rows('name'), (str(project),))
            self.assertEqual(plan.kind, 'folder')
            self.assertTrue(tabs.new())
            target_tab = tabs.active
            target_tab.commit(scan_directory(str(dest)), 'open')
            invalidate_operation_snapshots(tabs.tabs)
            with self.assertRaises(ValueError):
                make_plan(source_tab.snapshot, source_tab.visible_rows('name'), (str(project),))
            target_tab.commit(scan_directory(str(dest)), 'refresh')
            progress = CopyProgress(plan.total)
            self.assertEqual(progress.percent, -1)
            item = plan.items[0]
            self.assertTrue(copy_folder(item.path, item.entry, str(dest),
                                        target_tab.snapshot['directoryIdentity'], Event(), progress.report))
            self.assertEqual(progress.percent, 99)
            self.assertEqual((dest / 'project/scene.blend').read_bytes(), b'project')
            self.assertTrue((dest / 'project/empty').is_dir())
            self.assertTrue((project / 'scene.blend').is_file())

    def test_invalid_initial_progress_does_not_publish_total(self):
        progress = CopyProgress()
        with self.assertRaises(ValueError):
            progress.report(11, 10)
        self.assertEqual(progress.percent, -1)
        progress.report(0, 12)
        self.assertEqual(progress.percent, 0)
