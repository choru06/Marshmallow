// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const face = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, '../companion-shell/MascotExpression.js'), 'utf8')
    .replace(/^\.pragma library\s*$/m, ''), face);

test('rest, search and read completion have separate non-celebrating moods', () => {
    for (const unread of [false,true]) {
        for (const muted of [false,true]) {
            for (const count of [0,1,20]) {
                assert.equal(face.notificationMood(true,unread,muted,count), 'curious');
                assert.equal(face.notificationMood(false,unread,muted,count),
                    unread && count > 0 ? 'relieved' : muted ? 'calm' : 'sleep');
            }
        }
    }
    for (const count of [null,undefined,NaN,-1,Infinity,'2'])
        assert.equal(face.notificationMood(false,true,false,count),'sleep');
});

test('the five moods have distinct resting expressions and a blink closes either eye', () => {
    const moods = ['calm','sleep','happy','curious','relieved'];
    const poses = moods.map(mood => face.expression(mood,false));
    assert.equal(new Set(poses.map(p => JSON.stringify(p))).size,moods.length);
    for (const mood of moods) {
        const p = face.expression(mood,true);
        assert.equal(p.leftWidth,9);
        assert.equal(p.rightWidth,9);
        assert.equal(p.leftHeight,2);
        assert.equal(p.rightHeight,2);
    }
    assert.equal(poses[2].mouthWidth,12);
    assert.ok(poses[3].leftHeight !== poses[3].rightHeight);
    assert.equal(poses[4].leftHeight,2);
    assert.ok(poses[4].mouthWidth > poses[1].mouthWidth);
    assert.equal(JSON.stringify(face.expression('unknown',false)),JSON.stringify(poses[0]));
});

test('foam silhouette conserves area during extension and yields slightly under compression', () => {
    for(let i=-150;i<=150;i++) for(let j=0;j<=10;j++)
        for(const s of [0,0.08,0.25,1,NaN]) {
            const p=face.bodyPose(i/100,j/10,s,0.08,12,true);
            assert.ok(p.x>0 && p.y>=0.7 && p.y<=1.35);
            assert.ok(p.x*p.y>=0.96-1e-12 && p.x*p.y<=1+1e-12);
            if(i>=0) assert.ok(Math.abs(p.x*p.y-1)<1e-12);
            if(i<=0) assert.equal(p.lift,0);
            assert.ok(p.lift>=0 && p.lift<=12);
        }
    assert.equal(JSON.stringify(face.bodyPose(1,1,1,1,100,false)), '{"x":1,"y":1,"lift":0}');
    assert.equal(JSON.stringify(face.bodyPose(NaN,Infinity,NaN,NaN,NaN,true)), '{"x":1,"y":1,"lift":0}');
});

test('area loss follows actual compression including a partially inhaled pose', () => {
    for(let i=-120;i<=120;i++)for(let j=0;j<=10;j++)for(const s of [0,.001,.035,.08,.25]) {
        const p=face.bodyPose(i/100,j/10,s,.08,12,true);
        const expected=1-.04*Math.max(0,1-p.y)/.3;
        assert.ok(Math.abs(p.x*p.y-expected)<1e-12);
        if(s===0)assert.ok(Math.abs(p.x*p.y-1)<1e-12);
    }
    const rest=face.bodyPose(-1,0,0,0,12,true);
    assert.equal(rest.x,1);
    assert.equal(rest.y,1);
});


test('a held touch compresses aerated foam with a bounded, recipe-scaled depth', () => {
    const regular = face.bodyPose(0,0,.035,.03,12,true,1);
    assert.ok(regular.y < .90 && regular.y >= .86);
    assert.ok(regular.x > 1.10 && regular.x < 1.18);
    for (const stretch of [0,.001,.035,.08,.16,.25,1,NaN]) {
        let previous = 1;
        for (let i=0;i<=120;i++) {
            const pose = face.bodyPose(0,0,stretch,.03,12,true,i/100);
            assert.ok(pose.y <= previous + 1e-12);
            assert.ok(pose.y >= .86-1e-12 && pose.y <= 1);
            assert.ok(pose.x*pose.y >= .96 && pose.x*pose.y <= 1+1e-12);
            assert.equal(pose.lift,0);
            previous = pose.y;
        }
    }
});

