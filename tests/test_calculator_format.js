const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const load = require('./qml_js_loader.js');
const { displayAnswer } = load(path.join(__dirname, '../apps/native/qml/CalculatorFormat.js'));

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
