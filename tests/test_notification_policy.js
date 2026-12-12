// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');
const policy = vm.createContext({});
const code = fs.readFileSync(path.join(__dirname, '../companion-shell/NotificationPolicy.js'), 'utf8');
vm.runInContext(code.replace(/^\.pragma library\s*/, ''), policy);

test('retention and display use last presentation order, not original object order or clock time', () => {
    const notes = Array.from({length: 6}, (_, id) => ({id, urgency: 1}));
    notes[3].resident = true;
    notes[4].urgency = 2;
    notes[5].transient = true;
    const order = {0: 9, 1: 2, 2: 3, 3: 4, 4: 5, 5: 6};
    assert.deepEqual(Array.from(policy.expiredHistory(notes, [], 2, 2, order), note => note.id), [1]);
    assert.deepEqual(Array.from(policy.expiredHistory(notes, [notes[1]], 1, 2, order), note => note.id), [2]);
    assert.deepEqual(Array.from(policy.historyNewestFirst(notes, order), note => note.id), [0, 4, 3, 2, 1]);
    assert.deepEqual(Array.from(notes, note => note.id), [0, 1, 2, 3, 4, 5], 'the server order is not mutated');
    assert.deepEqual(Array.from(policy.historyNewestFirst(notes.slice(0, 3), {}), note => note.id), [2, 1, 0]);
});

test('bulk clear confirmation is bound to the exact visible notifications and their revisions', () => {
    const a = {id: 1, summary: 'first'}, b = {id: 2, summary: 'second'}, c = {id: 3};
    const entries = [{key: '1', app: 'Mail', note: a}, {key: '2', app: 'Chat', note: b}];
    const order = {1: 10, 2: 11, 3: 12};
    const all = policy.clearTargets(entries, '', order);
    const mail = policy.clearTargets(entries, 'Mail', order);
    assert.equal(mail.length, 1);
    assert.ok(policy.sameClearTargets(all, policy.clearTargets(entries.slice().reverse(), '', order)));
    const extra = entries.concat([{key: '3', app: 'Chat', note: c}]);
    assert.equal(policy.sameClearTargets(all, policy.clearTargets(extra, '', order)), false);
    assert.ok(policy.sameClearTargets(mail, policy.clearTargets(extra, 'Mail', order)));
    assert.equal(policy.sameClearTargets(all, policy.clearTargets(entries.slice(1), '', order)), false);
    assert.equal(policy.sameClearTargets(all, policy.clearTargets(entries, '', {...order, 1: 13})), false);
    const replaced = [{key: '1', app: 'Mail', note: {...a}}, entries[1]];
    assert.equal(policy.sameClearTargets(all, policy.clearTargets(replaced, '', order)), false);
    a.summary = 'updated';
    assert.equal(policy.sameClearTargets(mail, policy.clearTargets(entries, 'Mail', order)), false);
    assert.equal(policy.sameClearTargets(mail, all), false);
});

test('normal history is bounded without expiring resident, critical or visible notifications', () => {
    const notes = Array.from({length: 110}, (_, id) => ({id, urgency: 1}));
    notes[0].resident = true;
    notes[1].urgency = 2;
    notes[2].transient = true;
    const popups = [notes[3], notes[109]];
    const expired = Array.from(policy.expiredHistory(notes, popups, 100, 2));
    assert.deepEqual(expired.map(note => note.id), [4, 5, 6, 7, 8]);
    assert.equal(policy.expiredHistory(notes.slice(0, 20), popups, 100, 2).length, 0);
});

test('arrival timestamps are pruned when a notification closes', () => {
    const times = {1: 100, 2: 200, 3: 300};
    const retained = policy.retainedTimes([{id: 2}, {id: 4}], times);
    assert.deepEqual(Object.keys(retained), ['2']);
    assert.equal(retained[2], 200);
    assert.deepEqual(times, {1: 100, 2: 200, 3: 300});
});

