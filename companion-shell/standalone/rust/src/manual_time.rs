// SPDX-License-Identifier: MIT
//! Setting the clock by hand: a date and a 24-hour time typed in the system
//! time zone become one UTC instant for timedate1 `SetTime`.
//!
//! The zone's own TZif file is read (RFC 8536), including its POSIX TZ footer
//! for instants after the last listed transition, so no TZ environment change
//! and no extra crate is needed. Only the standard library is used here.
use std::{env, fs::File, io::Read, path::PathBuf};

/// A typed value outside these years is refused before anything is asked.
pub(super) const FIRST_YEAR: i64 = 2020;
pub(super) const LAST_YEAR: i64 = 2100;
const DAY: i64 = 86_400;
/// zoneinfo files are a few KiB; anything far larger is not one.
const MAX_TZIF: u64 = 256 * 1024;

/// A wall-clock minute, without a zone.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) struct Civil { pub(super) year: i64, pub(super) month: u32, pub(super) day: u32, pub(super) hour: u32, pub(super) minute: u32 }

fn leap(year: i64) -> bool { (year % 4 == 0 && year % 100 != 0) || year % 400 == 0 }

fn month_days(year: i64, month: u32) -> u32 {
    match month { 2 if leap(year) => 29, 2 => 28, 4 | 6 | 9 | 11 => 30, _ => 31 }
}

/// Days since 1970-01-01 (proleptic Gregorian).
fn days_from_civil(year: i64, month: u32, day: u32) -> i64 {
    let year = if month <= 2 { year - 1 } else { year };
    let era = year.div_euclid(400);
    let of_era = year - era * 400;
    let month = i64::from(month);
    let of_year = (153 * (if month > 2 { month - 3 } else { month + 9 }) + 2) / 5 + i64::from(day) - 1;
    let of_era_days = of_era * 365 + of_era / 4 - of_era / 100 + of_year;
    era * 146_097 + of_era_days - 719_468
}

fn civil_from_days(days: i64) -> (i64, u32, u32) {
    let days = days + 719_468;
    let era = days.div_euclid(146_097);
    let of_era = days - era * 146_097;
    let year_of_era = (of_era - of_era / 1460 + of_era / 36_524 - of_era / 146_096) / 365;
    let of_year = of_era - (365 * year_of_era + year_of_era / 4 - year_of_era / 100);
    let shifted = (5 * of_year + 2) / 153;
    let day = (of_year - (153 * shifted + 2) / 5 + 1) as u32;
    let month = if shifted < 10 { shifted + 3 } else { shifted - 9 } as u32;
    (year_of_era + era * 400 + i64::from(month <= 2), month, day)
}

impl Civil {
    /// Exactly `YYYY-MM-DDTHH:MM`, a real calendar day, 24-hour, within the years above.
    pub(super) fn parse(text: &str) -> Option<Self> {
        let bytes = text.as_bytes();
        let shape = bytes.len() == 16 && bytes.iter().enumerate().all(|(at, byte)| match at {
            4 | 7 => *byte == b'-', 10 => *byte == b'T', 13 => *byte == b':', _ => byte.is_ascii_digit(),
        });
        if !shape { return None; }
        let number = |from: usize, to: usize| text[from..to].parse::<u32>().ok();
        let civil = Self { year: i64::from(number(0, 4)?), month: number(5, 7)?, day: number(8, 10)?,
                           hour: number(11, 13)?, minute: number(14, 16)? };
        ((FIRST_YEAR..=LAST_YEAR).contains(&civil.year) && (1..=12).contains(&civil.month)
            && (1..=month_days(civil.year, civil.month)).contains(&civil.day) && civil.hour < 24 && civil.minute < 60)
            .then_some(civil)
    }
    /// Seconds since the epoch as if this wall time were UTC.
    fn seconds(&self) -> i64 {
        days_from_civil(self.year, self.month, self.day) * DAY + i64::from(self.hour) * 3600 + i64::from(self.minute) * 60
    }
    fn from_seconds(seconds: i64) -> Self {
        let (year, month, day) = civil_from_days(seconds.div_euclid(DAY));
        let second = seconds.rem_euclid(DAY);
        Self { year, month, day, hour: (second / 3600) as u32, minute: (second % 3600 / 60) as u32 }
    }
    pub(super) fn text(&self) -> String {
        format!("{:04}-{:02}-{:02}T{:02}:{:02}", self.year, self.month, self.day, self.hour, self.minute)
    }
}

