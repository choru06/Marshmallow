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
// Inclusive calendar periods count both endpoints, including a one-day stay.
for (const [from, to, expected] of [
    ["2024-02-28", "2024-03-01", 3], ["2024-03-01", "2024-02-28", -3],
    ["2026-12-02", "2026-12-02", 1], ["2026-12-31", "2027-01-01", 2],
    ["2026-03-07", "2026-03-09", 3], ["2026-10-31", "2026-11-02", 3],
    ["0001-01-01", "9999-12-31", 3652059], ["9999-12-31", "0001-01-01", -3652059],
    [null, "2026-12-02", null], ["2026-12-02", null, null]
]) check(civilDate.calendarDaysBetween(parse(from), parse(to)), expected, "inclusive calendar period " + from + " / " + to);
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
for (const [text, expected] of [["\u22127", -7], ["\uff17", 7], ["\uff0b\uff11\uff12", 12]])
    check(civilDate.parseDays(text), expected, "minus sign and full-width digits (P22)");
for (const text of ["", "1.5", "1e3", "NaN", "Infinity", "1 2", "--2", "99999999", null, 7])
    check(civilDate.parseDays(text), null, "invalid offset");
check(iso(civilDate.addDays(parse("0001-01-01"), 3652058)), "9999-12-31", "positive full-range offset");
check(iso(civilDate.addDays(parse("9999-12-31"), -3652058)), "0001-01-01", "negative full-range offset");
check(civilDate.fromDayNumber(Infinity), null, "nonfinite day number");
check(civilDate.fromDayNumber(1.5), null, "fractional day number");

// Calendar month/year offsets clamp only once, in the destination month.
for (const [start, amount, unit, expected] of [
    ["2024-01-31", 1, "month", "2024-02-29"],
    ["2025-01-31", 1, "month", "2025-02-28"],
    ["2025-01-31", 2, "month", "2025-03-31"],
    ["2024-03-31", -1, "month", "2024-02-29"],
    ["2026-12-31", 1, "month", "2027-01-31"],
    ["2026-01-31", -1, "month", "2025-12-31"],
    ["2024-02-29", 1, "year", "2025-02-28"],
    ["2024-02-29", 4, "year", "2028-02-29"],
    ["2000-02-29", -100, "year", "1900-02-28"],
    ["2000-02-29", 400, "year", "2400-02-29"],
    ["0099-12-31", 1, "month", "0100-01-31"],
    ["0001-01-31", 119987, "month", "9999-12-31"],
    ["9999-12-31", -119987, "month", "0001-01-31"],
    ["0001-01-01", 9998, "year", "9999-01-01"],
    ["9999-12-31", -9998, "year", "0001-12-31"],
    ["2024-02-29", 0, "year", "2024-02-29"],
    ["2026-03-07", 1, "week", "2026-03-14"],
    ["2026-01-01", -1, "week", "2025-12-25"],
    ["2026-12-02", 7, "day", "2026-12-09"],
    ["2026-12-05", 1, "weekday", "2026-12-07"],
]) check(iso(civilDate.shiftDate(parse(start), amount, unit)), expected, "calendar offset " + start + " " + amount + " " + unit);
for (const [start, amount, unit] of [
    ["0001-01-01", -1, "month"], ["9999-12-31", 1, "month"],
    ["0001-01-01", -1, "year"], ["9999-12-31", 1, "year"],
    ["0001-01-01", -1, "week"], ["9999-12-31", 1, "week"],
    ["2026-01-01", 9999999, "month"], ["2026-01-01", 9999999, "year"],
    ["2026-01-01", 1, "unknown"],
]) check(civilDate.shiftDate(parse(start), amount, unit), null, "out-of-range or unknown calendar offset");
for (const unit of ["day", "weekday", "week", "month", "year"]) {
    for (const value of [NaN, Infinity, 0.5, null, "1", Number.MAX_VALUE])
        check(civilDate.shiftDate(parse("2026-01-01"), value, unit), null, "invalid offset " + unit);
    check(civilDate.shiftDate(null, 1, unit), null, "invalid origin " + unit);
}
// Calendar periods include both endpoints; date offsets exclude their origin.
for (const [from, to, expected] of [
    ["2026-12-04", "2026-12-07", 2], ["2026-12-07", "2026-12-04", -2],
    ["2026-12-04", "2026-12-04", 1], ["2026-12-05", "2026-12-05", 0],
    ["2026-12-05", "2026-12-06", 0], ["2026-12-06", "2026-12-05", 0],
    ["2026-12-05", "2026-12-07", 1], ["2026-12-07", "2026-12-05", -1],
    ["2026-12-01", "2026-12-31", 23], ["2024-02-28", "2024-03-01", 3],
    ["2026-03-07", "2026-03-09", 1], ["2026-10-31", "2026-11-02", 1],
    ["0001-01-01", "9999-12-31", 2608615], ["9999-12-31", "0001-01-01", -2608615],
    ["2026-12-25", "2026-12-25", 1], // Friday: holidays are deliberately not excluded.
]) check(civilDate.weekdaysBetween(parse(from), parse(to)), expected, "inclusive weekday period " + from + " / " + to);
check(civilDate.weekdaysBetween(null, parse("2026-12-02")), null, "invalid weekday period start");
check(civilDate.weekdaysBetween(parse("2026-12-02"), null), null, "invalid weekday period end");

