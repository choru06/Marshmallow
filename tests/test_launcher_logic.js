// SPDX-License-Identifier: MIT
// Runs the same dependency-free helpers that Qt imports, without a desktop session.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');
const code = fs.readFileSync(path.join(__dirname, '../companion-shell/LauncherLogic.js'), 'utf8');
const logic = vm.createContext({});
vm.runInContext(code.replace(/^\.pragma library\s*/, ''), logic);

test('calculator respects arithmetic precedence, right-associative powers and unary signs', () => {
    const cases = {
        '12*(3+4.5)': '90', '2+3*4': '14', '(2+3)*4': '20',
        '2^3^2': '512', '2**3**2': '512', '-2^2': '-4', '(-2)^2': '4',
        '2^-3': '0.125', '5%-3': '2', '−6÷2': '-3', '2×(3+4)': '14',
        '0.1+0.2': '0.3', '.5+.25': '0.75', '1,234.5+5.5': '1240',
        '10^100': '1e+100', '0/2': '0', '1234567890123+0': '1234567890123',
        '9007199254740991+0': '9007199254740991', '1234567890123.5+0': '1234567890123.5',
        '1.234567890123456+0': '1.234567890123456'
    };
    for (const [expression, expected] of Object.entries(cases))
        assert.equal(logic.calculate(expression), expected, expression);
});

test('calculator rejects executable syntax, malformed expressions and non-finite results', () => {
    const invalid = [
        'Math.random()', 'globalThis.process.exit()', '(()=>1)()', '1;2', '1/*2*/+3',
        '2[0]+1', '1/0', '0/0', '10^1000', '(-2)^.5', '1,2+3', '(2+3', '2+3)',
        '2 3+4', '2(3+4)', '1..2+3', '2e3+1', '**2', '2+', '1'.repeat(61) + '+2'
    ];
    for (const expression of invalid) assert.equal(logic.calculate(expression), '', expression);
});

test('dates and phone numbers are not arithmetic (P23)', () => {
    for (const text of ['2026-12-03', '2026.12.03', '12/03/2026', '2026-1-5', '010-1234-5678', '02-123-4567', '+82-10-1234-5678'])
        assert.equal(logic.calculate(text), '', text);
    assert.equal(logic.calculate('10-3'), '7');
    assert.equal(logic.calculate('100-20-5'), '75');
    assert.equal(logic.calculate('12/3'), '4');
    assert.equal(logic.calculate('12/3/2'), '2');
});

const applications = [
    {id: 'browser', name: 'Firefox', genericName: '웹 브라우저', keywords: ['인터넷', 'web'], categories: ['Network']},
    {id: 'editor', name: 'Kate', genericName: '텍스트 편집기', keywords: ['editor', 'firefox'], categories: ['Utility']},
    {id: 'files', name: '파일', keywords: ['문서', 'folder'], categories: ['Utility']},
    {id: 'hidden', name: '숨김', noDisplay: true},
    {id: 'browser', name: 'duplicate'}, null,
    {id: 'minimal', name: 'Minimal'}
];
const ids = values => Array.from(values, entry => entry.id);

test('index hides excluded entries, deduplicates IDs, and accepts missing optional metadata', () => {
    const index = logic.buildIndex(applications);
    assert.equal(index.length, 4);
    assert.deepEqual(ids(logic.matches(index, '', 'Network')), ['browser']);
    assert.deepEqual(ids(logic.matches(index, '숨김', '')), []);
    assert.deepEqual(ids(logic.matches(index, 'minimal', '')), ['minimal']);
});

test('search matches Korean, normalized Unicode, mixed case and out-of-order keywords', () => {
    const index = logic.buildIndex(applications);
    assert.deepEqual(ids(logic.matches(index, 'ＦＩＲＥＦＯＸ', '')), ['browser', 'editor']);
    assert.deepEqual(ids(logic.matches(index, '브라우저 웹', '')), ['browser']);
    assert.deepEqual(ids(logic.matches(index, '  FOLDER 문서 ', 'Utility')), ['files']);
    assert.deepEqual(ids(logic.matches(index, '파일'.normalize('NFD'), '')), ['files']);
    assert.deepEqual(ids(logic.matches(index, 'firefox', 'Utility')), ['editor']);
    assert.deepEqual(ids(logic.matches(index, 'firefox', 'Graphics')), []);
});

test('typing reuses an immutable index without rereading application metadata', () => {
    let reads = 0;
    const entry = {id: 'app', keywords: [], categories: [], get name() { reads++; return 'Application'; }};
    const index = logic.buildIndex([entry]);
    const indexedReads = reads;
    for (const query of ['a', 'ap', 'app', 'appl', '', 'missing']) logic.matches(index, query, '');
    assert.equal(reads, indexedReads, 'app names are normalized only when indexing');
    assert.equal(index.length, 1);
    assert.equal(index[0].entry, entry);
});

test('shared ranking cache preserves search semantics, is bounded, and refreshes with a new index', () => {
    const index = logic.buildIndex(applications);
    const rank = logic.createRanker(index);
    for (const category of ['', 'Network', 'Utility']) {
        for (const query of ['', 'firefox', 'ＦＩＲＥＦＯＸ', '파일', 'ㅍㅇ', 'firefx', 'missing']) {
            const expected = logic.ranked(index, query, category);
            const result = rank(query, category);
            assert.deepEqual(result, expected);
            assert.equal(rank(query, category), result, 'repeat requests reuse the result');
        }
    }
    const first = rank('firefox', '');
    for (let i = 0; i < 16; i++) rank('missing ' + i, '');
    assert.notEqual(rank('firefox', ''), first, 'old queries are evicted');
    const refreshed = logic.createRanker(logic.buildIndex([{id: 'new', name: 'Firefox'}]));
    assert.deepEqual(ids(Array.from(refreshed('firefox', ''), result => result.entry)), ['new']);
});

test('launcher views reuse the ranked entries and expire with the query cache', () => {
    const rank = logic.createRanker(logic.buildIndex(applications));
    const view = rank.view('', 'Utility');
    assert.equal(view.ranking, rank('', 'Utility'));
    assert.deepEqual(ids(view.entries), ids(logic.matches(logic.buildIndex(applications), '', 'Utility')));
    assert.deepEqual(ids(rank.view('ㅍㅇ', '').entries), ['files']);
    assert.equal(rank.view('', 'Utility').entries, view.entries);
    for (let i = 0; i < 16; i++) rank('missing ' + i, '');
    assert.notEqual(rank.view('', 'Utility').entries, view.entries);
});

test('recent changes consult only visible exact IDs without rereading the catalogue', () => {
    let reads = 0;
    const apps = ['Editor', 'editor', 'constructor', '__proto__', 'hidden'].map(id => ({
        get id() { ++reads; return id; }, name: id, noDisplay: id === 'hidden'
    }));
    const rank = logic.createRanker(logic.buildIndex(apps));
    reads = 0;
    assert.deepEqual(Array.from(rank.recents([])), []);
    assert.equal(reads, 0);
    assert.deepEqual(Array.from(rank.recents(['hidden', 'editor', 'EDITOR', 'Editor'])), [apps[1], apps[0]]);
    reads = 0;
    assert.deepEqual(Array.from(rank.recents(['constructor', '__proto__', 'gone'])), [apps[2], apps[3]]);
    assert.equal(reads, 0);
    const replacement = {id: 'Editor', name: '새 편집기'};
    const next = logic.createRanker(logic.buildIndex([replacement]));
    assert.deepEqual(Array.from(next.recents(['Editor', 'editor'])), [replacement]);
});

const desktop = [
    {id: 'org.libreoffice.writer', name: 'LibreOffice Writer', keywords: ['문서'], categories: ['Office']},
    {id: 'org.darktable', name: 'darktable', genericName: '사진 현상', categories: ['Graphics']},
    {id: 'code', name: 'Code', genericName: '코드 편집기', keywords: ['editor'], categories: ['Development']},
    {id: 'vscode', name: 'Visual Studio Code', keywords: ['editor'], categories: ['Development']},
    {id: 'decoder', name: 'Decoder', categories: ['Utility']},
    {id: 'codeblocks', name: 'Code::Blocks', categories: ['Development']},
    {id: 'firefox', name: 'Firefox', genericName: '웹 브라우저', categories: ['Network']},
    {id: 'kakaotalk', name: '카카오톡', categories: ['Network']},
    {id: 'calculator', name: '계산기', keywords: ['calculator'], categories: ['Utility']},
    {id: 'systemsettings', name: '시스템 설정', genericName: '설정', categories: ['Settings']},
    {id: 'kolourpaint', name: '컬러 페인트', categories: ['Graphics']}
];

test('ranking puts exact names before prefixes, word starts and substrings', () => {
    const index = logic.buildIndex(desktop);
    assert.deepEqual(ids(logic.matches(index, 'code', '')), ['code', 'codeblocks', 'vscode', 'decoder']);
    assert.deepEqual(Array.from(logic.ranked(index, 'code', ''), result => result.tier), [0, 1, 2, 3]);
    assert.equal(logic.ranked(index, 'li', '')[0].entry.id, 'org.libreoffice.writer');
    assert.equal(logic.ranked(index, 'li', '')[0].tier, 1);
    assert.equal(logic.ranked(index, 'DA', '')[0].entry.id, 'org.darktable');
    assert.equal(logic.ranked(index, '설정', '')[0].entry.id, 'systemsettings');
    assert.equal(logic.ranked(index, '설정', '')[0].tier, 2, 'a word of the name, not its start');
});

