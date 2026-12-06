'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../companion-shell/weather/WeatherLogic.js'), 'utf8');
const W = vm.runInNewContext(source.replace(/^\.pragma library\s*$/m, '')
    + '\n({searchUrl, parseLocations, temperatureText, windText, amountText, conditionLabel, resolveScene})');

const wellFormed = (text) => { try { encodeURIComponent(text); return true; } catch (_) { return false; } };

test('searchUrl does not throw when the 80-unit cut lands inside an emoji', () => {
    const query = 'a'.repeat(79) + '😀';
    assert.doesNotThrow(() => W.searchUrl(query));
    const url = W.searchUrl(query);
    assert.match(url, /^https:\/\/geocoding-api\.open-meteo\.com\/v1\/search\?name=a{79}&/);
});

test('searchUrl drops lone surrogates instead of throwing URIError', () => {
    assert.doesNotThrow(() => W.searchUrl('서울\ud83d'));
    assert.equal(W.searchUrl('서울\ud83d'), W.searchUrl('서울'));
    assert.doesNotThrow(() => W.searchUrl('\ude00부산'));
    assert.equal(W.searchUrl('\ude00부산'), W.searchUrl('부산'));
});

test('searchUrl keeps whole emoji and Hangul, trims, and needs two units', () => {
    assert.equal(W.searchUrl(''), '');
    assert.equal(W.searchUrl(null), '');
    assert.equal(W.searchUrl('   서   '), '');
    assert.match(W.searchUrl('  서울\n '), /name=%EC%84%9C%EC%9A%B8&/);
    assert.match(W.searchUrl('🍡🍡'), /name=%F0%9F%8D%A1%F0%9F%8D%A1&/);
    // A cut that leaves a trailing space is trimmed again.
    assert.match(W.searchUrl('b'.repeat(79) + ' c'), new RegExp('name=b{79}&'));
});

test('parseLocations cuts long names on whole characters', () => {
    const name = '가'.repeat(79) + '🌧️';
    const list = W.parseLocations({results: [{latitude: 37.5, longitude: 127, name, country: '대한민국'}]});
    assert.equal(list.length, 1);
    assert.equal(list[0].name, '가'.repeat(79));
    assert.ok(wellFormed(list[0].label));
});

test('parseLocations rejects bad payloads and coordinates, dedupes and caps at eight', () => {
    assert.equal(W.parseLocations('{'), null);
    assert.equal(W.parseLocations({results: 'x'}), null);
    assert.deepEqual(JSON.parse(JSON.stringify(W.parseLocations({}))), []);
    const bad = [{latitude: NaN, longitude: 0, name: 'x'}, {latitude: 91, longitude: 0, name: 'x'},
        {latitude: 0, longitude: 0, name: ' \u0000 '}, null];
    assert.equal(W.parseLocations({results: bad}).length, 0);
    const same = {latitude: 1, longitude: 2, name: '서울', admin1: '서울', country: '대한민국'};
    const dup = W.parseLocations({results: [same, same]});
    assert.equal(dup.length, 1);
    assert.equal(dup[0].label, '서울 · 대한민국');
    const many = Array.from({length: 20}, (_, i) => ({latitude: i, longitude: i, name: 'n' + i}));
    assert.equal(W.parseLocations({results: many}).length, 8);
});

test('unit text handles bounds, NaN and negative values', () => {
    assert.equal(W.temperatureText(NaN, 'celsius'), '—');
    assert.equal(W.temperatureText(-0.4, 'celsius'), '0°C');
    assert.equal(W.temperatureText(0, 'fahrenheit'), '32°F');
    assert.equal(W.windText(-1, 'celsius'), '—');
    assert.equal(W.windText(16.09344, 'fahrenheit'), '10 mph');
    assert.equal(W.amountText(2.54, 'cm', 'fahrenheit'), '1.00 in');
    assert.equal(W.amountText(-0.1, 'mm', 'celsius'), '—');
    assert.equal(W.conditionLabel(4), '날씨 정보 없음');
    assert.equal(W.resolveScene('auto', {code: 95}), 'storm');
    assert.equal(W.resolveScene('auto', null), 'clear');
});
