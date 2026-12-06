// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');
const dday = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, '../companion-shell/DdayText.js'), 'utf8')
    .replace(/^\.pragma library\s*/m, ''), dday);

test('full Korean date names the weekday across year end and leap days', () => {
    assert.equal(dday.fullDate({year: 2027, month: 1, day: 1}), '2027년 1월 1일 금요일');
    assert.equal(dday.fullDate({year: 2026, month: 12, day: 31}), '2026년 12월 31일 목요일');
    assert.equal(dday.fullDate({year: 2028, month: 2, day: 29}), '2028년 2월 29일 화요일');
    assert.equal(dday.fullDate(null), '');
});

test('week hint appears from one week and rounds both directions', () => {
    assert.equal(dday.weekHint(0), '');
    assert.equal(dday.weekHint(6), '');
    assert.equal(dday.weekHint(7), '약 1주 남음');
    assert.equal(dday.weekHint(20), '약 3주 남음');
    assert.equal(dday.weekHint(-15), '약 2주 지남');
    assert.equal(dday.weekHint(null), '');
});

test('accessible sentence covers today, future and past', () => {
    assert.equal(dday.sentence('수능', 12), '수능까지 12일 남았습니다');
    assert.equal(dday.sentence('수능', 0), '수능 당일입니다');
    assert.equal(dday.sentence('수능', -1), '수능부터 1일 지났습니다');
    assert.equal(dday.sentence('수능', null), '');
});