test('contact rebound is bounded and respects disabled motion, zero stretch and travel', () => {
    for (const phase of [-100,-1,-.25,-.1]) {
        const p = face.bodyPose(0,0,.035,.03,12,true,phase);
        assert.ok(p.y > 1 && p.y <= 1.035);
        assert.ok(p.x < 1 && p.lift > 0 && p.lift <= 1);
        assert.ok(Math.abs(p.x*p.y-1)<1e-12);
    }
    for (const phase of [-1,0,1,NaN,Infinity,undefined]) {
        assert.equal(JSON.stringify(face.bodyPose(0,0,0,.03,12,true,phase)), '{"x":1,"y":1,"lift":0}');
        assert.equal(JSON.stringify(face.bodyPose(1,1,.16,.08,100,false,phase)), '{"x":1,"y":1,"lift":0}');
    }
    assert.equal(face.bodyPose(0,0,.035,0,0,true,-.25).lift,0);
    assert.equal(JSON.stringify(face.bodyPose(0,0,.035,.03,12,true,NaN)), '{"x":1,"y":1,"lift":0}');
    assert.equal(JSON.stringify(face.bodyPose(.4,.5,.035,.03,12,true,0)),
        JSON.stringify(face.bodyPose(.4,.5,.035,.03,12,true)));
});

test('contact optics conserve the core shadow and diffuse with altitude', () => {
    const rest = face.contactLight(0,1,.6,.45);
    assert.equal(rest.width,68);
    assert.equal(rest.opacity,.55);
    const compressed = face.contactLight(0,1.12,.6,.45);
    const raised = face.contactLight(10,.95,.6,.45);
    assert.ok(compressed.width > rest.width && compressed.haloWidth > rest.haloWidth);
    assert.ok(compressed.crownOpacity < rest.crownOpacity);
    assert.ok(raised.width > rest.width && raised.opacity < rest.opacity);
    assert.ok(raised.haloWidth > rest.haloWidth && raised.haloHeight > rest.haloHeight);
    assert.ok(raised.haloOpacity < rest.haloOpacity);
    const plain = face.contactLight(0,1,0,0);
    assert.equal(plain.haloOpacity,0);
    assert.equal(plain.crownOpacity,0);
    for (const altitude of [-100,0,1,10,100,NaN,Infinity])
        for (const width of [-1,0,1,1.2,100,NaN])
            for (const strength of [-1,0,.5,1,100,NaN]) {
                const p = face.contactLight(altitude,width,strength,strength);
                assert.ok(Object.values(p).every(Number.isFinite));
                assert.ok(p.width>=68 && p.width<=78);
                assert.ok(p.haloOpacity>=0 && p.haloOpacity<=.28);
                assert.ok(p.crownOpacity>=0 && p.crownOpacity<=.34);
            }
});

test('landing intensity is bounded and absent when recipe bounce is zero', () => {
    assert.equal(face.landingPhase(0),0);
    assert.equal(face.landingPhase(NaN),0);
    assert.equal(face.landingPhase(-1),0);
    assert.ok(face.landingPhase(.65)<0);
    assert.equal(face.landingPhase(100),-.4);
});

test('foam density grows only from actual compression and remains monotonic', () => {
    assert.equal(face.compressionDensity(1),0);
    assert.equal(face.compressionDensity(1.35),0);
    assert.ok(face.compressionDensity(.7)>1-1e-12);
    for(const bad of [NaN,Infinity,-Infinity,undefined,null,'0.7'])
        assert.equal(face.compressionDensity(bad),0);
    let previous=0;
    for(let i=1000;i>=700;i--) {
        const d=face.compressionDensity(i/1000);
        assert.ok(d>=previous && d>=0 && d<=1);
        previous=d;
    }
    for(let i=-120;i<=120;i++)for(let j=0;j<=10;j++){
        const p=face.bodyPose(i/100,j/10,.25,.08,48,true);
        const d=face.compressionDensity(p.y);
        assert.ok(Math.abs(d-Math.max(0,(1-p.y)/.3))<1e-12);
        if(p.y>=1)assert.equal(d,0);
    }
});

