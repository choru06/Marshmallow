// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const G = require("./qml_js_loader")("CalendarGrid.js");
const C = require("./qml_js_loader")("CivilDate.js");
test("42 distinct civil slots, exact selection and year bounds", () => {
    for (const year of [1,4,99,100,400,1900,2000,2011,2024,9999]) {
        for(let month=1;month<=12;month++) for(let start=0;start<7;start++) {
            const g=G.monthGrid(year,month,start);
            assert.equal(g.cells.length,42);
            assert.equal(g.leading,(C.weekday({year,month,day:1})-start+7)%7);
            const seen=new Set();
            for(let i=0;i<42;i++) {
                const cell=g.cells[i];
                if(!cell) continue;
                const iso=C.formatIso(cell);
                assert.ok(!seen.has(iso)); seen.add(iso);
                assert.equal(G.selectionIndex(g,cell),i);
                if(i>0&&g.cells[i-1]) assert.equal(C.difference(g.cells[i-1],cell),1);
            }
            for(let day=1;day<=C.daysInMonth(year,month);day++)
                assert.equal(G.selectionIndex(g,{year,month,day}),g.leading+day-1);
        }
    }
});
test("local date conversion never silently returns a different civil day",()=>{
    for(const year of [1,99,1900,2000,2011,2024,9999]) for(let month=1;month<=12;month++) {
        for(let day=1;day<=C.daysInMonth(year,month);day++) {
            const c={year,month,day}; const d=G.localDate(c);
            if(d) assert.equal(C.formatIso(C.fromLocalDate(d)),C.formatIso(c));
        }
    }
    assert.equal(G.localDate({year:2023,month:2,day:29}),null);
});
