import os
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock, patch

from apps.compat.core import CompatError
from apps.compat.components import ComponentManager, candidates, read_log, VERBS


class Prefixes:
    def __init__(self, root):
        self.root = root

    @contextmanager
    def open_root(self):
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            yield fd
        finally:
            os.close(fd)

    @contextmanager
    def open_prefix(self, root, name):
        fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY, dir_fd=root)
        try:
            yield fd
        finally:
            os.close(fd)

    def checked_path(self, root, fd, name):
        return str(self.root / name)


class ComponentsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.prefix = root / 'test'
        self.prefix.mkdir(mode=0o700)
        (self.prefix / 'drive_c').mkdir()
        for name in ('system.reg', 'user.reg'):
            (self.prefix / name).write_text('registry')
        self.tools = {name: {'path': '/usr/bin/' + name, 'identity': [name, 1]} for name in ('wine', 'wineserver', 'winetricks')}
        self.backup = Mock()
        self.manager = ComponentManager(Prefixes(root), self.backup, resolve=lambda n: self.tools.get(n),
                                        binding=lambda *a: None, state=lambda fd: 'layout-present',
                                        wait=lambda *a, **k: ('ok', ''), terminal=lambda: True,
                                        tree_snapshot=lambda fd: sorted(str(p.relative_to(self.prefix)) for p in self.prefix.rglob('*')))
        patcher = patch('apps.compat.components.os.geteuid', return_value=1000)
        patcher.start()
        self.addCleanup(patcher.stop)

    def plan(self, verbs=('vcrun2022',)):
        return self.manager.plan('test', 'before', list(verbs))

    def apply(self, plan, runner=None, offline=True):
        return self.manager.apply('test', 'before', plan['verbs'], plan['digest'], offline=offline,
                                  runner=runner or Mock(return_value=Mock(returncode=0)))

    def test_mapping_is_specific_and_advisory(self):
        result = candidates({'kind':'pe','status':'parsed','libraries':['msvcr100.dll','vcruntime140_1.dll','d3dx9_43.dll','d3d12.dll','mscoree.dll']})
        self.assertEqual({r['verb'] for r in result}, {'vcrun2010','vcrun2022','d3dx9','vkd3d'})
        self.assertEqual(candidates({'kind':'elf','status':'parsed','libraries':['msvcr100.dll']}), [])

    def test_plan_is_deterministic_and_only_fixed_verbs(self):
        p = self.plan(('vkd3d','dxvk','vcrun2022','dxvk'))
        self.assertEqual(p['verbs'], ['vcrun2022','dxvk','vkd3d'])
        self.assertEqual(p, self.plan(tuple(reversed(p['verbs']))))
        self.assertEqual(p['argv'], ['/usr/bin/winetricks','--no-isolate','--optout',*p['verbs']])
        self.backup.create.assert_not_called()
        for bad in ([], ['--force'], ['../custom.verb'], ['dotnet48','dxvk'], ['not-real'], ['dxvk']*33):
            with self.subTest(bad=bad), self.assertRaises(CompatError):
                self.plan(bad)

    def test_apply_creates_and_verifies_backup_before_interactive_install(self):
        p = self.plan()
        order = []
        self.backup.create.side_effect = lambda *a, **k: order.append('backup')
        self.backup.verify.side_effect = lambda *a: order.append('verify')
        def runner(argv, **kw):
            order.append('run')
            self.assertEqual(argv, p['argv'])
            self.assertEqual(kw['env']['WINEPREFIX'], str(self.prefix))
            self.assertNotIn('WINEDLLOVERRIDES', kw['env'])
            self.assertFalse(kw['shell'])
            return Mock(returncode=7)
        result = self.apply(p, runner)
        self.assertEqual(order, ['backup','verify','run'])
        self.assertEqual(result['returncode'],7)
        self.assertFalse(result['compatibility_verified'])

    def test_stale_plan_before_backup_rejected(self):
        p = self.plan()
        (self.prefix / 'system.reg').write_text('changed registry')
        with self.assertRaises(CompatError):
            self.apply(p)
        self.backup.create.assert_not_called()

    def test_change_during_backup_prevents_run(self):
        p = self.plan()
        self.backup.create.side_effect = lambda *a, **k: (self.prefix / 'user.reg').write_text('changed')
        runner = Mock()
        with self.assertRaises(CompatError):
            self.apply(p, runner)
        runner.assert_not_called()

    def test_nested_change_during_backup_prevents_run(self):
        p = self.plan()
        self.backup.create.side_effect = lambda *a, **k: (self.prefix / 'drive_c' / 'new.dll').touch()
        runner = Mock()
        with self.assertRaises(CompatError):
            self.apply(p, runner)
        runner.assert_not_called()

    def test_busy_or_missing_tool_or_bound_prefix_blocks(self):
        p = self.plan()
        self.manager.wait = lambda *a, **k: ('timeout','')
        with self.assertRaises(CompatError):
            self.apply(p)
        self.backup.create.assert_not_called()
        self.manager.binding = lambda *a: object()
        with self.assertRaises(CompatError):
            self.plan()
        self.manager.binding = lambda *a: None
        del self.tools['wine']
        with self.assertRaises(CompatError):
            self.plan()

    def test_requires_terminal_offline_and_non_root(self):
        p = self.plan()
        with self.assertRaises(CompatError):
            self.apply(p, offline=False)
        self.manager.terminal = lambda: False
        with self.assertRaises(CompatError):
            self.apply(p)
        self.manager.terminal = lambda: True
        with patch('apps.compat.components.os.geteuid', return_value=0), self.assertRaises(CompatError):
            self.apply(p)
        self.backup.create.assert_not_called()

    def test_log_metadata_only_and_symlink_refused(self):
        path = self.prefix / 'winetricks.log'
        fd = os.open(self.prefix, os.O_RDONLY | os.O_DIRECTORY)
        try:
            self.assertEqual(read_log(fd)['status'], 'absent')
            path.write_text('vcrun2022\nunknown\ndxvk\n')
            self.assertEqual(read_log(fd)['recorded'], ['dxvk','vcrun2022'])
            path.unlink()
            path.symlink_to('system.reg')
            self.assertEqual(read_log(fd)['status'], 'unavailable')
        finally:
            os.close(fd)

    def test_backup_failure_no_installer(self):
        p = self.plan()
        self.backup.verify.side_effect = CompatError('failed')
        runner = Mock()
        with self.assertRaises(CompatError):
            self.apply(p, runner)
        runner.assert_not_called()


if __name__ == '__main__':
    unittest.main()
