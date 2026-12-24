// SPDX-License-Identifier: MIT
.pragma library

// Date and 24-hour time typed for a hand-set clock (SystemTimeCard).
// The daemon converts the wall time in the system zone and checks it again.
const firstYear = 2020;
const lastYear = 2100;

function pad(value, width) {
    return String(value).padStart(width, "0");
}
function daysInMonth(year, month) {
    const leap = (year % 4 === 0 && year % 100 !== 0) || year % 400 === 0;
    return [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1];
}
// ASCII digits only: no full-width digits, no signs.
function looseDate(text) {
    const match = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(String(text === undefined || text === null ? "" : text).trim());
    return match ? {year: Number(match[1]), month: Number(match[2]), day: Number(match[3])} : null;
}
function looseTime(text) {
    const match = /^(\d{1,2}):(\d{2})$/.exec(String(text === undefined || text === null ? "" : text).trim());
    return match ? {hour: Number(match[1]), minute: Number(match[2])} : null;
}
function realDay(date) {
    return !!date && date.month >= 1 && date.month <= 12 && date.day >= 1 && date.day <= daysInMonth(date.year, date.month);
}

// What the provider reports as the current minute, any four-digit year, so a
// clock that fell back to 1970 is still shown as it is. Null when malformed.
function parseStamp(stamp) {
    if (typeof stamp !== "string") return null;
    const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(stamp);
    if (!match) return null;
    const date = {year: Number(match[1]), month: Number(match[2]), day: Number(match[3])};
    const hour = Number(match[4]), minute = Number(match[5]);
    if (!realDay(date) || hour > 23 || minute > 59) return null;
    return {date: match[1] + "-" + match[2] + "-" + match[3], time: match[4] + ":" + match[5]};
}
function stampLabel(stamp) {
    const parsed = parseStamp(stamp);
    return parsed ? parsed.date + " " + parsed.time : "";
}

// An empty string when the field can be applied, otherwise why not.
function dateProblem(text) {
    if (String(text === undefined || text === null ? "" : text).trim() === "") return dateMessage("empty");
    const date = looseDate(text);
    if (!date) return dateMessage("shape");
    if (date.year < firstYear || date.year > lastYear) return dateMessage("range");
    if (!realDay(date)) return dateMessage("day");
    return "";
}
function timeProblem(text) {
    const time = looseTime(text);
    if (!time || time.hour > 23 || time.minute > 59) return "시각은 13:05처럼 24시간 형식(시:분)으로 입력하세요.";
    return "";
}
function dateMessage(kind) {
    return {
        empty: "날짜를 입력하세요.",
        shape: "날짜는 2026-12-24처럼 연-월-일로 입력하세요.",
        range: "연도는 " + firstYear + "년부터 " + lastYear + "년 사이로 입력하세요.",
        day: "없는 날짜입니다. 월과 일을 확인하세요."
    }[kind];
}
function problem(dateText, timeText) {
    return dateProblem(dateText) || timeProblem(timeText);
}

// The exact argument for `time-settings time …`, or "" when not applicable.
function request(dateText, timeText) {
    if (problem(dateText, timeText) !== "") return "";
    const date = looseDate(dateText), time = looseTime(timeText);
    return pad(date.year, 4) + "-" + pad(date.month, 2) + "-" + pad(date.day, 2)
        + "T" + pad(time.hour, 2) + ":" + pad(time.minute, 2);
}

// Up/Down on a field changes the part under the cursor by one. Years stay
// within the allowed range; months, days, hours and minutes wrap around.
// Returns the new text and cursor, or null when the text cannot be read.
function step(kind, text, cursor, delta) {
    const wrap = (value, low, high) => low + ((value - low + delta) % (high - low + 1) + (high - low + 1)) % (high - low + 1);
    if (kind === "date") {
        const date = looseDate(text);
        if (!date) return null;
        const at = Math.max(0, Math.min(cursor, 10));
        let year = Math.max(firstYear, Math.min(lastYear, date.year));
        let month = Math.max(1, Math.min(12, date.month));
        let day = Math.max(1, date.day);
        const part = at <= 4 ? 0 : at <= 7 ? 1 : 2;
        if (part === 0) year = date.year < firstYear || date.year > lastYear ? year : Math.max(firstYear, Math.min(lastYear, year + delta));
        else if (part === 1) month = wrap(month, 1, 12);
        day = Math.min(day, daysInMonth(year, month));
        if (part === 2) day = wrap(day, 1, daysInMonth(year, month));
        return {text: pad(year, 4) + "-" + pad(month, 2) + "-" + pad(day, 2), cursor: [4, 7, 10][part]};
    }
    if (kind === "time") {
        const time = looseTime(text);
        if (!time) return null;
        const part = Math.max(0, Math.min(cursor, 5)) <= 2 ? 0 : 1;
        const hour = part === 0 ? wrap(Math.min(time.hour, 23), 0, 23) : Math.min(time.hour, 23);
        const minute = part === 1 ? wrap(Math.min(time.minute, 59), 0, 59) : Math.min(time.minute, 59);
        return {text: pad(hour, 2) + ":" + pad(minute, 2), cursor: [2, 5][part]};
    }
    return null;
}
