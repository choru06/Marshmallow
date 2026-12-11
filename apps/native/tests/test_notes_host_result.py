"""Error receipts belong to the originating slot, not a nested signal observer."""
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from apps.native.notes_store import NotesError


class NotesHostResultTests(unittest.TestCase):
    def setUp(self):
        core = SimpleNamespace(Property=lambda *a, **kw: property, QUrl=object,
                               Signal=Mock, Slot=lambda *a, **kw: lambda fn: fn)
        spec = importlib.util.spec_from_file_location('apps.native._notes_host_result_test',
                    Path(__file__).resolve().parents[1] / 'notes_host.py')
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {'PySide6': SimpleNamespace(QtCore=core),
                                     'PySide6.QtCore': core,
                                     'apps.native.host': SimpleNamespace(AppHost=object)}):
            spec.loader.exec_module(module)
        host = self.host = object.__new__(module.NotesHost)
        host._store = Mock()
        host._draft = Mock()
        host._status = host._draft_status = ''
        host.notesChanged = Mock()
        host.draftChanged = Mock()
        self.messages = module.MESSAGES

    def test_uncertain_commit_message_survives_nested_read(self):
        host = self.host

        def nested():
            host.notesChanged.emit.side_effect = None
            self.assertTrue(host._call(lambda: [])['ok'])

        host.notesChanged.emit.side_effect = nested
        result = host._call(Mock(side_effect=NotesError('write-uncertain')))
        self.assertEqual(result, {'ok': False, 'error': self.messages['write-uncertain']})
        self.assertEqual(host._status, '')

    def test_draft_error_remains_owned_by_original_call(self):
        host = self.host

        def nested():
            host.draftChanged.emit.side_effect = None
            host._draft_call(lambda: None, success='new status')

        host.draftChanged.emit.side_effect = nested
        result = host._draft_call(Mock(side_effect=NotesError('unsafe-storage')))
        self.assertFalse(result['ok'])
        self.assertIn('복구용 저장소가 변경되어', result['error'])
        self.assertEqual(host._draft_status, 'new status')

    def test_invalid_local_url_error_survives_nested_read(self):
        host = self.host
        url = Mock()
        url.isLocalFile.return_value = False

        def nested():
            host.notesChanged.emit.side_effect = None
            host._call(lambda: None)

        host.notesChanged.emit.side_effect = nested
        action = Mock()
        self.assertEqual(host._local_file(action, url),
                         {'ok': False, 'error': self.messages['invalid-backup-path']})
        action.assert_not_called()

    def test_query_fragment_rejected_without_changing_literal_file_names(self):
        host = self.host
        url = Mock()
        url.isLocalFile.return_value = True
        url.host.return_value = ''
        url.toLocalFile.return_value = '/tmp/notes?.txt'
        action = Mock(return_value=True)
        for query, fragment in ((True, False), (False, True)):
            url.hasQuery.return_value = query
            url.hasFragment.return_value = fragment
            self.assertFalse(host._local_file(action, url)['ok'])
        action.assert_not_called()
        url.hasQuery.return_value = url.hasFragment.return_value = False
        self.assertTrue(host._local_file(action, url)['ok'])
        action.assert_called_once_with(host._store, '/tmp/notes?.txt')
