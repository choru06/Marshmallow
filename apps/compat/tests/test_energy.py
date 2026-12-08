# SPDX-License-Identifier: MIT
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.compat import energy
from apps.compat.core import CompatError


class EnergyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "class"
        self.devices = self.base / "devices"
        self.root.mkdir()
        self.devices.mkdir()
        self.battery = self.supply("BAT0", type="Battery", present="1", status="Discharging",
                                   energy_now="40000000", energy_full="50000000", power_now="8000000")
        self.ac = self.supply("AC", type="Mains", online="0")

    def supply(self, name, **fields):
        path = self.devices / name
        path.mkdir()
        (self.root / name).symlink_to(path)
        for key, value in fields.items():
            (path / key).write_text(value + "\n")
        return path

    def observe(self):
        return energy.observe(self.root, self.devices)

    def test_read_units_and_privacy(self):
        sample = self.observe()
        self.assertEqual(sample.status, "discharging")
        public = sample.public()
        self.assertEqual(public["energy_wh"], 40)
        self.assertEqual(public["full_wh"], 50)
        self.assertEqual(public["reported_power_w"], 8)
        self.assertNotIn("BAT0", json.dumps(public))

    def test_charging_or_external_power(self):
        (self.ac / "online").write_text("1")
        self.assertEqual(self.observe().status, "external-power-online")
        (self.ac / "online").write_text("0")
        (self.battery / "status").write_text("Charging")
        self.assertEqual(self.observe().status, "not-discharging")

    def test_unknown_ac_never_assumed_offline(self):
        (self.ac / "online").unlink()
        self.assertEqual(self.observe().status, "external-power-unknown")
        (self.root / "AC").unlink()
        self.assertEqual(self.observe().status, "external-power-unknown")

    def test_charge_only_and_bad_energy(self):
        (self.battery / "energy_now").unlink()
        (self.battery / "charge_now").write_text("4000000")
        self.assertEqual(self.observe().status, "energy-unavailable")
        for raw in ("-1", "50000001", "NaN", "10000000001"):
            (self.battery / "energy_now").write_text(raw)
            self.assertEqual(self.observe().status, "energy-unavailable")

    def test_no_battery_and_multiple(self):
        (self.battery / "present").write_text("0")
        self.assertEqual(self.observe().status, "no-battery")
        (self.battery / "present").write_text("1")
        self.supply("BAT1", type="Battery", present="1", status="Discharging",
                    energy_now="10000000", energy_full="20000000")
        self.assertEqual(self.observe().status, "multiple-batteries-unsupported")

    def test_device_scope_ignored(self):
        self.supply("mouse", type="Battery", scope="Device")
        self.assertEqual(self.observe().status, "discharging")

    def test_external_link_and_special_file(self):
        outside = self.base / "outside"
        outside.mkdir()
        (self.root / "other").symlink_to(outside)
        self.assertEqual(self.observe().status, "unsupported-device-path")
        (self.root / "other").unlink()
        (self.battery / "energy_now").unlink()
        os.mkfifo(self.battery / "energy_now")
        self.assertEqual(self.observe().status, "energy-unavailable")

    def test_external_power_changes_after_initial_read(self):
        original = energy.field
        def changed(fd, key):
            value = original(fd, key)
            if key == "energy_now":
                (self.ac / "online").write_text("1")
            return value
        with patch("apps.compat.energy.field", side_effect=changed):
            self.assertEqual(self.observe().status, "changed-during-read")

    def test_optional_power_no_invention(self):
        (self.battery / "power_now").unlink()
        self.assertIsNone(self.observe().public()["reported_power_w"])

    def test_bound_read_and_supply_count(self):
        (self.battery / "energy_now").write_text("0" * 257)
        self.assertEqual(self.observe().status, "energy-unavailable")
        with patch("apps.compat.energy.MAX_SUPPLIES", 1):
            self.assertEqual(self.observe().status, "unavailable")

    def fake_measure(self, samples, *, suspend=False):
        now = [0]
        values = iter(samples)
        def clock():
            return now[0], now[0] + (20 if suspend and now[0] else 0)
        def sleep(seconds):
            now[0] += seconds
        return energy.measure(10, 5, reader=lambda: next(values), clock=clock, sleep=sleep)

    def sample(self, value, identity=("battery",), full=50000000):
        return energy.Sample("discharging", identity, value, full, 8000000, "offline")

    def test_energy_delta_and_average(self):
        result = self.fake_measure([self.sample(40000000), self.sample(39990000), self.sample(39980000)])
        self.assertEqual(result["status"], "measured-discharge")
        self.assertEqual(result["samples"], 3)
        self.assertAlmostEqual(result["discharged_wh"], 0.02)
        self.assertAlmostEqual(result["average_w"], 7.2)
        self.assertFalse(result["app_attribution_verified"])
        self.assertFalse(result["policy_changed"])

    def test_unchanged_not_zero_power(self):
        result = self.fake_measure([self.sample(40000000)] * 3)
        self.assertEqual(result["status"], "below-gauge-resolution")
        self.assertIsNone(result["average_w"])

    def test_increasing_energy_discards_interval(self):
        result = self.fake_measure([self.sample(40000000), self.sample(40000001)])
        self.assertEqual(result["status"], "energy-increased-or-gauge-recalibrated")
        self.assertIsNone(result["discharged_wh"])

    def test_power_transition_and_replacement(self):
        for sample, expected in ((energy.Sample("external-power-online"), "external-power-online"),
                                 (self.sample(39990000, identity=("other",)), "battery-or-supply-changed"),
                                 (self.sample(39990000, full=51000000), "battery-or-supply-changed")):
            result = self.fake_measure([self.sample(40000000), sample])
            self.assertEqual(result["status"], expected)
            self.assertIsNone(result["average_w"])

    def test_suspend_discards(self):
        result = self.fake_measure([self.sample(40000000), self.sample(39990000)], suspend=True)
        self.assertEqual(result["status"], "suspend-or-clock-discontinuity")
        self.assertIsNone(result["discharged_wh"])

    def test_suspend_during_initial_observation(self):
        boot = [0]
        def reader():
            boot[0] += 30
            return self.sample(40000000)
        result = energy.measure(10, 5, reader=reader, clock=lambda: (0, boot[0]),
                                sleep=lambda _: self.fail("must not sleep"))
        self.assertEqual(result["status"], "suspend-or-clock-discontinuity")
        self.assertEqual(result["samples"], 0)
        self.assertIsNone(result["average_w"])

    def test_suspend_after_sleep_avoids_expensive_observation(self):
        now = [0]
        boot = [0]
        def sleep(delta):
            now[0] += delta
            boot[0] += delta + 30
        with patch("apps.compat.energy.observe", return_value=self.sample(40000000)) as reader:
            result = energy.measure(10, 5, reader=reader, clock=lambda: (now[0], boot[0]), sleep=sleep)
        self.assertEqual(result["status"], "suspend-or-clock-discontinuity")
        self.assertEqual(result["samples"], 1)
        self.assertEqual(reader.call_count, 1)

    def test_invalid_ranges_no_read(self):
        for duration, interval in ((9, 5), (3601, 5), (10, 11), (10, 4), (True, 5)):
            with self.assertRaises(CompatError):
                energy.measure(duration, interval, reader=lambda: self.fail("must not read"))

    def test_cli_and_no_measure_on_snapshot(self):
        with patch("apps.compat.energy.observe", return_value=self.sample(40000000)), \
                patch("apps.compat.energy.measure") as measure, contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(energy.main(["snapshot"]), 0)
            measure.assert_not_called()
        self.assertEqual(json.loads(out.getvalue())["energy_wh"], 40)
        with patch("apps.compat.energy.measure", return_value={"status": "test"}) as run, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(energy.main(["measure", "--duration", "10"]), 0)
            run.assert_called_once_with(10, 10)


if __name__ == "__main__":
    unittest.main()
