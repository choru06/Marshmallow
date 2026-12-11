"""Pinned comparison manifests apply only to PRs changing them."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from native_startup_targets import MANIFEST, targets


class TargetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.git('init', '-q')
        self.git('config', 'user.name', 'Fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')
        self.git('commit', '--allow-empty', '-qm', 'base')
        self.defaults = ('a'*40, 'b'*40, 'absent')
        self.pinned = ('c'*40, 'd'*40, 'custom-theme')

    def git(self, *args):
        subprocess.run(['git', '-C', str(self.root), *args], check=True)

    def commit(self, data):
        path = self.root / MANIFEST
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(data), encoding='utf-8')
        self.git('add', MANIFEST)
        self.git('commit', '-qm', 'comparison')

    def manifest(self, **changes):
        return dict(dict(zip(('baseline','candidate','settings_fixture'), self.pinned)),
                    reason='historical comparison', **changes)

    def test_only_changed_manifest_selects_pinned_pair(self):
        self.commit(self.manifest())
        self.assertEqual(tuple(targets(self.root, 'pull_request', *self.defaults).values()), self.pinned)
        self.git('commit', '--allow-empty', '-qm', 'unrelated')
        self.assertEqual(tuple(targets(self.root, 'pull_request', *self.defaults).values()), self.defaults)

    def test_manual_input_ignores_changed_manifest(self):
        self.commit(self.manifest())
        self.assertEqual(tuple(targets(self.root, 'workflow_dispatch', *self.defaults).values()), self.defaults)

    def test_invalid_manifest_fails_closed(self):
        for patch in ({'baseline':'main'}, {'candidate':'c'*40}, {'settings_fixture':'unknown'},
                      {'reason':''}, {'extra':1}):
            self.commit({**self.manifest(), **patch})
            with self.assertRaises(ValueError):
                targets(self.root, 'pull_request', *self.defaults)

    def test_manual_newline_is_rejected(self):
        with self.assertRaises(ValueError):
            targets(self.root, 'workflow_dispatch', 'main\nother=evil', 'HEAD', 'absent')


if __name__ == '__main__':
    unittest.main()
