// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const test = require("node:test");
const context = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, "../companion-shell/standalone/StandaloneLogic.js"), "utf8").replace(/^\.pragma library\s*$/m, ""), context);
const decode = value => JSON.parse(JSON.stringify(context.decode(JSON.stringify(value))));
const base = {version: 1, backend: "hyprland", ok: true, outputs: ["DP-1"], capabilities: ["window-list"]};
const row = {id: "0xabc", appId: "firefox", output: "DP-1", active: true};
test("normalizes counts and active output", () => {
    assert.deepEqual(decode({...base, windows: [row, {...row, id: "0xdef", active: false}]}),
        {appIds: ["firefox"], appCounts: {firefox: 2}, attentionIds: [], activeAppId: "firefox", activeOutput: "DP-1", backend: "hyprland", sessionEpoch: 0, capabilities: ["window-list"], windows: [{...row, title:"firefox", icon:"firefox"}, {...row, id:"0xdef", active:false, title:"firefox", icon:"firefox"}]});
});
test("rejects stale, malformed or incompatible reports", () => {
    for (const v of [{...base, ok: false}, {...base, version: 2}, {...base, windows: [row, row]}, {...base, windows: [{...row, active: 1}]}])
        assert.equal(decode(v), null);
});

// Snapshots from the headless Marshmallow compositor and --interactive daemon.
const nativeSnapshot = {
    version: 1, ok: true, backend: "marshmallow", sessionEpoch: 1, appIdExact: true,
    outputs: ["HEADLESS-1"], windows: [],
    capabilities: ["window-list", "active-window", "output-list", "window-close", "window-minimize",
        "window-maximize", "window-fullscreen", "window-focus", "display-details", "workspace-list", "workspace-focus"],
    displays: [{name: "HEADLESS-1", width: 1280, height: 800, refreshHz: 60, scale: 1, scaleKind: "integer-buffer", transform: "normal"}],
    workspaces: Array.from({length: 9}, (_, i) => ({id: "marshmallow:" + (i + 1), index: i + 1,
        name: String(i + 1), output: null, active: i === 0, focused: i === 0})),
};
const nativeWindow = {id: "marshmallow:1", appId: "Contract.Editor", title: "Contract editor",
    output: "HEADLESS-1", workspace: null, active: true, minimized: false, minimizable: true,
    maximized: false, fullscreen: false};

test("Marshmallow gives every display its own nine workspaces and label", () => {
    const rowsFor = (output, active, focused) => Array.from({length: 9}, (_, i) => ({id: "marshmallow:" + output + ":" + (i + 1),
        index: i + 1, name: String(i + 1), output, active: i + 1 === active, focused: focused && i + 1 === active}));
    const workspaces = [...rowsFor("eDP-1", 2, true), ...rowsFor("HDMI-A-1", 5, false)];
    const windows = [{...nativeWindow, workspaceRef: "marshmallow:eDP-1:2"},
        {...nativeWindow, id: "marshmallow:2", output: "HDMI-A-1", active: false, workspaceRef: "marshmallow:HDMI-A-1:5"}];
    const value = {...nativeSnapshot, outputs: ["eDP-1", "HDMI-A-1"], displays: undefined, windows, workspaces,
        capabilities: nativeSnapshot.capabilities.filter(cap => cap !== "display-details")
            .concat(["window-workspace-membership", "window-move-workspace-ref"])};
    const result = decode(value);
    assert.ok(result);
    assert.equal(result.workspaces.length, 18);
    assert.equal(context.activeWorkspaceLabel(result.workspaces, "eDP-1"), "2");
    assert.equal(context.activeWorkspaceLabel(result.workspaces, "HDMI-A-1"), "5");
    assert.equal(result.windows[1].workspaceRef, "marshmallow:HDMI-A-1:5");
    // A window moves between its own display's workspaces only.
    assert.deepEqual(Array.from(context.workspaceDestinationRows(result.windows[1], result.workspaces, result.capabilities), row => row.id),
        [1, 2, 3, 4, 6, 7, 8, 9].map(n => "marshmallow:HDMI-A-1:" + n));
    assert.equal(context.canMoveToWorkspace(result.windows[1], result.workspaces, "marshmallow:HDMI-A-1:1", result.capabilities), true);
    assert.equal(context.canMoveToWorkspace(result.windows[1], result.workspaces, "marshmallow:eDP-1:1", result.capabilities), false);
    assert.equal(context.canFocusWorkspace(result.workspaces, "marshmallow:HDMI-A-1:1", result.capabilities), true);
    const broken = [
        [...rowsFor("eDP-1", 2, true), ...rowsFor("HDMI-A-1", 5, false).slice(1)],
        [...rowsFor("eDP-1", 2, true), ...rowsFor("HDMI-A-1", 5, true)],
        [...rowsFor("eDP-1", 2, false), ...rowsFor("HDMI-A-1", 5, false)],
        [...rowsFor("eDP-1", 2, true), ...rowsFor("HDMI-A-1", 5, false).map(row => ({...row, active: false}))],
        [...rowsFor("eDP-1", 2, true), ...rowsFor("HDMI-A-1", 5, false).map(row => ({...row, id: row.id.replace("HDMI-A-1", "DP-2")}))],
        [...rowsFor("eDP-1", 2, true).map(row => ({...row, output: null}))],
        [...rowsFor("eDP 1", 2, true)],
    ];
    for (const rows of broken) assert.equal(decode({...value, workspaces: rows}).workspaces, undefined);
    // The plain foreign-toplevel backend cannot tell displays apart.
    assert.equal(decode({version: 1, backend: "ext-toplevel", ok: true, outputs: [], windows: [],
        capabilities: ["window-list", "workspace-list"], workspaces}).workspaces, undefined);
});

test("Marshmallow empty snapshot exposes the nine workspaces and current display", () => {
    const result = decode(nativeSnapshot);
    assert.ok(result);
    assert.deepEqual(result.windows, []);
    assert.deepEqual(result.workspaces, nativeSnapshot.workspaces);
    assert.deepEqual(result.displays, nativeSnapshot.displays);
    assert.equal(context.activeWorkspaceLabel(result.workspaces, "HEADLESS-1"), "1");
    assert.equal(context.canFocusWorkspace(result.workspaces, "marshmallow:2", result.capabilities), true);
    assert.equal(context.canFocusWorkspace(result.workspaces, "marshmallow:1", result.capabilities), false);
});

test("Marshmallow window supports advertised controls without inferring workspace membership", () => {
    const result = decode({...nativeSnapshot, windows: [nativeWindow]});
    assert.ok(result);
    assert.equal(result.activeAppId, "Contract.Editor");
    assert.equal(result.appIdExact, true);
    assert.equal(result.activeOutput, "HEADLESS-1");
    const [win] = result.windows;
    assert.equal(win.title, "Contract editor");
    assert.equal(win.id, "marshmallow:1");
    assert.equal(win.workspaceRef, undefined);
    assert.equal(context.canMoveToWorkspace(win, result.workspaces, "marshmallow:2", result.capabilities), false);
    for (const verb of ["activate", "close", "minimize", "maximize", "fullscreen"])
        assert.equal(context.canWindowAction(win, verb, result.capabilities), true, verb);
    assert.deepEqual(Array.from(context.layoutActions(win, result.capabilities), item => item[0]),
        ["minimize", "maximize", "fullscreen"]);
});

test("Marshmallow window keeps its workspace membership and move target when the daemon joins it", () => {
    const memberCaps = [...nativeSnapshot.capabilities, "window-workspace-membership", "window-move-workspace-ref"];
    const result = decode({...nativeSnapshot, capabilities: memberCaps,
        windows: [{...nativeWindow, workspaceRef: "marshmallow:1"}]});
    assert.ok(result);
    const [win] = result.windows;
    assert.equal(win.workspaceRef, "marshmallow:1");
    assert.equal(context.canMoveToWorkspace(win, result.workspaces, "marshmallow:2", result.capabilities), true);
    assert.equal(context.canMoveToWorkspace(win, result.workspaces, "marshmallow:1", result.capabilities), false);
    assert.deepEqual(Array.from(context.workspaceDestinationRows(win, result.workspaces, result.capabilities), row => row.id),
        ["marshmallow:2", "marshmallow:3", "marshmallow:4", "marshmallow:5", "marshmallow:6", "marshmallow:7", "marshmallow:8", "marshmallow:9"]);
    assert.deepEqual(Array.from(context.workspaceFilterRows(result.windows, "marshmallow:1"), row => row.id), ["marshmallow:1"]);
    assert.equal(context.workspaceLabel(win, result.workspaces), "1");
});

test("Marshmallow membership without a workspace on every window is dropped instead of guessed", () => {
    const memberCaps = [...nativeSnapshot.capabilities, "window-workspace-membership", "window-move-workspace-ref"];
    const result = decode({...nativeSnapshot, capabilities: memberCaps, windows: [nativeWindow]});
    assert.ok(result);
    assert.equal(result.windows[0].workspaceRef, undefined);
    assert.ok(!result.capabilities.includes("window-workspace-membership"));
    assert.ok(!result.capabilities.includes("window-move-workspace-ref"));
    assert.equal(context.canMoveToWorkspace(result.windows[0], result.workspaces, "marshmallow:2", result.capabilities), false);
});

test("Marshmallow window IDs are positive u64 and malformed workspace data only disables workspace actions", () => {
    const record = {...nativeSnapshot, windows: [{...nativeWindow, id: "marshmallow:18446744073709551615"}]};
    const result = decode({...record, workspaces: record.workspaces.slice(1)});
    assert.ok(result);
    assert.equal(result.windows[0].id, "marshmallow:18446744073709551615");
    assert.equal(result.workspaces, undefined);
    assert.ok(!result.capabilities.includes("workspace-focus"));
    for (const id of ["marshmallow:0", "marshmallow:01", "marshmallow:18446744073709551616", "labwc:1", "ext-toplevel:1"])
        assert.equal(decode({...record, windows: [{...nativeWindow, id}]}), null, id);
});
test("urgent windows name the apps that ask for attention", () => {
    const waiting = {...row, id: "0xdef", appId: "chat", active: false, urgent: true};
    const result = decode({...base, windows: [{...row, urgent: true}, waiting, {...waiting, id: "0x123"},
        {...waiting, id: "0x456", appId: "mail", urgent: 1}, {...waiting, id: "0x789", appId: "", urgent: true}]});
    assert.deepEqual(result.attentionIds, ["chat"], "the window in front, a malformed flag and an unnamed app do not ask");
    assert.equal(result.windows[1].urgent, true);
    assert.equal("urgent" in result.windows[3], false);
    assert.deepEqual(decode({...base, windows: [{...waiting, appId: "__proto__"}]}).attentionIds, ["__proto__"]);
    assert.equal(decode({version: 1, backend: "ext-toplevel", ok: true, outputs: [], capabilities: ["window-list"],
        windows: [{id: "ext-toplevel:1", appId: "chat", output: null, active: false, urgent: true}]}), null);
});
test("prototype-like app IDs are ordinary data", () => {
    assert.deepEqual(decode({...base, windows: [{...row, appId: "__proto__"}]}).appCounts, JSON.parse('{"__proto__":1}'));
});

test("cycle app windows prefers the requested output", () => {
    const second = {...row, id:"0xdef", active:false};
    const remote = {...row, id:"0x123", output:"DP-2", active:false};
    assert.equal(context.chooseWindow([row, second, remote], "firefox", "DP-1").id, "0xdef");
    assert.equal(context.chooseWindow([row, second, remote], "firefox", "DP-2").id, "0x123");
    assert.equal(context.chooseWindow([row], "other", "DP-1"), null);
});

test("Niri opaque IDs remain strings and cannot be mixed with Hyprland IDs", () => {
    const v = {...base, backend:"niri", windows:[{...row,id:"niri:18446744073709551615"}]};
    assert.equal(decode(v).windows[0].id,"niri:18446744073709551615");
    assert.equal(decode({...v,windows:[row]}),null);
});

test("device records are separate from compositor snapshots and clear on failure", () => {
    const wifi = {enabled:true,name:"home"};
    const r = {version:1,kind:"device",service:"network",ok:true,value:{wifi}};
    assert.deepEqual(JSON.parse(JSON.stringify(context.decodeDevice(r))),{service:"network",value:{wifi}});
    assert.deepEqual(JSON.parse(JSON.stringify(context.decodeDevice({...r,ok:false}))),{service:"network",value:null});
    assert.equal(context.decodeDevice({...r,value:{wifi:{enabled:1,name:"home"}}}),null);
    assert.deepEqual(JSON.parse(JSON.stringify(context.deviceFields({network:{wifi},bluetooth:null}))),{wifi});
});

test("Wayfire IDs are backend scoped", () => {
 const v={...base,backend:"wayfire",windows:[{...row,id:"wayfire:42"}]};
 assert.equal(decode(v).windows[0].id,"wayfire:42");
 assert.equal(decode({...v,windows:[row]}),null);
});

test("KWin UUIDs and logical geometry map to the largest output overlap", () => {
 const id="kwin:{aabbccdd-1234-1234-1234-1234567890ab}";
 const v={...base,backend:"kwin",windows:[{...row,id,output:null,geometry:{x:900,y:0,width:400,height:200},closeable:true}]};
 const r=decode(v); assert.equal(r.windows[0].id,id);
 assert.equal(context.outputForGeometry(r.windows[0].geometry,[{name:"left",x:0,y:0,width:1000,height:1000},{name:"right",x:1000,y:0,width:1000,height:1000}]),"right");
 assert.equal(decode({...v,windows:[{...row,id:"kwin:bad"}]}),null);
});

test("Labwc window identifiers are not interchangeable with other backends", () => {
 const v={...base,backend:"labwc",windows:[{...row,id:"labwc:42"}]};
 assert.equal(decode(v).windows[0].id,"labwc:42");
 assert.equal(decode({...v,windows:[row]}),null);
 assert.equal(decode({...v,windows:[{...row,id:"labwc:0"}]}),null);
});

test("dock minimizes only one supported active window; multi-window apps still cycle", () => {
 const caps=["window-focus","window-minimize"];
 const a={...row,minimized:false,minimizable:true};
 assert.equal(context.dockAction([a],"firefox","DP-1",caps).verb,"minimize");
 assert.equal(context.dockAction([{...a,minimizable:false}],"firefox","DP-1",caps).verb,"activate");
 assert.equal(context.dockAction([a],"firefox","DP-1",["window-focus"]).verb,"activate");
 assert.equal(context.dockAction([a,{...a,id:"0xdef",active:false}],"firefox","DP-1",caps).row.id,"0xdef");
 assert.equal(context.dockAction([{...a,active:false,minimized:true}],"firefox","DP-1",caps).verb,"activate");
 assert.equal(context.dockAction([row],"firefox","DP-1",caps).verb,"activate");
});

test("only known active fullscreen/maximized windows change output layout", () => {
 const a={...row,maximized:true};
 assert.deepEqual(JSON.parse(JSON.stringify(context.activeWindowState([a],"DP-1"))),{expanded:true,fullscreen:false});
 assert.deepEqual(JSON.parse(JSON.stringify(context.activeWindowState([{...a,fullscreen:true}],"DP-1"))),{expanded:true,fullscreen:true});
 for (const rows of [[{...a,active:false}],[{...a,minimized:true}],[row]])
   assert.equal(context.activeWindowState(rows,"DP-1").expanded,false);
 assert.equal(context.activeWindowState([a],"DP-2").expanded,false);
});

test("layout choices are capability and per-window gated",()=>{
 const a={...row,maximized:false,fullscreen:false,maximizable:true,fullscreenable:true};
 const caps=["window-maximize","window-fullscreen","window-snap-left","window-snap-right"];
 const verbs=(r,c)=>Array.from(context.layoutActions(r,c),x=>x[0]);
 assert.deepEqual(verbs(a,caps),["maximize","fullscreen","snap-left","snap-right"]);
 assert.deepEqual(verbs({...a,maximized:true,fullscreen:true},caps),["unfullscreen"]);
 assert.deepEqual(verbs({...a,maximizable:false},["window-maximize"]),[]);
 assert.deepEqual(verbs(row,["window-maximize","window-fullscreen"]),[]);
 assert.equal(context.actionCapability("__proto__"),"");
});

test("completed compositor gestures map to fixed idempotent shell actions", () => {
    assert.equal(context.gesturePlan("apps").page,"apps");
    assert.equal(context.gesturePlan("windows").page,"windows");
    assert.equal(context.gesturePlan("controls").page,"controls");
    assert.equal(context.gesturePlan("dock").kind,"dock");
    assert.equal(context.gesturePlan("dismiss").kind,"close");
    for (const value of ["toggleApps","close","session","__proto__","apps; exec",null]) assert.equal(context.gesturePlan(value),null);
});

test("restart backoff is bounded and action acknowledgements require exact counts", () => {
 assert.equal(context.nextRestartDelay(1000,1000,30000),2000);
 assert.equal(context.nextRestartDelay(16000,1000,30000),30000);
 assert.equal(context.nextRestartDelay(30000,1000,30000),30000);
 assert.equal(context.actionResult({version:1,ok:true,completed:1},2),null);
 assert.equal(context.actionResult({version:1,ok:true,completed:2},2).ok,true);
 assert.equal(context.actionResult({version:1,ok:false,completed:1,error:"dispatch-failed"},2).message.includes("1/2"),true);
 assert.equal(context.actionResult({version:1,ok:false,completed:3},2),null);
 assert.equal(context.actionResult({version:1,ok:false,completed:0,error:"busy"},1).message.includes("다른 창 작업"),true);
 assert.equal(context.actionResult({version:1,ok:false,completed:0,error:"worker-unavailable"},1).message.includes("창 작업 도구"),true);
});

test("native radio acknowledgements cannot report mismatched state as success",()=>{
 const r={version:1,kind:"device-action",service:"network",ok:true,value:{wifi:{enabled:false,name:""},radioControl:true,radioSetting:false}};
 assert.equal(context.radioResult(r,"wifi","off").ok,true);
 assert.equal(context.radioResult(r,"wifi","on"),null);
 assert.equal(context.radioResult(r,"bluetooth","off"),null);
 assert.equal(context.radioResult({...r,ok:false,error:"blocked"},"wifi","on").ok,false);
 assert.equal(context.radioResult({...r,value:null},"wifi","off"),null);
});

