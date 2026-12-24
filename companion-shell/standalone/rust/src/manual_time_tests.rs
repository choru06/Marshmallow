// SPDX-License-Identifier: MIT
use super::*;

fn at(text: &str) -> Civil { Civil::parse(text).unwrap_or_else(|| panic!("{text}")) }
fn utc(text: &str) -> i64 {
    // Only for building expectations: the same civil arithmetic, at offset zero.
    Civil::parse(text).map(|civil| civil.seconds()).unwrap_or_else(|| panic!("{text}"))
}

/// A TZif version 2 file with the given transitions, offsets and footer.
fn tzif(transitions: &[(i64, u8)], offsets: &[(i32, bool)], footer: &str) -> Vec<u8> {
    let header = |data: &mut Vec<u8>, times: usize| {
        data.extend_from_slice(b"TZif2");
        data.extend_from_slice(&[0; 15]);
        for count in [0, 0, 0, times, offsets.len(), 4] { data.extend_from_slice(&(count as u32).to_be_bytes()); }
    };
    let body = |data: &mut Vec<u8>, wide: bool| {
        for (moment, _) in transitions {
            if wide { data.extend_from_slice(&moment.to_be_bytes()) } else { data.extend_from_slice(&(*moment as i32).to_be_bytes()) }
        }
        data.extend(transitions.iter().map(|(_, index)| *index));
        for (offset, daylight) in offsets {
            data.extend_from_slice(&offset.to_be_bytes());
            data.extend_from_slice(&[u8::from(*daylight), 0]);
        }
        data.extend_from_slice(b"ABC\0");
    };
    let mut data = Vec::new();
    header(&mut data, transitions.len());
    body(&mut data, false);
    header(&mut data, transitions.len());
    body(&mut data, true);
    data.push(b'\n');
    data.extend_from_slice(footer.as_bytes());
    data.push(b'\n');
    data
}

#[test]
fn typed_values_are_real_minutes_within_the_allowed_years() {
    assert_eq!(at("2026-12-24T09:05"), Civil { year: 2026, month: 12, day: 24, hour: 9, minute: 5 });
    for good in ["2020-01-01T00:00", "2100-12-31T23:59", "2024-02-29T12:00"] { assert!(Civil::parse(good).is_some(), "{good}"); }
    for bad in ["", "2026-12-24", "2026-12-24 09:05", "2026-12-24T9:05", "2026-12-24T09:05:00", "2019-12-31T23:59",
                "2101-01-01T00:00", "2023-02-29T00:00", "2026-04-31T00:00", "2026-13-01T00:00", "2026-00-10T00:00",
                "2026-12-00T00:00", "2026-12-24T24:00", "2026-12-24T23:60", "+026-12-24T09:05", "２０２６-12-24T09:05",
                "2026-12-24T09:0５"] {
        assert_eq!(Civil::parse(bad), None, "{bad:?}");
    }
    assert_eq!(at("2026-12-24T09:05").text(), "2026-12-24T09:05");
}

#[test]
fn civil_days_round_trip_across_leap_years_and_centuries() {
    assert_eq!(days_from_civil(1970, 1, 1), 0);
    assert_eq!(days_from_civil(2026, 12, 24), 20_811);
    assert_eq!(days_from_civil(1969, 12, 31), -1);
    for days in (-1000..80_000).step_by(7) {
        let (year, month, day) = civil_from_days(days);
        assert_eq!(days_from_civil(year, month, day), days);
    }
    assert_eq!(civil_from_days(days_from_civil(2100, 3, 1) - 1), (2100, 2, 28), "2100 is not a leap year");
    assert_eq!(civil_from_days(days_from_civil(2000, 3, 1) - 1), (2000, 2, 29));
}

