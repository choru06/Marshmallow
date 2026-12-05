const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const load = require('./qml_js_loader.js');
const { characterCount, matchStarts, stepMatch, resetText } = load(path.join(__dirname, '../apps/native/qml/NoteEditor.js'));
const starts = (text, query) => Array.from(matchStarts(text, query));

test('counts Unicode code points like Python rather than UTF-16 units', () => {
    for (const [text, count] of [['', 0], ['한글\n😀', 4], ['e\u0301', 2], ['👩‍💻', 3], ['😀'.repeat(65536), 65536]]) {
        assert.equal(characterCount(text), count);
    }
});

test('matches literal text at UTF-16 positions, with no case folding or overlapping matches', () => {
    assert.deepEqual(starts('😀한글\n😀한글', '한글'), [2, 7]);
    assert.deepEqual(starts('aAaA', 'A'), [1, 3]);
    assert.deepEqual(starts('aaaa', 'aa'), [0, 2]);
    assert.deepEqual(starts('a.b aXb a.b', 'a.b'), [0, 8]);
    assert.deepEqual(starts('a\nb', '\n'), [1]);
    assert.deepEqual(starts('a b', ' '), [1]);
    assert.deepEqual(starts('café', 'cafe\u0301'), []);
    assert.deepEqual(starts('abc', ''), []);
    assert.deepEqual(starts('abc', 'd'), []);
});

test('navigation wraps both ways and handles absent or stale selections', () => {
    assert.equal(stepMatch(0, -1, 1), -1);
    assert.equal(stepMatch(3, -1, 1), 0);
    assert.equal(stepMatch(3, -1, -1), 2);
    assert.equal(stepMatch(3, 2, 1), 0);
    assert.equal(stepMatch(3, 0, -1), 2);
    assert.equal(stepMatch(3, 1, 1), 2);
    assert.equal(stepMatch(3, 1, -1), 0);
    assert.equal(stepMatch(3, 7, 1), 0);
});

test('reset forces a replacement when native undo history exists for identical text', () => {
    for (const value of ['', 'same']) {
        let text = value;
        const writes = [];
        const control = {
            canUndo: false, canRedo: true,
            get text() { return text; },
            set text(next) {
                writes.push(next);
                if (text !== next) this.canUndo = this.canRedo = false;
                text = next;
            }
        };
        resetText(control, value);
        assert.equal(control.text, value);
        assert.equal(control.canRedo, false);
        assert.equal(writes.length, 2);
        assert.notEqual(writes[0], value);
    }
});
