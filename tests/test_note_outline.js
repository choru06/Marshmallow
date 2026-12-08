const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const load = require('./qml_js_loader.js');
const {headings} = load(path.join(__dirname, '../apps/native/qml/NoteOutline.js'));
const rows = text => JSON.parse(JSON.stringify(headings(text)));

test('headings keep UTF-16 ranges, Korean and CRLF', () => {
    const text = '😀\r\n# 작업\r\n  ### 상세 ###\ntext';
    const result = rows(text);
    assert.deepEqual(result.items.map(x => [x.level, x.title]), [[1, '작업'], [3, '상세']]);
    assert.deepEqual(result.items.map(x => text.slice(x.start, x.end)), ['# 작업', '  ### 상세 ###']);
    assert.equal(result.items[0].start, 4);
    assert.equal(result.limited, false);
});

test('fenced code, indentation and invalid headings are excluded', () => {
    const text = '# real\n````js\n# hidden\n```\n# still hidden\n````\n~~~\n## hidden\n~~~\n    # indent\n#not\n####### invalid\n## next';
    assert.deepEqual(rows(text).items.map(x => x.title), ['real', 'next']);
});

test('fence close requires same marker, length and whitespace only', () => {
    const text = '~~~\n```\n# hidden\n~~~ no\n# hidden too\n~~~~\n# visible\n# ###\n# C#';
    assert.deepEqual(rows(text).items.map(x => x.title), ['visible', 'C#']);
});

test('bounds work and result count', () => {
    assert.equal(rows('# A\n'.repeat(256)).limited, false);
    const result = rows('# A\n'.repeat(257));
    assert.equal(result.limited, true);
    assert.equal(result.items.length, 256);
    assert.deepEqual(rows('x'.repeat(131073)), {items: [], limited: true});
});