test('초성 finds Korean names by their leading consonants', () => {
    const index = logic.buildIndex(desktop);
    assert.deepEqual(ids(logic.matches(index, 'ㅋㅋㅇ', '')), ['kakaotalk']);
    assert.deepEqual(ids(logic.matches(index, 'ㅋㅋㅇㅌ', '')), ['kakaotalk']);
    assert.deepEqual(ids(logic.matches(index, 'ㅋㄹ', '')), ['kolourpaint']);
    assert.deepEqual(ids(logic.matches(index, 'ㅅㅈ', '')), ['systemsettings', 'org.darktable'],
        'inside a name across a space, then a keyword (사진 현상)');
    assert.deepEqual(Array.from(logic.ranked(index, 'ㅅㅈ', ''), result => result.tier), [4, 5]);
    assert.deepEqual(ids(logic.matches(index, 'ㅅㅅㅌ ㅅㅈ', '')), ['systemsettings']);
    assert.deepEqual(ids(logic.matches(index, 'ㄱㅅㄱ', '')), ['calculator']);
    assert.deepEqual(ids(logic.matches(index, 'ㅋ', '')), ['kakaotalk', 'kolourpaint'], 'one consonant starts a name');
    assert.deepEqual(ids(logic.matches(index, 'ㅌ', '')), [], 'one consonant inside a name is too broad');
    assert.equal(logic.ranked(index, 'ㅋㅋㅇ', '')[0].tier, 4);
    assert.equal(logic.isInitialsQuery('ㅋㅋ'), true);
    assert.equal(logic.isInitialsQuery('카ㅋ'), false);
});

test('Korean input left on still finds Latin app names (2-beolsik)', () => {
    assert.equal(logic.keyboardText('ㄹㅑㄱㄷ래ㅌ'), 'firefox');
    assert.equal(logic.keyboardText('략ㄷ랱'), 'firefox', 'what the input method actually composes');
    assert.equal(logic.keyboardText('ㅊㅐㅇㄷ'), 'code');
    assert.equal(logic.keyboardText('채ㅇㄷ'), 'code');
    assert.equal(logic.keyboardText('ㅇㅁ가ㅅㅁㅠㅣㄷ'), 'darktable');
    assert.equal(logic.keyboardText('ㅃㄸ'), 'qe', 'shifted keys read as letters');
    assert.equal(logic.keyboardText('뷁'), 'qnpfr', 'compound vowels and finals');
    assert.equal(logic.keyboardText('firefox'), '', 'no Hangul, nothing to convert');
    const index = logic.buildIndex(desktop);
    assert.deepEqual(ids(logic.matches(index, 'ㄹㅑㄱㄷ래ㅌ', '')), ['firefox']);
    assert.deepEqual(ids(logic.matches(index, '략ㄷ랱', '')), ['firefox']);
    assert.deepEqual(ids(logic.matches(index, 'ㅊㅐㅇㄷ', '')), ['code', 'codeblocks', 'vscode', 'decoder']);
    assert.deepEqual(Array.from(logic.ranked(index, 'ㅊㅐㅇㄷ', ''), result => result.tier), [6, 7, 8, 9]);
    assert.deepEqual(ids(logic.matches(index, 'ㅊ', '')), [], 'one stray key lists nothing');
    assert.deepEqual(ids(logic.matches(index, 'ㅇㄷ', '')), [], 'a two-key guess must start a name or word');
    assert.deepEqual(ids(logic.matches(index, '웹', '')), ['firefox'], 'real Korean still wins');
});

test('ranking keeps category filtering and the index immutable', () => {
    const index = logic.buildIndex(desktop);
    const before = JSON.stringify(index.map(record => [record.name, record.search, record.nameInitials]));
    assert.deepEqual(ids(logic.matches(index, 'code', 'Utility')), ['decoder']);
    assert.deepEqual(ids(logic.matches(index, 'ㅊㅐㅇㄷ', 'Utility')), ['decoder']);
    assert.deepEqual(ids(logic.matches(index, 'ㅋㅋㅇ', 'Utility')), []);
    for (const query of ['ㅋㅋㅇ', 'ㄹㅑㄱㄷ래ㅌ', 'code', '']) logic.matches(index, query, '');
    assert.equal(JSON.stringify(index.map(record => [record.name, record.search, record.nameInitials])), before);
});

test('settings namespace is explicit and never exposes executable actions', () => {
    assert.equal(logic.settingQuery('설정'), null);
    assert.equal(logic.settingQuery('settings'), null);
    assert.equal(logic.settingQuery('설정:'), '');
    assert.equal(logic.settingQuery('ＳＥＴＴＩＮＧＳ： ＦＯＮＴ'), 'font');
    assert.equal(logic.settingQuery('설정 밝기'), '밝기');
    assert.equal(logic.settingQuery('Firefox'), null);
    assert.equal(logic.settingMatches('font', {})[0].id, 'font');
    assert.equal(logic.settingMatches('ㄱㄲ', {})[0].id, 'font');
    assert.equal(logic.settingMatches('brightness', {brightness:true})[0].page, 'controls');
    assert.equal(logic.settingMatches('backup', {})[0].section, 'profiles');
    assert.equal(logic.settingMatches('capture', {}).length, 0);
    assert.equal(logic.settingMatches('capture', {captureReady:true})[0].id, 'capture');
    // Night light exists only where the standalone session can apply it.
    assert.equal(logic.settingMatches('야간 모드', {}).length, 0);
    assert.equal(logic.settingMatches('야간 모드', {nightLight:true})[0].page, 'nightlight');
    assert.equal(logic.settingMatches('blue light', {nightLight:true})[0].id, 'night-light');
    assert.equal(logic.settingMatches('globalThis.process.exit()', {}).length, 0);
    assert.equal(logic.settingMatches('', {}).length, logic.settingPages.filter(entry => logic.settingAllowed(entry, {})).length);
    for (const entry of logic.settingPages) {
        assert.equal(typeof entry.page, 'string');
        assert.equal(entry.command, undefined);
        assert.equal(entry.run, undefined);
    }
});

test('brightness is offered only where there is a brightness control', () => {
    const has = (list) => list.some(entry => entry.id === 'brightness');
    for (const features of [{}, {brightness: false}, undefined]) {
        assert.equal(has(logic.settingMatches('밝기', features)), false);
        assert.equal(has(logic.settingMatches('', features)), false);
        assert.equal(has(logic.settingSuggestions('밝기', features)), false);
    }
    assert.equal(logic.settingMatches('밝기', {brightness: true})[0].id, 'brightness');
    assert.equal(logic.settingSuggestions('밝기', {brightness: true})[0].id, 'brightness');
    assert.equal(logic.settingMatches('배율', {})[0].id, 'display', 'other display settings need no backlight');
});

test('searches without a prefix suggest at most two settings', () => {
    for (const [typed, id] of [['와이파이', 'network'], ['글꼴', 'font'], ['테마', 'appearance'],
            ['wifi', 'network'], ['Wi-Fi', 'network'], ['ㄱㄲ', 'font'], ['독', 'dock'], ['fon', 'font']])
        assert.equal(logic.settingSuggestions(typed, {})[0].id, id, typed);
    assert.equal(logic.settingSuggestions('화면', {brightness: true, captureReady: true}).length, 2);
    for (const typed of ['', 'c', 'co', 'li', '비', '창원', '비디오', 'firefox', 'ate', 'ㄱ', '설정: 글꼴', '캡처'])
        assert.equal(logic.settingSuggestions(typed, {}).length, 0, typed);
});

test('native pointer and update settings are routes, not commands or fallback modules', () => {
    for (const keyword of ['마우스', '터치패드', 'mouse', 'trackpad', 'pointer speed']) {
        const native = logic.settingMatches(keyword, {standalone:true, pointerSettings:true})[0];
        assert.equal(logic.settingFocusTarget(native), 'pointerSettingsToggle', keyword);
        assert.equal(native.module, undefined);
        assert.equal(logic.settingMatches(keyword, {standalone:true}).some(row => row.id === 'pointer'), false);
    }
    assert.equal(logic.settingFocusTarget(logic.settingMatches('시스템 업데이트', {standalone:true})[0]), 'systemUpdatesToggle');
    assert.equal(logic.settingMatches('시스템 업데이트', {}).length, 0);
});

test('file backup status opens a standalone setting, never an action', () => {
    for (const query of ['파일 백업', '백업 예약', 'backup schedule']) {
        const entry = logic.settingMatches(query, {standalone:true})[0];
        assert.equal(entry?.id, 'file-backup', query);
        assert.equal(entry.page, 'settings');
        assert.equal(entry.module, undefined);
        assert.equal(logic.settingFocusTarget(entry), 'fileBackupToggle');
        assert.ok(!logic.settingMatches(query, {}).some(item => item.id === entry.id));
    }
});

test('a shortage search focuses the manual disk check only in standalone settings', () => {
    for (const query of ['저장 장치별 여유 공간', '디스크별 여유 공간', '공간 부족', '디스크 부족', 'low disk space', 'mounted disks']) {
        const entry = logic.settingMatches(query, {standalone:true})[0];
        assert.equal(entry?.id, 'disk-space', query);
        assert.equal(entry.page, 'settings');
        assert.equal(entry.module, undefined);
        assert.equal(logic.settingFocusTarget(entry), 'diskSpaceToggle');
        assert.ok(!logic.settingMatches(query, {}).some(item => item.id === entry.id));
    }
    for (const query of ['disk space', '디스크 공간'])
        assert.equal(logic.settingMatches(query, {standalone:true})[0]?.id, 'home-storage', query);
});

test('drive health searches focus an unopened native setting, never a diagnostic action', () => {
    for (const query of ['디스크 상태', '디스크 건강', 'SMART', 'NVMe', 'disk health']) {
        const entry = logic.settingMatches(query, {standalone:true})[0];
        assert.equal(entry?.id, 'disk-health', query);
        assert.equal(entry.page, 'settings');
        assert.equal(entry.module, undefined);
        assert.equal(logic.settingFocusTarget(entry), 'diskHealthToggle');
        assert.ok(!logic.settingMatches(query, {}).some(item => item.id === entry.id));
    }
});

