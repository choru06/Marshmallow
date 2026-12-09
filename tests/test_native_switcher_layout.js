// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');
const logic = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, '../companion-shell/standalone/SwitcherLayout.js'), 'utf8')
    .replace(/^\.pragma library\s*/m, ''), logic);

function check(width, height, body, control, count) {
    const m = logic.metrics(width, height, body, control, count);
    assert.ok(m.panelWidth <= width && m.panelHeight <= height, 'panel fits output');
    assert.ok(m.panelWidth > 0 && m.panelHeight > 0);
    if (count) {
        assert.ok(m.cardWidth >= 48 && m.cardHeight >= 48, 'touch target');
        assert.ok(m.cardWidth + 2 * m.pad <= m.panelWidth, 'one full card fits');
        assert.ok(m.headerHeight + m.headerGap + m.cardHeight + 2 * m.pad <= m.panelHeight);
        assert.ok(m.iconSize + m.iconGap + m.titleHeight + 2 * m.cardInset <= m.cardHeight);
        assert.ok(m.titleHeight > 0 && m.titleLines >= 1 && m.titleLines <= 2);
        assert.ok(m.iconSize <= m.cardWidth - 2 * m.cardInset);
    }
    return m;
}

test('standard landscape preserves the existing card and icon dimensions', () => {
    const m = check(1024, 720, 16, 16, 5);
    assert.equal(m.cardWidth, 168);
    assert.equal(m.cardHeight, 184);
    assert.equal(m.iconSize, 72);
    assert.equal(m.showBadge, true);
});

test('short landscape, portrait and enlarged text never push cards outside the panel', () => {
    for (const [w, h] of [[640, 240], [320, 240], [240, 320], [180, 120], [96, 96]]) {
        for (const scale of [1, 1.3, 2]) {
            const m = check(w, h, 16 * scale, 16 * scale, 20);
            assert.ok(m.panelWidth <= w && m.panelHeight <= h);
        }
    }
});

test('compact cards drop decoration before sacrificing the title and hit target', () => {
    const m = check(240, 120, 24, 28, 3);
    assert.equal(m.iconSize, 0);
    assert.equal(m.iconGap, 0);
    assert.equal(m.showBadge, false);
});

test('empty state stays inside narrow outputs and single window does not fill the screen', () => {
    check(180, 120, 24, 28, 0);
    const m = check(1024, 720, 16, 16, 1);
    assert.equal(m.panelWidth, m.cardWidth + 2 * m.pad);
});

test('margins yield before the 48px hit target whenever the output can fit it', () => {
    for (const [w, h] of [[48, 48], [50, 240], [240, 50], [53, 53], [60, 64]]) {
        check(w, h, 16, 16, 3);
    }
});

test('a temporarily unavailable output never produces negative dimensions', () => {
    for (const [w, h] of [[0, 0], [320, 0], [0, 240]]) {
        for (const count of [0, 5]) {
            const m = logic.metrics(w, h, 16, 16, count);
            assert.ok(m.panelWidth >= 0 && m.panelWidth <= w);
            assert.ok(m.panelHeight >= 0 && m.panelHeight <= h);
            assert.ok(m.cardWidth >= 0 && m.cardHeight >= 0 && m.titleHeight >= 0);
        }
    }
});

test('active badge reserves a separate band without shrinking the standard icon', () => {
    const m = logic.metrics(1024, 720, 16, 16, 5, 13);
    assert.equal(m.showBadge, true);
    assert.equal(m.iconSize, 72);
    assert.ok(m.badgeHeight >= 22 && m.badgeBand >= m.badgeHeight + 4);
    assert.ok(m.badgeBand + m.iconSize + m.iconGap + m.titleHeight + 2 * m.cardInset <= m.cardHeight);
});

test('compact and enlarged text cards preserve the current-window label inline', () => {
    for (const m of [logic.metrics(320, 240, 16, 16, 5, 13), logic.metrics(1024, 720, 21, 20, 5, 17)]) {
        assert.equal(m.showBadge, false);
        assert.equal(m.badgeBand, 0);
        assert.equal(logic.cardTitle('작업 문서', true, m.showBadge), '지금 · 작업 문서');
        assert.equal(logic.cardTitle('작업 문서', false, m.showBadge), '작업 문서');
    }
    assert.equal(logic.cardTitle('작업 문서', true, true), '작업 문서');
});