test("saved connection requests validate targets and observed state",()=>{
 assert.equal(context.validDeviceSetting("wifi-connect","Saved profile"),true);
 assert.equal(context.validDeviceSetting("wifi-connect","bad\nname"),false);
 assert.equal(context.validDeviceSetting("bt-connect","--help"),false);
 const r={version:1,kind:"device-action",service:"network",ok:true,value:{wifi:{enabled:true,name:"Saved profile"}}};
 assert.equal(context.radioResult(r,"wifi-connect","Saved profile").ok,true);
 assert.equal(context.radioResult(r,"wifi-connect","Other"),null);
});

test("saved Wi-Fi success carries its target independently of the first adapter", () => {
 const wifi = {enabled:true,name:"First WiFi",state:"connected"};
 const ack = {version:1,kind:"device-action",service:"network",ok:true,error:"",
              confirmedProfile:"Saved WiFi",value:{wifi}};
 const result = context.radioResult(ack,"wifi-connect","Saved WiFi");
 assert.ok(result?.ok);
 assert.deepEqual({...result.value},{wifi});
 assert.equal(context.radioResult({...ack,value:{wifi:{...wifi,enabled:false}}},"wifi-connect","Saved WiFi"),null);
});

test("a wrong explicit saved Wi-Fi confirmation cannot fall back to the displayed name", () => {
 const ack = {version:1,kind:"device-action",service:"network",ok:true,error:"",
              value:{wifi:{enabled:true,name:"Saved WiFi",state:"connected"}}};
 for (const confirmedProfile of ["Other",null,{},false])
  assert.equal(context.radioResult({...ack,confirmedProfile},"wifi-connect","Saved WiFi"),null);
});

test("native saved Wi-Fi success refreshes a loaded profile list after releasing the mutation", () => {
 const source = fs.readFileSync(path.join(__dirname,"../companion-shell/ScreenShell.qml"),"utf8");
 const start = source.indexOf("    function finishRadioSlot(");
 const end = source.indexOf("\n    }",start);
 assert.ok(start >= 0 && end > start);
 const actions = [];
 const scope = {nativeRadioTokens:{"wifi-connect":1},device:{wifiList:[{name:"Saved WiFi",active:false}]},
                deviceState:{finishMutation:() => actions.push("finish")},nextAction:() => {},
                Qt:{callLater:(fn,...args) => fn(...args)},runAction:(verb) => actions.push(verb)};
 const finish = new Function("scope","with(scope){"+source.slice(start,end+6)+";return finishRadioSlot;}")(scope);
 finish("wifi-connect",{ok:true,value:{wifi:{enabled:true,name:"First WiFi"}}});
 assert.deepEqual(actions,["finish","wifi-list"]);
});

test("secured Wi-Fi passwords follow WPA passphrase rules",()=>{
 for (const [password, problem] of [["", "empty"], ["1234567", "short"], ["12345678", ""], ["x".repeat(63), ""],
        ["x".repeat(64), "long"], ["0123456789abcdef".repeat(4), ""], ["tab\there!", "invalid"], ["줄\u0085바꿈문자", "invalid"],
        ["가나", "short"], ["비밀번호", ""], ["비밀번호여덟", ""], ["가".repeat(21), ""], ["가".repeat(22), "long"], [null, "empty"]])
  assert.equal(context.wifiPasswordProblem(password), problem, JSON.stringify(password));
 assert.equal(context.validWifiPassword("12345678"), true);
 assert.equal(context.validWifiPassword("1234567"), false);
});

test("secured Wi-Fi joins name a scanned network and never carry the password back",()=>{
 assert.deepEqual(JSON.parse(JSON.stringify(context.wifiJoinSetting({name:"Home",bssid:"aa:bb:cc:dd:ee:0f",signal:70}))), {name:"Home",bssid:"AA:BB:CC:DD:EE:0F"});
 for (const row of [null, {name:"",bssid:"AA:BB:CC:DD:EE:0F"}, {name:"Home",bssid:"--help"}, {name:"bad\nname",bssid:"AA:BB:CC:DD:EE:0F"},
        {name:"가".repeat(11),bssid:"AA:BB:CC:DD:EE:0F"}])
  assert.equal(context.wifiJoinSetting(row), null);
 const setting = {name:"Home",bssid:"AA:BB:CC:DD:EE:0F"};
 assert.equal(context.validDeviceSetting("wifi-join-secure", setting), true);
 assert.equal(context.validDeviceSetting("wifi-join-secure", {...setting, password:"12345678"}), false, "the pending setting holds no password");
 assert.equal(context.validDeviceSetting("wifi-join-secure", {...setting, bssid:"aa:bb:cc:dd:ee:0f"}), false);
 assert.equal(context.radioService("wifi-join-secure"), "network");
 const joined = {version:1,kind:"device-action",service:"network",ok:true,error:"",value:{wifi:{enabled:true,name:"Home"},joinControl:true}};
 assert.equal(context.radioResult(joined,"wifi-join-secure",setting).ok,true);
 assert.equal(context.radioResult({...joined,value:{wifi:{enabled:true,name:"Other"}}},"wifi-join-secure",setting),null, "success needs the joined name");
 const failed = {...joined, ok:false, value:{wifi:{enabled:true,name:""}}};
 for (const [error, text] of [["wrong-password","암호가 맞지 않습니다"],["unsupported-security","아직 지원하지 않습니다"],
        ["timeout","시간이 초과"],["cleanup-failed","지우지 못했습니다"],["profile-exists","이미 저장된"],["target-unavailable","다시 검색"]]) {
  const result = context.radioResult({...failed,error:error},"wifi-join-secure",setting);
  assert.equal(result.ok,false);
  assert.equal(result.error,error);
  assert.ok(result.message.includes(text), result.message);
 }
 const unknown = context.radioResult({...failed,error:"surprise"},"wifi-join-secure",setting);
 assert.equal(unknown.error,"failed");
 assert.equal(unknown.message,"Wi-Fi에 연결하지 못했습니다.");
 assert.equal(context.radioResult({...failed,error:"target-unavailable"},"wifi-connect","Home").message,"저장된 연결 대상을 찾을 수 없습니다.", "saved-profile wording is unchanged");
});

test("hidden Wi-Fi joins name an SSID and a security choice, never a password",()=>{
 for (const [name, problem] of [["", "empty"], [null, "empty"], ["Lab", ""], [" Lab ", ""], ["가".repeat(10), ""],
        ["가".repeat(11), "long"], ["x".repeat(32), ""], ["x".repeat(33), "long"], ["bad\nname", "invalid"], ["줄\u0085바꿈", "invalid"]])
  assert.equal(context.hiddenWifiNameProblem(name), problem, JSON.stringify(name));
 assert.deepEqual(JSON.parse(JSON.stringify(context.hiddenWifiSetting("Lab","wpa3"))), {name:"Lab",security:"wpa3"});
 for (const security of ["personal","wpa3","open"]) assert.ok(context.hiddenWifiSetting("Lab",security));
 for (const security of ["wep","enterprise","",undefined]) assert.equal(context.hiddenWifiSetting("Lab",security), null);
 const setting = {name:"Lab",security:"personal"};
 assert.equal(context.validDeviceSetting("wifi-join-hidden", setting), true);
 assert.equal(context.validDeviceSetting("wifi-join-hidden", {...setting, password:"12345678"}), false, "the pending setting holds no password");
 assert.equal(context.validDeviceSetting("wifi-join-hidden", {...setting, bssid:"AA:BB:CC:DD:EE:0F"}), false);
 assert.equal(context.validDeviceSetting("wifi-join-hidden", null), false);
 assert.equal(context.radioService("wifi-join-hidden"), "network");
 const joined = {version:1,kind:"device-action",service:"network",ok:true,error:"",value:{wifi:{enabled:true,name:"Lab"},hiddenJoinControl:true}};
 assert.equal(context.radioResult(joined,"wifi-join-hidden",setting).ok,true);
 assert.equal(context.radioResult({...joined,value:{wifi:{enabled:true,name:"Other"}}},"wifi-join-hidden",setting),null, "success needs the joined name");
 const failed = {...joined, ok:false, value:{wifi:{enabled:true,name:""}}};
 for (const [error, text] of [["not-found","이 이름의 네트워크를 찾지 못했습니다"],["wrong-password","암호가 맞지 않습니다"],
        ["timeout","시간이 초과"],["unsupported-security","802.1X"],["security-mismatch","보안 방식을 확인"],
        ["profile-exists","저장된 네트워크 목록"],["no-device","Wi-Fi 장치"],["ambiguous-device","여러 개"],["cleanup-failed","지우지 못했습니다"]]) {
  const result = context.radioResult({...failed,error:error},"wifi-join-hidden",setting);
  assert.equal(result.ok,false);
  assert.equal(result.error,error);
  assert.ok(result.message.includes(text), error + ": " + result.message);
 }
 assert.equal(context.radioResult({...failed,error:"surprise"},"wifi-join-hidden",setting).message,"Wi-Fi에 연결하지 못했습니다.");
 assert.ok(context.radioResult({...failed,error:"not-found"},"wifi-join-secure",{name:"Home",bssid:"AA:BB:CC:DD:EE:0F"}).message.includes("다시 검색"),
  "a scanned network that vanished keeps scan wording");
});

test("power profiles use advertised supported values",()=>{
 const r={version:1,kind:"device-action",service:"power-profiles",ok:true,value:{powerProfile:"balanced",powerProfiles:["balanced","power-saver"],profileControl:true}};
 assert.equal(context.radioResult(r,"power-profile","balanced").ok,true);
 assert.equal(context.radioResult(r,"power-profile","performance"),null);
 assert.equal(context.validDeviceSetting("power-profile","arbitrary"),false);
});

test("standard foreign toplevel list is strictly read-only", () => {
    const w = {id:"ext-toplevel:42",appId:"firefox",output:null,active:false};
    const v = {...base,backend:"ext-toplevel",outputs:[],windows:[w]};
    const result = decode(v);
    assert.equal(result.windows[0].id,"ext-toplevel:42");
    assert.equal(result.activeAppId,"");
    assert.equal(context.dockAction(result.windows,"firefox","",result.capabilities),null);
    assert.equal(context.canWindowAction(w,"close",result.capabilities),false);
    for (const patch of [{active:true},{output:"DP-1"},{workspace:1},{fullscreen:true},{id:"0xabc"},{id:"ext-toplevel:0"}])
        assert.equal(decode({...v,windows:[{...w,...patch}]}),null);
    assert.equal(decode({...v,capabilities:["window-list","window-focus"]}),null);
    assert.equal(decode({...v,outputs:["DP-1"]}),null);
});

test("malformed known device records clear only that service", () => {
    const wifi = {enabled:true,name:"home"};
    const power = {battery:{present:true,plugged:false,percent:50}};
    const state = {network:{wifi},power};
    const plain = x => JSON.parse(JSON.stringify(x));
    const invalid = {version:1,kind:"device",service:"network",ok:true,value:{wifi:{enabled:1,name:"home"}}};
    assert.deepEqual(plain(context.updateDeviceRecords(state,invalid)),{network:null,power});
    assert.deepEqual(plain(context.updateDeviceRecords(state,{...invalid,service:"unknown"})),state);
    assert.deepEqual(plain(context.updateDeviceRecords(state,{...invalid,value:{wifi}})),state);
    const bt = {address:"AA:BB:CC:DD:EE:FF",name:"headset",connected:true};
    const duplicate = {version:1,kind:"device",service:"bluetooth",ok:true,
        value:{bluetooth:{enabled:true},btDevices:[bt,{...bt,address:bt.address.toLowerCase()}]}};
    assert.equal(context.decodeDevice(duplicate),null);
});


test("optional Bluetooth battery readings never invalidate a paired device or show a disconnected reading", () => {
    const cases = [{"connected":true,"level":0,"expected":0},{"connected":true,"level":100,"expected":100},{"connected":true,"level":61,"expected":61},{"connected":false,"level":61,"expected":null},{"connected":true,"level":101,"expected":null},{"connected":true,"level":-1,"expected":null},{"connected":true,"level":1.5,"expected":null},{"connected":true,"level":"61","expected":null},{"connected":true,"level":null,"expected":null},{"connected":true,"expected":null}];
    for (const entry of cases) {
        const row = {address: "AA:BB:CC:DD:EE:FF", name: "headset", connected: entry.connected};
        if ("level" in entry) row.batteryPercent = entry.level;
        const record = {version:1,kind:"device",service:"bluetooth",ok:true,
            value:{bluetooth:{enabled:true},btDevices:[row]}};
        const result = context.decodeDevice(record).value.btDevices[0];
        assert.equal(result.address, row.address);
        assert.equal(result.connected, row.connected);
        assert.equal(context.bluetoothBatteryPercent(row), entry.expected);
        assert.equal(result.batteryPercent ?? null, entry.expected);
        if (entry.expected === null) assert.equal("batteryPercent" in result, false);
    }
});

test("connection epochs are bounded integers and preserved in decoded snapshots", () => {
    assert.equal(decode({...base,windows:[row],sessionEpoch:1}).sessionEpoch,1);
    assert.equal(decode({...base,windows:[row]}).sessionEpoch,0);
    for (const epoch of [0,-1,1.5,2147483648,"1",null])
        assert.equal(decode({...base,windows:[row],sessionEpoch:epoch}),null);
});


test("numbered workspace targets are strict and capability gated", () => {
    const moved = decode({...base,windows:[{...row,workspace:2}]}).windows[0];
    assert.equal(moved.workspace,2);
    const caps = ["window-move-workspace"];
    assert.equal(context.canMoveWorkspace(moved,3,caps),true);
    assert.equal(context.canMoveWorkspace(moved,2,caps),false);
    assert.equal(context.canMoveWorkspace(moved,3,[]),false);
    assert.equal(context.workspaceTarget("9999"),9999);
    for (const bad of ["0","10000","-1","01","1.5","2;exec"," 1",null]) assert.equal(context.workspaceTarget(bad),null);
    assert.equal(decode({...base,backend:"niri",windows:[{...row,id:"niri:1",workspace:18446744073709551615}]}).windows[0].workspace,undefined);
});


test("workspace list isolates malformed optional data and preserves opaque IDs",()=>{
    const ws={id:"niri:18446744073709551615",index:1,name:"work",output:"DP-1",active:true,focused:true};
    const record={...base,backend:"niri",windows:[{...row,id:"niri:1",workspaceRef:ws.id}],capabilities:["window-list","workspace-list","workspace-focus"],workspaces:[ws]};
    assert.equal(decode(record).workspaces[0].id,ws.id);
    assert.equal(decode(record).windows[0].workspaceRef,ws.id);
    assert.equal(context.canFocusWorkspace([ws],ws.id,record.capabilities),false);
    for(const workspaces of [[ws,ws],[{...ws,id:"niri:18446744073709551616"}],[{...ws,active:false}]]) {
        const result=decode({...record,workspaces});
        assert.equal(result.workspaces,undefined); assert.deepEqual(result.capabilities,["window-list"]);
        assert.equal(result.windows.length,1);
    }
});


test("existing workspace move requires explicit distinct live target",()=>{
    const row={workspaceRef:"niri:1"};
    const rows=[{id:"niri:1"},{id:"niri:18446744073709551615"}];
    const caps=["window-move-workspace-ref"];
    assert.equal(context.canMoveToWorkspace(row,rows,rows[1].id,caps),true);
    assert.equal(context.canMoveToWorkspace(row,rows,rows[0].id,caps),false);
    assert.equal(context.canMoveToWorkspace(row,rows,"niri:2",caps),false);
    assert.equal(context.canMoveToWorkspace(row,rows,rows[1].id,[]),false);
});


test("workspace filter does not infer unknown membership or mutate the global list",()=>{
    const rows=[{id:"1",workspaceRef:"niri:1"},{id:"2",workspaceRef:"niri:2"},{id:"3"}];
    assert.equal(context.workspaceFilterRows(rows,"").length,3);
    assert.equal(context.workspaceFilterRows(rows,"niri:1")[0].id,"1");
    assert.equal(context.workspaceFilterRows(rows,"niri:3").length,0);
    assert.equal(context.workspaceLabel(rows[0],[{id:"niri:1",name:"work",index:1}]),"work");
    assert.equal(context.workspaceLabel(rows[2],[]),"");
});


test("structured decode matches JSON decode and exposes specific diagnostics",()=>{
    const record={...base,windows:[row]};
    assert.deepEqual(JSON.parse(JSON.stringify(context.decodeValue(record))),decode(record));
    assert.equal(context.decodeValue(null),null);
    assert.match(context.connectionFailure("window-protocol-unavailable"),/권한/);
    assert.match(context.connectionFailure("disconnected"),/연결/);
});


test("display details are optional, bounded, and omit invalid or private fields",()=>{
    const rowDisplay={name:"DP-1",width:2560,height:1440,refreshHz:119.88,scale:1.5,transform:"normal",serial:"private"};
    const record={...base,windows:[row],capabilities:["window-list","display-details"],displays:[rowDisplay]};
    const result=decode(record);assert.equal(result.displays[0].refreshHz,119.88);assert.equal(result.displays[0].serial,undefined);
    for(const displays of [[rowDisplay,rowDisplay],[{...rowDisplay,width:0}],[{...rowDisplay,name:"DP-2"}],[{...rowDisplay,scale:"1"}]]) {
        const invalid=decode({...record,displays});assert.equal(invalid.displays,undefined);assert.deepEqual(invalid.capabilities,["window-list"]);
    }
});


test("Wayland output buffer scale is explicitly distinguished from fractional UI scale",()=>{
    const display={name:"DP-1",width:2560,height:1440,scale:2,refreshHz:119.88,transform:"90",scaleKind:"integer-buffer"};
    for(const backend of ["kwin","labwc"]) {
        const record={...base,backend,windows:[],capabilities:["window-list","display-details"],displays:[display]};
        assert.equal(decode(record).displays[0].scaleKind,"integer-buffer");
        assert.equal(decode({...record,displays:[{...display,scale:1.5}]}).displays,undefined);
    }
});


