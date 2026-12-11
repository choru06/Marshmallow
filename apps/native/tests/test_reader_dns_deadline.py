"""DNS failure must not hold the reader worker or dispatch HTTPS after expiry."""
import socket
import subprocess
import time
import unittest
from unittest.mock import patch

from apps.native import reader_network as network

URL = 'https://example.org/feed'
PUBLIC = (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', ('8.8.8.8', 443))


class ReaderDnsDeadlineTests(unittest.TestCase):
    def test_stalled_dns_returns_within_budget_and_reaps_child(self):
        def slow_dns(*args, **kwargs):
            time.sleep(3)
            return [PUBLIC]

        children = []
        original = subprocess.Popen

        def track(*args, **kwargs):
            child = original(*args, **kwargs)
            children.append(child)
            return child

        # Inject the same stalled lookup on either side of the process boundary.
        with patch.object(network.socket, 'getaddrinfo', side_effect=slow_dns), \
                patch.object(network, '_RESOLVER_CODE', 'import time; time.sleep(3)', create=True), \
                patch.object(network, 'FETCH_TIMEOUT', 0.15), \
                patch.object(subprocess, 'Popen', side_effect=track), \
                patch.object(network, 'PinnedHTTPS') as transport:
            started = time.monotonic()
            with self.assertRaises(TimeoutError):
                network.fetch_feed(URL)
            elapsed = time.monotonic() - started
        self.assertLess(elapsed, 1.5, 'DNS must not outlive the fetch deadline')
        transport.assert_not_called()
        self.assertEqual(len(children), 1)
        self.assertIsNotNone(children[0].poll(), 'resolver must be reaped')

    def test_numeric_public_and_private_addresses_use_real_resolver(self):
        rows = network.resolve('8.8.8.8')
        self.assertEqual(rows, (PUBLIC,))
        with self.assertRaisesRegex(ValueError, 'non-public'):
            network.resolve('127.0.0.1')

    def test_mixed_answers_rejected_without_connect(self):
        code = "print('[[2,1,6,\"\",[\"8.8.8.8\",443]],[2,1,6,\"\",[\"127.0.0.1\",443]]]')"
        with patch.object(network, '_RESOLVER_CODE', code), \
                patch.object(network, 'PinnedHTTPS') as transport:
            with self.assertRaisesRegex(ValueError, 'non-public'):
                network.fetch_feed(URL)
            transport.assert_not_called()

    def test_resolver_failure_and_malformed_reply_never_connect(self):
        for code, error in (('raise SystemExit(1)', OSError), ("print('invalid')", ValueError)):
            with self.subTest(code=code), patch.object(network, '_RESOLVER_CODE', code), \
                    patch.object(network, 'PinnedHTTPS') as transport:
                with self.assertRaises(error):
                    network.fetch_feed(URL)
                transport.assert_not_called()

    def test_unreaped_resolver_does_not_block_or_admit_another(self):
        from unittest.mock import MagicMock
        child = MagicMock()
        child.__enter__.return_value = child
        child.poll.return_value = None
        child.communicate.side_effect = TimeoutError('feed-time-limit')

        def wait(timeout=None):
            self.assertIsNotNone(timeout, 'unbounded resolver wait')
            self.assertLessEqual(timeout, 0.5)
            raise subprocess.TimeoutExpired('resolver', timeout)

        child.wait.side_effect = wait
        with patch.object(network, '_UNREAPED_RESOLVERS', set(), create=True):
            with patch.object(network.subprocess, 'Popen', return_value=child) as spawn:
                with self.assertRaisesRegex(TimeoutError, 'feed-dns-cleanup-timeout'):
                    network.resolve('8.8.8.8')
                child.kill.assert_called_once_with()
                child.wait.assert_called_once()
                child.stdout.close.assert_called_once_with()
                with self.assertRaisesRegex(TimeoutError, 'feed-dns-cleanup-timeout'):
                    network.resolve('8.8.8.8')
                spawn.assert_called_once()
                child.wait.assert_called_once()
            child.poll.return_value = -9
            self.assertEqual(network.resolve('8.8.8.8'), (PUBLIC,))
            self.assertFalse(network._UNREAPED_RESOLVERS)

    def test_concurrent_lookup_never_spawns_another_child(self):
        from threading import Event, Thread
        entered = Event()
        release = Event()
        children = []
        failures = []
        original = subprocess.Popen

        def track(*args, **kwargs):
            child = original(*args, **kwargs)
            children.append(child)
            if len(children) == 1:
                entered.set()
                if not release.wait(5):
                    child.kill()
                    child.wait(timeout=1)
                    child.stdout.close()
                    raise AssertionError('test did not release resolver')
            return child

        def first():
            try:
                network.resolve('8.8.8.8')
            except BaseException as error:
                failures.append(error)

        with patch.object(network, '_RESOLVER_CODE', 'import time; time.sleep(10)'), \
                patch.object(network.subprocess, 'Popen', side_effect=track):
            worker = Thread(target=first)
            worker.start()
            try:
                self.assertTrue(entered.wait(5))
                deadline = time.clock_gettime(time.CLOCK_BOOTTIME) + 0.1
                with self.assertRaisesRegex(TimeoutError, 'feed-dns-busy'):
                    network.resolve('8.8.8.8', deadline)
                self.assertEqual(len(children), 1)
            finally:
                for child in children:
                    if child.poll() is None:
                        child.kill()
                release.set()
                worker.join(5)
                for child in children:
                    child.wait(timeout=1)
                    child.stdout.close()
        self.assertFalse(worker.is_alive())
        self.assertEqual(len(failures), 1)
        self.assertIsInstance(failures[0], OSError)
        self.assertEqual(network.resolve('8.8.8.8'), (PUBLIC,))

    def test_failed_spawn_releases_admission(self):
        with patch.object(network.subprocess, 'Popen', side_effect=OSError('spawn failed')):
            with self.assertRaisesRegex(OSError, 'spawn failed'):
                network.resolve('8.8.8.8')
        self.assertEqual(network.resolve('8.8.8.8'), (PUBLIC,))