/// Where a POSIX rule's transition falls within a year.
#[derive(Clone, Copy, Debug, PartialEq)]
enum RuleDay { Julian(i64), Zero(i64), Month { month: u32, week: u32, weekday: i64 } }

impl RuleDay {
    /// Days since the epoch of this rule day in `year`.
    fn days(self, year: i64) -> i64 {
        let first = days_from_civil(year, 1, 1);
        match self {
            // Jn counts 1..=365 and never February 29.
            RuleDay::Julian(day) => first + day - 1 + i64::from(leap(year) && day >= 60),
            RuleDay::Zero(day) => first + day,
            RuleDay::Month { month, week, weekday } => {
                let start = days_from_civil(year, month, 1);
                // 1970-01-01 was a Thursday (4).
                let mut day = 1 + (weekday - (start + 4).rem_euclid(7)).rem_euclid(7) + 7 * (i64::from(week) - 1);
                while day > i64::from(month_days(year, month)) { day -= 7; }
                start + day - 1
            }
        }
    }
}

#[derive(Clone, Debug, PartialEq)]
enum Rule {
    Fixed(i32),
    Seasonal { standard: i32, daylight: i32, start: (RuleDay, i64), end: (RuleDay, i64) },
}

impl Rule {
    fn offset(&self, utc: i64) -> i32 {
        let (standard, daylight, start, end) = match self {
            Rule::Fixed(fixed) => return *fixed,
            Rule::Seasonal { standard, daylight, start, end } => (standard, daylight, start, end),
        };
        let year = Civil::from_seconds(utc + i64::from(*standard)).year;
        // The start is given in standard time, the end in daylight time.
        let begins = start.0.days(year) * DAY + start.1 - i64::from(*standard);
        let ends = end.0.days(year) * DAY + end.1 - i64::from(*daylight);
        let daylight_now = if begins < ends { (begins..ends).contains(&utc) } else { !(ends..begins).contains(&utc) };
        if daylight_now { *daylight } else { *standard }
    }
    fn offsets(&self) -> Vec<i32> {
        match self { Rule::Fixed(fixed) => vec![*fixed], Rule::Seasonal { standard, daylight, .. } => vec![*standard, *daylight] }
    }
}

/// A POSIX TZ string as found in a TZif footer, e.g. `KST-9` or `CET-1CEST,M3.5.0,M10.5.0/3`.
struct Posix<'a> { rest: &'a str }

impl<'a> Posix<'a> {
    fn take_while(&mut self, keep: impl Fn(u8) -> bool) -> &'a str {
        let end = self.rest.bytes().position(|byte| !keep(byte)).unwrap_or(self.rest.len());
        let (taken, rest) = self.rest.split_at(end);
        self.rest = rest;
        taken
    }
    fn eat(&mut self, byte: u8) -> bool {
        let found = self.rest.as_bytes().first() == Some(&byte);
        if found { self.rest = &self.rest[1..]; }
        found
    }
    fn name(&mut self) -> Option<()> {
        if self.eat(b'<') {
            let name = self.take_while(|byte| byte.is_ascii_alphanumeric() || byte == b'+' || byte == b'-');
            return (name.len() >= 3 && self.eat(b'>')).then_some(());
        }
        (self.take_while(|byte| byte.is_ascii_alphabetic()).len() >= 3).then_some(())
    }
    fn number(&mut self, most: i64) -> Option<i64> {
        let digits = self.take_while(|byte| byte.is_ascii_digit());
        if digits.is_empty() || digits.len() > 3 { return None; }
        digits.parse().ok().filter(|value| *value <= most)
    }
    /// `[+-]hh[:mm[:ss]]` in seconds; hours up to 167 as RFC 8536 allows.
    fn time(&mut self) -> Option<i64> {
        let sign = if self.eat(b'-') { -1 } else { self.eat(b'+'); 1 };
        let mut seconds = self.number(167)? * 3600;
        if self.eat(b':') {
            seconds += self.number(59)? * 60;
            if self.eat(b':') { seconds += self.number(59)?; }
        }
        Some(sign * seconds)
    }
    fn rule_day(&mut self) -> Option<(RuleDay, i64)> {
        let day = if self.eat(b'J') {
            RuleDay::Julian(self.number(365).filter(|day| *day >= 1)?)
        } else if self.eat(b'M') {
            let month = self.number(12).filter(|month| *month >= 1)? as u32;
            if !self.eat(b'.') { return None; }
            let week = self.number(5).filter(|week| *week >= 1)? as u32;
            if !self.eat(b'.') { return None; }
            RuleDay::Month { month, week, weekday: self.number(6)? }
        } else {
            RuleDay::Zero(self.number(365)?)
        };
        let at = if self.eat(b'/') { self.time()? } else { 7200 };
        Some((day, at))
    }
    fn parse(text: &'a str) -> Option<Rule> {
        let mut posix = Posix { rest: text };
        posix.name()?;
        // POSIX offsets count west of Greenwich; TZif offsets count east.
        let standard = i32::try_from(-posix.time()?).ok()?;
        if posix.rest.is_empty() { return Some(Rule::Fixed(standard)); }
        posix.name()?;
        let daylight = if posix.rest.starts_with(',') { standard + 3600 } else { i32::try_from(-posix.time()?).ok()? };
        // Without explicit dates POSIX leaves the rule to the implementation; refuse it.
        if !posix.eat(b',') { return None; }
        let start = posix.rule_day()?;
        if !posix.eat(b',') { return None; }
        let end = posix.rule_day()?;
        posix.rest.is_empty().then_some(Rule::Seasonal { standard, daylight, start, end })
    }
}