test("standalone display feed remains separate and topology wins over stale native rows",()=>{
    const standard={name:"DP-1",width:1920,height:1080,refreshHz:60,scale:2,transform:"normal",scaleKind:"integer-buffer"};
    const native={name:"DP-1",width:1920,height:1080,refreshHz:60.01,scale:1.25,transform:"normal"};
    const service={version:1,kind:"display",ok:true,displays:[standard]};
    assert.equal(context.decodeDisplayService(service)[0].scaleKind,"integer-buffer");
    assert.equal(context.decodeDisplayService({...service,ok:false}),null);
    assert.equal(context.decodeDisplayService({...service,displays:[{...standard,scale:1.5}]}),null);
    assert.equal(context.mergeDisplayRows([native],[standard])[0].scale,1.25);
    assert.equal(context.mergeDisplayRows([{...standard,scale:1}],[standard])[0].scale,2);
    assert.equal(context.mergeDisplayRows([{...native,width:2560}],[standard])[0].scale,2);
    assert.equal(context.mergeDisplayRows([native],[]).length,0);
    assert.equal(context.mergeDisplayRows([native],null)[0].scale,1.25);
});


test("flat auxiliary rows compare by ordered values, not JS object identity",()=>{
    const a=[{id:"niri:1",name:"one",active:true},{id:"niri:2",name:"two",active:false}];
    assert.equal(context.sameRows(a,[{active:true,name:"one",id:"niri:1"},{...a[1]}]),true);
    assert.equal(context.sameRows(a,[a[1],a[0]]),false);
    assert.equal(context.sameRows(a,[{...a[0],active:false},a[1]]),false);
    assert.equal(context.sameRows(a,[{...a[0],extra:0},a[1]]),false);
    assert.equal(context.sameRows(a,[]),false);
});


test("display topology preview preserves negative positions, orientation and aspect",()=>{
    const rows=context.screenLayout([{name:"right",x:0,y:0,width:1920,height:1080},{name:"left",x:-1080,y:-100,width:1080,height:1920},{name:"bad",x:0,y:0,width:0,height:1}]);
    assert.equal(rows.length,2);assert.equal(rows[0].name,"left");
    const p=context.layoutPreview(rows,300,150,12);
    assert.ok(p[0].x<p[1].x && p[0].y<p[1].y);
    assert.ok(Math.abs(p[0].width/p[0].height-1080/1920)<1e-9);
    assert.ok(p.every(r=>r.x>=0 && r.y>=0 && r.x+r.width<=300.000001 && r.y+r.height<=150.000001));
    assert.equal(context.layoutPreview(rows,10,10,12).length,0);
});


test("diagnostics only renders known observation fields and never service identities",()=>{
    const v={schema:1,backend:"niri",waylandSocket:true,pipewireSocket:true,managedSession:"ready",
        services:{portal:"running",fcitx5:"not-running",screensaver:"unknown"},
        portalVersions:{ScreenCast:5,Screenshot:2,FileChooser:3,GlobalShortcuts:null},
        imeEnvironment:{GTK_IM_MODULE:"fcitx",QT_IM_MODULE:"unset",XMODIFIERS:"other"},
        tools:{swaylock:true,grim:true,slurp:false,spectacle:false},private:"/home/user"};
    const rows=context.diagnosticRows(v);assert.equal(rows.length,18);
    assert.ok(!JSON.stringify(rows).includes("/home/user"));
    assert.equal(context.diagnosticRows({...v,managedSession:"__proto__"}),null);
    assert.equal(context.diagnosticRows({...v,managedSession:{toString:null}}),null);
    assert.equal(context.diagnosticRows({...v,services:{...v.services,portal:{toString:null}}}),null);
    assert.equal(context.diagnosticRows({...v,portalVersions:{...v.portalVersions,ScreenCast:"5"}}),null);
    assert.equal(context.diagnosticRows({...v,imeEnvironment:{...v.imeEnvironment,QT_IM_MODULE:"secret"}}),null);
    const night=context.diagnosticRows({...v,tools:{...v.tools,hyprsunset:true,gammastep:false}});
    assert.equal(night.length,20);
    assert.deepEqual(JSON.parse(JSON.stringify(night.slice(-2))),[{label:"야간 모드 · hyprsunset",value:"설치됨"},{label:"야간 모드 · gammastep",value:"없음"}]);
    assert.equal(context.diagnosticRows({...v,tools:{...v.tools,wlsunset:"yes"}}),null);
    const print=context.diagnosticRows({...v,tools:{...v.tools,lpstat:false,cancel:false}});
    assert.deepEqual(JSON.parse(JSON.stringify(print.slice(-2))),[{label:"인쇄 · lpstat",value:"없음 · 프린터 항목 숨김"},
        {label:"인쇄 · cancel",value:"없음 · 작업 취소 불가"}]);
    assert.equal(context.diagnosticRows({...v,tools:{...v.tools,lpstat:true}}).at(-1).value,"설치됨");
    assert.equal(context.diagnosticRows({...v,tools:{...v.tools,cancel:1}}),null);
    const privacy={microphone:"pipewire",camera:"unavailable",screen:"pipewire",undetected:["direct-camera","screencopy"]};
    const watched=context.diagnosticRows({...v,privacyIndicators:privacy});
    assert.equal(watched.length,22);
    assert.deepEqual(JSON.parse(JSON.stringify(watched.slice(-4).map(row=>row.value))),
        ["PipeWire로 확인","확인할 수 없음","PipeWire로 확인","PipeWire를 거치지 않는 카메라·화면 캡처"]);
    for (const bad of [null,"pipewire",{...privacy,camera:"maybe"},{...privacy,screen:{toString:null}},{...privacy,microphone:"__proto__"}])
        assert.equal(context.diagnosticRows({...v,privacyIndicators:bad}),null);
});


test("Fcitx optional observation rejects unknown selection, duplicate and unsafe IDs",()=>{
    const input={current:"hangul",configured:["keyboard-us","hangul"]};
    assert.equal(context.decodeInputMethods(input).current,"hangul");
    for (const bad of [{...input,current:"unknown"},{...input,configured:["hangul","hangul"]},{...input,configured:["<b>hangul</b>"]},{...input,current:2}]) assert.equal(context.decodeInputMethods(bad),null);
    assert.equal(context.decodeInputMethods({current:null,configured:[]}).configured.length,0);
});

test("current window identity is exact and never promoted from a filtered subset", () => {
    const a = {id:"a",appId:"firefox",active:true};
    const b = {id:"b",appId:"firefox",active:false};
    assert.equal(context.currentWindowId([a,b],"","firefox"),"a");
    assert.equal(context.currentWindowId([{...a,active:false},b],"","firefox"),"");
    assert.equal(context.currentWindowId([{id:"a",icon:"firefox"},{id:"b",icon:"firefox"}],"","firefox"),"");
    assert.equal(context.currentWindowId([{id:"a",icon:"firefox"},{id:"b",icon:"kate"}],"","org.mozilla.firefox"),"a");
    assert.equal(context.currentWindowId([a,{...b,active:true}],"","firefox"),"");
});
test("Plasma runner ids match only the captured native UUID", () => {
    const id="12345678-1234-1234-1234-123456789abc";
    const rows=[{id:"0_{"+id+"}",icon:"firefox"},{id:"0_87654321-1234-1234-1234-123456789abc",icon:"firefox"}];
    assert.equal(context.currentWindowId(rows,"{"+id.toUpperCase()+"}","firefox"),rows[0].id);
    assert.equal(context.currentWindowId(rows.slice(1),id,"firefox"),"");
    assert.equal(context.currentWindowId(rows,"98765432-1234-1234-1234-123456789abc","firefox"),"");
    assert.equal(context.currentWindowId(rows.concat([{...rows[0],id:"0_"+id}]),id,"firefox"),"");
});

test("verified power observations allow only individually permitted actions", () => {
    const actions = value => JSON.parse(JSON.stringify(context.powerActions(value)));
    const base = {sessionVerified:true,available:true,suspend:false,reboot:true,powerOff:false};
    assert.deepEqual(actions(base), ["reboot"]);
    assert.deepEqual(actions({...base,reboot:false,powerOff:true}), ["poweroff"]);
    assert.deepEqual(actions({...base,powerOff:true}), ["reboot","poweroff"]);
});
test("unverified, unavailable, missing or malformed data cannot expose power actions", () => {
    const actions = value => JSON.parse(JSON.stringify(context.powerActions(value)));
    for (const p of [null, undefined, [], {available:true,reboot:true,powerOff:true},
        {sessionVerified:false,available:true,suspend:false,reboot:true,powerOff:true},
        {sessionVerified:true,available:false,suspend:false,reboot:true,powerOff:true},
        {sessionVerified:true,available:true,suspend:false,reboot:"yes",powerOff:true},
        {sessionVerified:true,available:true,reboot:true,powerOff:true}])
        assert.deepEqual(actions(p), []);
});


test("external storage validates bounded rows and local file URLs", () => {
    const base={device:"sdb1",label:"USB <test>",mounted:true,url:"file:///run/media/user/USB"};
    assert.equal(context.externalStorageRows({rows:[base],truncated:false}).rows[0].url,base.url);
    assert.equal(context.externalStorageRows({rows:[],truncated:false}).rows.length,0);
    for (const row of [{device:"/dev/sdb1",label:"USB",mounted:true,url:""},
        {device:"sdb1",label:"USB",mounted:false,url:base.url},
        {device:"sdb1",label:"USB",url:""}, {device:"sdb1",label:"USB",mounted:true,url:"https://example.com"},
        {device:"sdb1",label:"USB",mounted:true,url:"file://remote/path"}])
        assert.equal(context.externalStorageRows({rows:[row],truncated:false}),null);
    assert.equal(context.externalStorageRows({rows:[base,base],truncated:false}),null);
    assert.equal(context.externalStorageRows({rows:[],truncated:"false"}),null);
});

test("external storage unmount capability is explicit and only for a mounted local folder", () => {
    const token = "a".repeat(64);
    const base = {device:"sdb1",label:"USB",mounted:true,url:"file:///run/media/user/USB"};
    const decode = row => context.externalStorageRows({rows:[row],truncated:false}).rows[0];
    assert.equal(decode({...base,unmountToken:token}).unmountToken,token);
    for (const patch of [{}, {unmountToken:"bad"}, {unmountToken:null},
        {unmountToken:token,url:""}, {unmountToken:token,url:"",mounted:false}]) {
        const row = decode({...base,...patch});
        assert.equal("unmountToken" in row,false);
    }
});

test("window output filtering uses connected screens and never guesses unknown locations", () => {
    const screens=[{name:"DP-1",x:0,y:0,width:1920,height:1080},
        {name:"HDMI-A-1",x:-1280,y:0,width:1280,height:1024}];
    const rows=[{id:"a",output:"DP-1"},{id:"b",output:"HDMI-A-1"},{id:"c",output:null},{id:"d",output:"gone"}];
    assert.equal(context.windowOutputNames(screens,rows,"DP-1").join(","),"DP-1,HDMI-A-1");
    assert.equal(context.windowOutputNames(screens,[rows[2],rows[3]],"DP-1").length,0);
    assert.equal(context.windowOutputNames([screens[0]],rows,"DP-1").length,0);
    assert.equal(context.windowOutputName(rows[3],["DP-1","HDMI-A-1"]),"");
    assert.equal(context.windowOutputFilterRows(rows,"",["DP-1","HDMI-A-1"]).length,4);
    assert.equal(context.windowOutputFilterRows(rows,"HDMI-A-1",["DP-1","HDMI-A-1"]).map(row=>row.id).join(","),"b");
    assert.equal(context.windowOutputFilterRows(rows,"gone",["DP-1","HDMI-A-1"]).length,4);
});

test("workspace undo requires both acknowledgement and observed movement", () => {
    const a = {id:"niri:12",appId:"editor",workspaceRef:"niri:1"};
    const workspaces = ["niri:1","niri:18446744073709551615"].map(id=>({id}));
    const caps = ["window-move-workspace-ref"];
    const snap = {backend:"niri",sessionEpoch:7,windows:[a],workspaces,capabilities:caps};
    const target = workspaces[1].id;
    const moved = {...snap,windows:[{...a,workspaceRef:target}]};
    const start = context.workspaceUndoStart(snap,a,target);
    assert.ok(start);
    assert.equal(start.from,"niri:1");
    assert.equal(start.to,target);
    assert.equal(context.workspaceUndoReady(start,snap),false);
    const observed = context.workspaceUndoObserve(start,moved);
    assert.equal(observed.observed,true);
    assert.equal(context.workspaceUndoReady(observed,moved),false);
    const ack = context.workspaceUndoAck(observed,true);
    assert.equal(context.workspaceUndoReady(ack,moved),true);
    assert.equal(context.workspaceUndoReady(ack,snap),false);
    const ackFirst = context.workspaceUndoAck(start,true);
    assert.equal(context.workspaceUndoReady(ackFirst,snap),false);
    assert.equal(context.workspaceUndoReady(context.workspaceUndoObserve(ackFirst,moved),moved),true);
    assert.equal(context.workspaceUndoAck(start,false),null);
});

test("workspace undo retires stale sessions, absent workspaces and changed windows", () => {
    const a = {id:"0xabc",appId:"editor",workspaceRef:"hyprland:1"};
    const workspaces = ["hyprland:1","hyprland:2","hyprland:3"].map(id=>({id}));
    const caps = ["window-move-workspace-ref"];
    const snap = {backend:"hyprland",sessionEpoch:9,windows:[a],workspaces,capabilities:caps};
    const start = context.workspaceUndoStart(snap,a,"hyprland:2");
    const moved = {...snap,windows:[{...a,workspaceRef:"hyprland:2"}]};
    const ready = context.workspaceUndoAck(context.workspaceUndoObserve(start,moved),true);
    for (const next of [null,{...moved,sessionEpoch:10},{...moved,backend:"niri"},
        {...moved,windows:[]},{...moved,windows:[{...a,appId:"other",workspaceRef:"hyprland:2"}]},
        {...moved,workspaces:workspaces.slice(1)},{...moved,capabilities:[]},
        {...moved,windows:[{...a,workspaceRef:"hyprland:3"}]},snap])
        assert.equal(context.workspaceUndoObserve(ready,next),null);
    assert.equal(context.workspaceUndoStart({...snap,sessionEpoch:0},a,"hyprland:2"),null);
    assert.equal(context.workspaceUndoStart(snap,a,"hyprland:1"),null);
    assert.equal(context.workspaceUndoStart(snap,a,"hyprland:99"),null);
    assert.equal(context.workspaceUndoStart(snap,{...a,workspaceRef:"hyprland:99"},"hyprland:2"),null);
    assert.equal(context.workspaceUndoStart(snap,{...a,appId:"other"},"hyprland:2"),null);
    assert.equal(context.workspaceUndoObserve(start,{...snap,windows:[{...a,workspaceRef:"hyprland:3"}]}),null);
});

const moveCaps=["workspace-list","window-move-workspace-ref"];
const moveScreens=[{name:"DP-1"},{name:"HDMI-A-1"},{name:"DP-3"}];
const moveSpaces=[{id:"niri:1",output:"DP-1",active:true,name:"Work",index:1},{id:"niri:18446744073709551615",output:"HDMI-A-1",active:true,name:"Reference",index:2},{id:"niri:3",output:"HDMI-A-1",active:false,name:"Other",index:3},{id:"niri:4",output:"DP-3",active:false,name:"Inactive",index:4}];
const moveRow={id:"niri:50",appId:"blender",output:"DP-1",workspaceRef:"niri:1"};
const movePlain=x=>JSON.parse(JSON.stringify(x));
test("display move targets only the active workspace of a different connected output",()=>{
    const choices=context.outputMoveChoices(moveRow,moveSpaces,moveScreens,moveCaps,7);
    assert.deepEqual(movePlain(choices),[{id:"niri:50",appId:"blender",from:"niri:1",fromOutput:"DP-1",output:"HDMI-A-1",workspaceRef:"niri:18446744073709551615",sessionEpoch:7,label:"HDMI-A-1 · Reference"}]);
    assert.equal(context.validOutputMove(moveRow,choices[0],moveSpaces,moveScreens,moveCaps,7),true);
});
test("display move fails closed on missing capability, unknown source or ambiguous topology",()=>{
    for(const args of [[moveRow,moveSpaces,moveScreens,[],7],[moveRow,moveSpaces,moveScreens,moveCaps,0],[{...moveRow,output:"DP-3"},moveSpaces,moveScreens,moveCaps,7],[{...moveRow,workspaceRef:"unknown"},moveSpaces,moveScreens,moveCaps,7],[moveRow,moveSpaces,[{name:"HDMI-A-1"}],moveCaps,7],[moveRow,[...moveSpaces,{...moveSpaces[2],active:true}],moveScreens,moveCaps,7],[moveRow,moveSpaces,[...moveScreens,{name:"HDMI-A-1"}],moveCaps,7]]) assert.equal(context.outputMoveChoices(...args).length,0);
});
test("display move never silently retargets an unplugged output or changed active workspace",()=>{
    const choice=context.outputMoveChoices(moveRow,moveSpaces,moveScreens,moveCaps,7)[0];
    const changed=moveSpaces.map(s=>s.output==="HDMI-A-1"?{...s,active:!s.active}:s);
    assert.equal(context.validOutputMove(moveRow,choice,changed,moveScreens,moveCaps,7),false);
    assert.equal(context.validOutputMove(moveRow,choice,moveSpaces,[moveScreens[0]],moveCaps,7),false);
    assert.equal(context.validOutputMove({...moveRow,appId:"other"},choice,moveSpaces,moveScreens,moveCaps,7),false);
    assert.equal(context.validOutputMove({...moveRow,id:"niri:51"},choice,moveSpaces,moveScreens,moveCaps,7),false);
    assert.equal(context.validOutputMove(moveRow,choice,moveSpaces,moveScreens,moveCaps,8),false);
    assert.equal(context.validOutputMove({...moveRow,workspaceRef:"niri:3",output:"HDMI-A-1"},choice,moveSpaces,moveScreens,moveCaps,7),false);
});

test("power profile failures describe power rather than radio connectivity", () => {
    const value={powerProfile:"balanced",powerProfiles:["balanced","power-saver"],profileControl:true};
    for (const error of ["target-unavailable","rejected","unavailable","expired","unconfirmed","other"]) {
        const result=context.radioResult({version:1,kind:"device-action",service:"power-profiles",ok:false,error,value},"power-profile","power-saver");
        assert.equal(result.ok,false);
        assert.ok(result.message.includes("전원 모드"));
        assert.equal(result.message.includes("무선"),false);
        assert.equal(result.value.powerProfile,"balanced");
    }
});