test('no-op pruning preserves map identity and skips unnecessary history sorting', () => {
    const notes = [{id: 1, urgency: 1}, {id: 2, urgency: 1}];
    const times = {1: 100, 2: 200};
    assert.equal(policy.retainedTimes(notes, times), times);
    assert.equal(policy.retainedTimes(notes.concat({id: 3}), times), times);
    const empty = {};
    assert.equal(policy.retainedTimes(notes, empty), empty);
    const next = policy.retainedTimes(notes.slice(1), times);
    assert.notEqual(next, times);
    assert.equal(next[2], 200);
    assert.equal(next[1], undefined);
    assert.equal(times[1], 100);
    const order = new Proxy({}, {get() { throw Error('sorted below retention limit'); }});
    assert.equal(policy.expiredHistory(notes, [], 2, 2, order).length, 0);
});

test('popup timeouts use milliseconds and preserve the no-expiry hint', () => {
    assert.equal(policy.popupDuration(5000), 5000);
    assert.equal(policy.popupDuration(0), 0);
    assert.equal(policy.popupDuration(-1), 5000);
    assert.equal(policy.popupDuration(500), 2000);
    assert.equal(policy.popupDuration(1e12), 2147483647);
    assert.equal(policy.popupDuration(NaN), 5000);
});

test('local image paths are encoded without losing spaces, percent signs, Korean or hashes', () => {
    const encoded = 'file:///tmp/%ED%95%9C%EA%B8%80%20%23%20100%25.png';
    assert.equal(policy.safeImageSource('/tmp/한글 # 100%.png'), encoded);
    assert.equal(policy.safeImageSource(encoded), encoded);
    assert.equal(policy.safeImageSource('file:/tmp/a%20b.png'), 'file:///tmp/a%20b.png');
    assert.equal(policy.safeImageSource('file://localhost/tmp/a%23b.png'), 'file:///tmp/a%23b.png');
    assert.equal(policy.safeImageSource('image://icon//tmp/a b.png'), 'file:///tmp/a%20b.png');
});

test('only known local Quickshell image providers are accepted', () => {
    for (const value of ['image://qsimage/12/3', 'image://qspixmap/123', 'image://icon/org.kde.dolphin'])
        assert.equal(policy.safeImageSource(value), value);
    for (const value of ['image://network/https://example.com/pixel', 'image://icon/https://example.com/pixel'])
        assert.equal(policy.safeImageSource(value), '');
});

test('notification image and icon inputs cannot trigger network or data URL loading', () => {
    for (const value of ['https://example.com/pixel', 'HTTP://example.com/a.png', 'data:image/svg+xml,<svg/>',
        'file://example.com/a.png', '//example.com/a.png', 'file:////example.com/a.png',
        'file:///tmp/%00.png', '/tmp/a\u0000.png', 'file:///tmp/bad%ZZ.png', 'relative/picture.png']) {
        assert.equal(policy.safeImageSource(value), '', value);
        assert.equal(policy.isIconName(value), false, value);
    }
    assert.equal(policy.isIconName('org.kde.dolphin'), true);
    assert.equal(policy.isIconName('dialog-information-symbolic'), true);
});

test('notification text decodes named and numeric references once', () => {
    assert.equal(policy.cleanText('Don&#39;t &#x2603; &#34;hi&#34;'), 'Don\'t ☃ "hi"');
    assert.equal(policy.cleanText('a<br/>b <b>bold</b> &amp;lt;'), 'a\nb bold &lt;');
    assert.equal(policy.cleanText('&#0; &#x110000; &#xD800; &unknown;'), '&#0; &#x110000; &#xD800; &unknown;');
    assert.equal(policy.cleanText(null), '');
});


