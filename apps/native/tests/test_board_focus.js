'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../qml/ReferenceBoard.qml'), 'utf8');

function functionSource(name) {
    const match = source.match(new RegExp('^    function ' + name + '\\([^\\n]*\\) \\{[\\s\\S]*?^    \\}', 'm'));
    assert.ok(match, 'missing function ' + name);
    return match[0];
}

function fixture(rows, width = 320, height = 240) {
    const viewport = {width, height, contentX: 0, contentY: 0, cancelled: 0,
        cancelFlick() { this.cancelled++; }};
    const state = {visibleCards: rows, viewport, selectedId: '', dragging: false, editable: true,
        zoom: 0.75, select(id) { this.selectedId = id; },
        get selectedIndex() { return this.visibleCards.findIndex(c => c.id === this.selectedId); }};
    const names = ['fitGeometry', 'fitRows', 'fit', 'fitSelected', 'adjacentCard', 'focusCard'];
    for (const name of names) {
        state[name] = Function('state', 'with(state) { return (' + functionSource(name) + ').apply(state, Array.prototype.slice.call(arguments,1)); }').bind(null,state);
    }
    return state;
}

const a = {id:'a', x:0, y:0, size:120};
const b = {id:'b', x:3376, y:3376, size:720};
const c = {id:'c', x:1000, y:2000, size:240};
function assertVisible(state, card) {
    const v = state.viewport;
    assert.ok(card.x*state.zoom-v.contentX >= -1e-7);
    assert.ok(card.y*state.zoom-v.contentY >= -1e-7);
    assert.ok((card.x+card.size)*state.zoom-v.contentX <= v.width+1e-7);
    assert.ok((card.y+card.size)*state.zoom-v.contentY <= v.height+1e-7);
    assert.ok(v.contentX >= 0 && v.contentX <= Math.max(0,4096*state.zoom-v.width)+1e-7);
    assert.ok(v.contentY >= 0 && v.contentY <= Math.max(0,4096*state.zoom-v.height)+1e-7);
}

test('fit selected isolates the chosen card; fit all still includes distant cards', () => {
    const state = fixture([a,b,c]);
    assert.equal(state.fit(),true);
    for (const card of state.visibleCards) assertVisible(state,card);
    const allZoom = state.zoom;
    state.select('b');
    assert.equal(state.fitSelected(),true);
    assertVisible(state,b);
    assert.ok(state.zoom > allZoom);
    assert.equal(state.selectedId,'b');
    assert.equal(state.viewport.cancelled,2);
});

test('traversal respects current filtered order without wrapping or moving cards', () => {
    const state = fixture([c,a,b]);
    const snapshot = JSON.stringify(state.visibleCards);
    assert.equal(state.focusCard(1),true);
    assert.equal(state.selectedId,'c');
    assert.equal(state.focusCard(-1),false);
    for (const card of [a,b]) {
        assert.equal(state.focusCard(1),true);
        assert.equal(state.selectedId,card.id);
        assertVisible(state,card);
    }
    assert.equal(state.focusCard(1),false);
    assert.equal(state.focusCard(-1),true);
    assert.equal(state.selectedId,'a');
    state.visibleCards = [c,b];
    assert.equal(state.fitSelected(),false);
    assert.equal(state.focusCard(-1),true);
    assert.equal(state.selectedId,'b');
    assert.equal(JSON.stringify([c,a,b]),snapshot);
});

test('empty, dragging, busy and zero-size view do not change selection or view', () => {
    const state = fixture([]);
    assert.equal(state.fitSelected(),false);
    assert.equal(state.focusCard(1),false);
    state.visibleCards = [a,b];
    state.select('a');
    state.dragging = true;
    state.editable = false;
    assert.equal(state.fit(),false);
    assert.equal(state.fitSelected(),false);
    assert.equal(state.focusCard(1),false);
    state.dragging = false;
    assert.equal(state.focusCard(1),false);
    state.editable = true;
    state.viewport.width = 0;
    assert.equal(state.focusCard(1),false);
    assert.equal(state.focusCard(0),false);
    assert.equal(state.selectedId,'a');
    assert.equal(state.zoom,0.75);
    assert.equal(state.viewport.cancelled,0);
});

test('card fit clamps at all canvas edges over realistic viewport sizes', () => {
    for (const width of [120,320,780,2000]) for (const height of [120,240,760,2000])
        for (const size of [120,280,720]) for (const x of [0,4096-size]) for (const y of [0,4096-size]) {
            const row = {id:'edge',x,y,size};
            const state = fixture([row],width,height);
            assert.equal(state.focusCard(1),true);
            assertVisible(state,row);
            assert.ok(state.zoom>=0.01 && state.zoom<=2);
        }
});
