// SPDX-License-Identifier: MIT
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const Folders = require("./qml_js_loader.js")("FavoriteFolderLogic.js");
const source = fs.readFileSync(path.join(__dirname, "../companion-shell/ScreenShell.qml"), "utf8").replace(/\r\n/g, "\n");
const begin = source.indexOf("    function cancelFilePlace()");
const end = source.indexOf("    BridgeProcess {", begin);
const callbackStart = source.indexOf("        onFinished: result => {", end);
const callbackEnd = source.indexOf("\n        }\n    }", callbackStart);
assert.ok(begin >= 0 && end > begin && callbackStart > end && callbackEnd > callbackStart);
const methods = source.slice(begin, end);
const busyExpression = source.match(/readonly property bool filePlaceBusy: ([^\n]+)/)[1];
const readBusy = new Function("scene", "filePlaceRequest", "with(scene){return " + busyExpression + ";}");
const handler = source.slice(callbackStart + "        onFinished: ".length, callbackEnd + "\n        }".length);

function fixture() {
    const folder = "/mnt/작업 #?%", opened = [], calls = [];
    const scene = {page: "apps", theme: {settingsLoaded: true, favoriteFolders: [folder]},
        filePlacePending: false, filePlaceFavorite: "", filePlaceMessage: "",
        filePlaceGate: {current:null, launching:false, clearing:false}, filePlaceReserved:false,
        closeSheet() { this.page = ""; }};
    const filePlaceRequest = {running: false, accept: true, start(command) {
        calls.push(command); this.running = this.accept; return this.accept;
    }};
    Object.defineProperty(scene, "filePlaceBusy", {get: () => readBusy(scene,filePlaceRequest)});
    const scope = {scene, Folders, theme: scene.theme, filePlaceRequest, qsTr: value => value,
        Quickshell: {shellPath: file => file}, Qt: {openUrlExternally(url) { opened.push(url); return true; }}};
    const context = new Proxy(scope, {has(target,key){return key in target || key in scene;},
        get(target,key){return key in target ? target[key] : scene[key];},
        set(target,key,value){if(key in target)target[key]=value;else scene[key]=value;return true;}});
    Object.assign(scene, new Function("context", "with(context){\n" + methods
        + "\nreturn {cancelFilePlace,hasFavoriteFolder,openFavoriteFolder,openFilePlace, validatePendingFavorite, filePlaceCurrent:typeof filePlaceCurrent === 'function' ? filePlaceCurrent : undefined, releaseFilePlaceBusy:typeof releaseFilePlaceBusy === 'function' ? releaseFilePlaceBusy : undefined, finish:" + handler + "};}")(context));
    function finish(result) {filePlaceRequest.running = false; scene.finish(result);}
    return {scene, folder, opened, calls, filePlaceRequest, finish, uri: "file:///mnt/" + encodeURIComponent("작업 #?%")};
}
test("favorite opens only after the existing canonical-path helper confirms the exact URI", () => {
    const f = fixture();
    assert.equal(f.scene.openFavoriteFolder(f.folder), true);
    assert.deepEqual(f.calls, [["python3","-B","favorite_folders.py","resolve",f.folder]]);
    assert.deepEqual(f.opened, []);
    assert.equal(f.scene.openFavoriteFolder(f.folder), false);
    f.finish({ok:true,value:{uri:f.uri}});
    assert.deepEqual(f.opened, [f.uri]);
    assert.equal(f.scene.page, "");
});
test("unregistered, unloaded and off-page favorite requests never start a helper", () => {
    const f = fixture();
    assert.equal(f.scene.openFavoriteFolder("/tmp/other"), false);
    assert.equal(f.scene.openFavoriteFolder(f.folder+"/"), false);
    f.scene.theme.settingsLoaded = false;
    assert.equal(f.scene.openFavoriteFolder(f.folder), false);
    f.scene.theme.settingsLoaded = true;
    f.scene.page = "controls";
    assert.equal(f.scene.openFavoriteFolder(f.folder), false);
    assert.deepEqual(f.calls, []);
});
test("removal, canceled search and leaving the launcher discard a delayed favorite reply", () => {
    for (const change of [s=>{s.theme.favoriteFolders=[];},s=>s.cancelFilePlace(),s=>{s.page="controls";}]) {
        const f=fixture();assert.equal(f.scene.openFavoriteFolder(f.folder),true);
        change(f.scene); f.finish({ok:true,value:{uri:f.uri}});
        assert.deepEqual(f.opened,[]);
    }
});
test("a failed or mismatched helper result preserves the launcher and can be retried", () => {
    const f=fixture();
    for(const result of [{ok:false},{ok:true,value:{uri:"file:///tmp/other"}},{ok:true,value:{url:f.uri}}]){
        assert.equal(f.scene.openFavoriteFolder(f.folder),true);
        f.finish(result);
        assert.deepEqual(f.opened,[]);
        assert.equal(f.scene.page,"apps");
        assert.ok(f.scene.filePlaceMessage);
    }
    assert.equal(f.scene.openFavoriteFolder(f.folder),true);
    f.finish({ok:true,value:{uri:f.uri}});
    assert.deepEqual(f.opened,[f.uri]);
});
test("failed helper startup releases the favorite request; normal file-place navigation stays independent", () => {
    const f=fixture();
    f.filePlaceRequest.accept=false;
    assert.equal(f.scene.openFavoriteFolder(f.folder),false);
    assert.equal(f.scene.filePlacePending,false);
    assert.equal(f.scene.filePlaceFavorite,"");
    f.filePlaceRequest.accept=true;
    assert.equal(f.scene.openFilePlace("downloads"),true);
    assert.deepEqual(f.calls[1],["python3","-B","bridge.py","file-place","downloads"]);
    f.finish({ok:true,value:{url:"file:///home/user/Downloads"}});
    assert.deepEqual(f.opened,["file:///home/user/Downloads"]);
});