test('literal incomplete markup retains existing display and entity semantics', () => {
    const cases = [
        ['a<br/>b <unterminated &amp;lt;', 'a\nb <unterminated &lt;'],
        ['before <broken <b>after</b> tail <left', 'before after tail <left'],
        ['a < b &lt;x&gt; <', 'a < b <x> <'],
        ['<BR />한글 &#x1F600; <', '\n한글 😀 <'],
        ['plain > text <<', 'plain > text <<'],
        ['<x<br>y>after', 'after']
    ];
    for (const [input, expected] of cases)
        assert.equal(policy.cleanText(input), expected, input);
    const note = {summary: '<b>로그</b>', body: 'value <unfinished &amp;'};
    assert.equal(policy.copyText(note), '로그\nvalue <unfinished &');
    assert.equal(policy.matchesSearch(policy.searchIndex('App', note), policy.searchTerms('<unfinished')), true);
});

test('long unmatched markup does not stall notification text processing', () => {
    const {spawnSync} = require('node:child_process');
    // Isolate a regression in the regex engine: a broken implementation can
    // spend seconds on the same suffix, without blocking the entire test run.
    const script = `
        const assert = require('node:assert/strict');
        const fs = require('node:fs');
        const vm = require('node:vm');
        const policy = vm.createContext({});
        vm.runInContext(fs.readFileSync(0, 'utf8'), policy);
        const tail = '<'.repeat(200000);
        assert.equal(policy.cleanText('<b>로그</b>' + tail), '로그' + tail);
        assert.equal(policy.copyText({summary: '<b>로그</b>', body: '<br>' + tail}), '로그\\n\\n' + tail);
    `;
    const result = spawnSync(process.execPath, ['-e', script], {
        input: code.replace(/^\.pragma library\s*/, ''), encoding: 'utf8', timeout: 5000
    });
    assert.equal(result.error, undefined, String(result.error));
    assert.equal(result.status, 0, result.stderr);
});

test("quiet mode retracts ordinary popups and expires only transient ordinary notes",()=>{
    const normal={id:1,urgency:1},transient={id:2,urgency:1,transient:true},urgent={id:3,urgency:2,transient:true};
    const plan=policy.quietPopups([normal,transient,urgent],2);
    assert.deepEqual(Array.from(plan.retained),[urgent]);
    assert.deepEqual(Array.from(plan.expire),[transient]);
});

test('critical popups stay above ordinary arrivals, with stable order and a bounded stack', () => {
    const urgent = {id: 1, urgency: 2};
    const notes = Array.from({length: 6}, (_, i) => ({id: i + 2, urgency: 1}));
    let retained = [urgent];
    for (const note of notes) {
        const plan = policy.popupPlan(retained, note, 4, 2, false);
        retained = Array.from(plan.retained);
        assert.equal(plan.expire.length, 0);
    }
    assert.deepEqual(retained.map(note => note.id), [1, 7, 6, 5]);
    const update = policy.popupPlan(retained, notes[4], 4, 2, false);
    assert.deepEqual(Array.from(update.retained), retained);
});

test('overflow preserves history and expires only transient notes, including a rejected arrival', () => {
    const critical = Array.from({length: 4}, (_, i) => ({id: i, urgency: 2}));
    const ordinary = {id: 5, urgency: 1};
    const transient = {id: 6, urgency: 1, transient: true};
    for (const note of [ordinary, transient]) {
        const plan = policy.popupPlan(critical, note, 4, 2, false);
        assert.deepEqual(Array.from(plan.retained), critical);
        assert.deepEqual(Array.from(plan.expire), note.transient ? [note] : []);
    }
    const next = {id: 7, urgency: 2};
    assert.deepEqual(Array.from(policy.popupPlan(critical, next, 4, 2, false).retained), [next, ...critical.slice(0, 3)]);
    const replaced = policy.popupPlan([ordinary, transient], next, 2, 2, false);
    assert.deepEqual(Array.from(replaced.retained), [next, ordinary]);
    assert.deepEqual(Array.from(replaced.expire), [transient]);
});

