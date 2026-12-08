// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const { test } = require('node:test');
const dday = require('./qml_js_loader.js')('DdayText.js');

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

test('Gregorian weekday is correct across the full supported year range', () => {
    const names = ['일요일','월요일','화요일','수요일','목요일','금요일','토요일'];
    const offsets = [0,3,2,5,0,3,5,1,4,6,2,4];
    function independentWeekday(year, month, day) {
        const y = month < 3 ? year - 1 : year;
        return (y + Math.floor(y/4) - Math.floor(y/100) + Math.floor(y/400) + offsets[month-1] + day) % 7;
    }
    for (let year = 1; year <= 9999; year++) for (let month = 1; month <= 12; month++) {
        for (const day of [1,28]) {
            const expected = year + '년 ' + month + '월 ' + day + '일 ' + names[independentWeekday(year,month,day)];
            assert.equal(dday.fullDate({year,month,day}),expected);
        }
    }
    for (const date of [{year:0,month:1,day:1},{year:10000,month:1,day:1},{year:1900,month:2,day:29},{year:2026,month:4,day:31}])
        assert.equal(dday.fullDate(date),'');
    assert.equal(dday.fullDate({year:4,month:2,day:29}),'4년 2월 29일 일요일');
});
