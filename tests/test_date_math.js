// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const civilDate = {};
vm.createContext(civilDate);
vm.runInContext(fs.readFileSync(path.join(__dirname, "../companion-shell/CivilDate.js"), "utf8")
    .replace(/^\.pragma library\s*/m, ""), civilDate);
let count = 0;
const check = (actual, expected, label) => { assert.deepEqual(actual, expected, label); count++; };
const parse = civilDate.parseIso;
const iso = civilDate.formatIso;

for (const date of ["0001-01-01", "0099-12-31", "1900-03-01", "2000-02-29", "2024-02-29", "9999-12-31"]) {
    check(iso(parse(date)), date, "valid ISO round trip");
    check(iso(civilDate.fromDayNumber(civilDate.dayNumber(parse(date)))), date, "serial round trip");
}
for (const date of ["0000-01-01", "10000-01-01", "2025-02-29", "1900-02-29", "2026-04-31", "2026-13-01",
    "2026-00-01", "2026-01-00", "2026-01-32", "26-12-02", "2026-2-02", "2026-12-2", "12/02/2026", "2026-12-02T00:00:00Z", "", null, 20261202]) {
    check(parse(date), null, "reject invalid and ambiguous date " + date);
}
check(iso(parse(" 2026-12-02 ")), "2026-12-02", "allow harmless paste whitespace");
check(civilDate.dayNumber(parse("1970-01-01")), 0, "epoch");
check(civilDate.fullLabel(parse("0001-01-01")), "1년 1월 1일 월요일", "early year weekday");
check(civilDate.fullLabel(parse("2026-12-02")), "2026년 12월 2일 수요일", "Korean weekday");
check(civilDate.fullLabel(null), "", "invalid label");
check(civilDate.daysInMonth(2000, 2), 29, "400 year leap rule");
check(civilDate.daysInMonth(1900, 2), 28, "100 year non-leap rule");
check(civilDate.daysInMonth(2024, 2), 29, "ordinary leap year");
check(civilDate.daysInMonth(2025, 2), 28, "ordinary non-leap year");
check(civilDate.daysInMonth(1.5, 1), 0, "noninteger year rejected");
check(civilDate.daysInMonth(2026, NaN), 0, "nonfinite month rejected");

check(civilDate.difference(parse("2024-02-28"), parse("2024-03-01")), 2, "cross leap day");
check(civilDate.difference(parse("2026-12-31"), parse("2027-01-01")), 1, "year boundary");
check(civilDate.difference(parse("2027-01-01"), parse("2026-12-31")), -1, "negative difference");
check(civilDate.difference(parse("2026-12-02"), parse("2026-12-02")), 0, "same day");
check(civilDate.difference(null, parse("2026-12-02")), null, "invalid difference");
check(civilDate.difference(parse("0001-01-01"), parse("9999-12-31")), 3652058, "full supported range");
// US DST boundaries. These are calendar days, regardless of the process time zone.
check(civilDate.difference(parse("2026-03-07"), parse("2026-03-09")), 2, "spring DST boundary");
check(civilDate.difference(parse("2026-10-31"), parse("2026-11-02")), 2, "fall DST boundary");
check(iso(civilDate.fromLocalDate(new Date(2026, 11, 2, 23, 59))), "2026-12-02", "local date ignores UTC day");
check(civilDate.fromLocalDate(new Date(NaN)), null, "invalid local Date");

check(iso(civilDate.addDays(parse("2024-02-28"), 1)), "2024-02-29", "add leap day");
check(iso(civilDate.addDays(parse("2024-03-01"), -1)), "2024-02-29", "subtract leap day");
check(civilDate.addDays(parse("0001-01-01"), -1), null, "minimum boundary");
check(civilDate.addDays(parse("9999-12-31"), 1), null, "maximum boundary");
for (const value of [NaN, Infinity, 0.5, null, "1", Number.MAX_VALUE])
    check(civilDate.addDays(parse("2026-12-02"), value), null, "invalid or out-of-range offset");
for (const [text, expected] of [["0", 0], ["-3", -3], ["+12", 12], [" 7 ", 7], ["3652058", 3652058]])
    check(civilDate.parseDays(text), expected, "integer offset");
for (const text of ["", "1.5", "1e3", "NaN", "Infinity", "1 2", "--2", "99999999", null, 7])
    check(civilDate.parseDays(text), null, "invalid offset");
check(iso(civilDate.addDays(parse("0001-01-01"), 3652058)), "9999-12-31", "positive full-range offset");
check(iso(civilDate.addDays(parse("9999-12-31"), -3652058)), "0001-01-01", "negative full-range offset");
check(civilDate.fromDayNumber(Infinity), null, "nonfinite day number");
check(civilDate.fromDayNumber(1.5), null, "fractional day number");
console.log(`Civil date arithmetic: ${count} assertions passed (TZ=${process.env.TZ || "system"}).`);