test('window context describes only reported workspace, output and minimized state', () => {
    assert.equal(logic.windowContext({output:'DP-1',minimized:true},'2'),'최소화 · 작업 공간 2 · DP-1');
    assert.equal(logic.windowContext({output:'HDMI-A-1'},'작업'),'작업 공간 작업 · HDMI-A-1');
    assert.equal(logic.windowContext({workspace:3,output:'DP-1'},''),'작업 공간 3 · DP-1');
    assert.equal(logic.windowContext({output:null,minimized:false},''),'');
    assert.equal(logic.windowContext({workspace:0,output:'',minimized:'true'},''),'');
    assert.equal(logic.windowContext({workspace:10000},''),'');
});

test('context band fits with title, icon and active badge, yielding on compact outputs', () => {
    const normal = logic.metrics(1024,720,16,16,4,13,true);
    assert.ok(normal.contextHeight > 0);
    assert.equal(normal.showBadge,true);
    for (const [w,h] of [[1024,720],[320,240],[240,320],[180,120],[96,96],[48,48],[0,0]]) {
        for (const scale of [1,1.3,2]) {
            const m = logic.metrics(w,h,16*scale,16*scale,4,13*scale,true);
            assert.ok(m.contextHeight >= 0 && m.contextGap >= 0);
            assert.ok(m.iconSize+m.iconGap+m.titleHeight+m.contextHeight+m.contextGap+m.badgeBand
                <= Math.max(0,m.cardHeight-2*m.cardInset));
            if (w >= 48 && h >= 48) assert.ok(m.cardWidth >= 48 && m.cardHeight >= 48);
        }
    }
    const tiny = logic.metrics(96,96,16,16,4,13,true);
    assert.equal(tiny.contextHeight,0);
    assert.equal(tiny.contextGap,0);
    assert.equal(logic.metrics(1024,720,16,16,4).contextHeight,0);
});

test('selection marker is bounded, mirrors and follows exact frozen list index', () => {
    for (const width of [0, 1, 4, 48, 240, 800, 1920]) {
        for (const count of [0, 1, 2, 5, 10, 100, 1000]) {
            for (let index = -1; index <= count; ++index) {
                const left = logic.selectionMarker(width, count, index, false);
                const right = logic.selectionMarker(width, count, index, true);
                assert.ok(left.x >= 0 && left.width >= 0 && left.x + left.width <= width + 1e-9);
                assert.equal(left.width, right.width);
                if (width === 0 || count < 2 || index < 0 || index >= count) {
                    assert.equal(left.width, 0);
                } else {
                    assert.ok(left.width > 0);
                    assert.ok(Math.abs(left.x + right.x + left.width - width) < 1e-9);
                    if (index === 0) assert.equal(left.x, 0);
                    if (index === count - 1) assert.ok(Math.abs(left.x + left.width - width) < 1e-9);
                }
            }
        }
    }
});

test('linear switcher order preserves MRU and source order, quarantining ambiguous IDs', () => {
    const a = {id:"a", appId:"editor"}, b = {id:"b", appId:"browser"}, c = {id:"c", appId:"editor"};
    const d = {id:"d", appId:"viewer"}, duplicate = {id:"d", appId:"other"};
    const rows = [a, d, b, c, duplicate, null, {id:""}];
    assert.deepEqual(Array.from(logic.orderedWindows(rows, ["c","missing","c"])), [c,a,b]);
    assert.deepEqual(Array.from(logic.orderedWindows(rows, [])), [a,b,c]);
    assert.equal(logic.liveWindow(rows, d), null);
    assert.equal(logic.liveWindow(rows, c), c);
    assert.equal(logic.liveWindow(rows, {id:"c",appId:"other"}), null);
    assert.deepEqual(Array.from(logic.pruneWindows([c,d,a], rows)), [c,a]);
});

test('workspace lookup preserves labels, numeric fallback and missing references', () => {
    const workspaces = [{id:"niri:1", name:"모델링", index:1}, {id:"niri:2", name:"", index:2}];
    const labels = logic.workspaceLabels(workspaces);
    assert.equal(labels.get("niri:1"), "모델링");
    assert.equal(labels.get("niri:2"), "2");
    assert.equal(labels.get("niri:3"), undefined);
    assert.equal(logic.windowContext({workspace:3}, labels.get("niri:3")), "작업 공간 3");
});

