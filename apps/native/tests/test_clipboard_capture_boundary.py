"""Exercise the production capture path with a reentrant clipboard provider."""
import hashlib
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


class CaptureBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        core = SimpleNamespace(QByteArray=object, QBuffer=object, QIODevice=object,
                               Property=lambda *a, **k: property, Signal=Mock,
                               Slot=lambda *a, **k: lambda f: f,
                               QTimer=lambda parent: Mock())
        gui = SimpleNamespace(QGuiApplication=object, QImage=object, QPainter=object)
        modules = {'PySide6': SimpleNamespace(QtCore=core, QtGui=gui),
                   'PySide6.QtCore': core, 'PySide6.QtGui': gui,
                   'apps.native.host': SimpleNamespace(AppHost=object)}
        source = Path(__file__).resolve().parents[1] / 'clipboard_host.py'
        spec = importlib.util.spec_from_file_location('apps.native._capture_test', source)
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, modules):
            spec.loader.exec_module(module)
        self.mime = Mock()
        self.mime.formats.return_value = ['text/plain']
        self.mime.hasUrls.return_value = False
        self.mime.hasImage.return_value = False
        self.mime.hasFormat.return_value = True
        self.mime.hasText.return_value = True
        self.mime.text.return_value = 'new'
        self.host = module.ClipboardHost(clipboard=SimpleNamespace(mimeData=lambda: self.mime),
                                         clipboard_clock=lambda: self.now)
        self.host.historyCleared = Mock()
        self.host.historyChanged = Mock()
        self.host.clipboardStateChanged = Mock()
        self.old = self.host._history.add('text', b'private')
        self.now = 899

    def test_provider_clear_retires_pending_capture(self):
        def acquire():
            self.host.clearClipboardHistory()
            return 'late'
        self.mime.text.side_effect = acquire
        self.assertEqual(self.host.captureClipboard(), '')
        self.assertEqual(self.host._history.items, [])
        self.host.historyCleared.emit.assert_called_once()
        self.host._timer.start.assert_not_called()

    def test_model_expiry_notifies_host_once(self):
        sha = hashlib.sha256
        def expire(data):
            self.now = 900
            return sha(data)
        with patch('apps.native.clipboard_history.hashlib.sha256', side_effect=expire):
            self.assertEqual(self.host.captureClipboard(), '')
        self.assertEqual(self.host._history.items, [])
        self.host.historyCleared.emit.assert_called_once()
        self.host.historyChanged.emit.assert_called_once()
        self.host._timer.stop.assert_called_once()
        self.host._tick()
        self.host.historyCleared.emit.assert_called_once()
        self.assertTrue(self.host.captureClipboard())
        self.assertEqual(len(self.host._history.items), 1)
