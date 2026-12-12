"""Exercise expiry between validation, planning and commit."""
import hashlib
import unittest
from unittest.mock import patch

from apps.native.clipboard_history import History


class CommitTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.history = History(lambda: self.now)
        self.old = self.history.add('text', b'old private text')
        self.history.pin(self.old, True)
        self.now = 899

    def test_expiry_during_hash_rejects_new_and_duplicate_capture(self):
        for payload in (b'new private text', b'old private text'):
            with self.subTest(payload=payload):
                self.history.clear()
                self.now = 0
                self.old = self.history.add('text', b'old private text')
                self.history.pin(self.old, True)
                self.now = 899
                sha = hashlib.sha256

                def hash_then_expire(data):
                    self.now = 900
                    return sha(data)

                with patch('apps.native.clipboard_history.hashlib.sha256', side_effect=hash_then_expire):
                    with self.assertRaisesRegex(ValueError, 'session-expired'):
                        self.history.add('text', payload)
                self.assertIsNone(self.history.deadline)
                self.assertEqual(self.history.items, [])
                self.assertNotEqual(self.history.add('text', b'fresh'), self.old)
                self.assertEqual(len(self.history.items), 1)

    def test_expiry_during_id_allocation_does_not_resurrect_old_items(self):
        import uuid
        create = uuid.uuid4

        def allocate():
            self.now = 900
            return create()

        with patch('apps.native.clipboard_history.uuid.uuid4', side_effect=allocate):
            with self.assertRaisesRegex(ValueError, 'session-expired'):
                self.history.add('text', b'new')
        self.assertEqual(self.history.items, [])
        self.assertIsNone(self.history.deadline)

    def test_retired_capture_cannot_start_new_session(self):
        generation = getattr(self.history, 'generation', 0)
        self.history.clear()
        fresh = self.history.add('text', b'fresh')
        with self.assertRaisesRegex(ValueError, 'session-expired'):
            self.history.add('text', b'late', expected_generation=generation)
        self.assertEqual([entry.id for entry in self.history.items], [fresh])

    def test_valid_duplicate_keeps_id_pin_and_original_deadline(self):
        self.assertEqual(self.history.add('text', b'old private text'), self.old)
        self.assertTrue(self.history.get(self.old).pinned)
        self.assertEqual(self.history.deadline, 900)
        self.now = 900
        fresh = self.history.add('text', b'fresh')
        self.assertNotEqual(fresh, self.old)
        self.assertEqual(self.history.deadline, 1800)