test('account and keyring searches focus their standalone settings rows', () => {
    for (const [query, id, target] of [['계정', 'accounts', 'accountsToggle'], ['암호 변경', 'accounts', 'accountsToggle'],
            ['사용자 관리', 'accounts', 'accountsToggle'], ['change password', 'accounts', 'accountsToggle'],
            ['키 저장소', 'keyring', 'keyringToggle'], ['키링', 'keyring', 'keyringToggle'],
            ['keyring', 'keyring', 'keyringToggle'], ['kwallet', 'keyring', 'keyringToggle']]) {
        const entry = logic.settingMatches(query, {standalone:true})[0];
        assert.equal(entry?.id, id, query);
        assert.equal(entry.page, 'settings');
        assert.equal(entry.hint, id === 'accounts' ? '설정 · 일반 · 계정' : '설정 · 일반 · 키 저장소');
        assert.equal(logic.settingFocusTarget(entry), target);
        assert.ok(!logic.settingMatches(query, {}).some(item => item.id === id), 'standalone only: ' + query);
    }
});

test('settings only name allowlisted focus targets', () => {
    const targets = Object.fromEntries(logic.settingPages.filter(entry => entry.focusTarget && !entry.module)
        .map(entry => [entry.id, logic.settingFocusTarget(entry)]));
    assert.deepEqual(targets, {'startup-apps':'startupAppsToggle', brightness: 'brightnessSlider', sound: 'volumeSlider', network: 'wifiToggle', 'network-addresses': 'networkInfoToggle',
        bluetooth: 'bluetoothToggle', font: 'fontSelector', 'reach-hand': 'reachHandSelector', contrast:'highContrastToggle',
        transparency:'reduceTransparencyToggle', 'text-size':'textScaleSelector',
        'reduce-motion':'reducedMotionToggle', profiles: 'backupSection', 'magnifier':'magnifierToggle', 'auto-power':'autoPowerModeToggle', 'auto-lock':'autoLockToggle', 'default-apps':'defaultAppsToggle', 'system-time':'systemTimeToggle',
        'home-storage':'homeStorageRefresh', 'external-storage':'externalStorageRefresh', 'recent-files':'recentFilesToggle',
        'device-info':'deviceInfoToggle', 'session-diagnostics':'standaloneDiagnosticsToggle',
        'screen-recording':'screenRecordingToggle', 'clipboard-history':'clipboardCurrent', 'timer-settings':'timerCurrent',
        'audio-output':'audioOutputPicker', 'audio-input':'audioInputPicker', 'app-audio':'audioDevicesToggle',
        pointer:'pointerSettingsToggle', 'system-updates':'systemUpdatesToggle', 'file-backup':'fileBackupToggle',
        'disk-space':'diskSpaceToggle', 'disk-health':'diskHealthToggle',
        'input-test':'inputCheckToggle', 'keep-awake':'keepAwakeCurrent', 'do-not-disturb':'dndToggle',
        accounts:'accountsToggle', keyring:'keyringToggle'});
    assert.equal(logic.settingFocusTarget({focusTarget: 'resetCustomization'}), '');
    assert.equal(logic.settingFocusTarget(null), '');
});

test('renamed settings are still found by their former words', () => {
    for (const [typed, id, name] of [['위젯', 'widgets', '바탕 화면 카드'], ['아일랜드', 'island', '진행 중인 일'],
            ['프리셋', 'profiles', '저장한 꾸밈과 설정 백업'], ['독', 'dock', '앱 바와 스와이프 제스처'],
            ['ㅇㅈ', 'widgets', '바탕 화면 카드'], ['ㅇㅇㄹㄷ', 'island', '진행 중인 일'],
            ['ㅍㄹㅅ', 'profiles', '저장한 꾸밈과 설정 백업']]) {
        const found = logic.settingSuggestions(typed, {}).find(entry => entry.id === id);
        assert.ok(found, typed);
        assert.equal(found.name, name);
        assert.ok(logic.settingMatches(typed, {}).some(entry => entry.id === id), typed);
    }
});

test('a destination already listed is not suggested again', () => {
    const taken = [logic.destinationKey('appearance', 'widgets')];
    assert.equal(logic.settingSuggestions('위젯', {}, taken).some(entry => entry.id === 'widgets'), false);
    assert.equal(logic.destinationKey('appearance'), logic.destinationKey('appearance', 'appearance'));
    assert.equal(logic.settingSuggestions('글꼴', {}, [logic.destinationKey('appearance')])[0].id, 'font',
        'a setting that focuses its own control is another destination');
    assert.equal(taken.length, 1, 'the caller\'s list is not changed');
});

// Recovery is intentionally isolated from the existing direct-match fixtures.
{
    const entries = [
        {id:'kakao', name:'카카오톡', categories:['Network']},
        {id:'calc', name:'계산기', categories:['Utility']},
        {id:'settings', name:'시스템 설정', categories:['Settings']},
        {id:'firefox', name:'Firefox', categories:['Network']},
        {id:'blender', name:'Blender', categories:['Graphics']},
        {id:'code', name:'Visual Studio Code', categories:['Development']},
        {id:'hidden', name:'Firefoz', noDisplay:true},
        {id:'other', name:'Other', keywords:['firefok']}
    ];
    const index = logic.buildIndex(entries);
    const ids = results => Array.from(results, x => x.entry.id);
    test('Latin input left on finds Korean names by full word and prefix', () => {
        for (const [typed,id] of [['zkzkdhxhr','kakao'], ['zkzk','kakao'], ['rPtksrl','calc'], ['tjfwjd','settings'], ['tltmxpa tjfwjd','settings']]) {
            const results = logic.ranked(index, typed, '');
            assert.equal(results[0]?.entry.id, id, typed);
            assert.ok(results[0].tier >= 10, typed);
        }
    });
    test('single-edit Latin name recovery covers adjacent swaps, missing, extra and wrong letters', () => {
        for (const [typed,id] of [['friefox','firefox'], ['firefx','firefox'], ['firefoxx','firefox'], ['firefoz','firefox'], ['blneder','blender'], ['coed','code']])
            assert.equal(logic.ranked(index, typed, '')[0]?.entry.id, id, typed);
    });
    test('recovery never replaces regular results, ignores hidden entries, and respects category', () => {
        assert.deepEqual(ids(logic.ranked(index,'firefok','')), ['other']);
        assert.deepEqual(ids(logic.ranked(index,'firefoz','Graphics')), []);
        assert.deepEqual(ids(logic.ranked(index,'firefoz','Network')), ['firefox']);
        assert.deepEqual(ids(logic.ranked(index,'zkzk','Utility')), []);
        assert.deepEqual(ids(logic.ranked(index,'firefox','')), ['firefox']);
        assert.deepEqual(ids(logic.ranked(index,'략ㄷ랱','')), ['firefox']);
        assert.deepEqual(ids(logic.ranked(index,'ㅋㅋㅇ','')), ['kakao']);
    });
    test('short, numeric, command-like or multi-edit text does not produce fuzzy guesses', () => {
        for (const typed of ['zk','zz','coda','fire12','firefox!','fxxefxx','3+4','firefox xyz','a'.repeat(33)])
            assert.deepEqual(ids(logic.ranked(index,typed,'')), [], typed);
        assert.deepEqual(ids(logic.ranked(index,'friefox','',false)), []);
        assert.deepEqual(ids(logic.ranked(index,'zkzk','',false)), []);
    });
    test('full Korean keyboard match ranks before prefixes and fallback is bounded and deduplicated', () => {
        const more = logic.buildIndex([{id:'long',name:'계산기 도구'}, {id:'exact',name:'계산기'}, ...Array.from({length:12},(_,i)=>({id:'x'+i,name:'Firefo'+String.fromCharCode(97+i)}))]);
        assert.deepEqual(ids(logic.ranked(more,'rptksrl','')).slice(0,2), ['exact','long']);
        const guesses = logic.ranked(more,'firefoz','');
        assert.equal(guesses.length, 5);
        assert.equal(new Set(ids(guesses)).size,5);
    });
}


test('file places are an explicit fixed namespace, never arbitrary paths or app commands', () => {
    assert.equal(logic.fileQuery('파일'), null);
    assert.equal(logic.fileQuery('파일 위치'), '');
    assert.equal(logic.fileQuery('ＦＩＬＥＳ： ＤＯＷＮＬＯＡＤＳ'), 'downloads');
    assert.equal(logic.fileQuery('파일: 문서'), '문서');
    assert.equal(logic.fileQuery('설정: 파일'), null);
    assert.equal(logic.filePlaceMatches('').length, 7);
    assert.equal(logic.filePlaceMatches('downloads')[0].id, 'downloads');
    assert.equal(logic.filePlaceMatches('문서')[0].id, 'documents');
    assert.equal(logic.filePlaceMatches('ㄷㅇㄹㄷ')[0].id, 'downloads');
    assert.equal(logic.filePlaceMatches('/etc/passwd').length, 0);
    assert.equal(logic.filePlaceMatches('https://example.com').length, 0);
    assert.equal(logic.filePlaceMatches(null).length, 0);
});

test('input settings search uses installed modules and exact, distinct navigation targets', () => {
    const entries = [
        ['단축키', 'hotkey', 'system-shortcuts', 'kcm_keys'],
        ['키보드', 'keyboard layout', 'keyboard-settings', 'kcm_keyboard'],
        ['마우스', 'pointer speed', 'mouse-settings', 'kcm_mouse'],
        ['터치패드', 'trackpad', 'touchpad-settings', 'kcm_touchpad']
    ];
    const all = {modules: entries.map(row => row[3])};
    const destinations = new Set();
    for (const [ko, en, id, module] of entries) {
        for (const word of [ko, en]) {
            assert.equal(logic.settingMatches(word, {}).some(entry => entry.id === id), false);
            assert.equal(logic.settingMatches(word, {modules: module}).some(entry => entry.id === id), false);
            assert.equal(logic.settingSuggestions(word, {modules: []}).some(entry => entry.id === id), false);
            const found = logic.settingMatches(word, all).find(entry => entry.id === id);
            assert.ok(found, word);
            assert.ok(logic.settingSuggestions(word, {modules:[module]}).some(entry => entry.id === id), word);
            assert.equal(found.page, 'controls');
            assert.equal(logic.settingFocusTarget(found), module);
            assert.equal(found.run, undefined);
            assert.equal(found.command, undefined);
        }
        const key = logic.destinationKey('controls', '', module);
        assert.equal(logic.settingSuggestions(ko, all, [key]).some(entry => entry.id === id), false);
        destinations.add(key);
    }
    assert.equal(destinations.size, 4);
    assert.equal(logic.settingFocusTarget({module:'kcm_keys',focusTarget:'kcm_mouse'}), '');
    assert.equal(logic.settingFocusTarget({module:'arbitrary',focusTarget:'arbitrary'}), '');
    assert.equal(logic.settingFocusTarget({focusTarget:'kcm_keys'}), '');
});

