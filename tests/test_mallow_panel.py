"""Offscreen QML host smoke test; uses only the mock provider."""
import os
import signal
import sys
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QMetaObject, QObject, QSettings, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from mallow_agent.panel import AssistantHost, STORE_COMMAND, make_engine


class PanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        # Never read or write the developer's real preferences.
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.host = self.make_host()

    def tearDown(self):
        self.host.shutdown()

    def make_host(self):
        path = str(Path(self.temp.name) / "mallow-ai.ini")
        return AssistantHost(settings=QSettings(path, QSettings.Format.IniFormat))

    def window(self):
        engine = make_engine(self.host, preferences={})
        self.assertEqual(len(engine.rootObjects()), 1)
        window = engine.rootObjects()[0]
        self.addCleanup(window.close)
        self.engine = engine
        window.requestActivate()
        self.app.processEvents()
        return window

    def child(self, window, name):
        item = window.findChild(QObject, name)
        self.assertIsNotNone(item, name)
        return item

    def connect_mock(self):
        self.host.connectSession("mock", "")
        self.wait(lambda: self.host.ready)

    def ctrl_enter(self, window):
        QTest.keyClick(window, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)

    def wait(self, predicate):
        deadline = time.monotonic() + 5
        while not predicate() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertTrue(predicate(), self.host.status)

    def test_mascot_defaults_and_qml_contract(self):
        self.assertEqual(self.host.mascotStyle, "classic")
        self.assertEqual(self.host.mascotColorMode, "theme")
        meta = self.host.metaObject()
        self.assertGreaterEqual(meta.indexOfProperty("mascotStyle"), 0)
        self.assertGreaterEqual(meta.indexOfProperty("mascotColorMode"), 0)
        self.assertGreaterEqual(meta.indexOfSlot("setMascotStyle(QString)"), 0)
        self.assertGreaterEqual(meta.indexOfSlot("setMascotColorMode(QString)"), 0)

    def test_mascot_changes_persist_and_notify_only_on_change(self):
        changes = []
        self.host.changed.connect(lambda: changes.append((self.host.mascotStyle,
                                                           self.host.mascotColorMode)))
        self.host.setMascotStyle("sd")
        self.host.setMascotColorMode("default")
        self.host.setMascotStyle("sd")
        self.host.setMascotColorMode("default")
        self.assertEqual(changes, [("sd", "theme"), ("sd", "default")])
        restored = self.make_host()
        self.assertEqual((restored.mascotStyle, restored.mascotColorMode), ("sd", "default"))
        restored.setMascotStyle("classic")
        restored.setMascotColorMode("theme")
        again = self.make_host()
        self.assertEqual((again.mascotStyle, again.mascotColorMode), ("classic", "theme"))

    def test_invalid_mascot_updates_leave_state_and_storage_unchanged(self):
        self.host.setMascotStyle("sd")
        self.host.setMascotColorMode("default")
        changes = []
        self.host.changed.connect(lambda: changes.append(True))
        for value in ("", "SD", "unknown", None, 42, []):
            self.host.setMascotStyle(value)
            self.host.setMascotColorMode(value)
        self.assertEqual((self.host.mascotStyle, self.host.mascotColorMode), ("sd", "default"))
        self.assertEqual(changes, [])
        restored = self.make_host()
        self.assertEqual((restored.mascotStyle, restored.mascotColorMode), ("sd", "default"))

    def test_invalid_stored_mascot_values_use_defaults(self):
        settings = QSettings(str(Path(self.temp.name) / "mallow-ai.ini"), QSettings.Format.IniFormat)
        for variant, color in (("other", "other"), (42, False), (["sd"], ["default"])):
            with self.subTest(variant=variant, color=color):
                settings.setValue("mascot/style", variant)
                settings.setValue("mascot/colorMode", color)
                settings.sync()
                restored = self.make_host()
                self.assertEqual((restored.mascotStyle, restored.mascotColorMode),
                                 ("classic", "theme"))

    def test_mascot_selectors_update_host_and_preview(self):
        window = self.window()
        style = self.child(window, "mascotStyleSelector")
        color = self.child(window, "mascotColorSelector")
        mascot = self.child(window, "sdMascot")
        self.assertEqual(style.property("currentIndex"), 0)
        self.assertFalse(mascot.property("visible"))
        self.assertFalse(color.property("visible"))

        QMetaObject.invokeMethod(style, "forceActiveFocus")
        QTest.keyClick(window, Qt.Key.Key_Down)
        self.app.processEvents()
        self.assertEqual(self.host.mascotStyle, "sd")
        self.assertTrue(mascot.property("visible"))
        self.assertTrue(color.property("visible"))
        self.assertTrue(mascot.property("followTheme"))

        QMetaObject.invokeMethod(color, "forceActiveFocus")
        QTest.keyClick(window, Qt.Key.Key_Down)
        self.app.processEvents()
        self.assertEqual(self.host.mascotColorMode, "default")
        self.assertFalse(mascot.property("followTheme"))

        self.host.setMascotColorMode("theme")
        self.host.setMascotStyle("classic")
        self.app.processEvents()
        self.assertEqual(style.property("currentIndex"), 0)
        self.assertEqual(color.property("currentIndex"), 0)
        self.assertFalse(mascot.property("visible"))
        self.assertFalse(color.property("visible"))

    def test_chrome_uses_shared_theme_without_changing_virtual_theme(self):
        engine = make_engine(self.host, preferences={"flavour": "Mint", "dark": True,
            "radius": 28, "reduced_motion": True})
        try:
            self.assertEqual(len(engine.rootObjects()), 1)
            window = engine.rootObjects()[0]
            theme = window.property("theme")
            if hasattr(theme, "toVariant"):
                theme = theme.toVariant()
            self.assertEqual(theme["flavour"], "Mint")
            self.assertTrue(theme["dark"])
            self.assertEqual(theme["radius"], 28)
            self.assertFalse(theme["motionSpatial"])
            self.assertEqual(window.property("color").name().upper(), theme["window"].upper())
            self.assertEqual(self.host.theme, {})
            self.connect_mock()
            self.assertEqual(self.host.theme["material"], "milk")
            self.assertNotIn("flavour", self.host.theme)
            self.assertNotIn("motion_settings", self.host.theme)
        finally:
            for root in engine.rootObjects():
                root.close()

    def test_qml_and_full_preview_flow(self):
        engine = make_engine(self.host, preferences={})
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
        self.assertEqual(self.host.lastModel, "")

    def test_ctrl_enter_sends_and_only_success_clears_prompt(self):
        window = self.window()
        prompt = self.child(window, "prompt")
        self.connect_mock()
        prompt.setProperty("text", "라벤더")
        QMetaObject.invokeMethod(prompt, "forceActiveFocus")
        self.ctrl_enter(window)
        self.assertTrue(self.host.busy)
        self.assertEqual(prompt.property("text"), "라벤더")
        self.wait(lambda: self.host.hasProposal)
        self.assertEqual(prompt.property("text"), "")

        self.host.reject()
        self.wait(lambda: not self.host.busy)
        prompt.setProperty("text", "젤리")
        self.host.send(prompt.property("text"))
        self.host.cancel()
        self.wait(lambda: not self.host.busy)
        self.assertEqual(prompt.property("text"), "젤리")

    def test_missing_credential_keeps_prompt_and_offers_command(self):
        window = self.window()
        prompt = self.child(window, "prompt")
        self.connect_mock()
        prompt.setProperty("text", "라벤더")
        self.assertFalse(self.host.needsCredential)
        # Answer on the agent's behalf so no real keyring or network is used.
        pid = self.host._process.processId()
        os.kill(pid, signal.SIGSTOP)
        try:
            self.host.send(prompt.property("text"))
            request_id = self.host._pending[0]
            reply = ('{"version":1,"id":"%s","ok":false,"error":{"code":"credential-unavailable"}}\n'
                     % request_id).encode("ascii")
            self.host._process.readAllStandardOutput = lambda: reply
            self.host._receive()
        finally:
            del self.host._process.readAllStandardOutput
            os.kill(pid, signal.SIGKILL)
        self.assertTrue(self.host.needsCredential)
        self.assertEqual(prompt.property("text"), "라벤더")
        self.assertTrue(self.child(window, "credentialHelp").property("visible"))
        self.assertEqual(self.child(window, "storeCommand").property("text"), STORE_COMMAND)
        docs = Path(__file__).resolve().parents[1] / "docs/AI-PROVIDERS.ko.md"
        self.assertIn(STORE_COMMAND, docs.read_text(encoding="utf-8"))
        self.assertTrue(self.host.copyStoreCommand())
        self.assertEqual(self.app.clipboard().text(), STORE_COMMAND)

    def test_chat_timeout_keeps_theme_and_undo_history(self):
        window = self.window()
        prompt = self.child(window, "prompt")
        self.connect_mock()
        self.host.send("라벤더")
        self.wait(lambda: self.host.hasProposal)
        self.host.accept()
        self.wait(lambda: self.host.canUndo)
        self.host.chat_timeout_ms = 20
        self.host.chat_grace_ms = 4000
        prompt.setProperty("text", "젤리")
        pid = self.host._process.processId()
        os.kill(pid, signal.SIGSTOP)
        try:
            self.host.send(prompt.property("text"))
            self.wait(lambda: "시간이 초과" in self.host.status)
            self.assertTrue(self.host.ready)
            self.assertTrue(self.host.busy)
        finally:
            os.kill(pid, signal.SIGCONT)
        self.wait(lambda: not self.host.busy)
        self.assertTrue(self.host.ready)
        self.assertFalse(self.host.hasProposal)
        self.assertEqual(self.host.reply, "")
        self.assertEqual(prompt.property("text"), "젤리")
        self.assertEqual(self.host.theme["material"], "pearl")
        self.assertTrue(self.host.canUndo)
        self.host.undo()
        self.wait(lambda: not self.host.busy)
        self.assertEqual(self.host.theme["material"], "milk")

    def test_unresponsive_agent_is_eventually_stopped(self):
        window = self.window()
        prompt = self.child(window, "prompt")
        self.connect_mock()
        self.host.chat_timeout_ms = 20
        self.host.chat_grace_ms = 20
        prompt.setProperty("text", "라벤더")
        os.kill(self.host._process.processId(), signal.SIGSTOP)
        self.host.send(prompt.property("text"))
        # SIGTERM stays queued on a stopped child; the kill timer ends it.
        self.wait(lambda: not self.host.busy)
        self.assertFalse(self.host.ready)
        self.assertEqual(prompt.property("text"), "라벤더")

    def test_cancel_before_start_never_launches_process(self):
        from unittest.mock import patch
        observed = []

        def cancel_start():
            if self.host._starting and not observed:
                observed.append(True)
                self.host.cancel()

        self.host.changed.connect(cancel_start)
        try:
            with patch.object(self.host._process, "start") as start:
                self.host.connectSession("mock", "")
                start.assert_not_called()
            self.assertEqual(observed, [True])
            self.assertFalse(self.host.busy)
            self.assertFalse(self.host._timer.isActive())
        finally:
            self.host.changed.disconnect(cancel_start)
        self.connect_mock()

    def test_replaced_start_is_dispatched_only_once(self):
        from unittest.mock import patch
        observed = []

        def replace_start():
            if self.host._starting and not observed:
                observed.append(True)
                self.host.cancel()
                self.host.connectSession("mock", "")

        self.host.changed.connect(replace_start)
        try:
            with patch.object(self.host._process, "start",
                              wraps=self.host._process.start) as start:
                self.host.connectSession("mock", "")
                start.assert_called_once_with()
            self.assertEqual(observed, [True])
            self.wait(lambda: self.host.ready)
        finally:
            self.host.changed.disconnect(replace_start)

    def test_cancel_before_chat_write_does_not_send_prompt(self):
        from unittest.mock import patch
        self.connect_mock()
        observed = []

        def cancel_write():
            if self.host._pending is not None and self.host._pending[1] == "chat" and not observed:
                observed.append(True)
                self.host.cancel()

        self.host.changed.connect(cancel_write)
        try:
            with patch.object(self.host._process, "write") as write:
                self.host.send("취소된 요청")
                write.assert_not_called()
            self.assertEqual(observed, [True])
            self.wait(lambda: not self.host.busy)
            self.assertFalse(self.host.ready)
        finally:
            self.host.changed.disconnect(cancel_write)
        self.connect_mock()
        self.host.send("라벤더")
        self.wait(lambda: self.host.hasProposal)

    def test_timeout_before_chat_write_keeps_session_and_never_sends_prompt(self):
        from unittest.mock import patch
        self.connect_mock()
        observed = []

        def expire_write():
            if self.host._pending is not None and self.host._pending[1] == "chat" and not observed:
                observed.append(True)
                self.host._timed_out()

        self.host.changed.connect(expire_write)
        try:
            with patch.object(self.host._process, "write") as write:
                self.host.send("만료된 요청")
                write.assert_not_called()
            self.assertEqual(observed, [True])
            self.assertTrue(self.host.ready)
            self.assertFalse(self.host.busy)
            self.assertFalse(self.host._timer.isActive())
            self.assertEqual(self.host.theme["material"], "milk")
        finally:
            self.host.changed.disconnect(expire_write)
        self.host.send("라벤더")
        self.wait(lambda: self.host.hasProposal)

    def test_last_model_is_remembered(self):
        self.host.connectSession("openai", "example-model-1")
        self.wait(lambda: self.host.ready)
        self.host.shutdown()
        self.host = self.make_host()
        self.assertEqual(self.host.lastModel, "example-model-1")
        window = self.window()
        self.assertEqual(self.child(window, "modelId").property("text"), "example-model-1")
        self.host.connectSession("mock", "")
        self.assertEqual(self.host.lastModel, "example-model-1")


if __name__ == "__main__":
    unittest.main()