test('changing urgency respects quiet mode and preserves ordinary history', () => {
    const note = {id: 1, urgency: 2};
    const ordinary = {id: 2, urgency: 1};
    assert.deepEqual(Array.from(policy.popupPlan([ordinary], note, 4, 2, true).retained), [note]);
    note.urgency = 1;
    const plan = policy.popupPlan([note], note, 4, 2, true);
    assert.equal(plan.retained.length, 0);
    assert.equal(plan.expire.length, 0);
    note.transient = true;
    assert.deepEqual(Array.from(policy.popupPlan([note], note, 4, 2, true).expire), [note]);
});

test('history search matches all normalized terms across displayed app, title and body', () => {
    const note = {summary: '<b>회의</b>', body: '보고서 ＰＤＦ &amp; 일정'};
    const index = policy.searchIndex('메일 Mail', note);
    for (const query of ['pdf 회의', '메일 보고서', 'MAIL 일정', '회의  pdf', '  '])
        assert.equal(policy.matchesSearch(index, policy.searchTerms(query)), true, query);
    for (const query of ['<b>', '회의 없는말', 'amp;'])
        assert.equal(policy.matchesSearch(index, policy.searchTerms(query)), false, query);
    assert.equal(policy.matchesSearch(policy.searchIndex('Mail', {summary: '한글'}), policy.searchTerms('한글 mail')), true);
    assert.equal(policy.matchesSearch(policy.searchIndex('Mail', {}), policy.searchTerms('MAIL')), true);
    assert.equal(note.summary, '<b>회의</b>', 'search must not change the notification');
});

test('search index reflects the latest notification body and query terms are bounded', () => {
    const note = {summary: '받은 메일', body: '이전 내용'};
    const terms = policy.searchTerms('이전');
    assert.equal(policy.matchesSearch(policy.searchIndex('메일', note), terms), true);
    note.body = '새 내용';
    assert.equal(policy.matchesSearch(policy.searchIndex('메일', note), terms), false);
    assert.equal(policy.matchesSearch(policy.searchIndex('메일', note), policy.searchTerms('새 내용')), true);
    assert.equal(policy.searchTerms('a'.repeat(200))[0].length, 120);
});


test('read state is scoped to exact delivery revisions and never removes history', () => {
    const a = {id:1, summary:'mail', body:'old', urgency:1};
    const b = {id:2, summary:'chat', urgency:1};
    const transient = {id:3, transient:true};
    const notes = [a,b,transient], order = {1:1,2:2,3:3};
    const entries = [{key:'1',app:'Mail',note:a},{key:'2',app:'Chat',note:b}];
    const targets = policy.clearTargets(entries, 'Mail', order);
    assert.equal(policy.unreadCount(notes,order,{}),2);
    const read = policy.markRead(notes,order,{},targets);
    assert.equal(policy.unreadCount(notes,order,read),1);
    assert.equal(policy.isUnread(a,order,read),false);
    assert.equal(policy.isUnread(b,order,read),true);
    assert.equal(notes.length,3);
    assert.equal(policy.markRead(notes,order,read,targets),read);
    assert.equal(policy.isUnread(a,{...order,1:4},read),true);
    assert.equal(policy.markRead(notes,{...order,1:4},read,targets),read);
    assert.equal(policy.markRead([{...a},b],order,{},targets)[1],undefined);
    assert.equal(policy.isUnread(transient,order,read),false);
    assert.equal(policy.isUnread({id:5},{},{}),false);
    a.body = 'new content';
    const before = {};
    assert.equal(policy.markRead(notes,order,before,targets),before);
    assert.equal(policy.retainedTimes([b],read)[1],undefined);
});

test('copy returns full plain title and body without opening links or actions', () => {
    const body = '긴 본문<br/>두 번째 줄 &amp; <b>강조</b> ' + '가'.repeat(2000);
    const note = {summary: '<b>인증</b>', body, appName: '앱', actions: [{text: '열기'}]};
    const original = JSON.stringify(note);
    assert.equal(policy.copyText(note), '인증\n긴 본문\n두 번째 줄 & 강조 ' + '가'.repeat(2000));
    assert.equal(JSON.stringify(note), original);
    assert.equal(policy.copyText({summary: '  ', body: '  내용  '}), '  내용  ');
    assert.equal(policy.copyText({summary: '제목', body: ''}), '제목');
    assert.equal(policy.copyText({body: '&amp;lt;'}), '&lt;');
    assert.equal(policy.copyText({summary: '<b></b>', body: ' \n'}), '');
    assert.equal(policy.copyText(null), '');
});


