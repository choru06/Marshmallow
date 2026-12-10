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

test('ATX titles preserve the original closing-hash and Unicode whitespace semantics', () => {
    const alphabet = ['a', '#', ' ', '\t', '\u00a0', '\u2028', '\u2029', '😀'];
    function check(suffix, depth) {
        const line = '  ## ' + suffix;
        // The former grammar is safe as an oracle on these short strings.
        const match = /^ {0,3}(#{1,6})(?:[ \t]+(.*)|$)$/.exec(line);
        const title = match ? (match[2] || '').replace(/(?:^|[ \t]+)#+[ \t]*$/, '').trim() : '';
        assert.deepEqual(rows(line), {items:title ? [{level:2,title,start:0,end:line.length}] : [],limited:false});
        if (depth) for (const ch of alphabet) check(suffix + ch, depth - 1);
    }
    check('', 5);
});

test('Unicode line separators do not open or close Markdown fences', () => {
    for (const separator of ['\u2028','\u2029']) {
        for (const marker of ['```','~~~']) {
            assert.deepEqual(rows(marker+separator+'x\n# visible').items.map(x=>x.title), ['visible']);
            assert.deepEqual(rows(marker+'\n'+marker+separator+'\n# hidden\n'+marker+'\n# visible').items.map(x=>x.title), ['visible']);
            assert.deepEqual(rows('# bad'+separator+'x\n# good').items.map(x=>x.title), ['good']);
        }
    }
});

test('long valid notes and malformed heading prefixes cannot stall the UI thread', () => {
    const {spawnSync} = require('node:child_process');
    const loader = path.join(__dirname, 'qml_js_loader.js');
    const modulePath = path.join(__dirname, '../apps/native/qml/NoteOutline.js');
    // A separate process bounds even a synchronous, non-yielding regression.
    // Each fixture fits the storage limit. Use a very generous wall budget
    // rather than asserting a machine-dependent millisecond target.
    const result = spawnSync(process.execPath, ['-e', `
        const assert = require('node:assert/strict');
        const {headings} = require(process.argv[1])(process.argv[2]);
        const spaces = ' '.repeat(60000);
        for (let i = 0; i < 3; i++) {
            const title = 'A' + spaces + 'B';
            const valid = headings('# ' + title);
            assert.equal(valid.items.length, 1);
            assert.equal(valid.items[0].title, title);
            assert.equal(valid.items[0].end, title.length + 2);
            const fence = headings('~'.repeat(60000)+'\\u2028x\\n# next');
            assert.equal(fence.items.length, 1);
            assert.equal(fence.items[0].title, 'next');
            const atx = headings('#'+spaces+'\\u2029x\\n# next');
            assert.equal(atx.items.length, 1);
            assert.equal(atx.items[0].title, 'next');
        }
    `, loader, modulePath], {encoding:'utf8',timeout:5000});
    assert.equal(result.error, undefined, String(result.error));
    assert.equal(result.status, 0, result.stderr);
});
