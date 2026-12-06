const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const load = require('./qml_js_loader.js');
const { characterCount, matchStarts, stepMatch, resetText, formatEdit } = load(path.join(__dirname, '../apps/native/qml/NoteEditor.js'));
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

function formatted(source, start, end, command) {
    const edit = formatEdit(source, start, end, command);
    if (!edit) return null;
    return [source.slice(0, edit.start) + edit.text + source.slice(edit.end), edit.selectionStart, edit.selectionEnd];
}

test('inline formatting preserves UTF-16 selection and surrounding whitespace', () => {
    assert.deepEqual(formatted('A 😀한글 Z', 1, 7, 'bold'), ['A **😀한글** Z', 4, 8]);
    assert.deepEqual(formatted('abc', 1, 1, 'italic'), ['a**bc', 2, 2]);
    assert.deepEqual(formatted('a`b', 0, 3, 'code'), ['``a`b``', 2, 5]);
    assert.deepEqual(formatted('`a`', 0, 3, 'code'), ['`` `a` ``', 3, 6]);
    assert.equal(formatted('a\nb', 0, 3, 'bold'), null);
    assert.equal(formatted('😀', 1, 1, 'bold'), null);
});

test('line formatting affects only selected lines and retains indentation and cursor', () => {
    assert.deepEqual(formatted('one\n  two\nthree', 7, 7, 'heading'), ['one\n  ## two\nthree', 10, 10]);
    assert.deepEqual(formatted('one\n\ntwo\nlast', 0, 9, 'bullet'), ['- one\n\n- two\nlast', 0, 12]);
    assert.deepEqual(formatted('', 0, 0, 'quote'), ['> ', 2, 2]);
    assert.equal(formatted('## title', 4, 4, 'heading'), null);
    assert.equal(formatted('- item', 3, 3, 'bullet'), null);
});

test('checklist creation preserves completed tasks and converts bullets', () => {
    const source = '- one\n  * two\n- [x] done\n\nplain';
    const result = '- [ ] one\n  * [ ] two\n- [x] done\n\n- [ ] plain';
    assert.deepEqual(formatted(source, 0, source.length, 'checklist'), [result, 0, result.length]);
    assert.deepEqual(formatted('', 0, 0, 'checklist'), ['- [ ] ', 6, 6]);
    assert.equal(formatted('- [X] done', 4, 4, 'checklist'), null);
});

test('checklist completion toggles existing tasks only, including mixed selections', () => {
    const source = '- [ ] one\nplain\n  + [X] two';
    const checked = '- [x] one\nplain\n  + [x] two';
    const unchecked = '- [ ] one\nplain\n  + [ ] two';
    assert.deepEqual(formatted(source, 0, source.length, 'toggleTask'), [checked, 0, checked.length]);
    assert.deepEqual(formatted(checked, 0, checked.length, 'toggleTask'), [unchecked, 0, unchecked.length]);
    assert.equal(formatted('plain', 0, 0, 'toggleTask'), null);
});

test('invalid ranges, commands and oversized results do not modify the body', () => {
    assert.equal(formatted('abc', -1, 0, 'bold'), null);
    assert.equal(formatted('abc', 2, 1, 'bold'), null);
    assert.equal(formatted('abc', 0, 4, 'bold'), null);
    assert.equal(formatted('abc', 0, 0, 'unknown'), null);
    assert.equal(formatted('😀'.repeat(65535), 0, 0, 'bold'), null);
});
