// SPDX-License-Identifier: MIT
// Korean search for the system time zone list (SystemTimeCard). Runs the same
// WorldClock.js that production QML imports; no third-party packages.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const {test} = require("node:test");
const clock = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, "../companion-shell/WorldClock.js"), "utf8")
    .replace(/^\.pragma library\s*$/m, ""), clock);

// A slice of what timedate1 ListTimezones returns on a typical system.
const zones = ["Africa/Cairo", "America/Chicago", "America/Los_Angeles", "America/New_York", "America/Toronto",
    "Asia/Hong_Kong", "Asia/Seoul", "Asia/Shanghai", "Asia/Taipei", "Asia/Tokyo", "Asia/Vladivostok",
    "Australia/Perth", "Australia/Sydney", "Europe/London", "Europe/Moscow", "Pacific/Honolulu", "UTC"];
const search = query => Array.from(clock.systemZoneFilter(zones, query));

test("Korean city and country names find the exact provider identifier", () => {
    for (const [query, expected] of [
        ["서울", ["Asia/Seoul"]], ["한국", ["Asia/Seoul"]], ["대한민국", ["Asia/Seoul"]], ["korea", ["Asia/Seoul"]],
        ["일본", ["Asia/Tokyo"]], ["중국", ["Asia/Shanghai"]], ["홍콩", ["Asia/Hong_Kong"]], ["대만", ["Asia/Taipei"]],
        ["영국", ["Europe/London"]], ["하와이", ["Pacific/Honolulu"]], ["이집트", ["Africa/Cairo"]],
        ["캐나다", ["America/Toronto"]], ["미국 서부", ["America/Los_Angeles"]], ["미국 동부", ["America/New_York"]],
        ["미국", ["America/Chicago", "America/Los_Angeles", "America/New_York"]],
        ["러시아", ["Asia/Vladivostok", "Europe/Moscow"]], ["호주", ["Australia/Perth", "Australia/Sydney"]],
        ["세계 표준시", ["UTC"]], ["협정 세계시", ["UTC"]], ["utc", ["UTC"]],
    ]) assert.deepEqual(search(query), expected, query);
});

test("search is normalized and conjunctive and never invents a zone", () => {
    // Decomposed Hangul (NFD) and full-width Latin are normalized first.
    assert.deepEqual(search("서울".normalize("NFD")), ["Asia/Seoul"]);
    assert.deepEqual(search(" ＫＯＲＥＡ "), ["Asia/Seoul"]);
    assert.deepEqual(search("Asia 서울"), ["Asia/Seoul"]);
    assert.deepEqual(search("서울 도쿄"), []);
    assert.deepEqual(search("평양"), [], "an alias for a zone the provider did not list finds nothing");
    assert.deepEqual(search(""), zones);
    for (const id of search("미국")) assert.ok(zones.includes(id), id);
});

test("aliases change search only, never the label or the identifier", () => {
    assert.equal(clock.systemZoneLabel("Asia/Hong_Kong"), "Asia/Hong_Kong");
    assert.equal(clock.systemZoneLabel("Asia/Seoul"), "서울 · Asia/Seoul");
    const rows = Array.from(clock.filterSystemZoneIndex(clock.buildSystemZoneIndex(zones), "홍콩"));
    assert.deepEqual(JSON.parse(JSON.stringify(rows)), [{id: "Asia/Hong_Kong", label: "Asia/Hong_Kong"}]);
    const aliases = vm.runInContext("systemZoneAliases", clock);
    for (const [zone, words] of Object.entries(aliases)) {
        assert.match(zone, /^[A-Za-z_]+(\/[A-Za-z_]+)*$/, zone);
        assert.equal(words, words.normalize("NFC"), zone);
        assert.equal(words, words.toLowerCase(), "aliases are compared in lower case: " + zone);
    }
    // A prototype key is never treated as an alias table entry.
    assert.deepEqual(Array.from(clock.systemZoneFilter(["constructor", "toString"], "function")), []);
});
