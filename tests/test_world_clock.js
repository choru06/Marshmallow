// SPDX-License-Identifier: MIT
// No third-party packages: execute the same JS imported by production QML.
// Node ships full ICU, so the hand-written offset rules are checked against
// Intl here even though the Qt JavaScript engine has no Intl at runtime.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const {test} = require("node:test");
const clock = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, "../companion-shell/WorldClock.js"), "utf8")
    .replace(/^\.pragma library\s*$/m, ""), clock);

const formatters = {};
function intlOffset(zone, utcMs) {
    const parts = {};
    formatters[zone] = formatters[zone] || new Intl.DateTimeFormat("en-US", {timeZone: zone, hourCycle: "h23",
        year: "numeric", month: "numeric", day: "numeric", hour: "numeric", minute: "numeric"});
    for (const p of formatters[zone].formatToParts(new Date(utcMs))) parts[p.type] = +p.value;
    const wall = Date.UTC(parts.year, parts.month - 1, parts.day, parts.hour, parts.minute);
    return Math.round((wall - Math.floor(utcMs / 60000) * 60000) / 60000);
}

test("every city matches the IANA zone through 2024-2030, including DST edges", () => {
    for (const c of clock.cities) {
        // Every 3 hours over seven years crosses each transition window.
        for (let t = Date.UTC(2024, 0, 1); t < Date.UTC(2031, 0, 1); t += 3 * 3600000) {
            assert.equal(clock.offsetAt(c.id, t), intlOffset(c.zone, t), c.zone + " at " + new Date(t).toISOString());
        }
    }
});

test("transition instants switch at the exact minute", () => {
    // 2026: EU 29 Mar/25 Oct 01:00 UTC, US 8 Mar/1 Nov, AU 5 Apr/4 Oct, NZ 5 Apr/27 Sep.
    const edges = [
        ["london", Date.UTC(2026, 2, 29, 1)], ["london", Date.UTC(2026, 9, 25, 1)],
        ["newyork", Date.UTC(2026, 2, 8, 7)], ["newyork", Date.UTC(2026, 10, 1, 6)],
        ["losangeles", Date.UTC(2026, 2, 8, 10)], ["losangeles", Date.UTC(2026, 10, 1, 9)],
        ["sydney", Date.UTC(2026, 3, 4, 16)], ["sydney", Date.UTC(2026, 9, 3, 16)],
        ["auckland", Date.UTC(2026, 3, 4, 14)], ["auckland", Date.UTC(2026, 8, 26, 14)]
    ];
    for (const [id, edge] of edges) {
        const zone = clock.city(id).zone;
        for (const t of [edge - 60000, edge]) assert.equal(clock.offsetAt(id, t), intlOffset(zone, t), id + " " + t);
        assert.notEqual(clock.offsetAt(id, edge - 60000), clock.offsetAt(id, edge));
    }
});

test("rows show local time, difference from Seoul and the day relation", () => {
    // 2026-12-06 09:30 in Seoul.
    const t = Date.UTC(2026, 11, 6, 0, 30);
    const rows = clock.rows(["seoul", "newyork", "newdelhi", "auckland"], "seoul", t);
    assert.deepEqual(JSON.parse(JSON.stringify(rows.map(r => [r.name, r.time, r.date, r.difference, r.day]))), [
        ["서울", "09:30", "12월 6일 (일)", "기준", "같은 날"],
        ["뉴욕", "19:30", "12월 5일 (토)", "14시간 느림", "전날"],
        ["뉴델리", "06:00", "12월 6일 (일)", "3시간 30분 느림", "같은 날"],
        ["오클랜드", "13:30", "12월 6일 (일)", "4시간 빠름", "같은 날"]
    ]);
    assert.equal(rows[3].summer, true);
    assert.equal(rows[3].offset, "UTC+13");
    assert.equal(rows[2].offset, "UTC+5:30");
    const late = clock.rows(["seoul", "auckland"], "seoul", Date.UTC(2026, 11, 6, 14));
    assert.equal(late[1].day, "다음 날");
    assert.equal(clock.summary(late), "서울 2026년 12월 6일 (일) 23:00 (기준) · UTC+9\n오클랜드 2026년 12월 7일 (월) 03:00 · 4시간 빠름 · 다음 날 · UTC+13");
});