#[test]
fn posix_footers_cover_fixed_northern_and_southern_rules() {
    assert_eq!(Posix::parse("KST-9"), Some(Rule::Fixed(9 * 3600)));
    assert_eq!(Posix::parse("<+0530>-5:30"), Some(Rule::Fixed(5 * 3600 + 1800)));
    assert_eq!(Posix::parse("<-03>3"), Some(Rule::Fixed(-3 * 3600)));
    assert_eq!(Posix::parse("UTC0"), Some(Rule::Fixed(0)));
    let new_york = Posix::parse("EST5EDT,M3.2.0,M11.1.0").unwrap();
    assert_eq!(new_york.offset(utc("2026-03-08T06:59")), -5 * 3600);
    assert_eq!(new_york.offset(utc("2026-03-08T07:00")), -4 * 3600);
    assert_eq!(new_york.offset(utc("2026-11-01T05:59")), -4 * 3600);
    assert_eq!(new_york.offset(utc("2026-11-01T06:00")), -5 * 3600);
    let sydney = Posix::parse("AEST-10AEDT,M10.1.0,M4.1.0/3").unwrap();
    assert_eq!(sydney.offset(utc("2026-01-15T00:00")), 11 * 3600);
    assert_eq!(sydney.offset(utc("2026-07-15T00:00")), 10 * 3600);
    // Last Sunday of March and October at 01:00 UTC in central Europe.
    let berlin = Posix::parse("CET-1CEST,M3.5.0,M10.5.0/3").unwrap();
    assert_eq!(berlin.offset(utc("2026-03-29T00:59")), 3600);
    assert_eq!(berlin.offset(utc("2026-03-29T01:00")), 7200);
    assert_eq!(berlin.offset(utc("2026-10-25T00:59")), 7200);
    assert_eq!(berlin.offset(utc("2026-10-25T01:00")), 3600);
    // Julian and zero-based days, and a negative and an extended transition time.
    let julian = Posix::parse("XXX0YYY,J60/-1,300/26").unwrap();
    assert_eq!(julian.offset(utc("2024-02-29T22:59")), 0, "J60 is March 1 even in a leap year");
    assert_eq!(julian.offset(utc("2024-02-29T23:00")), 3600);
    for bad in ["", "EST5EDT", "X-9", "<+09-9", "KST", "KST-9x", "EST5EDT,M3.2.0", "EST5EDT,M13.2.0,M11.1.0",
                "EST5EDT,M3.6.0,M11.1.0", "EST5EDT,M3.2.7,M11.1.0", "EST5EDT,J0,J100", "EST5EDT,366,1", "EST168"] {
        assert_eq!(Posix::parse(bad), None, "{bad:?}");
    }
}

#[test]
fn tzif_transitions_then_footer_decide_the_offset() {
    let spring = utc("2025-03-09T07:00");
    let autumn = utc("2025-11-02T06:00");
    let data = tzif(&[(spring, 1), (autumn, 0)], &[(-5 * 3600, false), (-4 * 3600, true)], "EST5EDT,M3.2.0,M11.1.0");
    let zone = Zone::parse(&data).unwrap();
    assert_eq!(zone.offset(spring - 1), -5 * 3600);
    assert_eq!(zone.offset(spring), -4 * 3600);
    assert_eq!(zone.offset(autumn), -5 * 3600);
    // After the last listed transition the footer continues the rule.
    assert_eq!(zone.offset(utc("2026-07-01T00:00")), -4 * 3600);
    assert_eq!(zone.offset(utc("2099-12-01T00:00")), -5 * 3600);
    assert_eq!(zone.local(utc("2026-12-24T00:30")), at("2026-12-23T19:30"));
    let fixed = Zone::parse(&tzif(&[], &[(9 * 3600, false)], "KST-9")).unwrap();
    assert_eq!(fixed.utc(at("2026-12-24T09:00")), Ok(utc("2026-12-24T00:00")));
    let no_footer = Zone::parse(&tzif(&[(spring, 1)], &[(0, false), (3600, false)], "")).unwrap();
    assert_eq!(no_footer.offset(utc("2090-01-01T00:00")), 3600, "the last type holds without a footer");
}