test('recent identities do not survive observed ID reuse, and focus stays first', () => {
    const a = {id:"a",appId:"editor",active:true}, b = {id:"b",appId:"browser"};
    const first = logic.updateRecent([], [a,b]);
    assert.deepEqual(Array.from(first, row => row.id), ["a"]);
    const second = logic.updateRecent(first, [{...a,active:false},{...b,active:true}]);
    assert.deepEqual(Array.from(second, row => row.id), ["b","a"]);
    const replaced = logic.updateRecent(second, [{id:"a",appId:"different"},b]);
    assert.deepEqual(Array.from(replaced, row => row.id), ["b"]);
    assert.equal(logic.updateRecent(replaced,[b]), replaced);
});

test('held switcher tap owns its original membership, delegate and presentation', () => {
    const a={id:"a",appId:"editor",revision:1}, b={id:"b",appId:"browser",revision:1};
    const rows=[a,b], intent=logic.cardPressIntent(a,rows,1);
    assert.ok(intent);
    assert.equal(logic.cardPressMatches(intent,a,rows,1),true);
    assert.equal(logic.cardPressMatches(intent,b,rows,1),false);
    assert.equal(logic.cardPressMatches(intent,a,[a],1),false);
    assert.equal(logic.cardPressMatches(intent,a,[a,b],1),false);
    // QML may expose modelData through a value wrapper, not the same JS object.
    assert.equal(logic.cardPressMatches(intent,{...a},rows,1),true);
    assert.equal(logic.cardPressMatches(intent,{...a,appId:"replacement"},rows,1),false);
    assert.equal(logic.cardPressMatches(intent,a,rows,2),false);
    assert.equal(logic.cardPressMatches(null,a,rows,1),false);
    assert.equal(logic.cardPressIntent(a,[b],1),null);
    assert.equal(logic.cardPressIntent(a,rows,2),null);
});
test('compact title precedes optional workspace context before elision', () => {
    assert.equal(logic.cardTitle('Blender',false,false,'작업 공간 렌더링 · HDMI-A-1'),
        'Blender · 작업 공간 렌더링 · HDMI-A-1');
    assert.equal(logic.cardTitle('Blender',true,false,'DP-1'),'지금 · Blender · DP-1');
});

test('switcher identity index reads each ID once and never re-admits repeated IDs', () => {
    let reads = 0;
    const rows = Array.from({length: 4096}, (_, i) => ({
        get id() { reads++; return String(i); }, appId: "editor"
    }));
    const index = logic.windowIndex(rows);
    assert.equal(index.size, rows.length);
    assert.equal(reads, rows.length);
    const a = {id:"a", appId:"editor"}, b = {id:"b", appId:"browser"},
        c = {id:"c", appId:"editor"}, d = {id:"d", appId:"viewer"};
    const repeated = [a,b,c,a,d,{...a},c,c,null,{id:""}];
    assert.deepEqual(Array.from(logic.windowIndex(repeated).values()), [b,d]);
    assert.deepEqual(Array.from(logic.orderedWindows(repeated, ["c","d","a"])), [d,b]);
    assert.deepEqual(Array.from(logic.pruneWindows([a,b,c,d], repeated)), [b,d]);
});

test('switcher index preserves reference behavior over repeated and invalid IDs', () => {
    function reference(rows) {
        const index = new Map();
        for (const row of rows) {
            if (!row || typeof row.id !== "string" || !row.id) continue;
            index.set(row.id, index.has(row.id) ? null : row);
        }
        for (const [id, row] of index)
            if (!row) index.delete(id);
        return index;
    }
    let seed = 129;
    const random = n => ((seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0) % n);
    for (let i = 0; i < 3000; i++) {
        const rows = Array.from({length: random(100)}, () => random(11) === 0 ? null
            : {id: random(9) === 0 ? "" : String(random(65)), appId: String(random(5))});
        const expected = Array.from(reference(rows).entries());
        const actual = Array.from(logic.windowIndex(rows).entries(), ([id,row]) => [id,row]);
        assert.deepEqual(actual, expected);
    }
});