test("removing then restoring a favorite during resolution never revives the old request", () => {
    const f = fixture();
    assert.equal(f.scene.openFavoriteFolder(f.folder), true);
    f.scene.theme.favoriteFolders = [];
    f.scene.validatePendingFavorite();
    f.scene.theme.favoriteFolders = [f.folder];
    f.scene.validatePendingFavorite();
    assert.equal(f.scene.filePlacePending, false);
    assert.equal(f.scene.openFavoriteFolder(f.folder), false, "the previous helper is still draining");
    f.finish({ok:true,value:{uri:f.uri}});
    assert.deepEqual(f.opened, []);
    assert.equal(f.scene.page, "apps");
    assert.equal(f.scene.openFavoriteFolder(f.folder), true);
    f.finish({ok:true,value:{uri:f.uri}});
    assert.deepEqual(f.opened, [f.uri]);
});
test("unrelated favorite list changes preserve the selected folder; unavailable settings invalidate it", () => {
    const f = fixture();
    assert.equal(f.scene.openFavoriteFolder(f.folder), true);
    f.scene.theme.favoriteFolders = ["/tmp/another", f.folder];
    f.scene.validatePendingFavorite();
    assert.equal(f.scene.filePlacePending, true);
    f.scene.theme.settingsLoaded = false;
    f.scene.validatePendingFavorite();
    f.scene.theme.settingsLoaded = true;
    f.scene.validatePendingFavorite();
    f.finish({ok:true,value:{uri:f.uri}});
    assert.deepEqual(f.opened, []);
    assert.equal(f.scene.page, "apps");
});
test("non-favorite requests remain independent of favorite membership changes", () => {
    const f = fixture();
    assert.equal(f.scene.openFilePlace("downloads"), true);
    f.scene.theme.favoriteFolders = [];
    f.scene.validatePendingFavorite();
    f.finish({ok:true,value:{url:"file:///home/user/Downloads"}});
    assert.deepEqual(f.opened, ["file:///home/user/Downloads"]);
});

// QML property notifications are synchronous. Model a one-shot observer at
// each publication boundary without replacing any production request logic.
function onChange(scene, key, callback) {
    let value=scene[key], armed=true;
    Object.defineProperty(scene,key,{get:()=>value,set:next=>{
        if (next===value) return;
        value=next;
        if (armed) { armed=false; callback(next); }
    }});
}

test("a start observer cannot dispatch another request before the first helper starts", () => {
    const f=fixture(); let nested;
    onChange(f.scene,"filePlacePending",()=>{nested=f.scene.openFilePlace("downloads");});
    assert.equal(f.scene.openFavoriteFolder(f.folder),true);
    assert.equal(nested,false);
    assert.deepEqual(f.calls,[["python3","-B","favorite_folders.py","resolve",f.folder]]);
    f.finish({ok:true,value:{uri:f.uri}});
    assert.deepEqual(f.opened,[f.uri]);
});

