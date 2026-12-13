// SPDX-License-Identifier: MIT
use super::*;

struct TestRoot(PathBuf);
impl Drop for TestRoot {
    fn drop(&mut self) { let _ = fs::remove_dir_all(&self.0); }
}
fn test_root(name: &str) -> TestRoot {
    let root = std::env::temp_dir().join(format!("mm-power-{name}-{}", std::process::id()));
    let _ = fs::remove_dir_all(&root);
    fs::create_dir_all(&root).unwrap();
    TestRoot(root)
}
fn put(root: &TestRoot, file: &str, content: &str) {
    let path = root.0.join(file);
    fs::create_dir_all(path.parent().unwrap()).unwrap();
    fs::write(path, content).unwrap();
}
fn code<T>(reply: Reply<T>) -> &'static str { reply.err().map_or("ok", |error| error.code) }
fn text_raw(text: &str) -> Raw { Raw::Text(text.into()) }

#[test]
fn missing_denied_and_failed_files_are_told_apart() {
    assert_eq!(raw(Ok("1\n".into())), text_raw("1\n"));
    assert_eq!(raw(Err(io::ErrorKind::NotFound.into())), Raw::Absent);
    assert_eq!(raw(Err(io::ErrorKind::PermissionDenied.into())), Raw::Denied);
    // ENODATA (61 on Linux): a battery driver with no power reading right now.
    assert_eq!(raw(Err(io::Error::from_raw_os_error(61))), Raw::Failed);
    assert_eq!(raw(Err(io::ErrorKind::InvalidData.into())), Raw::Failed);
    assert_eq!(read_raw(Path::new("/nonexistent/marshmallow/power")), Raw::Absent);
}

#[test]
fn a_zero_is_a_reading_and_a_missing_sensor_is_not() {
    assert_eq!(scaled(&text_raw("54000\n"), 0.001, &CELSIUS), Reading::Value(54.0));
    assert_eq!(scaled(&text_raw("0"), 0.001, &CELSIUS), Reading::Zero);
    assert_eq!(scaled(&Raw::Absent, 0.001, &CELSIUS), Reading::Absent);
    assert_eq!(scaled(&Raw::Denied, 0.001, &CELSIUS), Reading::Unreadable("permission"));
    assert_eq!(scaled(&Raw::Failed, 0.001, &CELSIUS), Reading::Unreadable("io"));
    for bad in ["", "abc", "5.5", "1 2"] {
        assert_eq!(scaled(&text_raw(bad), 0.001, &CELSIUS), Reading::Unreadable("format"), "{bad}");
    }
    // A firmware placeholder below absolute zero, and an impossible battery.
    assert_eq!(scaled(&text_raw("-274000"), 0.001, &CELSIUS), Reading::Unreadable("range"));
    assert_eq!(scaled(&text_raw("2000000000"), 1e-6, &WATTS), Reading::Unreadable("range"));
    assert_eq!(classify(f64::NAN, &WATTS), Reading::Unreadable("range"));
    assert_eq!(reading_json(&Reading::Value(12.34567), "W", "here", 3), json!({"state": "ok", "value": 12.346, "unit": "W", "source": "here"}));
    assert_eq!(reading_json(&Reading::Zero, "W", "here", 3), json!({"state": "zero", "value": 0, "unit": "W", "source": "here"}));
    assert_eq!(reading_json(&Reading::Absent, "W", "here", 3), json!({"state": "absent", "source": "here"}));
    assert_eq!(reading_json(&Reading::Unreadable("permission"), "J", "here", 6), json!({"state": "unreadable", "reason": "permission", "source": "here"}));
    assert_eq!(reading_json(&Reading::Unknown("no-estimate"), "s", "here", 0), json!({"state": "unknown", "reason": "no-estimate", "source": "here"}));
}

