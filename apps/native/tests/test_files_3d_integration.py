"""Exercise real directory snapshots, search caches and 3D document readers."""
import gzip
import tempfile
import unittest
from pathlib import Path

from apps.native.files import scan_directory
from apps.native.files_mutations import rename_entry
from apps.native.files_open import validate_open
from apps.native.files_operation_tabs import invalidate_operation_snapshots
from apps.native.files_preview import read_preview
from apps.native.files_tabs import BrowserTabs
from test_files_blend_compressed import zstd
from test_files_blend_preview import fixture
from test_files_glb_preview import glb


class AssetIntegrationTests(unittest.TestCase):
    def test_mixed_project_search_preview_and_open(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = fixture()
            assets = {
                'Cafe\u0301_작업.blend': gzip.compress(source),
                'Café_작업_zstd.BLEND': zstd(source),
                'Café_작업.GLB': glb(b'{"asset":{"version":"2.0"}}', b'\x00\xff' * 20),
                'Café_작업.obj': b'mtllib missing.mtl\nv 0 0 0\n',
                'Café_작업.mtl': b'newmtl material\nmap_Kd missing.png\n',
                'Café_작업.gltf': b'{"asset":{"version":"2.0"}}',
                'Café_작업.usda': b'#usda 1.0\n',
            }
            for name, data in assets.items():
                (root / name).write_bytes(data)
            (root / 'Café_작업_link.blend').symlink_to(root / next(iter(assets)))
            tab = BrowserTabs().active
            tab.commit(scan_directory(tmp), 'open')
            tab.query = 'CAFÉ_작업'
            for order in ('name', 'size', 'modified'):
                rows = tab.visible_rows(order)
                self.assertEqual({r['name'] for r in rows if r['kind'] == 'file'}, set(assets))
                for row in rows:
                    path = row['path']
                    if row['kind'] == 'link':
                        self.assertEqual(row['previewKind'], '')
                        self.assertFalse(row['canOpen'])
                        self.assertNotIn(path, tab.snapshot['identities'])
                        continue
                    expected = tab.snapshot['identities'][path]
                    result = read_preview(path, expected)
                    if row['name'].lower().endswith('.blend'):
                        self.assertEqual(row['previewKind'], 'blend')
                        self.assertEqual(result['kind'], 'image')
                        self.assertEqual(result['width'], 1)
                        self.assertTrue(row['canOpen'])
                        self.assertEqual(validate_open(path, expected), path)
                    else:
                        self.assertEqual(row['previewKind'], 'text')
                        self.assertEqual(result['kind'], 'text')
                    self.assertEqual(Path(path).read_bytes(), assets[row['name']])

    def test_rename_retires_stale_asset_paths_and_refreshes_search(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'old.blend'
            data = gzip.compress(fixture())
            path.write_bytes(data)
            tabs = BrowserTabs()
            old_tab = tabs.active
            old_tab.commit(scan_directory(tmp), 'open')
            old_tab.query = 'old'
            self.assertEqual(old_tab.visible_rows('size')[0]['path'], str(path))
            self.assertTrue(tabs.new())
            current = tabs.active
            current.query = 'old'
            self.assertEqual(current.visible_rows('modified')[0]['path'], str(path))
            snapshot = current.snapshot
            old_identity = snapshot['identities'][str(path)]
            rename_entry(tmp, snapshot['directoryIdentity'], path.name,
                         snapshot['mutationIdentities'][str(path)], 'new.blend')
            invalidate_operation_snapshots(tabs.tabs)
            self.assertIsNone(old_tab.snapshot['directoryIdentity'])
            self.assertEqual(old_tab.visible_rows('size')[0]['path'], str(path))
            for operation in (validate_open, read_preview):
                with self.assertRaises((OSError, ValueError)):
                    operation(str(path), old_identity)
            current.commit(scan_directory(tmp), 'refresh')
            self.assertEqual(current.visible_rows('modified'), [])
            current.query = 'new'
            row = current.visible_rows('modified')[0]
            new_path = str(Path(tmp) / 'new.blend')
            self.assertEqual(row['path'], new_path)
            expected = current.snapshot['identities'][new_path]
            self.assertEqual(validate_open(new_path, expected), new_path)
            self.assertEqual(read_preview(new_path, expected)['blendCompression'], 'gzip')
            self.assertEqual(Path(new_path).read_bytes(), data)
            self.assertEqual(current.back, [])