const btRecord = extra => ({version: 1, kind: "bt-pairing", discovering: true, nearby: [], pairing: null, result: null, ...extra});
const btRow = {address: "aa:bb:cc:00:00:01", name: "키보드", kind: "keyboard", signal: 3};
test("bluetooth pairing records are validated and normalized", () => {
    const plain = value => JSON.parse(JSON.stringify(value));
    assert.deepEqual(plain(context.decodeBtPairing(btRecord({nearby: [btRow, {...btRow, address: "AA:BB:CC:00:00:02", signal: null}]}))).nearby,
        [{...btRow, address: "AA:BB:CC:00:00:01"}, {...btRow, address: "AA:BB:CC:00:00:02", signal: null}]);
    const confirm = {address: "AA:BB:CC:00:00:01", name: "키보드", phase: "confirm", passkey: "012345"};
    assert.deepEqual(plain(context.decodeBtPairing(btRecord({pairing: confirm}))).pairing, confirm);
    assert.equal(context.decodeBtPairing(btRecord({pairing: {...confirm, phase: "display", passkey: "0000"}})).pairing.passkey, "0000");
    const ok = {address: "AA:BB:CC:00:00:01", name: "키보드", ok: true, error: "", connected: true};
    assert.deepEqual(plain(context.decodeBtPairing(btRecord({result: ok}))).result, ok);
    for (const bad of [
        btRecord({version: 2}), btRecord({kind: "bt-pairing-action"}), btRecord({discovering: "yes"}),
        btRecord({nearby: [btRow, {...btRow, address: "AA:BB:CC:00:00:01"}]}),
        btRecord({nearby: [{...btRow, name: ""}]}), btRecord({nearby: [{...btRow, name: "a\nb"}]}),
        btRecord({nearby: [{...btRow, name: "가".repeat(65)}]}), btRecord({nearby: [{...btRow, kind: "toaster"}]}),
        btRecord({nearby: [{...btRow, signal: 4}]}), btRecord({nearby: [{...btRow, address: "AA:BB"}]}),
        btRecord({nearby: Array.from({length: 25}, (_, i) => ({...btRow, address: "AA:BB:CC:00:00:" + String(i).padStart(2, "0")}))}),
        btRecord({pairing: {...confirm, passkey: "12345"}}), btRecord({pairing: {...confirm, phase: "pairing"}}),
        btRecord({pairing: {...confirm, phase: "connected"}}), btRecord({result: {...ok, ok: false}}),
        btRecord({result: {...ok, ok: false, error: "rejected"}}), btRecord({result: {...ok, error: "rejected"}}),
        btRecord({pairing: undefined}), null
    ]) assert.equal(context.decodeBtPairing(bad), null, JSON.stringify(bad));
});
test("bluetooth pairing requests are typed and replies must agree with themselves", () => {
    const plain = value => JSON.parse(JSON.stringify(value));
    assert.deepEqual(plain(context.btPairingRequest(4, "discover-start")), {version: 1, kind: "bt-pairing-action", requestId: 4, verb: "discover-start"});
    assert.deepEqual(plain(context.btPairingRequest(5, "pair", "aa:bb:cc:00:00:01")).address, "AA:BB:CC:00:00:01");
    assert.equal(context.btPairingRequest(6, "confirm", true).accept, true);
    for (const [id, verb, arg] of [[0, "cancel"], [7, "cancel", "x"], [7, "pair", "AA:BB"], [7, "remove"], [7, "confirm", "yes"],
                                   [7, "power-on"], [7, "pair", ["AA:BB:CC:00:00:01"]]])
        assert.equal(context.btPairingRequest(id, verb, arg), null, verb);
    assert.deepEqual(plain(context.btPairingReply({version: 1, kind: "bt-pairing-action", requestId: 3, verb: "pair", ok: false, error: "busy"})),
        {requestId: 3, ok: false, error: "busy"});
    assert.equal(context.btPairingReply({version: 1, kind: "bt-pairing-action", requestId: 3, ok: true, error: "busy"}), null);
    assert.equal(context.btPairingReply({version: 1, kind: "bt-pairing-action", requestId: null, ok: false, error: "invalid-action"}), null);
    assert.equal(context.btPairingReplyMessage("powered-off"), "블루투스가 꺼져 있습니다.");
    assert.equal(context.btPairingReplyMessage("__proto__"), "블루투스 요청을 완료하지 못했습니다.");
});
test("bluetooth pairing steps and results are worded for people", () => {
    const step = (phase, passkey = "") => context.btPairingMessage({pairing: {address: "AA:BB:CC:00:00:01", name: "키보드", phase, passkey}, result: null});
    assert.equal(step("pairing"), "‘키보드’ 기기와 페어링하는 중…");
    assert.equal(step("confirm", "123456"), "두 기기에 같은 숫자가 보이나요?");
    assert.equal(step("display", "654321"), "‘키보드’ 기기에서 이 숫자를 입력하고 Enter 키를 누르세요.");
    assert.equal(step("connecting"), "‘키보드’ 기기에 연결하는 중…");
    const result = extra => context.btPairingMessage({pairing: null, result: {address: "AA:BB:CC:00:00:01", name: "", ok: false, error: "", connected: false, ...extra}});
    assert.equal(result({ok: true, connected: true}), "‘AA:BB:CC:00:00:01’ 기기를 페어링하고 연결했습니다.");
    assert.match(result({ok: true}), /연결하지 못했습니다/);
    assert.equal(result({error: "rejected"}), "페어링이 거절되었습니다.");
    assert.match(result({error: "timeout"}), /제때 응답하지/);
    assert.equal(result({error: "already-exists"}), "이미 페어링된 기기입니다. 목록에서 연결하세요.");
    assert.equal(result({error: "cancelled"}), "페어링을 취소했습니다.");
    assert.equal(result({error: "constructor"}), "페어링하지 못했습니다.");
    assert.equal(context.btPairingMessage(null), "");
    assert.equal(context.btNearbyStatus({kind: "audio", signal: 2}), "오디오 · 신호 보통");
    assert.equal(context.btNearbyStatus({kind: "other", signal: null}), "기기");
    assert.equal(context.btKindSymbol("keyboard"), "keyboard");
    assert.equal(context.btKindSymbol("toString"), "bluetooth");
});

test("lock provider: swaylock unless the native lock is chosen and verified", () => {
    assert.equal(context.lockProviderPlan("swaylock", true), "swaylock");
    assert.equal(context.lockProviderPlan("native", true), "native");
    for (const available of [false, undefined, null, 1, "true"])
        assert.equal(context.lockProviderPlan("native", available), "swaylock", String(available));
    for (const setting of ["auto", "", null, undefined, "Native"])
        assert.equal(context.lockProviderPlan(setting, true), "swaylock", String(setting));
});
test("lock PAM service comes only from the fixed system list", () => {
    assert.equal(context.lockPamService(["login", "swaylock"]), "swaylock");
    assert.equal(context.lockPamService(["login"]), "login");
    for (const found of [[], ["sudo"], ["../etc/shadow"], null, "login"])
        assert.equal(context.lockPamService(found), "");
});
test("lock adds session actions only for the native provider", () => {
    const plain = value => JSON.parse(JSON.stringify(value));
    assert.deepEqual(plain(context.lockSessionActions(["logout"], false, true)), ["logout"]);
    assert.deepEqual(plain(context.lockSessionActions(["logout"], true, false)), ["logout", "lock"]);
    assert.deepEqual(plain(context.lockSessionActions(["lock", "logout"], true, true)), ["lock", "logout", "suspend"]);
    assert.deepEqual(plain(context.lockSessionActions(null, true, true)), ["lock", "suspend"]);
});
test("lock retry delay grows after repeated failures and stays short", () => {
    assert.deepEqual([0, 1, 2, 3, 4, 5, 6, 20].map(n => context.lockRetryDelayMs(n)), [0, 0, 0, 2000, 4000, 8000, 16000, 30000]);
    assert.equal(context.lockRetryDelayMs(-1), 0);
    assert.equal(context.lockRetryDelayMs("9"), 0);
});
test("only PAM success unlocks", () => {
    assert.equal(context.lockAuthOutcome("success").unlock, true);
    for (const result of ["failed", "maxTries", "error", "", undefined, null, 0, "Success"]) {
        const outcome = context.lockAuthOutcome(result);
        assert.equal(outcome.unlock, false, String(result));
        assert.ok(outcome.message.length > 0);
    }
    assert.equal(context.lockAuthOutcome("failed").failure, true);
    assert.equal(context.lockAuthOutcome("error").failure, false);
    assert.match(context.lockPamErrorMessage("anything"), /잠긴 상태/);
});
test("lock state is secure only with the compositor's confirmation", () => {
    assert.equal(context.lockStateName(true, true), "secure");
    assert.equal(context.lockStateName(true, false), "pending");
    assert.equal(context.lockStateName(false, false), "unlocked");
    assert.equal(context.lockStateName(true, "true"), "pending");
});
test("lock clock and weather lines", () => {
    assert.equal(context.lockClockFormat("12h"), "AP h:mm");
    assert.equal(context.lockClockFormat("24h"), "HH:mm");
    assert.equal(context.lockWeatherSummary(null, "맑음", "3°C"), "");
    assert.equal(context.lockWeatherSummary({}, "맑음", "3°C"), "맑음 · 3°C");
    assert.equal(context.lockWeatherSummary({}, "맑음", "—"), "맑음");
});

test("generated shortcut metadata uses only validated complete unique mappings",()=>{
    const defaults=context.profileShortcutMap("");
    const custom={...defaults,apps:"Super+Ctrl+K",controls:"Super+Ctrl+J"};
    const plain=v=>JSON.parse(JSON.stringify(v));
    assert.deepEqual(plain(context.profileShortcutMap(JSON.stringify(custom))),plain(custom));
    for(const bad of ["bad","null",JSON.stringify({...custom,apps:"Alt+Tab"}),JSON.stringify({...custom,apps:"Super+Ctrl+J"}),JSON.stringify({...custom,apps:"Super+Ctrl+K;"}),JSON.stringify({...custom,extra:"Super+Ctrl+Z"})])
        assert.deepEqual(plain(context.profileShortcutMap(bad)),plain(defaults));
});

test("display draft builds one transaction containing only changed attributes",()=>{
    const original={name:"DP-1",scale:1,rotation:"normal"};
    const plain=x=>JSON.parse(JSON.stringify(x));
    assert.equal(context.displayChange(original,1,"normal"),null);
    assert.deepEqual(plain(context.displayChange(original,1.5,"90")),{scale:1.5,rotation:"90",args:["--scale","1.5","--rotation","90"]});
    assert.deepEqual(plain(context.displayChange(original,1,"270")).args,["--rotation","270"]);
    assert.deepEqual(plain(context.displayChange(original,2,"normal")).args,["--scale","2"]);
    assert.deepEqual(plain(context.displayChange({...original,scale:0.75},0.75,"180")).args,["--rotation","180"]);
});
test("display draft rejects malformed or unsupported changes before starting the worker",()=>{
    const original={name:"DP-1",scale:1,rotation:"normal"};
    for(const [row,scale,rotation] of [[null,1.25,"90"],[{...original,scale:NaN},1.25,"90"],
        [{...original,rotation:"flipped"},1.25,"90"],[original,"1.25","90"],[original,0.75,"90"],
        [original,1.2,"90"],[original,1.25,"flipped"],[original,Infinity,"90"]])
        assert.equal(context.displayChange(row,scale,rotation),null);
});

test("display draft selects only a mode the output advertised",()=>{
    const plain=x=>JSON.parse(JSON.stringify(x));
    const original={name:"DP-2",scale:1,rotation:"90",mode:"1920x1080@60.000000",
        modes:["3840x2160@59.997002","1920x1080@60.000000","1920x1080@50.000000"]};
    assert.deepEqual(plain(context.displayChange(original,1,"90","1920x1080@50.000000")),
        {scale:1,rotation:"90",args:["--mode","1920x1080@50.000000"],mode:"1920x1080@50.000000"});
    assert.deepEqual(plain(context.displayChange(original,1.5,"normal","3840x2160@59.997002")).args,
        ["--mode","3840x2160@59.997002","--scale","1.5","--rotation","normal"]);
    assert.equal(context.displayChange(original,1,"90","1920x1080@60.000000"),null);
    assert.equal(context.displayChange(original,1,"90",null),null);
    assert.equal(plain(context.displayChange(original,2,"90",original.mode)).mode,undefined);
    for (const mode of ["1280x720@60.000000","1920x1080@60","1920x1080@60.000000Hz",42])
        assert.equal(context.displayChange(original,1,"90",mode),null,String(mode));
    assert.equal(context.displayChange({name:"DP-1",scale:1,rotation:"normal"},1,"normal","1920x1080@60.000000"),null);
});
test("display preview keeps every output only when every row is usable",()=>{
    const plain=x=>JSON.parse(JSON.stringify(x));
    const panel={name:"eDP-1",scale:1.5,rotation:"normal",make:"BOE",model:"0x0BCA",mode:"2256x1504@59.999001",
        modes:["2256x1504@59.999001","1920x1200@59.999001"]};
    const monitor={name:"DP-2",scale:1,rotation:"90"};
    const ready={canApply:true,canChangeMode:true,expectedState:"a".repeat(64),outputs:[panel,monitor]};
    assert.deepEqual(plain(context.displayPreviewRows(ready)),[
        {...panel,position:null},{name:"DP-2",scale:1,rotation:"90",make:"",model:"",mode:null,modes:[],position:null}]);
    // Without the backend capability no mode is offered.
    assert.deepEqual(plain(context.displayPreviewRows({...ready,canChangeMode:false}))[0].modes,[]);
    for (const bad of [{...ready,canApply:false},{...ready,expectedState:"A".repeat(64)},{...ready,outputs:[]},
        {...ready,outputs:[panel,{...monitor,scale:"1"}]},{...ready,outputs:[panel,{...panel}]},
        {...ready,outputs:[{...monitor,name:"DP 2"}]},{...ready,outputs:Array(17).fill(monitor)}])
        assert.equal(context.displayPreviewRows(bad),null);
    // A malformed mode list drops modes, never the output.
    for (const row of [{...panel,mode:"1024x768@60.000000"},{...panel,modes:[...panel.modes,"bad"]},
        {...panel,modes:[...panel.modes,panel.mode]}])
        assert.deepEqual(plain(context.displayOutputRow(row)).modes,[]);
    assert.equal(context.displayOutputRow({...panel,model:"A\u202eB"}).model,"");
});
test("display mode choices read clearly and keep the advertised order",()=>{
    const plain=x=>JSON.parse(JSON.stringify(x));
    const row={mode:"1920x1080@60.000000",modes:["3840x2160@59.997002","1920x1080@60.000000","1920x1080@59.940002","1920x1080@59.999001","1280x720@50.000000"]};
    // 60.000000 and 59.999001 would both read "60 Hz": both keep their digits.
    assert.deepEqual(plain(context.displayModeChoices(row)).map(choice=>[choice.label,choice.current]),[
        ["3840 × 2160 · 60 Hz",false],["1920 × 1080 · 60 Hz",true],["1920 × 1080 · 59.94 Hz",false],
        ["1920 × 1080 · 59.999001 Hz",false],["1280 × 720 · 50 Hz",false]]);
    assert.deepEqual(plain(context.displayModeChoices({mode:"1920x1080@60.000000",modes:["1920x1080@60.000000"]})),[]);
    assert.equal(context.displayOutputTitle({name:"DP-2",make:"Dell Inc.",model:"DELL U2720Q"},2),"2 · DP-2 · Dell Inc. DELL U2720Q");
    assert.equal(context.displayOutputTitle({name:"DP-2",make:"",model:""},0),"DP-2");
});