#[test]
fn battery_power_falls_back_to_current_times_voltage() {
    assert_eq!(supply_power(&text_raw("12500000"), &Raw::Absent, &Raw::Absent), (Reading::Value(12.5), "power_now"));
    // Some drivers sign power and current by direction.
    assert_eq!(supply_power(&text_raw("-8000000"), &Raw::Absent, &Raw::Absent), (Reading::Value(8.0), "power_now"));
    assert_eq!(supply_power(&Raw::Absent, &text_raw("-1500000"), &text_raw("12000000")), (Reading::Value(18.0), "current_now*voltage_now"));
    // power_now that does not answer is not the end either.
    assert_eq!(supply_power(&Raw::Failed, &text_raw("1000000"), &text_raw("11000000")), (Reading::Value(11.0), "current_now*voltage_now"));
    assert_eq!(supply_power(&text_raw("0"), &text_raw("1000000"), &text_raw("11000000")), (Reading::Zero, "power_now"));
    assert_eq!(supply_power(&Raw::Absent, &Raw::Absent, &Raw::Absent), (Reading::Absent, "current_now*voltage_now"));
    assert_eq!(supply_power(&Raw::Absent, &Raw::Denied, &text_raw("1")), (Reading::Unreadable("permission"), "current_now*voltage_now"));
    // When neither works, the reason power_now failed is kept.
    assert_eq!(supply_power(&Raw::Denied, &Raw::Absent, &Raw::Absent), (Reading::Unreadable("permission"), "power_now"));
    for (name, state) in [("Charging\n", Some("charging")), ("Discharging", Some("discharging")), ("Not charging", Some("not-charging")),
                          ("Full", Some("full")), ("Unknown", Some("unknown")), ("weird", None)] {
        assert_eq!(status(&text_raw(name)), state);
    }
    assert_eq!(status(&Raw::Absent), None);
}

#[test]
fn class_entries_are_filtered_and_in_natural_order() {
    let root = test_root("order");
    for name in ["thermal_zone10", "thermal_zone2", "thermal_zone0", "cooling_device0", "thermal_zone", "thermal_zonex", "thermal_zone1 x"] {
        fs::create_dir_all(root.0.join(name)).unwrap();
    }
    let names: Vec<String> = entries(&root.0, |name| numbered(name, "thermal_zone"), 64).into_iter().map(|(name, _)| name).collect();
    assert_eq!(names, ["thermal_zone0", "thermal_zone2", "thermal_zone10"]);
    assert_eq!(entries(&root.0, |name| numbered(name, "thermal_zone"), 2).len(), 2);
    assert!(entries(&root.0.join("missing"), |_| true, 64).is_empty());
    assert_eq!(hwmon_sensor("temp12_input"), Some("temp12"));
    for bad in ["temp_input", "temp1_label", "fan1_input", "temp1x_input"] { assert_eq!(hwmon_sensor(bad), None, "{bad}"); }
    for zone in ["intel-rapl:0", "intel-rapl:0:1", "intel-rapl-mmio:0"] { assert!(rapl_zone(zone), "{zone}"); }
    assert!(!rapl_zone("intel-rapl") && !rapl_zone("dtpm"));
    assert_eq!(text("  BAT0 \n"), Some("BAT0".into()));
    for bad in ["", "  ", "a\u{202e}b", "a\nb", &"x".repeat(65)] { assert_eq!(text(bad), None, "{bad:?}"); }
}

