# SPDX-License-Identifier: MIT
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.compat.catalog import Catalog
from apps.compat.core import CompatError, make_plan, validate_plan_identity
from apps.compat.experience import History, plan_digest
from apps.compat.tests.test_elf_launch import elf


class RegistrationRepairTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.engine = self.file('runtime', b'fixture')
        self.target = self.file('tool.py', b'print(1)')
        self.store = Catalog(self.root / 'catalog', planner=self.plan)
        self.app = self.store.add('Tool', 'python', str(self.target))['id']
        self.euid = patch('os.geteuid', return_value=1000)
        self.euid.start()
        self.addCleanup(self.euid.stop)

    def file(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        path.chmod(0o700)
        return path

    def plan(self, engine, target, prefix=None, **kwargs):
        return make_plan(engine, target, prefix, lookup=lambda _: str(self.engine), **kwargs)

    def preview(self, app=None, engine='python', target=None, prefix=None, sysroot=None):
        return self.store.preview_repair(app or self.app, engine, str(target or self.target), prefix, sysroot=sysroot)

    def apply(self, preview):
        new = preview['proposed']
        return self.store.apply_repair(preview['id'], new['engine'], new['target'], new['prefix'],
                                       sysroot=new.get('sysroot'), digest=preview['digest'])

    def test_updated_app_repair_preserves_id_history_and_invalidates_approval(self):
        old_plan = self.store.plan(self.app)
        History(self.store).append(self.app, plan_digest(old_plan), 0, 20)
        self.target.write_text('print(2)')
        with self.assertRaises(CompatError):
            self.store.plan(self.app)
        detail = self.store.repair_info(self.app)
        self.assertEqual(detail['checks']['target'], 'changed')
        path = self.store.root / (self.app + '.json')
        old = path.read_bytes()
        with patch('apps.compat.core.subprocess.run') as run:
            p = self.preview()
            self.assertEqual(path.read_bytes(), old)
            self.assertTrue(p['changes']['target_identity'])
            self.assertTrue(self.apply(p)['changed'])
            run.assert_not_called()
        self.assertEqual(self.store.list()['apps'], [{'id': self.app, 'name': 'Tool', 'engine': 'python'}])
        rows = History(self.store).view(self.app)['runs']
        self.assertEqual(len(rows), 1)
        self.assertFalse(rows[0]['current_plan'])
        with self.assertRaises(CompatError):
            validate_plan_identity(old_plan)
        validate_plan_identity(self.store.plan(self.app))
        with self.assertRaises(CompatError):
            self.apply(p)

    def test_missing_target_relocation_and_engine_change(self):
        self.target.unlink()
        self.assertEqual(self.store.repair_info(self.app)['checks']['target'], 'missing-or-unreadable')
        new = self.file('new.rb', b'puts 1')
        p = self.preview(engine='ruby', target=new)
        self.assertTrue(p['changes']['engine'])
        self.assertTrue(self.apply(p)['changed'])
        self.assertEqual(self.store.plan(self.app).engine, 'ruby')
        self.assertEqual(self.store.plan(self.app).argv[-1], str(new))

    def test_plan_change_and_catalog_change_rejected(self):
        new = self.file('new.py', b'print(3)')
        p = self.preview(target=new)
        new.write_text('changed')
        with self.assertRaises(CompatError):
            self.apply(p)
        p = self.preview(target=new)
        self.engine.write_bytes(b'changed runtime')
        with self.assertRaises(CompatError):
            self.apply(p)
        p = self.preview(target=new)
        self.store.remove(self.app)
        with self.assertRaises(CompatError):
            self.apply(p)
        self.assertEqual(self.store.list()['apps'], [])

    def test_noop_does_not_replace_record_and_tampering_rejected(self):
        path = self.store.root / (self.app + '.json')
        before = path.stat()
        p = self.preview()
        self.assertFalse(p['changed'])
        self.assertFalse(self.apply(p)['changed'])
        self.assertEqual(path.stat().st_ino, before.st_ino)
        p = self.preview(target=self.file('other.py', b'x'))
        p['digest'] = '0' * 64
        with self.assertRaises(CompatError):
            self.apply(p)
        self.assertEqual(path.stat().st_ino, before.st_ino)

    def test_sysroot_replacement_and_old_schema(self):
        app = self.file('arm.elf', elf(183, interpreter='/lib/ld.so'))
        self.file('guest/lib/ld.so', elf(183))
        guest = self.root / 'guest'
        app_id = self.store.add('ARM', 'qemu-aarch64', str(app), sysroot=str(guest))['id']
        guest.rename(self.root / 'old')
        self.file('guest/lib/ld.so', elf(183))
        self.assertEqual(self.store.repair_info(app_id)['checks']['sysroot'], 'changed')
        p = self.preview(app=app_id, engine='qemu-aarch64', target=app, sysroot=str(guest))
        self.assertTrue(p['changes']['sysroot_identity'])
        self.apply(p)
        self.assertEqual(self.store.plan(app_id).argv[2], str(guest))
        self.assertEqual(self.store.repair_info(app_id)['checks']['sysroot'], 'matched')
        p = self.preview(app=app_id, engine='qemu-aarch64', target=app)
        self.apply(p)
        self.assertIsNone(self.store.repair_info(app_id)['current']['sysroot'])
        self.assertEqual(self.store.plan(app_id).argv, (str(self.engine), str(app)))

    def test_reject_install_auto_invalid_engine_and_root(self):
        for engine, target in [('auto', self.target), ('apk', self.file('app.apk', b'fixture')),
                               ('missing', self.target), ('python', self.root)]:
            with self.subTest(engine=engine), self.assertRaises(CompatError):
                self.preview(engine=engine, target=target)
        p = self.preview(target=self.file('other.py', b'fixture'))
        with patch('os.geteuid', return_value=0), self.assertRaises(CompatError):
            self.apply(p)

    def test_write_failure_keeps_old_record(self):
        p = self.preview(target=self.file('new.py', b'fixture'))
        path = self.store.root / (self.app + '.json')
        old = path.read_bytes()
        with patch('apps.compat.catalog.os.replace', side_effect=OSError('disk error')), self.assertRaises(CompatError):
            self.apply(p)
        self.assertEqual(path.read_bytes(), old)
        self.assertEqual(list(self.store.root.iterdir()), [path])

    def test_repair_stale_record_replacement_even_same_json(self):
        p = self.preview(target=self.file('new.py', b'fixture'))
        path = self.store.root / (self.app + '.json')
        other = path.with_suffix('.tmp')
        other.write_bytes(path.read_bytes())
        other.chmod(0o600)
        other.replace(path)
        with self.assertRaises(CompatError):
            self.apply(p)

    def test_audit_does_not_read_missing_paths_or_run_programs(self):
        other = self.file('other.py', b'print(1)')
        second = self.store.add('Other', 'python', str(other))['id']
        self.target.unlink()
        (self.store.root / ('c' * 32 + '.json')).write_text('invalid')
        with patch('apps.compat.core.subprocess.run') as run:
            audit = self.store.audit()
            run.assert_not_called()
        self.assertEqual(audit['counts'], {'matched': 1, 'needs-repair': 1, 'invalid': 1})
        self.assertEqual({r['id']: r['status'] for r in audit['apps']},
                         {self.app: 'needs-repair', second: 'matched'})
        self.assertNotIn(str(self.root), str(audit))
        empty = Catalog(self.root / 'absent').audit()
        self.assertEqual(empty['apps'], [])
        self.assertFalse((self.root / 'absent').exists())

    def test_hardened_catalog_rejects_fifo_and_symlink(self):
        path = self.store.root / (self.app + '.json')
        raw = path.read_bytes()
        path.unlink()
        os.mkfifo(path, 0o600)
        with self.assertRaises(CompatError):
            self.store.repair_info(self.app)
        path.unlink()
        other = self.file('outside.json', raw)
        path.symlink_to(other)
        with self.assertRaises(CompatError):
            self.store.repair_info(self.app)

    def test_root_replaced_during_preview_cannot_use_pinned_old_record(self):
        new = self.file('new.py', b'print(3)')
        def replaced(*args, **kwargs):
            plan = self.plan(*args, **kwargs)
            self.store.root.rename(self.root / 'old-catalog')
            self.store.root.mkdir(mode=0o700)
            return plan
        self.store.planner = replaced
        with self.assertRaises(CompatError):
            self.preview(target=new)
        self.assertEqual(self.store.list()['apps'], [])
        self.assertTrue((self.root / 'old-catalog' / (self.app + '.json')).is_file())

    def test_migrating_away_from_wine_drops_recipe_with_explicit_warning(self):
        # The test targets the registration contract, not Wine process setup.
        from apps.compat.core import guarded_plan
        prefix = self.root / 'prefix'
        prefix.mkdir(mode=0o700)
        exe = self.file('app.exe', b'MZ')
        def planner(engine, target, prefix=None, **kwargs):
            if engine == 'wine':
                return guarded_plan('wine', 'launch', (str(self.engine), target),
                                    (('WINEPREFIX', prefix),), target=target, prefix=prefix)
            return self.plan(engine, target, prefix, **kwargs)
        self.store.planner = planner
        app_id = self.store.add('Wine', 'wine', str(exe), str(prefix))['id']
        recipe = {'graphics': 'builtin', 'debug': 'quiet', 'hud': 'fps', 'dxvk_fps': 60}
        revision = self.store.configure(app_id, app_id, recipe)['revision']
        exe.write_bytes(b'MZ changed')
        p = self.preview(app=app_id, engine='wine', target=exe, prefix=str(prefix))
        self.assertEqual(p['recipe_action'], 'preserve')
        self.apply(p)
        saved = self.store.recipe(app_id)
        self.assertEqual(saved['recipe'], recipe)
        self.assertNotEqual(saved['revision'], revision)
        p = self.preview(app=app_id, engine='python')
        self.assertEqual(p['recipe_action'], 'drop')
        self.apply(p)
        with self.assertRaises(CompatError):
            self.store.recipe(app_id)


if __name__ == '__main__':
    unittest.main()
