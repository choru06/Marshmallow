// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');
const format = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, '../companion-shell/Format.js'), 'utf8')
    .replace(/^\.pragma library\s*/, ''), format);

// C34: one copy of the clock and seek-step helpers.
test('countdowns round up and elapsed time rounds down', () => {
    assert.equal(format.countdown(59.2), '01:00');
    assert.equal(format.countdown(0.1), '00:01', 'a running timer never shows 00:00');
    assert.equal(format.countdown(3725), '1:02:05');
    assert.equal(format.elapsed(59.9), '00:59');
    assert.equal(format.elapsed(3600), '1:00:00');
    for (const bad of [NaN, -5, undefined, Infinity, '12'])
        assert.equal(format.countdown(bad), '00:00');
});

test('media time keeps the hour field beside long tracks and marks unknown lengths', () => {
    assert.equal(format.elapsed(300, 3725), '0:05:00', 'same shape as a 1:02:05 track');
    assert.equal(format.elapsed(300, 3599), '05:00');
    assert.equal(format.elapsed(300, 0), '05:00', 'a live stream keeps the short form');
    assert.equal(format.elapsed(4000, 0), '1:06:40', 'long elapsed time on a stream still shows hours');
    assert.equal(format.elapsed(36000, 36001), '10:00:00');
    assert.equal(format.mediaLength(3725), '1:02:05');
    assert.equal(format.mediaLength(185.9), '03:05');
    for (const unknown of [0, -1, NaN, Infinity, undefined, null, '60'])
        assert.equal(format.mediaLength(unknown), '--:--', String(unknown));
});

test('media time is spoken in Korean units', () => {
    assert.equal(format.spokenElapsed(80), '1분 20초');
    assert.equal(format.spokenElapsed(185), '3분 5초');
    assert.equal(format.spokenElapsed(180), '3분');
    assert.equal(format.spokenElapsed(3725), '1시간 2분 5초');
    assert.equal(format.spokenElapsed(3600), '1시간');
    assert.equal(format.spokenElapsed(0.9), '0초');
    assert.equal(format.spokenElapsed(NaN), '0초');
    assert.equal(format.spokenPosition(80, 185), '1분 20초 / 3분 5초');
    assert.equal(format.spokenPosition(80, 0), '1분 20초 / 길이 알 수 없음');
    assert.equal(format.spokenPosition(80, Infinity), '1분 20초 / 길이 알 수 없음');
});

test('the seek step follows the setting within 5 to 60 seconds', () => {
    assert.equal(format.seekStep({mediaSeekStep: 15}), 15);
    assert.equal(format.seekStep({mediaSeekStep: 2}), 5);
    assert.equal(format.seekStep({mediaSeekStep: 600}), 60);
    assert.equal(format.seekStep({}), 10);
    assert.equal(format.seekStep(null), 10);
});


test('storage bytes that round up to 1000 move to the next unit', () => {
    assert.equal(format.storageBytes(999), '999 B');
    assert.equal(format.storageBytes(999949), '999.9 KB');
    assert.equal(format.storageBytes(999950), '1.0 MB', 'never "1000.0 KB"');
    assert.equal(format.storageBytes(999999999999), '1.0 TB', 'never "1000.0 GB"');
    assert.equal(format.storageBytes(Number.MAX_SAFE_INTEGER), '9.0 PB');
});

test('storage capacity is validated and formatted without treating zero as missing', () => {
    const valid = format.storageSpace({total: 1000000000000, available: 250000000000});
    assert.equal(valid.total, 1000000000000);
    assert.equal(valid.available, 250000000000);
    assert.equal(format.storageBytes(valid.total), '1.0 TB');
    assert.equal(format.storageBytes(valid.available), '250.0 GB');
    assert.equal(format.storageBytes(0), '0 B');
    assert.equal(format.storageBytes(100), '100 B');
    assert.equal(format.storageBytes(1000), '1.0 KB');
    assert.equal(format.storageSpace({total: 100, available: 0}).available, 0);
    for (const bad of [null, [], {total:0,available:0}, {total:10,available:11},
        {total:10,available:-1}, {total:10,available:0.5}, {total:'10',available:1},
        {total:Number.MAX_SAFE_INTEGER+1,available:1}, {total:10,available:Infinity}])
        assert.equal(format.storageSpace(bad), null);
});

test('custom timer accepts minutes and seconds without silent coercion', () => {
    for (const [minutes, seconds, expected] of [["","30",30],["0","01",1],["2","05",125],["180","0",10800],["１７","０５",1025],[" 3 ","",180],["","",null],["0","0",null],["180","1",null],["181","",null],["1","60",null],["-1","2",null],["1.5","0",null],["1e2","0",null],["1","2x",null],["1\n2","0",null],[1,"0",null],["0000","1",null]]) {
        assert.equal(format.timerDuration(minutes, seconds), expected, JSON.stringify([minutes, seconds]));
    }
});

test('timer state duration must be an integer between 1 second and 3 hours', () => {
    for (const [value, expected] of [[1,true],[10800,true],[0,false],[10801,false],[1.5,false],['30',false],[null,false],[NaN,false],[Infinity,false]])
        assert.equal(format.validTimerSeconds(value), expected, String(value));
});

