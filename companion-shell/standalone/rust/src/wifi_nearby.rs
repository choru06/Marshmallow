// SPDX-License-Identifier: MIT
//! `--helper wifi-nearby`: one explicit scan, matching wifi_nearby.py.
use super::shell_helpers::{refusal, tool, Refusal, Reply};
use serde_json::{json, Value};
use std::{collections::{HashMap, HashSet}, time::Duration};

const FAILED: Refusal = refusal("wifi-scan-failed", "주변 Wi-Fi를 찾지 못했습니다. Wi-Fi를 확인하고 다시 시도하세요.");
const COLUMNS: &str = "IN-USE,SSID,BSSID,SIGNAL,SECURITY,FREQ";

#[derive(Clone)]
struct Station { name: String, address: String, signal: u32, security: &'static str, active: bool, band: Option<&'static str> }

/// nmcli's terse mode escapes both colons and backslashes.
pub(super) fn fields(line: &str) -> Option<Vec<String>> {
    let (mut row, mut part, mut rest) = (Vec::new(), String::new(), line.chars());
    while let Some(c) = rest.next() {
        match c {
            '\\' => part.push(rest.next().filter(|c| matches!(c, '\\' | ':'))?),
            ':' => row.push(std::mem::take(&mut part)),
            _ => part.push(c),
        }
    }
    row.push(part);
    Some(row)
}

/// "personal" can be joined with a password; "enterprise" and "other" cannot.
fn security(text: &str) -> &'static str {
    if matches!(text, "" | "--") { return "open"; }
    let mut kinds = text.split_whitespace().peekable();
    if text.split_whitespace().any(|kind| kind == "802.1X") { return "enterprise"; }
    if kinds.peek().is_some() && kinds.all(|kind| matches!(kind, "WPA1" | "WPA2" | "WPA3")) { "personal" } else { "other" }
}

/// Characters that break a line or reorder the text around a name.
fn hides_text(c: char) -> bool {
    c.is_control() || matches!(c as u32, 0x202a..=0x202e | 0x2066..=0x2069)
}

/// Never guessed from the name.
fn band(text: &str) -> Option<&'static str> {
    let digits = text.strip_suffix(" MHz").filter(|digits| digits.len() == 4 && digits.bytes().all(|b| b.is_ascii_digit()))?;
    match digits.parse::<u32>().ok()? { 2400..=2500 => Some("2.4"), 4900..=5924 => Some("5"), 5925..=7125 => Some("6"), _ => None }
}

fn hardware(address: &str) -> bool {
    address.len() == 17 && address.bytes().enumerate().all(|(at, b)| if at % 3 == 2 { b == b':' } else { b.is_ascii_hexdigit() })
}

fn station(line: &str) -> Option<Station> {
    let mut row = fields(line)?;
    // Without a frequency.
    if row.len() == 5 { row.push(String::new()); }
    let [active, name, address, signal, secured, frequency] = <[String; 6]>::try_from(row).ok()?;
    let usable = matches!(active.as_str(), "" | "*") && !name.is_empty() && name.chars().count() <= 256 && !name.chars().any(hides_text)
        && hardware(&address) && (1..=3).contains(&signal.len()) && signal.bytes().all(|b| b.is_ascii_digit());
    let signal = signal.parse().ok().filter(|level| usable && *level <= 100)?;
    Some(Station { name, address: address.to_ascii_uppercase(), signal, security: security(&secured), active: active == "*", band: band(&frequency) })
}

fn parse(raw: &str) -> Vec<Value> {
    let mut found: HashMap<String, Station> = HashMap::new();
    let (mut conflicts, mut mixed) = (HashSet::new(), HashSet::new());
    for mut item in raw.split('\n').filter_map(station) {
        if let Some(previous) = found.get(&item.address) {
            if previous.name != item.name || previous.security != item.security { conflicts.insert(item.address); continue; }
            item.signal = item.signal.max(previous.signal);
            item.active |= previous.active;
            if previous.band.is_some() && item.band.is_some() && previous.band != item.band { mixed.insert(item.address.clone()); }
            item.band = item.band.or(previous.band);
        }
        if mixed.contains(&item.address) { item.band = None; }
        found.insert(item.address.clone(), item);
    }
    let mut rows: Vec<_> = found.into_values().filter(|item| !conflicts.contains(&item.address)).collect();
    rows.sort_by_cached_key(|item| (!item.active, 100 - item.signal, caseless::default_case_fold_str(&item.name), item.address.clone()));
    // One row for each name and kind of security: the connected or strongest station.
    let mut seen = HashSet::new();
    rows.retain(|item| seen.insert((item.name.clone(), item.security)));
    rows.into_iter().take(40).map(|item| {
        let mut row = json!({"name": item.name, "bssid": item.address, "signal": item.signal,
            "open": item.security == "open", "security": item.security, "active": item.active});
        if let Some(band) = item.band { row["band"] = band.into(); }
        row
    }).collect()
}

pub(super) fn scan() -> Reply<Value> {
    let args = ["-t", "-e", "yes", "-f", COLUMNS, "device", "wifi", "list", "--rescan", "yes"];
    match tool("nmcli", &args, Duration::from_secs(12), 1 << 20) {
        Some((0, raw)) => Ok(json!({"wifiNearby": parse(&String::from_utf8_lossy(&raw))})),
        _ => Err(FAILED),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn stations_are_merged_sorted_and_classified() {
        let rows = parse("\
            :Cafe:AA:BB:CC:DD:EE:01:90::2412 MHz\n\
            :Ca\\:fe\\\\:AA\\:BB\\:CC\\:DD\\:EE\\:02:40:WPA2 WPA3:5180 MHz\n\
            *:집:aa\\:bb\\:cc\\:dd\\:ee\\:03:20:WPA2:6000 MHz\n\
            :집:AA\\:BB\\:CC\\:DD\\:EE\\:04:80:WPA2:2412 MHz\n\
            :Work:AA\\:BB\\:CC\\:DD\\:EE\\:05:70:WPA2 802.1X:9999 MHz\n\
            :Twin:AA\\:BB\\:CC\\:DD\\:EE\\:06:70::2412 MHz\n:Other:AA\\:BB\\:CC\\:DD\\:EE\\:06:70::2412 MHz\n\
            :Mix:AA\\:BB\\:CC\\:DD\\:EE\\:07:10:WEP:2412 MHz\n:Mix:AA\\:BB\\:CC\\:DD\\:EE\\:07:30:WEP:5180 MHz\n\
            :Bad:AA\\:BB\\:CC\\:DD\\:EE\\:08:101::2412 MHz\n::AA\\:BB\\:CC\\:DD\\:EE\\:09:50::2412 MHz\nBad\\x\n");
        assert_eq!(json!(rows), json!([
            {"name": "집", "bssid": "AA:BB:CC:DD:EE:03", "signal": 20, "open": false, "security": "personal", "active": true, "band": "6"},
            {"name": "Work", "bssid": "AA:BB:CC:DD:EE:05", "signal": 70, "open": false, "security": "enterprise", "active": false},
            {"name": "Ca:fe\\", "bssid": "AA:BB:CC:DD:EE:02", "signal": 40, "open": false, "security": "personal", "active": false, "band": "5"},
            {"name": "Mix", "bssid": "AA:BB:CC:DD:EE:07", "signal": 30, "open": false, "security": "other", "active": false},
        ]));
    }
}