fn fake_machine(root: &TestRoot) {
    put(root, "class/power_supply/AC/type", "Mains\n");
    put(root, "class/power_supply/AC/online", "1\n");
    put(root, "class/power_supply/ucsi-source-psy-USBC000:001/type", "USB\n");
    put(root, "class/power_supply/ucsi-source-psy-USBC000:001/online", "0\n");
    put(root, "class/power_supply/BAT0/type", "Battery\n");
    put(root, "class/power_supply/BAT0/status", "Discharging\n");
    put(root, "class/power_supply/BAT0/power_now", "12500000\n");
    put(root, "class/power_supply/BAT1/type", "Battery\n");
    put(root, "class/power_supply/BAT1/status", "Charging\n");
    put(root, "class/power_supply/BAT1/current_now", "-1500000\n");
    put(root, "class/power_supply/BAT1/voltage_now", "12000000\n");
    put(root, "class/power_supply/BAT2/type", "Battery\n");
    put(root, "class/power_supply/BAT2/present", "0\n");
    put(root, "class/power_supply/BAT2/power_now", "0\n");
    put(root, "class/power_supply/BAT3/type", "Battery\n");
    put(root, "class/power_supply/BAT3/status", "Not charging\n");
    put(root, "class/power_supply/BAT3/power_now", "0\n");
    // A wireless mouse.
    put(root, "class/power_supply/hidpp_battery_0/type", "Battery\n");
    put(root, "class/power_supply/hidpp_battery_0/scope", "Device\n");
    put(root, "class/power_supply/hidpp_battery_0/power_now", "1000000\n");
    put(root, "class/thermal/thermal_zone0/type", "x86_pkg_temp\n");
    put(root, "class/thermal/thermal_zone0/temp", "54000\n");
    put(root, "class/thermal/thermal_zone1/type", "acpitz\n");
    put(root, "class/thermal/thermal_zone1/temp", "0\n");
    put(root, "class/thermal/thermal_zone2/type", "iwlwifi_1\n");
    put(root, "class/thermal/thermal_zone10/type", "bad\n");
    put(root, "class/thermal/thermal_zone10/temp", "-274000\n");
    put(root, "class/thermal/cooling_device0/type", "Processor\n");
    put(root, "class/hwmon/hwmon0/name", "coretemp\n");
    put(root, "class/hwmon/hwmon0/temp1_input", "61000\n");
    put(root, "class/hwmon/hwmon0/temp1_label", "Package id 0\n");
    put(root, "class/hwmon/hwmon0/temp2_input", "abc\n");
    put(root, "class/hwmon/hwmon0/temp10_input", "40000\n");
    put(root, "class/hwmon/hwmon0/fan1_input", "2000\n");
    put(root, "class/hwmon/hwmon1/name", "nvme\n");
    put(root, "class/hwmon/hwmon1/temp1_input", "38850\n");
    fs::create_dir_all(root.0.join("class/powercap/intel-rapl")).unwrap();
    put(root, "class/powercap/intel-rapl:0/name", "package-0\n");
    put(root, "class/powercap/intel-rapl:0/energy_uj", "123456789\n");
    put(root, "class/powercap/intel-rapl:0/max_energy_range_uj", "262143328850\n");
    put(root, "class/powercap/intel-rapl:0:0/name", "core\n");
}

