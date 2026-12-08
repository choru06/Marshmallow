import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'companion-shell/standalone'))
from snapshot_ui_model import Selection, execute, FIELD_LABELS
from settings_snapshots import SETTINGS, FOLDER


class Session:
    allowed = True
    def can_retry(self):
        return self.allowed


class SnapshotUiTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = self.root / 'config'
        self.runtime = self.root / 'runtime'
        self.config.mkdir(mode=0o700)
        self.runtime.mkdir(mode=0o700)
        self.path = self.config / SETTINGS
        self.session = Session()
        self.selection = Selection()
        self.write('Mint')

    def write(self, flavour):
        self.path.write_text(json.dumps({'schemaVersion': 5, 'flavour': flavour, 'memo': 'private'}))

    def action(self, action, *args):
        return execute(self.config, self.runtime, self.session, action, *args)

    def prepare(self):
        self.write('Mint')
        name = self.action('create')
        self.write('Cream')
        self.selection.set_rows(self.action('list'))
        self.selection.select(next(i for i, row in enumerate(self.selection.rows) if row['id'] == name))
        self.selection.group(1, True)
        request = self.selection.request()
        self.selection.accept(request, self.action('preview', *request))
        return request

    def test_explicit_selection_and_one_shot_confirmation(self):
        self.prepare()
        self.assertEqual(self.selection.preview_labels, [FIELD_LABELS['flavour']])
        self.assertIsNone(self.selection.take(False))
        args = self.selection.take(True)
        self.assertIsNotNone(args)
        self.assertIsNone(self.selection.take(True))
        self.assertEqual(json.loads(self.path.read_text())['flavour'], 'Cream')
        result = self.action('restore', *args)
        self.assertEqual(json.loads(self.path.read_text()), {'schemaVersion': 5, 'flavour': 'Mint', 'memo': 'private'})
        self.assertTrue((self.config / FOLDER / result['before']).is_file())

    def test_group_and_list_changes_invalidate_preview(self):
        request = self.prepare()
        plan = self.action('preview', *request)
        self.selection.group(2, True)
        self.assertIsNone(self.selection.take(True))
        self.assertFalse(self.selection.accept(request, plan))
        self.selection.set_rows(self.action('list'))
        self.assertEqual(self.selection.index, -1)
        self.assertIsNone(self.selection.request())

    def test_noop_has_no_apply(self):
        request = self.prepare()
        self.write('Mint')
        self.selection.accept(request, self.action('preview', *request))
        self.assertEqual(self.selection.preview_labels, [])
        self.assertIsNone(self.selection.take(True))

    def test_backend_rechecks_session_and_token(self):
        self.prepare()
        args = self.selection.take(True)
        self.session.allowed = False
        for action, values in [('create', ()), ('preview', args[:2]), ('restore', args)]:
            with self.assertRaises(ValueError):
                self.action(action, *values)
        self.assertEqual(len(self.action('list')), 1)
        self.session.allowed = True
        self.write('Lavender')
        with self.assertRaises(ValueError):
            self.action('restore', *args)
        self.assertEqual(json.loads(self.path.read_text())['flavour'], 'Lavender')

    def test_ineligible_row_and_bad_preview(self):
        self.prepare()
        rows = self.action('list')
        rows[0]['fileEligible'] = False
        self.selection.set_rows(rows)
        self.selection.select(0)
        self.assertIsNone(self.selection.request())
        request = self.prepare()
        with self.assertRaises(ValueError):
            self.selection.accept(request, {'changed': ['memo'], 'token': 'a' * 64})
        self.assertIsNone(self.selection.take(True))

    def test_selection_label_follows_the_authoritative_index(self):
        self.assertEqual(self.selection.selected_label, '')
        self.prepare()
        self.assertEqual(self.selection.selected_label, self.selection.rows[self.selection.index]['label'])
        self.selection.select(100)
        self.assertEqual(self.selection.selected_label, '')
        self.assertIsNone(self.selection.request())
        self.selection.select(0)
        self.assertTrue(self.selection.selected_label)
        self.selection.set_rows(self.action('list'))
        self.assertEqual(self.selection.selected_label, '')
        self.assertEqual(self.selection.index, -1)

    def test_no_personal_values_in_display(self):
        self.prepare()
        self.assertNotIn('private', str(self.selection.rows))
        self.assertNotIn('private', str(self.selection.preview_labels))
        self.assertNotIn('token', str(self.selection.rows))


if __name__ == '__main__':
    unittest.main()
