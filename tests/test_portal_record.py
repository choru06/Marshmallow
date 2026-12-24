# SPDX-License-Identifier: MIT
"""Recording lifecycle contracts with no live display or microphone access."""
from contextlib import nullcontext
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import stat
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'companion-shell'))
import portal_record as record
from portal_picker import PortalCancelled


class RecordingTests(unittest.TestCase):
    def test_single_video_source_only(self):
        self.assertEqual(record.stream_node((0, {'streams': [(42, {})]})), 42)
        for streams in ([], [(0, {})], [(True, {})], [(2**32, {})], [(1, {}), (2, {})], [(1, None)]):
            with self.assertRaises(ValueError):
                record.stream_node((0, {'streams': streams}))
        with self.assertRaises(PortalCancelled):
            record.stream_node((1, {}))

    def test_explicit_pipewire_descriptor_and_video_only_pipeline(self):
        args = record.pipeline('/usr/bin/gst-launch-1.0', 42, 5, 7)
        self.assertEqual(args[:5], ['/usr/bin/gst-launch-1.0', '-e', '-q', 'pipewiresrc', 'fd=5'])
        self.assertIn('path=42', args)
        self.assertIn('location=/proc/self/fd/7', args)
        self.assertIn('webmmux', args)
        self.assertNotIn('pulsesrc', args)
        self.assertNotIn('autoaudiosrc', args)

    def test_success_publishes_private_video_without_overwrite(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / 'Recordings'
            def encode(fd):
                os.write(fd, b'\x1a\x45\xdf\xa3video')
            first = record.save_video(folder, encode)
            second = record.save_video(folder, encode)
            self.assertNotEqual(first, second)
            self.assertEqual(first.read_bytes(), b'\x1a\x45\xdf\xa3video')
            self.assertEqual(first.stat().st_mode & 0o777, 0o600)
            self.assertEqual(set(folder.iterdir()), {first, second})

    def test_failed_cancelled_empty_and_collision_leave_no_partial_files(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / 'Recordings'
            folder.mkdir()
            old = folder / 'existing.webm'
            old.write_bytes(b'original')
            for error in (ValueError('failed'), PortalCancelled()):
                with self.assertRaises(type(error)):
                    record.save_video(folder, Mock(side_effect=error))
            with self.assertRaises(ValueError):
                record.save_video(folder, lambda fd: None)
            with patch.object(record.os, 'link', side_effect=FileExistsError), self.assertRaises(FileExistsError):
                record.save_video(folder, lambda fd: os.write(fd, b'\x1a\x45\xdf\xa3video'))
            self.assertEqual(list(folder.iterdir()), [old])
            self.assertEqual(old.read_bytes(), b'original')

    def test_recording_requires_explicit_stop_and_successful_encoder(self):
        proc = Mock()
        proc.poll.return_value = None
        proc.wait.return_value = 0
        with patch.object(record.subprocess, 'Popen', return_value=proc) as popen, \
                patch.object(record, 'verify_video') as verify, \
                patch.object(record.os, 'fstat', return_value=Mock(st_size=100)):
            record.encode_video('gst', 'probe', 42, 5, 7, Mock(side_effect=[False, True]), lambda: True)
            popen.assert_called_once()
            self.assertEqual(popen.call_args.kwargs['pass_fds'], (5, 7))
            proc.send_signal.assert_called_once_with(record.signal.SIGINT)
            verify.assert_called_once_with('probe', 7, audio=False)
        proc.reset_mock()
        proc.poll.return_value = 0
        with patch.object(record.subprocess, 'Popen', return_value=proc), \
                patch.object(record, 'verify_video') as verify, self.assertRaises(ValueError):
            record.encode_video('gst', 'probe', 42, 5, 7, lambda: False, lambda: True)
        verify.assert_not_called()

    def test_revocation_stops_child_and_never_verifies(self):
        proc = Mock()
        proc.poll.side_effect = [None, None, -15]
        with patch.object(record.subprocess, 'Popen', return_value=proc), \
                patch.object(record, 'verify_video') as verify, self.assertRaises(ValueError):
            record.encode_video('gst', 'probe', 42, 5, 7, lambda: False, Mock(side_effect=[True, False]))
        proc.terminate.assert_called_once()
        verify.assert_not_called()

    def test_portal_requests_pin_owner_and_close_session_on_success_or_denial(self):
        for denied in (False, True):
            connection, gio, glib = Mock(), Mock(), Mock()
            glib.Error = OSError
            glib.Variant.side_effect = lambda signature, value: value
            glib.MainContext.default.return_value.pending.return_value = False
            connection.is_closed.return_value = False
            call = Mock()
            requests = []
            remote, write_end = os.pipe()
            self.addCleanup(os.close, write_end)
            descriptors = Mock()
            descriptors.get_length.return_value = 1
            descriptors.get.return_value = remote
            value = Mock()
            value.unpack.return_value = (0,)
            connection.call_with_unix_fd_list_sync.return_value = (value, descriptors)

            def request(_conn, _gio, _glib, interface, minimum, method, signature,
                        prefix, options, parser, cancelled, *, pinned):
                requests.append(method)
                self.assertEqual(pinned, (':1.7', ':1.42'))
                self.assertEqual(interface, record.SCREENCAST)
                if method == 'CreateSession':
                    return {'session_handle': record.DESKTOP + '/session/1_42/' + options['session_handle_token']}
                if method == 'SelectSources':
                    self.assertEqual(options, {'types': 1, 'multiple': False})
                    return {}
                if denied:
                    raise PortalCancelled()
                return parser((0, {'streams': [(42, {})]}))

            with patch.object(record, 'probe_interface', return_value=(':1.7', ':1.42')), \
                    patch.object(record, 'dbus_call', return_value=call), \
                    patch.object(record, 'request_portal', side_effect=request), \
                    patch.object(record, 'save_video', return_value=Path('/test/video.webm')) as save:
                if denied:
                    with self.assertRaises(PortalCancelled):
                        record.record_session(connection, gio, glib, 'gst', 'probe', lambda: False)
                    save.assert_not_called()
                    connection.call_with_unix_fd_list_sync.assert_not_called()
                    os.close(remote)
                else:
                    self.assertEqual(record.record_session(connection, gio, glib, 'gst', 'probe', lambda: False),
                                     Path('/test/video.webm'))
                    with self.assertRaises(OSError):
                        os.fstat(remote)
                    save.assert_called_once()
                self.assertEqual(requests, ['CreateSession', 'SelectSources', 'Start'])
                self.assertEqual(call.call_args.args[0], ':1.7')
                self.assertEqual(call.call_args.args[2:4], (record.SESSION, 'Close'))
                self.assertEqual(connection.signal_unsubscribe.call_count, 2)

    def test_recording_lease_excludes_other_instances_and_releases(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {'XDG_RUNTIME_DIR': root}):
            with record.recording_lease():
                with self.assertRaises(record.RecordingBusy):
                    with record.recording_lease():
                        self.fail('duplicate recording')
            with record.recording_lease():
                self.assertTrue((Path(root) / 'marshmallow-record.lock').exists())
            lock = Path(root) / 'marshmallow-record.lock'
            lock.unlink()
            lock.symlink_to('/dev/null')
            with self.assertRaises(OSError):
                with record.recording_lease():
                    self.fail('unsafe lock')

    def test_shell_pipe_is_a_lifetime_lease(self):
        read, write = os.pipe()
        try:
            self.assertTrue(record.shell_alive(read))
            os.close(write)
            write = None
            self.assertFalse(record.shell_alive(read))
        finally:
            os.close(read)
            if write is not None:
                os.close(write)

    def test_recording_progress_requires_written_data_and_reports_stopping(self):
        proc = Mock()
        proc.poll.return_value = None
        proc.wait.return_value = 0
        progress = Mock()
        with patch.object(record.subprocess, 'Popen', return_value=proc), \
                patch.object(record, 'verify_video'), \
                patch.object(record.time, 'sleep'), \
                patch.object(record.os, 'fstat', side_effect=[Mock(st_size=0), Mock(st_size=100)]):
            record.encode_video('gst', 'probe', 42, 5, 7, Mock(side_effect=[False, False, True]),
                                lambda: True, progress=progress)
        self.assertEqual([c.args[0] for c in progress.call_args_list], ['recording', 'stopping'])

    def test_recording_reports_the_actual_stop_reason(self):
        for stopped, size, clock, expected in (
                (True, record.STOP_AT_BYTES, [0], 'manual'),
                (False, 100, [0, record.MAX_SECONDS], 'time-limit'),
                (False, record.STOP_AT_BYTES, [0, 1], 'size-limit')):
            with self.subTest(reason=expected):
                proc = Mock()
                proc.poll.return_value = None
                proc.wait.return_value = 0
                progress = Mock()
                with patch.object(record.subprocess, 'Popen', return_value=proc), \
                        patch.object(record, 'verify_video') as verify, \
                        patch.object(record.time, 'clock_gettime', side_effect=clock), \
                        patch.object(record.os, 'fstat', return_value=Mock(st_size=size)):
                    record.encode_video('gst', 'probe', 42, 5, 7, Mock(side_effect=[False, stopped]),
                                        lambda: True, progress=progress)
                self.assertEqual([c.args[0] for c in progress.call_args_list], ['recording', 'stopping'])
                self.assertEqual(progress.call_args.kwargs, {'reason': expected})
                verify.assert_called_once_with('probe', 7, audio=False)

    def test_suspend_counts_toward_recording_deadline(self):
        proc = Mock()
        proc.poll.return_value = None
        proc.wait.return_value = 0
        progress = Mock()
        with patch.object(record.subprocess, 'Popen', return_value=proc), \
                patch.object(record, 'verify_video') as verify, \
                patch.object(record.os, 'fstat', return_value=Mock(st_size=100)), \
                patch.object(record.time, 'monotonic', return_value=100), \
                patch.object(record.time, 'clock_gettime', side_effect=[100, 1900]), \
                patch.object(record.time, 'sleep', side_effect=AssertionError('expired recording must stop')):
            record.encode_video('gst', 'probe', 42, 5, 7, lambda: False, lambda: True, progress=progress)
        self.assertEqual(progress.call_args.kwargs, {'reason': 'time-limit'})
        proc.send_signal.assert_called_once_with(record.signal.SIGINT)
        verify.assert_called_once_with('probe', 7, audio=False)

    def test_unavailable_clock_never_starts_encoder(self):
        with patch.object(record.subprocess, 'Popen') as popen, \
                patch.object(record.time, 'clock_gettime', side_effect=OSError('clock unavailable')):
            with self.assertRaises(OSError):
                record.encode_video('gst', 'probe', 42, 5, 7, lambda: False, lambda: True)
            popen.assert_not_called()

    def test_clock_failure_after_launch_reaps_encoder(self):
        proc = Mock()
        proc.poll.return_value = None
        proc.wait.return_value = 0
        with patch.object(record.subprocess, 'Popen', return_value=proc), \
                patch.object(record, 'verify_video') as verify, \
                patch.object(record.os, 'fstat', return_value=Mock(st_size=100)), \
                patch.object(record.time, 'clock_gettime', side_effect=[100, OSError('clock unavailable')]):
            with self.assertRaises(OSError):
                record.encode_video('gst', 'probe', 42, 5, 7, lambda: False, lambda: True)
        proc.terminate.assert_called_once()
        proc.wait.assert_called_once_with(timeout=2)
        verify.assert_not_called()

    def test_recording_never_publishes_when_owner_disappears(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / 'Recordings'
            with self.assertRaises(ValueError):
                record.save_video(folder, lambda fd: os.write(fd, b'\x1a\x45\xdf\xa3video'), alive=lambda: False)
            self.assertEqual(list(folder.iterdir()), [])


class RecordingPublicationTests(unittest.TestCase):
    VIDEO = b'\x1a\x45\xdf\xa3video'

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.folder = self.root / 'Recordings'
        self.folder.mkdir()

    def encode(self, fd):
        os.write(fd, self.VIDEO)

    def test_stage_replaced_during_final_owner_check(self):
        for symlink in (False, True):
            with self.subTest(symlink=symlink):
                foreign = self.root / 'foreign'
                foreign.write_bytes(b'foreign')
                staged = None
                moved = self.root / 'moved'
                def alive():
                    nonlocal staged
                    staged = next(self.folder.glob('*.tmp'))
                    staged.rename(moved)
                    if symlink:
                        staged.symlink_to(foreign)
                    else:
                        staged.write_bytes(b'foreign')
                    return True
                with self.assertRaises(ValueError):
                    record.save_video(self.folder, self.encode, alive=alive)
                self.assertEqual(staged.read_bytes(), b'foreign')
                self.assertEqual(moved.read_bytes(), self.VIDEO)
                self.assertEqual(list(self.folder.glob('*.webm')), [])
                staged.unlink()
                moved.unlink()

    def test_folder_replaced_during_final_owner_check(self):
        retired = self.root / 'retired'
        def alive():
            self.folder.rename(retired)
            self.folder.mkdir()
            return True
        with self.assertRaises(ValueError):
            record.save_video(self.folder, self.encode, alive=alive)
        self.assertEqual(list(self.folder.iterdir()), [])
        self.assertEqual(list(retired.iterdir()), [])

    def test_failed_encoder_does_not_unlink_replaced_stage(self):
        staged = None
        def fail(fd):
            nonlocal staged
            self.encode(fd)
            staged = next(self.folder.glob('*.tmp'))
            staged.rename(self.root / 'moved')
            staged.write_bytes(b'foreign')
            raise ValueError('encoding failed')
        with self.assertRaisesRegex(ValueError, 'encoding failed'):
            record.save_video(self.folder, fail)
        self.assertEqual(staged.read_bytes(), b'foreign')

    def test_publication_uses_pinned_descriptor_and_syncs_directory(self):
        sync, link, unlink = os.fsync, os.link, os.unlink
        events = []
        def record_sync(fd):
            events.append('dir-sync' if stat.S_ISDIR(os.fstat(fd).st_mode) else 'file-sync')
            sync(fd)
        def record_link(source, name, **kwargs):
            events.append('link')
            self.assertTrue(source.startswith('/proc/self/fd/'))
            self.assertTrue(kwargs['follow_symlinks'])
            link(source, name, **kwargs)
        def record_unlink(*args, **kwargs):
            events.append('unlink')
            unlink(*args, **kwargs)
        with patch.object(os, 'fsync', side_effect=record_sync), \
                patch.object(os, 'link', side_effect=record_link), \
                patch.object(os, 'unlink', side_effect=record_unlink):
            result = record.save_video(self.folder, self.encode)
        self.assertEqual(events, ['file-sync', 'link', 'unlink', 'dir-sync'])
        self.assertEqual(result.read_bytes(), self.VIDEO)
        self.assertEqual(list(self.folder.iterdir()), [result])

    def test_stage_replacement_at_link_never_publishes_foreign_bytes(self):
        link = os.link
        moved = self.root / 'moved'
        staged = None
        def replace_at_link(source, name, **kwargs):
            nonlocal staged
            staged = next(self.folder.glob('*.tmp'))
            staged.rename(moved)
            staged.write_bytes(b'foreign')
            link(source, name, **kwargs)
        with patch.object(os, 'link', side_effect=replace_at_link), self.assertRaises(ValueError):
            record.save_video(self.folder, self.encode)
        self.assertEqual(staged.read_bytes(), b'foreign')
        self.assertEqual(moved.read_bytes(), self.VIDEO)
        published = list(self.folder.glob('*.webm'))
        self.assertEqual(len(published), 1)
        self.assertEqual(published[0].read_bytes(), self.VIDEO)

    def test_first_recording_syncs_new_parent_links(self):
        folder = self.folder / 'new' / 'nested'
        sync = os.fsync
        synced = []
        def observe(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                synced.append(Path(os.readlink(f'/proc/self/fd/{fd}')))
            sync(fd)
        with patch.object(os, 'fsync', side_effect=observe):
            result = record.save_video(folder, self.encode)
        self.assertEqual(synced, [folder, folder.parent, self.folder])
        self.assertEqual(result.read_bytes(), self.VIDEO)

    def test_directory_sync_failure_preserves_published_video(self):
        sync = os.fsync
        def fail(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError('directory sync failed')
            sync(fd)
        with patch.object(os, 'fsync', side_effect=fail), self.assertRaisesRegex(OSError, 'directory sync failed'):
            record.save_video(self.folder, self.encode)
        results = list(self.folder.iterdir())
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].suffix, '.webm')
        self.assertEqual(results[0].read_bytes(), self.VIDEO)

    def test_directory_replaced_during_sync_does_not_report_success(self):
        sync = os.fsync
        retired = self.root / 'retired'
        def move(fd):
            sync(fd)
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                self.folder.rename(retired)
                self.folder.mkdir()
        with patch.object(os, 'fsync', side_effect=move), self.assertRaises(ValueError):
            record.save_video(self.folder, self.encode)
        self.assertEqual(list(self.folder.iterdir()), [])
        results = list(retired.glob('*.webm'))
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].read_bytes(), self.VIDEO)


class RecordingAdmissionTests(unittest.TestCase):
    def test_prelaunch_revocation_or_stop_never_starts_encoder(self):
        # Use a real shell lifetime pipe. Retire the request during pipeline
        # preparation, before the process launch has been authorized.
        for revoke in (False, True):
            with self.subTest(revoke=revoke), tempfile.TemporaryFile() as output:
                read, write = os.pipe()
                stopped = False
                children = []
                original_pipeline, original_spawn = record.pipeline, subprocess.Popen

                def prepare(*args, **kwargs):
                    nonlocal write, stopped
                    argv = original_pipeline(*args, **kwargs)
                    if revoke:
                        os.close(write)
                        write = None
                    else:
                        stopped = True
                    return argv

                def spawn(*args, **kwargs):
                    child = original_spawn([sys.executable, '-c', 'import time; time.sleep(30)'], **kwargs)
                    children.append(child)
                    return child

                try:
                    with patch.object(record, 'pipeline', side_effect=prepare), \
                            patch.object(record.subprocess, 'Popen', side_effect=spawn) as popen:
                        expected = ValueError if revoke else PortalCancelled
                        with self.assertRaises(expected):
                            record.encode_video('gst', 'probe', 42, read, output.fileno(),
                                                lambda: stopped, lambda: record.shell_alive(read))
                        popen.assert_not_called()
                finally:
                    os.close(read)
                    if write is not None:
                        os.close(write)
                    for child in children:
                        if child.poll() is None:
                            child.kill()
                        child.wait(timeout=3)

    def test_name_preparation_failure_does_not_leak_directory(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / 'Recordings'
            folder.mkdir()
            before = len(os.listdir('/proc/self/fd'))
            original_open = os.open
            opened = []

            def observe(path, *args, **kwargs):
                fd = original_open(path, *args, **kwargs)
                if path == folder:
                    opened.append(fd)
                return fd

            try:
                with patch.object(record.os, 'open', side_effect=observe), \
                        patch.object(record.secrets, 'token_hex', side_effect=OSError('entropy fixture')):
                    for _ in range(10):
                        with self.assertRaises(OSError):
                            record.save_video(folder, lambda fd: self.fail('unexpected encoder'))
                self.assertEqual(len(os.listdir('/proc/self/fd')), before)
                self.assertEqual(list(folder.iterdir()), [])
            finally:
                for fd in set(opened):
                    try:
                        os.close(fd)
                    except OSError:
                        pass


class RecordingRetirementTests(unittest.TestCase):
    def test_inflight_request_cancellation_observes_session_retirement(self):
        for method in ('CreateSession', 'SelectSources', 'Start'):
            for reason in ('session-closed', 'owner-lost', 'connection-closed', 'parent-eof', 'user-stop'):
                with self.subTest(method=method, reason=reason):
                    connection, gio, glib = Mock(), Mock(), Mock()
                    glib.Error = RuntimeError
                    glib.Variant.side_effect = lambda _, value: value
                    glib.MainContext.default.return_value.pending.return_value = False
                    connection.is_closed.return_value = False
                    subscriptions = []
                    connection.signal_subscribe.side_effect = lambda *args: subscriptions.append(args) or len(subscriptions)
                    call = Mock()
                    requests = []
                    stopped = False
                    read, write = os.pipe()
                    try:
                        def parent_alive():
                            return record.shell_alive(read)

                        def request(_conn, _gio, _glib, interface, minimum, action, signature,
                                    prefix, options, parser, cancelled, *, pinned):
                            nonlocal stopped, write
                            requests.append(action)
                            self.assertFalse(cancelled())
                            if action == method:
                                if reason == 'session-closed':
                                    _, _, _, session, _, _, callback, _ = subscriptions[0]
                                    callback(connection, ':1.7', session, record.SESSION, 'Closed', None, None)
                                elif reason == 'owner-lost':
                                    callback = subscriptions[1][6]
                                    callback(connection, record.BUS, record.BUS_PATH, record.BUS, 'NameOwnerChanged',
                                             Mock(unpack=lambda: (record.PORTAL, ':1.7', ':1.8')), None)
                                elif reason == 'connection-closed':
                                    connection.is_closed.return_value = True
                                elif reason == 'parent-eof':
                                    os.close(write)
                                    write = None
                                else:
                                    stopped = True
                                # The real request_portal poll and final guard call
                                # this predicate. If false, the request stays live.
                                self.assertTrue(cancelled(), 'retired request still eligible to wait')
                                raise record.PortalCancelled()
                            if action == 'CreateSession':
                                return {'session_handle': subscriptions[0][3]}
                            if action == 'SelectSources':
                                return {}
                            self.fail('unexpected Start')

                        with patch.object(record, 'probe_interface', return_value=(':1.7', ':1.42')), \
                                patch.object(record, 'dbus_call', return_value=call), \
                                patch.object(record, 'request_portal', side_effect=request), \
                                patch.object(record, 'save_video') as save:
                            with self.assertRaises(record.PortalCancelled):
                                record.record_session(connection, gio, glib, 'gst', 'probe', lambda: stopped,
                                                      parent_alive=parent_alive)
                            save.assert_not_called()
                            connection.call_with_unix_fd_list_sync.assert_not_called()
                        self.assertEqual(requests[-1], method)
                        self.assertEqual(connection.signal_unsubscribe.call_count, 2)
                        self.assertEqual(call.call_args.args[2:4], (record.SESSION, 'Close'))
                    finally:
                        os.close(read)
                        if write is not None:
                            os.close(write)

    def test_retirement_during_final_portal_probe_prevents_remote_dispatch(self):
        for reason in ('session-closed', 'connection-closed', 'user-stop'):
            with self.subTest(reason=reason):
                connection, gio, glib = Mock(), Mock(), Mock()
                glib.Error = RuntimeError
                glib.Variant.side_effect = lambda _, value: value
                glib.MainContext.default.return_value.pending.return_value = False
                connection.is_closed.return_value = False
                subscriptions = []
                connection.signal_subscribe.side_effect = lambda *args: subscriptions.append(args) or len(subscriptions)
                stopped = False
                probes = 0
                call = Mock()

                def probe(*args):
                    nonlocal stopped, probes
                    probes += 1
                    if probes == 2:
                        if reason == 'session-closed':
                            _, _, _, session, _, _, callback, _ = subscriptions[0]
                            callback(connection, ':1.7', session, record.SESSION, 'Closed', None, None)
                        elif reason == 'connection-closed':
                            connection.is_closed.return_value = True
                        else:
                            stopped = True
                    return (':1.7', ':1.42')

                def request(_conn, _gio, _glib, interface, minimum, action, signature,
                            prefix, options, parser, cancelled, *, pinned):
                    if action == 'CreateSession':
                        return {'session_handle': subscriptions[0][3]}
                    if action == 'SelectSources':
                        return {}
                    return parser((0, {'streams': [(42, {})]}))

                connection.call_with_unix_fd_list_sync.side_effect = AssertionError('retired remote dispatched')
                with patch.object(record, 'probe_interface', side_effect=probe), \
                        patch.object(record, 'dbus_call', return_value=call), \
                        patch.object(record, 'request_portal', side_effect=request), \
                        patch.object(record, 'save_video') as save:
                    with self.assertRaises(ValueError):
                        record.record_session(connection, gio, glib, 'gst', 'probe', lambda: stopped)
                    connection.call_with_unix_fd_list_sync.assert_not_called()
                    save.assert_not_called()
                self.assertEqual(connection.signal_unsubscribe.call_count, 2)
                self.assertEqual(call.call_args.args[2:4], (record.SESSION, 'Close'))

    def test_retirement_during_post_remote_probe_closes_descriptor(self):
        for reason in ('session-closed', 'connection-closed', 'user-stop'):
            with self.subTest(reason=reason):
                connection, gio, glib = Mock(), Mock(), Mock()
                glib.Error = RuntimeError
                glib.Variant.side_effect = lambda _, value: value
                glib.MainContext.default.return_value.pending.return_value = False
                connection.is_closed.return_value = False
                subscriptions = []
                connection.signal_subscribe.side_effect = lambda *args: subscriptions.append(args) or len(subscriptions)
                stopped = False
                probes = 0
                call = Mock()
                progress = Mock()
                read, write = os.pipe()
                descriptors = Mock()
                descriptors.get_length.return_value = 1
                descriptors.get.return_value = read
                connection.call_with_unix_fd_list_sync.return_value = (Mock(unpack=lambda: (0,)), descriptors)
                try:
                    def probe(*args):
                        nonlocal stopped, probes
                        probes += 1
                        if probes == 3:
                            if reason == 'session-closed':
                                _, _, _, session, _, _, callback, _ = subscriptions[0]
                                callback(connection, ':1.7', session, record.SESSION, 'Closed', None, None)
                            elif reason == 'connection-closed':
                                connection.is_closed.return_value = True
                            else:
                                stopped = True
                        return (':1.7', ':1.42')

                    def request(_conn, _gio, _glib, interface, minimum, action, signature,
                                prefix, options, parser, cancelled, *, pinned):
                        if action == 'CreateSession':
                            return {'session_handle': subscriptions[0][3]}
                        if action == 'SelectSources':
                            return {}
                        return parser((0, {'streams': [(42, {})]}))

                    with patch.object(record, 'probe_interface', side_effect=probe), \
                            patch.object(record, 'dbus_call', return_value=call), \
                            patch.object(record, 'request_portal', side_effect=request), \
                            patch.object(record, 'save_video', side_effect=AssertionError('retired save dispatched')) as save:
                        with self.assertRaises(ValueError):
                            record.record_session(connection, gio, glib, 'gst', 'probe', lambda: stopped,
                                                  progress=progress)
                        progress.assert_not_called()
                        save.assert_not_called()
                    with self.assertRaises(OSError):
                        os.fstat(read)
                    self.assertEqual(connection.signal_unsubscribe.call_count, 2)
                    self.assertEqual(call.call_args.args[2:4], (record.SESSION, 'Close'))
                finally:
                    os.close(write)
                    try:
                        os.close(read)
                    except OSError:
                        pass



def webm_bytes(payload=b'cluster', *, finalized=True):
    """Minimal EBML header plus a Segment with known or "unknown" size."""
    header = b'\x1a\x45\xdf\xa3' + bytes([0x80 | 4]) + b'webm'
    size = (b'\x01' + len(payload).to_bytes(7, 'big')) if finalized else b'\x01' + b'\xff' * 7
    return header + b'\x18\x53\x80\x67' + size + payload


FAKE_ENCODER = r"""
import os, signal, sys, time
fd, live, final, mode = int(sys.argv[1]), bytes.fromhex(sys.argv[2]), bytes.fromhex(sys.argv[3]), sys.argv[4]
def finish(*_):
    if mode == 'finalize':
        os.ftruncate(fd, 0)
        os.pwrite(fd, final, 0)
    sys.exit(3 if mode == 'crash' else 0)
signal.signal(signal.SIGINT, signal.SIG_IGN if mode == 'ignore' else finish)
os.pwrite(fd, live, 0)
while True:
    time.sleep(0.02)
"""


class RecordingOptionTests(unittest.TestCase):
    def test_defaults_keep_single_monitor_without_audio(self):
        self.assertEqual(record.parse_options([]), {'shell': False, 'plan': False, 'json': False, 'audio': 'none',
                                                    'multiple': False, 'types': 1})
        self.assertEqual(record.parse_options(['--shell'])['audio'], 'none')

    def test_explicit_audio_sources_and_selection(self):
        options = record.parse_options(['--audio', 'both', '--multiple', '--types', 'monitor,window'])
        self.assertEqual((options['audio'], options['multiple'], options['types']), ('both', True, 3))
        self.assertEqual(record.parse_options(['--types', 'window'])['types'], 2)
        self.assertTrue(record.parse_options(['--plan', '--json'])['json'])

    def test_rejects_ambiguous_or_unknown_options(self):
        for argv in (['--json'], ['--plan', '--audio', 'mic'], ['--shell', '--plan'], ['--audio'],
                     ['--audio', 'loud'], ['--types', 'virtual'], ['--types', 'monitor,monitor'],
                     ['--types', ''], ['--multiple', '--multiple'], ['--audio', 'mic', '--audio', 'none'],
                     ['extra']):
            with self.subTest(argv=argv), self.assertRaises(ValueError):
                record.parse_options(argv)


class RecordingStreamTests(unittest.TestCase):
    def test_multiple_streams_only_when_allowed(self):
        response = (0, {'streams': [(42, {'size': (1920, 1080)}), (43, {'size': (800, 600)})]})
        self.assertEqual(record.stream_list(response, 4), [(42, (1920, 1080)), (43, (800, 600))])
        with self.assertRaises(ValueError):
            record.stream_list(response)
        with self.assertRaises(ValueError):
            record.stream_node(response)
        with self.assertRaises(ValueError):
            record.stream_list((0, {'streams': [(42, {}), (42, {})]}), 4)
        with self.assertRaises(ValueError):
            record.stream_list((0, {'streams': [(n, {}) for n in range(1, 6)]}), record.MAX_STREAMS)

    def test_invalid_sizes_are_unknown_not_trusted(self):
        for size in (None, (0, 10), (10,), (True, 10), (10, record.MAX_DIMENSION + 1), '1920x1080'):
            with self.subTest(size=size):
                self.assertEqual(record.stream_list((0, {'streams': [(7, {'size': size})]})), [(7, None)])

    def test_canvas_places_streams_side_by_side(self):
        self.assertEqual(record.canvas_layout([(42, (1920, 1080)), (43, (800, 600))]),
                         ((42, 0, 1920, 1080), (43, 1920, 800, 600)))
        with self.assertRaises(ValueError):
            record.canvas_layout([(42, (1920, 1080)), (43, None)])
        with self.assertRaises(ValueError):
            record.canvas_layout([(42, (10000, 100)), (43, (10000, 100))])

    def test_video_bitrate_scales_with_resolution_within_bounds(self):
        self.assertEqual(record.video_bitrate([(1920, 1080)]), 3110400)
        self.assertEqual(record.video_bitrate([(320, 200)]), record.MIN_VIDEO_BITRATE)
        self.assertEqual(record.video_bitrate([(3840, 2160), (3840, 2160)]), record.MAX_VIDEO_BITRATE)
        self.assertEqual(record.video_bitrate([None]), record.FALLBACK_VIDEO_BITRATE)

    def test_window_or_multiple_selection_uses_fixed_canvas(self):
        for types, multiple, streams, canvas in (
                (1, False, [(42, {'size': (1920, 1080)})], False),
                (2, False, [(42, {'size': (640, 480)})], True),
                (2, False, [(42, {})], False),
                (1, True, [(42, {'size': (1920, 1080)}), (43, {'size': (1280, 1024)})], True)):
            with self.subTest(types=types, multiple=multiple, streams=len(streams)):
                connection, gio, glib = Mock(), Mock(), Mock()
                glib.Error = OSError
                glib.Variant.side_effect = lambda signature, value: value
                glib.MainContext.default.return_value.pending.return_value = False
                connection.is_closed.return_value = False
                remote, write_end = os.pipe()
                self.addCleanup(os.close, write_end)
                descriptors = Mock()
                descriptors.get_length.return_value = 1
                descriptors.get.return_value = remote
                value = Mock()
                value.unpack.return_value = (0,)
                connection.call_with_unix_fd_list_sync.return_value = (value, descriptors)
                selected = []

                def request(_conn, _gio, _glib, interface, minimum, method, signature,
                            prefix, options, parser, cancelled, *, pinned):
                    if method == 'CreateSession':
                        return {'session_handle': record.DESKTOP + '/session/1_42/' + options['session_handle_token']}
                    if method == 'SelectSources':
                        selected.append(options)
                        return {}
                    return parser((0, {'streams': streams}))

                encoded = []
                with patch.object(record, 'probe_interface', return_value=(':1.7', ':1.42')), \
                        patch.object(record, 'dbus_call', return_value=Mock(return_value=(3,))), \
                        patch.object(record, 'request_portal', side_effect=request), \
                        patch.object(record, 'encode_video', side_effect=lambda *a, **k: encoded.append((a, k))), \
                        patch.object(record, 'save_video', side_effect=lambda folder, encode, **_: encode(9)):
                    record.record_session(connection, gio, glib, 'gst', 'probe', lambda: False,
                                          audio=('mic.source',), types=types, multiple=multiple)
                self.assertEqual(selected, [{'types': types, 'multiple': multiple}])
                node = encoded[0][0][2]
                self.assertEqual(isinstance(node, tuple), canvas)
                self.assertEqual(encoded[0][1]['audio'], ('mic.source',))
                self.assertIs(encoded[0][1]['space'], record._fd_free_bytes)

    def test_unsupported_source_type_fails_before_selection(self):
        connection, gio, glib = Mock(), Mock(), Mock()
        glib.Error = OSError
        glib.Variant.side_effect = lambda signature, value: value
        glib.MainContext.default.return_value.pending.return_value = False
        connection.is_closed.return_value = False
        methods = []

        def request(_conn, _gio, _glib, interface, minimum, method, signature,
                    prefix, options, parser, cancelled, *, pinned):
            methods.append(method)
            return {'session_handle': record.DESKTOP + '/session/1_42/' + options['session_handle_token']}

        call = Mock(return_value=(1,))
        with patch.object(record, 'probe_interface', return_value=(':1.7', ':1.42')), \
                patch.object(record, 'dbus_call', return_value=call), \
                patch.object(record, 'request_portal', side_effect=request):
            with self.assertRaises(record.SourceTypeUnsupported):
                record.record_session(connection, gio, glib, 'gst', 'probe', lambda: False, types=3)
        self.assertEqual(methods, ['CreateSession'])
        self.assertEqual(call.call_args.args[2:4], (record.SESSION, 'Close'))


class RecordingPipelineTests(unittest.TestCase):
    def test_default_pipeline_stays_silent_with_explicit_bitrate(self):
        args = record.pipeline('gst', 42, 5, 7, bitrate=3110400)
        self.assertIn('target-bitrate=3110400', args)
        for element in ('pulsesrc', 'audiomixer', 'opusenc', 'autoaudiosrc', 'compositor'):
            self.assertNotIn(element, args)
        self.assertEqual(args[-2:], ['filesink', 'location=/proc/self/fd/7'])

    def test_single_audio_source_feeds_muxer(self):
        args = record.pipeline('gst', 42, 5, 7, audio=('alsa_input.pci-0000_00_1f.3.analog-stereo',))
        self.assertIn('device=alsa_input.pci-0000_00_1f.3.analog-stereo', args)
        self.assertEqual(args.count('pulsesrc'), 1)
        self.assertIn('opusenc', args)
        self.assertIn('mux.', args)
        self.assertIn('webmmux', args)
        self.assertNotIn('audiomixer', args)

    def test_both_sources_mix_into_one_track(self):
        args = record.pipeline('gst', 42, 5, 7, audio=('mic', 'alsa_output.usb-1.monitor'))
        self.assertEqual(args.count('pulsesrc'), 2)
        self.assertEqual(args.count('opusenc'), 1)
        self.assertEqual(args.count('amix.'), 2)
        self.assertIn('device=alsa_output.usb-1.monitor', args)

    def test_device_names_cannot_inject_pipeline_syntax(self):
        for device in ('mic ! filesink location=/tmp/x', 'a b', '', 'x"y', '!', 'dev,ice', '-flag'):
            with self.subTest(device=device), self.assertRaises(ValueError):
                record.pipeline('gst', 42, 5, 7, audio=(device,))
        with self.assertRaises(ValueError):
            record.pipeline('gst', 42, 5, 7, audio=('a', 'b', 'c'))

    def test_canvas_pipeline_shares_portal_descriptor(self):
        args = record.pipeline('gst', ((42, 0, 1920, 1080), (43, 1920, 800, 600)), 5, 7)
        self.assertEqual(args[3], 'compositor')
        self.assertIn('sink_1::xpos=1920', args)
        self.assertIn('video/x-raw,width=2720,height=1080,framerate=30/1', args)
        self.assertEqual(args.count('fd=5'), 2)
        self.assertEqual([a for a in args if a.startswith('path=')], ['path=42', 'path=43'])
        self.assertIn('canvas.sink_1', args)
        with self.assertRaises(ValueError):
            record.pipeline('gst', tuple((n, 0, 10, 10) for n in range(1, 6)), 5, 7)


class RecordingAudioDiscoveryTests(unittest.TestCase):
    SOURCE = """id 52, type PipeWire:Interface:Node
    alsa.card = "0"
  * media.class = "Audio/Source"
  * node.description = "Built-in Audio Analog Stereo"
  * node.name = "alsa_input.pci-0000_00_1f.3.analog-stereo"
    object.serial = "52"
"""
    SINK = """id 48, type PipeWire:Interface:Node
  * media.class = "Audio/Sink"
  * node.description = "USB Speakers\x07"
  * node.name = "alsa_output.usb-Speakers-00.analog-stereo"
"""

    def test_default_devices_map_to_capture_names(self):
        self.assertEqual(record.audio_device(record.parse_inspect(self.SOURCE), 'mic'),
                         {'device': 'alsa_input.pci-0000_00_1f.3.analog-stereo',
                          'label': 'Built-in Audio Analog Stereo'})
        self.assertEqual(record.audio_device(record.parse_inspect(self.SINK), 'system'),
                         {'device': 'alsa_output.usb-Speakers-00.analog-stereo.monitor', 'label': 'USB Speakers'})
        self.assertIsNone(record.audio_device(record.parse_inspect(self.SINK), 'mic'))
        self.assertIsNone(record.audio_device(record.parse_inspect(self.SOURCE), 'system'))
        self.assertIsNone(record.audio_device({'media.class': 'Audio/Source', 'node.name': 'bad name'}, 'mic'))
        self.assertIsNone(record.audio_device({}, 'mic'))

    def inventory(self, *, tools=('wpctl', 'gst-inspect-1.0'), missing=(), outputs=None, pulse=True):
        outputs = {'@DEFAULT_AUDIO_SOURCE@': self.SOURCE, '@DEFAULT_AUDIO_SINK@': self.SINK} if outputs is None else outputs

        def run(argv):
            if argv[1] == '--exists':
                return None if argv[2] in missing else ''
            return outputs.get(argv[2])

        with tempfile.TemporaryDirectory() as runtime:
            environ = {'XDG_RUNTIME_DIR': runtime}
            if pulse:
                (Path(runtime) / 'pulse').mkdir()
                server = socket.socket(socket.AF_UNIX)
                self.addCleanup(server.close)
                server.bind(str(Path(runtime) / 'pulse' / 'native'))
            return record.audio_inventory(lambda name: f'/usr/bin/{name}' if name in tools else None, run, environ)

    def test_inventory_reports_every_choice_when_both_defaults_exist(self):
        result = self.inventory()
        self.assertTrue(result['available'])
        self.assertEqual(result['choices'], ['none', 'mic', 'system', 'both'])
        self.assertEqual(record.audio_devices('both', result),
                         ('alsa_input.pci-0000_00_1f.3.analog-stereo',
                          'alsa_output.usb-Speakers-00.analog-stereo.monitor'))
        self.assertEqual(record.audio_devices('none', result), ())

    def test_inventory_is_honest_when_audio_cannot_be_checked(self):
        for kwargs, reason in (({'tools': ('gst-inspect-1.0',)}, 'wpctl-missing'),
                               ({'tools': ('wpctl',)}, 'gstreamer-audio-missing'),
                               ({'missing': ('opusenc',)}, 'gstreamer-audio-missing'),
                               ({'pulse': False}, 'pulse-compat-missing'),
                               ({'outputs': {}}, 'no-default-device')):
            with self.subTest(reason=reason):
                result = self.inventory(**kwargs)
                self.assertFalse(result['available'])
                self.assertEqual(result['reason'], reason)
                self.assertEqual(result['choices'], ['none'])
                with self.assertRaises(record.AudioUnavailable):
                    record.audio_devices('mic', result)

    def test_partial_inventory_offers_only_present_sources(self):
        result = self.inventory(outputs={'@DEFAULT_AUDIO_SOURCE@': self.SOURCE})
        self.assertEqual(result['choices'], ['none', 'mic'])
        with self.assertRaises(record.AudioUnavailable):
            record.audio_devices('system', result)
        result = self.inventory(missing=('audiomixer',))
        self.assertEqual(result['choices'], ['none', 'mic', 'system'])

    def test_plan_reports_choices_space_and_unknown_resolution(self):
        inventory = self.inventory()
        with tempfile.TemporaryDirectory() as root, \
                patch.object(record, 'free_bytes', return_value=record.SPACE_RESERVE_BYTES + 100 * 1024 * 1024):
            plan = record.recording_plan(inventory, Path(root) / 'Videos' / 'Recordings', ['monitor', 'window'])
        self.assertIsNone(plan['resolution'])
        self.assertEqual(plan['audio']['choices'], ['none', 'mic', 'system', 'both'])
        self.assertEqual(plan['audio']['default'], 'none')
        self.assertEqual(plan['audio']['mic'], 'Built-in Audio Analog Stereo')
        self.assertEqual(set(plan['estimatedSeconds']), {'none', 'mic', 'system', 'both'})
        self.assertGreater(plan['estimatedSeconds']['none'], plan['estimatedSeconds']['both'])
        text = record.plan_text(plan)
        self.assertIn('마이크 - Built-in Audio Analog Stereo', text)
        self.assertIn('화면, 창', text)
        unknown = record.plan_text(record.recording_plan(self.inventory(tools=()), Path('/nonexistent/x'), None))
        self.assertIn('음원 확인 불가', unknown)


class RecordingSpaceTests(unittest.TestCase):
    def test_estimate_is_bounded_by_limits_and_reserve(self):
        self.assertIsNone(record.estimate_seconds(None, 4_000_000))
        self.assertEqual(record.estimate_seconds(record.SPACE_RESERVE_BYTES, 4_000_000), 0)
        self.assertEqual(record.estimate_seconds(10**15, 4_000_000), record.MAX_SECONDS)
        free = record.SPACE_RESERVE_BYTES + 125_000_000
        self.assertEqual(record.estimate_seconds(free, 4_000_000), int(125_000_000 * 8 / (4_000_000 * 1.25)))

    def test_free_space_uses_nearest_existing_ancestor(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(record.free_bytes(Path(root) / 'missing' / 'Recordings'), record.free_bytes(root))
            self.assertIsNotNone(record.free_bytes(root))

    def test_low_space_stops_and_finalizes(self):
        proc = Mock()
        proc.poll.return_value = None
        proc.wait.return_value = 0
        progress = Mock()
        with patch.object(record.subprocess, 'Popen', return_value=proc), \
                patch.object(record, 'verify_video') as verify, \
                patch.object(record.os, 'fstat', return_value=Mock(st_size=100)):
            record.encode_video('gst', 'probe', 42, 5, 7, lambda: False, lambda: True, progress=progress,
                                audio=('mic',), space=lambda fd: record.SPACE_STOP_BYTES - 1)
        self.assertEqual(progress.call_args.kwargs, {'reason': 'space-limit'})
        proc.send_signal.assert_called_once_with(record.signal.SIGINT)
        verify.assert_called_once_with('probe', 7, audio=True)


class RecordingFinalizationTests(unittest.TestCase):
    def test_container_must_be_closed_by_the_muxer(self):
        data = webm_bytes()
        self.assertTrue(record.container_finalized(data, len(data)))
        live = webm_bytes(finalized=False)
        self.assertFalse(record.container_finalized(live, len(live)))
        self.assertFalse(record.container_finalized(data[:-2], len(data) - 2))
        self.assertFalse(record.container_finalized(data, len(data) + 5))
        self.assertFalse(record.container_finalized(b'\x1a\x45\xdf\xa3', 4))
        self.assertFalse(record.container_finalized(b'', 0))
        self.assertFalse(record.container_finalized(b'\x00' * 32, 32))

    def test_unfinalized_file_is_rejected_before_probing(self):
        with tempfile.TemporaryFile() as output:
            output.write(webm_bytes(finalized=False))
            output.flush()
            with patch.object(record.subprocess, 'run') as run, self.assertRaisesRegex(ValueError, 'not finalized'):
                record.verify_video('probe', output.fileno())
            run.assert_not_called()

    def test_requested_audio_track_must_contain_packets(self):
        with tempfile.TemporaryFile() as output:
            output.write(webm_bytes())
            output.flush()
            with patch.object(record, '_first_packet', side_effect=lambda probe, fd, selector: selector == 'v:0'):
                record.verify_video('probe', output.fileno())
                with self.assertRaisesRegex(ValueError, 'audio'):
                    record.verify_video('probe', output.fileno(), audio=True)

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'ffmpeg and ffprobe required')
    def test_real_webm_finalization_and_tracks(self):
        with tempfile.TemporaryDirectory() as root:
            final, live = Path(root) / 'final.webm', Path(root) / 'live.webm'
            try:
                subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc=size=64x48:rate=30',
                                '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000', '-t', '0.5',
                                '-c:v', 'libvpx', '-c:a', 'libopus', '-f', 'webm', str(final)],
                               check=True, timeout=60, stdin=subprocess.DEVNULL)
                # Non-seekable output: the muxer cannot rewrite the Segment size.
                with live.open('wb') as sink:
                    encoder = subprocess.Popen(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i',
                                                'testsrc=size=64x48:rate=30', '-t', '0.5', '-c:v', 'libvpx',
                                                '-f', 'webm', 'pipe:1'], stdout=subprocess.PIPE,
                                               stdin=subprocess.DEVNULL)
                    sink.write(encoder.stdout.read())
                    encoder.stdout.close()
                    self.assertEqual(encoder.wait(timeout=60), 0)
            except (OSError, subprocess.SubprocessError) as error:
                self.skipTest(f'ffmpeg cannot encode VP8/Opus WebM: {error}')
            probe = shutil.which('ffprobe')
            with final.open('rb') as handle:
                record.verify_video(probe, handle.fileno(), audio=True)
            with live.open('rb') as handle, self.assertRaisesRegex(ValueError, 'not finalized'):
                record.verify_video(probe, handle.fileno())


