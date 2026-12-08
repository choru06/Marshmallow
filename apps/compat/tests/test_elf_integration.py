# SPDX-License-Identifier: MIT
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.compat import core
from apps.compat.catalog import Catalog
from apps.compat.__main__ import main
from apps.compat.tests.test_elf_launch import elf


class ELFIntegrationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.engine = self.file('emulator', b'fixture')
        self.target = self.file('app.elf', elf(183, interpreter='/lib/ld.so'))
        self.guest = self.root / 'guest'
        self.loader = self.file('guest/lib/ld.so', elf(183))
        self.store = Catalog(self.root / 'catalog', planner=self.plan)

    def file(self, path, content):
        path = self.root / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        path.chmod(0o700)
        return path

    def plan(self, engine, target, prefix=None, **kwargs):
        return core.make_plan(engine, str(target), prefix, lookup=lambda _: str(self.engine), **kwargs)

    def test_native_candidate_not_auto_and_approved_direct_execution(self):
        target = self.file('native.elf', elf())
        with patch('apps.compat.inspect.platform.machine', return_value='x86_64'), patch(
                'apps.compat.core.subprocess.run') as run:
            route = core.routes(str(target), lookup=lambda _: None)
            self.assertIsNone(route['auto_engine'])
            self.assertEqual(route['recommendation']['engine'], 'native-elf')
            self.assertTrue(route['recommendation']['native_ready'])
            plan = self.plan('native-elf', target)
            self.assertEqual(plan.argv, (str(target),))
            app = self.store.add('Native', 'native-elf', str(target))
            self.assertEqual(self.store.plan(app['id']).argv, plan.argv)
            run.assert_not_called()
            with patch('apps.compat.core.os.geteuid', return_value=1000):
                run.return_value.returncode = 6
                self.assertEqual(core.execute(plan), 6)
                self.assertEqual(run.call_args.args[0], (str(target),))
                self.assertFalse(run.call_args.kwargs['shell'])
                run.reset_mock()
                target.chmod(0o4700)
                with self.assertRaises(core.CompatError):
                    core.execute(plan)
                run.assert_not_called()

    def test_explicit_guest_and_legacy_paths(self):
        plan = self.plan('qemu-aarch64', self.target, sysroot=str(self.guest))
        self.assertEqual(plan.argv, (str(self.engine), '-L', str(self.guest), str(self.target)))
        self.assertEqual(dict(plan.environment), {'QEMU_LD_PREFIX': str(self.guest)})
        self.assertIn(str(self.loader), {x[0] for x in plan.identities})
        self.assertEqual(self.plan('qemu-aarch64', self.target).argv, (str(self.engine), str(self.target)))
        for engine in ('box64', 'fex', 'native-elf', 'qemu-x86_64'):
            with self.subTest(engine=engine), self.assertRaises(core.CompatError):
                self.plan(engine, self.target, sysroot=str(self.guest))

    def test_registry_persistence_deduplication_and_changed_root(self):
        a = self.store.add('Guest', 'qemu-aarch64', str(self.target), sysroot=str(self.guest))
        same = self.store.add('Guest', 'qemu-aarch64', str(self.target), sysroot=str(self.guest), reuse_existing=True)
        self.assertEqual(a['id'], same['id'])
        self.file('other/lib/ld.so', elf(183))
        b = self.store.add('Guest', 'qemu-aarch64', str(self.target), sysroot=str(self.root / 'other'), reuse_existing=True)
        self.assertNotEqual(a['id'], b['id'])
        legacy = self.store.add('Guest legacy', 'qemu-aarch64', str(self.target), reuse_existing=True)
        self.assertNotIn(legacy['id'], (a['id'], b['id']))
        reopened = Catalog(self.store.root, planner=self.plan)
        self.assertEqual(reopened.plan(a['id']).argv[2], str(self.guest))
        self.assertEqual(reopened.diagnose(a['id'], lookup=lambda _: None)['sysroot']['status'], 'loader-reviewed')
        self.guest.rename(self.root / 'old')
        self.file('guest/lib/ld.so', elf(183))
        with self.assertRaises(core.CompatError):
            reopened.plan(a['id'])

    def test_loader_changed_after_approval_blocks_execute(self):
        plan = self.plan('qemu-aarch64', self.target, sysroot=str(self.guest))
        self.loader.write_bytes(elf(62))
        with patch('apps.compat.core.os.geteuid', return_value=1000), patch('apps.compat.core.subprocess.run') as run:
            with self.assertRaises(core.CompatError):
                core.execute(plan)
            run.assert_not_called()

    def test_preflight_without_engine_and_no_execution(self):
        with contextlib.redirect_stdout(io.StringIO()) as out, patch('apps.compat.core.subprocess.run') as run:
            self.assertEqual(main(['runtime', 'check-sysroot', str(self.target), str(self.guest)]), 0)
            run.assert_not_called()
        data = json.loads(out.getvalue())
        self.assertEqual(data['loader'], str(self.loader))
        self.assertEqual(data['verification'], 'loader-metadata-only')


if __name__ == '__main__':
    unittest.main()
