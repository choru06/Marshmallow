# SPDX-License-Identifier: MIT
"""New app and VM registrations must publish only their approved record."""
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from apps.compat import catalog, core
from apps.compat.vm import VMRequest, make_vm_plan
from apps.compat.vm_profiles import VMProfiles


class RegistryPublicationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.engine = self.root / 'engine'
        self.engine.write_bytes(b'fixture')
        self.engine.chmod(0o700)
        self.iso = self.root / 'guest.iso'
        self.iso.write_bytes(bytes(4096))
        self.request = VMRequest('', str(self.iso), 2048, 2, 'tcg', False)

    def store(self, kind, case):
        path = self.root / (kind + '-' + case)
        if kind == 'app':
            store = catalog.Catalog(path, planner=lambda engine, target, prefix:
                                    core.make_plan(engine, target, prefix, lookup=lambda _: str(self.engine)))
            add = lambda: store.add('Approved', 'steam', '123')
        else:
            store = VMProfiles(path, planner=lambda req: make_vm_plan(
                req, lookup=lambda _: str(self.engine), machine='x86_64', kvm_check=lambda: False))
            add = lambda: store.add('Approved', self.request)
        return store, add

    def exercise(self, case):
        for kind in ('app', 'vm'):
            with self.subTest(kind=kind, case=case):
                store, add = self.store(kind, case)
                original = self.root / (kind + '-' + case + '-original')
                replaced = []
                sync = os.fsync
                foreign = b'{"name":"Foreign"}'

                def mutate(fd):
                    sync(fd)
                    if replaced:
                        return
                    info = os.fstat(fd)
                    if stat.S_ISREG(info.st_mode) and case in ('stage-name', 'stage-content'):
                        path = next(store.root.glob('.tmp-*'))
                        if case == 'stage-name':
                            path.rename(original)
                        path.write_bytes(foreign)
                        replaced.append(path)
                    elif stat.S_ISDIR(info.st_mode) and case in ('published-name', 'registry-root'):
                        path = next(store.root.glob('*.json'))
                        if case == 'published-name':
                            path.rename(original)
                            path.write_bytes(foreign)
                        else:
                            store.root.rename(original)
                            store.root.mkdir(mode=0o700)
                            path.write_bytes(foreign)
                        replaced.append(path)

                before = len(os.listdir('/proc/self/fd'))
                with patch.object(os, 'fsync', side_effect=mutate):
                    with self.assertRaises(core.CompatError):
                        add()
                self.assertEqual(len(replaced), 1)
                self.assertEqual(len(os.listdir('/proc/self/fd')), before)
                if case == 'stage-name':
                    self.assertEqual(replaced[0].read_bytes(), foreign)
                    self.assertEqual(json.loads(original.read_bytes())['name'], 'Approved')
                    self.assertEqual(list(store.root.glob('*.json')), [])
                elif case == 'stage-content':
                    self.assertEqual(list(store.root.glob('*.json')), [])
                else:
                    self.assertEqual(replaced[0].read_bytes(), foreign)
                    saved = original if case == 'published-name' else next(original.glob('*.json'))
                    self.assertEqual(json.loads(saved.read_bytes())['name'], 'Approved')

    def test_stage_replacement_is_not_published_or_deleted(self):
        self.exercise('stage-name')

    def test_stage_content_mutation_is_not_published(self):
        self.exercise('stage-content')

    def test_published_name_replacement_is_not_success(self):
        self.exercise('published-name')

    def test_registry_root_replacement_is_not_success(self):
        self.exercise('registry-root')

    def test_link_boundary_never_publishes_replacement(self):
        for kind in ('app', 'vm'):
            with self.subTest(kind=kind):
                store, add = self.store(kind, 'link')
                original = self.root / (kind + '-link-original')
                link = os.link
                replaced = []

                def swap(source, destination, **kwargs):
                    stage = next(store.root.glob('.tmp-*'))
                    stage.rename(original)
                    stage.write_bytes(b'foreign')
                    replaced.append(stage)
                    return link(source, destination, **kwargs)

                with patch.object(os, 'link', side_effect=swap):
                    with self.assertRaises(core.CompatError):
                        add()
                self.assertEqual(len(replaced), 1)
                self.assertEqual(replaced[0].read_bytes(), b'foreign')
                saved = next(store.root.glob('*.json'))
                self.assertEqual(saved.read_bytes(), original.read_bytes())
                self.assertEqual(json.loads(saved.read_bytes())['name'], 'Approved')

    def test_late_destination_collision_never_overwrites(self):
        for kind in ('app', 'vm'):
            with self.subTest(kind=kind):
                store, add = self.store(kind, 'collision')
                link = os.link

                def collide(source, destination, **kwargs):
                    (store.root / destination).write_bytes(b'keep')
                    return link(source, destination, **kwargs)

                before = len(os.listdir('/proc/self/fd'))
                with patch.object(os, 'link', side_effect=collide):
                    with self.assertRaises(core.CompatError):
                        add()
                self.assertEqual(len(os.listdir('/proc/self/fd')), before)
                files = list(store.root.iterdir())
                self.assertEqual(len(files), 1)
                self.assertEqual(files[0].read_bytes(), b'keep')

    def test_normal_registration_has_exact_record_and_no_stage(self):
        for kind in ('app', 'vm'):
            with self.subTest(kind=kind):
                store, add = self.store(kind, 'normal')
                before = len(os.listdir('/proc/self/fd'))
                row = add()
                path = store.root / (row['id'] + '.json')
                self.assertEqual(json.loads(path.read_bytes())['name'], row['name'])
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                self.assertEqual(path.stat().st_nlink, 1)
                self.assertEqual(list(store.root.iterdir()), [path])
                self.assertEqual(len(os.listdir('/proc/self/fd')), before)
                raw = path.read_bytes()
                if kind == 'app':
                    reused = store.add('Another name', 'steam', '123', reuse_existing=True)
                    self.assertEqual(reused['id'], row['id'])
                    self.assertTrue(reused['existing'])
                self.assertEqual(path.read_bytes(), raw)


if __name__ == '__main__':
    unittest.main()