test('app popup mute preserves critical alerts, other apps and nontransient history', () => {
    const mail = {id:1,appName:"  메일  앱 ",urgency:1};
    const transient = {id:2,appName:"메일 앱",urgency:1,transient:true};
    const critical = {id:3,appName:"메일 앱",urgency:2};
    const other = {id:4,appName:"메신저",urgency:1};
    const anonymous = {id:5,appName:"",summary:"메일 앱",urgency:1};
    const muted = policy.changeMutedApps([], "메일 앱", true);
    assert.deepEqual(Array.from(muted),["메일 앱"]);
    assert.equal(policy.muteKey(mail.appName),"메일 앱");
    assert.equal(policy.muteKey("a".repeat(129)),"");
    assert.equal(policy.muteKey("bad\u0000name"),"");
    assert.equal(policy.changeMutedApps(muted,"",true),muted);
    assert.equal(policy.changeMutedApps(muted,"메일 앱",true),muted);
    const plan = policy.suppressedPopups([mail,transient,critical,other,anonymous],2,false,muted);
    assert.deepEqual(Array.from(plan.retained),[critical,other,anonymous]);
    assert.deepEqual(Array.from(plan.expire),[transient]);
    assert.deepEqual(Array.from(policy.popupPlan([critical,other],mail,4,2,false,muted).retained),[critical,other]);
    assert.deepEqual(Array.from(policy.popupPlan([critical,other],transient,4,2,false,muted).expire),[transient]);
    assert.deepEqual(Array.from(policy.popupPlan([other],anonymous,4,2,false,muted).retained),[anonymous,other]);
    assert.deepEqual(Array.from(policy.popupPlan([other],critical,4,2,true,muted).retained),[critical]);
    assert.deepEqual(Array.from(policy.changeMutedApps(muted,"메일 앱",false)),[]);
    const full=Array.from({length:32},(_,i)=>"App "+i);
    assert.equal(policy.changeMutedApps(full,"New app",true),full);
    assert.deepEqual(Array.from(policy.changeMutedApps(["__proto__"],"__proto__",false)),[]);
    assert.deepEqual(Array.from(muted),["메일 앱"]);
});

test('a republished saved mute list with the same contents is the same choice', () => {
    const saved = ["메일", "메신저"];
    assert.equal(policy.sameMutedApps(saved, saved), true);
    assert.equal(policy.sameMutedApps(saved, saved.slice()), true);
    assert.equal(policy.sameMutedApps(saved, ["메신저", "메일"]), false);
    assert.equal(policy.sameMutedApps(saved, ["메일"]), false);
    assert.equal(policy.sameMutedApps([], []), true);
    assert.equal(policy.sameMutedApps(saved, null), false);
    assert.equal(policy.sameMutedApps(undefined, []), false);
});