test('accessibility search navigates to existing controls, never changes preferences', () => {
    for (const [query,id,target,section] of [
        ['접근성','accessibility','','behavior'],
        ['고대비','contrast','highContrastToggle','behavior'],
        ['high contrast','contrast','highContrastToggle','behavior'],
        ['투명도 줄이기','transparency','reduceTransparencyToggle','behavior'],
        ['글자 크기','text-size','textScaleSelector','appearance'],
        ['reduced motion','reduce-motion','reducedMotionToggle','behavior'],
        ['움직임 줄이기','reduce-motion','reducedMotionToggle','behavior']]) {
        const direct = logic.accessibilityNavigation(query);
        assert.equal(direct.id,id,query);
        assert.equal(direct.section,section,query);
        assert.equal(logic.settingFocusTarget(direct),target,query);
        assert.equal(logic.settingMatches(query,{})[0].id,id,query);
        assert.equal(direct.command,undefined);
    }
    for (const query of ['움직임','motion','글자','고대비 끄기','settings: 고대비',''])
        assert.equal(logic.accessibilityNavigation(query),null,query);
});

test('trash navigation uses whole normalized aliases only', () => {
    for (const query of ['휴지통','삭제한 파일',' TRASH ','ＲＥＣＹＣＬＥ ＢＩＮ'])
        assert.equal(logic.isTrashQuery(query),true);
    for (const query of ['휴지','휴지통 비우기','trash empty','trash:/','/home/trash','설정: 휴지통',''])
        assert.equal(logic.isTrashQuery(query),false);
});

test('startup apps search only navigates to the opted-in profile setting', () => {
    for (const word of ['자동 시작','시작 프로그램','로그인 앱','startup apps','autostart','login items']) {
        assert.equal(logic.settingMatches(word, {}).some(entry => entry.id === 'startup-apps'), false);
        const row = logic.settingMatches(word, {startupApps:true}).find(entry => entry.id === 'startup-apps');
        assert.ok(row, word);
        assert.equal(logic.settingFocusTarget(row), 'startupAppsToggle');
        assert.equal(row.run, undefined);
        assert.ok(logic.settingSuggestions(word, {startupApps:true}).some(entry => entry.id === 'startup-apps'), word);
    }
});


test('recent file search is explicit, separate from places, and preserves literal queries', () => {
    assert.equal(logic.recentFileQuery('최근 파일: 한글 Ｂｌｅｎｄｅｒ'), '한글 Blender');
    assert.equal(logic.recentFileQuery('ＲＥＣＥＮＴ ＦＩＬＥＳ： a[1].blend'), 'a[1].blend');
    assert.equal(logic.recentFileQuery('최근 파일:'), '');
    for (const input of ['파일: 문서', 'recent files', '설정: 최근 파일', 'blender', ''])
        assert.equal(logic.recentFileQuery(input), null);
    assert.equal(logic.fileQuery('최근 파일: model'), null);
});

test('recent results reject malformed or duplicate rows and nonlocal or unsafe URIs', () => {
    const row = {id: 'a'.repeat(64), name: '한글.blend', folder: '/home/user', canOpen: true};
    assert.equal(logic.validRecentRows([row]), true);
    assert.equal(logic.validRecentRows([]), true);
    for (const rows of [null, [row, row], [{...row, id: '--help'}], [{...row, canOpen: 'true'}],
        [{...row, folder: 'relative'}], [{...row, name: ''}]])
        assert.equal(logic.validRecentRows(rows), false);
    for (const uri of ['file:///home/user/a%20%23.blend', 'file:///home/user'])
        assert.equal(logic.validRecentUri(uri), true);
    for (const uri of ['https://example.org/a', 'file://remote/a', 'file:////remote/a', 'file:///a/../b',
        'file:///a/%2e%2e/b', 'file:///a%00', 'file:///a%ZZ', 'file:///a?x', 'file:///a#x'])
        assert.equal(logic.validRecentUri(uri), false);
});

test('default app search only navigates to the independent session control', () => {
    for (const word of ['기본 앱','연결 프로그램','파일 연결','default apps','file associations','default browser',
            '웹 브라우저','web browser','HTTP','HTTPS','이미지 뷰어','사진 뷰어','image viewer','JPEG','JPG','PNG']) {
        assert.equal(logic.settingMatches(word, {}).some(entry => entry.id === 'default-apps'), false);
        const found = logic.settingMatches(word, {standalone:true}).find(entry => entry.id === 'default-apps');
        assert.ok(found, word);
        assert.equal(logic.settingFocusTarget(found), 'defaultAppsToggle');
        assert.equal(found.page, 'controls');
        assert.equal(found.run, undefined);
        assert.ok(logic.settingSuggestions(word, {standalone:true}).some(entry => entry.id === 'default-apps'), word);
    }
    for (const literal of ['https://example.org', 'file:///home/demo.jpeg', 'my-image.png'])
        assert.ok(!logic.settingSuggestions(literal, {standalone:true}).some(entry => entry.id === 'default-apps'), literal);
});

test('folder path namespace preserves case, Unicode and literal percent characters', () => {
    assert.equal(logic.folderQuery('폴더: ~/Work/Blender #1'), '~/Work/Blender #1');
    assert.equal(logic.folderQuery('FOLDER: /home/me/Assets/%20'), '/home/me/Assets/%20');
    assert.equal(logic.folderQuery('폴더： ~/프로젝트/Ａ'), '~/프로젝트/Ａ');
    assert.equal(logic.folderQuery('폴더: ~/Folder '), '~/Folder ');
    assert.equal(logic.folderQuery('폴더:'), '');
    for (const value of ['파일: ~/Work','settings: folder','~/Work','folder'])
        assert.equal(logic.folderQuery(value),null);
    for (const value of ['~/Work/Blender #1','/home/me/Assets/%20','~/프로젝트/Ａ','~/Folder '])
        assert.ok(logic.validFolderPath(value));
    for (const value of ['', 'relative', '~other/Work','file:///home/me','https://example.com',
        '~/../etc','~/a/../b','~/a\\b','//etc','~/a//b','~/a\u202eb','~/a\nb','~/a\0b','~/'+'a'.repeat(4096)])
        assert.equal(logic.validFolderPath(value),false,value);
});

test('wallpaper is a standalone destination distinct from weather and desktop cards', () => {
    const standalone = {standalone: true};
    for (const query of ['바탕화면', '마시멜로 위치', '배경 그림', '리본 배경']) {
        assert.deepEqual(Array.from(logic.settingMatches(query, standalone), e => e.page), ['wallpaper']);
        assert.deepEqual(Array.from(logic.settingSuggestions(query, standalone), e => e.page), ['wallpaper']);
        assert.equal(logic.settingSuggestions(query, standalone, ['wallpaper//']).length, 0);
        for (const features of [undefined, {}, {standalone: false}]) {
            assert.ok(!logic.settingMatches(query, features).some(e => e.page === 'wallpaper'));
            assert.ok(!logic.settingSuggestions(query, features).some(e => e.page === 'wallpaper'));
        }
    }
    for (const features of [standalone, {standalone: false}]) {
        assert.equal(logic.settingMatches('날씨', features)[0].page, 'weather');
        assert.equal(logic.settingMatches('바탕 화면 카드', features)[0].section, 'widgets');
        assert.equal(logic.settingMatches('', features).filter(e => e.page === 'wallpaper').length,
            features.standalone ? 1 : 0);
    }
});

test('explicit settings browse returns the entire available closed catalog', () => {
    const features={standalone:true,brightness:true,nightLight:true,captureReady:true,modules:[]};
    const all=logic.settingMatches('',features);
    assert.equal(all.length,logic.settingPages.filter(e=>logic.settingAllowed(e,features)).length);
    assert.ok(all.length>25);
    assert.equal(new Set(all.map(e=>e.id)).size,all.length);
    assert.ok(all.some(e=>e.id==='default-apps'));
    assert.ok(all.some(e=>e.id==='night-light'));
    assert.equal(all.some(e=>e.module),false);
    assert.equal(logic.settingMatches(null,features).length,0);
    assert.ok(logic.settingSuggestions('저장 공간',features).length<=2);
});
test('device settings navigate to fixed existing controls and respect availability', () => {
    for(const [query,id,target] of [
        ['저장 공간','home-storage','homeStorageRefresh'],
        ['disk space','home-storage','homeStorageRefresh'],
        ['외부 저장 장치','external-storage','externalStorageRefresh'],
        ['usb drive','external-storage','externalStorageRefresh'],
        ['최근 파일','recent-files','recentFilesToggle'],
        ['기기 정보','device-info','deviceInfoToggle'],
        ['연결 상태 점검','session-diagnostics','standaloneDiagnosticsToggle']
    ]) {
        const found=logic.settingMatches(query,{standalone:true}).find(e=>e.id===id);
        assert.ok(found,query);
        assert.equal(found.page,'controls');
        assert.equal(logic.settingFocusTarget(found),target);
        assert.equal(found.run,undefined);
    }
    assert.equal(logic.settingMatches('연결 상태 점검',{}).some(e=>e.id==='session-diagnostics'),false);
    assert.equal(logic.settingFocusTarget({focusTarget:'externalStorageManager'}),'');
});