class RecordingFinalizeReportTests(unittest.TestCase):
    """The shell is told which stop check failed, not only that saving failed."""

    def test_verify_names_the_failed_check(self):
        with tempfile.TemporaryFile() as output:
            output.write(webm_bytes(finalized=False))
            output.flush()
            with self.assertRaises(record.FinalizeFailed) as caught:
                record.verify_video('probe', output.fileno())
            self.assertEqual(caught.exception.reason, 'container')
        with tempfile.TemporaryFile() as output:
            output.write(webm_bytes())
            output.flush()
            with patch.object(record, '_first_packet', return_value=False), \
                    self.assertRaises(record.FinalizeFailed) as caught:
                record.verify_video('probe', output.fileno())
            self.assertEqual(caught.exception.reason, 'video')
            with patch.object(record, '_first_packet', side_effect=lambda probe, fd, selector: selector == 'v:0'), \
                    self.assertRaises(record.FinalizeFailed) as caught:
                record.verify_video('probe', output.fileno(), audio=True)
            self.assertEqual(caught.exception.reason, 'audio')
        self.assertTrue(set(record.FINALIZE_MESSAGES) >= {'encoder', 'container', 'video', 'audio'})

    def run_shell(self, failure, argv=('--shell',), inventory=None):
        printed = []
        with patch.dict(os.environ, {'WAYLAND_DISPLAY': 'wayland-test'}), \
                patch.object(record.sys, 'argv', ['portal_record.py', *argv]), \
                patch.object(record.stat, 'S_ISFIFO', return_value=True), \
                patch.object(record.shutil, 'which', side_effect=lambda name: '/usr/bin/' + name), \
                patch.object(record, 'audio_inventory', return_value=inventory or {'choices': ['none']}), \
                patch.object(record, 'free_bytes', return_value=None), \
                patch.object(record, 'recording_folder', return_value=Path('/nonexistent/Recordings')), \
                patch.object(record, 'recording_lease', return_value=nullcontext()), \
                patch.object(record.signal, 'signal'), \
                patch.object(record, 'with_portal', side_effect=failure), \
                patch('builtins.print', side_effect=lambda *args, **kwargs: printed.append(args[0])):
            code = record.main()
        return code, [json.loads(line) for line in printed]

    def test_shell_reports_finalization_reason(self):
        for reason in ('encoder', 'container', 'video', 'audio'):
            with self.subTest(reason=reason):
                code, lines = self.run_shell(record.FinalizeFailed(reason, 'x'))
                self.assertEqual(code, 1)
                self.assertEqual(lines[0], {'phase': 'selecting'})
                self.assertEqual(lines[-1], {'phase': 'error', 'reason': 'finalize-' + reason,
                                             'message': record.FINALIZE_MESSAGES[reason]})
        code, lines = self.run_shell(ValueError('other'))
        self.assertEqual(lines[-1]['phase'], 'error')
        self.assertNotIn('reason', lines[-1])

    def test_shell_names_an_unavailable_sound_without_cli_advice(self):
        code, lines = self.run_shell(AssertionError('portal must not open'), ('--shell', '--audio', 'mic'))
        self.assertEqual(code, 1)
        self.assertEqual(lines, [{'phase': 'error', 'reason': 'audio-unavailable',
                                  'message': '선택한 음원(마이크)을 지금 확인할 수 없습니다. 소리 설정을 확인하거나 소리 없이 녹화하세요.'}])
        self.assertNotIn('--plan', lines[0]['message'])


