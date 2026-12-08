const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const load = require('./qml_js_loader.js');
const { displayAnswer, filterHistory } = load(path.join(__dirname, '../apps/native/qml/CalculatorFormat.js'));

test('groups only the integer part of exact decimal results', () => {
    for (const [raw, expected] of [
        ['0', '0'], ['999', '999'], ['1000', '1,000'],
        ['-1000.012345', '-1,000.012345'], ['0.123456789', '0.123456789'],
        ['123456789012345678901.1234567890123', '123,456,789,012,345,678,901.1234567890123'],
        ['999999999999999999999', '999,999,999,999,999,999,999']
    ]) assert.equal(displayAnswer(raw), expected);
});

test('preserves scientific notation and empty or unrecognized values', () => {
    for (const raw of ['', '1E+21', '-1.23456789E-7', '1,000', '—']) {
        assert.equal(displayAnswer(raw), raw);
    }
});

const entries = [
    {id: 9, expression: '1,920 × 1,080', answer: '2073600'},
    {id: 3, expression: '7*6', answer: '42'},
    {id: 2, expression: '4.2e+10', answer: '4.2E+10'},
    {id: 1, expression: '0-1234.5', answer: '-1234.5'},
];
const ids = query => Array.from(filterHistory(entries, query), row => row.id);

test('blank queries preserve the original snapshot without rebuilding rows', () => {
    assert.equal(filterHistory(entries, '  '), entries);
    assert.equal(filterHistory(entries, ''), entries);
});
test('matches expression, raw and grouped results without converting numbers', () => {
    assert.deepEqual(ids('1,920'), [9]);
    assert.deepEqual(ids('2073600'), [9]);
    assert.deepEqual(ids('2,073,600'), [9]);
    assert.deepEqual(ids('-1,234.5'), [1]);
    assert.deepEqual(ids('4.2e+10'), [2]);
    assert.deepEqual(ids('  7*6  '), [3]);
});
test('preserves order, identity and exact precision; missing queries return no rows', () => {
    assert.deepEqual(ids('4'), [3, 2, 1]);
    assert.deepEqual(ids('missing'), []);
    assert.equal(filterHistory(entries, '42')[0], entries[1]);
    const precise = {id: 99, expression: '9007199254740993', answer: '9007199254740993'};
    assert.equal(filterHistory([precise], '9,007,199,254,740,993')[0], precise);
});