#[test]
fn sensors_of_a_fake_machine() {
    let root = test_root("sensors");
    fake_machine(&root);
    let ok = |value: f64, unit: &str, source: &str| json!({"state": "ok", "value": value, "unit": unit, "source": source});
    assert_eq!(sysfs_sensors(&root.0), json!({
        "powerSupplies": [
            {"name": "BAT0", "status": "discharging", "power": ok(12.5, "W", "sysfs:power_supply/BAT0/power_now")},
            {"name": "BAT1", "status": "charging", "power": ok(18.0, "W", "sysfs:power_supply/BAT1/current_now*voltage_now")},
            {"name": "BAT2", "status": null, "power": {"state": "absent", "source": "sysfs:power_supply/BAT2/present"}},
            {"name": "BAT3", "status": "not-charging", "power": {"state": "zero", "value": 0, "unit": "W", "source": "sysfs:power_supply/BAT3/power_now"}},
        ],
        "lineOnline": true,
        "thermalZones": [
            {"zone": "thermal_zone0", "type": "x86_pkg_temp", "temperature": ok(54.0, "°C", "sysfs:thermal/thermal_zone0/temp")},
            {"zone": "thermal_zone1", "type": "acpitz", "temperature": {"state": "zero", "value": 0, "unit": "°C", "source": "sysfs:thermal/thermal_zone1/temp"}},
            {"zone": "thermal_zone2", "type": "iwlwifi_1", "temperature": {"state": "absent", "source": "sysfs:thermal/thermal_zone2/temp"}},
            {"zone": "thermal_zone10", "type": "bad", "temperature": {"state": "unreadable", "reason": "range", "source": "sysfs:thermal/thermal_zone10/temp"}},
        ],
        "hwmon": [
            {"chip": "hwmon0", "name": "coretemp", "sensor": "temp1", "label": "Package id 0", "temperature": ok(61.0, "°C", "sysfs:hwmon/hwmon0/temp1_input")},
            {"chip": "hwmon0", "name": "coretemp", "sensor": "temp2", "label": null,
             "temperature": {"state": "unreadable", "reason": "format", "source": "sysfs:hwmon/hwmon0/temp2_input"}},
            {"chip": "hwmon0", "name": "coretemp", "sensor": "temp10", "label": null, "temperature": ok(40.0, "°C", "sysfs:hwmon/hwmon0/temp10_input")},
            {"chip": "hwmon1", "name": "nvme", "sensor": "temp1", "label": null, "temperature": ok(38.85, "°C", "sysfs:hwmon/hwmon1/temp1_input")},
        ],
        "rapl": [
            {"zone": "intel-rapl:0", "name": "package-0", "energy": ok(123.456789, "J", "sysfs:powercap/intel-rapl:0/energy_uj"),
             "maxEnergyRange": ok(262143.32885, "J", "sysfs:powercap/intel-rapl:0/max_energy_range_uj")},
            {"zone": "intel-rapl:0:0", "name": "core", "energy": {"state": "absent", "source": "sysfs:powercap/intel-rapl:0:0/energy_uj"},
             "maxEnergyRange": {"state": "absent", "source": "sysfs:powercap/intel-rapl:0:0/max_energy_range_uj"}},
        ],
    }));
}

#[test]
fn a_machine_without_sensors_reports_empty_lists() {
    let root = test_root("empty");
    assert_eq!(sysfs_sensors(&root.0), json!({"powerSupplies": [], "lineOnline": null, "thermalZones": [], "hwmon": [], "rapl": []}));
    // Only an unplugged charger: line power is known to be off.
    put(&root, "class/power_supply/AC/type", "Mains\n");
    put(&root, "class/power_supply/AC/online", "0\n");
    assert_eq!(supplies(&root.0), (vec![], Some(false)));
}

fn battery() -> UpBattery {
    UpBattery {
        kind: Ok(2), supply: Ok(true), present: Ok(true), native: Ok("BAT0".into()), state: Ok(2), rate: Ok(9.87654),
        energy: Ok(40.5), full: Ok(0.0), empty: Ok(7200), filled: Ok(0),
    }
}

#[test]
fn upower_batteries_keep_zero_apart_from_missing_and_unknown() {
    let source = |field: &str| format!("upower:BAT0/{field}");
    assert_eq!(upower_battery(&battery()), Some(json!({
        "name": "BAT0", "present": true, "state": "discharging",
        "energyRate": {"state": "ok", "value": 9.877, "unit": "W", "source": source("EnergyRate")},
        "energy": {"state": "ok", "value": 40.5, "unit": "Wh", "source": source("Energy")},
        "energyFull": {"state": "zero", "value": 0, "unit": "Wh", "source": source("EnergyFull")},
        "timeToEmpty": {"state": "ok", "value": 7200.0, "unit": "s", "source": source("TimeToEmpty")},
        "timeToFull": {"state": "unknown", "reason": "no-estimate", "source": source("TimeToFull")},
    })));
    let odd = UpBattery { native: Ok("/sys/devices/LNXSYSTM:00/PNP0C0A:00/power_supply/BAT1".into()), state: Ok(9),
                          rate: Err(Reading::Absent), energy: Err(Reading::Unreadable("format")), empty: Ok(-5), ..battery() };
    let row = upower_battery(&odd).unwrap();
    assert_eq!((&row["name"], &row["state"]), (&json!("BAT1"), &json!("unknown")));
    assert_eq!(row["energyRate"], json!({"state": "absent", "source": "upower:BAT1/EnergyRate"}));
    assert_eq!(row["energy"]["reason"], "format");
    assert_eq!(row["timeToEmpty"]["reason"], "range");
    // An empty bay has nothing to measure, even where UPower says 0.
    let empty_bay = upower_battery(&UpBattery { present: Ok(false), ..battery() }).unwrap();
    assert_eq!(empty_bay["energyFull"], json!({"state": "absent", "source": "upower:BAT0/EnergyFull"}));
    // Line power, a mouse, and a record without a type are not the machine's batteries.
    for other in [UpBattery { kind: Ok(1), ..battery() }, UpBattery { supply: Ok(false), ..battery() }, UpBattery { kind: Err(Reading::Absent), ..battery() }] {
        assert_eq!(upower_battery(&other), None);
    }
    assert_eq!(upower_battery(&UpBattery { native: Err(Reading::Absent), ..battery() }).unwrap()["energy"]["source"], "upower:battery/Energy");
}

