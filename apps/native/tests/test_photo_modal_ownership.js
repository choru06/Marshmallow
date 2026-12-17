// Exercise actual QML functions, accepted handler, and modal shortcut bindings.
const assert = require('node:assert/strict');
const {test} = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const qml = fs.readFileSync(path.join(__dirname, '../qml/Photos.qml'), 'utf8');
const source = qml.slice(qml.indexOf('    function zoomOffset('), qml.indexOf('    Connections {'));
const dialog = qml.slice(qml.indexOf('    MallowConfirmDialog {'), qml.indexOf('    onClosing:'));
const accepted = dialog.slice(dialog.indexOf('        onAccepted:') + '        onAccepted:'.length,
    dialog.indexOf('        onRejected:')).trim();
const right = qml.slice(qml.indexOf('sequence: "Right"'), qml.indexOf('sequence: "Ctrl++"'));
const nextAction = /onActivated: ([^\n]+)/.exec(right)[1];
const run = new Function('scenario', `
    const calls = [];
    let cropMode = true, pendingAction = null, zoom = 1;
    const host = {ready:true, busy:false, dirty:true, originalUrl:'before/1', previewUrl:'after/1', index:3,
        endBrightness(){calls.push('end');if(scenario.afterEnd)Object.assign(this,scenario.afterEnd)},
        discardEdits(){calls.push('discard'); this.dirty=false; this.previewUrl='after/discard';
            if(scenario.afterDiscard) Object.assign(this,scenario.afterDiscard)},
        select(index){calls.push(index)}};
    const discardDialog = {visible:false,open(){calls.push('open');this.visible=true}};
    const root = {host, get pendingAction(){return pendingAction}, set pendingAction(v){pendingAction=v},
        get cropMode(){return cropMode}, set cropMode(v){cropMode=v}, navigate: action=>navigate(action)};
    ${source}
    if(typeof confirmNavigation==='function') root.confirmNavigation=confirmNavigation;
    if(typeof navigateToIndex==='function') root.navigateToIndex=navigateToIndex;
    if(scenario.next){${nextAction}} else navigate(()=>calls.push('action'));
    Object.assign(host,scenario.beforeAccept||{});
    function accept(){${accepted}}
    accept();
    if(scenario.twice) accept();
    return {calls,cropMode,pending:!!pendingAction};
`);
const cases = [
    ['same edit',{},['end','open','discard','action'],false],
    ['new edit',{beforeAccept:{previewUrl:'after/2'}},['end','open'],true],
    ['new photo',{beforeAccept:{originalUrl:'before/2'}},['end','open'],true],
    ['already saved',{beforeAccept:{dirty:false}},['end','open'],true],
    ['busy',{beforeAccept:{busy:true}},['end','open'],true],
    ['selection changes during discard',{afterDiscard:{originalUrl:'before/2'}},['end','open','discard'],false],
    ['dirty after discard',{afterDiscard:{dirty:true}},['end','open','discard'],false],
    ['double accept',{twice:true},['end','open','discard','action'],false],
    ['new worker during brightness completion',{afterEnd:{busy:true}},['end'],true],
    ['next action retains its selected target',{next:true,afterDiscard:{index:8}},['end','open','discard',4],false]
];
for (const [name, scenario, calls, cropMode] of cases) {
    test(name, () => assert.deepEqual(run(scenario), {calls,cropMode,pending:false}));
}

const modal = /readonly property bool modalActive: ([^\n]+(?:\n\s+\|\|[^\n]+)?)/.exec(qml)?.[1] || 'false';
const ready = /readonly property bool shortcutReady: ([^\n]+)/.exec(qml)?.[1] || 'true';
const shortcutBlock = qml.slice(qml.indexOf('    Shortcut {'), qml.indexOf('    ColumnLayout {',qml.indexOf('    Shortcut {')));
const bindings = [...shortcutBlock.matchAll(/enabled: ([^\n]+)/g)].map(match=>match[1]);
const sequences = [...shortcutBlock.matchAll(/sequences?: ([^\n]+)/g)].map(match=>match[1]);
const entries = /readonly property var entries: ([^\n]+)/.exec(qml)[1];
const browsing = /readonly property bool browsing: ([^\n]+)/.exec(qml)[1];
const toolsVisible = /PhotosTools \{[\s\S]*?\n\s+visible: ([^\n]+)/.exec(qml)[1];
const enabled = new Function('which','busy','cropMode','compare','showTools',
    '{ready = true, index = 1, photos = [0,1,2]} = {}',`
    const host = {busy,ready,canUndo:true,canRedo:true,index,photos};
    const [folderDialog,openDialog,saveDialog,discardDialog] = [0,1,2,3].map(i=>({visible:i===which}));
    const modalActive = ${modal};
    const entries = ${entries};
    const root = {host,cropMode,compare,showTools,modalActive,shortcutReady:${ready},entries,browsing:${browsing}};
    const tools = {visible:${toolsVisible}};
    return [${bindings.join(',')}];
`);
test('all app shortcuts yield to each modal surface',()=>{
    assert.equal(bindings.length,11);
    for (let modal=0;modal<4;modal++)
        for (const busy of [false,true])
        for (const crop of [false,true])
        for (const compare of [false,true])
        for (const tools of [false,true])
            assert.ok(enabled(modal,busy,crop,compare,tools).every(value=>!value));
    assert.ok(enabled(-1,false,false,false,false).slice(0,-1).every(Boolean));
    assert.equal(enabled(-1,false,true,false,false).at(-1),true);
});

test('arrow shortcuts follow the collection and the visible editor', () => {
    assert.equal(sequences.length, bindings.length);
    function arrows(showTools, state) {
        const values = enabled(-1, false, false, false, showTools, state);
        return ['"Left"', '"Right"'].map(key => values[sequences.indexOf(key)]);
    }
    assert.deepEqual(arrows(false, {photos:[0], index:0}), [false, false]);
    assert.deepEqual(arrows(false, {photos:[0], index:-1, ready:false}), [false, false]);
    assert.deepEqual(arrows(false, {index:0}), [false, true]);
    assert.deepEqual(arrows(false, {index:2}), [true, false]);
    assert.deepEqual(arrows(true, {ready:true}), [false, false]);
    // The user left editing on, but a damaged selection hides the tools.
    assert.deepEqual(arrows(true, {ready:false}), [true, true]);
});