test("display arrangement places a screen beside another without overlap",()=>{
    const plain=x=>JSON.parse(JSON.stringify(x));
    const panel={name:"eDP-1",scale:1.5,rotation:"normal",mode:"2256x1504@59.999001",modes:["2256x1504@59.999001","1920x1200@59.999001"],position:"0x0"};
    const monitor={name:"DP-2",scale:1,rotation:"90",mode:"1920x1080@60.000000",modes:["1920x1080@60.000000"],position:"1504x0"};
    const ready={canApply:true,canChangeMode:true,canArrange:true,expectedState:"a".repeat(64),outputs:[panel,monitor]};
    const rows=context.displayPreviewRows(ready);
    assert.deepEqual(plain(rows.map(row=>row.position)),[{x:0,y:0},{x:1504,y:0}]);
    // Without the helper's word, no position is kept and nothing is placed.
    assert.ok(context.displayPreviewRows({...ready,canArrange:false}).every(row=>row.position===null));
    for (const bad of ["0,0","1x","x1","99999999x0","1.5x0"]) assert.equal(context.displayPosition(bad),null,bad);
    // Same sizes as the helper: 2256/1.5 = 1504, 1504/1.5 rounds to 1003; 90 degrees swaps.
    assert.deepEqual(plain(context.displayLogicalRect(rows[0])),{name:"eDP-1",x:0,y:0,width:1504,height:1003});
    assert.deepEqual(plain(context.displayLogicalRect(rows[1])),{name:"DP-2",x:1504,y:0,width:1080,height:1920});
    assert.deepEqual(plain(context.displayLogicalRect(rows[1],{scale:2,rotation:"normal"})),{name:"DP-2",x:1504,y:0,width:960,height:540});
    const where=placement=>Object.fromEntries(placement.layout.map(rect=>[rect.name,rect.x+"x"+rect.y]));
    assert.deepEqual(where(context.displayPlacement(rows,"DP-2","left","eDP-1")),{"DP-2":"0x0","eDP-1":"1080x0"});
    assert.deepEqual(where(context.displayPlacement(rows,"DP-2","above","eDP-1")),{"DP-2":"0x0","eDP-1":"0x1920"});
    assert.deepEqual(where(context.displayPlacement(rows,"DP-2","below","eDP-1")),{"DP-2":"0x1003","eDP-1":"0x0"});
    assert.deepEqual(plain(context.displayPlacement(rows,"DP-2","right","eDP-1").moved),[]);
    assert.deepEqual(plain(context.displayRelation(rows,"DP-2")),{side:"right",anchor:"eDP-1",place:"right:eDP-1"});
    assert.deepEqual(plain(context.displayRelation(rows,"eDP-1")),{side:"left",anchor:"DP-2",place:"left:DP-2"});
    for (const args of [["DP-2","middle","eDP-1"],["DP-2","left","DP-2"],["DP-2","left","HDMI-A-1"],["HDMI-A-1","left","eDP-1"]])
        assert.equal(context.displayPlacement(rows,...args),null,args.join(" "));
    // Overlapping or stranded screens are never offered.
    const square=(name,position)=>context.displayOutputRow({name:name,scale:1,rotation:"normal",mode:"1000x1000@60.000000",modes:["1000x1000@60.000000"],position:position});
    const three=[square("A","0x0"),square("B","1000x0"),square("C","2000x0")];
    assert.equal(context.displayPlacement(three,"B","below","A"),null);
    assert.equal(context.displayLayoutProblem([{x:0,y:0,width:100,height:100},{x:99,y:0,width:100,height:100}]),"overlap");
    assert.equal(context.displayLayoutProblem([{x:0,y:0,width:100,height:100},{x:100,y:100,width:100,height:100}]),"apart");
    assert.equal(context.displayLayoutProblem([{x:-1,y:0,width:100,height:100}]),"range");
    assert.equal(context.displayLayoutProblem([{x:0,y:0,width:100,height:100},{x:100,y:50,width:10,height:10}]),"");
    const choices=plain(context.displayArrangeChoices(three,"B"));
    assert.deepEqual(choices.map(group=>group.anchor),["A","C"]);
    assert.deepEqual(choices[0].choices.map(choice=>[choice.place,choice.label,choice.valid]),
        [["left:A","왼쪽",false],["right:A","오른쪽",true],["above:A","위",false],["below:A","아래",false]]);
    assert.deepEqual(plain(context.displayArrangeChoices([rows[0],{...rows[1],position:null}],"DP-2")),[]);
});
test("display draft stages a placement only when it moves a screen",()=>{
    const plain=x=>JSON.parse(JSON.stringify(x));
    const rows=context.displayPreviewRows({canApply:true,canChangeMode:true,canArrange:true,expectedState:"a".repeat(64),outputs:[
        {name:"eDP-1",scale:1.5,rotation:"normal",mode:"2256x1504@59.999001",modes:["2256x1504@59.999001"],position:"0x0"},
        {name:"DP-2",scale:1,rotation:"90",mode:"1920x1080@60.000000",modes:["1920x1080@60.000000"],position:"1504x0"}]});
    const change=plain(context.displayChange(rows[1],1,"90",null,"left:eDP-1",rows));
    assert.deepEqual(change.args,["--place","left:eDP-1"]);
    assert.equal(change.place,"left:eDP-1");
    assert.deepEqual(change.layout.map(rect=>[rect.name,rect.x,rect.y]),[["DP-2",0,0],["eDP-1",1080,0]]);
    // The new scale sizes the placed screen.
    assert.deepEqual(plain(context.displayChange(rows[1],2,"90",null,"left:eDP-1",rows)).layout.map(rect=>rect.x),[0,540]);
    // Already there: no placement; nothing else changed means no change.
    assert.equal(context.displayChange(rows[1],1,"90",null,"right:eDP-1",rows),null);
    assert.deepEqual(plain(context.displayChange(rows[1],2,"90",null,"right:eDP-1",rows)).args,["--scale","2"]);
    for (const place of ["left","middle:eDP-1","left:DP-2","left:eDP 1",42])
        assert.equal(context.displayChange(rows[1],1,"90",null,place,rows),null,String(place));
    assert.equal(context.displayChange(rows[1],1,"90",null,"left:eDP-1",[rows[1]]),null);
});

test("selected window minimize and restore require observed state and capability", () => {
 const a={...row,minimized:false,minimizable:true};
 const caps=["window-minimize"];
 const verbs=r=>Array.from(context.layoutActions(r,caps),x=>x[0]);
 assert.deepEqual(verbs(a),["minimize"]);
 assert.deepEqual(verbs({...a,minimized:true}),["restore"]);
 assert.deepEqual(verbs({...a,minimizable:false}),[]);
 assert.deepEqual(verbs({...a,minimized:undefined}),[]);
 assert.deepEqual(Array.from(context.layoutActions(a,[])),[]);
 const target=context.layoutTarget(a,"minimize",caps);
 assert.equal(context.layoutTargetMatches(target,a,caps),true);
 assert.equal(context.layoutTargetMatches(target,{...a,title:"edited"},caps),true);
 assert.equal(context.layoutTargetMatches(target,{...a,id:"0xdef"},caps),false);
 assert.equal(context.layoutTargetMatches(target,{...a,appId:"other"},caps),false);
 assert.equal(context.layoutTargetMatches(target,{...a,minimized:true},caps),false);
 assert.equal(context.layoutTargetMatches(target,a,[]),false);
 assert.equal(context.layoutTargetMatches(target,null,caps),false);
 assert.equal(context.layoutTarget(a,"restore",caps),null);
 assert.equal(context.layoutTarget(a,"close",["window-close"]),null);
});


test("shareable diagnostics excludes user supplied IDs and unrecognized fields",()=>{
    const value={schema:1,backend:"niri",waylandSocket:true,pipewireSocket:false,managedSession:"ready",
        services:{portal:"running",fcitx5:"not-running",screensaver:"unknown"},
        portalVersions:{ScreenCast:5,Screenshot:2,FileChooser:3,GlobalShortcuts:null},
        imeEnvironment:{GTK_IM_MODULE:"fcitx",QT_IM_MODULE:"unset",XMODIFIERS:"other"},
        tools:{swaylock:true,grim:true,slurp:false,spectacle:false},
        ownership:{notifications:"ready",tray:"__proto__",impanel:"external-owner",fcitx5:"unknown"},
        inputMethods:{current:"private-engine",configured:["private-engine","keyboard-us"]},
        private:"/home/private-user",note:"private Wi-Fi"};
    const snapshot=JSON.stringify(value);
    const report=context.diagnosticReport(value);
    assert.ok(report.startsWith("마시멜로 연결 상태 점검\n"));
    assert.ok(report.includes("컴포지터: niri"));
    const native={...value,backend:"marshmallow"};
    assert.ok(context.diagnosticReport(native).includes("컴포지터: marshmallow"));
    assert.equal(context.diagnosticRows(native)[0].value,"marshmallow");
    assert.ok(!context.diagnosticReport(native).includes("private-engine"));
    assert.ok(report.includes("PipeWire 소켓: 없음"));
    assert.ok(report.includes("시스템 트레이: 확인할 수 없음"));
    assert.ok(report.includes("입력 후보창: 외부 서비스 사용 중"));
    for(const secret of ["private","keyboard-us","__proto__","[object Object]","Fcitx5 현재 입력기"])
        assert.ok(!report.includes(secret),secret);
    assert.equal(JSON.stringify(value),snapshot);
    assert.equal(context.diagnosticReport({...value,backend:"/home/private"}),"");
    assert.equal(context.diagnosticReport(null),"");
    assert.ok(context.diagnosticReport({...value,ownership:null}).includes("시스템 트레이: 확인할 수 없음"));
});


test("external storage mount capability is explicit and limited to unmounted filesystems", () => {
    const token = "b".repeat(64);
    const base = {device:"sdb1",label:"USB",mounted:false,url:""};
    const decode = row => context.externalStorageRows({rows:[row],truncated:false}).rows[0];
    assert.equal(decode({...base,mountToken:token}).mountToken,token);
    for (const patch of [{}, {mountToken:"bad"}, {mountToken:null},
        {mountToken:token,mounted:true,url:"file:///run/media/test/USB"}, {mountToken:token,mounted:true}])
        assert.equal("mountToken" in decode({...base,...patch}),false);
    assert.equal("unmountToken" in decode({...base,unmountToken:token}),false);
});


test("Marshmallow workspace list is atomic and does not invent window membership", () => {
    const rows = Array.from({length:9},(_,i)=>({id:"marshmallow:"+(i+1), index:i+1, name:String(i+1), output:null, active:i===1, focused:i===1}));
    const value = {version:1,backend:"ext-toplevel",ok:true,outputs:[],windows:[{id:"ext-toplevel:1",appId:"editor",output:null,active:false,workspace:null}],capabilities:["window-list","workspace-list","workspace-focus"],workspaces:rows};
    const decoded = decode(value);
    assert.equal(decoded.workspaces.length,9);
    assert.equal(decoded.windows[0].workspaceRef,undefined);
    assert.equal(context.activeWorkspaceLabel(decoded.workspaces,"nested"),"2");
    assert.equal(context.canFocusWorkspace(decoded.workspaces,"marshmallow:3",decoded.capabilities),true);
    assert.equal(context.canFocusWorkspace(decoded.workspaces,"marshmallow:2",decoded.capabilities),false);
    for (const malformed of [rows.slice(1),rows.map((r,i)=>i===0?{...r,active:true,focused:true}:r),rows.map((r,i)=>i===0?{...r,id:"marshmallow:2"}:r)]) {
        const result = decode({...value,workspaces:malformed});
        assert.equal(result.capabilities.includes("workspace-focus"),false);
        assert.equal(result.workspaces,undefined);
    }
    assert.equal(decode({...value,capabilities:[...value.capabilities,"window-focus"]}),null);
});

test("Marshmallow membership enables exact filtering and opt-in moves only", () => {
    const workspaces=Array.from({length:9},(_,i)=>({id:"marshmallow:"+(i+1),index:i+1,name:String(i+1),output:null,active:i===0,focused:i===0}));
    const windows=[{id:"ext-toplevel:1",appId:"editor",output:null,active:false,workspaceRef:"marshmallow:1"},
        {id:"ext-toplevel:2",appId:"editor",output:null,active:false,workspaceRef:"marshmallow:2"}];
    const value={version:1,backend:"ext-toplevel",ok:true,outputs:[],windows,workspaces,
        capabilities:["window-list","workspace-list","workspace-focus","window-workspace-membership"]};
    const read=decode(value);
    assert.equal(context.workspaceFilterRows(read.windows,"marshmallow:2")[0].id,"ext-toplevel:2");
    assert.equal(context.canMoveToWorkspace(read.windows[0],read.workspaces,"marshmallow:2",read.capabilities),false);
    const writable=decode({...value,capabilities:[...value.capabilities,"window-move-workspace-ref"]});
    assert.equal(context.canMoveToWorkspace(writable.windows[0],writable.workspaces,"marshmallow:2",writable.capabilities),true);
    assert.equal(context.canMoveToWorkspace(writable.windows[0],writable.workspaces,"marshmallow:1",writable.capabilities),false);
    for (const bad of [undefined,"niri:2","marshmallow:10"]) {
        const decoded=decode({...value,capabilities:[...value.capabilities,"window-move-workspace-ref"],windows:[windows[0],{...windows[1],workspaceRef:bad}]});
        assert.equal(decoded.capabilities.includes("window-workspace-membership"),false);
        assert.equal(decoded.capabilities.includes("window-move-workspace-ref"),false);
        assert.equal(decoded.windows[0].workspaceRef,undefined);
    }
});


test("nearby Wi-Fi band and normalized name filters retain original BSSID and order", () => {
    const rows=[{name:"Ｃａｆｅ",bssid:"a",band:"2.4"},{name:"Cafe",bssid:"b",band:"5"},
        {name:"Cafe",bssid:"c",band:"6"},{name:"Cafe 5G",bssid:"d"},{name:"Home",bssid:"e",band:"5"}];
    assert.deepEqual(Array.from(context.nearbyWifiBandOptions(rows)),["2.4","5","6","unknown"]);
    assert.deepEqual(Array.from(context.nearbyWifiBandOptions([rows[3]])),[]);
    const ids=(band,query)=>Array.from(context.nearbyWifiFilter(rows,band,query),row=>row.bssid);
    assert.deepEqual(ids("","cafe"),["a","b","c","d"]);
    assert.deepEqual(ids("5","ＣＡＦＥ"),["b"]);
    assert.deepEqual(ids("unknown","5g"),["d"]);
    assert.deepEqual(ids("6","home"),[]);
    assert.deepEqual(ids("",""),["a","b","c","d","e"]);
    assert.equal(context.nearbyWifiFilter(rows,"5","")[0],rows[1]);
});

test("window app filter groups opaque IDs and retains a disappeared selection", () => {
    const rows=[{appId:"Blender"},{appId:"blender"},{appId:"Blender"},{appId:""},{appId:"__proto__"}];
    assert.deepEqual(JSON.parse(JSON.stringify(context.windowAppGroups(rows,"missing"))),
        [{id:"__proto__",count:1},{id:"Blender",count:2},{id:"blender",count:1},{id:"missing",count:0}]);
    assert.deepEqual(JSON.parse(JSON.stringify(context.windowAppGroups([],""))),[]);
});
test("window state filter distinguishes unknown from observed minimized and normal states", () => {
    const rows=[{id:"a",appId:"blender",minimized:true},{id:"b",appId:"blender",minimized:false},
        {id:"c",appId:"blender"},{id:"d",appId:"browser",minimized:1},{id:"e",appId:"",minimized:true}];
    const ids=(app,state)=>Array.from(context.windowAppStateFilterRows(rows,app,state), row=>row.id);
    assert.deepEqual(ids("",""),["a","b","c","d","e"]);
    assert.deepEqual(ids("blender","minimized"),["a"]);
    assert.deepEqual(ids("blender","not-minimized"),["b"]);
    assert.deepEqual(ids("","unknown"),["c","d"]);
    assert.deepEqual(ids("","minimized"),["a","e"]);
    assert.deepEqual(ids("missing",""),[]);
    assert.deepEqual(ids("","invalid"),[]);
    assert.equal(context.windowHasMinimizedState(rows),true);
    assert.equal(context.windowHasMinimizedState(rows.slice(2,4)),false);
});
test("app and state filters compose with workspace and output without reordering", () => {
    const rows=[{id:"a",appId:"blender",minimized:true,output:"DP-1",workspaceRef:"niri:1"},
        {id:"b",appId:"blender",minimized:true,output:"HDMI",workspaceRef:"niri:2"},
        {id:"c",appId:"blender",minimized:false,output:"DP-1",workspaceRef:"niri:1"},
        {id:"d",appId:"blender",minimized:true,output:"DP-1",workspaceRef:"niri:1"}];
    const filtered=context.windowOutputFilterRows(context.workspaceFilterRows(rows,"niri:1"),"DP-1",["DP-1","HDMI"]);
    assert.deepEqual(Array.from(context.windowAppStateFilterRows(filtered,"blender","minimized"), row=>row.id),["a","d"]);
    assert.deepEqual(rows.map(row=>row.id),["a","b","c","d"]);
});

test("paired Bluetooth counts, filters and device identity use observed state only", () => {
    const a={address:"00:11:22:33:44:55",name:"Headset",connected:false,kind:"audio"};
    const b={address:"00:11:22:33:44:66",name:"Ｈｅａｄｓｅｔ",connected:true,kind:"keyboard"};
    const c={address:"00:11:22:33:44:77",name:"Mouse",connected:true};
    const rows=[a,b,c];
    assert.deepEqual(JSON.parse(JSON.stringify(context.btPairedSummary(rows))),{total:3,connected:2,disconnected:1});
    assert.deepEqual(Array.from(context.btPairedRows(rows,""),row=>row.address),[b.address,c.address,a.address]);
    assert.deepEqual(Array.from(context.btPairedRows(rows,"connected"),row=>row.address),[b.address,c.address]);
    assert.deepEqual(Array.from(context.btPairedRows(rows,"disconnected"),row=>row.address),[a.address]);
    assert.equal(context.btPairedRows(rows,"invalid").length,0);
    assert.equal(context.btPairedSummary(undefined),null);
    assert.equal(context.btPairedSummary([a,{...a,address:a.address.toLowerCase()}]),null);
    assert.equal(context.btPairedSummary([{...a,connected:1}]),null);
    assert.equal(context.btPairedDuplicateName(rows,a),true);
    assert.equal(context.btPairedDuplicateName(rows,c),false);
    assert.equal(context.btPairedTarget(rows,a),a);
    assert.equal(context.btPairedTarget(rows,{...a,connected:true}),null);
    assert.equal(context.btPairedTarget(rows,{...a,name:"renamed"}),null);
    assert.equal(context.btPairedTarget([b,c],a),null);
    assert.equal(rows[0],a,"must not mutate provider order");
});
test("optional paired Bluetooth device kind is validated without guessing from name", () => {
    const row={address:"00:11:22:33:44:55",name:"Headphones",connected:true};
    for (const [kind, expected] of [["audio","audio"],["keyboard","keyboard"],["mouse","mouse"],["gamepad","gamepad"],["phone","phone"],["computer","computer"],["other",""],["toString",""],[undefined,""],[1,""]]) {
        const candidate={...row,kind};
        const record={version:1,kind:"device",service:"bluetooth",ok:true,value:{bluetooth:{enabled:true},btDevices:[candidate]}};
        const result=context.decodeDevice(record).value.btDevices[0];
        assert.equal(context.btPairedKind(candidate),expected);
        assert.equal(result.kind || "",expected);
        assert.equal(result.name,row.name);
        assert.equal(result.connected,true);
    }
});

test("display identification is deterministic across providers and rejects ambiguous topology", () => {
    const a={name:"DP-1",x:0,y:0,width:1920,height:1080};
    const b={name:"HDMI-A-1",x:-1080,y:-100,width:1080,height:1920};
    const c={name:"eDP-1",x:0,y:-900,width:1600,height:900};
    const ids=rows=>Array.from(context.displayIdentificationRows(rows),row=>[row.number,row.name]);
    assert.deepEqual(ids([a,b,c]),[[1,b.name],[2,c.name],[3,a.name]]);
    assert.deepEqual(ids([c,a,b]),ids([a,b,c]));
    const equivalent=[{...a,name:"é"},{...a,name:"e\u0301"}];
    assert.deepEqual(ids(equivalent),ids(equivalent.slice().reverse()));
    assert.deepEqual(ids([a]),[]);
    assert.deepEqual(ids([a,{...b,name:a.name}]),[]);
    assert.deepEqual(ids([a,{...b,width:0}]),[]);
    assert.deepEqual(ids([a,{...b,name:"bad\u202ename"}]),[]);
    assert.deepEqual(ids(null),[]);
    assert.deepEqual(ids(Array.from({length:129},(_,i)=>({...a,name:"DP-"+i}))),[]);
});

