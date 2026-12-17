"""Personal file backup: snapshots, missing targets, restore comparison and timer files."""
import contextlib
import datetime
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

    def test_cli_json_and_exit_codes(self):
        if os.getuid() == 0:
            self.skipTest('the command line refuses root')
        environ = {'HOME': str(self.root / 'home'), 'XDG_CONFIG_HOME': str(self.root / 'config'),
                   'XDG_STATE_HOME': str(self.root / 'state')}

        def call(*argv):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = fb.main(list(argv), environ=environ)
            return code, out.getvalue(), err.getvalue()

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