test("canceling at any start publication boundary prevents helper dispatch", () => {
    for (const key of ["filePlacePending","filePlaceFavorite","filePlaceMessage"]) {
        const f=fixture();
        onChange(f.scene,key,()=>f.scene.cancelFilePlace());
        assert.equal(f.scene.openFavoriteFolder(f.folder),false,key);
        assert.deepEqual(f.calls,[],key);
        assert.equal(f.scene.filePlacePending,false,key);
        assert.equal(f.scene.filePlaceFavorite,"",key);
        assert.equal(f.scene.openFavoriteFolder(f.folder),true,key);
    }
});

test("removal and restoration during initial publication cannot authorize the old favorite", () => {
    const f=fixture();
    onChange(f.scene,"filePlacePending",()=>{
        f.scene.theme.favoriteFolders=[]; f.scene.validatePendingFavorite();
        f.scene.theme.favoriteFolders=[f.folder]; f.scene.validatePendingFavorite();
    });
    assert.equal(f.scene.openFavoriteFolder(f.folder),false);
    assert.deepEqual(f.calls,[]);
    assert.equal(f.scene.openFavoriteFolder(f.folder),true);
});

test("helper running false is not terminal delivery and cannot admit a replacement", () => {
    const f=fixture(); assert.equal(f.scene.openFavoriteFolder(f.folder),true);
    f.filePlaceRequest.running=false;
    assert.equal(f.scene.openFilePlace("downloads"),false);
    f.finish({ok:true,value:{uri:f.uri}});
    assert.deepEqual(f.opened,[f.uri]);
    assert.equal(f.calls.length,1);
});

test("terminal publication retains the original request until dispatch finishes", () => {
    const f=fixture(); assert.equal(f.scene.openFavoriteFolder(f.folder),true);
    let nested;
    onChange(f.scene,"filePlacePending",()=>{nested=f.scene.openFilePlace("downloads");});
    f.finish({ok:true,value:{uri:f.uri}});
    assert.equal(nested,false);
    assert.equal(f.calls.length,1);
    assert.deepEqual(f.opened,[f.uri]);
});

test("cancellation or page change during terminal publication prevents external opening", () => {
    for (const cancel of [s=>s.cancelFilePlace(),s=>{s.page="controls";}]) {
        const f=fixture(); assert.equal(f.scene.openFavoriteFolder(f.folder),true);
        onChange(f.scene,"filePlacePending",()=>cancel(f.scene));
        f.finish({ok:true,value:{uri:f.uri}});
        assert.deepEqual(f.opened,[]);
        f.scene.page="apps";
        assert.equal(f.scene.openFavoriteFolder(f.folder),true);
    }
});

test("favorite removal and restoration during terminal publication cannot resurrect approval", () => {
    const f=fixture(); assert.equal(f.scene.openFavoriteFolder(f.folder),true);
    onChange(f.scene,"filePlaceFavorite",()=>{
        f.scene.theme.favoriteFolders=[]; f.scene.validatePendingFavorite();
        f.scene.theme.favoriteFolders=[f.folder]; f.scene.validatePendingFavorite();
    });
    f.finish({ok:true,value:{uri:f.uri}});
    assert.deepEqual(f.opened,[]);
    assert.equal(f.scene.openFavoriteFolder(f.folder),true);
});

test("cancellation inside helper startup keeps the old response isolated until finished", () => {
    const f=fixture(), start=f.filePlaceRequest.start;
    f.filePlaceRequest.start=function(command){
        const accepted=start.call(this,command);
        f.scene.cancelFilePlace();
        return accepted;
    };
    assert.equal(f.scene.openFavoriteFolder(f.folder),false);
    assert.equal(f.calls.length,1);
    f.filePlaceRequest.start=start;
    f.filePlaceRequest.running=false;
    assert.equal(f.scene.openFilePlace("downloads"),false);
    f.finish({ok:true,value:{uri:f.uri}});
    assert.deepEqual(f.opened,[]);
    assert.equal(f.scene.openFilePlace("downloads"),true);
    f.finish({ok:true,value:{url:"file:///home/user/Downloads"}});
    assert.deepEqual(f.opened,["file:///home/user/Downloads"]);
});

