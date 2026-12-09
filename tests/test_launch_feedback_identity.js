// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname,"../companion-shell/ScreenShell.qml"),"utf8");

function fixture() {
    const launched=[], notes=[];
    const scope={scene:null, runningIds:[],runningCounts:{},pendingLaunch:null,pendingLaunchAnchor:null,
        launchFeedbackTimeout:10000, launchFeedback:{interval:0,restart(){},stop(){}},
        Artwork:{AppIcons:{entries:Object.create(null),exactEntries:Object.create(null)}},
        pinnedLauncher:{hasPendingProfile:()=>false,launch:entry=>launched.push(entry.id)},
        theme:{styleApps:false,flavour:""},dismissDock(){},showNotice(text){notes.push(text)},
        islandNotice:""};
    scope.scene=scope;
    const names=["appIsRunning","quotedAppName","trackLaunch","cancelLaunchFeedback","settleLaunch","retryLaunch"];
    const functions=names.map(name=>{
        const start=source.indexOf("    function "+name+"(");
        // quotedAppName is deliberately a one-line function.
        if(name==="quotedAppName") return source.slice(start,source.indexOf("\n",start));
        const end=source.indexOf("\n    }",start);
        assert.ok(start>=0 && end>start,name);
        return source.slice(start,end+6);
    });
    const api=new Function("scope","with(scope){"+functions.join("\n")+";return {"+names.join(",")+"};}")(scope);
    return {scope,api,launched,notes};
}
test("feedback keeps exact desktop ID and waits for the corresponding resolved window",()=>{
    const {scope:s,api}=fixture();
    const upper={id:"Editor"},lower={id:"editor"};
    s.Artwork.AppIcons.entries=Object.assign(Object.create(null),{editor:null,upper,lower});
    s.runningCounts={editor:1};
    assert.equal(api.trackLaunch("Editor","Editor"),true);
    assert.equal(s.pendingLaunch.id,"Editor");
    for(const raw of ["EDITOR","LOWER","editor"]) {
        s.runningCounts={[raw]:1};api.settleLaunch();assert.ok(s.pendingLaunch);
    }
    s.runningCounts={UPPER:1};api.settleLaunch();assert.equal(s.pendingLaunch,null);
    s.runningCounts={};s.runningIds=["LOWER"];
    assert.equal(api.appIsRunning("Editor"),false);
    assert.equal(api.appIsRunning("editor"),true);
});
test("unknown raw observations stay exact, and retries never substitute a folded entry",()=>{
    const {scope:s,api,launched}=fixture();
    s.runningCounts={Unknown:1};assert.equal(api.appIsRunning("Unknown"),true);
    assert.equal(api.appIsRunning("unknown"),false);
    s.runningCounts={};
    const upper={id:"Editor"},lower={id:"editor"};
    s.Artwork.AppIcons.entries={editor:lower};
    s.Artwork.AppIcons.exactEntries={Editor:upper,editor:lower};
    api.retryLaunch({id:"Editor",desktopId:"Editor",name:"Editor"});
    assert.deepEqual(launched,["Editor"]);
    api.cancelLaunchFeedback();
    s.Artwork.AppIcons.exactEntries={};
    api.retryLaunch({id:"Editor",desktopId:"Editor",name:"Editor"});
    assert.deepEqual(launched,["Editor"]);
    api.retryLaunch({id:"Editor",desktopId:"Editor",name:"Editor",retry:lower});
    assert.deepEqual(launched,["Editor"]);
});