#[test]
fn damaged_tzif_files_are_refused() {
    let good = tzif(&[(100, 1)], &[(0, false), (3600, true)], "XXX0YYY,M3.2.0,M11.1.0");
    assert!(Zone::parse(&good).is_some());
    for length in [0, 3, 20, 44, good.len() / 2, good.len() - 1] {
        assert_eq!(Zone::parse(&good[..length]), None, "cut at {length}");
    }
    let mut magic = good.clone();
    magic[0] = b'X';
    assert_eq!(Zone::parse(&magic), None);
    let bad_index = tzif(&[(100, 2)], &[(0, false), (3600, true)], "");
    assert_eq!(Zone::parse(&bad_index), None);
    let unordered = tzif(&[(200, 1), (100, 0)], &[(0, false), (3600, true)], "");
    assert_eq!(Zone::parse(&unordered), None);
    let absurd = tzif(&[], &[(30 * 3600, false)], "");
    assert_eq!(Zone::parse(&absurd), None);
    let bad_footer = tzif(&[], &[(0, false)], "EST5EDT");
    assert_eq!(Zone::parse(&bad_footer), None);
}

#[test]
fn wall_times_at_daylight_saving_edges_convert_once_or_not_at_all() {
    let new_york = Zone::parse(&tzif(&[], &[(-5 * 3600, false)], "EST5EDT,M3.2.0,M11.1.0")).unwrap();
    let convert = |text: &str| new_york.utc(at(text));
    assert_eq!(convert("2026-03-08T01:59"), Ok(utc("2026-03-08T06:59")));
    assert_eq!(convert("2026-03-08T02:00"), Err(Unusable::Skipped));
    assert_eq!(convert("2026-03-08T02:30"), Err(Unusable::Skipped), "clocks jump from 02:00 to 03:00");
    assert_eq!(convert("2026-03-08T03:00"), Ok(utc("2026-03-08T07:00")));
    // 01:30 happens twice when clocks go back; the first (daylight) one is meant.
    assert_eq!(convert("2026-11-01T01:30"), Ok(utc("2026-11-01T05:30")));
    assert_eq!(convert("2026-11-01T02:00"), Ok(utc("2026-11-01T07:00")));
    assert_eq!(requested_usec(&new_york, at("2026-12-24T09:00")), Ok(utc("2026-12-24T14:00") * 1_000_000));
    let sydney = Zone::parse(&tzif(&[], &[(10 * 3600, false)], "AEST-10AEDT,M10.1.0,M4.1.0/3")).unwrap();
    assert_eq!(sydney.utc(at("2026-10-04T02:30")), Err(Unusable::Skipped));
    assert_eq!(sydney.utc(at("2026-04-05T02:30")), Ok(utc("2026-04-04T15:30")));
    assert_eq!(sydney.utc(at("2026-04-05T03:30")), Ok(utc("2026-04-04T17:30")));
    for zone in [&new_york, &sydney] {
        for hours in (0..24 * 366).step_by(5) {
            let instant = utc("2026-01-01T00:00") + hours * 3600 + 17 * 60;
            let local = zone.local(instant);
            assert_eq!(zone.local(zone.utc(local).unwrap()), local, "{local:?}");
        }
    }
}

#[test]
fn installed_zones_agree_when_the_system_has_them() {
    // Read the host's tzdata only when present, so a minimal builder still passes.
    let Some(new_york) = Zone::load("America/New_York") else { return };
    assert_eq!(new_york.utc(at("2026-03-08T02:30")), Err(Unusable::Skipped));
    assert_eq!(new_york.utc(at("2026-11-01T01:30")), Ok(utc("2026-11-01T05:30")));
    assert_eq!(new_york.utc(at("2070-07-04T12:00")), Ok(utc("2070-07-04T16:00")), "footer after the listed years");
    if let Some(seoul) = Zone::load("Asia/Seoul") {
        assert_eq!(seoul.utc(at("2026-12-24T09:00")), Ok(utc("2026-12-24T00:00")));
    }
    assert_eq!(Zone::load("UTC"), Some(Zone::fixed(0)), "UTC needs no file");
    assert_eq!(Zone::load("Not/A_Zone"), None);
}

#[test]
fn the_current_minute_is_shown_even_outside_the_allowed_years() {
    assert_eq!(local_now("UTC", 0).as_deref(), Some("1970-01-01T00:00"));
    assert_eq!(local_now("UTC", (utc("2026-12-24T13:45") as u64) * 1_000_000 + 59_999_999).as_deref(), Some("2026-12-24T13:45"));
    assert_eq!(local_now("Not/A_Zone", 0), None);
}