#[test]
fn rapl_counters_cross_one_wrap_only() {
    assert_eq!(rapl_delta(100, 250, None), Some(150));
    assert_eq!(rapl_delta(1_900, 100, Some(2_000)), Some(200));
    assert_eq!(rapl_delta(1_900, 100, None), None);
    // A range smaller than the earlier reading is not a wrap.
    assert_eq!(rapl_delta(1_900, 100, Some(1_000)), None);
    assert_eq!(counter(&text_raw("-1")), Err(Reading::Unreadable("range")));
    assert_eq!(joules(&Ok(2_500_000)), Reading::Value(2.5));
    assert_eq!(joules(&Ok(0)), Reading::Zero);
}

fn clocks(at: u64, boot: u64) -> (Duration, Duration) { (Duration::from_secs(at), Duration::from_secs(boot)) }

#[test]
fn a_sample_averages_discharge_and_rapl_and_keeps_the_hottest_reading() {
    let root = test_root("sample");
    put(&root, "class/power_supply/AC/type", "Mains\n");
    put(&root, "class/power_supply/AC/online", "0\n");
    put(&root, "class/power_supply/BAT0/type", "Battery\n");
    put(&root, "class/power_supply/BAT0/status", "Discharging\n");
    put(&root, "class/power_supply/BAT0/power_now", "10000000\n");
    put(&root, "class/thermal/thermal_zone0/temp", "50000\n");
    put(&root, "class/hwmon/hwmon0/temp1_input", "abc\n");
    put(&root, "class/powercap/intel-rapl:0/name", "package-0\n");
    put(&root, "class/powercap/intel-rapl:0/energy_uj", "1000000\n");
    put(&root, "class/powercap/intel-rapl:0/max_energy_range_uj", "2000000\n");
    put(&root, "class/powercap/intel-rapl:1/energy_uj", "5\n");
    let mut steps = Vec::new();
    let value = sample_tree(&root.0, 2, |step| {
        steps.push(step);
        match step {
            0 => clocks(0, 100),
            1 => {
                put(&root, "class/power_supply/BAT0/power_now", "14000000\n");
                put(&root, "class/powercap/intel-rapl:0/energy_uj", "1500000\n");
                put(&root, "class/thermal/thermal_zone0/temp", "70000\n");
                // intel-rapl:1 becomes unreadable partway.
                put(&root, "class/powercap/intel-rapl:1/energy_uj", "x\n");
                clocks(1, 101)
            }
            _ => {
                // Plugged in: this read is not a discharge.
                put(&root, "class/power_supply/BAT0/status", "Charging\n");
                put(&root, "class/power_supply/BAT0/power_now", "30000000\n");
                put(&root, "class/powercap/intel-rapl:0/energy_uj", "100000\n");
                put(&root, "class/thermal/thermal_zone0/temp", "60000\n");
                clocks(2, 102)
            }
        }
    }).unwrap();
    assert_eq!(steps, [0, 1, 2]);
    assert_eq!(value, json!({
        "seconds": 2, "elapsedSeconds": 2.0, "samples": 3,
        "batteryDischarge": {"state": "ok", "value": 12.0, "unit": "W", "source": "sysfs:power_supply"}, "dischargingSamples": 2,
        "rapl": [
            // 0.5 J, then 0.6 J across the wrap, over two seconds.
            {"zone": "intel-rapl:0", "name": "package-0", "averagePower": {"state": "ok", "value": 0.55, "unit": "W", "source": "sysfs:powercap/intel-rapl:0/energy_uj"}},
            {"zone": "intel-rapl:1", "name": null, "averagePower": {"state": "unreadable", "reason": "format", "source": "sysfs:powercap/intel-rapl:1/energy_uj"}},
        ],
        "maxTemperature": {"state": "ok", "value": 70.0, "unit": "°C", "source": "sysfs:thermal/thermal_zone0/temp"},
    }));
}

