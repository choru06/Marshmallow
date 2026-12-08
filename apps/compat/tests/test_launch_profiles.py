# SPDX-License-Identifier: MIT
import os
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.compat.catalog import Catalog
from apps.compat.core import CompatError, make_plan, execute, validate_plan_identity
from apps.compat.experience import plan_digest
from apps.compat.launch_profile import LaunchProfile, profiled_plan, parse_profile_json


class LaunchProfileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.target = self.root / 'tool.py'
        self.target.write_text('print(1)')
        self.cwd = self.root / 'work'
        self.cwd.mkdir()
        self.store = Catalog(self.root / 'catalog')
        p = patch('os.geteuid', return_value=1000)
        p.start()
        self.addCleanup(p.stop)

    def profile(self, args=(), cwd=None, venv=None):
        return {'args': list(args), 'cwd': str(cwd) if cwd else None, 'venv': str(venv) if venv else None}

    def venv(self):
        root = self.root / 'venv'
        (root / 'bin').mkdir(parents=True)
        (root / 'pyvenv.cfg').write_text('home = /usr/bin\n')
        (root / 'bin/python').symlink_to('/usr/bin/python3' if os.getuid() == 0 else sys.executable)
        return root

    def test_literal_arguments_and_cwd(self):
        args = ['--output', '한글 file', '$(not-executed)', '']
        plan = profiled_plan(make_plan, 'python', str(self.target), None, profile=self.profile(args, self.cwd))
        self.assertEqual(plan.argv[-1], str(self.target))
        self.assertEqual(plan.public()['argv'][-4:], args)
        self.assertEqual(plan.public()['cwd'], str(self.cwd))
        with patch('apps.compat.core.subprocess.run') as run:
            run.return_value.returncode = 7
            self.assertEqual(execute(plan), 7)
            self.assertEqual(run.call_args.args[0], plan.argv + tuple(args))
            self.assertFalse(run.call_args.kwargs['shell'])
            self.assertEqual(run.call_args.kwargs['cwd'], str(self.cwd))

    def test_reject_invalid_profile_and_install(self):
        for bad in ({'args': 'string', 'cwd': None, 'venv': None}, self.profile(['\x00']),
                    self.profile(['a'] * 33), self.profile(['x' * 2049]), self.profile(cwd='relative'),
                    {'args': [], 'cwd': None, 'venv': None, 'env': {'PATH': '/tmp'}}):
            with self.subTest(bad=bad), self.assertRaises(CompatError):
                LaunchProfile.parse(bad)
        with self.assertRaises(CompatError):
            profiled_plan(make_plan, 'android', 'com.example.app', None, profile=self.profile(['x']))
        with self.assertRaises(CompatError):
            profiled_plan(make_plan, 'python', str(self.target), None, profile=self.profile(cwd=self.target))

    def test_venv_uses_literal_symlink_and_no_system_lookup(self):
        root = self.venv()
        def planner(*a, **kw):
            return make_plan(*a, lookup=lambda _: None, **kw)
        plan = profiled_plan(planner, 'python', str(self.target), None, profile=self.profile(venv=root))
        self.assertEqual(plan.argv, (str(root / 'bin/python'), '-E', '-s', str(self.target)))
        self.assertEqual(plan.python_venv, str(root))
        validate_plan_identity(plan)
        (root / 'pyvenv.cfg').write_text('home = changed\n')
        with self.assertRaises(CompatError):
            validate_plan_identity(plan)

    def test_venv_rejects_external_bin_cfg_and_wrong_engine(self):
        root = self.venv()
        cfg = root / 'pyvenv.cfg'
        cfg.unlink()
        cfg.symlink_to(self.target)
        with self.assertRaises(CompatError):
            profiled_plan(make_plan, 'python', str(self.target), None, profile=self.profile(venv=root))
        with self.assertRaises(CompatError):
            profiled_plan(make_plan, 'node', str(self.target), None, profile=self.profile(venv=root))

    def test_catalog_profile_roundtrip_and_stale_cwd(self):
        p = self.profile(['--flag'], self.cwd)
        app = self.store.add('Tool', 'python', str(self.target), profile=p)['id']
        before = self.store.plan(app)
        self.assertEqual(before.arguments, ('--flag',))
        self.assertEqual(self.store.repair_info(app)['current']['profile'], p)
        self.cwd.rename(self.root / 'old')
        self.cwd.mkdir()
        with self.assertRaises(CompatError):
            self.store.plan(app)
        self.assertEqual(self.store.audit()['counts']['needs-repair'], 1)
        review = self.store.preview_repair(app, 'python', str(self.target))
        self.assertTrue(review['changed'])
        self.store.apply_repair(app, 'python', str(self.target), digest=review['digest'])
        self.assertEqual(self.store.plan(app).arguments, ('--flag',))
        self.assertNotEqual(plan_digest(before), plan_digest(self.store.plan(app)))

    def test_profile_update_repair_stale_and_reset(self):
        app = self.store.add('Tool', 'python', str(self.target))['id']
        initial = self.store.plan(app)
        p = self.profile(['first'], self.cwd)
        review = self.store.preview_repair(app, 'python', str(self.target), profile=p)
        with self.assertRaises(CompatError):
            self.store.apply_repair(app, 'python', str(self.target), profile=self.profile(['second']), digest=review['digest'])
        self.store.apply_repair(app, 'python', str(self.target), profile=p, digest=review['digest'])
        with self.assertRaises(CompatError):
            validate_plan_identity(initial)
        empty = self.profile()
        review = self.store.preview_repair(app, 'python', str(self.target), profile=empty)
        self.store.apply_repair(app, 'python', str(self.target), profile=empty, digest=review['digest'])
        self.assertEqual(self.store.plan(app).arguments, ())
        self.assertIsNone(self.store.plan(app).cwd)

    def test_dedup_distinguishes_profiles_and_engine_change_requires_review(self):
        one = self.store.add('Tool', 'python', str(self.target), profile=self.profile(['a']), reuse_existing=True)
        two = self.store.add('Tool', 'python', str(self.target), profile=self.profile(['b']), reuse_existing=True)
        self.assertNotEqual(one['id'], two['id'])
        same = self.store.add('Tool', 'python', str(self.target), profile=self.profile(['a']), reuse_existing=True)
        self.assertEqual(one['id'], same['id'])
        with self.assertRaises(CompatError):
            self.store.preview_repair(one['id'], 'android', 'com.example.app')

    def test_wine_recipe_and_profile_survive_changes(self):
        from apps.compat.core import guarded_plan
        exe = self.root / 'app.exe'
        exe.write_bytes(b'MZ')
        prefix = self.root / 'prefix'
        prefix.mkdir(mode=0o700)
        def planner(engine, target, prefix=None, **kw):
            return guarded_plan(engine, 'launch', ('/usr/bin/true', target),
                                (('WINEPREFIX', prefix),), target=target, prefix=prefix)
        self.store.planner = planner
        app = self.store.add('Wine', 'wine', str(exe), str(prefix), profile=self.profile(['a'], self.cwd))['id']
        recipe = {'graphics': 'builtin', 'debug': 'quiet', 'hud': 'fps', 'dxvk_fps': 60}
        updated = self.store.configure(app, app, recipe)
        plan = self.store.plan(app)
        self.assertEqual(plan.arguments, ('a',))
        self.assertEqual(dict(plan.environment)['WINEDEBUG'], '-all')
        p = self.profile(['b'], self.cwd)
        review = self.store.preview_repair(app, 'wine', str(exe), str(prefix), profile=p)
        self.store.apply_repair(app, 'wine', str(exe), str(prefix), profile=p, digest=review['digest'])
        self.assertEqual(self.store.recipe(app)['recipe'], recipe)
        self.assertNotEqual(self.store.recipe(app)['revision'], updated['revision'])
        self.assertEqual(self.store.plan(app).arguments, ('b',))

    def test_qemu_sysroot_and_profile_coexist(self):
        from apps.compat.tests.test_elf_launch import elf
        target = self.root / 'arm.elf'
        target.write_bytes(elf(183, interpreter='/lib/ld.so'))
        guest = self.root / 'guest'
        (guest / 'lib').mkdir(parents=True)
        (guest / 'lib/ld.so').write_bytes(elf(183))
        self.store.planner = lambda *a, **kw: make_plan(*a, lookup=lambda _: '/usr/bin/true', **kw)
        app = self.store.add('ARM', 'qemu-aarch64', str(target), sysroot=str(guest),
                             profile=self.profile(['--flag'], self.cwd))['id']
        plan = self.store.plan(app)
        self.assertEqual(plan.argv[1:3], ('-L', str(guest)))
        self.assertEqual(plan.public()['argv'][-2:], [str(target), '--flag'])
        self.assertEqual(plan.cwd, str(self.cwd))
        validate_plan_identity(plan)

    def test_json_decoder_and_explicit_reset(self):
        self.assertIsNone(parse_profile_json(None))
        self.assertEqual(parse_profile_json('{"args":[],"cwd":null,"venv":null}'), self.profile())
        for bad in ('null', '[]', '{', '{"args":[],"args":[],"cwd":null,"venv":null}', ' ' * 32769):
            with self.subTest(bad=bad[:30]), self.assertRaises(CompatError):
                parse_profile_json(bad)

    def test_legacy_digest_unchanged(self):
        from dataclasses import asdict
        import hashlib, json
        plan = make_plan('python', str(self.target))
        data = asdict(plan)
        for k in ('arguments', 'cwd', 'python_venv'):
            del data[k]
        expected = hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=True, separators=(',', ':')).encode('ascii')).hexdigest()
        self.assertEqual(plan_digest(plan), expected)


if __name__ == '__main__':
    unittest.main()
