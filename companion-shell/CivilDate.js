.pragma library
// SPDX-License-Identifier: MIT
// Civil dates only. UTC is a counting scale here, not the user's time zone.
var dayMilliseconds = 86400000;
var weekdayNames = ["일요일", "월요일", "화요일", "수요일", "목요일", "금요일", "토요일"];

function daysInMonth(year, month) {
    if (!Number.isInteger(year) || year < 1 || year > 9999
            || !Number.isInteger(month) || month < 1 || month > 12) return 0;
    if (month === 2) return year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0) ? 29 : 28;
    return [4, 6, 9, 11].includes(month) ? 30 : 31;
}

function valid(value) {
    return !!value && Number.isInteger(value.day) && value.day >= 1
        && value.day <= daysInMonth(value.year, value.month);
}

function parseIso(text) {
    if (typeof text !== "string") return null;
    var match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text.trim());
    if (!match) return null;
    var value = {year: Number(match[1]), month: Number(match[2]), day: Number(match[3])};
    return valid(value) ? value : null;
}

// What people type on a touch keyboard: year first, any of - . / or 년월일,
// with or without zero padding ("2026. 12. 3.", "2026/12/3", "20261203").
// Day-first or month-first text stays rejected because it is ambiguous.
function parseInput(text) {
    if (typeof text !== "string") return null;
    var trimmed = text.normalize("NFKC").trim();
    var strict = parseIso(trimmed);
    if (strict) return strict;
    var match = /^(\d{4})\s*[-./]\s*(\d{1,2})\s*[-./]\s*(\d{1,2})\s*\.?$/.exec(trimmed)
        || /^(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일?$/.exec(trimmed)
        || /^(\d{4})(\d{2})(\d{2})$/.exec(trimmed);
    if (!match) return null;
    var value = {year: Number(match[1]), month: Number(match[2]), day: Number(match[3])};
    return valid(value) ? value : null;
}

function formatIso(value) {
    if (!valid(value)) return "";
    return String(value.year).padStart(4, "0") + "-" + String(value.month).padStart(2, "0")
        + "-" + String(value.day).padStart(2, "0");
}

function fromLocalDate(date) {
    if (!date || typeof date.getFullYear !== "function" || !Number.isFinite(date.getTime())) return null;
    var value = {year: date.getFullYear(), month: date.getMonth() + 1, day: date.getDate()};
    return valid(value) ? value : null;
}

function dayNumber(value) {
    if (!valid(value)) return null;
    // Date.UTC(year, ...) treats years 0..99 as 1900..1999. Set the full year explicitly.
    var date = new Date(0);
    date.setUTCFullYear(value.year, value.month - 1, value.day);
    date.setUTCHours(0, 0, 0, 0);
    return Math.floor(date.getTime() / dayMilliseconds);
}

function fromDayNumber(number) {
    if (!Number.isInteger(number)) return null;
    var date = new Date(number * dayMilliseconds);
    if (!Number.isFinite(date.getTime())) return null;
    var value = {year: date.getUTCFullYear(), month: date.getUTCMonth() + 1, day: date.getUTCDate()};
    return valid(value) ? value : null;
}

function weekday(value) {
    var number = dayNumber(value);
    return number === null ? -1 : weekdayNumber(number);
}

// ISO 8601 week-year is the year of the week's Thursday. Counting in
// civil UTC days avoids local DST shifts and Date's special years 0..99.
function isoWeekLabel(value) {
    const number = dayNumber(value);
    if (number === null) return "";
    const mondayOffset = (weekdayNumber(number) + 6) % 7;
    const thursday = number + 3 - mondayOffset;
    const weekYear = fromDayNumber(thursday);
    if (!weekYear) return "";
    const jan4 = dayNumber({year: weekYear.year, month: 1, day: 4});
    const firstMonday = jan4 - (weekdayNumber(jan4) + 6) % 7;
    const week = Math.floor((number - firstMonday) / 7) + 1;
    return String(weekYear.year).padStart(4, "0") + "-W" + String(week).padStart(2, "0");
}

function fullLabel(value) {
    return valid(value) ? value.year + "년 " + value.month + "월 " + value.day + "일 " + weekdayNames[weekday(value)] : "";
}

function difference(from, to) {
    var first = dayNumber(from), last = dayNumber(to);
    return first === null || last === null ? null : last - first;
}

// A period includes both endpoints, with the sign matching difference().
function calendarDaysBetween(from, to) {
    var delta = difference(from, to);
    return delta === null ? null : delta < 0 ? delta - 1 : delta + 1;
}

// Calendar distance in civil days, not elapsed hours. Midnight and DST do
// not change the number of calendar dates between the two endpoints.
function relativeDayLabel(from, to) {
    var days = difference(from, to);
    return days === null ? "" : days === 0 ? "오늘" : Math.abs(days) + (days > 0 ? "일 후" : "일 전");
}

function addDays(value, amount) {
    var number = dayNumber(value);
    return number === null || !Number.isInteger(amount) ? null : fromDayNumber(number + amount);
}

function weekdayNumber(number) {
    return ((number + 4) % 7 + 7) % 7;
}

// Inclusive calendar period, like NETWORKDAYS: both endpoints count when
// Monday–Friday. Swapping endpoints changes the sign; holidays are not known.
function weekdaysBetween(from, to) {
    var first = dayNumber(from), last = dayNumber(to);
    if (first === null || last === null) return null;
    var start = Math.min(first, last), length = Math.abs(last - first) + 1;
    var count = Math.floor(length / 7) * 5;
    for (var i = 0; i < length % 7; i++) {
        var day = weekdayNumber(start + i);
        if (day >= 1 && day <= 5) count++;
    }
    return count === 0 ? 0 : first > last ? -count : count;
}

// Move by Monday–Friday dates, excluding the starting date. Zero preserves a
// weekend date too. Skip full weeks so year-range inputs never loop by day.
function addWeekdays(value, amount) {
    var number = dayNumber(value);
    if (number === null || !Number.isInteger(amount) || Math.abs(amount) > 3652059) return null;
    if (amount === 0) return fromDayNumber(number);
    var direction = amount > 0 ? 1 : -1, remaining = Math.abs(amount);
    while (weekdayNumber(number) === 0 || weekdayNumber(number) === 6) {
        number += direction;
        if (weekdayNumber(number) >= 1 && weekdayNumber(number) <= 5) remaining--;
        if (remaining === 0) return fromDayNumber(number);
    }
    number += Math.floor(remaining / 5) * 7 * direction;
    remaining %= 5;
    while (remaining > 0) {
        number += direction;
        var day = weekdayNumber(number);
        if (day >= 1 && day <= 5) remaining--;
    }
    return fromDayNumber(number);
}

// Calendar offsets are computed from the original date in one step. A
// missing day in the destination month clamps to that month's last day.
function shiftDate(value, amount, unit) {
    if (!valid(value) || !Number.isSafeInteger(amount)) return null;
    if (unit === "day") return addDays(value, amount);
    if (unit === "weekday") return addWeekdays(value, amount);
    if (unit === "week") return Math.abs(amount) <= 521722 ? addDays(value, amount * 7) : null;
    if (unit !== "month" && unit !== "year") return null;
    if (Math.abs(amount) > (unit === "year" ? 9998 : 119987)) return null;
    var index = (value.year - 1) * 12 + value.month - 1 + amount * (unit === "year" ? 12 : 1);
    if (index < 0 || index >= 9999 * 12) return null;
    var year = Math.floor(index / 12) + 1, month = index % 12 + 1;
    return {year: year, month: month, day: Math.min(value.day, daysInMonth(year, month))};
}

function parseDays(text) {
    if (typeof text !== "string") return null;
    // Full-width digits and the minus sign (U+2212) are accepted like the date fields.
    var value = text.normalize("NFKC").trim().replace(/[\u2212\u2012\u2013]/g, "-");
    if (!/^[+-]?\d{1,7}$/.test(value)) return null;
    return Number(value);
}