test('density follows contact and landing compression while inhalation can remove it', () => {
    const held = face.bodyPose(0,0,.035,.03,12,true,1);
    assert.ok(Math.abs(face.compressionDensity(held.y) - 119/300) < 1e-12);
    const landed = face.bodyPose(face.landingPhase(.65),0,.035,.03,12,true);
    assert.equal(landed.lift,0);
    assert.ok(Math.abs(face.compressionDensity(landed.y) - .0212333333333333) < 1e-12);
    const inhaled = face.bodyPose(-1,1,.035,.08,12,true);
    const rebound = face.bodyPose(0,0,.035,.03,12,true,-.25);
    for (const pose of [inhaled,rebound]) {
        assert.ok(pose.y > 1);
        assert.equal(face.compressionDensity(pose.y),0);
    }
    const still = face.bodyPose(-1,0,.035,.03,12,false,1);
    assert.equal(face.compressionDensity(still.y),0);
});

test('foam contour retains the original rest and extension, with bounded monotone local deformation', () => {
    const neutral = face.foamContour(1);
    assert.equal(JSON.stringify(neutral), JSON.stringify({
        topRadiusFactor:.62, baseRadius:14, faceSpread:0, faceDrop:0,
        cheekSpread:0, cheekWidth:11, cheekHeight:6,
        sheenWidth:27, sheenHeight:6, sheenRotation:-13
    }));
    for (const y of [1,1.001,1.35,2,NaN,Infinity,-Infinity,undefined,null,'0.8'])
        assert.equal(JSON.stringify(face.foamContour(y)), JSON.stringify(neutral));
    let previous=neutral;
    for (let i=1000;i>=0;i--) {
        const p=face.foamContour(i/1000);
        assert.ok(Object.values(p).every(Number.isFinite));
        assert.ok(p.topRadiusFactor <= previous.topRadiusFactor && p.topRadiusFactor >= .4-1e-12);
        assert.ok(p.baseRadius <= previous.baseRadius && p.baseRadius >= 9);
        assert.ok(p.faceSpread >= previous.faceSpread && p.faceSpread <= 2);
        assert.ok(p.faceDrop >= previous.faceDrop && p.faceDrop <= 1.5);
        assert.ok(p.cheekSpread >= previous.cheekSpread && p.cheekSpread <= 2.5);
        assert.ok(p.cheekWidth >= previous.cheekWidth && p.cheekWidth <= 12.5);
        assert.ok(p.cheekHeight <= previous.cheekHeight && p.cheekHeight >= 5);
        assert.ok(p.sheenWidth >= previous.sheenWidth && p.sheenWidth <= 34);
        assert.ok(p.sheenHeight <= previous.sheenHeight && p.sheenHeight >= 4.5);
        assert.ok(p.sheenRotation >= previous.sheenRotation && p.sheenRotation <= -8);
        // Local top/bottom radii fit the 72×54 body; face stays inside its
        // center band, including the wider cheeks and tallest happy mouth.
        assert.ok(2*54*p.topRadiusFactor <= 72);
        assert.ok(54*p.topRadiusFactor+p.baseRadius <= 54);
        const leftCheek = 21-p.faceSpread-8-p.cheekSpread-2-(p.cheekWidth-11)/2;
        assert.ok(leftCheek >= 5 && leftCheek+p.cheekWidth < 38);
        assert.ok(4+54*.52+p.faceDrop+9+8 < 54);
        previous=p;
    }
});
test('contact, landing and interrupted breathing feed the same contour; motion off stays neutral', () => {
    const neutral=face.foamContour(1);
    const held=face.bodyPose(0,0,.035,.03,12,true,1);
    const landed=face.bodyPose(face.landingPhase(.65),0,.035,.03,12,true);
    const inhale=face.bodyPose(-1,1,.035,.08,12,true);
    const rebound=face.bodyPose(0,0,.035,.03,12,true,-.25);
    const off=face.bodyPose(-1,0,.25,.08,12,false,1);
    assert.ok(face.foamContour(held.y).topRadiusFactor < face.foamContour(landed.y).topRadiusFactor);
    assert.ok(face.foamContour(landed.y).faceSpread > 0);
    for (const p of [inhale,rebound,off])
        assert.equal(JSON.stringify(face.foamContour(p.y)),JSON.stringify(neutral));
    for (let i=0;i<=100;i++) {
        const p=face.bodyPose(-.3,.4,.035,.03,12,true,i/100);
        const d=face.compressionDensity(p.y);
        assert.ok(Math.abs(face.foamContour(p.y).faceSpread-2*d)<1e-12);
    }
});
