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

// Gregorian conversion adapted from date v3.0.3, year_month_day::to_days/from_days.
// https://github.com/HowardHinnant/date/blob/5bdb7e6f31fac909c090a46dbd9fea27b6e609a4/include/date/date.h
// Changes: JavaScript Math.floor and explicit supported-year bounds.
// The MIT License (MIT)
//
// Copyright (c) 2015, 2016, 2017 Howard Hinnant
// Copyright (c) 2016 Adrian Colomitchi
// Copyright (c) 2017 Florian Dang
// Copyright (c) 2017 Paul Thompson
// Copyright (c) 2018, 2019 Tomasz Kamiński
// Copyright (c) 2019 Jiangang Zhuang
//
// Permission is hereby granted, free of charge, to any person obtaining a copy
// of this software and associated documentation files (the "Software"), to deal
// in the Software without restriction, including without limitation the rights
// to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
// copies of the Software, and to permit persons to whom the Software is
// furnished to do so, subject to the following conditions:
//
// The above copyright notice and this permission notice shall be included in all
// copies or substantial portions of the Software.
//
// THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
// IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
// FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
// AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
// LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
// OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
// SOFTWARE.

function dayNumber(value) {
    if (!valid(value)) return null;
    // March-based Gregorian eras of exactly 146097 days (400 years).
    const m = value.month, y = value.year - (m <= 2 ? 1 : 0);
    const era = Math.floor(y / 400), yoe = y - era * 400;
    const doy = Math.floor((153 * (m > 2 ? m - 3 : m + 9) + 2) / 5) + value.day - 1;
    const doe = yoe * 365 + Math.floor(yoe / 4) - Math.floor(yoe / 100) + doy;
    return era * 146097 + doe - 719468;
}

function fromDayNumber(number) {
    // Public range 0001-01-01..9999-12-31; reject huge integers before
    // arithmetic so intermediate integer values are always exact doubles.
    if (!Number.isInteger(number) || number < -719162 || number > 2932896) return null;
    const z = number + 719468;
    const era = Math.floor(z / 146097), doe = z - era * 146097;
    const yoe = Math.floor((doe - Math.floor(doe / 1460) + Math.floor(doe / 36524)
        - Math.floor(doe / 146096)) / 365);
    const y = yoe + era * 400;
    const doy = doe - (365 * yoe + Math.floor(yoe / 4) - Math.floor(yoe / 100));
    const mp = Math.floor((5 * doy + 2) / 153);
    const day = doy - Math.floor((153 * mp + 2) / 5) + 1;
    const month = mp < 10 ? mp + 3 : mp - 9;
    return {year: y + (month <= 2 ? 1 : 0), month, day};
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
