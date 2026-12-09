const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const {test} = require('node:test');
const context = vm.createContext({});
const file = process.argv[2] || path.join(__dirname, '../qml/VideoReview.js');
vm.runInContext(fs.readFileSync(file, 'utf8').replace(/^\.pragma library\s*/, ''), context);

test('valid loop endpoints and minimum interval', () => {
    assert.equal(context.validLoop(0, 500, 1000), true);
    assert.equal(context.validLoop(500, 1000, 1000), true);
    for (const [a, b, d] of [[0,499,1000],[500,0,1000],[-1,500,1000],[0,1001,1000],[0,500,0],[0,NaN,1000],[0,500.5,1000]])
        assert.equal(context.validLoop(a,b,d), false);
});
test('loop boundary is half-open and invalid position is ignored', () => {
    assert.equal(context.outside(499,500,1000,2000), true);
    assert.equal(context.outside(500,500,1000,2000), false);
    assert.equal(context.outside(999,500,1000,2000), false);
    assert.equal(context.outside(1000,500,1000,2000), true);
    assert.equal(context.outside(2000,500,1000,2000), true);
    assert.equal(context.outside(NaN,500,1000,2000), false);
    assert.equal(context.outside(1000,-1,1000,2000), false);
});
test('subtitle sync is signed and clamps to ten seconds', () => {
    assert.equal(context.changeDelay(9750,500),10000);
    assert.equal(context.changeDelay(-9750,-500),-10000);
    assert.equal(context.changeDelay(0,-500),-500);
    assert.equal(context.changeDelay(NaN,500),0);
    assert.equal(context.subtitlePosition(1200,500),700);
    assert.equal(context.subtitlePosition(1200,-500),1700);
    assert.equal(context.subtitlePosition(100,500),-400);
    assert.equal(context.subtitlePosition(100,10001),-1);
});


test('timecode and session markers are bounded and sorted', () => {
    assert.equal(context.parseTimecode('00:01:02.345', 100000), 62345);
    assert.equal(context.parseTimecode('01:02.3', 100000), 62300);
    assert.equal(context.parseTimecode('00:61:00', 10000000), -1);
    assert.equal(context.parseTimecode('00:01:02.345', 1000), -1);
    const first = context.insertMarker([], 500, 1000, 'B');
    const second = context.insertMarker(first, 100, 1000, 'A');
    assert.equal(second[0].label, 'A');
    assert.equal(first.length, 1);
    assert.equal(context.insertMarker(second, 100, 1000, 'dup'), null);
});

test('end of media retains review clip and prioritizes explicit loop', () => {
    for (const loop of [false,true]) for (const auto of [false,true])
        for (const next of [false,true]) for (const review of [false,true]) {
            const expected = loop ? 'loop' : !auto || !next ? 'finished' : review ? 'hold' : 'next';
            assert.equal(context.endAction(loop,auto,next,review),expected);
        }
});

test('elapsed minutes support long clips without relaxing clock fields', () => {
    for (const [input, expected] of [['60:00',3600000],['125:03.25',7503250],['2:05:03.250',7503250],['00060:00',3600000],['0:60:00',-1],['1:005:00',-1],['60:60',-1],['100000:00',-1],['-60:00',-1]]) {
        assert.equal(context.parseTimecode(input, 10000000),expected,input);
    }
    assert.equal(context.parseTimecode('60:00',3599999),-1);
    assert.equal(context.parseTimecode('60:00',3600000),3600000);
});


test('marker report preserves exact milliseconds and sorted review labels without a path',()=>{
    const markers=[{position:0,label:'시작'},{position:62345,label:'렌더 수정'},{position:4500001,label:'끝'}];
    const source=JSON.stringify(markers);
    assert.equal(context.markerReport('clip.avi',markers),'영상: clip.avi\n검토 마커 3개\n00:00:00.000\t시작\n00:01:02.345\t렌더 수정\n01:15:00.001\t끝');
    assert.equal(JSON.stringify(markers),source);
});
test('marker report escapes control and bidi delimiters and rejects malformed state',()=>{
    const marker={position:50,label:'a\nb\tc\\d\u202e'};
    assert.equal(context.markerReport('a\nb.avi',[marker]),
        '영상: a\\u000ab.avi\n검토 마커 1개\n00:00:00.050\ta\\u000ab\\u0009c\\\\d\\u202e');
    for(const name of ['',null,'/tmp/clip.avi','x'.repeat(256)])
        assert.equal(context.markerReport(name,[marker]),'');
    for(const markers of [[],null,[{position:-1,label:'a'}],[{position:NaN,label:'a'}],
        [{position:1,label:''}],[{position:1,label:'x'.repeat(81)}],
        [{position:2,label:'x'},{position:1,label:'y'}],
        [{position:1,label:'x'},{position:1,label:'y'}],Array.from({length:129},(_,i)=>({position:i,label:'x'}))])
        assert.equal(context.markerReport('clip.avi',markers),'');
    const bounded=Array.from({length:128},(_,i)=>({position:i,label:'\u202e'.repeat(80)}));
    const report=context.markerReport('\u202e'.repeat(255),bounded);
    assert.ok(report.length>60000 && report.length<=65536);
    assert.equal(report.split('\n').length,130);
});
test('copy intent rejects changed clip, generation, report or unavailable report',()=>{
    const expected={generation:5,index:0,text:'report'};
    assert.equal(context.sameMarkerReport(expected,{...expected}),true);
    for(const current of [null,{...expected,generation:6},{...expected,index:1},{...expected,text:'changed'},{...expected,text:''}])
        assert.equal(context.sameMarkerReport(expected,current),false);
    assert.equal(context.sameMarkerReport(null,expected),false);
});


test('marker intent belongs to exact clip, revision, marker and action',()=>{
    const rows=[{position:100,label:'A'},{position:300,label:'B'}];
    const pressed=context.markerIntent(rows,{...rows[0]},7,4,'remove');
    assert.deepEqual({...pressed},{generation:7,revision:4,position:100,label:'A',action:'remove'});
    assert.equal(context.sameMarkerIntent(pressed,context.markerIntent(rows,rows[0],7,4,'remove')),true);
    for(const current of [context.markerIntent(rows,rows[0],8,4,'remove'),
        context.markerIntent(rows,rows[0],7,5,'remove'),context.markerIntent(rows,rows[1],7,4,'remove'),
        context.markerIntent(rows,rows[0],7,4,'seek'),context.markerIntent(rows,{position:100,label:'changed'},7,4,'remove'),
        context.markerIntent([rows[0],rows[0]],rows[0],7,4,'remove'),null])
        assert.equal(context.sameMarkerIntent(pressed,current),false);
    assert.equal(context.markerIntent(rows,rows[0],7,4,'unknown'),null);
    assert.equal(context.markerIntent(rows,rows[0],NaN,4,'seek'),null);
});
test('marker navigation agrees with independent strict-neighbour reference',()=>{
    const rows=[100,0,50,75,200,1000].map(position=>({position,label:String(position)}));
    for(let duration=1;duration<=210;duration++)
        for(let position=0;position<=duration;position++)
            for(const direction of [-1,1]){
                const expected=rows.filter(m=>m.position<=duration&&(m.position-position)*direction>0)
                    .sort((a,b)=>direction*(a.position-b.position))[0]||null;
                assert.equal(context.adjacentMarker(rows,position,duration,direction),expected);
            }
    for(const position of [-1,NaN,Infinity,101]) assert.equal(context.adjacentMarker(rows,position,100,1),null);
    assert.equal(context.adjacentMarker(rows,50,100,0),null);
});