class HostCommitTests(unittest.TestCase):
    def setUp(self):
        # Isolate Qt bindings while executing the actual controller methods.
        # No compositor or system clipboard is touched by this test.
        import importlib.util
        from pathlib import Path
        import sys
        from types import SimpleNamespace
        from unittest.mock import Mock

        core = SimpleNamespace(QByteArray=object, QBuffer=object, QIODevice=object,
                               Property=lambda *a, **kw: property,
                               Signal=Mock, Slot=lambda *a, **kw: lambda fn: fn,
                               QTimer=lambda *a: Mock())
        gui = SimpleNamespace(QGuiApplication=object, QImage=type('Image', (), {}), QPainter=object,
                              QPixmap=type('Pixmap', (), {}))
        package = SimpleNamespace(QtCore=core, QtGui=gui)
        spec = importlib.util.spec_from_file_location('apps.native._clipboard_host_test',
                    Path(__file__).resolve().parents[1] / 'clipboard_host.py')
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {'PySide6': package, 'PySide6.QtCore': core,
                                     'PySide6.QtGui': gui,
                                     'apps.native.host': SimpleNamespace(AppHost=object)}):
            spec.loader.exec_module(module)
        self.now = 0
        self.clipboard = Mock()
        self.mime = self.clipboard.mimeData.return_value
        self.mime.formats.return_value = ['text/plain']
        self.mime.hasUrls.return_value = False
        self.mime.hasImage.return_value = False
        self.mime.hasFormat.return_value = True
        self.mime.hasText.return_value = True
        self.mime.text.return_value = 'old private text'
        self.host = module.ClipboardHost(clipboard=self.clipboard, clipboard_clock=lambda: self.now)
        self.old = self.host.captureClipboard()
        self.assertTrue(self.old)
        self.host.historyCleared.reset_mock()
        self.host.historyChanged.reset_mock()
        self.host._timer.reset_mock()

    def test_expiry_during_commit_notifies_host_and_stops_timer(self):
        self.now = 899
        self.mime.text.return_value = 'new private text'
        sha = hashlib.sha256

        def hash_then_expire(data):
            self.now = 900
            return sha(data)

        with patch('apps.native.clipboard_history.hashlib.sha256', side_effect=hash_then_expire):
            self.assertEqual(self.host.captureClipboard(), '')
        self.assertEqual(self.host._history.items, [])
        self.assertIsNone(self.host._history.deadline)
        self.host.historyCleared.emit.assert_called_once_with()
        self.host.historyChanged.emit.assert_called_once_with()
        self.host._timer.stop.assert_called_once_with()
        self.host._timer.start.assert_not_called()

    def test_clear_during_acquisition_does_not_repopulate_history(self):
        def clear_then_return():
            self.host.clearClipboardHistory()
            return self.mime

        self.clipboard.mimeData.side_effect = clear_then_return
        self.assertEqual(self.host.captureClipboard(), '')
        self.assertEqual(self.host._history.items, [])
        self.assertIsNone(self.host._history.deadline)
        self.host._timer.start.assert_not_called()
        self.host.historyChanged.emit.assert_called_once_with()

    def test_capture_rejects_replaced_mime_and_new_sensitive_marker(self):
        from unittest.mock import Mock
        for replacement in (True, False):
            with self.subTest(replacement=replacement):
                self.clipboard.mimeData.side_effect = None
                self.mime.formats.side_effect = None
                self.mime.formats.return_value = ['text/plain']
                self.mime.text.return_value = 'new private text'
                if replacement:
                    self.clipboard.mimeData.side_effect = [self.mime, Mock()]
                else:
                    self.mime.formats.side_effect = [['text/plain'], ['application/x-kde-passwordmanagerhint']]
                self.assertEqual(self.host.captureClipboard(), '')
                self.assertEqual([entry.id for entry in self.host._history.items], [self.old])

    def test_image_capture_never_reads_another_clipboard_owner(self):
        self.mime.hasImage.return_value = True
        self.mime.imageData.return_value = None
        self.clipboard.image.side_effect = AssertionError('separate clipboard lookup')
        self.assertEqual(self.host.captureClipboard(), '')
        self.mime.imageData.assert_called_once_with()
        self.clipboard.image.assert_not_called()
        self.assertEqual([entry.id for entry in self.host._history.items], [self.old])

    def test_clear_all_approval_rejects_replacement_and_replay(self):
        generation = self.host.clipboardGeneration
        self.assertTrue(self.host.pinClipboard(self.old, True))
        self.assertTrue(self.host.clearClipboardHistoryIfCurrent(generation))
        self.assertEqual(self.host.clipboardDetail(self.old), {})
        self.mime.text.return_value = 'replacement'
        fresh = self.host.captureClipboard()
        self.assertTrue(fresh)
        self.host.historyCleared.reset_mock()
        self.host.historyChanged.reset_mock()
        self.host._timer.reset_mock()
        self.assertFalse(self.host.clearClipboardHistoryIfCurrent(generation))
        self.assertEqual(self.host.clipboardDetail(fresh)['text'], 'replacement')
        self.host.historyCleared.emit.assert_not_called()
        self.host.historyChanged.emit.assert_not_called()
        self.host._timer.stop.assert_not_called()
        self.clipboard.setText.assert_not_called()
        self.clipboard.setImage.assert_not_called()

    def test_clear_all_approval_expiry_before_commit(self):
        generation = self.host.clipboardGeneration
        self.now = 900
        self.assertFalse(self.host.clearClipboardHistoryIfCurrent(generation))
        self.assertEqual(self.host._history.expirations, 1)
        self.assertEqual(self.host._history.items, [])
        self.host.historyCleared.emit.assert_called_once_with()
        self.assertFalse(self.host.clearClipboardHistoryIfCurrent(self.host.clipboardGeneration))

    def test_clear_all_approval_expiry_reentrant_capture(self):
        generation = self.host.clipboardGeneration
        self.now = 900
        self.mime.text.return_value = 'new session'
        fresh = []
        self.host.historyCleared.emit.side_effect = lambda: fresh.append(self.host.captureClipboard())
        self.assertFalse(self.host.clearClipboardHistoryIfCurrent(generation))
        self.assertEqual(len(fresh), 1)
        self.assertTrue(fresh[0])
        self.assertEqual(self.host.clipboardDetail(fresh[0])['text'], 'new session')
        self.assertEqual(self.host.clipboardSeconds, 900)
        self.host.historyCleared.emit.assert_called_once_with()

    def test_keep_pinned_publishes_once_and_rejects_stale_approval(self):
        self.assertTrue(self.host.pinClipboard(self.old, True))
        self.mime.text.return_value = 'private temporary'
        temporary = self.host.captureClipboard()
        self.assertTrue(temporary)
        self.assertTrue(self.host.clipboardCanKeepPinned)
        generation = self.host.clipboardGeneration
        self.host.historyChanged.reset_mock()
        self.host.historyCleared.reset_mock()
        self.host._timer.reset_mock()
        self.assertEqual(self.host.clearUnpinnedClipboard(generation), 1)
        self.assertEqual(self.host.clipboardDetail(temporary), {})
        self.assertEqual(self.host.clipboardDetail(self.old)['text'], 'old private text')
        self.assertFalse(self.host.clipboardCanKeepPinned)
        self.assertEqual(self.host.clipboardSeconds, 900)
        self.host.historyChanged.emit.assert_called_once_with()
        self.host.historyCleared.emit.assert_not_called()
        self.host._timer.stop.assert_not_called()
        self.clipboard.setText.assert_not_called()
        self.clipboard.setImage.assert_not_called()
        self.mime.text.return_value = 'new temporary'
        fresh = self.host.captureClipboard()
        self.assertEqual(self.host.clearUnpinnedClipboard(generation), 0)
        self.assertEqual(self.host.clipboardDetail(fresh)['text'], 'new temporary')

    def test_keep_pinned_expiry_retires_approval(self):
        self.assertTrue(self.host.pinClipboard(self.old, True))
        self.mime.text.return_value = 'temporary'
        self.host.captureClipboard()
        generation = self.host.clipboardGeneration
        self.now = 900
        self.assertEqual(self.host.clearUnpinnedClipboard(generation), 0)
        self.assertEqual(self.host.clipboardRows('', 'all', False, False), [])
        self.host.historyCleared.emit.assert_called_once_with()

    def test_close_is_terminal_and_late_tick_inert(self):
        host = self.host
        self.clipboard.reset_mock()
        host.clipboardStateChanged.reset_mock()
        host.close_clipboard()
        generation = host.clipboardGeneration
        self.assertEqual(host.captureClipboard(), '')
        self.assertEqual(host.clipboardRows('', 'all', False, False), [])
        self.assertEqual(host.clipboardHiddenRows('all', False), [])
        self.assertEqual(host.clipboardDetail(self.old), {})
        self.assertFalse(host.copyClipboard(self.old))
        self.assertFalse(host.copyClipboardTransform(self.old, 'upper'))
        self.assertFalse(host.pinClipboard(self.old, True))
        self.assertFalse(host.removeClipboard(self.old))
        self.assertEqual(host.clearUnpinnedClipboard(generation), 0)
        host.clearClipboardHistory()
        host._tick()
        host.close_clipboard()
        self.assertEqual(host.clipboardGeneration, generation)
        self.assertEqual(host._history.items, [])
        self.clipboard.mimeData.assert_not_called()
        self.clipboard.setText.assert_not_called()
        self.clipboard.setImage.assert_not_called()
        host._timer.start.assert_not_called()
        host.clipboardStateChanged.emit.assert_not_called()
        host.historyChanged.emit.assert_not_called()

    def test_close_during_expiry_prevents_new_capture(self):
        host = self.host
        self.clipboard.reset_mock()
        self.now = 900
        host.historyCleared.emit.side_effect = host.close_clipboard
        self.assertEqual(host.captureClipboard(), '')
        self.assertEqual(host._history.items, [])
        self.clipboard.mimeData.assert_not_called()
        host._timer.start.assert_not_called()
        host.historyChanged.emit.assert_not_called()

    def test_close_during_mime_acquisition_stops_payload_read(self):
        host = self.host
        self.mime.reset_mock()
        host.clipboardStateChanged.reset_mock()

        def closing_mime():
            host.close_clipboard()
            return self.mime

        self.clipboard.mimeData.side_effect = closing_mime
        self.assertEqual(host.captureClipboard(), '')
        self.assertEqual(host._history.items, [])
        self.mime.text.assert_not_called()
        host._timer.start.assert_not_called()
        host.clipboardStateChanged.emit.assert_not_called()

    def test_close_during_capture_notification_stops_followup(self):
        host = self.host
        host.clipboardStateChanged.emit.side_effect = host.close_clipboard
        self.assertEqual(host.captureClipboard(), '')
        self.assertEqual(host._history.items, [])
        host.historyChanged.emit.assert_not_called()
        host._timer.stop.assert_called_once_with()

    def test_clear_notification_reentry_preserves_new_session(self):
        host = self.host
        order = []
        host.historyCleared.emit.side_effect = lambda: order.append('clear')

        def status():
            if host.clipboardStatus.startswith('보관함을 비웠습니다'):
                order.append('status')
                self.mime.text.return_value = 'new private text'
                self.assertTrue(host.captureClipboard())

        host.clipboardStateChanged.emit.side_effect = status
        host.clearClipboardHistory()
        self.assertEqual(order, ['clear', 'status'])
        self.assertEqual([entry.data for entry in host._history.items], [b'new private text'])
