// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const {test} = require("node:test");
const logic = require("./qml_js_loader")("AppManagementLogic.js");
// Values from the module's own realm, compared by content.
const plain = value => JSON.parse(JSON.stringify(value));

const firefox = () => ({appId: "org.mozilla.firefox", ref: "app/org.mozilla.firefox/x86_64/stable", name: "Firefox",
    version: "133.0.3", origin: "flathub", installation: "system", installedBytes: 272100000, updateAvailable: true,
    update: {downloadBytes: 71000000, installedBytes: 275300000}});
const calculator = () => ({appId: "org.gnome.Calculator", ref: "app/org.gnome.Calculator/x86_64/stable", name: "계산기",
    version: "47.1", origin: "flathub", installation: "user", installedBytes: 5900000, updateAvailable: false, update: null});
const reply = () => ({schemaVersion: 1, apps: [firefox(), calculator()], skipped: 0, truncated: false,
    updates: {state: "ok", source: "cache", count: 1}});

test("only replies the daemon sends are accepted", () => {
    assert.ok(logic.validApps(reply()));
    assert.ok(logic.validApps({apps: [], skipped: 0, truncated: false, updates: {state: "failed", source: "network"}}));
    for (const mutate of [
        r => r.apps[0].appId = "org.mozilla", r => r.apps[0].appId = "org.moz illa.firefox", r => r.apps[0].appId = "-x.y.z",
        r => r.apps[0].ref = "app/org.example.Other/x86_64/stable", r => r.apps[0].ref = "runtime/org.mozilla.firefox/x86_64/stable",
        r => r.apps[0].ref = "app/org.mozilla.firefox/x86_64/-stable", r => r.apps[0].ref = "app/org.mozilla.firefox/x86_64",
        r => r.apps[0].installation = "system (extra)", r => r.apps[0].installedBytes = -1, r => r.apps[0].installedBytes = 1.5,
        r => r.apps[0].name = "", r => r.apps[0].name = "Fire\u202efox", r => r.apps[0].origin = "bad remote",
        r => r.apps[0].update = null, r => r.apps[1].update = {downloadBytes: 1, installedBytes: 1},
        r => r.apps[0].updateAvailable = "yes", r => r.updates.state = "installing", r => r.updates.source = "web",
        r => r.updates.count = -1, r => r.skipped = -1, r => r.truncated = "no", r => delete r.updates,
        // Unknown updates are never reported per app.
        r => r.updates = {state: "timeout", source: "network"},
    ]) {
        const value = reply();
        mutate(value);
        assert.equal(logic.validApps(value), null, String(mutate));
    }
    const unknown = reply();
    unknown.updates = {state: "timeout", source: "network"};
    for (const app of unknown.apps) { app.updateAvailable = null; app.update = null; }
    assert.ok(logic.validApps(unknown));
    const noRef = reply();
    noRef.apps[0].ref = null;
    assert.ok(logic.validApps(noRef));
    for (const bad of [null, [], "ok", {}]) assert.equal(logic.validApps(bad), null);
});

test("rows read as plain Korean with origin, installation and size", () => {
    const list = logic.validApps(reply());
    assert.equal(logic.summaryText(list), "Flatpak 앱 2개 · 업데이트 1개");
    assert.equal(logic.detailText(list.apps[0]), "flathub에서 받음 · 시스템 설치 · 272.1 MB");
    assert.equal(logic.detailText({...calculator(), origin: null, installedBytes: null, installation: "other"}),
                 "출처 알 수 없음 · 관리자가 지정한 설치");
    assert.equal(logic.updateText(list.apps[0]), "업데이트 있음 · 내려받기 약 71.0 MB");
    assert.equal(logic.updateText(list.apps[1]), "");
    assert.equal(logic.title({...calculator(), name: null}), "org.gnome.Calculator");
    assert.ok(logic.updatesText(list).includes("이미 받아 둔 정보"));
    assert.ok(logic.updatesText({...list, updates: {state: "ok", source: "network", count: 1}}).startsWith("방금"));
    assert.ok(logic.updatesText({...list, updates: {state: "timeout", source: "network"}}).includes("제때 응답하지"));
    assert.equal(logic.summaryText({...list, updates: {state: "failed", source: "cache"}}), "Flatpak 앱 2개 · 업데이트 확인 안 됨");
    assert.equal(logic.summaryText({...list, apps: []}), "설치된 Flatpak 앱이 없습니다.");
    assert.equal(logic.limitsText({...list, truncated: true, skipped: 2}),
                 "앱이 많아 처음 1000개만 표시합니다. 정보를 읽지 못한 앱 2개는 표시하지 않습니다.");
    assert.equal(logic.appKey(list.apps[0]), "app/org.mozilla.firefox/x86_64/stable@system");
    assert.equal(logic.findApp(list, "app/org.gnome.Calculator/x86_64/stable@user").name, "계산기");
    assert.equal(logic.findApp(list, "app/org.gnome.Calculator/x86_64/stable@system"), null);
});

