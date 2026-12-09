// SPDX-License-Identifier: MIT
// Keyboard movement between pinned apps across shortcuts-widget pages.
const test = require("node:test");
const assert = require("node:assert/strict");
const load = require("./qml_js_loader.js");
const nav = load("ShortcutsNavigation.js");

// 8 pins, 5 per page (a 6-cell card minus the pager), 3 columns:
// page 0: 0 1 2 / 3 4 [pager]    page 1: 5 6 7
test("left and right step through pins and cross page edges", () => {
    assert.equal(nav.target("right", 0, 8, 5, 3), 1);
    assert.equal(nav.target("right", 4, 8, 5, 3), 5);
    assert.equal(nav.target("left", 5, 8, 5, 3), 4);
    assert.equal(nav.target("left", 0, 8, 5, 3), -1, "the first pin does not wrap");
    assert.equal(nav.target("right", 7, 8, 5, 3), -1, "the last pin does not wrap");
});

test("home and end reach the first and last pin on any page", () => {
    assert.equal(nav.target("home", 6, 8, 5, 3), 0);
    assert.equal(nav.target("end", 1, 8, 5, 3), 7);
    assert.equal(nav.target("home", 0, 8, 5, 3), -1);
    assert.equal(nav.target("end", 7, 8, 5, 3), -1);
});

test("up and down keep the column and continue on the next page", () => {
    assert.equal(nav.target("down", 1, 8, 5, 3), 4);
    assert.equal(nav.target("down", 2, 8, 5, 3), 4, "an empty cell below falls back to the last pin of the row");
    assert.equal(nav.target("down", 4, 8, 5, 3), 6, "the bottom row continues on the next page, same column");
    assert.equal(nav.target("down", 3, 8, 5, 3), 5);
    assert.equal(nav.target("up", 4, 8, 5, 3), 1);
    assert.equal(nav.target("up", 6, 8, 5, 3), 4, "the top row continues on the previous page's bottom row");
    assert.equal(nav.target("up", 7, 8, 5, 3), 4, "an empty cell above clamps within the adjacent row");
    assert.equal(nav.target("up", 0, 8, 5, 3), -1);
    assert.equal(nav.target("down", 7, 8, 5, 3), -1);
});

test("a short next page clamps the column to its last pin", () => {
    // 6 pins, 5 per page: page 1 holds only pin 5.
    assert.equal(nav.target("down", 4, 6, 5, 3), 5);
});

test("one wide row and a single page", () => {
    assert.equal(nav.target("down", 1, 3, 4, 8), -1);
    assert.equal(nav.target("right", 1, 3, 4, 8), 2);
    assert.equal(nav.target("down", 2, 7, 5, 8), 6, "wider than the page: one row per page");
    assert.equal(nav.target("up", 6, 7, 5, 8), 1);
});

test("bad input and unknown keys do not move", () => {
    assert.equal(nav.target("tab", 0, 3, 4, 2), -1);
    assert.equal(nav.target("right", -1, 3, 4, 2), -1);
    assert.equal(nav.target("right", 3, 3, 4, 2), -1);
    assert.equal(nav.target("right", 0, 0, 4, 2), -1);
    assert.equal(nav.target("right", 0, 3, 0, 2), -1);
    assert.equal(nav.target("down", 0, 3, 2, 0), 1, "zero columns behaves as one column");
});

test("RTL mirrors only physical horizontal movement, including page edges", () => {
    let checks = 0;
    for (let count = 1; count <= 48; count++)
        for (let size = 1; size <= 6; size++)
            for (let cols = 1; cols <= 9; cols++)
                for (let index = 0; index < count; index++) {
                    assert.equal(nav.target("left", index, count, size, cols, true), nav.target("right", index, count, size, cols));
                    assert.equal(nav.target("right", index, count, size, cols, true), nav.target("left", index, count, size, cols));
                    for (const key of ["up","down","home","end"]) {
                        const result = nav.target(key,index,count,size,cols,true);
                        assert.equal(result,nav.target(key,index,count,size,cols));
                        assert.ok(result === -1 || (result >= 0 && result < count && result !== index));
                    }
                    checks++;
                }
    assert.equal(checks,63504);
});
test("nonintegral and nonfinite model bounds cannot produce a focus index", () => {
    for (const n of [NaN,Infinity,-Infinity,1.5,Number.MAX_SAFE_INTEGER+1]) {
        assert.equal(nav.target("right",n,8,5,3),-1);
        assert.equal(nav.target("right",0,n,5,3),-1);
        assert.equal(nav.target("right",0,8,n,3),-1);
    }
});

test("vertical movement visits the nearest actual row across every page boundary", () => {
    // Independent oracle builds each page's visual rows, not arithmetic on
    // global indices. Empty cells (including the pager) are not app targets.
    let checks=0;
    for (let count=1;count<=48;++count)
        for(let pageSize=1;pageSize<=6;++pageSize)
            for(let columns=1;columns<=9;++columns) {
                const rows=[];
                for(let page=0;page<count;page+=pageSize)
                    for(let i=page;i<Math.min(page+pageSize,count);i+=columns)
                        rows.push(Array.from({length:Math.min(columns,page+pageSize-i,count-i)},(_,j)=>i+j));
                for(let i=0;i<rows.length;++i)
                    for(let col=0;col<rows[i].length;++col)
                        for(const [move,d] of [["up",-1],["down",1]]) {
                            const target=rows[i+d];
                            const expected=target?target[Math.min(col,target.length-1)]:-1;
                            for(const mirrored of [false,true]) {
                                assert.equal(nav.target(move,rows[i][col],count,pageSize,columns,mirrored),expected);
                                ++checks;
                            }
                        }
            }
    assert.equal(checks,254016);
});

test("adaptive pagination preserves the surviving anchor and explicit navigation does not", () => {
    for (let n=0;n<=100;n++) for (const capacity of [4,6]) {
        for(let anchor=-1;anchor<=n;anchor++) for(const requested of [-3,0,1,5,100]) {
            const p=nav.pageLayout(n,capacity,requested,anchor);
            const expectedSize=n>capacity?capacity-1:capacity;
            assert.equal(p.size,expectedSize);
            assert.equal(p.pages,Math.max(1,Math.ceil(n/expectedSize)));
            assert.ok(p.page>=0&&p.page<p.pages&&p.start<=p.end&&p.end<=n);
            if(anchor>=0&&anchor<n) assert.ok(p.start<=anchor&&anchor<p.end);
            else assert.equal(p.page,Math.max(0,Math.min(p.pages-1,requested)));
        }
    }
    assert.equal(nav.pageLayout(8,4,0,4).page,1);
    assert.equal(nav.pageLayout(8,6,1,-1).page,1);
    assert.equal(nav.pageLayout(NaN,NaN,Infinity,NaN).end,0);
});
