// SPDX-License-Identifier: MIT
// Fields for setting the date and time by hand (SystemTimeCard). Runs the same
// ManualTime.js that production QML imports; no third-party packages.
const assert = require("node:assert/strict");
const {test} = require("node:test");
const load = require("./qml_js_loader");
const manual = load("ManualTime.js");

test("the provider's current minute prefills both fields, whatever the year", () => {
    assert.deepEqual({...manual.parseStamp("2026-12-24T09:05")}, {date: "2026-12-24", time: "09:05"});
    assert.deepEqual({...manual.parseStamp("1970-01-01T00:00")}, {date: "1970-01-01", time: "00:00"});
    assert.equal(manual.stampLabel("2026-12-24T09:05"), "2026-12-24 09:05");
    for (const bad of [null, undefined, 5, "", "2026-12-24 09:05", "2026-12-24T9:05", "2026-02-30T00:00",
                       "2026-12-24T24:00", "2026-12-24T09:05:00", "２０２６-12-24T09:05"]) {
        assert.equal(manual.parseStamp(bad), null, String(bad));
        assert.equal(manual.stampLabel(bad), "");
    }
});

test("only a real day in the allowed years and a 24-hour time build a request", () => {
    assert.equal(manual.request("2026-12-24", "09:05"), "2026-12-24T09:05");
    assert.equal(manual.request(" 2026-1-2 ", "7:30"), "2026-01-02T07:30", "short forms are normalised");
    assert.equal(manual.request("2024-02-29", "23:59"), "2024-02-29T23:59");
    assert.equal(manual.request("2020-01-01", "00:00"), "2020-01-01T00:00");
    assert.equal(manual.request("2100-12-31", "23:59"), "2100-12-31T23:59");
    for (const [date, time] of [["2019-12-31", "12:00"], ["2101-01-01", "12:00"], ["2023-02-29", "12:00"],
                                ["2026-04-31", "12:00"], ["2026-13-01", "12:00"], ["2026-12-24", "24:00"],
                                ["2026-12-24", "12:60"], ["2026-12-24", "12시 30분"], ["2026/12/24", "12:00"],
                                ["2026-12-24", "오후 1:00"], ["2026-12-24", "1:00 PM"], ["", "12:00"], ["2026-12-24", ""],
                                ["２０２６-12-24", "12:00"], ["2026-12-24", "１２:００"]]) {
        assert.equal(manual.request(date, time), "", `${date} ${time}`);
        assert.notEqual(manual.problem(date, time), "", `${date} ${time}`);
    }
});

test("each problem names what to fix in Korean", () => {
    assert.equal(manual.problem("2026-12-24", "09:05"), "");
    assert.equal(manual.dateProblem(""), "날짜를 입력하세요.");
    assert.match(manual.dateProblem("24.12.2026"), /연-월-일/);
    assert.equal(manual.dateProblem("2019-06-01"), "연도는 2020년부터 2100년 사이로 입력하세요.");
    assert.match(manual.dateProblem("2026-02-30"), /없는 날짜/);
    assert.match(manual.timeProblem("25:00"), /24시간 형식/);
    assert.equal(manual.problem("", "x"), "날짜를 입력하세요.", "the date is reported first");
});

test("arrow keys change the part under the cursor by one", () => {
    const stepped = (kind, text, cursor, delta) => ({...manual.step(kind, text, cursor, delta)});
    assert.deepEqual(stepped("date", "2026-12-24", 2, 1), {text: "2027-12-24", cursor: 4});
    assert.deepEqual(stepped("date", "2026-12-24", 6, 1), {text: "2026-01-24", cursor: 7}, "months wrap");
    assert.deepEqual(stepped("date", "2026-12-31", 9, 1), {text: "2026-12-01", cursor: 10}, "days wrap");
    assert.deepEqual(stepped("date", "2026-01-01", 10, -1), {text: "2026-01-31", cursor: 10});
    assert.deepEqual(stepped("date", "2024-01-31", 5, 1), {text: "2024-02-29", cursor: 7}, "the day fits the new month");
    assert.deepEqual(stepped("date", "2024-02-29", 0, 1), {text: "2025-02-28", cursor: 4});
    assert.deepEqual(stepped("date", "2100-06-01", 4, 1), {text: "2100-06-01", cursor: 4}, "years stop at the range");
    assert.deepEqual(stepped("date", "1970-01-01", 1, -1), {text: "2020-01-01", cursor: 4}, "a stale year comes into range");
    assert.deepEqual(stepped("time", "23:59", 1, 1), {text: "00:59", cursor: 2});
    assert.deepEqual(stepped("time", "00:00", 4, -1), {text: "00:59", cursor: 5});
    assert.deepEqual(stepped("time", "7:05", 0, 1), {text: "08:05", cursor: 2});
    for (const [kind, text] of [["date", "오늘"], ["date", ""], ["time", "noon"], ["zone", "2026-12-24"]]) {
        assert.equal(manual.step(kind, text, 0, 1), null, `${kind} ${text}`);
    }
});