test("difference labels", () => {
    assert.equal(clock.differenceLabel(0), "시차 없음");
    assert.equal(clock.differenceLabel(-420), "7시간 느림");
    assert.equal(clock.differenceLabel(30), "30분 빠름");
    assert.equal(clock.differenceLabel(-210), "3시간 30분 느림");
});

test("parseTime accepts common Korean and 12-hour forms and rejects others", () => {
    const cases = {"14:30": 870, "1430": 870, "9": 540, "9:5": 545, "09.05": 545, "0:00": 0, "23:59": 1439,
        "오후 2:30": 870, "오전 12:10": 10, "오후 12": 720, "pm 7": 1140, "7pm": 1140, "9시": 540, "9시 30분": 570};
    for (const [text, minutes] of Object.entries(cases)) assert.equal(clock.parseTime(text), minutes, text);
    for (const text of ["", " ", "24:00", "12:60", "오후 13:00", "abc", "1:2:3", "-1", null, undefined])
        assert.equal(clock.parseTime(text), null, String(text));
});

test("toUtc converts a city's wall clock, including skipped and repeated hours", () => {
    assert.equal(clock.toUtc("seoul", 2026, 12, 6, 9 * 60).utcMs, Date.UTC(2026, 11, 6, 0));
    assert.equal(clock.toUtc("london", 2026, 7, 1, 12 * 60).utcMs, Date.UTC(2026, 6, 1, 11));
    // 02:30 on 8 March 2026 does not exist in New York: read as 03:30 EDT.
    const skipped = clock.toUtc("newyork", 2026, 3, 8, 150);
    assert.equal(skipped.shifted, true);
    assert.equal(clock.localParts("newyork", skipped.utcMs).hour, 3);
    // 01:30 on 1 November 2026 happens twice: the first (EDT) one is used.
    const repeated = clock.toUtc("newyork", 2026, 11, 1, 90);
    assert.equal(repeated.shifted, false);
    assert.equal(repeated.utcMs, Date.UTC(2026, 10, 1, 5, 30));
    assert.equal(clock.toUtc("nowhere", 2026, 1, 1, 0), null);
});


test("both repeated wall times can be chosen without changing other conversions", () => {
    for (const [id, month, day, minutes] of [
        ["london", 10, 25, 90], ["newyork", 11, 1, 90],
        ["losangeles", 11, 1, 90], ["sydney", 4, 5, 150], ["auckland", 4, 5, 150]
    ]) {
        const earlier = clock.toUtc(id, 2026, month, day, minutes);
        const later = clock.toUtc(id, 2026, month, day, minutes, true);
        assert.equal(earlier.repeated, true, id);
        assert.equal(later.repeated, true, id);
        assert.equal(later.utcMs - earlier.utcMs, 3600000, id);
        assert.equal(earlier.earlierUtcMs, earlier.utcMs);
        assert.equal(earlier.laterUtcMs, later.utcMs);
        for (const result of [earlier, later]) {
            const local = clock.localParts(id, result.utcMs);
            assert.deepEqual([local.year, local.month, local.day, local.hour * 60 + local.minute], [2026, month, day, minutes]);
            assert.equal(local.offset, intlOffset(clock.city(id).zone, result.utcMs));
        }
    }
    for (const args of [["seoul", 2026, 11, 1, 90], ["newyork", 2026, 3, 8, 150],
                        ["newyork", 2026, 11, 1, 120]]) {
        assert.deepEqual(clock.toUtc(...args, true), clock.toUtc(...args, false));
    }
});


test("explicit dates reject rollover and unsupported year boundaries", () => {
    for (const args of [[2026,2,29,60],[2028,2,30,60],[2026,13,1,60],[2026,1,0,60],
                        [99,1,1,60],[9999,12,31,60],[2026,1,1,-1],[2026,1,1,1440],
                        [2026,1,1,0.5],[2026,1,1,"90"]])
        assert.equal(clock.toUtc("seoul", ...args),null);
    assert.equal(clock.toUtc("seoul",2028,2,29,0).utcMs,Date.UTC(2028,1,28,15));
});
test("future meeting uses the selected date rather than today's offset and includes full dates", () => {
    const summer=clock.toUtc("newyork",2027,7,1,9*60);
    const winter=clock.toUtc("newyork",2027,1,1,9*60);
    assert.equal(clock.localParts("seoul",summer.utcMs).hour,22);
    assert.equal(clock.localParts("seoul",winter.utcMs).hour,23);
    const rows=clock.rows(["seoul","newyork"],"seoul",clock.toUtc("seoul",2027,1,1,30).utcMs,true);
    assert.equal(rows[0].date,"2027년 1월 1일 (금)");
    assert.equal(rows[1].date,"2026년 12월 31일 (목)");
    assert.equal(rows[1].day,"전날");
    assert.ok(clock.summary(rows).includes("2026년 12월 31일"));
});