// Name-form recovery is deliberately separate from direct text, settings and
// shell commands. A recovered result never changes the strong-app tier.
{
    const index = logic.buildIndex([
        {id:'sys',name:'시스템 설정',categories:['Settings']},
        {id:'chat',name:'카카오톡',categories:['Network']},
        {id:'editor',name:'Visual Studio Code',categories:['Development']},
        {id:'other',name:'Aardvark',keywords:['visual','studio']},
        {id:'hidden',name:'Visual Studio Creator',noDisplay:true},
        {id:'metadata',name:'Unrelated',keywords:['카카오톡','Alpha Beta Gamma']}
    ]);
    const ids = results => Array.from(results, result => result.entry.id);
    test('app names recover omitted separators and mixed Hangul syllables and initials', () => {
        for (const [query,id] of [['시스템설정','sys'],['시스템설','sys'],['시스템-설정','sys'],
            ['카ㅋㅇㅌ','chat'],['카ㅋㅇ','chat'],['카오ㅌ','chat'],
            ['visualstudiocode','editor'],['visual-studio-code','editor']]) {
            const results = logic.ranked(index,query,'');
            assert.equal(results[0]?.entry.id,id,query);
            assert.ok(results[0].tier > 1,query);
        }
        for (const query of ['카ㅋㅌ','카/ㅋㅇ','visual/studio','alphabeta','abg'])
            assert.deepEqual(ids(logic.ranked(index,query,'')),[],query);
    });
    test('three-or-more word app acronyms recover exact initials, not arbitrary subsequences', () => {
        assert.deepEqual(ids(logic.ranked(index,'VSC','')),['editor']);
        assert.deepEqual(ids(logic.ranked(index,'vs','')),[]);
        assert.deepEqual(ids(logic.ranked(index,'vscx','')),[]);
        assert.deepEqual(ids(logic.ranked(index,'vsc','Network')),[]);
        const direct = logic.buildIndex([{id:'exact',name:'VSC'}, {id:'editor',name:'Visual Studio Code'}]);
        assert.deepEqual(ids(logic.ranked(direct,'vsc','')),['exact']);
    });
    test('all search words in the displayed name outrank metadata-only matches within the same tier', () => {
        const results = logic.ranked(index,'studio visual','');
        assert.deepEqual(ids(results),['editor','other']);
        assert.deepEqual(Array.from(results, result => result.tier),[3,3]);
        assert.deepEqual(ids(logic.ranked(index,'studio visual','',false)),['other','editor']);
    });
    test('name-form fallback is opt-out, category-aware, bounded and stable', () => {
        for (const query of ['시스템설정','카ㅋㅇㅌ','visualstudiocode','vsc'])
            assert.deepEqual(ids(logic.ranked(index,query,'',false)),[],query);
        assert.deepEqual(ids(logic.ranked(index,'시스템설정','Network')),[]);
        const more = logic.buildIndex(Array.from({length:8},(_,i) =>
            ({id:'app'+i,name:'Visual Studio Tool '+(7-i),categories:['Development']})));
        const result = logic.ranked(more,'visualstudio','Development');
        assert.deepEqual(ids(result),['app7','app6','app5','app4','app3']);
        assert.equal(new Set(ids(result)).size,5);
    });
}

test('an exact compact app name survives unrelated metadata hits without duplicate results', () => {
    const index = logic.buildIndex([
        {id:'editor',name:'Visual Studio Code',categories:['Development']},
        {id:'other',name:'Aardvark',keywords:['visualstudiocode','visual-studio-code','시스템설정'],categories:['Utility']},
        {id:'org.systemsettings',name:'시스템 설정',keywords:['시스템설정'],categories:['Settings']},
        {id:'hidden',name:'Visual Studio Code',noDisplay:true}
    ]);
    for (const query of ['visualstudiocode','visual-studio-code','ＶＩＳＵＡＬＳＴＵＤＩＯＣＯＤＥ'])
        assert.deepEqual(ids(logic.matches(index,query,'')),['editor','other'],query);
    assert.deepEqual(ids(logic.matches(index,'시스템설정','')),['org.systemsettings','other']);
    assert.deepEqual(ids(logic.matches(index,'visualstudiocode','Utility')),['other']);
    assert.deepEqual(Array.from(logic.ranked(index,'visualstudiocode','',false), result => result.entry.id),['other']);
    assert.ok(logic.ranked(index,'visualstudiocode','')[0].tier > 1, 'do not claim a strong direct app match');
});

test('compact name recovery does not outrank a direct name or turn metadata hits into fuzzy matches', () => {
    const index = logic.buildIndex([
        {id:'exact',name:'VisualStudioCode'},
        {id:'editor',name:'Visual Studio Code'},
        {id:'other',name:'Aardvark',keywords:['visualstudiocode','visualstudio','vsc','visulstudiocode']}
    ]);
    assert.deepEqual(ids(logic.matches(index,'visualstudiocode','')),['exact','other']);
    assert.deepEqual(ids(logic.matches(index,'visualstudio','')),['exact','other']);
    assert.deepEqual(ids(logic.matches(index,'vsc','')),['other']);
    assert.deepEqual(ids(logic.matches(index,'visulstudiocode','')),['other']);
});

test('recent app history compares snapshots and respects the committed and pending privacy choice', () => {
    assert.equal(logic.sameRecentApps(['firefox','kate'], ['firefox','kate']), true);
    assert.equal(logic.sameRecentApps(['firefox','kate'], ['kate','firefox']), false);
    assert.equal(logic.sameRecentApps(['firefox'], ['firefox','kate']), false);
    assert.equal(logic.sameRecentApps(null, []), false);
    assert.equal(logic.recentRecordingAllowed(true, true), true);
    assert.equal(logic.recentRecordingAllowed(true, false), false);
    assert.equal(logic.recentRecordingAllowed(false, true), false);
    assert.equal(logic.recentRecordingAllowed(false, false), false);
    assert.equal(logic.recentRecordingAllowed(undefined, undefined), true);
    assert.deepEqual(Array.from(logic.recordRecentApp(['kate','firefox'], 'firefox')), ['firefox','kate']);
    assert.deepEqual(Array.from(logic.recordRecentApp(['kate'], 'bad/id')), ['kate']);
    assert.equal(logic.recordRecentApp(['a','b','c','d','e','f','g'], 'h').length, 7);
});


test('automatic power mode search only navigates when the setting can be used', () => {
    for (const word of ['자동 전원 모드','배터리 절전','전원 연결','power policy','battery saver']) {
        assert.equal(logic.settingMatches(word, {}).some(row => row.id === 'auto-power'), false);
        const row = logic.settingMatches(word, {autoPower:true}).find(row => row.id === 'auto-power');
        assert.ok(row, word);
        assert.equal(logic.settingFocusTarget(row), 'autoPowerModeToggle');
        assert.equal(row.run, undefined);
        assert.ok(logic.settingSuggestions(word,{autoPower:true}).some(row=>row.id==='auto-power'));
    }
});

test('automatic lock settings are navigation only and require managed standalone support', () => {
    for (const word of ['자동 잠금','화면 잠금','잠금 시간','auto lock','idle lock']) {
        assert.equal(logic.settingMatches(word, {}).some(entry => entry.id === 'auto-lock'), false);
        const row = logic.settingMatches(word, {autoLock:true}).find(entry => entry.id === 'auto-lock');
        assert.ok(row, word);
        assert.equal(logic.settingFocusTarget(row), 'autoLockToggle');
        assert.equal(row.run, undefined);
        assert.ok(logic.settingSuggestions(word, {autoLock:true}).some(entry => entry.id === 'auto-lock'), word);
    }
});

test('screen magnifier search is capability gated and only navigates', () => {
    for (const word of ['화면 확대','돋보기','magnifier','magnification','screen zoom']) {
        assert.equal(logic.settingMatches(word, {}).some(entry => entry.id === 'magnifier'), false);
        const row = logic.settingMatches(word, {magnifier:true}).find(entry => entry.id === 'magnifier');
        assert.ok(row, word);
        assert.equal(logic.settingFocusTarget(row), 'magnifierToggle');
        assert.equal(row.run, undefined);
        assert.ok(logic.settingSuggestions(word, {magnifier:true}).some(entry => entry.id === 'magnifier'), word);
    }
});

test('system time search only navigates to the standalone setting', () => {
    for (const word of ['날짜와 시간','시간대','자동 시간 동기화','date and time','timezone','ntp']) {
        assert.equal(logic.settingMatches(word, {}).some(entry => entry.id === 'system-time'), false);
        const row = logic.settingMatches(word, {standalone:true}).find(entry => entry.id === 'system-time');
        assert.ok(row, word);
        assert.equal(logic.settingFocusTarget(row), 'systemTimeToggle');
        assert.equal(row.run, undefined);
        assert.ok(logic.settingSuggestions(word, {standalone:true}).some(entry => entry.id === 'system-time'), word);
    }
});

test('explicit window search shares the window finder and preserves distinct documents', () => {
    const rows = [
        {id:'1', title:'Scene.blend — Blender', appId:'blender'},
        {id:'2', title:'Other.blend — Blender', appId:'blender'},
        {id:'3', title:'시스템 설정', appId:'settings'},
        {id:'4', title:'Firefox', appId:'firefox'},
        {id:'', title:'invalid'}, null
    ];
    assert.equal(logic.windowQuery('창:'), '');
    assert.equal(logic.windowQuery('WINDOW： Blender'), 'blender');
    assert.equal(logic.windowQuery('창원'), null);
    assert.equal(logic.windowQuery('windows'), null);
    assert.equal(logic.windowQuery('설정: 창'), null);
    assert.deepEqual(ids(logic.windowMatches(rows, '')), ['1','2','3','4']);
    assert.deepEqual(ids(logic.windowMatches(rows, 'blender scene')), ['1']);
    assert.deepEqual(ids(logic.windowMatches(rows, 'ㅅㅅㅌ ㅅㅈ')), ['3']);
    assert.deepEqual(ids(logic.windowMatches(rows, '략ㄷ랱')), ['4']);
    assert.deepEqual(ids(logic.windowMatches(rows, 'no such title')), []);
    assert.equal(logic.windowMatches(rows, 'blender')[0], rows[0]);
    assert.equal(logic.sameWindowTarget(rows[0], {...rows[0], output:'DP-2'}), true);
    assert.equal(logic.sameWindowTarget(rows[0], {...rows[0], title:'changed'}), false);
    assert.equal(logic.sameWindowTarget(rows[0], {...rows[0], appId:'other'}), false);
    assert.equal(logic.sameWindowTarget(rows[0], null), false);
});


