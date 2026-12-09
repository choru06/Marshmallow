import tempfile
import unittest
from pathlib import Path
from apps.native.files import scan_directory


class PropertiesSnapshotTests(unittest.TestCase):
    def test_property_approvals_cover_root_regular_file_and_directory_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            file = root / 'file.txt'
            file.write_text('text')
            folder = root / 'folder'
            folder.mkdir()
            (root / 'link').symlink_to(file)
            snapshot = scan_directory(tmp)
            approvals = snapshot.get('propertyIdentities', {})
            self.assertEqual(set(approvals), {tmp, str(file), str(folder)})
            self.assertEqual(approvals[str(file)][:2], (file.stat().st_dev, file.stat().st_ino))