test("copied times carry full dates and offsets even when only the destination repeats", () => {
    const first = clock.rows(["seoul","newyork","newdelhi"], "seoul", Date.UTC(2026,10,1,5,30));
    const second = clock.rows(["seoul","newyork","newdelhi"], "seoul", Date.UTC(2026,10,1,6,30));
    assert.equal(first[1].time, second[1].time);
    assert.equal(first[1].time, "01:30");
    assert.ok(clock.summary(first).includes("뉴욕 2026년 11월 1일 (일) 01:30 · 13시간 느림 · UTC-4"));
    assert.ok(clock.summary(second).includes("뉴욕 2026년 11월 1일 (일) 01:30 · 14시간 느림 · UTC-5"));
    assert.ok(clock.summary(first).includes("UTC+5:30"));
    const year = clock.rows(["seoul","newyork"], "seoul", Date.UTC(2026,11,31,15,30));
    assert.equal(year[0].date, "1월 1일 (금)", "screen keeps compact date");
    assert.ok(clock.summary(year).includes("서울 2027년 1월 1일 (금) 00:30"));
    assert.ok(clock.summary(year).includes("뉴욕 2026년 12월 31일 (목) 10:30"));
    const explicit = clock.rows(["seoul"], "seoul", Date.UTC(2026,11,31,15,30), true);
    assert.equal(clock.summary(explicit), "서울 2027년 1월 1일 (금) 00:30 (기준) · UTC+9");
});

test("time input accepts common Korean phrases, full-width input and dotted meridiem", () => {
    for (const [text, minutes] of Object.entries({
        "오후 2시 반":870, "오전 2시반":150, "14시 반":870,
        "정오":720, "자정":0, "noon":720, " MIDNIGHT ":0,
        "１４：３０":870, "오후 ２시 반":870, "２：３０ ＰＭ":870,
        "2:30 p.m.":870, "a.m. 12:30":30, "P.M. 12":720
    })) assert.equal(clock.parseTime(text), minutes, text);
    for (const text of ["오후 13시 반","24시 반","오전 0시 반","오전 정오",
                        "정오 pm","오전 오후 2시 반","2:30 p.m. am","2반","2시 반분","14시 반 30분"])
        assert.equal(clock.parseTime(text),null,text);
    const converted = clock.toUtc("seoul",2026,12,6,clock.parseTime("오후 2시 반"));
    assert.equal(clock.localParts("newyork",converted.utcMs).hour,0);
    assert.equal(clock.localParts("newyork",converted.utcMs).minute,30);
});

test("world-clock rows reuse bounded UTC transition windows across ticks and year changes", () => {
    // A separate module instance ensures no earlier test can warm the cache.
    const fresh = vm.createContext({});
    vm.runInContext(fs.readFileSync(path.join(__dirname, "../companion-shell/WorldClock.js"), "utf8")
        .replace(/^\.pragma library\s*$/m, ""), fresh);
    const original = fresh.nthWeekday;
    let calls = 0;
    fresh.nthWeekday = (...args) => { calls++; return original(...args); };
    const ids = fresh.cities.map(c => c.id);
    for (let minute=0; minute<100; minute++) {
        const t = Date.UTC(2026, 5, 1, 0, minute);
        const rows = fresh.rows(ids, "seoul", t);
        assert.equal(rows.length, 17);
        assert.equal(rows.find(r=>r.id==="london").summer, true);
        assert.equal(rows.find(r=>r.id==="sydney").summer, false);
    }
    assert.equal(calls, 14);
    const before = calls;
    for (const year of [2027, 2028, 2026]) {
        const t = Date.UTC(year, 0, 1, 12);
        const rows = fresh.rows(ids, "seoul", t);
        assert.equal(rows.find(r=>r.id==="london").summer, false);
        assert.equal(rows.find(r=>r.id==="sydney").summer, true);
    }
    assert.equal(calls-before, 42);
    const edge = Date.UTC(2026, 2, 29, 1);
    assert.equal(fresh.offsetAt("london", edge-1), 0);
    assert.equal(fresh.offsetAt("london", edge), 60);
    assert.equal(fresh.offsetAt("london", Infinity), null);
    assert.equal(fresh.dstActive(new String("eu"), 0, Date.UTC(2026, 5, 1)), false);
    assert.equal(fresh.dstActive(Symbol("eu"), 0, Date.UTC(2026, 5, 1)), false);
    for (let base=0; base<32; base++)
        fresh.dstActive("us", base, Date.UTC(2026, 5, 1));
    assert.ok(vm.runInContext("dstTransitionCache.size", fresh) <= 16);
    assert.equal(fresh.offsetAt("london", edge-1), 0);
    assert.equal(fresh.offsetAt("london", edge), 60);
});

