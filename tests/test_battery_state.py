#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check production battery QML bindings against a substitute UPower service."""
import argparse
import math
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QCoreApplication, QObject, Property, Signal
    from PySide6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterSingletonType
except ImportError:
    if "--require-runtime" in sys.argv:
        raise SystemExit("PySide6 is required for the battery-state tests")
    print("SKIP: PySide6 is unavailable; use --require-runtime in CI")
    raise SystemExit(0)


ROOT = Path(__file__).resolve().parents[1]


class BatteryDevice(QObject):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._ready = self._isLaptopBattery = self._isPresent = True
        self._percentage = 0.5
        self._state = 2
        self._timeToEmpty = 0.0
        self._timeToFull = 0.0

    def update(self, name, value):
        setattr(self, name, value)
        self.changed.emit()

    ready = Property(bool, lambda self: self._ready,
                     lambda self, value: self.update("_ready", value), notify=changed)
    isLaptopBattery = Property(bool, lambda self: self._isLaptopBattery,
                               lambda self, value: self.update("_isLaptopBattery", value), notify=changed)
    isPresent = Property(bool, lambda self: self._isPresent,
                         lambda self, value: self.update("_isPresent", value), notify=changed)
    percentage = Property(float, lambda self: self._percentage,
                          lambda self, value: self.update("_percentage", value), notify=changed)
    state = Property(int, lambda self: self._state,
                     lambda self, value: self.update("_state", value), notify=changed)
    timeToEmpty = Property(float, lambda self: self._timeToEmpty,
                           lambda self, value: self.update("_timeToEmpty", value), notify=changed)
    timeToFull = Property(float, lambda self: self._timeToFull,
                          lambda self, value: self.update("_timeToFull", value), notify=changed)


class UPower(QObject):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._battery = BatteryDevice(self)
        self._displayDevice = self._battery
        self._onBattery = True

    def update(self, name, value):
        setattr(self, name, value)
        self.changed.emit()

    battery = Property(QObject, lambda self: self._battery, constant=True)
    displayDevice = Property(QObject, lambda self: self._displayDevice,
                             lambda self, value: self.update("_displayDevice", value), notify=changed)
    onBattery = Property(bool, lambda self: self._onBattery,
                         lambda self, value: self.update("_onBattery", value), notify=changed)


qmlRegisterSingletonType(UPower, "Quickshell.Services.UPower", 1, 0, "UPower")


class BatteryStateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])
        cls.folder = tempfile.TemporaryDirectory(prefix="mm-battery-state-")
        work = Path(cls.folder.name)
        (work / "shell").mkdir()
        shutil.copy2(ROOT / "companion-shell/BatteryState.qml", work / "shell")
        cls.engine = QQmlEngine()
        cls.engine.addImportPath(str(work))
        cls.warnings = []
        cls.engine.warnings.connect(lambda warnings: cls.warnings.extend(str(w) for w in warnings))
        cls.component = QQmlComponent(cls.engine)
        cls.component.setData(b"""import QtQml
import Quickshell.Services.UPower
import "shell" as Shell
QtObject {
    property QtObject source: UPower.battery
    property QtObject power: UPower
    property QtObject state: Shell.BatteryState {}
}
""", (work / "Harness.qml").as_uri())
        cls.harness = cls.component.create()
        if not cls.harness:
            raise AssertionError("\n".join(str(error) for error in cls.component.errors()))
        if cls.warnings:
            raise AssertionError("\n".join(cls.warnings))
        cls.source = cls.harness.property("source")
        cls.power = cls.harness.property("power")
        cls.state = cls.harness.property("state")

    @classmethod
    def tearDownClass(cls):
        cls.harness.deleteLater()
        cls.engine.deleteLater()
        cls.app.processEvents()
        cls.folder.cleanup()

    def setUp(self):
        self.source.setProperty("ready", True)
        self.source.setProperty("isLaptopBattery", True)
        self.source.setProperty("isPresent", True)
        self.source.setProperty("percentage", 0.5)
        self.source.setProperty("state", 2)
        self.source.setProperty("timeToEmpty", 0.0)
        self.source.setProperty("timeToFull", 0.0)
        self.power.setProperty("onBattery", True)
        self.power.setProperty("displayDevice", self.source)
        self.warnings.clear()

    def tearDown(self):
        self.assertEqual(self.warnings, [], "QML emitted warnings")

    def assert_unavailable(self):
        self.assertFalse(self.state.property("present"))
        self.assertFalse(self.state.property("low"))
        self.assertFalse(self.state.property("onBatteryPower"))
        self.assertEqual(self.state.property("percent"), 0)

    def test_missing_display_device_is_unavailable(self):
        self.power.setProperty("displayDevice", None)
        self.assert_unavailable()

    def test_unqueried_device_is_unavailable_until_ready(self):
        self.source.setProperty("ready", False)
        self.assert_unavailable()
        self.source.setProperty("ready", True)
        self.assertTrue(self.state.property("present"))
        self.assertEqual(self.state.property("percent"), 50)

    def test_non_laptop_device_is_not_shown_as_system_battery(self):
        self.source.setProperty("isLaptopBattery", False)
        self.assert_unavailable()

    def test_removal_and_reinsertion_update_visibility_and_alert(self):
        self.source.setProperty("percentage", 0.1)
        self.assertTrue(self.state.property("present"))
        self.assertTrue(self.state.property("low"))
        self.source.setProperty("isPresent", False)
        self.assert_unavailable()
        self.source.setProperty("isPresent", True)
        self.assertTrue(self.state.property("present"))
        self.assertTrue(self.state.property("low"))
        self.assertEqual(self.state.property("percent"), 10)

    def test_nonfinite_readings_do_not_raise_false_zero_percent_alert(self):
        for reading in (math.nan, math.inf, -math.inf):
            with self.subTest(reading=reading):
                self.source.setProperty("percentage", reading)
                self.assert_unavailable()
        self.source.setProperty("percentage", 0.5)
        self.assertTrue(self.state.property("present"))
        self.assertEqual(self.state.property("percent"), 50)

    def test_zero_is_a_valid_empty_battery(self):
        self.source.setProperty("percentage", 0)
        self.assertTrue(self.state.property("present"))
        self.assertEqual(self.state.property("percent"), 0)
        self.assertTrue(self.state.property("low"))

    def test_documented_fraction_readings_remain_supported(self):
        for reading, expected in ((0, 0), (0.01, 1), (0.05, 5), (0.195, 20),
                                  (0.5, 50), (0.99, 99), (1, 100)):
            with self.subTest(reading=reading):
                self.source.setProperty("percentage", reading)
                self.assertTrue(self.state.property("present"))
                self.assertEqual(self.state.property("percent"), expected)

    def test_out_of_range_fraction_is_unknown_and_recovers(self):
        for reading in (-1, -0.001, 1.0001, 1.01, 1.5, 5, 50, 100, 150):
            with self.subTest(reading=reading):
                self.source.setProperty("percentage", reading)
                self.assert_unavailable()
                self.source.setProperty("percentage", 0.5)
                self.assertTrue(self.state.property("present"))
                self.assertEqual(self.state.property("percent"), 50)

    def test_power_state_is_known_only_with_a_valid_battery(self):
        self.assertTrue(self.state.property("onBatteryPower"))
        self.power.setProperty("onBattery", False)
        self.assertFalse(self.state.property("onBatteryPower"))
        self.power.setProperty("onBattery", True)
        self.source.setProperty("isPresent", False)
        self.assertFalse(self.state.property("onBatteryPower"))

    def test_native_estimates_follow_live_device_properties(self):
        self.source.setProperty("state", 2)
        self.source.setProperty("timeToEmpty", 180.0)
        self.assertEqual(self.state.property("deviceState"), 2)
        self.assertEqual(self.state.property("timeToEmpty"), 180)
        self.source.setProperty("state", 1)
        self.source.setProperty("timeToFull", 3600.0)
        self.assertEqual(self.state.property("deviceState"), 1)
        self.assertEqual(self.state.property("timeToFull"), 3600)
        self.source.setProperty("isPresent", False)
        self.assert_unavailable()
        self.source.setProperty("isPresent", True)
        self.assertEqual(self.state.property("timeToFull"), 3600)

    def test_external_power_suppresses_low_alert(self):
        self.source.setProperty("percentage", 0.1)
        self.assertTrue(self.state.property("low"))
        self.assertFalse(self.state.property("plugged"))
        self.power.setProperty("onBattery", False)
        self.assertFalse(self.state.property("low"))
        self.assertTrue(self.state.property("plugged"))
        self.power.setProperty("onBattery", True)
        self.assertTrue(self.state.property("low"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--require-runtime", action="store_true")
    options, remaining = parser.parse_known_args()
    unittest.main(argv=[sys.argv[0], *remaining])
