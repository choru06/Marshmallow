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
