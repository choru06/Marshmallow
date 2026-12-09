// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const presentation = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, '../companion-shell/NotificationPresentation.js'), 'utf8')
    .replace(/^\.pragma library\s*$/m, ''), presentation);

test('read marks belong only to observed current deliveries', () => {
    const note = {id:7};
    for (const revision of [1, 2, 42, 1000]) {
        for (const ack of [undefined, 0, revision - 1, revision, revision + 1, String(revision)]) {
            assert.equal(presentation.deliveryState(note, {7:revision}, {7:ack}, true),
                ack === revision ? 'read' : 'unread');
        }
    }
    assert.equal(presentation.deliveryState(note, {7:2}, {7:1}, true), 'unread');
    assert.equal(presentation.deliveryState(note, {7:2}, {7:2}, true), 'read');
});

test('missing state, transient and stale rows never claim a read state', () => {
    for (const revision of [undefined, null, 0, -1, NaN, Infinity, '1']) {
        assert.equal(presentation.deliveryState({id:7}, {7:revision}, {}, true), 'unknown');
    }
    for (const note of [null, undefined, {id:7, transient:true}]) {
        assert.equal(presentation.deliveryState(note, {7:1}, {7:1}, true), 'unknown');
    }
    assert.equal(presentation.deliveryState({id:7}, {7:1}, null, true), 'unknown');
    assert.equal(presentation.deliveryState({id:7}, null, {}, true), 'unknown');
    assert.equal(presentation.deliveryState({id:7}, {7:1}, {7:1}, false), 'unknown');
});

test('empty hints follow the active scope and do not interrupt IME composition', () => {
    for (const search of [false,true]) for (const composing of [false,true])
        for (const unread of [false,true]) for (const app of [false,true]) for (const muted of [false,true]) {
            const hint = presentation.emptyHint(search,composing,unread,app,muted);
            if (composing) assert.equal(hint, '');
            else if (search) assert.match(hint, /검색어/);
            else if (unread) assert.match(hint, /새 알림만/);
            else if (muted) assert.match(hint, /팝업 켜기/);
            else if (app) assert.match(hint, /전체/);
            else assert.equal(hint, '');
        }
    assert.match(presentation.emptyHint(false,false,false,true,true,true), /검색을 닫고 팝업 켜기/);
    assert.match(presentation.emptyHint(false,false,false,true,true,false), /^팝업 켜기/);
});

test('reading window priority is identical for gate and presentation', () => {
    for (const floating of [false,true])
      for (const critical of [false,true])
        for (const interval of [0,120,5000,-1,NaN,Infinity])
          for (const available of [false,true])
            for (const held of [false,true])
              for (const settling of [false,true])
                for (const dismissing of [false,true]) {
                    const expected = !floating || !available || dismissing ? 'inactive'
                        : critical || interval === 0 ? 'manual'
                        : !Number.isFinite(interval) || interval <= 0 ? 'inactive'
                        : held ? 'held' : settling ? 'settling' : 'reading';
                    const actual = presentation.readingWindow(floating,critical,interval,available,held,settling,dismissing);
                    assert.equal(actual,expected);
                    assert.equal(presentation.readingDescription(actual) !== '',actual !== 'inactive');
                }
    assert.equal(presentation.readingDescription('unknown'),'');
});

test("presentation generation is separate from delivery identity and never mutates service targets",()=>{
    const note={id:1};
    const raw={key:"1",revision:9,note};
    for(let i=0;i<1000;i++){
        const a=presentation.actionTarget(raw,i), b=presentation.actionTarget(raw,i+1);
        assert.equal(a.note,note);
        assert.equal(a.revision,9);
        assert.equal(raw.presentationGeneration,undefined);
        assert.equal(presentation.samePresentation(a,presentation.actionTarget(raw,i)),true);
        assert.equal(presentation.samePresentation(a,b),false);
        assert.equal(presentation.samePresentation(raw,a),false);
    }
    assert.equal(presentation.actionTarget(null,1),null);
    assert.equal(presentation.samePresentation(null,null),false);
});
