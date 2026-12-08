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