/// One zone's offsets from UTC over time.
#[derive(Clone, Debug, PartialEq)]
pub(super) struct Zone { transitions: Vec<(i64, usize)>, offsets: Vec<i32>, rule: Option<Rule> }

/// Why a typed wall time cannot become one instant.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum Unusable { Skipped }

struct Cursor<'a> { data: &'a [u8], at: usize }

impl Cursor<'_> {
    fn take(&mut self, length: usize) -> Option<&[u8]> {
        let end = self.at.checked_add(length)?;
        let bytes = self.data.get(self.at..end)?;
        self.at = end;
        Some(bytes)
    }
    fn u32(&mut self) -> Option<usize> { self.take(4).map(|b| u32::from_be_bytes([b[0], b[1], b[2], b[3]]) as usize) }
    fn time(&mut self, wide: bool) -> Option<i64> {
        if wide {
            self.take(8).map(|b| i64::from_be_bytes([b[0], b[1], b[2], b[3], b[4], b[5], b[6], b[7]]))
        } else {
            self.take(4).map(|b| i64::from(i32::from_be_bytes([b[0], b[1], b[2], b[3]])))
        }
    }
}

impl Zone {
    pub(super) fn fixed(offset: i32) -> Self { Self { transitions: Vec::new(), offsets: vec![offset], rule: None } }

    /// Parse a TZif file (versions 1 to 4). Leap-second records are skipped.
    pub(super) fn parse(data: &[u8]) -> Option<Self> {
        let mut cursor = Cursor { data, at: 0 };
        let header = |cursor: &mut Cursor| -> Option<(u8, [usize; 6])> {
            if cursor.take(4)? != b"TZif" { return None; }
            let version = cursor.take(1)?[0];
            cursor.take(15)?;
            let mut counts = [0; 6];
            for count in &mut counts { *count = cursor.u32()?; }
            Some((version, counts))
        };
        let (version, counts) = header(&mut cursor)?;
        let wide = version >= b'2';
        let counts = if wide {
            let [utc, standard, leaps, times, types, chars] = counts;
            cursor.take(times.checked_mul(5)?.checked_add(types.checked_mul(6)?)?.checked_add(chars)?
                .checked_add(leaps.checked_mul(8)?)?.checked_add(standard)?.checked_add(utc)?)?;
            header(&mut cursor)?.1
        } else { counts };
        let [utc, standard, leaps, times, types, chars] = counts;
        if types == 0 || times > 4096 || types > 256 || (utc != 0 && utc != types) || (standard != 0 && standard != types) { return None; }
        let mut moments = Vec::with_capacity(times);
        for _ in 0..times { moments.push(cursor.time(wide)?); }
        let indices = cursor.take(times)?.to_vec();
        let mut offsets = Vec::with_capacity(types);
        for _ in 0..types {
            let record = cursor.take(6)?;
            let offset = i32::from_be_bytes([record[0], record[1], record[2], record[3]]);
            if !(-25 * 3600..=26 * 3600).contains(&offset) || record[4] > 1 || usize::from(record[5]) >= chars.max(1) { return None; }
            offsets.push(offset);
        }
        cursor.take(chars)?;
        cursor.take(leaps.checked_mul(if wide { 12 } else { 8 })?)?;
        cursor.take(standard)?;
        cursor.take(utc)?;
        if moments.windows(2).any(|pair| pair[0] >= pair[1]) || indices.iter().any(|index| usize::from(*index) >= types) { return None; }
        let transitions = moments.into_iter().zip(indices.into_iter().map(usize::from)).collect();
        let rule = if wide {
            // "\n" footer "\n"; an empty footer means no rule after the last transition.
            let rest = &data[cursor.at..];
            let footer = rest.strip_prefix(b"\n")?;
            let end = footer.iter().position(|byte| *byte == b'\n')?;
            let footer = std::str::from_utf8(&footer[..end]).ok()?;
            if footer.is_empty() { None } else { Some(Posix::parse(footer)?) }
        } else { None };
        Some(Self { transitions, offsets, rule })
    }