test('unread history composes with app and text filters without mutating or acknowledging notes', () => {
    const a = {id:1,summary:'회의',body:'PDF'};
    const b = {id:2,summary:'회의',body:'PDF'};
    const c = {id:3,summary:'다른 소식'};
    const d = {id:4,summary:'회의',body:'PDF',transient:true};
    const entries = [[a,'메일'],[b,'메일'],[c,'채팅'],[d,'메일']].map(([note,app]) =>
        ({key:String(note.id),app,note,searchText:policy.searchIndex(app,note)}));
    const order = {1:4,2:3,3:2,4:1}, read = {1:4};
    const original = JSON.stringify(entries);
    const keys = values => Array.from(values,entry=>entry.key);
    const terms = policy.searchTerms('회의 ＰＤＦ');
    assert.deepEqual(keys(policy.filterHistory(entries,'메일',terms,false,order,read)),['1','2','4']);
    assert.deepEqual(keys(policy.filterHistory(entries,'메일',terms,true,order,read)),['2']);
    assert.deepEqual(keys(policy.filterHistory(entries,'',[],true,order,read)),['2','3']);
    assert.deepEqual(keys(policy.filterHistory(entries,'채팅',terms,true,order,read)),[]);
    assert.equal(policy.filterHistory(entries,'메일',terms,true,order,read)[0],entries[1]);
    assert.deepEqual(keys(policy.filterHistory(entries,'메일',terms,true,{...order,1:5},read)),['1','2']);
    assert.deepEqual(keys(policy.filterHistory(entries,'',[],true,order,{1:4,2:3,3:2})),[]);
    assert.deepEqual(keys(policy.filterHistory(entries,'',[],false,order,read)),['1','2','3','4']);
    assert.equal(JSON.stringify(entries),original);
    assert.deepEqual(read,{1:4});
});

test('unread history uses actual delivery revision and does not invent unread state without a provider', () => {
    const entries = [{key:'1',app:'메일',note:{id:1},searchText:'메일'}];
    assert.equal(policy.filterHistory(entries,'',[],true,{},{}).length,0);
    assert.equal(policy.filterHistory(entries,'',[],true,{1:1},null).length,0);
    assert.equal(policy.filterHistory(entries,'',[],false,{},null).length,1);
    assert.equal(policy.filterHistory(entries,'',[],true,{1:2},{1:1}).length,1);
});

test('read action scopes to matching unread deliveries and never broadens an empty search', () => {
    const notes = [
        {id:1,summary:'회의 PDF'}, {id:2,summary:'회의 PDF'},
        {id:3,summary:'다른 소식'}, {id:4,summary:'회의 PDF'},
        {id:5,summary:'회의 PDF',transient:true}
    ];
    const entries = notes.map((note,i) => ({key:String(note.id),note,
        app:i === 1 ? '채팅' : '메일',
        searchText:policy.searchIndex(i === 1 ? '채팅' : '메일',note)}));
    const order = {1:1,2:2,3:3,4:4,5:5}, read = {4:4};
    const keys = values => Array.from(values, target => target.key);
    const scoped = policy.unreadActionTargets(entries,'메일',true,'회의 ＰＤＦ',order,read);
    assert.deepEqual(keys(scoped),['1']);
    assert.deepEqual(keys(policy.unreadActionTargets(entries,'',true,'회의 PDF',order,read)),['1','2']);
    assert.deepEqual(keys(policy.unreadActionTargets(entries,'메일',false,'',order,read)),['1','3']);
    assert.deepEqual(keys(policy.unreadActionTargets(entries,'메일',true,'  ',order,read)),[]);
    assert.deepEqual(keys(policy.unreadActionTargets(entries,'메일',true,'없는 단어',order,read)),[]);
    assert.deepEqual(keys(policy.unreadActionTargets(entries,'메일',true,'회의',order,null)),[]);
    assert.equal(policy.sameClearTargets(scoped,policy.unreadActionTargets(entries,'메일',true,'회의 PDF',{...order,1:6},read)),false);
    const next = policy.markRead(notes,order,read,scoped);
    assert.equal(next[1],1);
    assert.equal(next[2],undefined);
    assert.equal(next[3],undefined);
    assert.equal(next[4],4);
    assert.equal(notes.length,5);
});

test('temporary quiet uses a bounded absolute deadline and rounds remaining minutes up', () => {
    for (const [until, now, expected] of [
        [3600000, 0, 60], [3600000, 1, 60], [3600000, 60000, 59],
        [3600000, 3599999, 1], [3600000, 3600000, 0], [3600000, 3600001, 0],
        [3600000, -1, 0], [0, 0, 0], [NaN, 0, 0], [3600000, NaN, 0],
    ]) assert.equal(policy.temporaryQuietMinutes(until, now), expected);
});

