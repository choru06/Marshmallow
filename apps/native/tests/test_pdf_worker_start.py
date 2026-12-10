"""Failed PDF submission must never leave a hidden export in the queue."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from apps.native.pdf_host import PdfHost


class Host:
    _start = PdfHost._start
    _finish = PdfHost._finish
    wait_for_pdf = PdfHost.wait_for_pdf

    def __init__(self):
        self._pool = ThreadPoolExecutor(max_workers=1)
        self._future = self._done = None
        self._closed = False
        self._status = ''
        self._revision = 0
        self.changed = Mock()
        self._completion = Mock()
        self._search_cache = Mock()
        self.images = SimpleNamespace(cache=Mock())

    @property
    def busy(self):
        return self._future is not None


class PdfWorkerStartTests(unittest.TestCase):
    def setUp(self):
        self.host = Host()
        self.addCleanup(self.host.wait_for_pdf)

    def test_rejected_export_never_runs_on_next_submission(self):
        host = self.host
        done = Mock()
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'rejected.pdf'
            previous_pool = host._pool
            with patch.object(Thread, 'start', side_effect=RuntimeError('no thread')):
                host._start(lambda: path.write_bytes(b'rejected'), done, 'saving')
            self.assertIsNot(host._pool, previous_pool)
            self.assertFalse(host.busy)
            self.assertIsNone(host._done)
            self.assertIn('다시', host._status)
            host._completion.watch.assert_not_called()
            done.assert_not_called()
            host._start(lambda: 'next', done, 'saving next')
            self.assertEqual(host._future.result(timeout=3), 'next')
            host._finish()
            done.assert_called_once_with('next')
            self.assertFalse(path.exists())
            self.assertFalse(host.busy)

    def test_repeated_start_failures_do_not_poison_recovery(self):
        host = self.host
        work, done = Mock(return_value=7), Mock()
        with patch.object(Thread, 'start', side_effect=OSError('no resources')):
            for _ in range(8):
                host._start(work, done, 'opening')
                self.assertFalse(host.busy)
        work.assert_not_called()
        host._start(work, done, 'opening')
        self.assertEqual(host._future.result(timeout=3), 7)
        host._finish()
        work.assert_called_once_with()
        done.assert_called_once_with(7)

    def test_delivery_is_registered_before_reentrant_close(self):
        host = self.host
        host.changed.emit.side_effect = host.wait_for_pdf
        host._start(lambda: 7, Mock(), 'opening')
        self.assertTrue(host._closed)
        self.assertFalse(host.busy)
        self.assertEqual([call[0] for call in host._completion.method_calls], ['watch', 'close'])
        rejected = Mock()
        host._start(rejected, Mock(), 'after close')
        rejected.assert_not_called()
        host._finish()
        self.assertEqual(host.changed.emit.call_count, 1)

    def test_unexpected_programming_error_propagates(self):
        host = self.host
        with patch.object(host._pool, 'submit', side_effect=TypeError('bad caller')):
            with self.assertRaisesRegex(TypeError, 'bad caller'):
                host._start(lambda: None, Mock(), 'opening')
        self.assertFalse(host.busy)
        self.assertIsNone(host._done)
        host._completion.watch.assert_not_called()
