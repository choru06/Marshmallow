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

test("Pacific/Apia skipped 2011-12-30 stays a unique disabled civil cell", () => {
    const {execFileSync} = require("node:child_process");
    const loader = require.resolve("./qml_js_loader");
    const source = `
        const assert = require("node:assert/strict");
        const load = require(${JSON.stringify(loader)});
        const G = load("CalendarGrid.js");
        const C = load("CivilDate.js");
        const grid = G.monthGrid(2011,12,1);
        const i = G.selectionIndex(grid,{year:2011,month:12,day:30});
        assert.ok(i>=0);
        assert.equal(G.localDate(grid.cells[i]),null);
        assert.equal(C.formatIso(C.fromLocalDate(G.localDate(grid.cells[i-1]))),"2011-12-29");
        assert.equal(C.formatIso(C.fromLocalDate(G.localDate(grid.cells[i+1]))),"2011-12-31");
    `;
    execFileSync(process.execPath, ["-e", source], {env:{...process.env,TZ:"Pacific/Apia"}, stdio:"pipe"});
});

test("generated grids resolve the selected civil day without ISO formatting",()=>{
    const original=G.Civil.formatIso;
    let calls=0;
    G.Civil.formatIso=value=>{calls++;return original(value);};
    try {
        for(const [year,month] of [[1,1],[1900,2],[2000,2],[2011,12],[2026,12],[9999,12]]) {
            for(let start=0;start<7;start++) {
                const grid=G.monthGrid(year,month,start);
                for(let index=0;index<42;index++) {
                    const cell=grid.cells[index];
                    assert.equal(G.selectionIndex(grid,cell),cell?index:-1);
                }
                const first=grid.cells.find(Boolean),last=grid.cells.slice().reverse().find(Boolean);
                for(const number of [C.dayNumber(first)-1,C.dayNumber(last)+1])
                    assert.equal(G.selectionIndex(grid,C.fromDayNumber(number)),-1);
                assert.equal(G.selectionIndex(grid,{year,month,day:32}),-1);
            }
        }
        assert.equal(G.selectionIndex(G.monthGrid(2026,13,0),{year:2026,month:12,day:1}),-1);
        assert.equal(calls,0,"civil selection must not format strings");
    } finally {
        G.Civil.formatIso=original;
    }
});
test("legacy grid objects still select the first matching civil slot",()=>{
    const day={year:2026,month:12,day:1};
    assert.equal(G.selectionIndex({cells:[null,day,day]},day),1);
    assert.equal(G.selectionIndex({cells:[]},day),-1);
});
