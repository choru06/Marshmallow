// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const test = require('node:test');
const shelf = require("./qml_js_loader")("LauncherShelf.js");

test('shelf and icon fit the content area without entering the menu hit target', () => {
    for (let width = 0; width <= 480; width++) {
        const p = shelf.geometry(width);
        assert.ok(p.iconSize >= 0 && p.iconSize <= 56);
        assert.ok(p.iconX >= 0 && p.iconX + p.iconSize <= width);
        assert.ok(p.shelfX >= 0 && p.shelfX + p.shelfWidth <= width);
        if (p.iconSize > 0) assert.ok(p.iconX + p.iconSize <= width - 44);
        if (p.showShelf) {
            assert.ok(p.shelfWidth >= p.iconSize);
            assert.ok(p.shelfX <= p.iconX);
            assert.ok(p.shelfX + p.shelfWidth >= p.iconX + p.iconSize);
        }
    }
    assert.equal(shelf.geometry(124).iconSize, 56);
    assert.equal(shelf.geometry(124).showShelf, true);
    assert.equal(shelf.geometry(NaN).iconSize, 0);
});

test('indexed running identity preserves first direct or alias match', () => {
    const a = {id:'A'}, b = {id:'B'}, clone = {id:'A'};
    const known = Object.assign(Object.create(null), {a, b, alias:a, aliasb:b, constructor:b});
    const exact = {A:a,B:b};
    const original = (entry, ids) => {
        if (!entry) return "";
        return ids.find(id=>{
            const live=Object.prototype.hasOwnProperty.call(exact,id) ? exact[id] : known[id.toLowerCase()];
            return live && live.id===entry.id;
        }) || "";
    };
    let seed = 42;
    const random = n => ((seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0) % n);
    const pool = ['a','A','b','B','alias','ALIAS','aliasb','constructor','__proto__','unknown',''];
    for (let i = 0; i < 500; i++) {
        const ids = Array.from({length:random(20)}, () => pool[random(pool.length)]);
        const indexed = shelf.runningIndex(ids, known, exact);
        for (const entry of [a, b, clone, {id:'unknown'}, {id:'constructor'}, null])
            assert.equal(shelf.runningId(entry, known, indexed), original(entry, ids));
    }
});

test("launcher never activates the other case-distinct app or an ambiguous alias", () => {
    const a={id:"Editor"}, b={id:"editor"}, c={id:"Krita"};
    const known=Object.assign(Object.create(null),{editor:null,upper:a,lower:b,krita:c});
    const exact={Editor:a,editor:b,Krita:c};
    for (const [ids,expected] of [
        [["editor"],["","editor",""]],
        [["Editor"],["Editor","",""]],
        [["EDITOR"],["","",""]],
        [["LOWER","Editor","KRITA"],["Editor","LOWER","KRITA"]],
        [["UPPER","Editor","editor"],["UPPER","editor",""]]
    ]) {
        const index=shelf.runningIndex(ids,known,exact);
        assert.deepEqual([a,b,c].map(entry=>shelf.runningId(entry,known,index)),expected);
    }
});