test('bulk read indexes deliveries once and preserves stale-target protection', () => {
    let reads = 0;
    const notes = Array.from({length: 200}, (_, id) => ({get id() { reads++; return id; }, summary: 'note'}));
    const order = Object.fromEntries(notes.map((note, i) => [note.id, i + 1]));
    const targets = notes.map((note, i) => ({key: String(i), app: 'App', note, revision: i + 1, summary: note.summary}));
    targets[0].revision = 0;
    reads = 0;
    const result = policy.markRead(notes, order, {}, targets);
    assert.equal(Object.keys(result).length, 199);
    assert.equal(result[0], undefined);
    assert.ok(reads <= notes.length * 12, `ID reads: ${reads}`);
});

test('temporary quiet choices bound the selected period and reject invalid durations', () => {
    const now = 123456789;
    for (const minutes of [15, 30, 60, 120]) {
        const until = now + minutes * 60000;
        assert.equal(policy.temporaryQuietMinutes(until, now, minutes), minutes);
        assert.equal(policy.temporaryQuietMinutes(until, now + 60001, minutes), minutes - 1);
        assert.equal(policy.temporaryQuietMinutes(until, until - 1, minutes), 1);
        assert.equal(policy.temporaryQuietMinutes(until, until, minutes), 0);
        assert.equal(policy.temporaryQuietMinutes(until, now - 1, minutes), 0);
    }
    for (const invalid of [0, 1, 45, 121, -15, 15.5, '15', null, NaN, Infinity])
        assert.equal(policy.temporaryQuietMinutes(now + 60000, now, invalid), 0);
    assert.deepEqual(Array.from(policy.temporaryQuietDurations), [15, 30, 60, 120]);
});

test('literal comparisons, heart symbols and markup retain visible notification meaning', () => {
    const cases = [
        ['온도 < 30°C > 20°C', '온도 < 30°C > 20°C'],
        ['CPU<90% > 10%', 'CPU<90% > 10%'],
        ['<3 &amp; >3', '<3 & >3'],
        ['<b>남은 공간</b>: < 10 GB > 1 GB<br/>확인', '남은 공간: < 10 GB > 1 GB\n확인'],
        ['&lt; 5 &gt; &amp;lt;', '< 5 > &lt;']
    ];
    for (const [input, expected] of cases)
        assert.equal(policy.cleanText(input), expected, input);
    const note = {summary:'경고', body:'남은 공간 < 10 GB > 1 GB'};
    assert.equal(policy.copyText(note), '경고\n남은 공간 < 10 GB > 1 GB');
    assert.equal(policy.matchesSearch(policy.searchIndex('App',note), policy.searchTerms('< 10 GB')),true);
});

test('complete quoted attributes do not leak into visible notification text', () => {
    const cases = [
        ['<a href="https://example.invalid/?x=>secret">Open</a>', 'Open'],
        ["<a href='file:///tmp/a>b'>파일</a>", '파일'],
        ['<img src="file:///tmp/a>b" alt="hidden"/>완료', '완료'],
        ['<a href="https://example.invalid/?q=<br>">보기</a>', '보기'],
        ['before <a href="unterminated >', 'before <a href="unterminated >']
    ];
    for (const [input, expected] of cases)
        assert.equal(policy.cleanText(input), expected, input);
    const note = {summary:'<b>링크</b>', body:cases[0][0]};
    assert.equal(policy.copyText(note), '링크\nOpen');
    assert.equal(policy.matchesSearch(policy.searchIndex('App',note), policy.searchTerms('secret')),false);
});

test('malformed quoted markup stays bounded even with repeated tag-like starts', () => {
    const tail = '<a href="'.repeat(30000);
    assert.equal(policy.cleanText('plain < 5 > ' + tail), 'plain < 5 > ' + tail);
    const incomplete = '<a href="' + 'x<'.repeat(30000) + '>';
    assert.equal(policy.cleanText(incomplete), incomplete);
    const comparisons = '< 5 > '.repeat(30000);
    assert.equal(policy.cleanText(comparisons), comparisons);
});

