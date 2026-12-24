"""Personal file backup: snapshots, missing targets, restore comparison and timer files."""
import contextlib
import datetime
import errno
import io
import json
import os
from pathlib import Path
import sys
import subprocess
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'companion-shell/standalone'))
import file_backup as fb

UTC = datetime.timezone.utc


def at(day, hour=3, second=0):
    return datetime.datetime(2026, 12, day, hour, 0, second, tzinfo=UTC)


class FileBackupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.paths = fb.Paths(self.root / 'config', self.root / 'state')
        self.docs = self.root / 'home/Documents'
        self.pics = self.root / 'home/Pictures'
        self.docs.mkdir(parents=True)
        self.pics.mkdir(parents=True)
        (self.docs / 'a.txt').write_text('alpha')
        (self.docs / 'sub').mkdir()
        (self.docs / 'sub/b.txt').write_text('beta')
        (self.pics / 'p.raw').write_bytes(b'\x00' * 4096)
        self.secret = self.root / 'outside.txt'
        self.secret.write_text('not part of the backup')
        os.symlink(self.secret, self.docs / 'link.txt')
        os.symlink(self.root, self.docs / 'loop')
        os.mkfifo(self.docs / 'pipe')
        self.disk = self.root / 'media/disk'
        self.disk.mkdir(parents=True)

    def configure(self, **extra):
        options = dict(sources=[str(self.docs), str(self.pics)], target=str(self.disk), schedule='daily', keep=3)
        options.update(extra)
        return fb.configure(self.paths, **options)

    def snapshots_dir(self):
        return self.disk / fb.REPO / fb.SNAPSHOTS

    def copy_of(self, snapshot, source, rel):
        return self.snapshots_dir() / snapshot / fb.source_key(str(source)) / rel

    def test_repository_lock_survives_lock_file_replacement(self):
        repo = os.open(self.disk, fb.DIR_FLAGS)
        try:
            with fb._repo_lock(repo):
                os.unlink('.lock', dir_fd=repo)
                with self.assertRaisesRegex(fb.BackupError, 'another backup or restore'):
                    with fb._repo_lock(repo):
                        self.fail('entered a locked repository')
            with fb._repo_lock(repo):
                pass
        finally:
            os.close(repo)

    def test_repository_lock_respects_legacy_holder(self):
        repo = os.open(self.disk, fb.DIR_FLAGS)
        try:
            fd = os.open('.lock', os.O_RDWR | os.O_CREAT, 0o600, dir_fd=repo)
            try:
                fb.fcntl.flock(fd, fb.fcntl.LOCK_EX | fb.fcntl.LOCK_NB)
                with self.assertRaisesRegex(fb.BackupError, 'another backup or restore'):
                    with fb._repo_lock(repo):
                        self.fail('entered a legacy-locked repository')
            finally:
                os.close(fd)
            with fb._repo_lock(repo):
                pass
        finally:
            os.close(repo)

    # -- configuration -----------------------------------------------------

    def test_configuration_is_private_atomic_and_validated(self):
        config = self.configure()
        self.assertEqual(config['schedule'], 'daily')
        self.assertEqual(self.paths.config.stat().st_mode & 0o777, 0o600)
        self.assertEqual(sorted(os.listdir(self.paths.config.parent)), [fb.CONFIG_NAME])
        self.assertEqual(fb.load_config(self.paths), config)
        with self.assertRaisesRegex(fb.BackupError, 'inside a backed-up folder'):
            self.configure(target=str(self.docs / 'backups'))
        with self.assertRaisesRegex(fb.BackupError, 'inside the target'):
            self.configure(target=str(self.root / 'home'))
        os.symlink(self.docs, self.root / 'docs-link')
        with self.assertRaisesRegex(fb.BackupError, 'inside a backed-up folder'):
            self.configure(target=str(self.root / 'docs-link/inner'))
        with self.assertRaisesRegex(fb.BackupError, 'symbolic link'):
            self.configure(sources=[str(self.root / 'docs-link')])
        with self.assertRaisesRegex(fb.BackupError, 'contain each other'):
            self.configure(sources=[str(self.docs), str(self.docs / 'sub')])
        with self.assertRaisesRegex(fb.BackupError, 'absolute'):
            self.configure(target='relative/disk')
        self.assertEqual(fb.load_config(self.paths), config)

    def test_changing_target_forgets_the_old_disk_identity(self):
        self.configure()
        fb.run_backup(self.paths, now=at(1))
        self.assertIsNotNone(fb.load_config(self.paths)['targetId'])
        other = self.root / 'media/other'
        other.mkdir()
        config = fb.configure(self.paths, target=str(other))
        self.assertIsNone(config['targetId'])

    def test_scope_matches_native_utf8_vector(self):
        config = dict(fb.default_config(), target='/media/외장 디스크',
                      targetId='a' * 32, sources=['/한글', '/a'])
        self.assertEqual(fb._scope(config), 'ef1733a7f986c69aa6b8322820f1524eda7a24b8d40aad27bdb43a04c1cab373')

    def test_scope_changes_do_not_claim_coverage_or_modify_history(self):
        self.configure()
        old = fb.run_backup(self.paths, now=at(1))[1]['snapshot']
        original = fb.load_config(self.paths)
        record = self.paths.state.read_bytes()
        other = self.root / '다른 디스크'
        other.mkdir()
        extra = self.root / '새 폴더'
        extra.mkdir()
        for change in (dict(add=[str(extra)]), dict(remove=[str(self.pics)]),
                       dict(sources=[str(extra), str(self.docs)]), dict(target=str(other))):
            with self.subTest(change=change):
                fb.save_config(self.paths, original)
                fb.configure(self.paths, **change)
                status = fb.status(self.paths, now=at(1, 4))
                for field in ('lastSuccess', 'lastSnapshot', 'lastResult', 'lastReason', 'lastMissing', 'lastFailure'):
                    self.assertIsNone(status[field])
                self.assertEqual((status['historyScope'], status['alert'], status['nextDue']),
                                 ('prior', 'prior', '2026-12-01T04:00:00Z'))
                self.assertEqual(self.paths.state.read_bytes(), record)
                self.assertEqual(list(other.iterdir()), [])
                self.assertEqual(self.copy_of(old, self.docs, 'a.txt').read_bytes(), b'alpha')
        fb.save_config(self.paths, dict(original, targetId='0' * 32))
        self.assertIsNone(fb.status(self.paths, now=at(1))['lastSuccess'])

    def test_scope_ignores_order_and_schedule_policy(self):
        self.configure()
        self.assertEqual(fb.status(self.paths, now=at(1))['historyScope'], 'none')
        fb.run_backup(self.paths, now=at(1))
        raw = self.paths.state.read_bytes()
        self.assertNotIn(bytes(self.root), raw)
        self.assertEqual(self.paths.state.stat().st_mode & 0o777, 0o600)
        config = fb.configure(self.paths, sources=[str(self.pics) + '/.', str(self.docs)],
                              schedule='weekly', keep=1, require_mount=True)
        status = fb.status(self.paths, now=at(2))
        self.assertEqual((status['historyScope'], status['lastSuccess'], status['nextDue']),
                         ('current', '2026-12-01T03:00:00Z', '2026-12-08T03:00:00Z'))
        self.assertNotIn(fb._scope(config), json.dumps(status))
        self.assertEqual(self.paths.state.read_bytes(), raw)

    def test_scope_legacy_or_corrupt_history_is_not_a_current_success(self):
        self.configure()
        fb.run_backup(self.paths, now=at(1))
        current = json.loads(self.paths.state.read_bytes())
        legacy = current.copy()
        legacy.pop('scope')
        for state, expected in ((legacy, 'prior'), (dict(legacy, scope='private'), 'unknown'),
                                (dict(current, lastSuccess='2026-12-01t03:00:00z'), 'unknown'),
                                (dict(current, lastSuccess='2026-12- 1T03:00:00Z'), 'unknown'),
                                (dict(current, lastSuccess='𝟐026-12-01T03:00:00Z'), 'unknown'),
                                (dict(legacy, lastSuccess='bad'), 'unknown'), ({}, 'unknown')):
            with self.subTest(state=state):
                self.paths.state.write_text(json.dumps(state))
                status = fb.status(self.paths, now=at(2))
                self.assertEqual((status['historyScope'], status['alert']), (expected, expected))
                self.assertIsNone(status['lastSuccess'])
                self.assertEqual(json.loads(self.paths.state.read_bytes()), state)

    def test_scope_first_missing_failure_and_partial_do_not_adopt_old_success(self):
        self.configure(sources=[str(self.docs)], keep=1)
        full = fb.run_backup(self.paths, now=at(1))[1]['snapshot']
        fb.configure(self.paths, add=[str(self.pics)], require_mount=True)
        self.assertEqual(fb.run_backup(self.paths, now=at(2))[0], fb.EXIT_MISSING)
        self.assertIsNone(fb.status(self.paths, now=at(2))['lastSuccess'])
        fb.configure(self.paths, require_mount=False)
        displaced = self.root / 'unplugged'
        self.pics.rename(displaced)
        with self.assertRaises(fb.BackupError):
            fb.run_backup(self.paths, now=at(3))
        displaced.rename(self.pics)
        self.assertIsNone(fb.status(self.paths, now=at(3))['lastSuccess'])
        with self._interrupt_read(self.pics / 'p.raw'):
            code, _ = fb.run_backup(self.paths, scheduled=True, now=at(4))
        self.assertEqual(code, fb.EXIT_PARTIAL)
        status = fb.status(self.paths, now=at(4))
        self.assertEqual((status['historyScope'], status['lastResult'], status['lastSuccess'], status['lastSnapshot']),
                         ('current', 'partial', None, None))
        self.assertEqual(json.loads(self.paths.state.read_bytes())['priorSuccess'], '2026-12-01T03:00:00Z')
        self.assertEqual(self._restore_bytes(full, self.docs / 'a.txt'), b'alpha')
        fb.run_backup(self.paths, now=at(5))
        self.assertEqual(fb.status(self.paths, now=at(5))['lastSuccess'], '2026-12-05T03:00:00Z')

    def test_scope_in_flight_changes_cannot_relabel_a_finished_copy(self):
        self.configure(sources=[str(self.docs)])
        fill = fb._fill_snapshot

        def change(*args):
            result = fill(*args)
            fb.configure(self.paths, add=[str(self.pics)])
            return result

        with patch.object(fb, '_fill_snapshot', change):
            fb.run_backup(self.paths, now=at(1))
        status = fb.status(self.paths, now=at(1))
        self.assertEqual(status['snapshots'][0]['sources'], [str(self.docs)])
        self.assertEqual((status['historyScope'], status['lastSuccess']), ('prior', None))
        fb.configure(self.paths, remove=[str(self.pics)])
        self.assertEqual(fb.status(self.paths, now=at(1))['historyScope'], 'current')

    def test_scope_first_registration_cannot_overwrite_a_retarget(self):
        self.configure()
        other = self.root / 'other'
        other.mkdir()
        open_repo = fb._open_repo

        def retarget(paths, config):
            fb.configure(paths, target=str(other))
            return open_repo(paths, config)

        with patch.object(fb, '_open_repo', retarget), self.assertRaisesRegex(fb.BackupError, 'configuration changed'):
            fb.run_backup(self.paths, now=at(1))
        status = fb.status(self.paths, now=at(1))
        self.assertEqual((status['target'], status['historyScope'], status['lastSuccess']), (str(other), 'prior', None))
        self.assertEqual(list(other.iterdir()), [])
        self.assertEqual(fb.run_backup(self.paths, now=at(2))[0], 0)
        self.assertEqual(fb.status(self.paths, now=at(2))['historyScope'], 'current')

    # -- run ---------------------------------------------------------------

    def test_missing_target_is_recorded_without_writing(self):
        self.configure(target=str(self.root / 'media/unplugged'))
        code, result = fb.run_backup(self.paths, now=at(2))
        self.assertEqual(code, fb.EXIT_MISSING)
        self.assertEqual(result['reason'], 'target-missing')
        self.assertFalse((self.root / 'media/unplugged').exists())
        status = fb.status(self.paths, now=at(2, 4))
        self.assertEqual(status['alert'], 'target-missing')
        self.assertEqual(status['lastMissing'], '2026-12-02T03:00:00Z')
        self.assertFalse(status['targetConnected'])
        self.assertIsNone(status['snapshots'])

    def test_empty_mount_point_after_first_run_counts_as_missing(self):
        self.configure()
        self.assertEqual(fb.run_backup(self.paths, now=at(1))[0], 0)
        # Simulate unplugging: the mount point stays as an empty folder.
        os.rename(self.disk, self.root / 'media/elsewhere')
        self.disk.mkdir()
        code, result = fb.run_backup(self.paths, now=at(2))
        self.assertEqual((code, result['result']), (fb.EXIT_MISSING, 'missing'))
        self.assertEqual(os.listdir(self.disk), [])

    def test_repository_id_fifo_does_not_block(self):
        self.configure()
        self.assertEqual(fb.run_backup(self.paths, now=at(1))[0], 0)
        marker = self.disk / fb.REPO / fb.REPO_ID
        marker.unlink()
        os.mkfifo(marker)
        # A child process bounds the regression even if the old blocking open returns.
        code = ("import sys; sys.path.insert(0, sys.argv[1]); "
                "import file_backup as fb; assert fb._read_repo_id(sys.argv[2]) is None")
        subprocess.run([sys.executable, '-c', code, str(Path(fb.__file__).parent),
                        str(self.disk)], check=True, timeout=5)

    def test_repository_id_is_read_from_pinned_directory(self):
        self.configure()
        self.assertEqual(fb.run_backup(self.paths, now=at(1))[0], 0)
        expected = fb.load_config(self.paths)['targetId']
        repo_path = self.disk / fb.REPO
        repo = os.open(repo_path, fb.DIR_FLAGS)
        try:
            repo_path.rename(self.disk / 'old-repository')
            repo_path.mkdir()
            (repo_path / fb.REPO_ID).write_text('0' * 32 + '\n')
            self.assertEqual(fb._read_repo_id(str(self.disk), repo_fd=repo), expected)
            self.assertEqual(fb._read_repo_id(str(self.disk)), '0' * 32)
        finally:
            os.close(repo)

    def test_require_mount(self):
        self.configure(require_mount=True)
        code, result = fb.run_backup(self.paths, now=at(1))
        self.assertEqual((code, result['reason']), (fb.EXIT_MISSING, 'target-not-mounted'))
        with patch('os.path.ismount', return_value=True):
            self.assertEqual(fb.run_backup(self.paths, now=at(1, 5))[0], 0)

    def test_snapshot_copies_regular_files_and_skips_links(self):
        self.configure()
        code, result = fb.run_backup(self.paths, now=at(1))
        self.assertEqual(code, 0)
        name = result['snapshot']
        self.assertEqual(name, '20261201T030000Z')
        self.assertEqual(self.copy_of(name, self.docs, 'a.txt').read_text(), 'alpha')
        self.assertEqual(self.copy_of(name, self.docs, 'sub/b.txt').read_text(), 'beta')
        self.assertEqual(self.copy_of(name, self.pics, 'p.raw').stat().st_size, 4096)
        for skipped in ('link.txt', 'loop', 'pipe'):
            self.assertFalse(os.path.lexists(self.copy_of(name, self.docs, skipped)))
        self.assertEqual((result['skippedSymlinks'], result['skippedSpecial']), (2, 1))
        self.assertEqual((result['files'], result['copied'], result['linked']), (3, 3, 0))
        self.assertEqual(self.copy_of(name, self.docs, 'a.txt').stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.copy_of(name, self.docs, 'a.txt').stat().st_mtime_ns,
                         (self.docs / 'a.txt').stat().st_mtime_ns)
        manifest = json.loads((self.snapshots_dir() / name / fb.MANIFEST).read_text())
        self.assertEqual(sorted(manifest['sources'].values()), sorted([str(self.docs), str(self.pics)]))
        status = fb.status(self.paths, now=at(1, 4))
        self.assertEqual(status['lastSuccess'], '2026-12-01T03:00:00Z')
        self.assertEqual(status['nextDue'], '2026-12-02T03:00:00Z')
        self.assertIsNone(status['alert'])
        self.assertEqual([row['id'] for row in status['snapshots']], [name])

    def test_unchanged_files_are_hard_linked(self):
        self.configure()
        first = fb.run_backup(self.paths, now=at(1))[1]['snapshot']
        (self.docs / 'a.txt').write_text('alpha changed')
        os.utime(self.docs / 'a.txt', ns=(1, 2_000_000_000))
        (self.docs / 'new.txt').write_text('new')
        result = fb.run_backup(self.paths, now=at(2))[1]
        second = result['snapshot']
        self.assertEqual((result['linked'], result['copied']), (2, 2))
        old_b, new_b = self.copy_of(first, self.docs, 'sub/b.txt'), self.copy_of(second, self.docs, 'sub/b.txt')
        self.assertEqual(old_b.stat().st_ino, new_b.stat().st_ino)
        self.assertNotEqual(self.copy_of(first, self.docs, 'a.txt').stat().st_ino,
                            self.copy_of(second, self.docs, 'a.txt').stat().st_ino)
        self.assertEqual(self.copy_of(first, self.docs, 'a.txt').read_text(), 'alpha')
        self.assertEqual(self.copy_of(second, self.docs, 'a.txt').read_text(), 'alpha changed')

    def _link_candidate(self, keep=2):
        self.configure(sources=[str(self.docs)], keep=keep)
        first = fb.run_backup(self.paths, now=at(1))[1]['snapshot']
        return first, self.docs / 'a.txt', self.copy_of(first, self.docs, 'a.txt')

    def _assert_fresh_copy(self, result, document, old, expected=b'alpha'):
        # sub/b.txt is still eligible; only the suspect file needs copying.
        new = self.copy_of(result['snapshot'], self.docs, document.name)
        self.assertFalse(new.is_symlink())
        self.assertEqual(self._restore_bytes(result['snapshot'], document), expected)
        self.assertFalse(os.path.samestat(old.lstat(), new.stat()))
        self.assertEqual((result['result'], result['linked'], result['copied']), ('success', 1, 1))

    def _assert_incomplete_link(self, first, document, code, result):
        self.assertEqual((code, result['result'], result['pruned']), (2, 'partial', []))
        partial = self.snapshots_dir() / result['snapshot']
        self.assertFalse(os.path.lexists(self.copy_of(result['snapshot'], self.docs, document.name)))
        files = json.loads((partial / fb.INDEX).read_text())[fb.source_key(str(self.docs))]['files']
        self.assertNotIn(document.name, files)
        self.assertEqual(self._restore_bytes(first, document), b'alpha')
        self.assertEqual(self._restore_bytes(result['snapshot'], self.docs / 'sub/b.txt'), b'beta')

    @staticmethod
    def _edit_last_byte(path):
        before = path.stat()
        path.write_bytes(b'alphZ')
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))

    def test_link_candidate_edited_with_preserved_size_and_timestamp(self):
        first, document, old = self._link_candidate()
        self._edit_last_byte(document)
        with patch.object(fb, 'CHUNK', 2):  # Difference only in the final chunk.
            result = fb.run_backup(self.paths, now=at(2))[1]
        self._assert_fresh_copy(result, document, old, b'alphZ')
        self.assertEqual(self._restore_bytes(first, document), b'alpha')

    def test_link_candidate_fresh_copy_write_failure_does_not_prune(self):
        first, document, _ = self._link_candidate(keep=1)
        self._edit_last_byte(document)
        write = os.write

        def full(fd, data):
            if data == b'alphZ':
                raise OSError(errno.ENOSPC, 'disk full')
            return write(fd, data)

        with patch('os.write', full), self.assertRaises(OSError) as failure:
            fb.run_backup(self.paths, now=at(2), scheduled=True)
        self.assertEqual(failure.exception.errno, errno.ENOSPC)
        status = fb.status(self.paths, now=at(2))
        self.assertEqual((status['lastReason'], status['lastSnapshot']), ('ENOSPC', first))
        self.assertEqual([row['id'] for row in status['snapshots']], [first])
        self.assertEqual(self._restore_bytes(first, document), b'alpha')

    def test_link_candidate_same_size_damage_in_previous_snapshot(self):
        _, document, old = self._link_candidate()
        self._edit_last_byte(old)
        result = fb.run_backup(self.paths, now=at(2))[1]
        self._assert_fresh_copy(result, document, old)
        self.assertEqual(old.read_bytes(), b'alphZ')  # Do not edit history in place.

    @contextlib.contextmanager
    def _link_read_bytes(self, document, old):
        # Count returned payload, not requests, EOF probes or filesystem timing.
        # The staged link and the previous path name the same inode.
        source, prior, read = document.stat(), old.stat(), os.read
        counts = {'source': 0, 'prior': 0}

        def measured(fd, size):
            info = os.fstat(fd)
            data = read(fd, size)
            if os.path.samestat(info, source):
                counts['source'] += len(data)
            elif os.path.samestat(info, prior):
                counts['prior'] += len(data)
            return data

        with patch('os.read', measured):
            yield counts

    def test_link_candidate_reads_each_payload_once_across_chunks(self):
        data = b'a' * fb.CHUNK + b'b' * fb.CHUNK + b'tail'
        (self.docs / 'a.txt').write_bytes(data)
        _, document, old = self._link_candidate()
        with self._link_read_bytes(document, old) as counts:
            code, result = fb.run_backup(self.paths, now=at(2), scheduled=True)
        self.assertEqual((code, result['linked'], result['copied']), (0, 2, 0))
        self.assertEqual(counts, {'source': len(data), 'prior': len(data)})
        self.assertTrue(old.samefile(self.copy_of(result['snapshot'], self.docs, document.name)))
        self.assertEqual(self._restore_bytes(result['snapshot'], document), data)

    def test_link_candidate_append_during_comparison_discards_staged_link(self):
        first, document, old = self._link_candidate(keep=1)
        with self._interrupt_read(document, change=True):
            code, result = fb.run_backup(self.paths, now=at(2), scheduled=True)
        self.assertEqual((result['errors'], result['changedDuringCopy']), (0, 1))
        self._assert_incomplete_link(first, document, code, result)
        self.assertEqual(old.stat().st_nlink, 1)

    def test_link_candidate_short_reads_can_still_share_identical_bytes(self):
        _, document, old = self._link_candidate()
        source, read = document.stat(), os.read
        sizes = []

        def short(fd, size):
            if os.path.samestat(os.fstat(fd), source):
                sizes.append(size)
                size = min(size, 1)
            return read(fd, size)

        with patch('os.read', short):
            result = fb.run_backup(self.paths, now=at(2))[1]
        self.assertGreaterEqual(len(sizes), source.st_size)
        self.assertEqual((result['linked'], result['copied']), (2, 0))
        self.assertTrue(old.samefile(self.copy_of(result['snapshot'], self.docs, document.name)))
        self.assertEqual(self._restore_bytes(result['snapshot'], document), b'alpha')

    def test_link_candidate_source_early_eof_retains_last_full(self):
        first, document, _ = self._link_candidate(keep=1)
        source, read = document.stat(), os.read

        def truncated(fd, size):
            if os.path.samestat(os.fstat(fd), source):
                return b''
            return read(fd, size)

        with patch('os.read', truncated):
            code, result = fb.run_backup(self.paths, now=at(2), scheduled=True)
        self.assertEqual(result['changedDuringCopy'], 1)
        self._assert_incomplete_link(first, document, code, result)

    def test_link_candidate_source_read_error_retains_last_full(self):
        first, document, _ = self._link_candidate(keep=1)
        with self._interrupt_read(document):
            code, result = fb.run_backup(self.paths, now=at(2), scheduled=True)
        self.assertEqual(result['errorPaths'], [{'path': document.name, 'error': 'EIO'}])
        self._assert_incomplete_link(first, document, code, result)

    def test_link_candidate_previous_read_error_copies_source(self):
        _, document, old = self._link_candidate()
        with self._interrupt_read(old):
            result = fb.run_backup(self.paths, now=at(2))[1]
        self._assert_fresh_copy(result, document, old)

    def test_link_candidate_previous_special_files_are_not_read(self):
        first, document, old = self._link_candidate()
        other = self.copy_of(first, self.docs, 'sub/b.txt')
        old.unlink()
        old.symlink_to(self.secret)
        other.unlink()
        os.mkfifo(other)
        # Never let a regression stall CI waiting for a FIFO writer.
        original_open = os.open

        def checked_open(name, flags, *args, **kwargs):
            if name in (document.name, other.name) and not flags & os.O_CREAT:
                self.assertTrue(flags & os.O_NOFOLLOW)
                self.assertTrue(flags & os.O_NONBLOCK)
            return original_open(name, flags, *args, **kwargs)

        with patch('os.open', checked_open):
            result = fb.run_backup(self.paths, now=at(2))[1]
        self.assertEqual((result['result'], result['linked'], result['copied']), ('success', 0, 2))
        self.assertEqual(self._restore_bytes(result['snapshot'], document), b'alpha')
        self.assertEqual(self._restore_bytes(result['snapshot'], self.docs / 'sub/b.txt'), b'beta')

    def _change_at_link(self, change):
        # Deterministic final-boundary changes, no sleeps or background writers.
        link = os.link
        called = []

        def changing(name, *args, **kwargs):
            if name == 'a.txt':
                called.append(name)
                change()
            return link(name, *args, **kwargs)

        with patch('os.link', changing):
            outcome = fb.run_backup(self.paths, now=at(2), scheduled=True)
        self.assertEqual(called, ['a.txt'])
        return outcome

    def test_link_candidate_atomic_source_save_cannot_publish_old_bytes(self):
        first, document, _ = self._link_candidate(keep=1)
        replacement = self.root / 'new-document'
        replacement.write_bytes(b'alphZ')
        stamp = document.stat().st_mtime_ns
        os.utime(replacement, ns=(stamp, stamp))
        code, result = self._change_at_link(lambda: replacement.replace(document))
        self.assertEqual(result['changedDuringCopy'], 1)
        self._assert_incomplete_link(first, document, code, result)

    def test_link_candidate_replaced_previous_is_not_followed(self):
        _, document, old = self._link_candidate()
        replacement = self.root / 'new-link'
        replacement.symlink_to(self.secret)
        _, result = self._change_at_link(lambda: replacement.replace(old))
        self._assert_fresh_copy(result, document, old)

    def test_link_candidate_previous_edited_during_link(self):
        _, document, old = self._link_candidate()
        _, result = self._change_at_link(lambda: self._edit_last_byte(old))
        self._assert_fresh_copy(result, document, old)

    def test_link_candidate_unsupported_link_copies_source(self):
        _, document, old = self._link_candidate()

        def unsupported():
            raise OSError(errno.EXDEV, 'hard links unavailable')

        with self._link_read_bytes(document, old) as counts:
            _, result = self._change_at_link(unsupported)
        self.assertEqual(counts, {'source': document.stat().st_size, 'prior': 0})
        self._assert_fresh_copy(result, document, old)

    def test_same_second_runs_get_distinct_names(self):
        self.configure()
        names = [fb.run_backup(self.paths, now=at(1))[1]['snapshot'] for _ in range(2)]
        self.assertEqual(names, ['20261201T030000Z', '20261201T030000Z-1'])

    def test_interrupted_run_never_looks_complete(self):
        self.configure()
        calls = []
        original = fb._copy_file

        def failing(*args):
            calls.append(args)
            if len(calls) == 2:
                raise OSError(28, 'No space left on device')
            return original(*args)

        with patch.object(fb, '_copy_file', failing):
            with self.assertRaises(OSError):
                fb.run_backup(self.paths, now=at(1))
        names = os.listdir(self.snapshots_dir())
        self.assertEqual(len(names), 1)
        self.assertTrue(names[0].startswith(fb.PARTIAL_PREFIX))
        status = fb.status(self.paths, now=at(1, 4))
        self.assertEqual((status['alert'], status['snapshots']), ('failed', []))
        self.assertEqual(status['lastReason'], 'ENOSPC')
        result = fb.run_backup(self.paths, now=at(2))[1]
        self.assertEqual(os.listdir(self.snapshots_dir()), [result['snapshot']])
        self.assertIsNone(result['previous'])

    def test_unreadable_file_is_listed_not_fatal(self):
        if os.getuid() == 0:
            self.skipTest('root can read every file')
        locked = self.docs / 'locked.txt'
        locked.write_text('x')
        locked.chmod(0)
        self.addCleanup(locked.chmod, 0o600)
        self.configure()
        code, result = fb.run_backup(self.paths, now=at(1))
        self.assertEqual(code, 0)
        self.assertEqual(result['errorPaths'], [{'path': 'locked.txt', 'error': 'EACCES'}])

    def test_retention_keeps_newest(self):
        self.configure(keep=2)
        names = [fb.run_backup(self.paths, now=at(day))[1]['snapshot'] for day in (1, 2, 3)]
        self.assertEqual(sorted(os.listdir(self.snapshots_dir())), names[1:])
        self.assertEqual(self.copy_of(names[2], self.docs, 'a.txt').read_text(), 'alpha')

    def _restore_bytes(self, snapshot, path):
        # Go through the restore API, not just the copy in the snapshot folder.
        with tempfile.TemporaryDirectory(dir=self.root) as destination:
            fb.restore(self.paths, snapshot, str(path), destination)
            return (Path(destination) / path.name).read_bytes()

    def _interrupt_read(self, path, *, change=False):
        # Write one real chunk before the error. Only the selected input is
        # affected, including when the test runner can bypass file permissions.
        source = path.stat()
        read = os.read
        started = False

        def interrupted(fd, size):
            nonlocal started
            if not os.path.samestat(source, os.fstat(fd)):
                return read(fd, size)
            if started:
                if not change:
                    raise OSError(errno.EIO, 'read interrupted')
                return read(fd, size)
            started = True
            chunk = read(fd, 1)
            if change:
                with path.open('ab') as stream:
                    stream.write(b' appended')
            return chunk

        return patch('os.read', interrupted)

    def test_read_error_keeps_last_full_and_restores_surviving_files(self):
        self.configure(keep=1)
        full = fb.run_backup(self.paths, now=at(1))[1]['snapshot']
        document = self.docs / 'sub/b.txt'
        image = self.pics / '사진.raw'
        document.write_bytes(b'new version')
        image.write_bytes(b'\x00\xffnew photo')
        with self._interrupt_read(document):
            code, result = fb.run_backup(self.paths, now=at(2))
        self.assertEqual(result['errorPaths'], [{'path': 'sub/b.txt', 'error': 'EIO'}])
        self.assertEqual((code, result['result'], result['pruned']), (0, 'partial', []))
        partial = result['snapshot']
        self.assertFalse(self.copy_of(partial, self.docs, 'sub/b.txt').exists())
        self.assertEqual(self._restore_bytes(full, document), b'beta')
        self.assertEqual(self._restore_bytes(partial, image), image.read_bytes())
        status = fb.status(self.paths, now=at(2, 4))
        self.assertEqual((status['lastResult'], status['alert']), ('partial', 'partial'))
        self.assertEqual((status['lastSnapshot'], status['lastSuccess']), (full, '2026-12-01T03:00:00Z'))
        self.assertEqual(status['nextDue'], '2026-12-02T03:00:00Z')
        self.assertEqual((status['lastFailure'], status['lastReason']),
                         ('2026-12-02T03:00:00Z', 'source-incomplete'))
        self.assertEqual([row['id'] for row in status['snapshots']], [partial, full])
        self.assertEqual(status['snapshots'][0]['result'], 'partial')
        self.assertNotIn('sub/b.txt', self.paths.state.read_text())

        code, retry = fb.run_backup(self.paths, now=at(3))
        self.assertEqual((code, retry['result']), (0, 'success'))
        status = fb.status(self.paths, now=at(3))
        self.assertIsNone(status['alert'])
        self.assertEqual([row['id'] for row in status['snapshots']], [retry['snapshot']])
        self.assertEqual(self._restore_bytes(status['lastSnapshot'], document), b'new version')
        self.assertEqual(self._restore_bytes(status['lastSnapshot'], image), image.read_bytes())

    def test_first_scheduled_incomplete_copy_is_not_success(self):
        self.configure(keep=1)
        with self._interrupt_read(self.docs / 'a.txt'):
            code, result = fb.run_backup(self.paths, now=at(1), scheduled=True)
        self.assertEqual((code, result['result']), (2, 'partial'))
        status = fb.status(self.paths, now=at(1))
        self.assertEqual((status['alert'], status['lastSuccess'], status['lastSnapshot']),
                         ('partial', None, None))
        self.assertEqual(self._restore_bytes(result['snapshot'], self.docs / 'sub/b.txt'), b'beta')

    def test_change_during_copy_without_read_error_protects_old_bytes(self):
        self.configure(keep=1)
        full = fb.run_backup(self.paths, now=at(1))[1]['snapshot']
        document = self.docs / 'a.txt'
        document.write_bytes(b'new text')
        with self._interrupt_read(document, change=True):
            code, result = fb.run_backup(self.paths, now=at(2), scheduled=True)
        self.assertEqual((result['errors'], result['changedDuringCopy']), (0, 1))
        self.assertEqual((code, result['result']), (2, 'partial'))
        status = fb.status(self.paths, now=at(2))
        self.assertEqual((status['alert'], status['lastSnapshot']), ('partial', full))
        self.assertEqual(status['snapshots'][0]['changedDuringCopy'], 1)
        self.assertFalse(self.copy_of(result['snapshot'], self.docs, 'a.txt').exists())
        self.assertEqual(self._restore_bytes(full, document), b'alpha')
        retry = fb.run_backup(self.paths, now=at(3))[1]
        self.assertEqual(self._restore_bytes(retry['snapshot'], document), b'new text appended')

    def test_too_deep_subtree_does_not_block_whole_partial_restore(self):
        self.configure()
        deep = self.docs / 'sub/too-deep'
        deep.mkdir()
        (deep / 'excluded').write_bytes(b'below depth limit')
        target = self.root / 'restored'
        with patch.object(fb, 'MAX_DEPTH', 1):
            result = fb.run_backup(self.paths, now=at(1))[1]
            self.assertEqual(result['errorPaths'], [{'path': 'sub/too-deep', 'error': 'too-deep'}])
            fb.restore(self.paths, result['snapshot'], None, str(target))
        self.assertEqual(result['result'], 'partial')
        docs = target / fb.source_key(str(self.docs))
        self.assertFalse((docs / 'sub/too-deep').exists())
        self.assertEqual((docs / 'sub/b.txt').read_bytes(), b'beta')
        self.assertEqual((target / fb.source_key(str(self.pics)) / 'p.raw').read_bytes(), b'\x00' * 4096)

    def test_repeated_partials_never_trim_full_copies_when_keep_decreases(self):
        self.configure(keep=2)
        first, second = [fb.run_backup(self.paths, now=at(day))[1]['snapshot'] for day in (1, 2)]
        self.configure(keep=1)
        document = self.docs / 'a.txt'
        document.write_bytes(b'not readable')
        for day in (3, 4):
            with self._interrupt_read(document):
                result = fb.run_backup(self.paths, now=at(day))[1]
            self.assertEqual(set(os.listdir(self.snapshots_dir())), {first, second, result['snapshot']})
            self.assertEqual(self._restore_bytes(second, document), b'alpha')

    def test_legacy_snapshots_stay_restorable_outside_the_new_quota(self):
        self.configure(keep=2)
        first, second = [fb.run_backup(self.paths, now=at(day))[1]['snapshot'] for day in (1, 2)]
        # The old schema had an error count, but neither an explicit result
        # nor the number of files that changed while being copied.
        for snapshot, errors in ((first, 0), (second, 1)):
            path = self.snapshots_dir() / snapshot / fb.MANIFEST
            manifest = json.loads(path.read_text())
            manifest.pop('result', None)
            manifest.pop('changedDuringCopy', None)
            manifest['errors'] = errors
            path.write_text(json.dumps(manifest))
        self.configure(keep=1)
        third = fb.run_backup(self.paths, now=at(3))[1]['snapshot']
        rows = fb.status(self.paths, now=at(3))['snapshots']
        self.assertEqual([row['id'] for row in rows], [third, second, first])
        self.assertEqual([row['result'] for row in rows], ['success', 'partial', 'unknown'])
        fourth = fb.run_backup(self.paths, now=at(4))[1]['snapshot']
        self.assertEqual(set(os.listdir(self.snapshots_dir())), {first, second, fourth})
        for snapshot in (first, second):
            self.assertEqual(self._restore_bytes(snapshot, self.docs / 'a.txt'), b'alpha')

    def test_permanently_partial_runs_keep_the_configured_history(self):
        # One file that can never be read must not shrink the history to one copy.
        self.configure(keep=3)
        thesis = self.docs / 'thesis.txt'
        thesis.write_text('draft')
        original = fb._copy_file

        def unreadable(src_dir, dst_dir, name, rel, run, *rest):
            if rel == 'a.txt':
                return run.error(rel, OSError(errno.EACCES, 'fixture'))
            return original(src_dir, dst_dir, name, rel, run, *rest)

        with patch.object(fb, '_copy_file', unreadable):
            names = [fb.run_backup(self.paths, now=at(day))[1]['snapshot'] for day in (1, 2, 3, 4)]
            thesis.unlink()
            code, last = fb.run_backup(self.paths, now=at(5))
        self.assertEqual((code, last['result'], last['pruned']), (0, 'partial', [names[1]]))
        self.assertEqual(sorted(os.listdir(self.snapshots_dir())), sorted([*names[2:], last['snapshot']]))
        for name in names[2:]:
            self.assertEqual(self.copy_of(name, self.docs, 'thesis.txt').read_text(), 'draft')

    def test_unreadable_old_snapshot_neither_blocks_backups_nor_is_pruned(self):
        self.configure(keep=2)
        names = [fb.run_backup(self.paths, now=at(day))[1]['snapshot'] for day in (1, 2)]
        for target in ('_load_index', '_read_manifest'):
            original = getattr(fb, target)

            def bad_sector(snapshots_fd, name, *rest):
                if name == names[0]:
                    raise OSError(errno.EIO, 'fixture')
                return original(snapshots_fd, name, *rest)

            with self.subTest(target=target), patch.object(fb, target, bad_sector):
                code, result = fb.run_backup(self.paths, now=at(len(names) + 1))
                self.assertEqual((code, result['result']), (0, 'success'))
                names.append(result['snapshot'])
                self.assertTrue((self.snapshots_dir() / names[0]).is_dir())
        self.assertEqual(fb.status(self.paths, now=at(4, 4))['alert'], None)

    def test_target_with_fixed_modes_still_reuses_identical_files(self):
        self.configure()
        original = os.mkdir

        def fixed_mode(path, mode=0o777, *, dir_fd=None):
            original(path, mode, dir_fd=dir_fd)
            os.chmod(path, 0o777, dir_fd=dir_fd)

        with patch.object(fb.os, 'mkdir', fixed_mode):
            first = fb.run_backup(self.paths, now=at(1))[1]
            for folder, _, files in os.walk(self.snapshots_dir() / first['snapshot']):
                for name in files:
                    os.chmod(Path(folder) / name, 0o777)
            second = fb.run_backup(self.paths, now=at(2))[1]
        self.assertEqual((second['linked'], second['copied']), (first['copied'], 0))

    def test_oversized_index_is_rejected_before_publish_or_prune(self):
        self.configure(keep=1)
        first = fb.run_backup(self.paths, now=at(1))[1]['snapshot']
        # Keep the existing index readable; only the new one exceeds the limit.
        limit = (self.snapshots_dir() / first / fb.INDEX).stat().st_size
        (self.docs / 'one more.txt').write_bytes(b'larger index')
        with patch.object(fb, 'INDEX_LIMIT', limit), self.assertRaises(fb.BackupError):
            fb.run_backup(self.paths, now=at(2))
        status = fb.status(self.paths, now=at(2))
        self.assertEqual((status['alert'], status['lastSnapshot']), ('failed', first))
        self.assertEqual([row['id'] for row in status['snapshots']], [first])
        self.assertEqual(self._restore_bytes(first, self.docs / 'a.txt'), b'alpha')

    def _assert_independent_backup(self, first, broken_index):
        folder = self.snapshots_dir() / first
        manifest = (folder / fb.MANIFEST).read_bytes()
        (folder / fb.INDEX).write_bytes(broken_index)
        code, fresh = fb.run_backup(self.paths, now=at(2), scheduled=True)
        self.assertEqual((code, fresh['result'], fresh['linked'], fresh['copied']), (0, 'success', 0, 2))
        self.assertEqual((fresh['previous'], fresh['pruned']), (first, []))
        self.assertIs(fresh['previousIndexUnavailable'], True)
        for path in ('a.txt', 'sub/b.txt'):
            old = self.copy_of(first, self.docs, path)
            new = self.copy_of(fresh['snapshot'], self.docs, path)
            self.assertFalse(old.samefile(new))
            self.assertEqual(new.read_bytes(), (self.docs / path).read_bytes())
        plan = fb.restore(self.paths, 'latest-complete', None, preview=True)
        self.assertEqual((plan['snapshot'], plan['selectedFiles']), (fresh['snapshot'], 2))

        # keep=1 must work again without deleting the uncertain copy a run later.
        next_run = fb.run_backup(self.paths, now=at(3))[1]
        self.assertEqual((next_run['linked'], next_run['pruned']), (2, [fresh['snapshot']]))
        self.assertIs(next_run['previousIndexUnavailable'], False)
        self.assertEqual((folder / fb.INDEX).read_bytes(), broken_index)
        self.assertEqual((folder / fb.MANIFEST).read_bytes(), manifest)
        self.assertEqual(self.copy_of(first, self.docs, 'a.txt').read_bytes(), b'alpha')

    def test_previous_index_truncated_json_does_not_block_scheduled_copy(self):
        first, document, _ = self._link_candidate(keep=1)
        index = self.snapshots_dir() / first / fb.INDEX
        self._assert_independent_backup(first, index.read_bytes()[:-1])
        # A writer fallback is not permission to redirect an explicit restore.
        with self.assertRaises(fb.BackupError):
            fb.restore(self.paths, first, str(document), preview=True)

    def test_previous_index_wrong_json_shape(self):
        first, _, _ = self._link_candidate(keep=1)
        self._assert_independent_backup(first, b'[]')

    def test_previous_index_invalid_entry_disables_reuse_for_the_whole_copy(self):
        first, _, _ = self._link_candidate(keep=1)
        index = json.loads((self.snapshots_dir() / first / fb.INDEX).read_bytes())
        # The other entry still matches a real file, but the index is incomplete.
        del index[fb.source_key(str(self.docs))]['files']['sub/b.txt']
        self._assert_independent_backup(first, json.dumps(index).encode())

    def test_previous_index_missing_does_not_displace_a_good_recovery_point(self):
        first, document, _ = self._link_candidate(keep=2)
        document.write_bytes(b'second')
        second = fb.run_backup(self.paths, now=at(2))[1]['snapshot']
        index = self.snapshots_dir() / second / fb.INDEX
        index.unlink()
        with self.assertRaises(fb.BackupError):
            fb.restore(self.paths, 'latest-complete', None, preview=True)
        document.write_bytes(b'third')
        third = fb.run_backup(self.paths, now=at(3))[1]
        self.assertEqual((third['pruned'], third['linked']), ([], 0))
        self.assertIs(third['previousIndexUnavailable'], True)
        self.assertEqual(self._restore_bytes(first, document), b'alpha')
        fourth = fb.run_backup(self.paths, now=at(4))[1]
        self.assertEqual(fourth['pruned'], [first])
        self.assertFalse(index.exists())
        self.assertEqual(self._restore_bytes(second, document), b'second')
        self.assertEqual(self._restore_bytes(fourth['snapshot'], document), b'third')

    def test_previous_index_damaged_partial_survives_later_pruning(self):
        self.configure(keep=1)
        with self._interrupt_read(self.docs / 'a.txt'):
            code, partial = fb.run_backup(self.paths, scheduled=True, now=at(1))
        self.assertEqual((code, partial['result']), (2, 'partial'))
        folder = self.snapshots_dir() / partial['snapshot']
        (folder / fb.INDEX).write_bytes(b'not JSON')
        fresh = fb.run_backup(self.paths, now=at(2))[1]
        self.assertEqual((fresh['result'], fresh['linked'], fresh['pruned']), ('success', 0, []))
        self.assertEqual(fb.run_backup(self.paths, now=at(3))[1]['pruned'], [fresh['snapshot']])
        self.assertEqual((folder / fb.INDEX).read_bytes(), b'not JSON')
        self.assertEqual(self.copy_of(partial['snapshot'], self.docs, 'sub/b.txt').read_bytes(), b'beta')

    def test_previous_index_io_error_is_a_failure_not_a_copy_hint(self):
        first, document, _ = self._link_candidate(keep=1)
        original_open = os.open

        def fail_index_read(path, flags, *args, **kwargs):
            if os.path.basename(path) == fb.INDEX and not flags & os.O_CREAT:
                raise OSError(errno.EIO, 'read error')
            return original_open(path, flags, *args, **kwargs)

        with patch('os.open', fail_index_read), self.assertRaises(OSError) as failure:
            fb.run_backup(self.paths, scheduled=True, now=at(2))
        self.assertEqual(failure.exception.errno, errno.EIO)
        status = fb.status(self.paths, now=at(2))
        self.assertEqual((status['lastResult'], status['lastReason'], status['lastSnapshot']),
                         ('failure', 'EIO', first))
        self.assertEqual(os.listdir(self.snapshots_dir()), [first])
        self.assertEqual(self._restore_bytes(first, document), b'alpha')

    def test_keep_one_does_not_reuse_pruned_name_in_same_second(self):
        self.configure(keep=1)
        document = self.docs / 'a.txt'
        previous = None
        seen = set()
        for run in range(12):  # cross the single-digit suffix boundary too
            contents = b'x' * (run + 1)
            document.write_bytes(contents)
            code, result = fb.run_backup(self.paths, now=at(1))
            self.assertEqual((code, result['previous']), (0, previous))
            self.assertNotIn(result['snapshot'], result['pruned'])
            self.assertNotIn(result['snapshot'], seen)
            seen.add(result['snapshot'])
            self.assertEqual(self._restore_bytes(result['snapshot'], document), contents)
            previous = result['snapshot']

    def test_clock_rollback_retains_latest_bytes_and_real_creation_time(self):
        self.configure(keep=1)
        old = fb.run_backup(self.paths, now=at(2))[1]['snapshot']
        document = self.docs / 'a.txt'
        document.write_bytes(b'edited after clock reset')
        result = fb.run_backup(self.paths, now=at(1))[1]
        self.assertEqual((result['previous'], result['pruned']), (old, [old]))
        status = fb.status(self.paths, now=at(1))
        self.assertEqual([row['id'] for row in status['snapshots']], [result['snapshot']])
        self.assertEqual(status['lastSuccess'], '2026-12-01T03:00:00Z')
        self.assertEqual(status['snapshots'][0]['created'], status['lastSuccess'])
        self.assertEqual(self._restore_bytes(status['lastSnapshot'], document), document.read_bytes())

    def test_suffix_exhaustion_does_not_alias_or_change_wall_time(self):
        self.configure(keep=1)
        first = fb.run_backup(self.paths, now=at(1))[1]['snapshot']
        # Simulate the last surviving name after a burst, without 1,000 runs.
        last = first + '-999'
        (self.snapshots_dir() / first).rename(self.snapshots_dir() / last)
        result = fb.run_backup(self.paths, now=at(1))[1]
        self.assertEqual((result['previous'], result['pruned']), (last, [last]))
        row = fb.status(self.paths, now=at(1))['snapshots'][0]
        self.assertEqual((row['id'], row['created']), (result['snapshot'], '2026-12-01T03:00:00Z'))
        self.assertEqual(self._restore_bytes(result['snapshot'], self.docs / 'a.txt'), b'alpha')

    def test_retention_ignores_unrecognized_folders_and_skips_name_collisions(self):
        self.configure(keep=1)
        first = fb.run_backup(self.paths, now=at(1))[1]['snapshot']
        foreign = self.snapshots_dir() / '20261202T030000Z'
        foreign.mkdir()
        (foreign / fb.MANIFEST).write_text('not a manifest')
        (foreign / 'keep').write_bytes(b'untouched')
        result = fb.run_backup(self.paths, now=at(2))[1]
        self.assertEqual((result['previous'], result['pruned']), (first, [first]))
        self.assertEqual((foreign / 'keep').read_bytes(), b'untouched')
        self.assertEqual(self._restore_bytes(result['snapshot'], self.docs / 'a.txt'), b'alpha')

    def test_missing_source_fails_without_snapshot(self):
        self.configure()
        os.rename(self.pics, self.root / 'moved')
        with self.assertRaisesRegex(fb.BackupError, 'source folder is missing'):
            fb.run_backup(self.paths, now=at(1))
        self.assertEqual(fb.status(self.paths, now=at(1))['alert'], 'failed')

    def test_scheduled_manual_is_skipped(self):
        self.configure(schedule='manual')
        self.assertEqual(fb.run_backup(self.paths, scheduled=True, now=at(1)),
                         (0, {'result': 'skipped', 'reason': 'schedule-manual'}))
        self.assertFalse((self.disk / fb.REPO).exists())
        self.assertIsNone(fb.status(self.paths, now=at(1))['nextDue'])

    def test_status_due_and_overdue(self):
        self.configure(schedule='weekly')
        self.assertEqual(fb.status(self.paths, now=at(1))['alert'], 'never-run')
        fb.run_backup(self.paths, now=at(1))
        self.assertEqual(fb.status(self.paths, now=at(2))['nextDue'], '2026-12-08T03:00:00Z')
        self.assertEqual(fb.status(self.paths, now=at(16))['alert'], 'overdue')

    # -- restore -----------------------------------------------------------

    def _restore_cli(self, *args, code=0):
        if os.getuid() == 0:
            self.skipTest('the command line refuses root')
        env = {'HOME': str(self.root / 'home'), 'XDG_CONFIG_HOME': str(self.paths.config_home),
               'XDG_STATE_HOME': str(self.paths.state_home), 'PYTHONUTF8': '1'}
        call = subprocess.run([sys.executable, '-B', fb.__file__, 'restore', *args], cwd=self.root,
                              env=env, capture_output=True, encoding='utf-8', timeout=10)
        self.assertEqual(call.returncode, code, (args, call.stdout, call.stderr))
        if code:
            self.assertEqual(call.stdout, '')
            self.assertTrue(call.stderr)
            self.assertNotIn('Traceback', call.stderr)
            return
        self.assertEqual(call.stderr, '')
        return json.loads(call.stdout)

    @staticmethod
    def _space(available, *, fragment=4096, block=65536, flags=0, total=128, free=96):
        # Keep reserved blocks and the preferred I/O size distinct from usable space.
        return os.statvfs_result((block, fragment, total, free, available, 0, 0, 0, flags, 255))

    def test_restore_preview_counts_only_the_selected_snapshot_entries(self):
        self.configure()
        (self.docs / 'sub/빈 폴더').mkdir()
        (self.docs / 'sub/zero').touch()
        (self.docs / 'sub2').mkdir()
        (self.docs / 'sub2/c.txt').write_bytes(b'outside')
        full = fb.run_backup(self.paths, now=at(1))[1]
        (self.docs / 'sub/b.txt').unlink()
        (self.docs / 'a.txt').write_text('changed since backup')
        key = fb.source_key(str(self.docs))
        with patch('os.fstatvfs') as probe:
            for item, count, size in ((None, 5, 4112), (str(self.docs / 'a.txt'), 1, 5),
                                      (key + '/sub', 2, 4), (key + '/sub/빈 폴더', 0, 0)):
                with self.subTest(item=item):
                    plan = fb.restore(self.paths, 'latest-complete', item, preview=True)
                    self.assertEqual((plan['selectedFiles'], plan['selectedBytes']), (count, size))
                    self.assertEqual((plan['snapshotFiles'], plan['snapshotBytes']), (full['files'], full['bytes']))
                    self.assertEqual((plan['spaceStatus'], plan['availableBytes']), ('unchecked', None))
            probe.assert_not_called()

    def test_restore_check_to_is_read_only_and_exclusive(self):
        self.configure()
        name = fb.run_backup(self.paths, now=at(1))[1]['snapshot']
        dest = self.root / '복원 후보'
        path = self.docs / 'sub'
        before = {p: p.lstat().st_ctime_ns for p in self.root.rglob('*')}
        plan = self._restore_cli('latest-complete', path, '--check-to', dest)
        self.assertEqual((plan['snapshot'], plan['selectedFiles'], plan['selectedBytes']), (name, 1, 4))
        self.assertIs(plan['preview'], True)
        self.assertNotIn('restoredTo', plan)
        self.assertNotIn('items', plan)
        self._restore_cli(name, '--check-to', dest, '--preview', code=2)
        self._restore_cli(name, '--check-to', dest, '--to', dest, code=2)
        for unsafe in (self.docs / 'out', self.snapshots_dir() / 'out', self.root / 'missing/out'):
            self._restore_cli(name, '--check-to', unsafe, code=1)
        self.assertEqual({p: p.lstat().st_ctime_ns for p in self.root.rglob('*')}, before)

    def test_restore_rechecks_available_bytes_before_creating_a_destination(self):
        self.configure()
        name = fb.run_backup(self.paths, now=at(1))[1]['snapshot']
        dest = str(self.root / 'new')
        with patch('os.fstatvfs', return_value=self._space(2)):
            plan = fb.restore(self.paths, 'latest-complete', None, preview=True, check_to=dest)
            self.assertEqual((plan['spaceStatus'], plan['availableBytes']), ('estimate', 8192))

        def less_space(fd):
            self.assertTrue(os.path.samestat(os.fstat(fd), self.root.stat()))
            return self._space(1)

        # The inspected disk has since filled up. A check reports the shortage;
        # neither an exact nor an automatic restore may write even an empty folder.
        with patch('os.fstatvfs', side_effect=less_space), patch('os.mkdir') as mkdir:
            code, out, err = self._cli('restore', name, '--check-to', dest)
            self.assertEqual((code, err), (0, ''))
            plan = json.loads(out)
            self.assertEqual((plan['spaceStatus'], plan['selectedBytes'], plan['availableBytes']),
                             ('shortfall', 4105, 4096))
            for snapshot in (name, 'latest-complete'):
                code, out, err = self._cli('restore', snapshot, '--to', dest)
                self.assertEqual((code, out), (1, ''))
                self.assertIn('insufficient restore space', err)
                self.assertIn('4105', err)
                self.assertIn('4096', err)
            mkdir.assert_not_called()
        self.assertFalse(Path(dest).exists())

    def test_restore_exact_empty_folder_measures_itself_and_allows_smaller_selection(self):
        self.configure()
        name = fb.run_backup(self.paths, now=at(1))[1]['snapshot']
        dest = self.root / 'empty'
        dest.mkdir()

        def space(fd):
            self.assertTrue(os.path.samestat(os.fstat(fd), dest.stat()))
            return self._space(1, fragment=0, block=4096)

        with patch('os.fstatvfs', side_effect=space):
            with self.assertRaisesRegex(fb.BackupError, 'insufficient restore space'):
                fb.restore(self.paths, name, None, str(dest))
            self.assertEqual(list(dest.iterdir()), [])
            item = str(self.pics / 'p.raw')
            plan = fb.restore(self.paths, name, item, preview=True, check_to=str(dest))
            self.assertEqual((plan['spaceStatus'], plan['availableBytes'], plan['selectedBytes']),
                             ('estimate', 4096, 4096))
            result = fb.restore(self.paths, name, item, str(dest))
        self.assertEqual((result['files'], result['bytes']), (1, 4096))
        self.assertEqual((dest / 'p.raw').read_bytes(), Path(item).read_bytes())
        self._restore_cli(name, '--check-to', dest, code=1)

    def test_restore_unavailable_or_invalid_counters_do_not_claim_capacity(self):
        self.configure()
        name = fb.run_backup(self.paths, now=at(1))[1]['snapshot']
        dest = str(self.root / 'result')
        for invalid in (self._space(-1), self._space(97), self._space(1, free=129),
                        self._space(0, total=0, free=0), self._space(1, fragment=0, block=0),
                        self._space(2, fragment=1 << 63)):
            with self.subTest(stat=invalid), patch('os.fstatvfs', return_value=invalid):
                plan = fb.restore(self.paths, name, None, preview=True, check_to=dest)
                self.assertEqual((plan['spaceStatus'], plan['availableBytes']), ('unknown', None))
        with patch('os.fstatvfs', return_value=self._space(0)):
            plan = fb.restore(self.paths, name, None, preview=True, check_to=dest)
            self.assertEqual((plan['spaceStatus'], plan['availableBytes']), ('shortfall', 0))
        with patch('os.fstatvfs', side_effect=OSError(errno.EIO, 'no measurement')):
            result = fb.restore(self.paths, name, str(self.docs / 'a.txt'), dest)
            self.assertEqual((result['spaceStatus'], result['availableBytes']), ('unknown', None))
        self.assertEqual((Path(dest) / 'a.txt').read_text(), 'alpha')

    def test_restore_read_only_destination_is_not_just_unknown(self):
        self.configure()
        name = fb.run_backup(self.paths, now=at(1))[1]['snapshot']
        dest = self.root / 'never'
        with patch('os.fstatvfs', return_value=self._space(2, flags=os.ST_RDONLY)):
            for mode in ('--check-to', '--to'):
                code, out, err = self._cli('restore', name, mode, str(dest))
                self.assertEqual((code, out), (1, ''))
                self.assertIn('read-only', err)
        self.assertFalse(dest.exists())

    def test_restore_rejects_unwritable_parent_or_empty_folder_before_copy(self):
        self.configure()
        name = fb.run_backup(self.paths, now=at(1))[1]['snapshot']
        for snapshot in ('latest-complete', name):
            with self.subTest(snapshot=snapshot):
                locked = self.root / snapshot
                locked.mkdir()
                dest = locked / 'new' if snapshot == 'latest-complete' else locked
                locked.chmod(0o500)
                try:
                    for mode in ('--check-to', '--to'):
                        code, out, err = self._cli('restore', snapshot, mode, str(dest))
                        self.assertEqual((code, out), (1, ''))
                        self.assertIn('restore destination is not writable', err)
                    self.assertEqual(list(locked.iterdir()), [])
                finally:
                    locked.chmod(0o700)

    def test_restore_exact_rescue_uses_actual_bytes_not_stale_snapshot_totals(self):
        self.configure()
        name = fb.run_backup(self.paths, now=at(1))[1]['snapshot']
        self.copy_of(name, self.docs, 'a.txt').write_bytes(b'x' * 4097)
        dest = str(self.root / 'never')
        path = str(self.docs / 'a.txt')
        with patch('os.fstatvfs', return_value=self._space(1)):
            plan = fb.restore(self.paths, name, path, preview=True, check_to=dest)
            self.assertEqual((plan['selectedBytes'], plan['spaceStatus']), (4097, 'shortfall'))
            with self.assertRaisesRegex(fb.BackupError, 'insufficient restore space'):
                fb.restore(self.paths, name, path, dest)
            with self.assertRaises(fb.BackupError):
                fb.restore(self.paths, 'latest-complete', path, preview=True, check_to=dest)
        self.assertFalse(Path(dest).exists())

    def test_restore_rejects_destination_replaced_during_space_check(self):
        self.configure()
        name = fb.run_backup(self.paths, now=at(1))[1]['snapshot']
        for existing in (True, False):
            with self.subTest(existing=existing):
                checked = self.root / ('empty' if existing else 'parent')
                moved = checked.with_suffix('.moved')
                checked.mkdir()
                dest = checked if existing else checked / 'new'

                def replace(fd):
                    checked.rename(moved)
                    checked.mkdir()
                    return self._space(2)

                with patch('os.fstatvfs', side_effect=replace), self.assertRaises(fb.BackupError):
                    fb.restore(self.paths, name, None, str(dest))
                self.assertEqual(list(checked.iterdir()), [])
                self.assertEqual(list(moved.iterdir()), [])

    def test_latest_complete_preview_and_restore_after_clock_reset_and_partial(self):
        self.configure()
        fb.run_backup(self.paths, now=at(3))
        document = self.docs / '보고서 1.txt'
        document.write_text('saved')
        full = fb.run_backup(self.paths, now=at(1))[1]
        document.write_text('unsaved')
        with self._interrupt_read(document):
            partial = fb.run_backup(self.paths, now=at(2))[1]
        self.assertEqual(partial['result'], 'partial')
        # Do not depend on the local status file, which may be missing after a reinstall.
        self.paths.state.unlink()

        def tree():
            # Reading may change atime, not ctime. Include config, repository and originals.
            return {p: p.lstat().st_ctime_ns for p in self.root.rglob('*')}

        before = tree()
        preview = self._restore_cli('latest-complete', document, '--preview')
        self.assertEqual(tree(), before)
        self.assertEqual((preview['selection'], preview['snapshot'], preview['created'], preview['result']),
                         ('latest-complete', full['snapshot'], '2026-12-01T03:00:00Z', 'success'))
        self.assertIs(preview['preview'], True)
        self.assertIs(preview['currentSources'], True)
        self.assertEqual(preview['newerPartial'], partial['snapshot'])
        self.assertEqual((preview['snapshotFiles'], preview['snapshotBytes']), (full['files'], full['bytes']))
        self.assertNotIn('restoredTo', preview)
        self.assertNotIn('items', preview)

        target = self.root / '복원 결과'
        result = self._restore_cli('latest-complete', document, '--to', target)
        self.assertIs(result['preview'], False)
        self.assertEqual((result['snapshot'], result['files'], result['bytes']), (full['snapshot'], 1, 5))
        self.assertEqual((target / document.name).read_text(), 'saved')
        self.assertEqual(result['items'][0]['diff']['changed'], ['.'])
        self.assertEqual(document.read_text(), 'unsaved')

    def test_latest_complete_filters_by_current_folders_and_keeps_explicit_recovery(self):
        self.configure()
        full = fb.run_backup(self.paths, now=at(1))[1]['snapshot']
        self.configure(sources=[str(self.docs)])
        other = fb.run_backup(self.paths, now=at(2))[1]['snapshot']
        self.configure(sources=[str(self.pics), str(self.docs)])
        restored = self.root / 'all'
        self.assertEqual(self._restore_cli('latest-complete', '--to', restored)['snapshot'], full)
        self.assertEqual((restored / fb.source_key(str(self.pics)) / 'p.raw').read_bytes(),
                         (self.pics / 'p.raw').read_bytes())
        self.assertIs(self._restore_cli(other, '--preview')['currentSources'], False)

        # Only a legacy copy, a partial and a success for other folders remain.
        manifest = self.snapshots_dir() / full / fb.MANIFEST
        details = json.loads(manifest.read_text())
        del details['result'], details['changedDuringCopy']
        manifest.write_text(json.dumps(details))
        with self._interrupt_read(self.docs / 'a.txt'):
            partial = fb.run_backup(self.paths, now=at(3))[1]['snapshot']
        self._restore_cli('latest-complete', '--preview', code=1)
        self._restore_cli('latest-complete', '--to', self.root / 'never', code=1)
        self.assertFalse((self.root / 'never').exists())
        for name, expected in ((full, 'unknown'), (partial, 'partial'), (other, 'success')):
            dest = self.root / expected
            plan = self._restore_cli(name, self.docs / 'sub/b.txt', '--check-to', dest)
            self.assertEqual((plan['result'], plan['selectedFiles'], plan['selectedBytes']), (expected, 1, 4))
            self.assertFalse(dest.exists())
            receipt = self._restore_cli(name, self.docs / 'sub/b.txt', '--to', dest)
            self.assertEqual((receipt['selection'], receipt['result']), ('exact', expected))
            self.assertEqual((dest / 'b.txt').read_text(), 'beta')

    def test_latest_complete_rejects_unsafe_or_ambiguous_requests(self):
        self.configure()
        fb.run_backup(self.paths, now=at(1))
        latest = 'latest-complete'
        new = self.root / 'never'
        self._restore_cli(latest, code=2)
        self._restore_cli(latest, '--preview', '--to', new, code=2)
        self._restore_cli(latest, self.docs / 'missing', '--to', new, code=1)
        self._restore_cli(latest, '../outside.txt', '--preview', code=1)
        self.assertFalse(new.exists())
        empty = self.root / 'empty'
        empty.mkdir()
        alias = self.root / 'link'
        alias.symlink_to(empty)
        for dest in (empty, alias, self.docs / 'out', self.snapshots_dir() / 'out'):
            self._restore_cli(latest, '--check-to', dest, code=1)
            self._restore_cli(latest, '--to', dest, code=1)
        self.assertEqual(list(empty.iterdir()), [])
        self.assertFalse((self.docs / 'out').exists())
        self.assertFalse((self.snapshots_dir() / 'out').exists())

    def test_latest_complete_no_silent_fallback_when_selected_copy_is_damaged(self):
        self.configure()
        older = fb.run_backup(self.paths, now=at(1))[1]['snapshot']
        newer = fb.run_backup(self.paths, now=at(2))[1]['snapshot']
        index = self.snapshots_dir() / newer / fb.INDEX
        original = index.read_bytes()
        index.write_text('{}')
        self._restore_cli('latest-complete', '--preview', code=1)
        bad_time = json.loads(original)
        bad_time[fb.source_key(str(self.docs))]['files']['a.txt'][1] = 10 ** 40
        index.write_text(json.dumps(bad_time))
        self._restore_cli('latest-complete', '--to', self.root / 'never', code=1)
        self.assertFalse((self.root / 'never').exists())
        index.write_bytes(original)
        self.copy_of(newer, self.docs, 'a.txt').unlink()
        self._restore_cli('latest-complete', '--preview', code=1)
        self._restore_cli('latest-complete', '--to', self.root / 'never', code=1)
        self.assertFalse((self.root / 'never').exists())
        self.assertEqual(self._restore_cli(older, '--preview')['snapshot'], older)

    def test_latest_complete_preview_respects_lock_and_target_identity(self):
        self.configure()
        fb.run_backup(self.paths, now=at(1))
        repo = self.disk / fb.REPO
        fd = os.open(repo, fb.DIR_FLAGS)
        try:
            with fb._repo_lock(fd):
                self._restore_cli('latest-complete', '--preview', code=1)
        finally:
            os.close(fd)
        lock = repo / '.lock'
        lock.unlink()
        self._restore_cli('latest-complete', '--preview', code=1)
        self._restore_cli('latest-complete', '--check-to', self.root / 'never', code=1)
        self.assertFalse(lock.exists())
        lock.touch(mode=0o600)
        (repo / fb.REPO_ID).write_text('f' * 32)
        self._restore_cli('latest-complete', '--preview', code=1)
        self._restore_cli('latest-complete', '--to', self.root / 'never', code=1)
        self.assertFalse((self.root / 'never').exists())

    def test_restore_whole_snapshot_and_compare(self):
        self.configure()
        name = fb.run_backup(self.paths, now=at(1))[1]['snapshot']
        (self.docs / 'a.txt').write_text('edited')
        (self.docs / 'sub/b.txt').unlink()
        (self.docs / 'added.txt').write_text('added later')
        before = (self.docs / 'a.txt').read_text()
        target = self.root / 'restored'
        result = fb.restore(self.paths, name, None, str(target))
        self.assertEqual((self.docs / 'a.txt').read_text(), before)
        docs = next(item for item in result['items'] if item['original'] == str(self.docs))
        self.assertEqual(Path(docs['restored']).name, fb.source_key(str(self.docs)))
        self.assertEqual((Path(docs['restored']) / 'a.txt').read_text(), 'alpha')
        self.assertEqual(docs['diff']['changed'], ['a.txt'])
        self.assertEqual(docs['diff']['removed'], ['sub/b.txt'])
        self.assertIn('added.txt', docs['diff']['added'])
        self.assertIn('pipe', docs['diff']['added'])
        self.assertFalse(docs['diff']['originalMissing'])
        pics = next(item for item in result['items'] if item['original'] == str(self.pics))
        self.assertEqual((pics['diff']['changedCount'], pics['diff']['unchangedFiles']), (0, 1))
        self.assertEqual(result['files'], 3)

    def test_restore_single_path_by_original_or_snapshot_path(self):
        self.configure()
        name = fb.run_backup(self.paths, now=at(1))[1]['snapshot']
        (self.docs / 'sub/b.txt').write_text('beta 2')
        one = fb.restore(self.paths, name, str(self.docs / 'sub/b.txt'), str(self.root / 'r1'))
        self.assertEqual((self.root / 'r1/b.txt').read_text(), 'beta')
        self.assertEqual(one['items'][0]['diff']['changed'], ['.'])
        key = fb.source_key(str(self.docs))
        two = fb.restore(self.paths, name, key + '/sub', str(self.root / 'r2'))
        self.assertEqual((self.root / 'r2/sub/b.txt').read_text(), 'beta')
        self.assertEqual(two['items'][0]['original'], str(self.docs / 'sub'))
        self.assertEqual(two['items'][0]['diff']['changed'], ['b.txt'])
        (self.docs / 'a.txt').unlink()
        three = fb.restore(self.paths, name, str(self.docs / 'a.txt'), str(self.root / 'r3'))
        self.assertTrue(three['items'][0]['diff']['originalMissing'])
        self.assertEqual(three['items'][0]['diff']['removed'], ['.'])

    def test_restore_never_writes_into_originals_or_existing_files(self):
        self.configure()
        name = fb.run_backup(self.paths, now=at(1))[1]['snapshot']
        for destination in (self.docs, self.docs / 'restore-here', self.pics / 'x',
                            self.disk / fb.REPO / 'x', self.root / 'home'):
            with self.assertRaises(fb.BackupError):
                fb.restore(self.paths, name, None, str(destination))
        self.assertFalse((self.docs / 'restore-here').exists())
        busy = self.root / 'busy'
        busy.mkdir()
        (busy / 'keep.txt').write_text('mine')
        with self.assertRaisesRegex(fb.BackupError, 'new or empty'):
            fb.restore(self.paths, name, None, str(busy))
        for bad in ('../etc', fb.source_key(str(self.docs)) + '/../x', 'unknown/a.txt', '/etc/passwd'):
            with self.assertRaises(fb.BackupError):
                fb.restore(self.paths, name, bad, str(self.root / 'never'))
        with self.assertRaisesRegex(fb.BackupError, 'invalid snapshot'):
            fb.restore(self.paths, '../snap', None, str(self.root / 'never'))
        with self.assertRaisesRegex(fb.BackupError, 'no such snapshot'):
            fb.restore(self.paths, '20991231T000000Z', None, str(self.root / 'never'))

    def test_restore_requires_connected_target(self):
        self.configure()
        name = fb.run_backup(self.paths, now=at(1))[1]['snapshot']
        os.rename(self.disk, self.root / 'media/away')
        with self.assertRaisesRegex(fb.BackupError, 'not connected'):
            fb.restore(self.paths, name, None, str(self.root / 'r'))

    def test_restore_file_rejects_fifo_without_blocking(self):
        src = self.root / 'restore-source'
        dst = self.root / 'restore-destination'
        src.mkdir()
        dst.mkdir()
        os.mkfifo(src / 'file')
        script = """
import os
import sys
import file_backup as fb
src = os.open(sys.argv[1], fb.DIR_FLAGS)
dst = os.open(sys.argv[2], fb.DIR_FLAGS)
try:
    try:
        fb._restore_file(src, dst, 'file', 0o600, 0)
    except fb.BackupError as exc:
        assert 'unexpected file type' in str(exc)
    else:
        raise AssertionError('FIFO accepted')
finally:
    os.close(dst)
    os.close(src)
"""
        subprocess.run([sys.executable, '-B', '-c', script, str(src), str(dst)],
                       cwd=Path(fb.__file__).resolve().parent, check=True, timeout=5)
        self.assertEqual(list(dst.iterdir()), [])

    # -- timer -------------------------------------------------------------

    def test_install_and_remove_timer_files_only(self):
        self.configure(schedule='weekly')
        script = self.root / 'odd 100% $dir/file_backup.py'
        environ = {'XDG_CONFIG_HOME': str(self.root / 'config'), 'XDG_STATE_HOME': str(self.root / 'state')}
        with patch('subprocess.run') as run, patch('os.system') as system:
            result = fb.install_timer(self.paths, script=str(script), python='/usr/bin/python3', environ=environ)
            run.assert_not_called()
            system.assert_not_called()
        service = Path(result['service']).read_text()
        timer = Path(result['timer']).read_text()
        self.assertTrue(service.startswith(fb.UNIT_MARKER))
        self.assertIn('ExecStart="/usr/bin/python3" "-B" "%s" "run" "--scheduled"'
                      % str(script).replace('%', '%%').replace('$', '$$'), service)
        self.assertIn('Environment="XDG_STATE_HOME=%s"' % (self.root / 'state'), service)
        self.assertIn('OnCalendar=weekly', timer)
        self.assertIn('Persistent=true', timer)
        self.assertEqual(result['nextSteps'][-1], 'systemctl --user enable --now marshmallow-file-backup.timer')
        wants = self.paths.units / 'timers.target.wants'
        wants.mkdir()
        os.symlink(result['timer'], wants / 'marshmallow-file-backup.timer')
        with self.assertRaisesRegex(fb.BackupError, 'disable'):
            fb.remove_timer(self.paths)
        (wants / 'marshmallow-file-backup.timer').unlink()
        self.assertEqual(len(fb.remove_timer(self.paths)['removed']), 2)
        self.assertFalse(Path(result['service']).exists())
        self.assertEqual(fb.remove_timer(self.paths), {'removed': [], 'nextSteps': []})

    def test_timer_refuses_manual_and_foreign_units(self):
        self.configure(schedule='manual')
        with self.assertRaisesRegex(fb.BackupError, 'manual'):
            fb.install_timer(self.paths, script='/opt/x/file_backup.py', python='/usr/bin/python3', environ={})
        self.configure(schedule='daily')
        self.paths.units.mkdir(parents=True)
        foreign = self.paths.units / 'marshmallow-file-backup.service'
        foreign.write_text('[Service]\nExecStart=/bin/true\n')
        with self.assertRaisesRegex(fb.BackupError, 'not written by this tool'):
            fb.install_timer(self.paths, script='/opt/x/file_backup.py', python='/usr/bin/python3', environ={})
        with self.assertRaisesRegex(fb.BackupError, 'not written by this tool'):
            fb.remove_timer(self.paths)
        self.assertEqual(foreign.read_text(), '[Service]\nExecStart=/bin/true\n')

    def _units(self):
        self.configure()
        return fb.install_timer(self.paths)

    def _show(self, **timer):
        def show(argv, **kwargs):
            self.assertEqual(argv[:4], ['/usr/bin/systemctl', '--user', '--no-pager', 'show'])
            self.assertLessEqual(kwargs['timeout'], 3)
            self.assertEqual(kwargs['env']['TZ'], 'UTC')
            self.assertEqual(kwargs['env']['LC_ALL'], 'C')
            unit = argv[-1]
            self.assertIn(unit, (fb.UNIT + '.service', fb.UNIT + '.timer'))
            fields = dict(Id=unit, LoadState='loaded', NeedDaemonReload='no',
                          DropInPaths='', FragmentPath=str(self.paths.units / unit))
            if unit.endswith('.timer'):
                fields.update(UnitFileState='enabled', ActiveState='active', SubState='waiting',
                              NextElapseUSecRealtime='Thu 2026-12-03 03:00:00 UTC')
                fields.update(timer)
            return subprocess.CompletedProcess(argv, 0, ''.join(f'{k}={v}\n' for k, v in fields.items()))
        return patch('subprocess.run', side_effect=show)

    def test_timer_files_versus_actual_schedule(self):
        self._units()
        fb.run_backup(self.paths, now=at(1))
        with patch('subprocess.run') as run:
            status = fb.status(self.paths, now=at(2))
            run.assert_not_called()
        self.assertTrue(status['timerInstalled'])
        self.assertEqual(status['timer']['state'], 'not-checked')
        self.assertIsNone(status['timer']['nextTrigger'])
        before = {p: p.read_bytes() for p in (self.paths.config, self.paths.state, *self.paths.units.iterdir())}
        with self._show():
            status = fb.status(self.paths, now=at(2), check_timer=True)
        self.assertEqual(status['nextDue'], '2026-12-02T03:00:00Z')
        self.assertEqual(status['timer']['state'], 'scheduled')
        self.assertEqual(status['timer']['nextTrigger'], '2026-12-03T03:00:00Z')
        self.assertEqual(before, {p: p.read_bytes() for p in before})

    def test_timer_stale_install_or_schedule_never_executes_stored_command(self):
        self.configure()
        old = self.root / 'old space % $/file_backup.py'
        old.parent.mkdir()
        old.write_text('raise AssertionError')
        fb.install_timer(self.paths, script=old)
        old.rename(self.root / 'moved.py')
        with patch('subprocess.run') as run:
            self.assertEqual(fb.status(self.paths, check_timer=True)['timer']['state'], 'service-mismatch')
            files = self._units()
            self.configure(schedule='weekly')
            self.assertEqual(fb.status(self.paths, check_timer=True)['timer']['state'], 'timer-mismatch')
            Path(files['service']).unlink()
            self.assertEqual(fb.status(self.paths, check_timer=True)['timer']['state'], 'service-missing')
            Path(files['service']).symlink_to(self.secret)
            self.assertEqual(fb.status(self.paths, check_timer=True)['timer']['state'], 'unit-unreadable')
            run.assert_not_called()

    def test_timer_disabled_inactive_or_no_trigger(self):
        self._units()
        for changes, state in [({'UnitFileState': 'disabled'}, 'disabled'),
                               ({'ActiveState': 'inactive', 'SubState': 'dead'}, 'inactive'),
                               ({'NeedDaemonReload': 'yes'}, 'reload-needed'),
                               ({'DropInPaths': '/etc/user/override.conf'}, 'unit-override'),
                               ({'NextElapseUSecRealtime': ''}, 'unknown'),
                               ({'NextElapseUSecRealtime': 'n/a'}, 'unknown'),
                               ({'NextElapseUSecRealtime': 'Tue 2026-12-01 03:00:00 UTC'}, 'unknown')]:
            with self.subTest(changes=changes), self._show(**changes):
                report = fb.status(self.paths, now=at(2), check_timer=True)['timer']
                self.assertEqual(report['state'], state)
                self.assertIsNone(report['nextTrigger'])

    def test_manager_unavailable_is_not_disabled_or_a_backup_failure(self):
        self._units()
        for error in (FileNotFoundError(), subprocess.TimeoutExpired('systemctl', 2),
                      subprocess.CalledProcessError(1, 'systemctl')):
            with patch('subprocess.run', side_effect=error):
                report = fb.status(self.paths, check_timer=True)
                self.assertEqual(report['alert'], 'never-run')
                self.assertEqual(report['timer']['state'], 'unknown')
                self.assertIsNone(report['timer']['nextTrigger'])

    def test_no_timer_or_manual_schedule_never_probes_manager(self):
        with patch('subprocess.run') as run:
            self.configure()
            self.assertEqual(fb.status(self.paths, check_timer=True)['timer']['state'], 'timer-missing')
            self.configure(schedule='manual')
            self.assertEqual(fb.status(self.paths, check_timer=True)['timer']['state'], 'manual')
            run.assert_not_called()

    # -- command line ------------------------------------------------------

    def _cli(self, *argv):
        if os.getuid() == 0:
            self.skipTest('the command line refuses root')
        environ = {'HOME': str(self.root / 'home'), 'XDG_CONFIG_HOME': str(self.root / 'config'),
                   'XDG_STATE_HOME': str(self.root / 'state')}
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = fb.main(list(argv), environ=environ)
        return code, out.getvalue(), err.getvalue()

    def test_scheduled_cli_emits_only_a_fixed_outcome(self):
        def check(code, outcome):
            with self.subTest(outcome=outcome):
                actual, out, err = self._cli('run', '--scheduled')
                self.assertEqual(actual, code)
                self.assertEqual(out if code == 1 else err, '')
                self.assertEqual(json.loads(err if code == 1 else out), {'result': outcome})

        self.configure(schedule='manual')
        check(0, 'skipped')
        self.configure()
        check(0, 'success')
        document = self.docs / '개인 문서.txt'
        document.write_text('changed')
        with self._interrupt_read(document):
            check(2, 'partial')
        with self._interrupt_read(document):
            code, out, err = self._cli('run')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(json.loads(out)['target'], str(self.disk))
        self.assertEqual(json.loads(out)['errorPaths'], [{'path': document.name, 'error': 'EIO'}])

        self.docs.rename(self.root / 'moved')
        check(1, 'failure')
        code, out, err = self._cli('run')
        self.assertEqual((code, out), (1, ''))
        self.assertIn(str(self.docs), err)
        self.disk.rename(self.root / 'disconnected')
        check(75, 'missing')

    def test_scheduled_cli_rejects_unknown_outcome_text(self):
        with patch.object(fb, 'run_backup', return_value=(0, {'result': str(self.docs)})):
            code, out, err = self._cli('run', '--scheduled')
        self.assertEqual((code, out), (1, ''))
        self.assertEqual(json.loads(err), {'result': 'failure'})

    def test_scheduled_cli_never_prints_a_traceback_for_bad_configuration(self):
        config = self.configure()
        config['schedule'] = [str(self.docs)]
        self.paths.config.write_text(json.dumps(config))
        code, out, err = self._cli('run', '--scheduled')
        self.assertEqual((code, out), (1, ''))
        self.assertEqual(json.loads(err), {'result': 'failure'})

    def test_cli_json_and_exit_codes(self):
        call = self._cli
        code, out, _ = call('configure', '--source', str(self.docs), '--target', str(self.root / 'none'),
                            '--schedule', 'daily', '--keep', '5')
        self.assertEqual((code, json.loads(out)['keep']), (0, 5))
        code, out, _ = call('run')
        self.assertEqual((code, json.loads(out)['result']), (fb.EXIT_MISSING, 'missing'))
        call('configure', '--target', str(self.disk))
        code, out, _ = call('run')
        snapshot = json.loads(out)['snapshot']
        self.assertEqual(code, 0)
        code, out, _ = call('status')
        self.assertEqual(json.loads(out)['snapshots'][0]['id'], snapshot)
        with patch('subprocess.run') as run:
            self.assertEqual(call('install-timer')[0], 0)
            self.assertEqual(json.loads(call('status')[1])['timer']['state'], 'not-checked')
            run.assert_not_called()
        with patch('subprocess.run', side_effect=FileNotFoundError()) as run:
            code, out, _ = call('status', '--check-timer')
            self.assertEqual((code, json.loads(out)['timer']['state']), (0, 'unknown'))
            run.assert_called_once()
        code, out, _ = call('restore', snapshot, str(self.docs / 'a.txt'), '--to', str(self.root / 'out'))
        self.assertEqual((code, json.loads(out)['items'][0]['diff']['unchangedFiles']), (0, 1))
        code, out, err = call('restore', snapshot, '--to', str(self.docs / 'x'))
        self.assertEqual((code, out), (1, ''))
        self.assertIn('개인 파일 백업', err)


if __name__ == '__main__':
    unittest.main()