test("standard file-place requests share the same start and terminal ownership", () => {
    const f=fixture();
    onChange(f.scene,"filePlaceMessage",()=>f.scene.cancelFilePlace());
    assert.equal(f.scene.openFilePlace("downloads"),false);
    assert.deepEqual(f.calls,[]);
    assert.equal(f.scene.openFilePlace("downloads"),true);
    let nested;
    onChange(f.scene,"filePlacePending",()=>{nested=f.scene.openFavoriteFolder(f.folder);});
    f.finish({ok:true,value:{url:"file:///home/user/Downloads"}});
    assert.equal(nested,false);
    assert.deepEqual(f.opened,["file:///home/user/Downloads"]);
});

test("launcher busy remains true throughout start and terminal publication", () => {
    const f=fixture(); let starting, finishing;
    onChange(f.scene,"filePlacePending",()=>{starting=f.scene.filePlaceBusy;});
    assert.equal(f.scene.openFavoriteFolder(f.folder),true);
    assert.equal(starting,true);
    f.filePlaceRequest.running=false;
    assert.equal(f.scene.filePlaceBusy,true);
    onChange(f.scene,"filePlacePending",()=>{finishing=f.scene.filePlaceBusy;});
    f.finish({ok:true,value:{uri:f.uri}});
    assert.equal(finishing,true);
    assert.equal(f.scene.filePlaceBusy,false);
});

test("cancelled request remains busy until its terminal response drains", () => {
    const f=fixture(); assert.equal(f.scene.openFavoriteFolder(f.folder),true);
    f.scene.cancelFilePlace();
    f.filePlaceRequest.running=false;
    assert.equal(f.scene.filePlacePending,false);
    assert.equal(f.scene.filePlaceBusy,true);
    f.finish({ok:true,value:{uri:f.uri}});
    assert.deepEqual(f.opened,[]);
    assert.equal(f.scene.filePlaceBusy,false);
});

test("cancellation from reservation notification prevents helper startup", () => {
    const f=fixture(); let observed=false;
    onChange(f.scene,"filePlaceReserved",()=>{observed=true; f.scene.cancelFilePlace();});
    assert.equal(f.scene.openFavoriteFolder(f.folder),false);
    assert.equal(observed,true);
    assert.deepEqual(f.calls,[]);
    assert.equal(f.scene.filePlaceBusy,false);
    assert.equal(f.scene.openFavoriteFolder(f.folder),true);
});

test("reservation release can start a new request without stale state writes", () => {
    const f=fixture(); assert.equal(f.scene.openFavoriteFolder(f.folder),true);
    let nested;
    onChange(f.scene,"filePlaceReserved",()=>{nested=f.scene.openFilePlace("downloads");});
    f.finish({ok:false});
    assert.equal(nested,true);
    assert.equal(f.scene.filePlaceBusy,true);
    assert.equal(f.scene.filePlacePending,true);
    assert.equal(f.scene.filePlaceFavorite,"");
    f.finish({ok:true,value:{url:"file:///home/user/Downloads"}});
    assert.deepEqual(f.opened,["file:///home/user/Downloads"]);
    assert.equal(f.scene.filePlaceBusy,false);
});

test("synchronous terminal delivery cannot release busy before startup unwinds", () => {
    const f=fixture(); let during;
    f.filePlaceRequest.start=function(command){
        f.calls.push(command);
        f.finish({ok:false});
        during=f.scene.filePlaceBusy;
        return true;
    };
    assert.equal(f.scene.openFavoriteFolder(f.folder),true);
    assert.equal(during,true);
    assert.equal(f.scene.filePlaceBusy,false);
    assert.equal(f.scene.filePlacePending,false);
});

test("revocation cannot publish an old warning over a replacement after drain", () => {
    const f=fixture(); assert.equal(f.scene.openFavoriteFolder(f.folder),true);
    let nested;
    onChange(f.scene,"filePlacePending",()=>f.finish({ok:true,value:{uri:f.uri}}));
    onChange(f.scene,"filePlaceReserved",()=>{nested=f.scene.openFilePlace("downloads");});
    f.scene.theme.favoriteFolders=[];
    f.scene.validatePendingFavorite();
    assert.equal(nested,true);
    assert.equal(f.scene.filePlaceMessage,"폴더를 확인하는 중입니다.");
    assert.equal(f.scene.filePlaceBusy,true);
    assert.deepEqual(f.opened,[]);
    f.finish({ok:true,value:{url:"file:///home/user/Downloads"}});
    assert.deepEqual(f.opened,["file:///home/user/Downloads"]);
});