#[test]
fn a_sample_across_suspend_is_discarded() {
    let root = test_root("suspend");
    assert_eq!(code(sample_tree(&root.0, 1, |step| if step == 0 { clocks(0, 100) } else { clocks(1, 130) })), "power-sample-interrupted");
    // Nothing to read is still a result, not an error.
    let value = sample_tree(&root.0, 1, |step| clocks(step.into(), 100 + u64::from(step))).unwrap();
    assert_eq!(value["batteryDischarge"], json!({"state": "absent", "source": "sysfs:power_supply"}));
    assert_eq!(value["maxTemperature"], json!({"state": "absent", "source": "sysfs:thermal,hwmon"}));
    assert_eq!((&value["samples"], &value["dischargingSamples"], &value["rapl"]), (&json!(2), &json!(0), &json!([])));
}

fn supply(status: &'static str, power: Reading) -> Supply {
    Supply { name: "BAT0".into(), status: Some(status), power, method: "power_now" }
}
fn moment(batteries: Vec<Supply>) -> Snapshot {
    Snapshot { at: Duration::ZERO, boot: Duration::ZERO, batteries, temperatures: vec![], rapl: vec![] }
}

#[test]
fn discharge_tells_idle_batteries_from_missing_or_unreadable_ones() {
    assert_eq!(discharge(&[moment(vec![]), moment(vec![])]), (Reading::Absent, 0));
    assert_eq!(discharge(&[moment(vec![supply("charging", Reading::Value(5.0))])]), (Reading::Unknown("not-discharging"), 0));
    assert_eq!(discharge(&[moment(vec![supply("discharging", Reading::Unreadable("permission"))])]), (Reading::Unreadable("permission"), 0));
    assert_eq!(discharge(&[moment(vec![supply("discharging", Reading::Zero)])]), (Reading::Zero, 1));
    // Two batteries discharging together add up; a failed read is left out.
    assert_eq!(discharge(&[
        moment(vec![supply("discharging", Reading::Value(4.0)), supply("discharging", Reading::Value(3.0))]),
        moment(vec![supply("discharging", Reading::Value(5.0)), supply("discharging", Reading::Unreadable("io"))]),
        moment(vec![supply("discharging", Reading::Value(9.0)), supply("full", Reading::Zero)]),
    ]), (Reading::Value(8.0), 2));
}

#[test]
fn sample_length_is_one_to_sixty_plain_seconds() {
    for (text, seconds) in [("1", 1), ("05", 5), ("60", 60)] { assert_eq!(sample_seconds(text), Some(seconds)); }
    for bad in ["", "0", "61", "100", "+5", " 5", "5.0", "٥"] { assert_eq!(sample_seconds(bad), None, "{bad}"); }
    assert_eq!(code(sample(Some("0"))), "power-sample-seconds");
    assert_eq!(code(sample(Some("abc"))), "power-sample-seconds");
}
