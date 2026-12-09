// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const source = fs.readFileSync(path.join(__dirname,"../companion-shell/CivilDate.js"),"utf8")
    .replace(/^\.pragma library\s*/m,"");
function load(DateClass = Date) {
    return new Function("Date",source+"\nreturn {dayNumber,fromDayNumber};")(DateClass);
}
test("civil conversion does not allocate Date objects", () => {
    let allocations = 0;
    function CountedDate(...args) { ++allocations; return new Date(...args); }
    const civil = load(CountedDate);
    assert.equal(civil.dayNumber({year:1,month:1,day:1}),-719162);
    assert.deepEqual(civil.fromDayNumber(0),{year:1970,month:1,day:1});
    assert.equal(allocations,0);
});
test("every supported Gregorian date matches the UTC Date oracle in both directions", () => {
    const civil = load();
    for (let n=-719162;n<=2932896;++n) {
        const d = new Date(n*86400000);
        const y=d.getUTCFullYear(), m=d.getUTCMonth()+1, day=d.getUTCDate();
        const actual = civil.fromDayNumber(n);
        if (!actual || actual.year!==y || actual.month!==m || actual.day!==day)
            assert.deepEqual(actual,{year:y,month:m,day},"serial "+n);
        assert.equal(civil.dayNumber({year:y,month:m,day}),n);
    }
    for(const n of [-719163,2932897,Number.MAX_VALUE,-Number.MAX_VALUE,0.5,NaN,Infinity,"0",null,undefined])
        assert.equal(civil.fromDayNumber(n),null);
    for(const value of [null,{}, {year:0,month:1,day:1},{year:10000,month:1,day:1},
        {year:1900,month:2,day:29},{year:2000,month:2,day:30},{year:2026,month:13,day:1},
        {year:2026,month:1,day:1.5}])
        assert.equal(civil.dayNumber(value),null);
});
