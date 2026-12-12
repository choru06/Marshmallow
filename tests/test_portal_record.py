# SPDX-License-Identifier: MIT
"""Recording lifecycle contracts with no live display or microphone access."""
import os
from pathlib import Path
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
            verify.assert_called_once_with('probe', 7)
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
                verify.assert_called_once_with('probe', 7)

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
        verify.assert_called_once_with('probe', 7)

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

                def prepare(*args):
                    nonlocal write, stopped
                    argv = original_pipeline(*args)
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


if __name__ == '__main__':
    unittest.main()