test('Korean app names recover a single jamo typo only after ordinary search fails', () => {
    const index = logic.buildIndex([
        {id:'blender',name:'블렌더',categories:['Graphics']},
        {id:'chat',name:'카카오톡',categories:['Network']},
        {id:'sys',name:'시스템 설정',categories:['Settings']},
        {id:'paint',name:'컬러 페인트',categories:['Graphics']},
        {id:'hidden',name:'블랜더',noDisplay:true},
        {id:'metadata',name:'Other',keywords:['블렌더','게산기']},
        {id:'calc',name:'계산기',categories:['Utility']}
    ]);
    for (const [query,id] of [['블랜더','blender'],['카카옹톡','chat'],
            ['카카오토','chat'],['시스탬 설정','sys'],['패인트','paint'],
            ['블랜더'.normalize('NFD'),'blender']]) {
        const results = logic.ranked(index,query,'');
        assert.equal(results[0]?.entry.id,id,query);
        assert.ok(results[0].tier > 1,query);
        assert.equal(new Set(ids(results.map(result => result.entry))).size,results.length);
    }
    assert.deepEqual(ids(logic.matches(index,'게산기','')),['metadata']);
    assert.deepEqual(ids(logic.matches(index,'블랜더','Network')),[]);
    assert.deepEqual(ids(logic.ranked(index,'블랜더','',false).map(result => result.entry)),[]);
    for (const query of ['블렘다','블랜더!','블랜','블랜더 1','블랜더 app','계산키 명령'])
        assert.deepEqual(ids(logic.matches(index,query,'')),[],query);
});

test('Korean typo recovery ranks a whole name before a word and remains bounded', () => {
    const index = logic.buildIndex([
        {id:'word',name:'가나다 도구'},
        {id:'whole',name:'가나다'},
        ...['카','나','다','바','사','아','자'].map((syllable,i) => ({id:'other'+i,name:syllable+'나타'}))
    ]);
    const result = logic.ranked(index,'가나타','');
    assert.equal(result.length,5);
    assert.equal(result[0].entry.id,'whole');
    assert.ok(result.every(row => row.tier > 1));
    assert.equal(new Set(result.map(row => row.entry.id)).size,5);
    const two = logic.buildIndex([{id:'word',name:'가나다 도구'},{id:'whole',name:'가나다'}]);
    assert.deepEqual(ids(logic.matches(two,'가나타','')),['whole','word']);
    const metadataOnly = logic.buildIndex([{id:'other',name:'Other',keywords:['블렌더']}]);
    assert.deepEqual(ids(logic.matches(metadataOnly,'블랜더','')),[]);
});

test('window search skips unused title conversions and caches needed conversions per row', () => {
    const row = {id:'1', title:'Blender 캐릭터 리깅 장면', appId:'blender', icon:'blender'};
    const originalInitials = logic.initials, originalKeyboard = logic.keyboardText;
    let initialCalls = 0, keyboardCalls = [];
    logic.initials = function(value) {
        if (value === row.title.toLowerCase()) initialCalls++;
        return originalInitials(value);
    };
    logic.keyboardText = function(value) { keyboardCalls.push(value); return originalKeyboard(value); };
    try {
        assert.equal(logic.matchesWindow(row,'blender'),true);
        assert.equal(initialCalls,0);
        assert.deepEqual(keyboardCalls,[]);
        assert.equal(logic.matchesWindow(row,'ㅋㄹㅌ ㄹㄱ'),true);
        assert.equal(initialCalls,1);
        assert.equal(keyboardCalls.filter(word => ['blender','캐릭터','리깅','장면'].includes(word)).length,0);
        keyboardCalls = [];
        assert.equal(logic.matchesWindow(row,'zoflrxj flrld'),true);
        for (const word of ['blender','캐릭터','리깅','장면'])
            assert.equal(keyboardCalls.filter(value => value === word).length,1,word);
        assert.equal(logic.matchesWindow(row,'캐릭터리깅'),true);
    } finally { logic.initials = originalInitials; logic.keyboardText = originalKeyboard; }
});


// Check work, not timing: only five candidates from the highest tier can
// appear in a recovery result. Lower tiers must never stop the scan early.
test('keyboard recovery stops after five exact matches and skips obsolete typo work', () => {
    const query = logic.keyboardText('파이어폭스');
    const index = logic.buildIndex(Array.from({length: 100}, (_, i) =>
        ({id: 'app' + i, name: '파이어폭스', categories: ['A']})));
    let reads = 0, typoReads = 0;
    const observed = index.map(record => ({...record,
        get keyboardName() { reads++; return record.keyboardName; },
        get latinWords() { typoReads++; return record.latinWords; }}));
    const result = logic.recoverApps(observed, query, 'A');
    assert.deepEqual(Array.from(result, r => r.entry.id), Array.from(index.slice(0, 5), r => r.entry.id));
    assert.ok(result.every(r => r.tier === 10));
    assert.equal(reads, 5);
    assert.equal(typoReads, 0);
});

test('compact and Korean typo recovery stop only at five highest-tier results', () => {
    for (const [method, query, lower, higher, property, tier] of [
        ['recoverNameForms', 'firefox', 'Fire Fox Tools', 'Fire Fox', 'compactName', 15],
        ['recoverKoreanApps', '블랜더', '블렌더 편집기', '블렌더', 'koreanName', 18]
    ]) {
        const index = logic.buildIndex([
            ...Array.from({length: 8}, (_, i) => ({id: 'low' + i, name: lower})),
            ...Array.from({length: 9}, (_, i) => ({id: 'high' + i, name: higher}))
        ]);
        // Arrange lower tier before higher tier independently of locale.
        const ordered = index.filter(r => r.entry.id.startsWith('low'))
            .concat(index.filter(r => r.entry.id.startsWith('high')));
        let reads = 0;
        const observed = ordered.map(record => ({...record,
            get [property]() { reads++; return record[property]; }}));
        const result = logic[method](observed, query, '');
        assert.deepEqual(Array.from(result, r => r.entry.id),
            Array.from(ordered.slice(8, 13), r => r.entry.id));
        assert.ok(result.every(r => r.tier === tier));
        // Properties can be inspected more than once for a candidate; the
        // last four records must never be visited.
        let late = 0;
        const marked = ordered.map((record, i) => ({...record,
            get [property]() { if (i >= 13) late++; return record[property]; }}));
        logic[method](marked, query, '');
        assert.equal(late, 0);
    }
});

test('keyboard prefixes do not crowd out a later exact layout result', () => {
    const query = logic.keyboardText('파이어폭스');
    const index = logic.buildIndex([
        ...Array.from({length: 12}, (_, i) => ({id: 'prefix' + i, name: '파이어폭스 도구'})),
        {id: 'exact', name: '파이어폭스'}
    ]);
    const ordered = index.filter(r => r.entry.id !== 'exact').concat(index.filter(r => r.entry.id === 'exact'));
    const result = logic.recoverApps(ordered, query, '');
    assert.deepEqual(Array.from(result, r => r.entry.id), ['exact', ...ordered.slice(0, 4).map(r => r.entry.id)]);
    assert.deepEqual(Array.from(result, r => r.tier), [10, 11, 11, 11, 11]);
});

test('calculator rejects non-finite intermediate results even if later operations hide them', () => {
    for (const expression of ['1/(1/0)', '(0/0)^0', '1/(10^400)', '2^(-1/0)', '(1/0)%2', '1/(10^308*10)', '1/(10^308+10^308)'])
        assert.equal(logic.calculate(expression), '', expression);
});

test('window search ranks exact title and app identity before incidental matches, preserving ties', () => {
    const rows = [
        {id:'notes', title:'Notes about Blender', appId:'kate'},
        {id:'prefix', title:'Blender tutorial', appId:'firefox'},
        {id:'scene', title:'Scene.blend', appId:'org.blender.Blender.desktop'},
        {id:'other', title:'Other.blend', appId:'blender'},
        {id:'exact', title:'Blender', appId:'other'},
        {id:'icon', title:'Untitled', appId:'other', icon:'blender'},
        {id:'invalid', title:'Unrelated', appId:'other'}, null
    ];
    assert.deepEqual(ids(logic.windowMatches(rows,'  BLENDER  ')),
        ['exact','scene','other','prefix','notes','icon']);
    assert.deepEqual(ids(logic.windowMatches(rows,'  ')),
        ['notes','prefix','scene','other','exact','icon','invalid']);
    assert.equal(logic.windowMatches(rows,'blender')[1], rows[2]);
    assert.deepEqual(ids(rows.filter(Boolean)), ['notes','prefix','scene','other','exact','icon','invalid']);
});

test('window search ranks literal Hangul title matches before keyboard-layout recovery', () => {
    const rows = [
        {id:'keyboard',title:'Firefox',appId:'firefox'},
        {id:'exact',title:'략ㄷ랱',appId:'notes'},
        {id:'prefix',title:'략ㄷ랱 문서',appId:'editor'},
        {id:'settings',title:'시스템 설정',appId:'settings'}
    ];
    assert.deepEqual(ids(logic.windowMatches(rows,'략ㄷ랱')), ['exact','prefix','keyboard']);
    assert.deepEqual(ids(logic.windowMatches(rows,'ㅅㅅㅌ ㅅㅈ')), ['settings']);
});