test("backlight replies require a valid observation, not exact percentage equality", () => {
 const r={version:1,kind:"device-action",service:"backlight",ok:true,error:"",value:{brightness:67,brightnessControl:true}};
 assert.equal(context.backlightResult(r).ok,true);
 assert.equal(context.backlightResult(r).value.brightness,67);
 for (const value of [null,{},[],{brightness:101,brightnessControl:true},{brightness:1.5,brightnessControl:true},
                      {brightness:null,brightnessControl:true},{brightness:70,brightnessControl:false}])
  assert.equal(context.backlightResult({...r,value}),null);
 assert.equal(context.backlightResult({...r,error:"unconfirmed"}),null);
 assert.equal(context.backlightResult({...r,service:"network"}),null);
 assert.equal(context.backlightResult({...r,ok:false,error:"unavailable",value:null}).ok,false);
 assert.equal(context.backlightResult({...r,ok:false,error:"rejected",value:{brightness:42,brightnessControl:true}}).value.brightness,42);
 assert.deepEqual(Object.keys(context.backlightResult({...r,value:{...r.value,wifi:{enabled:false}}}).value).sort(),["brightness","brightnessControl"]);
});


test("idle lease eligibility rejects lock, sleep and inactive managed sessions",()=>{
    const live={active:true,preparingForSleep:false,lockedHint:false};
    assert.equal(context.idleSessionAllowed(live,true,"unlocked",""),true);
    for (const data of [{...live,active:false},{...live,preparingForSleep:true},{...live,lockedHint:true},{}])
        assert.equal(context.idleSessionAllowed(data,true,"unlocked",""),false);
    assert.equal(context.idleSessionAllowed(null,true,"unavailable",""),false);
    assert.equal(context.idleSessionAllowed(null,false,"unavailable",""),true);
    assert.equal(context.idleSessionAllowed(live,false,"secure",""),false);
    assert.equal(context.idleSessionAllowed(live,false,"unlocked","lock"),false);
});


test("app summary comparison preserves opaque IDs and exact counts", () => {
    assert.equal(context.sameAppIds(["__proto__", "mail"], ["__proto__", "mail"]), true);
    assert.equal(context.sameAppIds(["mail", "chat"], ["chat", "mail"]), false);
    assert.equal(context.sameAppIds(["mail"], []), false);
    const count = JSON.parse('{"__proto__":1,"constructor":2}');
    assert.equal(context.sameAppCounts(count, JSON.parse('{"constructor":2,"__proto__":1}')), true);
    assert.equal(context.sameAppCounts(count, JSON.parse('{"__proto__":2,"constructor":2}')), false);
    assert.equal(context.sameAppCounts(count, JSON.parse('{"__proto__":1,"toString":2}')), false);
    assert.equal(context.sameAppCounts(count, {}), false);
    assert.equal(context.sameAppCounts({mail:1}, Object.create({mail:1})), false);
});

test("external storage open capability is limited to a validated mounted folder", () => {
    const token = "b".repeat(64), base = {device:"sdb1",label:"USB",mounted:true,url:"file:///run/media/user/USB"};
    const decode = row => context.externalStorageRows({rows:[row],truncated:false}).rows[0];
    assert.equal(decode({...base,openToken:token}).openToken,token);
    for (const patch of [{},{openToken:"bad"},{openToken:null},{openToken:token,url:""},{openToken:token,url:"",mounted:false}])
        assert.equal("openToken" in decode({...base,...patch}),false);
});

test("Wi-Fi connectivity distinguishes sign-in, limited access and unknown without inventing a diagnosis", () => {
    const connected = {enabled:true,name:"Cafe",state:"connected"};
    for (const [connectivity, status, needsHelp] of [
        ["portal","로그인 필요",true], ["limited","인터넷 연결 제한",true],
        ["none","인터넷 없음",true], ["full","연결됨 · Cafe",false],
        ["unknown","연결됨 · Cafe",false], [undefined,"연결됨 · Cafe",false],
        ["invalid","연결됨 · Cafe",false]]) {
        const result = context.wifiConnectivityPresentation({...connected,connectivity},"connected");
        assert.equal(result.status,status);
        assert.equal(result.needsHelp,needsHelp);
        assert.equal(Boolean(result.guidance),needsHelp);
    }
    for (const state of ["blocked","off","connecting","disconnected",""])
        assert.equal(context.wifiConnectivityPresentation({...connected,connectivity:"portal"},state).needsHelp,false);
    assert.equal(context.wifiConnectivityPresentation({enabled:true,name:""},"connected").status,"연결됨");
});


test("opaque window IDs have canonical unsigned 64-bit boundaries", () => {
    for (const backend of ["niri","ext-toplevel"]) {
        const snapshot={...base,backend,outputs:backend==="niri"?["DP-1"]:[],
            windows:[{...row,output:backend==="niri"?"DP-1":null,active:false,id:backend+":18446744073709551615"}]};
        assert.equal(decode(snapshot).windows[0].id,snapshot.windows[0].id);
        for (const invalid of ["00","01","18446744073709551616","1".repeat(21)])
            assert.equal(decode({...snapshot,windows:[{...snapshot.windows[0],id:backend+":"+invalid}]}),null);
    }
});
test("stale workspace membership cannot authorize an existing-workspace move", () => {
    for (const backend of ["niri","hyprland"]) {
        const ws={id:backend+":2",index:2,name:"2",output:"DP-1",active:true,focused:true};
        const win=backend==="niri"?{...row,id:"niri:12",workspaceRef:"niri:1"}:{...row,workspace:1};
        const snapshot={...base,backend,windows:[win],workspaces:[ws],capabilities:["window-list","workspace-list","window-move-workspace-ref"]};
        const decoded=decode(snapshot);
        assert.equal(decoded.windows.length,1);
        assert.equal(decoded.windows[0].workspaceRef,undefined);
        if (backend==="hyprland") assert.equal(decoded.windows[0].workspace,1);
        assert.equal(context.canMoveToWorkspace({workspaceRef:backend+":1"},[ws],ws.id,snapshot.capabilities),false);
        const source={...ws,id:backend+":1",index:1,active:false,focused:false};
        assert.equal(context.canMoveToWorkspace({workspaceRef:source.id},[source,ws],ws.id,snapshot.capabilities),true);
        assert.equal(context.canMoveToWorkspace({workspaceRef:source.id},[source,source,ws],ws.id,snapshot.capabilities),false);
        assert.equal(context.canMoveToWorkspace({workspaceRef:source.id},[source,ws,ws],ws.id,snapshot.capabilities),false);
        assert.equal(decode({...snapshot,workspaces:[source,ws]}).windows[0].workspaceRef,source.id);
        assert.equal(decode({...snapshot,workspaces:undefined}).windows[0].workspaceRef,undefined);
    }
});
test("display moves reject incomplete screen inventories without guessing", () => {
    for (const extra of [null,{}, {name:""}, {name:42}, {name:"x".repeat(129)}]) {
        assert.equal(context.outputMoveChoices(moveRow,moveSpaces,[...moveScreens,extra],moveCaps,7).length,0);
    }
    assert.equal(context.outputMoveChoices(moveRow,moveSpaces,moveScreens,moveCaps,7).length,1);
});
test("malformed output inventories degrade only optional display metadata", () => {
    const d={name:"DP-1",width:1920,height:1080,refreshHz:60,scale:1,transform:"normal"};
    for (const outputs of [["DP-1","DP-1"],["DP-1",null],["DP-1",""]]) {
        const decoded=decode({...base,windows:[row],outputs,capabilities:["window-list","display-details"],displays:[d]});
        assert.equal(decoded.windows.length,1);
        assert.equal(decoded.displays,undefined);
        assert.deepEqual(decoded.capabilities,["window-list"]);
    }
});

test("dock selection scans app identity once and preserves global multi-window policy", () => {
    let reads = 0;
    const windows = Array.from({length:1000}, (_,i) => ({
        get appId() { ++reads; return i%2 ? "other" : "editor"; },
        id:String(i), output:i%4===0?"DP-1":"DP-2", active:i===0, minimized:false
    }));
    const action = context.dockAction(windows,"editor","DP-1",["window-focus","window-minimize"]);
    assert.equal(action.row.id,"4");
    assert.equal(action.verb,"activate");
    assert.equal(reads,windows.length);
});
test("single-pass selection matches the previous policy across output and focus permutations", () => {
    function reference(windows, appId, output) {
        const all = windows.filter(row=>row.appId===appId);
        const local = all.filter(row=>row.output===output);
        const rows = local.length ? local : all;
        return rows.length ? rows[(rows.findIndex(row=>row.active)+1)%rows.length] : null;
    }
    for (let mask=0;mask<256;++mask) {
        for (let active=-1;active<4;++active) {
            const rows = Array.from({length:4},(_,i)=>({
                id:String(i), appId:mask&(1<<i)?"editor":"other",
                output:mask&(16<<i)?"DP-1":"DP-2",active:i===active,minimized:false
            }));
            for (const output of ["DP-1","DP-2","absent"]) {
                assert.equal(context.chooseWindow(rows,"editor",output),reference(rows,"editor",output));
                const action = context.dockAction(rows,"editor",output,["window-focus","window-minimize"]);
                const expected = reference(rows,"editor",output);
                assert.equal(action && action.row,expected);
                if (expected) assert.equal(action.verb,expected.active && expected.output===output && rows.filter(r=>r.appId==="editor").length===1?"minimize":"activate");
            }
        }
    }
});

test("display move indexes large topology once instead of rescanning per output", () => {
    let reads=0;
    const workspaces=Array.from({length:1000},(_,i)=>({
        get id() { ++reads; return "niri:"+(i+1); },
        index:i%255+1,output:i<31?"DP-"+(i+1):"DP-0",active:i<31||i===999,name:"W"+i
    }));
    const screens=Array.from({length:32},(_,i)=>({name:"DP-"+i}));
    const source={id:"niri:50",appId:"editor",output:"DP-0",workspaceRef:"niri:1000"};
    const caps=["workspace-list","window-move-workspace-ref"];
    const choices=context.outputMoveChoices(source,workspaces,screens,caps,7);
    assert.equal(choices.length,31);
    assert.equal(new Set(choices.map(choice=>choice.output)).size,31);
    assert.ok(choices.every(choice=>choice.from===source.workspaceRef && choice.output!=="DP-0"));
    assert.ok(reads<=workspaces.length+2*choices.length, "workspace id reads: "+reads);
    const target=choices.find(choice=>choice.output==="DP-31");
    assert.equal(context.validOutputMove(source,target,workspaces,screens,caps,7),true);
    assert.equal(context.validOutputMove(source,target,workspaces,screens.filter(screen=>screen.name!=="DP-31"),caps,7),false);
});

test("geometry fallback is independent of screen order and does not guess mirrored outputs", () => {
    const left = {name:"left",x:-1000,y:0,width:1000,height:1000};
    const right = {name:"right",x:0,y:0,width:1000,height:1000};
    const centered = {x:-200,y:100,width:400,height:200};
    for (const screens of [[left,right],[right,left]]) {
        assert.equal(context.outputForGeometry(centered,screens),"right");
        assert.equal(context.outputForGeometry({...centered,x:-201},screens),"left");
        assert.equal(context.outputForGeometry({...centered,x:-199},screens),"right");
    }
    const mirror = {...right,name:"mirror"};
    for (const screens of [[left,right,mirror],[mirror,right,left],[right,left,mirror]]) {
        assert.equal(context.outputForGeometry(centered,screens),"");
        assert.equal(context.outputForGeometry({x:-900,y:100,width:100,height:100},screens),"left");
    }
    const above = {name:"above",x:0,y:-1000,width:1000,height:1000};
    assert.equal(context.outputForGeometry({x:100,y:-200,width:200,height:400},[above,right]),"right");
    assert.equal(context.outputForGeometry({x:100,y:100,width:100,height:100},[null,{...right,name:"",width:2000},right]),"right");
    assert.equal(context.outputForGeometry({x:100,y:100,width:0,height:100},[right]),"");
    assert.equal(context.outputForGeometry({x:1000,y:1000,width:100,height:100},[right]),"");
    // Equal intersections with a gap at the window centre are ambiguous.
    const spaced = {...right,x:100};
    assert.equal(context.outputForGeometry({x:-100,y:10,width:300,height:100},[left,spaced]),"");
});

test("geometry fallback refuses duplicate output identity regardless of screen ordering", () => {
    const a={name:"DP-1",x:0,y:0,width:1000,height:800};
    const b={...a,x:1000};
    const g={x:10,y:10,width:100,height:100};
    for (const screens of [[a,b],[b,a],[a,a]]) {
        assert.equal(context.outputForGeometry(g,screens),"");
    }
    assert.equal(context.outputForGeometry(g,[null,{...a,name:""},a]),"DP-1");
    assert.equal(context.outputForGeometry(g,[{...a,name:"bad\u202e"}]),"");
    assert.equal(context.outputForGeometry(g,Array.from({length:129},(_,i)=>({...a,name:String(i)}))),"");
});

test("native window output projection reuses a fully resolved snapshot", () => {
    const snapshot = context.decodeValue({...nativeSnapshot, windows: [
        nativeWindow, {...nativeWindow, id: "marshmallow:2", active: false}
    ]});
    const windows = snapshot.windows;
    assert.strictEqual(context.windowsWithOutputs(windows, []), windows);
});

test("mixed output projection copies only changed rows and rechecks geometry on hotplug", () => {
    const geometry = {x: 10, y: 20, width: 100, height: 100};
    const screen = {name: "DP-1", x: 0, y: 0, width: 1280, height: 800};
    const rows = Object.freeze([
        Object.freeze({id: "explicit", output: "DP-2", geometry}),
        Object.freeze({id: "inferred", output: null, geometry}),
        Object.freeze({id: "unknown", output: null}),
        Object.freeze({id: "empty", output: ""})
    ]);
    const connected = context.windowsWithOutputs(rows, [screen]);
    assert.deepEqual(Array.from(connected, row => row.output), ["DP-2", "DP-1", "", ""]);
    assert.strictEqual(connected[0], rows[0]);
    assert.strictEqual(connected[3], rows[3]);
    const disconnected = context.windowsWithOutputs(rows, []);
    assert.equal(disconnected[1].output, "");
    assert.equal(connected[1].output, "DP-1");
    assert.equal(rows[1].output, null);
});

test("window output batch snapshots live screen geometry once and preserves explicit output", () => {
    let reads=0;
    const screens=Array.from({length:4},(_,i)=>{
        const values={name:"DP-"+i,x:i*1000,y:0,width:1000,height:800};
        return Object.fromEntries(Object.entries(values).map(([key,value])=>[key,{get:()=>{reads++;return value},enumerable:true}]));
    }).map(descriptors=>Object.defineProperties({},descriptors));
    const rows=Array.from({length:10000},(_,i)=>({id:String(i),appId:"app",output:null,
        geometry:{x:(i%4)*1000+10,y:10,width:100,height:100}}));
    const result=context.windowsWithOutputs(rows,screens);
    assert.equal(reads,20);
    assert.equal(result.length,rows.length);
    assert.ok(result.every((row,i)=>row.output==="DP-"+(i%4) && rows[i].output===null && row!==rows[i]));
    reads=0;
    const explicit=[{id:"explicit",output:"reported",geometry:rows[0].geometry},{id:"unknown",output:null}];
    assert.deepEqual(JSON.parse(JSON.stringify(context.windowsWithOutputs(explicit,screens))),
        [{...explicit[0]},{id:"unknown",output:""}]);
    assert.equal(reads,0);
});

test("Hyprland snapshot accepts only the daemon's canonical nonzero 64-bit window address", () => {
    for (const id of ["0x1","0xabc","0xffffffffffffffff"]) {
        assert.equal(decode({...base,windows:[{...row,id}]}).windows[0].id,id);
    }
    for (const id of ["0x0","0x000","0x00abc","0xABC","0x10000000000000000","0x","abc"]) {
        assert.equal(decode({...base,windows:[{...row,id}]}),null,id);
    }
    assert.equal(decode({...base,windows:[row,{...row,id:"0xABC",active:false}]}),null);
});

test("power profile observations and action replies require unique supported profiles", () => {
    const record = {version:1,kind:"device",service:"power-profiles",ok:true,
        value:{powerProfile:"balanced",powerProfiles:["balanced","power-saver"],profileControl:true}};
    assert.notEqual(context.decodeDevice(record),null);
    for (const profiles of [["balanced","balanced"],["power-saver","balanced","power-saver"]]) {
        const malformed = {...record,value:{...record.value,powerProfiles:profiles}};
        assert.equal(context.decodeDevice(malformed),null);
        assert.equal(context.radioResult({...malformed,kind:"device-action"},"power-profile","balanced"),null);
        const records = {"power-profiles":record.value};
        assert.equal(context.updateDeviceRecords(records,malformed)["power-profiles"],null);
    }
});

test("dock dispatch uses the named live output rather than the first coincident screen", () => {
    const source=fs.readFileSync(path.join(__dirname,"../companion-shell/standalone/StandaloneWindowMonitor.qml"),"utf8");
    const start=source.indexOf("    function activateApp(");
    const end=source.indexOf("\n    }",start);
    assert.ok(start>=0 && end>start);
    const screen=(name,x=0)=>({name,x,y:0,width:1920,height:1080});
    const a=screen("DP-1"), b=screen("DP-2"), c=screen("DP-3",1920);
    const local={id:"local",appId:"editor",output:"DP-2",active:false,minimized:false};
    const remote={...local,id:"remote",output:"DP-1",active:true};
    const calls=[];
    const scope={Quickshell:{screens:[a,b,c]},Logic:context,windows:[remote,local],
        capabilities:["window-focus","window-minimize"],send:(verb,rows,owner)=>{
            calls.push([verb,rows[0].id,owner]); return true;
        }};
    const invoke=new Function("scope","with(scope){"+source.slice(start,end+6)+";return activateApp;}")(scope);
    const owner={};
    assert.equal(invoke("editor",b,owner,"DP-2"),true);
    assert.deepEqual(calls.pop(),["activate","local",owner]);
    assert.equal(invoke("editor",b,owner),false);
    assert.equal(invoke("editor",c,owner,"missing"),false);
    assert.equal(invoke("editor",b,owner,null),false);
    scope.Quickshell.screens=[a,b,{...b}];
    assert.equal(invoke("editor",b,owner,"DP-2"),false);
    scope.Quickshell.screens=[a,c];
    assert.equal(invoke("editor",b,owner,"DP-2"),false);
    assert.equal(calls.length,0);
    scope.windows=[remote];
    assert.equal(invoke("editor",c,owner,"DP-3"),true);
    assert.deepEqual(calls.pop(),["activate","remote",owner]);
    assert.equal(invoke("editor",a,owner),true);
    assert.deepEqual(calls.pop(),["minimize","remote",owner]);
    assert.equal(invoke("editor",null,owner),true);
    assert.deepEqual(calls.pop(),["minimize","remote",owner]);
});