    /// The zone the system names, read from `$TZDIR` or `/usr/share/zoneinfo`.
    /// The caller has already checked that `zone` is a plain identifier.
    pub(super) fn load(zone: &str) -> Option<Self> {
        if matches!(zone, "UTC" | "Etc/UTC" | "Etc/Universal" | "Universal" | "Zulu" | "Etc/Zulu") {
            return Some(Self::fixed(0));
        }
        let directory = env::var_os("TZDIR").map(PathBuf::from).filter(|path| path.is_absolute())
            .unwrap_or_else(|| PathBuf::from("/usr/share/zoneinfo"));
        let file = File::open(directory.join(zone)).ok()?;
        if !file.metadata().ok()?.is_file() { return None; }
        let mut data = Vec::new();
        file.take(MAX_TZIF + 1).read_to_end(&mut data).ok()?;
        if data.len() as u64 > MAX_TZIF { return None; }
        Self::parse(&data)
    }

    /// Seconds east of UTC in effect at `utc` (seconds since the epoch).
    pub(super) fn offset(&self, utc: i64) -> i32 {
        let passed = self.transitions.partition_point(|(moment, _)| *moment <= utc);
        match (passed, &self.rule) {
            (0, Some(rule)) if self.transitions.is_empty() => rule.offset(utc),
            // Before the first transition, type 0 holds (RFC 8536 section 3.2).
            (0, _) => self.offsets[0],
            (passed, Some(rule)) if passed == self.transitions.len() && utc > self.transitions[passed - 1].0 => rule.offset(utc),
            (passed, _) => self.offsets[self.transitions[passed - 1].1],
        }
    }

    /// The wall-clock minute at `utc` in this zone.
    pub(super) fn local(&self, utc: i64) -> Civil { Civil::from_seconds(utc + i64::from(self.offset(utc))) }

    /// The UTC instant (seconds) for a wall time in this zone. A time repeated
    /// when clocks go back means its first occurrence; a time skipped when
    /// clocks go forward has none.
    pub(super) fn utc(&self, civil: Civil) -> Result<i64, Unusable> {
        let local = civil.seconds();
        let mut candidates: Vec<i32> = self.offsets.clone();
        if let Some(rule) = &self.rule { candidates.extend(rule.offsets()); }
        candidates.sort_unstable();
        candidates.dedup();
        candidates.into_iter().map(|offset| local - i64::from(offset))
            .filter(|utc| self.offset(*utc) == (local - utc) as i32)
            .min().ok_or(Unusable::Skipped)
    }
}

/// The current wall-clock minute in `zone`, for prefilling the fields.
/// Any year that fits four digits is shown, so a clock reset to 1970 is visible.
pub(super) fn local_now(zone: &str, utc_usec: u64) -> Option<String> {
    let seconds = i64::try_from(utc_usec / 1_000_000).ok()?;
    let civil = Zone::load(zone)?.local(seconds);
    (0..=9999).contains(&civil.year).then(|| civil.text())
}

/// The microseconds since the epoch for `typed` in `zone`.
pub(super) fn requested_usec(zone: &Zone, typed: Civil) -> Result<i64, Unusable> {
    zone.utc(typed).map(|seconds| seconds * 1_000_000)
}

#[cfg(test)]
#[path = "manual_time_tests.rs"]
mod tests;
