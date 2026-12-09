// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const test = require('node:test');
const load = require('./qml_js_loader');

function reference(api, notes, searchOpen) {
    const byKey = Object.create(null), apps = Object.create(null), entries = [];
    for (const note of notes) {
        const key = api.noteKey(note);
        if (!key || byKey[key]) continue;
        const app = (note.appName || '').replace(/\s+/g, ' ').trim()
            || api.cleanText(note.summary).replace(/\s+/g, ' ').trim() || '이름 없는 앱';
        byKey[key] = note;
        apps[app] = (apps[app] || 0) + 1;
        entries.push({key, app, note, searchText: searchOpen ? api.searchIndex(app, note) : ''});
    }
    return {byKey, apps, entries};
}

function check(actual, expected) {
    assert.equal(JSON.stringify(actual), JSON.stringify(expected));
    for (let i=0; i<expected.entries.length; i++)
        assert.equal(actual.entries[i].note, expected.entries[i].note);
}

function counter(api) {
    const original = api.cleanText;
    let count = 0;
    api.cleanText = function(text) { count++; return original(text); };
    return {reset: () => { count = 0; }, count: () => count};
}

function note(id, body='회의 <b>ＡＢＣ</b> &amp; 한글') {
    return {id, appName:' Mail  ', summary:'<b>안내</b>', body};
}

test('only changed or new notification text is parsed on history rebuild', () => {
    const api = load('NotificationPolicy.js');
    const count = counter(api);
    const build = api.createHistoryBuilder();
    const owner = {};
    const notes = Array.from({length:100},(_,i)=>note(i));
    const first = build(notes,true,owner,true);
    assert.equal(first.entries.length,100);
    assert.equal(count.count(),200);
    count.reset();
    notes[20].body = '교체된 본문 &lt;3';
    const newNotes = [note(100),...notes.slice(0,99)];
    const changed = build(newNotes,true,owner,true);
    assert.equal(count.count(),4);
    check(changed,reference(api,newNotes,true));
    assert.ok(changed.entries[21].searchText.includes('교체된 본문 <3'));
    assert.equal(changed.byKey[20],notes[20]);
});

test('cache cannot revive removed, reused, hidden or previous-provider text', () => {
    const api = load('NotificationPolicy.js');
    const count = counter(api);
    const build = api.createHistoryBuilder();
    const a = note(1), b = note(2), owner = {};
    build([a,b],true,owner,true);
    count.reset();
    build([b],true,owner,true);
    assert.equal(count.count(),0);
    const replacement = {...a};
    build([replacement,b],true,owner,true);
    assert.equal(count.count(),2);
    count.reset();
    build([replacement,b],true,{},true);
    assert.equal(count.count(),4);
    count.reset();
    const hidden = build([replacement,b],true,owner,false);
    check(hidden,reference(api,[replacement,b],true));
    count.reset();
    build([replacement,b],true,owner,true);
    assert.equal(count.count(),4);
    count.reset();
    const closed = build([replacement,b],false,owner,true);
    assert.equal(closed.entries[0].searchText,'');
    assert.equal(count.count(),0);
    build([replacement,b],true,owner,true);
    assert.equal(count.count(),4);
});

test('bounded cache does not truncate search or keep stale values', () => {
    const api = load('NotificationPolicy.js');
    const count = counter(api);
    const build = api.createHistoryBuilder();
    const owner = {};
    const notes = Array.from({length:130},(_,i)=>note(i));
    build(notes,true,owner,true);
    count.reset();
    build(notes,true,owner,true);
    assert.equal(count.count(),4, 'at most 128 cached rows');
    const huge = note('large','x'.repeat(524288)+'마지막');
    const tiny = note('small');
    build([huge,tiny],true,owner,true);
    count.reset();
    const result = build([huge,tiny],true,owner,true);
    assert.equal(count.count(),2, 'oversized text is not retained by the cache');
    assert.ok(result.entries[0].searchText.endsWith('마지막'));
    assert.equal(result.entries[1].note,tiny);
});

test('groups, markup, ordering, duplicate IDs and mutable note fields match reference', () => {
    const api = load('NotificationPolicy.js');
    const build = api.createHistoryBuilder();
    const owner = {};
    const cases = [undefined,null,'','<b>제목</b>','a &amp; b','ＡＢＣ','한글','< 10','<b title="x>y">z</b>','&#x1F600;','__proto__'];
    const notes = Array.from({length:80},(_,i)=>({id:i===5?'__proto__':i, appName:i%3?'App '+(i%7):'', summary:cases[i%cases.length],body:cases[(i+3)%cases.length]}));
    for(let i=0;i<100;i++) {
        const row=notes[i%notes.length];
        row.body=cases[(i*7)%cases.length];
        row.summary=cases[(i*3)%cases.length];
        row.appName=i%2?'App  '+i:'';
        const list=notes.slice(i%11).concat(notes.slice(0,i%11),{...row,body:'duplicate'});
        for(const open of [true,false,true]) check(build(list,open,owner,true),reference(api,list,open));
    }
});