test('network address information is discoverable without a Wi-Fi capability', () => {
    for (const query of ['IP 주소', 'ip address', 'IPv6', '유선 연결', '네트워크 정보', '기본 게이트웨이', 'DNS', 'default gateway', 'DNS 서버', '연결 진단', '인터넷 연결 검사', 'connectivity check']) {
        const found = logic.settingMatches(query, {}).find(entry => entry.id === 'network-addresses');
        assert.ok(found, query);
        assert.equal(logic.settingFocusTarget(found), 'networkInfoToggle');
        assert.equal(found.page, 'controls');
    }
});

test('window search quarantines ambiguous IDs independently of query and ordering', () => {
    const a = {id:'a', title:'Blender', appId:'blender'};
    const b = {id:'b', title:'Editor', appId:'editor'};
    const duplicate = {...a, title:'unrelated'};
    for (const rows of [[a,b,duplicate], [duplicate,b,a], [a,b,{id:'a'}], [a,a,b]]) {
        assert.deepEqual(ids(logic.windowMatches(rows,'')), ['b']);
        assert.deepEqual(ids(logic.windowMatches(rows,'blender')), []);
        assert.deepEqual(ids(logic.windowMatches(rows,'editor')), ['b']);
    }
});
test('captured window identity survives row mutation but does not authorize it', () => {
    const row = {id:'a', title:'Blender', appId:'blender', output:'DP-1'};
    const captured = logic.captureWindowTarget(row);
    assert.deepEqual(JSON.parse(JSON.stringify(captured)), {id:'a',title:'Blender',appId:'blender'});
    assert.equal(logic.resolveWindowTarget(captured, [null,row]), row);
    row.output = 'DP-2';
    assert.equal(logic.resolveWindowTarget(captured, [row]), row);
    assert.equal(logic.resolveWindowTarget(captured, [row,{...row}]), null);
    assert.equal(logic.resolveWindowTarget(captured, [row,{id:'a'}]), null);
    assert.equal(logic.resolveWindowTarget(captured, []), null);
    row.title = 'Different project';
    assert.equal(captured.title, 'Blender');
    assert.equal(logic.resolveWindowTarget(captured, [row]), null);
});
test('incomplete window identity never produces an actionable search result', () => {
    const rows = [{id:'a'}, {id:'b',title:'Blender'}, {id:'c',title:42,appId:'blender'}, {id:'d',title:'',appId:''}];
    assert.deepEqual(ids(logic.windowMatches(rows,'')), ['d']);
    assert.equal(logic.sameWindowTarget(rows[0],rows[0]), false);
    assert.equal(logic.captureWindowTarget(rows[0]), null);
    assert.equal(logic.resolveWindowTarget(rows[0],rows), null);
});

test('closed navigation indexes omit unused recovery data but preserve direct ranks', () => {
    for (const [entries, lean] of [[logic.settingPages, logic.settingIndex],
                                   [logic.filePlaces, logic.filePlaceIndex]]) {
        const full = logic.buildIndex(entries);
        const queries = new Set(['', 'missing', 'ㄱㄲ', 'ㄹㅑㄱㄷ래ㅌ', 'ＦＯＮＴ']);
        for (const entry of entries)
            for (const term of [entry.name, ...entry.keywords]) {
                queries.add(term);
                queries.add(term.slice(0, 3));
            }
        assert.ok(lean.every(record => !record.keyboardName && !record.compactName
            && !record.acronym && !record.koreanName && !record.koreanWords.length
            && !record.latinWords.length));
        for (const query of queries) {
            const project = rows => Array.from(rows, row => [row.entry.id, row.tier]);
            assert.deepEqual(project(logic.ranked(lean, query, '', false)),
                             project(logic.ranked(full, query, '', false)), query);
        }
    }
    assert.equal(logic.buildIndex([{id:'k',name:'블렌더'}])[0].keyboardName, 'qmffpsej');
});

test('bounded setting suggestions preserve ranking, features and destination deduplication', () => {
    const queries = new Set(['', '설정: 밝기', 'ㄱ ㄲ', 'ㅅㅅ', '화면', 'ＦＯＮＴ', '없는검색']);
    for (const entry of logic.settingPages)
        for (const term of [entry.name, ...entry.keywords, ...(entry.aliases || [])]) {
            queries.add(term);
            queries.add(term.slice(0, 3));
        }
    const features = Object.fromEntries(logic.settingPages.filter(e => e.feature).map(e => [e.feature,true]));
    features.modules = Array.from(logic.inputSettingModules);
    const full = logic.buildIndex(logic.settingPages);
    // Reference the previous exhaustive predicate and destination pipeline.
    function oldPredicate(entry, query, tier) {
        const terms = [entry.name].concat(entry.keywords).map(logic.normalized);
        if (terms.includes(query)) return true;
        if (logic.isInitialsQuery(query)) {
            const compact = query.replace(/\s+/g, '');
            return compact.length >= 2 && (tier === 4 || (entry.aliases || []).some(
                alias => logic.initials(logic.normalized(alias)).includes(compact)));
        }
        const starts = text => {
            const words = text.split(/[\s\-_.·]+/).filter(Boolean);
            return words.length > 0 && words.every(word => terms.some(term =>
                (' ' + term.replace(/[\s\-_.·]+/g, ' ')).includes(' ' + word)));
        };
        if (query.length >= (/^[\x00-\x7f]*$/.test(query) ? 3 : 2) && starts(query)) return true;
        const keys = logic.keyboardText(query);
        return keys.length >= 3 && starts(keys);
    }
    function key(entry) {
        return logic.destinationKey(entry.page, entry.section, logic.settingFocusTarget(entry));
    }
    function reference(text, available, taken) {
        const query = logic.normalized(text).slice(0,120);
        if (!query || logic.settingQuery(text) !== null) return [];
        const listed = Array.from(taken || []);
        return logic.ranked(full, query, '', false)
            .filter(row => logic.settingAllowed(row.entry, available) && oldPredicate(row.entry, query, row.tier))
            .map(row => row.entry).filter(entry => {
                const destination = key(entry);
                if (listed.includes(destination)) return false;
                listed.push(destination);
                return true;
            }).slice(0,2);
    }
    for (const query of queries)
        for (const available of [{}, features, {brightness:true, standalone:true}]) {
            const first = reference(query, available, []);
            const taken = first.length ? {0:key(first[0]), length:1} : {length:0};
            for (const exclude of [[], taken]) {
                const actual = logic.settingSuggestions(query, available, exclude);
                const expected = reference(query, available, exclude);
                assert.deepEqual(Array.from(actual, e => e.id), Array.from(expected, e => e.id), query);
                for (let i=0;i<actual.length;i++) assert.equal(actual[i], expected[i]);
            }
        }
});

test('settings discover eight existing everyday controls without performing actions', () => {
    const rows = [
        ['screen-recording','recording','화면 녹화','screen recording','screenRecordingToggle'],
        ['clipboard-history','clipboard','클립보드 기록','clipboard history','clipboardCurrent'],
        ['timer-settings','timer','타이머 설정','timer settings','timerCurrent'],
        ['audio-output','audioOutput','소리 출력','audio output','audioOutputPicker'],
        ['audio-input','audioInput','소리 입력','audio input','audioInputPicker'],
        ['app-audio','audioDevices','앱별 음량','app volume','audioDevicesToggle'],
        ['input-test',null,'키보드 테스트','keyboard test','inputCheckToggle'],
        ['keep-awake','keepAwake','화면 켜 두기','keep awake','keepAwakeCurrent']
    ];
    const all = Object.fromEntries(rows.filter(row=>row[1]).map(row=>[row[1],true]));
    for (const [id, feature, ko, en, focus] of rows) {
        for (const query of [ko,en]) {
            const match = logic.settingMatches(query,all).find(row=>row.id===id);
            assert.ok(match,query);
            assert.equal(match.page,'controls');
            assert.equal(logic.settingFocusTarget(match),focus);
            assert.equal(match.run,undefined);
            assert.ok(logic.settingSuggestions(query,all).some(row=>row.id===id),query);
            if (feature) {
                assert.equal(logic.settingMatches(query,{...all,[feature]:false}).some(row=>row.id===id),false);
                assert.equal(logic.settingSuggestions(query,{...all,[feature]:false}).some(row=>row.id===id),false);
            }
        }
    }
});

test('forget one recent app preserves order and other exact IDs', () => {
    const ids=['firefox','org.kde.kate','org.kde.dolphin'];
    assert.deepEqual(Array.from(logic.forgetRecentApp(ids,ids.slice(),'org.kde.kate')),['firefox','org.kde.dolphin']);
    assert.deepEqual(ids,['firefox','org.kde.kate','org.kde.dolphin']);
    assert.deepEqual(Array.from(logic.forgetRecentApp(['a'],['a'],'a')),[]);
    assert.equal(logic.forgetRecentApp(ids,ids.slice(),'Firefox'),ids);
    assert.equal(logic.forgetRecentApp(ids,ids.slice(),'missing'),ids);
    assert.deepEqual(Array.from(logic.recordRecentApp(logic.forgetRecentApp(ids,ids.slice(),'firefox'),'firefox')),ids);
});
test('forget one recent app rejects changed snapshots and malformed targets', () => {
    const ids=['firefox','org.kde.kate'];
    for(const old of [null,[],['org.kde.kate','firefox'],['firefox'],['new',...ids]])
        assert.equal(logic.forgetRecentApp(ids,old,'firefox'),ids);
    for(const bad of [null,undefined,{},'bad/id',''])
        assert.equal(logic.forgetRecentApp(ids,ids.slice(),bad),ids);
    assert.equal(logic.forgetRecentApp(null,[],'a'),null);
});