test('folder storage breakdown validates bounded observations and distinct labels', () => {
    const valid={rows:[{kind:"folder",name:"Work #1",bytes:8192},{kind:"files",name:"",bytes:4096}],partial:true,scanned:42};
    assert.deepEqual(JSON.parse(JSON.stringify(format.storageBreakdown(valid))),valid);
    assert.equal(format.storageBreakdown({rows:[],partial:false,scanned:0}).rows.length,0);
    for(const bad of [null,{...valid,partial:1},{...valid,scanned:20001},{...valid,scanned:-1},
        {...valid,rows:[...valid.rows,valid.rows[0]]},{...valid,rows:valid.rows.slice().reverse()},
        {...valid,rows:[{kind:"folder",name:"../outside",bytes:1}]},
        {...valid,rows:[{kind:"folder",name:"a\u202eb",bytes:1}]},
        {...valid,rows:[{kind:"files",name:"hidden",bytes:1}]},
        {...valid,rows:[{kind:"folder",name:"x",bytes:0}]},
        {...valid,rows:[{kind:"folder",name:"x",bytes:Number.MAX_SAFE_INTEGER+1}]}])
        assert.equal(format.storageBreakdown(bad),null);
});

test('capture delay accepts exactly 0 to 60 whole seconds', () => {
    for (let n = 0; n <= 60; n++) {
        assert.equal(format.validCaptureDelay(n), true);
        assert.equal(format.captureDelay(String(n)), n);
    }
    for (const n of [-1, 61, 1.5, '3', null, undefined, NaN, Infinity, true])
        assert.equal(format.validCaptureDelay(n), false);
    for (const value of ['', ' ', '61', '-1', '1.5', '1e1', '0xA', '1 2', '001', '１２３', null, 3, '3s'])
        assert.equal(format.captureDelay(value), null);
    assert.equal(format.captureDelay('０５'), 5);
    assert.equal(format.captureDelay(' 60 '), 60);
});


test('storage overview uses available space without inventing used bytes or rounding to empty/full', () => {
    const overview = (total,available) => JSON.parse(JSON.stringify(format.storageOverview({total,available})));
    assert.deepEqual(overview(100000000000,0),{availableFraction:0,availablePercent:"0",warning:"absolute"});
    assert.deepEqual(overview(100000000000,100000000000),{availableFraction:1,availablePercent:"100",warning:""});
    assert.equal(overview(1000000000000,50000000000).warning,"relative");
    assert.equal(overview(1000000000000,51000000000).warning,"");
    assert.equal(overview(100000000000,1).availablePercent,"<0.1");
    assert.equal(overview(100000000000,99999999999).availablePercent,">99.9");
    assert.equal(format.storageOverview({total:10,available:11}),null);
});
test('storage navigation only accepts the observed row identity and rejects malformed tokens', () => {
    const row={kind:"folder",name:"작업 #1",bytes:4096,openToken:"a".repeat(64)};
    const snapshot=format.storageBreakdown({rows:[row],partial:false,scanned:1});
    assert.equal(snapshot.rows[0].openToken,row.openToken);
    assert.equal(format.storageOpenTarget(snapshot,row).name,row.name);
    for (const candidate of [{...row,name:"elsewhere"},{...row,kind:"files"},{...row,openToken:"b".repeat(64)},null])
        assert.equal(format.storageOpenTarget(snapshot,candidate),null);
    assert.equal(format.storageBreakdown({rows:[{...row,openToken:"bad"}],partial:false,scanned:1}),null);
    assert.equal(format.storageOpenTarget(null,row),null);
});

test('media remaining time rounds up and never invents a length', () => {
    assert.equal(format.mediaRemainingSeconds(80,185),105);
    assert.equal(format.mediaRemainingSeconds(184.8,185),1);
    assert.equal(format.mediaRemainingSeconds(185,185),0);
    assert.equal(format.mediaRemainingSeconds(999,185),0);
    assert.equal(format.mediaRemainingSeconds(-3,185),185);
    for(const bad of [0,-1,NaN,Infinity,undefined,null,'60'])
        assert.equal(format.mediaRemainingSeconds(10,bad),null);
    for(const bad of [NaN,Infinity,undefined,null,'10'])
        assert.equal(format.mediaRemainingSeconds(bad,185),null);
});
test('remaining media time uses the same hour field and Korean spoken units', () => {
    assert.equal(format.mediaRemaining(300,3725),'0:57:05');
    assert.equal(format.mediaRemaining(80,185),'01:45');
    assert.equal(format.mediaRemaining(184.9,185),'00:01');
    assert.equal(format.mediaRemaining(185,185),'00:00');
    assert.equal(format.mediaRemaining(90,0),'');
    assert.equal(format.spokenRemaining(300,3725),'57분 5초 남음');
    assert.equal(format.spokenRemaining(184.9,185),'1초 남음');
    assert.equal(format.spokenRemaining(185,185),'0초 남음');
    assert.equal(format.spokenRemaining(90,0),'');
});
