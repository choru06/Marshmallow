"""Real Qt split-pane creation, lifetime and editing regression."""
import importlib.util
from pathlib import Path
import tempfile
import unittest


@unittest.skipUnless(importlib.util.find_spec('PySide6'), 'Qt runtime required')
class SplitLifetimeTests(unittest.TestCase):
    def test_files_split_is_created_on_demand_and_keeps_same_pane(self):
        from apps.native.tests import test_qml
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QSignalSpy, QTest
        probe = test_qml.QmlTests()
        probe.setUpClass()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(probe.doCleanups)
        root = Path(tmp.name)
        (root / 'match.txt').touch()
        (root / 'other.txt').touch()
        probe.load('files', files_home=root)
        # The scan may be idle while the narrow layout still hides the button.
        split = probe.item('filesSplit')
        frames = QSignalSpy(probe.window.frameSwapped)
        probe.window.resize(1060, 760)
        probe.files_until(lambda: frames.count() > 0 and split.isVisible()
                          and split.isEnabled() and not probe.host.busy)
        loader = probe.item('filesSplitLoader')
        self.assertIsNone(loader.property('item'))
        self.assertFalse(probe.window.property('splitComposing'))
        self.assertFalse(probe.window.property('splitEverOpened'))
        probe.click('filesSplit')
        probe.files_until(lambda: not probe.host.busy and probe.host.splitPath == str(root))
        pane = loader.property('item')
        self.assertIsNotNone(pane)
        search = probe.item('filesSplitSearch')
        probe.click('filesSplitSearch')
        QTest.keyClick(probe.window,Qt.Key.Key_M)
        self.assertTrue(search.hasActiveFocus())
        self.assertEqual(search.property('text'),'m')
        self.assertEqual([r['name'] for r in probe.host.splitRows],['match.txt'])
        probe.click('filesSplit')
        self.assertFalse(search.isVisible())
        self.assertIs(loader.property('item'),pane)
        probe.click('filesSplit')
        self.assertTrue(search.isVisible())
        self.assertIs(loader.property('item'),pane)
        self.assertEqual(search.property('text'),'m')
        self.assertEqual([r['name'] for r in probe.host.splitRows],['match.txt'])
        probe.window.resize(600,760)
        probe.files_until(lambda:not search.isVisible())
        probe.window.resize(1060,760)
        probe.files_until(search.isVisible)
        self.assertIs(loader.property('item'),pane)
        self.assertEqual(search.property('text'),'m')
        self.assertFalse(probe.warnings,probe.warnings)


if __name__ == '__main__':
    unittest.main()