test('mark unread restores exactly one read delivery without changing notes or other acknowledgements', () => {
    const a={id:1,summary:"작업 완료",body:"내용",urgency:1}, b={id:2,summary:"다른 알림",body:"",urgency:1};
    const notes=[a,b], order={1:4,2:5}, read={1:4,2:5};
    const target=policy.clearTargets([{key:"1",app:"작업",note:a}],"",order)[0];
    assert.equal(policy.isRead(a,order,read),true);
    const next=policy.markUnread(notes,order,read,[target]);
    assert.equal(next[1],undefined);
    assert.equal(next[2],5);
    assert.equal(read[1],4);
    assert.equal(policy.unreadCount(notes,order,next),1);
    assert.equal(policy.markUnread(notes,order,next,[target]),next);
    assert.equal(policy.markRead(notes,order,next,[target])[1],4);
    assert.equal(notes[0],a);
});
test('unread mutation rejects stale deliveries, recycled IDs, transient and unknown read state', () => {
    const a={id:1,summary:"old",body:"body",urgency:1}, order={1:4}, read={1:4};
    const target=policy.clearTargets([{key:"1",app:"app",note:a}],"",order)[0];
    for(const notes of [[],[{...a}],[{...a,transient:true}]])
        assert.equal(policy.markUnread(notes,order,read,[target]),read);
    assert.equal(policy.markUnread([a],{1:5},{1:5},[target])[1],5);
    assert.equal(policy.markUnread([a],order,null,[target]),null);
    assert.equal(policy.markUnread([a],order,read,[null]),read);
    assert.equal(policy.isRead(a,{},read),false);
    assert.equal(policy.isRead(a,order,null),false);
    assert.equal(policy.isRead({...a,transient:true},order,read),false);
    a.body="replacement";
    assert.equal(policy.markUnread([a],order,read,[target]),read);
});

test("delivery action targets reject redelivery, recycled IDs and action-only replacement", () => {
    const action = {identifier:"reply",text:"Reply",invoke(){}};
    const note = {id:8,appName:"Mail",summary:"subject",body:"old",urgency:1,actions:[action]};
    const target = policy.deliveryActionTarget(note,1,action);
    assert.equal(policy.sameDeliveryActionTarget(target,policy.deliveryActionTarget(note,1,action)),true);
    assert.equal(policy.sameDeliveryActionTarget(target,policy.deliveryActionTarget(note,2,action)),false);
    assert.equal(policy.sameDeliveryActionTarget(target,policy.deliveryActionTarget({...note},1,action)),false);
    action.text="Delete";
    assert.equal(policy.sameDeliveryActionTarget(target,policy.deliveryActionTarget(note,1,action)),false);
    action.text="Reply";
    note.actions=[{...action}];
    assert.equal(policy.deliveryActionTarget(note,1,action),null);
    assert.equal(policy.sameDeliveryActionTarget(target,policy.deliveryActionTarget(note,1,note.actions[0])),false);
    const delivery=policy.deliveryActionTarget(note,1);
    note.body="new";
    assert.equal(policy.sameDeliveryActionTarget(delivery,policy.deliveryActionTarget(note,1)),false);
});

test('control-bearing app names cannot alias a muted display group', () => {
    const muted = policy.changeMutedApps([], 'Mail App', true);
    for (const name of ['Mail\nApp','Mail\tApp','Mail\rApp','Mail\u0085App','Mail\u0000App']) {
        assert.equal(policy.muteKey(name), '', name);
        assert.equal(policy.popupAllowed({appName:name,urgency:1},2,false,muted),true);
        assert.equal(policy.changeMutedApps(muted,name,false),muted);
    }
    assert.equal(policy.muteKey(' Mail   App '),'Mail App');
    assert.equal(policy.popupAllowed({appName:' Mail   App ',urgency:1},2,false,muted),false);
    assert.equal(policy.popupAllowed({appName:'Mail App',urgency:2},2,true,muted),true);
});