test("only user and system copies with a ref can be changed", () => {
    assert.ok(logic.changeable(firefox()));
    assert.ok(!logic.changeable({...firefox(), installation: "other"}));
    assert.ok(!logic.changeable({...firefox(), ref: null}));
    assert.ok(logic.unchangeableText({...firefox(), installation: "other"}).includes("관리자가 지정한"));
    assert.equal(logic.unchangeableText(firefox()), "");
    const list = logic.validApps(reply());
    list.apps.push({...firefox(), installation: "other"});
    assert.deepEqual(plain(logic.updatable(list).map(app => app.installation)), ["system"]);
});

test("removal states where the app data stays or that it goes", () => {
    const app = firefox();
    assert.equal(logic.removeQuestion(app), "Firefox(org.mozilla.firefox, 시스템 설치)을(를) 제거할까요?");
    assert.ok(logic.dataText(app, false).includes("~/.var/app/org.mozilla.firefox에 그대로 남습니다"));
    assert.ok(logic.dataText(app, true).includes("되돌릴 수 없습니다"));
    assert.ok(logic.authText(app).includes("관리자 암호"));
    assert.equal(logic.authText(calculator()), "");
    assert.equal(logic.removeResult(app, false), "Firefox을(를) 제거했습니다. 앱 데이터는 ~/.var/app/org.mozilla.firefox에 남아 있습니다.");
    assert.ok(logic.removeResult(app, true).endsWith("앱 데이터도 삭제했습니다."));
});

test("update runs report progress, a stop and a cancel without retrying", () => {
    assert.equal(logic.progressText(firefox(), 0, 1), "Firefox 업데이트 중…");
    assert.equal(logic.progressText(firefox(), 1, 3), "Firefox 업데이트 중… (3개 중 2번째)");
    assert.equal(logic.updateResult(1, 1, null, "", false), "업데이트를 마쳤습니다.");
    assert.equal(logic.updateResult(3, 3, null, "", false), "앱 3개를 업데이트했습니다.");
    assert.equal(logic.updateResult(1, 3, firefox(), "인증을 취소했습니다.", false),
                 "Firefox 업데이트 실패: 인증을 취소했습니다. 완료 1개. 남은 1개는 진행하지 않았습니다.");
    assert.ok(logic.updateResult(0, 2, null, "", true).startsWith("업데이트를 취소했습니다."));
    assert.ok(logic.changeFailure({ok: false, error: "timeout"}).includes("중단"));
    assert.equal(logic.changeFailure({ok: false, error: "flatpak-update-failed", message: "업데이트하지 못했습니다."}), "업데이트하지 못했습니다.");
    assert.equal(logic.changeFailure({ok: false, error: "process-exit"}), "작업을 마치지 못했습니다.");
    assert.ok(logic.listFailure({ok: false, error: "timeout"}).includes("늦습니다"));
});

const permissions = () => ({schemaVersion: 1, appId: "org.mozilla.firefox", installation: "system",
    filesystems: {host: null, hostSystem: "ro", home: "rw", homeFolders: 3, otherPaths: 0},
    network: true, ipc: true,
    sockets: {x11: false, fallbackX11: true, wayland: true, pulseaudio: true, sessionBus: false, systemBus: false,
              sshAuth: false, pcsc: false, cups: true, gpgAgent: false, inheritWaylandSocket: false},
    devices: {all: false, gpu: true, input: false, usb: false, kvm: false, shm: false},
    features: {devel: false, multiarch: false, bluetooth: false, canbus: false, perAppDevShm: false},
    dbus: {sessionTalk: 2, sessionOwn: 1, systemTalk: 0, systemOwn: 0}, unknown: 0, highlights: ["home-files"]});

