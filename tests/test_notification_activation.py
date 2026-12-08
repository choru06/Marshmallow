"""Notification activation must never replay an ambiguous toggle."""
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class BusError(Exception):
    def get_dbus_name(self):
        return "org.freedesktop.DBus.Error.NoReply"


class ActivationTests(unittest.TestCase):
    def setUp(self):
        self.dbus = SimpleNamespace(DBusException=BusError, SessionBus=Mock())
        self.glib = SimpleNamespace(Error=BusError)
        self.addCleanup(patch.stopall)
        patch.dict(sys.modules, {"dbus": self.dbus, "gi": SimpleNamespace(),
                                 "gi.repository": SimpleNamespace(GLib=self.glib)}).start()
        self.history = load(ROOT / "companion-shell/notification-center/open_history.py")
        self.desktop = load(ROOT / "native-notifications/desktop_history.py")
        self.bus = Mock()
        self.owners = {self.history.PLASMA: ":1.10", self.history.ACCEL: ":1.11",
                       self.desktop.NOTIFICATIONS: ":1.10"}
        self.bus.get_name_owner.side_effect = self.owners.__getitem__
        self.names = Mock(return_value=["show notification history", "activate widget 7"])
        self.invoke = Mock()
        self.evaluate = Mock(return_value='{"status":"ready","id":7}')
        self.bus.get_object.return_value.get_dbus_method.side_effect = self.method
        patch.object(self.history, "notification_widget_ids", return_value=["7"]).start()

    def method(self, name, interface):
        return {"shortcutNames": self.names, "invokeShortcut": self.invoke,
                "evaluateScript": self.evaluate}[name]

    def test_no_replay_after_no_reply(self):
        self.invoke.side_effect = [BusError(), None]
        with self.assertRaisesRegex(RuntimeError, "activation uncertain"):
            self.history.shortcut(self.bus)
        self.invoke.assert_called_once()

    def test_discovery_failure_can_fall_back(self):
        self.names.side_effect = BusError()
        self.assertFalse(self.history.shortcut(self.bus))
        self.invoke.assert_not_called()

    def test_success_uses_unique_accelerator_owner(self):
        self.assertTrue(self.history.shortcut(self.bus))
        self.bus.get_object.assert_called_once_with(":1.11", "/component/plasmashell", introspect=False)
        self.invoke.assert_called_once()

    def test_service_replacement_before_dispatch(self):
        def replace():
            self.owners[self.history.PLASMA] = ":1.20"
            return ["show notification history"]
        self.names.side_effect = lambda **kw: replace()
        with self.assertRaisesRegex(RuntimeError, "service changed"):
            self.history.shortcut(self.bus)
        self.invoke.assert_not_called()

    def test_accelerator_replacement_allows_safe_fallback(self):
        def replace(**kw):
            self.owners[self.history.ACCEL] = ":1.21"
            return ["show notification history"]
        self.names.side_effect = replace
        self.assertFalse(self.history.shortcut(self.bus))
        self.invoke.assert_not_called()

    def test_desktop_revalidates_each_service_before_success(self):
        for prepare in (False, True):
            for service in self.owners:
                with self.subTest(prepare=prepare, service=service):
                    self.owners.update({self.history.PLASMA: ":1.10", self.history.ACCEL: ":1.11",
                                        self.desktop.NOTIFICATIONS: ":1.10"})
                    def replace(**kw):
                        self.owners[service] = ":1.30"
                        return ["activate widget 7"]
                    self.names.side_effect = replace
                    with self.assertRaises(self.desktop.ServiceUnavailable):
                        self.desktop.prepare_or_open(self.bus, prepare_only=prepare)
                    self.invoke.assert_not_called()

    def test_open_existing_does_not_fall_back_after_dispatch(self):
        self.dbus.SessionBus.return_value = self.bus
        self.evaluate.return_value = "1"
        self.invoke.side_effect = [BusError(), None]
        with patch.object(self.history, "open_accessible") as fallback:
            self.assertEqual(self.history.open_existing(), 1)
        fallback.assert_not_called()
        self.invoke.assert_called_once()

    def test_open_existing_can_fall_back_after_discovery_failure(self):
        self.dbus.SessionBus.return_value = self.bus
        self.evaluate.return_value = "1"
        self.names.side_effect = BusError()
        with patch.object(self.history, "open_accessible", return_value=0) as fallback:
            self.assertEqual(self.history.open_existing(), 0)
        fallback.assert_called_once_with(self.bus, ":1.10")
        self.invoke.assert_not_called()

    def test_accessibility_never_replays_failed_press(self):
        atspi = SimpleNamespace(Role=SimpleNamespace(BUTTON=1))
        app = Mock()
        window = Mock()
        button = Mock()
        app.get_child_count.return_value = 1
        app.get_child_at_index.return_value = window
        window.get_accessible_id.return_value = "QApplication.PanelView"
        window.get_role.return_value = 0
        window.get_child_count.return_value = 1
        window.get_child_at_index.return_value = button
        button.get_accessible_id.return_value = "tray.QQuickFocusScope_1"
        button.get_role.return_value = 1
        button.get_name.return_value = "Notifications"
        button.get_child_count.return_value = 0
        action = button.get_action_iface.return_value
        action.get_n_actions.return_value = 2
        action.get_action_name.return_value = "press"
        for first in (False, BusError()):
            with self.subTest(first=first):
                action.do_action.reset_mock()
                action.do_action.side_effect = [first, True]
                with self.assertRaisesRegex(RuntimeError, "activation uncertain"):
                    self.history.press_notification_button(atspi, app, {"Notifications"})
                action.do_action.assert_called_once_with(0)


if __name__ == "__main__":
    unittest.main()