test("system time zone search accepts Korean and normalized English city names", () => {
    const zones=["UTC","Asia/Seoul","Asia/Tokyo","Asia/Shanghai","Europe/London","America/New_York","America/Los_Angeles","Etc/GMT+5"];
    for(const [query,expected] of [
        ["서울",["Asia/Seoul"]],["한국",["Asia/Seoul"]],["대한민국",["Asia/Seoul"]],
        [" ＳＥＯＵＬ ",["Asia/Seoul"]],["Asia 서울",["Asia/Seoul"]],
        ["뉴욕",["America/New_York"]],["new york",["America/New_York"]],
        ["new_york",["America/New_York"]],["newyork",["America/New_York"]],
        ["America/Los Angeles",["America/Los_Angeles"]],["베이징",["Asia/Shanghai"]],
        ["상하이",["Asia/Shanghai"]],["GMT+5",["Etc/GMT+5"]],["America",["America/New_York","America/Los_Angeles"]],
        ["서울 런던",[]],["없는 도시",[]],[" ",zones]
    ]) assert.deepEqual(Array.from(clock.systemZoneFilter(zones,query)),expected,query);
    assert.deepEqual(Array.from(clock.systemZoneFilter(["UTC","Asia/Tokyo"],"서울")),[]);
    assert.deepEqual(Array.from(clock.systemZoneFilter(null,"서울")),[]);
    assert.deepEqual(Array.from(clock.systemZoneFilter([null,{}, "UTC"],"")),["UTC"]);
});
test("localized time zone labels retain exact provider identifiers and no invented zones", () => {
    assert.equal(clock.systemZoneLabel("Asia/Seoul"),"서울 · Asia/Seoul");
    assert.equal(clock.systemZoneLabel("America/New_York"),"뉴욕 · America/New_York");
    assert.equal(clock.systemZoneLabel("America/Argentina/Buenos_Aires"),"America/Argentina/Buenos_Aires");
    assert.equal(clock.systemZoneLabel("UTC"),"UTC");
    assert.equal(clock.systemZoneLabel("asia/seoul"),"asia/seoul");
    assert.equal(clock.systemZoneLabel(null),"");
    const zones=["America/New_York","Asia/Seoul","America/Los_Angeles"];
    assert.deepEqual(Array.from(clock.systemZoneFilter(zones,"")),zones);
});

test("time zone index reuses exact label rows and never leaks retired snapshots", () => {
    const zones = ["Asia/Seoul", "UTC", "America/New_York", "asia/seoul", "", null, "UTC"];
    const index = clock.buildSystemZoneIndex(zones);
    const all = clock.filterSystemZoneIndex(index, "");
    assert.deepEqual(JSON.parse(JSON.stringify(all)), [
        {id:"Asia/Seoul", label:"서울 · Asia/Seoul"},
        {id:"UTC", label:"UTC"},
        {id:"America/New_York", label:"뉴욕 · America/New_York"},
        {id:"asia/seoul", label:"asia/seoul"},
        {id:"UTC", label:"UTC"}
    ]);
    assert.equal(clock.filterSystemZoneIndex(index, "한국")[0], all[0]);
    assert.equal(clock.filterSystemZoneIndex(index, "new york")[0], all[2]);
    assert.deepEqual(Array.from(clock.filterSystemZoneIndex(clock.buildSystemZoneIndex(["UTC"]), "서울")), []);
    assert.deepEqual(Array.from(clock.filterSystemZoneIndex(index, "서울 런던")), []);
    assert.deepEqual(Array.from(clock.filterSystemZoneIndex(index, "seoul"), row => row.id), ["Asia/Seoul","asia/seoul"]);
});