test("clipboard session policy preserves legacy sessions and rejects observed lock, sleep or inactive login", () => {
    const ready = {active:true,preparingForSleep:false,lockedHint:false};
    const allowed = context.clipboardSessionAllowed;
    assert.equal(allowed(false,null,true,"unavailable",""),true);
    assert.equal(allowed(true,ready,true,"unlocked",""),true);
    assert.equal(allowed(true,null,false,"unavailable",""),true);
    assert.equal(allowed(true,null,true,"unavailable",""),false);
    for (const state of ["secure","pending"])
        assert.equal(allowed(true,ready,false,state,""),false);
    assert.equal(allowed(true,ready,true,"unlocked","suspend"),false);
    for (const patch of [{lockedHint:true},{active:false},{preparingForSleep:true},{lockedHint:undefined}])
        assert.equal(allowed(true,{...ready,...patch},true,"unlocked",""),false);
});

test("saved Wi-Fi name search preserves exact profile rows and order", () => {
    const rows=[{name:"Home",active:true},{name:"Cafe 5G",active:false},{name:"Ｃａｆｅ 2G",active:false},{name:"한글 작업실",active:false}];
    assert.deepEqual(Array.from(context.savedWifiFilter(rows," ＣＡＦＥ ")),[rows[1],rows[2]]);
    assert.equal(context.savedWifiFilter(rows,"cafe")[0],rows[1]);
    assert.deepEqual(Array.from(context.savedWifiFilter(rows,"작업실")),[rows[3]]);
    assert.deepEqual(Array.from(context.savedWifiFilter(rows," ")),rows);
    assert.deepEqual(Array.from(context.savedWifiFilter(rows,"missing")),[]);
    assert.deepEqual(Array.from(context.savedWifiFilter(undefined,"")),[]);
    assert.deepEqual(Array.from(context.savedWifiFilter([null,{},...rows],"")),rows);
});
test("saved Wi-Fi actions require an exact still-visible profile and unchanged connection status", () => {
    const a={name:"Cafe",active:false}, b={name:"Ｃａｆｅ",active:false}, c={name:"Home",active:true,disconnectId:"id@1"};
    const rows=[a,b,c], visible=context.savedWifiFilter(rows,"cafe");
    assert.equal(context.savedWifiTarget(visible,a),a);
    assert.equal(context.savedWifiTarget(visible,b),b);
    assert.equal(context.savedWifiTarget(visible,c),null);
    assert.equal(context.savedWifiTarget([b],a),null,"normalized match is not an action identity");
    assert.equal(context.savedWifiTarget([{...a,active:true}],a),null);
    assert.equal(context.savedWifiTarget([{...c,disconnectId:"id@2"}],c),null);
    assert.equal(context.savedWifiTarget([a,{...a}],a),null);
    assert.equal(context.savedWifiTarget(rows,null),null);
    assert.equal(context.savedWifiTarget(rows,{name:"Cafe"}),null);
    assert.equal(context.savedWifiTarget([null,a],a),a);
});

test("paired Bluetooth name and address search composes with observed state without rewriting records", () => {
    const a={address:"00:11:22:33:44:55",name:"ＵＳＢ Headset",connected:false};
    const b={address:"00:11:22:33:44:66",name:"USB Headset",connected:true};
    const c={address:"00:11:22:33:44:77",name:"한글 키보드",connected:true};
    const d={address:"00:11:22:33:44:88",name:"",connected:false};
    const rows=[a,b,c,d];
    assert.deepEqual(Array.from(context.btPairedRows(rows,"","  headset ＵＳＢ "),r=>r.address),[b.address,a.address]);
    assert.deepEqual(Array.from(context.btPairedRows(rows,"disconnected","headset"),r=>r.address),[a.address]);
    assert.deepEqual(Array.from(context.btPairedRows(rows,"connected","headset 44:66"),r=>r.address),[b.address]);
    assert.deepEqual(Array.from(context.btPairedRows(rows,"","001122334488"),r=>r.address),[d.address]);
    assert.deepEqual(Array.from(context.btPairedRows(rows,"","한글 키보드".normalize("NFD")),r=>r.address),[c.address]);
    assert.equal(context.btPairedRows(rows,"","[Headset]").length,0);
    assert.equal(context.btPairedRows(rows,"","absent").length,0);
    assert.equal(context.btPairedRows(rows,"","headset")[0],b);
    assert.deepEqual(Array.from(context.btPairedRows(rows,"","  "),r=>r.address),[b.address,c.address,a.address,d.address]);
    assert.equal(context.btPairedRows(rows,"","headset"+"x".repeat(120)).length,0);
    assert.equal(context.btPairedRows(rows,"",{}).length,0);
    assert.equal(context.btPairedRows(rows.concat({...a}),"","headset").length,0);
    assert.equal(context.btPairedRows(rows,"invalid","headset").length,0);
    assert.equal(context.btPairedTarget(rows,b),b);
    assert.equal(rows[0],a);
});

test("paired Bluetooth names are indexed once per snapshot without merging distinct addresses", () => {
    const a={address:"00:11:22:33:44:aa",name:"Headset",connected:false};
    const same={...a,address:a.address.toUpperCase(),name:"Ｈｅａｄｓｅｔ"};
    const b={address:"00:11:22:33:44:bb",name:" headset ",connected:true};
    const c={address:"00:11:22:33:44:cc",name:"__proto__",connected:true};
    const rows=[a,same,b,c,null,{name:"headset",address:1}];
    const index=context.btPairedNameIndex(rows);
    for (const row of rows.concat([{...c,address:"00:11:22:33:44:dd"},null])) {
        assert.equal(context.btPairedDuplicateName(rows,row,index),context.btPairedDuplicateName(rows,row));
    }
    assert.equal(context.btPairedDuplicateName(rows,a,index),true);
    assert.equal(context.btPairedDuplicateName(rows,c,index),false);
    const refreshed=[a,same,c];
    const current=context.btPairedNameIndex(refreshed);
    assert.equal(context.btPairedDuplicateName(refreshed,a,current),false);
    assert.equal(context.btPairedDuplicateName(rows,a,index),true);
    // An empty raw name cannot be a target, but can be a peer of a
    // whitespace-only name; preserve the existing normalization rule.
    const empty={address:"a",name:""}, whitespace={address:"b",name:" "};
    const unusual=[empty,whitespace];
    const keys=context.btPairedNameIndex(unusual);
    assert.equal(context.btPairedDuplicateName(unusual,empty,keys),false);
    assert.equal(context.btPairedDuplicateName(unusual,whitespace,keys),true);
});

test("paired Bluetooth snapshot indexing does linear name normalization work", () => {
    const rows=Array.from({length:128},(_,i)=>({address:"00:11:22:33:44:"+i.toString(16).padStart(2,"0"),
        name:"기기 "+i,connected:false}));
    vm.runInContext(`var btNormalizeCalls=0;
        var btOriginalNormalize=String.prototype.normalize;
        String.prototype.normalize=function(...args){
            btNormalizeCalls++;return btOriginalNormalize.apply(this,args);
        };`,context);
    try {
        const index=context.btPairedNameIndex(rows);
        for (const row of rows) assert.equal(context.btPairedDuplicateName(rows,row,index),false);
        assert.equal(context.btNormalizeCalls,256);
    } finally {
        vm.runInContext("String.prototype.normalize=btOriginalNormalize",context);
    }
});

test("workspace undo remains bound to both observed output memberships", () => {
    const a={id:"niri:50",appId:"blender",workspaceRef:"niri:1"};
    const spaces=[{id:"niri:1",output:"DP-1",index:1,name:"Work"},
        {id:"niri:2",output:"HDMI-A-1",index:2,name:"Reference"}];
    const snap={backend:"niri",sessionEpoch:7,windows:[a],workspaces:spaces,capabilities:["window-move-workspace-ref"]};
    const start=context.workspaceUndoStart(snap,a,"niri:2");
    const moved={...snap,windows:[{...a,workspaceRef:"niri:2"}]};
    const ready=context.workspaceUndoAck(context.workspaceUndoObserve(start,moved),true);
    assert.equal(context.workspaceUndoReady(ready,moved),true);
    for(const index of [0,1]) for(const output of ["DP-3",null]) {
        const workspaces=spaces.map((ws,i)=>i===index?{...ws,output}:ws);
        assert.equal(context.workspaceUndoObserve(start,{...snap,workspaces}),null);
        assert.equal(context.workspaceUndoReady(ready,{...moved,workspaces}),false);
    }
    // Dynamic Niri numbering and renames do not change endpoint identity.
    const renamed=spaces.map(ws=>({...ws,name:"새 이름",index:ws.index+2}));
    assert.equal(context.workspaceUndoReady(ready,{...moved,workspaces:renamed}),true);
    assert.equal(context.workspaceUndoStart({...snap,windows:[a,{...a,appId:"other"}]},a,"niri:2"),null);
    assert.equal(context.workspaceUndoObserve(ready,{...moved,windows:[...moved.windows,{...a}]}),null);
    assert.equal(context.workspaceUndoObserve(ready,{...moved,workspaces:[...spaces,spaces[0]]}),null);
    assert.equal(context.workspaceUndoObserve(ready,{...moved,capabilities:null}),null);
    // Native numbered workspace snapshots carry no output affiliation.
    const local={...snap,backend:"ext-toplevel",windows:[{...a,id:"native",workspaceRef:"marshmallow:1"}],
        workspaces:[{id:"marshmallow:1",output:null},{id:"marshmallow:2",output:null}]};
    const localRecord=context.workspaceUndoStart(local,local.windows[0],"marshmallow:2");
    const localMoved={...local,windows:[{...local.windows[0],workspaceRef:"marshmallow:2"}]};
    assert.equal(context.workspaceUndoReady(context.workspaceUndoAck(context.workspaceUndoObserve(localRecord,localMoved),true),localMoved),true);
});

test("workspace moves bind source identity, destination, topology and session at press",()=>{
    const make=(kind,row,target,spaces=moveSpaces,screens=moveScreens,caps=moveCaps,epoch=7)=>
        context.workspaceMoveIntent(kind,row,target,spaces,screens,caps,epoch);
    const ref=moveSpaces[1].id;
    const original=make("move-workspace-ref",moveRow,ref);
    assert.ok(original);
    assert.equal(context.sameWorkspaceMove(original,make("move-workspace-ref",{...moveRow},ref)),true);
    assert.deepEqual(movePlain(original.argument),{id:moveRow.id,workspaceRef:ref});
    for(const next of [
        make("move-workspace-ref",{...moveRow,appId:"replacement"},ref),
        make("move-workspace-ref",{...moveRow,id:"niri:51"},ref),
        make("move-workspace-ref",{...moveRow,workspaceRef:"niri:3",output:"HDMI-A-1"},ref),
        make("move-workspace-ref",moveRow,"niri:3"),
        make("move-workspace-ref",moveRow,ref,moveSpaces.map(ws=>ws.id===ref?{...ws,output:"DP-3"}:ws)),
        make("move-workspace-ref",moveRow,ref,moveSpaces,moveScreens,moveCaps,8),
        make("move-workspace-ref",moveRow,ref,moveSpaces,moveScreens,[],7)
    ]) assert.equal(context.sameWorkspaceMove(original,next),false);
    const choice=context.outputMoveChoices(moveRow,moveSpaces,moveScreens,moveCaps,7)[0];
    const output=make("move-output",moveRow,choice);
    assert.ok(output);
    assert.equal(context.sameWorkspaceMove(output,make("move-output",moveRow,{...choice})),true);
    assert.equal(context.sameWorkspaceMove(output,make("move-output",moveRow,choice,moveSpaces,moveScreens.slice(0,1))),false);
    const changed=moveSpaces.map(ws=>ws.output==="HDMI-A-1"?{...ws,active:!ws.active}:ws);
    assert.equal(make("move-output",moveRow,choice,changed),null);
    const numberRow={id:"0xabc",appId:"blender",workspace:1,output:"DP-1"};
    const numCaps=["window-move-workspace"];
    const num=make("move-workspace",numberRow,2,[],[],numCaps,7);
    assert.ok(num);
    assert.equal(context.sameWorkspaceMove(num,make("move-workspace",numberRow,3,[],[],numCaps,7)),false);
    assert.equal(context.sameWorkspaceMove(num,make("move-workspace",{...numberRow,workspace:3},2,[],[],numCaps,7)),false);
    assert.equal(make("move-workspace",numberRow,1,[],[],numCaps,7),null);
    const local={id:"ext-toplevel:1",appId:"editor",workspaceRef:"marshmallow:1"};
    const localSpaces=[{id:"marshmallow:1",output:null},{id:"marshmallow:2",output:null}];
    assert.ok(make("move-workspace-ref",local,"marshmallow:2",localSpaces,[],moveCaps,7));
});

test("exact app identity is explicit and survives the full shell snapshot", () => {
    const windows=[{...row,appId:"Editor"},{...row,id:"0xdef",appId:"editor",active:false}];
    const exact=decode({...base,appIdExact:true,windows});
    assert.equal(exact.appIdExact,true);
    assert.deepEqual(exact.appIds,["Editor","editor"]);
    assert.deepEqual(exact.appCounts,{Editor:1,editor:1});
    assert.equal(exact.activeAppId,"Editor");
    assert.equal(context.chooseWindow(exact.windows,"Editor","DP-1").id,"0xabc");
    assert.equal(context.chooseWindow(exact.windows,"editor","DP-1").id,"0xdef");
    for(const value of [undefined,false,"true",1]) {
        const legacy=decode({...base,appIdExact:value,windows});
        assert.equal(legacy.appIdExact,undefined);
    }
});

test("output identity is checked before geometry availability and never retargets a dock", () => {
    const a={name:"DP-1",x:0,y:0,width:1000,height:800};
    const b={name:"DP-2",x:1000,y:0,width:1000,height:800};
    const g={x:20,y:20,width:100,height:100};
    for (const geometry of [{width:0},{height:-1},{x:NaN},{width:Infinity},
            {x:Number.MAX_VALUE,width:Number.MAX_VALUE}]) {
        const duplicate={...a,...geometry};
        for (const screens of [[a,duplicate,b],[duplicate,b,a],[b,a,duplicate]]) {
            assert.equal(context.windowOutputTopology(screens),null);
            assert.equal(context.outputForGeometry(g,screens),"");
            assert.equal(context.dockOutput(screens,g,"DP-1"),null);
            assert.equal(context.dockOutput(screens,b,"DP-2"),null);
        }
        // An unrelated incomplete geometry still permits unique outputs.
        assert.equal(context.outputForGeometry(g,[a,{...b,...geometry}]),"DP-1");
        assert.equal(context.dockOutput([a,{...b,...geometry}],g,"DP-1"),"DP-1");
    }
    assert.equal(context.dockOutput([a,b],b,"DP-2"),"DP-2");
    assert.equal(context.outputForGeometry(g,[a,b]),"DP-1");
});

test("window request registration and retirement own one observation and one slot",()=>{
    const source=fs.readFileSync(path.join(__dirname,"../companion-shell/standalone/StandaloneWindowMonitor.qml"),"utf8");
    function fixture(){
        const timers=()=>({running:false,restart(){this.running=true;},stop(){this.running=false;}});
        const row={id:"0xabc",appId:"editor",workspaceRef:"hyprland:1"};
        const workspaces=[{id:"hyprland:1",output:"DP-1",focused:true},{id:"hyprland:2",output:"DP-2",focused:false}];
        const caps=["window-focus","window-close","workspace-list","workspace-focus","window-move-workspace-ref"];
        const snapshot={backend:"hyprland",sessionEpoch:1,capabilities:caps,windows:[row],workspaces};
        const s={Logic:context,snapshot,windows:[row],workspaces,capabilities:caps,ready:true,terminating:false,windowRecoveryPending:false,
            serial:0,pending:0,pendingCount:0,pendingOwner:null,pendingVerb:"",windowRequestGate:{launching:false,retiring:false},
            radioSlots:{},workspaceUndoRecord:null,workspaceUndoExpiry:timers(),deadline:timers(),
            helper:{running:true,writes:[],write(s){this.writes.push(JSON.parse(s));}},events:[],
            actionFinished(owner,verb,ok,msg){this.events.push({owner,verb,ok,msg});},stopUnresponsive(){this.terminating=true;}};
        Object.defineProperty(s,"actionBusy",{get:()=>s.pending!==0||s.terminating||s.windowRecoveryPending});
        const names=["nextRequestId","clearWorkspaceUndo","observeWorkspaceUndo","complete","clearPending","invalidate",
            "windowRequestAvailable","dispatchWindowRequest","send","dispatchWorkspaceMove","focusWorkspace"].filter(n=>source.includes("    function "+n+"("));
        const functions=names.map(n=>{const i=source.indexOf("    function "+n+"(");return source.slice(i,source.indexOf("\n    }",i)+6);}).join("\n");
        Object.assign(s,new Function("s","with(s){"+functions+";return {"+names.join(",")+"}}")(s));
        return {s,row,snapshot};
    }
    const variants=[(s,row)=>s.send("close",[row],"owner"),(s,row)=>s.focusWorkspace("hyprland:2","owner"),
        (s,row)=>s.dispatchWorkspaceMove(row.id,"hyprland:2","owner",false)];
    for(const invoke of variants){
        for(const field of ["serial","pendingCount","pendingOwner","pendingVerb","pending"]){
            const {s,row,snapshot}=fixture();let value=s[field],once=false;
            Object.defineProperty(s,field,{get:()=>value,set:v=>{
                value=v;if(once)return;once=true;
                s.invalidate("retired");
                s.snapshot={...snapshot,sessionEpoch:2};
            }});
            assert.equal(invoke(s,row),false,field);
            assert.equal(s.helper.writes.length,0,field);
            assert.equal(s.pending,0);assert.equal(s.pendingCount,0);assert.equal(s.pendingOwner,null);
            assert.equal(s.pendingVerb,"");assert.equal(s.deadline.running,false);
            assert.equal(s.workspaceUndoRecord,null);
            assert.equal(invoke(s,row),true);
            assert.equal(s.helper.writes.at(-1)?.sessionEpoch,2);
        }
    }
    const {s,row}=fixture();assert.equal(s.send("close",[row],"first"),true);
    let pending=s.pending,nested;
    Object.defineProperty(s,"pending",{get:()=>pending,set:v=>{pending=v;if(v===0)nested=s.send("activate",[row],"nested");}});
    s.complete(true,"ok");
    assert.equal(nested,false);
    assert.equal(s.pending,0);
    assert.equal(s.events.length,1);assert.equal(s.events[0].owner,"first");
    assert.equal(s.send("activate",[row],"second"),true);
    assert.equal(s.pendingCount,1);assert.equal(s.pendingOwner,"second");
    assert.equal(s.pendingVerb,"activate");assert.equal(s.deadline.running,true);
    assert.equal(s.helper.writes.length,2);
});

