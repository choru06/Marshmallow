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


test('Setext headings retain full UTF-16 range and mixed line endings', () => {
    const source = '😀 시작\r두 번째 줄\r\n===\n\n제목 2\n---\r# 끝';
    const result = rows(source);
    assert.deepEqual(result.items.map(x => [x.level,x.title]), [[1,'😀 시작 두 번째 줄'],[2,'제목 2'],[1,'끝']]);
    assert.deepEqual(result.items.map(x => source.slice(x.start,x.end)), ['😀 시작\r두 번째 줄\r\n===','제목 2\n---','# 끝']);
    assert.equal(result.items[0].start,0);
});
test('Setext recognizes simple top-level paragraphs, not rules or ambiguous containers', () => {
    const source = ['---','', '> quote','continued','---','', '- list','continued','===','', '    code','---','',
        '~~~','fake','===','~~~','', '***','', '<div>','text','---','</div>','', 'real','  -  ','', '# ATX'].join('\n');
    assert.deepEqual(rows(source).items.map(x => [x.level,x.title]), [[2,'real'],[1,'ATX']]);
});
test('fence terminators only accept Markdown spaces and tabs', () => {
    assert.deepEqual(rows('~~~\n~~~\u00a0\n# hidden\n~~~\t\n# visible').items.map(x => x.title), ['visible']);
});
test('ATX and Setext share the 256-heading bound', () => {
    const result = rows('# A\n\n'.repeat(255) + 'B\n===\n\nC\n---');
    assert.equal(result.limited,true);
    assert.equal(result.items.length,256);
    assert.equal(result.items[255].title,'B');
});
