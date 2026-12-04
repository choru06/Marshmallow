"""Offscreen QML host smoke test; uses only the mock provider."""
import os
import sys
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtGui import QGuiApplication
from mallow_agent.panel import AssistantHost, make_engine


class PanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.host = AssistantHost()

    def tearDown(self):
        self.host.shutdown()

    def wait(self, predicate):
        deadline = time.monotonic() + 5
        while not predicate() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertTrue(predicate(), self.host.status)

    def test_qml_and_full_preview_flow(self):
        engine = make_engine(self.host)
        try:
            self.assertEqual(len(engine.rootObjects()), 1)
            self.host.connectSession("mock", "")
            self.wait(lambda: self.host.ready)
            self.assertEqual(self.host.theme["material"], "milk")
            self.host.send("라벤더")
            self.wait(lambda: self.host.hasProposal)
            self.assertEqual(self.host.theme["material"], "milk")
            self.assertEqual(self.host.diff["material"]["after"], "pearl")
            self.assertEqual(self.host.candidate["material"], "pearl")
            self.assertEqual(self.host.candidate["customTint"], "#D8CBEE")
            self.host.accept()
            self.wait(lambda: self.host.canUndo)
            self.assertEqual(self.host.theme["material"], "pearl")
            self.host.undo()
            self.wait(lambda: not self.host.busy)
            self.assertEqual(self.host.theme["material"], "milk")
            self.host.send("젤리")
            self.wait(lambda: self.host.hasProposal)
            self.host.reject()
            self.wait(lambda: not self.host.hasProposal and not self.host.busy)
            self.assertEqual(self.host.theme["material"], "milk")
            self.assertEqual(self.host.candidate, self.host.theme)
            self.host.send("라벤더")
            self.host.cancel()
            self.wait(lambda: not self.host.busy)
            self.assertFalse(self.host.ready)
            self.assertFalse(self.host.hasProposal)
            self.assertEqual(self.host.theme, {})
            self.host.connectSession("mock", "")
            self.wait(lambda: self.host.ready)
            self.assertEqual(self.host.theme["material"], "milk")
        finally:
            for root in engine.rootObjects():
                root.close()
            del engine

    def test_invalid_model_never_starts(self):
        self.host.connectSession("openai", "https://example.org")
        self.assertFalse(self.host.ready)
        self.assertFalse(self.host.busy)


if __name__ == "__main__":
    unittest.main()