class RecordingInterruptTests(unittest.TestCase):
    """A real child receives SIGINT; only a muxer-closed file is published."""

    def run_encoder(self, mode):
        children = []
        original = subprocess.Popen
        live, final = webm_bytes(finalized=False), webm_bytes(b'cluster+cues')

        def spawn(argv, **kwargs):
            child = original(argv, **kwargs)
            children.append(child)
            return child

        def argv(_executable, _node, _remote, output_fd, **_):
            return [sys.executable, '-c', FAKE_ENCODER, str(output_fd), live.hex(), final.hex(), mode]

        remote, write_end = os.pipe()
        self.addCleanup(os.close, remote)
        self.addCleanup(os.close, write_end)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        folder = Path(temporary.name) / 'Recordings'
        progress = Mock()
        try:
            with patch.object(record, 'pipeline', side_effect=argv), \
                    patch.object(record.subprocess, 'Popen', side_effect=spawn), \
                    patch.object(record, 'FINALIZE_SECONDS', 2), \
                    patch.object(record, '_first_packet', return_value=True):
                def encode(fd):
                    # Stop only once the child has written, so its SIGINT handler is installed.
                    record.encode_video('gst', 'probe', 42, remote, fd,
                                        lambda: os.fstat(fd).st_size > 4, lambda: True, progress=progress)
                try:
                    result = record.save_video(folder, encode)
                except (ValueError, subprocess.SubprocessError) as error:
                    result = error
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=5)
        self.assertEqual(len(children), 1)
        self.assertIsNotNone(children[0].returncode)
        return result, folder, final

    def test_interrupt_finalizes_container_before_publication(self):
        result, folder, final = self.run_encoder('finalize')
        self.assertIsInstance(result, Path)
        self.assertEqual(result.read_bytes(), final)
        self.assertEqual(list(folder.iterdir()), [result])

    def test_encoder_exit_without_closing_container_publishes_nothing(self):
        result, folder, _ = self.run_encoder('abandon')
        self.assertIsInstance(result, ValueError)
        self.assertEqual(result.reason, 'container')
        self.assertEqual(list(folder.iterdir()), [])

    def test_encoder_failure_on_stop_is_reported_as_encoder(self):
        result, folder, _ = self.run_encoder('crash')
        self.assertIsInstance(result, record.FinalizeFailed)
        self.assertEqual(result.reason, 'encoder')
        self.assertEqual(list(folder.iterdir()), [])

    def test_encoder_ignoring_interrupt_is_reaped_and_publishes_nothing(self):
        result, folder, _ = self.run_encoder('ignore')
        self.assertIsInstance(result, subprocess.TimeoutExpired)
        self.assertEqual(list(folder.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