test('common system setting names find display, storage and quiet controls', () => {
    for (const query of ['해상도', '주사율', '화면 회전', 'resolution', 'refresh rate', 'orientation']) {
        assert.equal(logic.settingMatches(query, {})[0].id, 'display', query);
        assert.ok(logic.settingSuggestions(query, {}).some(entry => entry.id === 'display'), query);
    }
    for (const query of ['저장공간', '디스크 용량', 'storage']) {
        assert.ok(logic.settingMatches(query, {}).some(entry => entry.id === 'home-storage'), query);
    }
    for (const query of ['방해 금지', '알림 일시 중지', 'do not disturb']) {
        const entry = logic.settingMatches(query, {doNotDisturb:true}).find(row => row.id === 'do-not-disturb');
        assert.ok(entry, query);
        assert.equal(logic.settingFocusTarget(entry), 'dndToggle');
        assert.equal(entry.run, undefined);
    }
    assert.equal(logic.settingMatches('방해 금지', {doNotDisturb:true})[0].id, 'do-not-disturb');
});

test('quiet mode exact navigation requires a live control and never guesses a command', () => {
    for (const query of ['방해 금지', '방해금지', 'ＤＮＤ', '알림 끄기', '알림 일시 중지', 'do not disturb', 'silence notifications']) {
        const row = logic.doNotDisturbNavigation(query, {doNotDisturb:true});
        assert.equal(row.id, 'do-not-disturb');
        assert.equal(logic.settingFocusTarget(row), 'dndToggle');
        assert.equal(logic.doNotDisturbNavigation(query, {}), null);
        assert.equal(logic.settingMatches(query, {}).some(entry => entry.id === 'do-not-disturb'), false);
        assert.equal(logic.settingSuggestions(query, {}).some(entry => entry.id === 'do-not-disturb'), false);
    }
    for (const query of ['집중', 'focus', '알림', 'dnd 10', ''])
        assert.equal(logic.doNotDisturbNavigation(query, {doNotDisturb:true}), null);
});

test('ranker narrows direct literal prefixes without losing recovery or category changes', () => {
    const apps = Array.from({length: 5000}, (_, i) => ({
        id: 'app'+i+'.desktop', name: i%37===0 ? 'Blender Render Asset '+i :
            i%9===0 ? '작업 모델링 '+i : 'Utility '+i+' '+['Photo','Editor','System','Music','Archive','Camera','Browser'][i%7],
        genericName: i%13===0 ? 'blender' : 'tool', keywords: [i%17===0 ? 'render' : 'application'],
        categories: [i%2?'Graphics':'Utility']
    }));
    apps.push({id:'firefox.desktop',name:'Firefox',categories:['Utility']},
        {id:'korean.desktop',name:'시스템 설정'},{id:'code',name:'Visual Studio Code'},
        {id:'compact',name:'BlenderRender'},{id:'missingname'});
    const index=logic.buildIndex(apps);
    const queries=['b','bl','ble','blen','blend','blende','blender','blenderx','blender','blende','b',
        'blender render','ㄱ','ㅅㅅㅌ','시스','시스템','시스템 ㅅㅈ','tl tm','firefx','firefox','vsc',
        'visualstudiocode','ＢＬＥＮＤＥＲ','blender-render','blender render asset','utility','u','ut','uti',
        'util','utili','utility','utility1','app','app1','app10','app100','app1000','app10000','',
        'missingname','f','fi','fir','fire','firef','firefo','firefox'];
    const digest=rows=>JSON.stringify(rows.map(x=>[x.entry.id,x.tier]));
    for (const category of ['','Utility','Graphics','Nonexistent']) {
        const rank=logic.createRanker(index);
        for (let round=0;round<3;round++)
            for (const q of queries)
                assert.equal(digest(rank(q,category)),digest(logic.ranked(index,q,category)),q);
    }
    let seed=20261209, q='';
    const random=()=>seed=(Math.imul(seed,1664525)+1013904223)>>>0;
    const rank=logic.createRanker(index);
    for (let i=0;i<800;i++) {
        const category=['','Utility','Graphics'][random()%3], op=random()%5;
        if (op===0) q=q.slice(0,-1);
        else if (op===1) q=queries[random()%queries.length];
        else q+=String.fromCharCode(97+random()%26);
        if (q.length>30) q='';
        assert.equal(digest(rank(q,category)),digest(logic.ranked(index,q,category)),q);
    }
});

test('ranker scans only preceding direct records for a selective growing word', () => {
    const apps=Array.from({length:4096},(_,i)=>({id:'app'+i,name:'Utility '+i}));
    apps.push({id:'blend',name:'Blender'},{id:'render',name:'Render',keywords:['blend']});
    const index=logic.buildIndex(apps);
    const rank=logic.createRanker(index);
    const original=logic.tierOf;
    let calls=0;
    logic.tierOf=(...args)=>{ calls++; return original(...args); };
    try {
        assert.equal(rank('bl','').length,2);
        assert.equal(calls,index.length);
        calls=0;
        assert.equal(rank('blend','').length,2);
        assert.equal(calls,2);
        calls=0;
        assert.equal(rank('blender','').length,1);
        assert.equal(calls,2);
        calls=0;
        assert.equal(rank('ble','').length,2); // backspace: reuse cached bl prefix
        assert.equal(calls,2);
        calls=0;
        assert.equal(rank('blender','').length,1); // existing LRU hit
        assert.equal(calls,0);
    } finally { logic.tierOf=original; }
});


test('catalogue rebuild reuses only unchanged normalized derivatives and current entries', () => {
    const apps = Array.from({length: 300}, (_, i) => ({
        id: 'app'+i, name: '블렌더 '+i, keywords: ['graphics','도구'], categories: ['Graphics']
    }));
    const builder = logic.createIndexBuilder();
    const initial = builder(apps), oldEntry = initial.find(r => r.entry.id === 'app0');
    let calls = 0;
    const original = logic.koreanSpelling;
    logic.koreanSpelling = (...args) => { ++calls; return original(...args); };
    let updated;
    try {
        const next = apps.map((entry, i) => ({...entry, categories: i === 0 ? ['Utility'] : entry.categories}));
        next[1].keywords = ['new keyword'];
        updated = builder(next);
        assert.ok(calls > 0 && calls < 10, String(calls));
        assert.equal(updated.find(r => r.entry.id === 'app0').entry, next[0]);
        assert.equal(oldEntry.entry, apps[0]);
        assert.deepEqual(Array.from(oldEntry.categories), ['Graphics']);
        assert.deepEqual(Array.from(updated.find(r => r.entry.id === 'app0').categories), ['Utility']);
        assert.equal(JSON.stringify(updated), JSON.stringify(logic.buildIndex(next)));
        for (const query of ['','블렌더','ㅂㄹㄷ','qmffpsej','new keyword','graphics'])
            assert.equal(JSON.stringify(logic.ranked(updated,query,'')),
                         JSON.stringify(logic.ranked(logic.buildIndex(next),query,'')));
    } finally { logic.koreanSpelling = original; }
    const smaller = apps.slice(0,255);
    const smallIndex = builder(smaller);
    assert.ok(smallIndex.every(r => r.searchMask === undefined));
    assert.equal(JSON.stringify(builder(apps)), JSON.stringify(logic.buildIndex(apps)));
    const removed = apps.slice(1).concat({id:'app0',name:'new app',categories:['Network']});
    assert.equal(JSON.stringify(builder(removed)), JSON.stringify(logic.buildIndex(removed)));
});

test('ranker restores cached literal prefix candidates after branching edits', () => {
    const apps=Array.from({length:4096},(_,i)=>({id:'app'+i,name:'Utility '+i,categories:['Utility']}));
    apps.push({id:'blend',name:'Blender',categories:['Graphics']},
        {id:'blue',name:'Blue Editor',categories:['Graphics']},
        {id:'render',name:'Render',keywords:['blend'],categories:['Utility']});
    const index=logic.buildIndex(apps), rank=logic.createRanker(index);
    const original=logic.tierOf;
    let calls=0;
    logic.tierOf=(...args)=>{calls++;return original(...args);};
    try {
        assert.equal(rank('bl','').length,3);
        assert.equal(calls,index.length);
        assert.equal(rank('blend','').length,2);
        calls=0;
        assert.equal(rank('bl','').length,3);
        assert.equal(calls,0);
        assert.deepEqual(Array.from(rank('blu',''),x=>x.entry.id),['blue']);
        assert.equal(calls,3,'branch should use all direct candidates of cached bl');
        calls=0;
        assert.equal(rank('blue','').length,1);
        assert.equal(calls,1);
        calls=0;
        assert.equal(rank('blu','Utility').length,0);
        assert.equal(calls,4097,'a different category must not reuse the old prefix');
    } finally { logic.tierOf=original; }
});

test('cached empty direct prefix never removes name-form recovery and is generation-local', () => {
    const apps=Array.from({length:256},(_,i)=>({id:'app'+i,name:'Utility '+i}));
    apps.push({id:'code',name:'Visual Studio Code'},
        {id:'studio',name:'Visual Studio Code X'});
    const index=logic.buildIndex(apps), rank=logic.createRanker(index);
    const original=logic.tierOf;
    let calls=0;
    logic.tierOf=(...args)=>{calls++;return original(...args);};
    try {
        assert.deepEqual(Array.from(rank('vsc',''),x=>[x.entry.id,x.tier]),[['code',17]]);
        rank('utility','');
        calls=0;
        assert.deepEqual(Array.from(rank('vscx',''),x=>[x.entry.id,x.tier]),[['studio',17]]);
        assert.equal(calls,0,'direct miss can be reused, but recovery must still search the full index');
        const updated=logic.buildIndex(apps.concat({id:'new',name:'VSCX'}));
        const fresh=logic.createRanker(updated);
        assert.deepEqual(Array.from(fresh('vscx',''),x=>[x.entry.id,x.tier]),[['new',0]]);
    } finally { logic.tierOf=original; }
});
