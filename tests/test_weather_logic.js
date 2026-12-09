'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../companion-shell/weather/WeatherLogic.js'), 'utf8');
const W = vm.runInNewContext(source.replace(/^\.pragma library\s*$/m, '')
    + '\n({searchUrl, parseLocations, temperatureText, windText, amountText, conditionLabel, resolveScene, daylightForMinute})');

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

// Display helpers for the widget; loaded separately so the list above stays as is.
const D = vm.runInNewContext(source.replace(/^\.pragma library\s*$/m, '')
    + '\n({widgetState, updatedAgoText, spokenTemperature, spokenSummary, detailLine})');

test('widgetState separates no location, weather off, loading, offline and ready', () => {
    assert.equal(D.widgetState(true, false, false, false, ''), 'unset');
    assert.equal(D.widgetState(false, false, false, false, ''), 'unset');
    assert.equal(D.widgetState(false, true, false, false, ''), 'off');
    assert.equal(D.widgetState(true, true, false, true, ''), 'loading');
    assert.equal(D.widgetState(true, true, false, false, '날씨를 가져오지 못했습니다.'), 'offline');
    assert.equal(D.widgetState(true, true, false, false, ''), 'waiting');
    // An old reading stays on screen while refreshing or after a failure.
    assert.equal(D.widgetState(true, true, true, true, ''), 'ready');
    assert.equal(D.widgetState(true, true, true, false, '실패'), 'ready');
});

test('updatedAgoText counts whole minutes, hours and days', () => {
    const now = Date.UTC(2026, 11, 6, 12, 0, 0);
    assert.equal(D.updatedAgoText(now, now), '방금 갱신');
    assert.equal(D.updatedAgoText(now - 59 * 1000, now), '방금 갱신');
    assert.equal(D.updatedAgoText(now - 60 * 1000, now), '1분 전 갱신');
    assert.equal(D.updatedAgoText(now - 10 * 60 * 1000 - 30 * 1000, now), '10분 전 갱신');
    assert.equal(D.updatedAgoText(now - 59 * 60 * 1000, now), '59분 전 갱신');
    assert.equal(D.updatedAgoText(now - 60 * 60 * 1000, now), '1시간 전 갱신');
    assert.equal(D.updatedAgoText(now - 25 * 60 * 60 * 1000, now), '1일 전 갱신');
    // Slight clock skew reads as now; a clock that moved back says nothing.
    assert.equal(D.updatedAgoText(now + 30 * 1000, now), '방금 갱신');
    assert.equal(D.updatedAgoText(now + 2 * 60 * 60 * 1000, now), '');
    for (const bad of [null, undefined, NaN, '1', -1, Infinity])
        assert.equal(D.updatedAgoText(bad, now), '');
    assert.equal(D.updatedAgoText(now, NaN), '');
    assert.equal(D.updatedAgoText(now, undefined), '');
});

test('spokenTemperature reads below zero as 영하 and names Fahrenheit', () => {
    assert.equal(D.spokenTemperature(3.2, 'celsius'), '3도');
    assert.equal(D.spokenTemperature(-1, 'celsius'), '영하 1도');
    assert.equal(D.spokenTemperature(-0.4, 'celsius'), '0도');
    assert.equal(D.spokenTemperature(0, 'fahrenheit'), '화씨 32도');
    assert.equal(D.spokenTemperature(-30, 'fahrenheit'), '화씨 영하 22도');
    assert.equal(D.spokenTemperature(null, 'celsius'), '');
});

test('spokenSummary is one sentence with place, condition, temperature and feels-like', () => {
    const reading = {code: 0, temperature: 3, apparent: -1, wind: 12, precipitation: 0, snowfall: 0};
    assert.equal(D.spokenSummary('서울', reading, 'celsius'), '서울, 맑음, 3도, 체감 영하 1도');
    assert.equal(D.spokenSummary('서울 · 서울특별시 · 대한민국', reading, 'celsius'),
        '서울, 서울특별시, 대한민국, 맑음, 3도, 체감 영하 1도');
    assert.equal(D.spokenSummary('', Object.assign({}, reading, {apparent: null}), 'celsius'), '맑음, 3도');
    assert.equal(D.spokenSummary('서울', null, 'celsius'), '');
});