test("permissions read as plain Korean and mark broad access", () => {
    const found = logic.validPermissions(permissions(), "org.mozilla.firefox");
    assert.ok(found);
    const lines = logic.permissionLines(found);
    assert.deepEqual(plain(lines.map(line => line.text)), [
        "운영체제 폴더 읽기", "홈 폴더 전체 읽기·쓰기", "홈 안의 지정된 폴더 3곳", "인터넷과 네트워크 사용",
        "화면에 창 표시(Wayland)", "Wayland를 못 쓸 때 X11로 창 표시", "소리 재생과 마이크 사용",
        "그래픽 가속(GPU) 사용", "프린터 사용", "지정된 서비스와 통신(세션 2개, 시스템 0개)", "서비스 이름 1개 사용",
        "다른 프로그램과 메모리 공유(IPC)"]);
    assert.deepEqual(plain(lines.filter(line => line.caution).map(line => line.text)), ["홈 폴더 전체 읽기·쓰기"]);
    const broad = permissions();
    Object.assign(broad.filesystems, {host: "rw", home: null, homeFolders: 0});
    Object.assign(broad.sockets, {x11: true, sessionBus: true});
    broad.devices.all = true;
    broad.features.devel = true;
    broad.unknown = 2;
    const cautions = logic.permissionLines(logic.validPermissions(broad, "org.mozilla.firefox")).filter(line => line.caution);
    assert.deepEqual(plain(cautions.map(line => line.text)), ["컴퓨터의 모든 파일 읽기·쓰기", "X11로 창 표시(다른 창의 입력을 엿볼 수 있음)",
        "모든 장치 사용(카메라·USB 장치 등)", "세션 버스 전체 접근(다른 앱과 제한 없이 통신)", "개발 도구 권한(다른 프로그램 추적 등)",
        "해석하지 못한 권한 2개"]);
    const none = permissions();
    none.filesystems = {host: null, hostSystem: null, home: null, homeFolders: 0, otherPaths: 0};
    none.network = none.ipc = false;
    for (const group of [none.sockets, none.devices, none.features]) for (const key in group) group[key] = false;
    none.dbus = {sessionTalk: 0, sessionOwn: 0, systemTalk: 0, systemOwn: 0};
    assert.deepEqual(plain(logic.permissionLines(logic.validPermissions(none, "org.mozilla.firefox"))),
                     [{text: "따로 요청한 권한이 없습니다.", caution: false}]);
    assert.equal(logic.validPermissions(permissions(), "org.gnome.Calculator"), null, "another app's answer");
    for (const mutate of [p => p.filesystems.home = "write", p => p.network = 1, p => delete p.sockets.cups,
                          p => p.dbus.sessionTalk = -1, p => p.unknown = null]) {
        const value = permissions();
        mutate(value);
        assert.equal(logic.validPermissions(value, "org.mozilla.firefox"), null, String(mutate));
    }
});

test("the app manager is the desktop's own detected entry, then any other", () => {
    const store = logic.validStore({schemaVersion: 1, preferred: "plasma-discover", flatpak: {state: "ok"}, managers: [
        {id: "gnome-software", desktopId: "org.gnome.Software.desktop", executable: true, openable: true},
        {id: "plasma-discover", desktopId: "org.kde.discover.desktop", executable: true, openable: true},
        {id: "snap-store", desktopId: null, executable: true, openable: false}]});
    assert.ok(store);
    const entries = [{id: "firefox", name: "Firefox"}, {id: "org.gnome.Software", name: "소프트웨어"},
                     {id: "org.kde.discover", name: "Discover"}];
    assert.equal(logic.managerEntry(store, entries).name, "Discover");
    assert.equal(logic.managerEntry(store, entries.slice(0, 2)).name, "소프트웨어");
    assert.equal(logic.managerEntry(store, [{id: "org.kde.discover", name: "숨김", noDisplay: true}]), null);
    assert.equal(logic.managerEntry({...store, managers: []}, entries), null);
    assert.equal(logic.managerEntry(null, entries), null);
    assert.equal(logic.managerName({id: "x", name: "a\u202eb"}), "");
    for (const bad of [{managers: [], preferred: 3}, {managers: [{id: "x", desktopId: "../x.desktop", openable: true}], preferred: null},
                       {managers: "x", preferred: null}]) assert.equal(logic.validStore(bad), null);
});
