// SPDX-License-Identifier: MIT
// Runs the same dependency-free helpers that Qt imports, without a desktop session.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');
const code = fs.readFileSync(path.join(__dirname, '../companion-shell/LauncherLogic.js'), 'utf8');
const logic = vm.createContext({});
vm.runInContext(code.replace(/^\.pragma library\s*/, ''), logic);

test('calculator respects arithmetic precedence, right-associative powers and unary signs', () => {
    const cases = {
        '12*(3+4.5)': '90', '2+3*4': '14', '(2+3)*4': '20',
        '2^3^2': '512', '2**3**2': '512', '-2^2': '-4', '(-2)^2': '4',
        '2^-3': '0.125', '5%-3': '2', '−6÷2': '-3', '2×(3+4)': '14',
        '0.1+0.2': '0.3', '.5+.25': '0.75', '1,234.5+5.5': '1240',
        '10^100': '1e+100', '0/2': '0', '1234567890123+0': '1234567890123',
        '9007199254740991+0': '9007199254740991', '1234567890123.5+0': '1234567890123.5',
        '1.234567890123456+0': '1.234567890123456'
    };
    for (const [expression, expected] of Object.entries(cases))
        assert.equal(logic.calculate(expression), expected, expression);
});

test('calculator rejects executable syntax, malformed expressions and non-finite results', () => {
    const invalid = [
        'Math.random()', 'globalThis.process.exit()', '(()=>1)()', '1;2', '1/*2*/+3',
        '2[0]+1', '1/0', '0/0', '10^1000', '(-2)^.5', '1,2+3', '(2+3', '2+3)',
        '2 3+4', '2(3+4)', '1..2+3', '2e3+1', '**2', '2+', '1'.repeat(61) + '+2'
    ];
    for (const expression of invalid) assert.equal(logic.calculate(expression), '', expression);
});

test('dates and phone numbers are not arithmetic (P23)', () => {
    for (const text of ['2026-12-03', '2026.12.03', '12/03/2026', '2026-1-5', '010-1234-5678', '02-123-4567', '+82-10-1234-5678'])
        assert.equal(logic.calculate(text), '', text);
    assert.equal(logic.calculate('10-3'), '7');
    assert.equal(logic.calculate('100-20-5'), '75');
    assert.equal(logic.calculate('12/3'), '4');
    assert.equal(logic.calculate('12/3/2'), '2');
});

const applications = [
    {id: 'browser', name: 'Firefox', genericName: '웹 브라우저', keywords: ['인터넷', 'web'], categories: ['Network']},
    {id: 'editor', name: 'Kate', genericName: '텍스트 편집기', keywords: ['editor', 'firefox'], categories: ['Utility']},
    {id: 'files', name: '파일', keywords: ['문서', 'folder'], categories: ['Utility']},
    {id: 'hidden', name: '숨김', noDisplay: true},
    {id: 'browser', name: 'duplicate'}, null,
    {id: 'minimal', name: 'Minimal'}
];
const ids = values => Array.from(values, entry => entry.id);

test('index hides excluded entries, deduplicates IDs, and accepts missing optional metadata', () => {
    const index = logic.buildIndex(applications);
    assert.equal(index.length, 4);
    assert.deepEqual(ids(logic.matches(index, '', 'Network')), ['browser']);
    assert.deepEqual(ids(logic.matches(index, '숨김', '')), []);
    assert.deepEqual(ids(logic.matches(index, 'minimal', '')), ['minimal']);
});

test('search matches Korean, normalized Unicode, mixed case and out-of-order keywords', () => {
    const index = logic.buildIndex(applications);
    assert.deepEqual(ids(logic.matches(index, 'ＦＩＲＥＦＯＸ', '')), ['browser', 'editor']);
    assert.deepEqual(ids(logic.matches(index, '브라우저 웹', '')), ['browser']);
    assert.deepEqual(ids(logic.matches(index, '  FOLDER 문서 ', 'Utility')), ['files']);
    assert.deepEqual(ids(logic.matches(index, '파일'.normalize('NFD'), '')), ['files']);
    assert.deepEqual(ids(logic.matches(index, 'firefox', 'Utility')), ['editor']);
    assert.deepEqual(ids(logic.matches(index, 'firefox', 'Graphics')), []);
});

test('typing reuses an immutable index without rereading application metadata', () => {
    let reads = 0;
    const entry = {id: 'app', keywords: [], categories: [], get name() { reads++; return 'Application'; }};
    const index = logic.buildIndex([entry]);
    const indexedReads = reads;
    for (const query of ['a', 'ap', 'app', 'appl', '', 'missing']) logic.matches(index, query, '');
    assert.equal(reads, indexedReads, 'app names are normalized only when indexing');
    assert.equal(index.length, 1);
    assert.equal(index[0].entry, entry);
});
