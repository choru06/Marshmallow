# SPDX-License-Identifier: MIT
"""Registration updates must verify both the staged and installed inode."""
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from apps.compat.catalog import Catalog
from apps.compat.core import CompatError, make_plan
from apps.compat.recipes import WineRecipe


class RegistryReplacementTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.engine = self.root / 'runtime'
        self.engine.write_bytes(b'fixture')
        self.engine.chmod(0o700)
        self.target = self.root / 'app.exe'
        self.target.write_bytes(b'fixture')
        self.other = self.root / 'other.exe'
        self.other.write_bytes(b'replacement')
        self.prefix = self.root / 'prefix'
        self.prefix.mkdir(mode=0o700)
        self.euid = patch('os.geteuid', return_value=1000)
        self.euid.start()
        self.addCleanup(self.euid.stop)

    def fixture(self, kind, case):
        store = Catalog(self.root / (kind + '-' + case), planner=lambda engine, target, prefix:
                        make_plan(engine, target, prefix, lookup=lambda _: str(self.engine)))
        app = store.add('Test', 'wine', str(self.target), str(self.prefix))['id']
        path = store.root / (app + '.json')
        if kind == 'configure':
            apply = lambda: store.configure(app, app, WineRecipe(debug='quiet').public())
        else:
            preview = store.preview_repair(app, 'wine', str(self.other), str(self.prefix))
            self.assertTrue(preview['changed'])
            apply = lambda: store.apply_repair(app, 'wine', str(self.other), str(self.prefix),
                                               digest=preview['digest'])
        return store, path, apply

    def exercise(self, case):
        for kind in ('configure', 'repair'):
            with self.subTest(kind=kind, case=case):
                store, path, apply = self.fixture(kind, case)
                old = path.read_bytes()
                foreign = b'{"name":"foreign"}'
                saved = self.root / (kind + '-' + case + '-saved')
                changed = []
                sync = os.fsync

                def mutate(fd):
                    sync(fd)
                    if changed:
                        return
                    info = os.fstat(fd)
                    if stat.S_ISREG(info.st_mode) and case in ('stage-name', 'stage-content', 'old-name'):
                        stage = next(store.root.glob('.tmp-*'))
                        if case == 'stage-name':
                            stage.rename(saved)
                            stage.write_bytes(foreign)
                            changed.append(stage)
                        elif case == 'stage-content':
                            stage.write_bytes(foreign)
                            changed.append(stage)
                        else:
                            path.rename(saved)
                            path.write_bytes(old)
                            path.chmod(0o600)
                            changed.append(path)
                    elif stat.S_ISDIR(info.st_mode) and case in ('final-name', 'root', 'final-content'):
                        if case == 'final-name':
                            path.rename(saved)
                            path.write_bytes(foreign)
                        elif case == 'root':
                            store.root.rename(saved)
                            store.root.mkdir(mode=0o700)
                            path.write_bytes(foreign)
                        else:
                            path.write_bytes(foreign)
                        changed.append(path)

                before = len(os.listdir('/proc/self/fd'))
                with patch.object(os, 'fsync', side_effect=mutate):
                    with self.assertRaises(CompatError):
                        apply()
                self.assertEqual(len(changed), 1)
                self.assertEqual(len(os.listdir('/proc/self/fd')), before)
                if case in ('stage-name', 'stage-content', 'old-name'):
                    self.assertEqual(path.read_bytes(), old)
                    if case == 'stage-name':
                        self.assertEqual(changed[0].read_bytes(), foreign)
                        self.assertEqual(json.loads(saved.read_bytes())['id'], path.stem)
                    elif case == 'old-name':
                        self.assertEqual(saved.read_bytes(), old)
                else:
                    self.assertEqual(path.read_bytes(), foreign)
                if case != 'stage-name':
                    self.assertEqual(list(store.root.glob('.tmp-*')), [])
                self.assertEqual(self.target.read_bytes(), b'fixture')
                self.assertEqual(self.other.read_bytes(), b'replacement')

    def test_replaced_stage_is_preserved_and_not_installed(self):
        self.exercise('stage-name')

    def test_mutated_stage_is_not_installed(self):
        self.exercise('stage-content')

    def test_old_record_identity_change_blocks_update(self):
        self.exercise('old-name')

    def test_final_name_replacement_does_not_report_success(self):
        self.exercise('final-name')

    def test_final_root_replacement_does_not_report_success(self):
        self.exercise('root')

    def test_final_content_mutation_does_not_report_success(self):
        self.exercise('final-content')

    def test_replace_failure_preserves_old_record_and_cleans_own_stage(self):
        for kind in ('configure', 'repair'):
            with self.subTest(kind=kind):
                store, path, apply = self.fixture(kind, 'failure')
                old = path.read_bytes()
                with patch.object(os, 'replace', side_effect=OSError('injected failure')):
                    with self.assertRaises(CompatError):
                        apply()
                self.assertEqual(path.read_bytes(), old)
                self.assertEqual(list(store.root.iterdir()), [path])

    def test_normal_update_keeps_registration_and_rotates_revision(self):
        for kind in ('configure', 'repair'):
            with self.subTest(kind=kind):
                store, path, apply = self.fixture(kind, 'normal')
                before = json.loads(path.read_bytes())
                self.assertTrue(apply()['changed'])
                after = json.loads(path.read_bytes())
                for key in ('id', 'name', 'engine', 'prefix'):
                    self.assertEqual(after[key], before[key])
                self.assertNotEqual(after['revision'], before['id'])
                self.assertEqual(path.stat().st_nlink, 1)
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
                self.assertEqual(list(store.root.iterdir()), [path])
                if kind == 'configure':
                    self.assertEqual(after['recipe']['debug'], 'quiet')
                    self.assertEqual(after['target'], before['target'])
                else:
                    self.assertEqual(after['target'], str(self.other))


if __name__ == '__main__':
    unittest.main()