for (const [start, amount, expected] of [
    ["2026-12-04", 1, "2026-12-07"], ["2026-12-07", -1, "2026-12-04"],
    ["2026-12-05", 1, "2026-12-07"], ["2026-12-06", 1, "2026-12-07"],
    ["2026-12-05", -1, "2026-12-04"], ["2026-12-06", -1, "2026-12-04"],
    ["2026-12-05", 0, "2026-12-05"], ["2026-12-06", 0, "2026-12-06"],
    ["2026-12-04", 5, "2026-12-11"], ["2026-12-05", 5, "2026-12-11"],
    ["2026-12-06", 10, "2026-12-18"], ["2026-12-07", -5, "2026-11-30"],
    ["2026-12-05", -5, "2026-11-30"], ["2024-02-28", 2, "2024-03-01"],
    ["2026-12-24", 1, "2026-12-25"], // No country-specific holiday calendar.
    ["0001-01-01", 2608614, "9999-12-31"], ["9999-12-31", -2608614, "0001-01-01"],
]) check(iso(civilDate.addWeekdays(parse(start), amount)), expected, "weekday offset " + start + " " + amount);
for (const [start, amount] of [["0001-01-01", -1], ["9999-12-31", 1],
    ["0001-01-01", 2608615], ["9999-12-31", -2608615], ["2026-12-02", 9999999]])
    check(civilDate.addWeekdays(parse(start), amount), null, "weekday offset outside supported years");
for (const value of [NaN, Infinity, 0.5, null, "1", Number.MAX_VALUE])
    check(civilDate.addWeekdays(parse("2026-12-02"), value), null, "invalid weekday offset");
check(civilDate.addWeekdays(null, 1), null, "invalid weekday offset origin");

// Independent day-by-day UTC oracles validate the full-week shortcuts around
// every weekday and leap/century/year/DST boundaries in both directions.
function isWorkingDay(serial) {
    const day = new Date(serial * 86400000).getUTCDay();
    return day !== 0 && day !== 6;
}
function countByWalking(first, last) {
    let result = 0;
    for (let day = Math.min(first, last); day <= Math.max(first, last); day++)
        if (isWorkingDay(day)) result++;
    return result === 0 ? 0 : first > last ? -result : result;
}
function moveByWalking(first, amount) {
    let day = first, left = Math.abs(amount), direction = Math.sign(amount);
    while (left) {
        day += direction;
        if (isWorkingDay(day)) left--;
    }
    return day;
}
for (const anchor of ["0099-12-28", "1900-02-25", "2000-02-25", "2024-02-25", "2026-03-05", "2026-10-29", "2026-12-28"]) {
    const base = civilDate.dayNumber(parse(anchor));
    for (let day = 0; day < 7; day++) {
        const first = base + day, start = civilDate.fromDayNumber(first);
        for (const amount of [-31, -14, -7, -5, -2, -1, 0, 1, 2, 5, 7, 14, 31]) {
            const end = civilDate.fromDayNumber(first + amount);
            check(civilDate.weekdaysBetween(start, end), countByWalking(first, first + amount), "weekday count matches day oracle");
            let inclusive = 0;
            for (let serial = Math.min(first, first + amount); serial <= Math.max(first, first + amount); serial++) inclusive++;
            check(civilDate.calendarDaysBetween(start, end), amount < 0 ? -inclusive : inclusive,
                "inclusive calendar period matches day oracle");
            check(civilDate.dayNumber(civilDate.addWeekdays(start, amount)), moveByWalking(first, amount), "weekday offset matches day oracle");
        }
    }
}
// Touch-keyboard input: year-first separators and Korean units are accepted,
// day-first or month-first text stays ambiguous and is rejected.
for (const [text, expected] of [["2026. 12. 3.", "2026-12-03"], ["2026/12/3", "2026-12-03"], ["2026-12-3", "2026-12-03"],
    ["20261203", "2026-12-03"], ["2026년 12월 3일", "2026-12-03"], ["２０２６.１２.３", "2026-12-03"], [" 2026-12-02 ", "2026-12-02"]])
    check(iso(civilDate.parseInput(text)), expected, "lenient date input " + text);
for (const text of ["12/02/2026", "02.12.2026", "2026.2.30", "2026-13-1", "2026.12", "", null, 20261203])
    check(civilDate.parseInput(text), null, "reject lenient date input " + text);
// Calendar selection readout: calendar days (including leap days and DST),
// no time-of-day or locale-dependent numeric date parsing.
for (const [from, to, expected] of [["2024-02-28","2024-03-01","2일 후"],["2024-03-01","2024-02-28","2일 전"],["2026-12-31","2027-01-01","1일 후"],["2026-03-07","2026-03-09","2일 후"],["2026-10-31","2026-11-02","2일 후"],["2024-02-29","2024-02-29","오늘"],["0001-01-01","9999-12-31","3652058일 후"],["2025-02-29","2026-01-01",""],[null,"2026-01-01",""],["2026-01-01",null,""]])
    check(civilDate.relativeDayLabel(parse(from), parse(to)), expected, "relative calendar day " + from + " -> " + to);


// ISO weeks start Monday; week 1 contains January 4. The week-year can
// differ from the calendar year, including at the December/January boundary.
for (const [date, expected] of [
    ["0001-01-01", "0001-W01"], ["0099-12-31", "0099-W53"],
    ["2015-12-31", "2015-W53"], ["2016-01-01", "2015-W53"],
    ["2016-01-04", "2016-W01"], ["2018-12-31", "2019-W01"],
    ["2021-01-03", "2020-W53"], ["2021-01-04", "2021-W01"],
    ["2024-02-29", "2024-W09"], ["2026-12-31", "2026-W53"],
    ["2027-01-03", "2026-W53"], ["2027-01-04", "2027-W01"],
    ["9999-12-31", "9999-W52"], [null, ""], ["2025-02-29", ""]
]) check(civilDate.isoWeekLabel(parse(date)), expected, "ISO week " + date);

console.log(`Civil date arithmetic: ${count} assertions passed (TZ=${process.env.TZ || "system"}).`);