test('detailLine shows feels-like and wind, and rain or snow only when falling', () => {
    const dry = {code: 0, temperature: 3, apparent: -1, wind: 12, precipitation: 0, snowfall: 0};
    assert.equal(D.detailLine(dry, 'celsius'), '체감 -1°C · 바람 12 km/h');
    assert.equal(D.detailLine(Object.assign({}, dry, {precipitation: 0.3, snowfall: 1.2}), 'celsius'),
        '체감 -1°C · 바람 12 km/h · 강수 0.3 mm · 눈 1.2 cm');
    assert.equal(D.detailLine(Object.assign({}, dry, {wind: 16.09344}), 'fahrenheit'), '체감 30°F · 바람 10 mph');
    assert.equal(D.detailLine({code: 0, temperature: 3, apparent: null, wind: null, precipitation: null, snowfall: null}, 'celsius'), '');
    assert.equal(D.detailLine(null, 'celsius'), '');
});

test('local illustrative twilight is continuous and yields to observed daylight', () => {
    for (let minute = 0; minute < 1440; minute++) {
        const light = W.daylightForMinute(minute);
        assert.ok(light >= 0 && light <= 1);
        assert.equal(W.daylightForMinute(minute, true), 1);
        assert.equal(W.daylightForMinute(minute, false), 0);
        if (minute > 0) assert.ok(Math.abs(light - W.daylightForMinute(minute - 1)) <= 0.013);
        if (minute < 300 || minute >= 1200) assert.equal(light, 0);
        if (minute >= 420 && minute <= 1080) assert.equal(light, 1);
    }
    assert.equal(W.daylightForMinute(360), 0.5);
    assert.equal(W.daylightForMinute(1140), 0.5);
    for (const value of [NaN, Infinity, -1, 1440, undefined, "360"]) assert.equal(W.daylightForMinute(value), 0);
});

const O = vm.runInNewContext(source.replace(/^\.pragma library\s*$/m, '') + '\n({observationGlyph, observationSummary, observationArt})');
test("condition glyph uses only a real observation", () => {
    for(const r of [null,undefined,{}, {code:-1}, {code:"0"}, {code:0}])
        assert.equal(O.observationGlyph(r), "");
    for(const [code,isDay,glyph] of [[0,true,"☀"],[0,false,"☾"],[3,false,"☁"],[61,true,"☂"],[73,true,"❄"],[95,true,"ϟ"],[45,true,"≋"]])
        assert.equal(O.observationGlyph({code,isDay}),glyph);
    const reading={code:0,temperature:3,apparent:1};
    assert.equal(O.observationSummary("서울",reading,"celsius",true),"이전 날씨, 서울, 맑음, 3도, 체감 1도");
    assert.equal(O.observationSummary("서울",reading,"celsius",false),"서울, 맑음, 3도, 체감 1도");
    assert.equal(O.observationSummary("서울",null,"celsius",true),"날씨 정보 없음");
});

test("weather sugar artwork distinguishes observations and never invents a sky", () => {
    for (const r of [null, undefined, {}, {code: -1}, {code: "0"}, {code: 0}, {code: 999}])
        assert.equal(O.observationArt(r), null);
    const cases = [[0,true,"sun"], [0,false,"moon"], [3,false,"cloud"],
        [61,true,"rain"], [73,true,"snow"], [95,true,"storm"], [45,true,"fog"]];
    const drawings = new Set();
    for (const [code, isDay, kind] of cases) {
        const p = O.observationArt({code,isDay});
        assert.equal(p.kind, kind);
        assert.ok(p.body || p.marks);
        for (const path of [p.body,p.marks,p.highlight]) {
            assert.equal(typeof path, "string");
            assert.ok(path === "" || /^M [0-9]/.test(path));
            assert.ok((path.match(/\d+(?:\.\d+)?/g) || []).every(n => Number(n) <= 48));
        }
        drawings.add(p.body + "|" + p.marks);
    }
    assert.equal(drawings.size, cases.length);
    assert.equal(O.observationArt({code:61,isDay:false}).kind, "rain");
});

const F = vm.runInNewContext(source.replace(/^\.pragma library\s*$/m, '')+'\n({requestFresh})');
test("request leases expire by wall time including suspend and backward clock",()=>{
    const start=Date.UTC(2026,11,9);
    for (let delta=-20000;delta<=30000;delta++)
        assert.equal(F.requestFresh(start,start+delta,15000),delta>=0&&delta<15000);
    for (const invalid of [NaN,Infinity,undefined,null,"100",0,-1]) {
        assert.equal(F.requestFresh(invalid,start,15000),false);
        assert.equal(F.requestFresh(start,start,invalid),false);
    }
});