test("saved VPN profiles decode strictly and address one row by UUID", () => {
    const plain = value => JSON.parse(JSON.stringify(value));
    const home = {uuid: "0b1e8a4e-5c3d-4f6a-9b2c-1d2e3f4a5b6c", name: "Home OpenVPN", kind: "openvpn", state: "inactive"};
    const office = {uuid: "a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d", name: "office WireGuard", kind: "wireguard", state: "active"};
    assert.deepEqual(plain(context.decodeVpnProfiles([home, office])), [home, office]);
    assert.deepEqual(plain(context.decodeVpnProfiles([])), []);
    for (const bad of [null, "x", [home, home], [{...home, uuid: home.uuid.toUpperCase()}], [{...home, name: ""}],
        [{...home, name: "a‮b"}], [{...home, name: "a\nb"}], [{...home, name: "x".repeat(257)}],
        [{...home, kind: "Open VPN"}], [{...home, state: "failed"}], Array.from({length: 65}, () => home)])
        assert.equal(context.decodeVpnProfiles(bad), null);
    assert.deepEqual(plain(context.decodeVpnProfiles([{...home, name: "한".repeat(256)}]))[0].name.length, 256);
    assert.equal(context.vpnKindLabel("openvpn"), "OpenVPN");
    assert.equal(context.vpnKindLabel("wireguard"), "WireGuard");
    assert.equal(context.vpnKindLabel("other"), "VPN");
    assert.equal(context.vpnKindLabel("__proto__"), "VPN");
    assert.equal(context.vpnVerb(home), "vpn-connect");
    assert.equal(context.vpnVerb(office), "vpn-disconnect");
    assert.equal(context.vpnVerb({...home, state: "activating"}), "vpn-disconnect");
    assert.equal(context.vpnVerb({...home, state: "deactivating"}), "");
    assert.equal(context.vpnVerb(null), "");
    // A tap made on a row that has since changed state does nothing.
    assert.equal(context.vpnTarget([home, office], home), home);
    assert.equal(context.vpnTarget([home, office], {...home, state: "active"}), null);
    assert.equal(context.vpnTarget([office], home), null);
    assert.equal(context.vpnTarget(null, home), null);
    assert.equal(context.radioService("vpn-connect"), "network");
    assert.equal(context.radioService("vpn-disconnect"), "network");
    assert.equal(context.validDeviceSetting("vpn-connect", home.uuid), true);
    assert.equal(context.validDeviceSetting("vpn-disconnect", home.uuid.toUpperCase()), false);
    assert.equal(context.validDeviceSetting("vpn-connect", "Home OpenVPN"), false);
});

test("VPN action results need the daemon's own observation and name the failure in Korean", () => {
    const uuid = "0b1e8a4e-5c3d-4f6a-9b2c-1d2e3f4a5b6c";
    const value = state => ({wifi: {enabled: true, name: "Cafe"}, radioControl: true, radioSetting: true, vpnControl: true,
        vpn: [{uuid, name: "Home", kind: "openvpn", state}]});
    const r = (ok, error, state) => ({version: 1, kind: "device-action", service: "network", ok, error, value: value(state)});
    assert.equal(context.radioResult(r(true, "", "active"), "vpn-connect", uuid).ok, true);
    assert.equal(context.radioResult(r(true, "", "activating"), "vpn-connect", uuid), null);
    assert.equal(context.radioResult(r(true, "", "inactive"), "vpn-disconnect", uuid).ok, true);
    assert.equal(context.radioResult(r(true, "", "active"), "vpn-disconnect", uuid), null);
    assert.equal(context.radioResult(r(true, "", "active"), "vpn-connect", "a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d"), null);
    assert.equal(context.radioResult({...r(true, "", "active"), service: "bluetooth"}, "vpn-connect", uuid), null);
    const secrets = context.radioResult(r(false, "no-secrets", "inactive"), "vpn-connect", uuid);
    assert.equal(secrets.ok, false);
    assert.equal(secrets.error, "no-secrets");
    assert.match(secrets.message, /배포판의 네트워크 설정 도구/);
    const timeout = context.radioResult(r(false, "timeout", "activating"), "vpn-connect", uuid);
    assert.match(timeout.message, /취소/);
    const odd = context.radioResult(r(false, "weird", "inactive"), "vpn-disconnect", uuid);
    assert.equal(odd.error, "failed");
    assert.equal(odd.message, "VPN 연결을 끊지 못했습니다.");
    // A failed VPN read still lets a failure reply through.
    const unreadable = {version: 1, kind: "device-action", service: "network", ok: false, error: "unavailable",
        value: {wifi: {enabled: true, name: "Cafe"}, radioControl: true, radioSetting: true, vpnControl: false, vpn: null}};
    assert.equal(context.radioResult(unreadable, "vpn-connect", uuid).message, "NetworkManager에 연결할 수 없습니다.");
    for (const error of ["no-secrets", "login-failed", "vpn-timeout", "service-failed", "dependency-failed", "vpn-failed",
        "timeout", "target-unavailable", "rejected", "unavailable", "expired", "unconfirmed", "invalid-action"])
        assert.match(context.vpnResultMessage("vpn-connect", error), /[가-힣]/);
});

// Rows as `marshmallow-daemon --helper external-storage` lists one USB drive
// with a LUKS container (sdc1) and the filesystem it opens (dm_2d0).
const vaultDrive = "e".repeat(64);
function vaultRows(state) {
    const token = n => String(n).repeat(64);
    const drive = {driveKey:vaultDrive,canPowerOff:true,readyToRemove:state === "locked"};
    const container = {device:"sdc1",label:"sdc1",mounted:false,url:"",encrypted:true,encryption:"luks",...drive,
        locked:state === "locked"};
    if (state === "locked") return [{...container,unlockToken:token(1),powerOffToken:token(4)}];
    const mounted = state === "mounted";
    return [{...container,cleartextDevice:"dm_2d0",cleartextMounted:mounted,lockToken:token(3)},
        {device:"dm_2d0",label:"비밀",mounted,url:mounted ? "file:///run/media/u/비밀" : "",encrypted:true,encryption:"luks",
            backingDevice:"sdc1",...drive,...(mounted ? {openToken:token(5),unmountToken:token(6)} : {mountToken:token(2)})}];
}

test("encrypted storage rows offer only what their lock state allows", () => {
    const token = n => String(n).repeat(64);
    const rows = state => context.externalStorageRows({rows:vaultRows(state),truncated:false}).rows;
    const [locked] = rows("locked");
    assert.equal(locked.locked,true);
    assert.equal(locked.unlockToken,token(1));
    assert.equal(locked.powerOffToken,token(4));
    assert.equal(locked.powerOffShown,true);
    assert.equal("mountToken" in locked || "lockToken" in locked,false);
    assert.equal(context.externalStorageState(locked),"암호화됨 · 잠김");
    // Once unlocked, the opened filesystem stands for its container.
    const mounted = rows("mounted");
    assert.equal(mounted.length,1);
    assert.equal(mounted[0].device,"dm_2d0");
    assert.equal(mounted[0].backing,"sdc1");
    assert.equal(mounted[0].unmountToken,token(6));
    assert.equal("lockToken" in mounted[0] || "powerOffToken" in mounted[0],false, "unmounting it locks the container");
    assert.equal(context.externalStorageState(mounted[0]),"암호화됨 · 잠금 해제됨 · 마운트됨");
    const open = rows("open")[0];
    assert.equal(open.mountToken,token(2));
    assert.equal(open.lockToken,token(3));
    assert.equal(open.lockDevice,"sdc1", "locking names the container");
    assert.equal(context.externalStorageState(open),"암호화됨 · 잠금 해제됨 · 마운트되지 않음");
    // A container whose opened filesystem is not listed is shown with its own lock.
    const alone = context.externalStorageRows({rows:[vaultRows("open")[0]],truncated:false}).rows[0];
    assert.equal(alone.device,"sdc1");
    assert.equal(alone.lockDevice,"sdc1");
    assert.equal(context.externalStorageState(alone),"암호화됨 · 잠금 해제됨");
    assert.equal(context.externalStorageState({device:"sdb1",mounted:true}),"마운트됨");
    // A state that contradicts itself rejects the whole listing.
    const bad = (state, index, patch) => {
        const list = vaultRows(state);
        list[index] = {...list[index], ...patch};
        return context.externalStorageRows({rows:list,truncated:false});
    };
    for (const [state, index, patch] of [["locked",0,{encrypted:false}], ["locked",0,{mounted:true}],
        ["locked",0,{cleartextDevice:"dm_2d0"}], ["open",0,{cleartextDevice:undefined}], ["locked",0,{locked:"yes"}],
        ["open",1,{encrypted:undefined}], ["open",1,{backingDevice:"../sdc1"}], ["open",1,{cleartextMounted:false}],
        ["locked",0,{encryption:"rot13"}], ["locked",0,{driveKey:"drive"}], ["locked",0,{readyToRemove:1}]])
        assert.equal(bad(state,index,patch),null,JSON.stringify([state,index,patch]));
    // Power off is shown once for a drive with several rows, never while one is mounted.
    const ready = {driveKey:vaultDrive,canPowerOff:true,readyToRemove:true,powerOffToken:token(7)};
    const both = context.externalStorageRows({rows:[
        {device:"sdb1",label:"A",mounted:false,url:"",...ready},
        {device:"sdb2",label:"B",mounted:false,url:"",...ready},
        {device:"sdb3",label:"C",mounted:false,url:"",...ready,readyToRemove:false},
        {device:"sdb4",label:"D",mounted:false,url:"",...ready,canPowerOff:false}],truncated:false}).rows;
    assert.equal(JSON.stringify(both.map(row => row.powerOffShown)),"[true,false,null,null]");
    assert.equal(both[3].powerOffUnsupported,true);
    // Rows from a bridge without these fields decode as before.
    assert.deepEqual(JSON.parse(JSON.stringify(context.externalStorageRows({rows:[{device:"sdb1",label:"USB",mounted:false,url:""}],
        truncated:false}))), {rows:[{device:"sdb1",label:"USB",mounted:false,url:""}],truncated:false});
});

test("a passphrase is checked locally only for what the daemon would refuse", () => {
    assert.equal(context.passphraseProblem(""),"empty");
    assert.equal(context.passphraseProblem(null),"empty");
    assert.equal(context.passphraseProblem("correct horse 비밀"),"");
    assert.equal(context.passphraseProblem("가".repeat(170)),"", "510 bytes");
    assert.equal(context.passphraseProblem("가".repeat(171)),"long", "513 bytes");
    assert.equal(context.passphraseProblem("a".repeat(512)),"");
    assert.equal(context.passphraseProblem("a".repeat(513)),"long");
    assert.equal(context.passphraseProblem("tab\there"),"", "cryptsetup accepts a tab");
    for (const bad of ["line\nbreak", "cr\rhere", "nul\u0000", "\ud800x", "x\udc00"])
        assert.equal(context.passphraseProblem(bad),"invalid",JSON.stringify(bad));
    assert.equal(context.passphraseProblem("🙂"),"");
});

test("external storage outcomes keep the form only for a manual retry and never invent safety", () => {
    const outcome = (mode, result, target) => JSON.parse(JSON.stringify(context.externalStorageOutcome(mode, result, target)));
    const decode = state => context.externalStorageRows({rows:vaultRows(state),truncated:false});
    const locked = decode("locked").rows[0];
    const listing = state => ({rows:vaultRows(state),truncated:false});
    let result = outcome("unlock",{ok:true,value:listing("mounted")},locked);
    assert.equal(result.message,"잠금을 해제하고 연결했습니다.");
    assert.equal(result.storage.rows[0].device,"dm_2d0");
    assert.equal(result.keepForm,false);
    for (const [error, text, keep] of [["storage-wrong-passphrase","암호가 맞지 않습니다",true],
        ["storage-auth-cancelled","인증을 취소했습니다",true], ["storage-passphrase","다시 입력하세요",true],
        ["storage-not-authorized","권한이 없습니다",false], ["storage-unlock-failed","잠금을 해제하지 못했습니다",false]]) {
        result = context.externalStorageOutcome("unlock",{ok:false,error},locked);
        assert.equal(result.keepForm,keep,error);
        assert.equal(result.storage,undefined,error);
        assert.ok(result.message.includes(text),error);
    }
    // A system whose UDisks cannot open the volume is named, never the passphrase; retrying is pointless.
    result = context.externalStorageOutcome("unlock",{ok:false,error:"storage-unlock-unsupported"},locked);
    assert.deepEqual([result.storage,result.keepForm,result.message],
        [undefined,false,"이 시스템의 UDisks2는 이 볼륨의 잠금 해제를 지원하지 않습니다."]);
    const bitlocker = context.externalStorageRows({rows:vaultRows("locked").map(row => ({...row,encryption:"bitlocker"})),truncated:false}).rows[0];
    assert.equal(bitlocker.encryption,"bitlocker");
    result = context.externalStorageOutcome("unlock",{ok:false,error:"storage-unlock-unsupported"},bitlocker);
    assert.equal(result.message,"이 시스템의 UDisks2는 이 BitLocker 볼륨의 잠금 해제를 지원하지 않습니다.");
    assert.equal(result.keepForm,false);
    // A reply that does not show the opened filesystem mounted is not a success.
    for (const value of [listing("locked"), listing("open")]) {
        result = outcome("unlock",{ok:true,value},locked);
        assert.equal(result.storage,null);
        assert.ok(result.message.includes("확인하지 못했습니다"));
    }
    result = outcome("unlock",{ok:false,error:"storage-unlocked-not-mounted",value:listing("open")},locked);
    assert.equal(result.storage.rows[0].lockToken,"3".repeat(64));
    assert.ok(result.message.includes("연결하지 못했습니다"));
    // Unmounting an opened filesystem is confirmed only once its container is locked again.
    const opened = decode("mounted").rows[0];
    result = outcome("unmount",{ok:true,value:listing("locked")},opened);
    assert.equal(result.message,"마운트를 해제하고 다시 잠갔습니다. 빼기 전에 전원 끄기를 누르세요.");
    result = outcome("unmount",{ok:true,value:listing("open")},opened);
    assert.equal(result.storage,null);
    result = outcome("unmount",{ok:false,error:"storage-relock-failed",value:listing("open")},opened);
    assert.equal(result.storage.rows[0].lockToken,"3".repeat(64));
    assert.ok(result.message.includes("다시 잠그지 못했습니다"));
    result = context.externalStorageOutcome("unmount",{ok:false,error:"storage-busy"},opened);
    assert.equal(result.storage,undefined);
    assert.ok(result.message.startsWith("사용 중인 파일이 있어 꺼낼 수 없습니다"));
    const plain = {device:"sdb1",label:"USB",mounted:true,url:"file:///run/media/u/USB",unmountToken:"a".repeat(64)};
    result = outcome("unmount",{ok:true,value:{rows:[{device:"sdb1",label:"USB",mounted:false,url:""}],truncated:false}},plain);
    assert.equal(result.message,"마운트 해제를 확인했습니다. 장치를 빼려면 파일 관리자에서 안전하게 제거하세요.");
    result = outcome("unmount",{ok:true,value:{rows:[{device:"sdb1",label:"USB",mounted:false,url:"",
        canPowerOff:false,readyToRemove:true}],truncated:false}},plain);
    assert.equal(result.message,"마운트 해제를 확인했습니다. 이 장치는 전원 끄기를 지원하지 않습니다.");
    result = outcome("lock",{ok:true,value:listing("locked")},decode("open").rows[0]);
    assert.ok(result.message.startsWith("다시 잠갔습니다."));
    // Only a confirmed power-off says the drive may be unplugged.
    const powered = {rows:[{device:"sdb1",label:"USB",mounted:false,url:""}],truncated:false,poweredOff:true};
    result = outcome("poweroff",{ok:true,value:powered},locked);
    assert.equal(result.message,"이제 뽑아도 됩니다.");
    for (const failed of [{ok:true,value:{rows:[],truncated:false}},{ok:true,value:{...listing("locked"),poweredOff:true}},
        {ok:false,error:"storage-power-off-failed"},{ok:false,error:"storage-power-off-unsupported"},{ok:false,error:"storage-busy"},
        {ok:false,error:"storage-not-ready",value:listing("open")},{ok:false,error:"timeout"}]) {
        const text = context.externalStorageOutcome("poweroff",failed,locked).message;
        assert.ok(!text.includes("뽑아도"),JSON.stringify(failed));
    }
    assert.ok(context.externalStorageOutcome("poweroff",{ok:true,value:powered},{device:"sdc1"}).message.includes("확인하지 못했습니다"),
        "a target without its drive cannot be confirmed");
    assert.ok(context.externalStorageOutcome("poweroff",{ok:false,error:"storage-power-off-unsupported"},locked)
        .message.includes("지원하지 않습니다"));
});
