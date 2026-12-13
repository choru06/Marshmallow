// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const {test} = require("node:test");
const logic = require("./qml_js_loader")("SystemUpdatesLogic.js");

const ok = () => ({packages: {state: "ok", count: 12, security: 3, refreshedAgo: 7200},
                   firmware: {state: "ok", count: 1, rebootPending: false}});

test("only replies the daemon sends are accepted", () => {
    assert.ok(logic.validStatus(ok()));
    assert.ok(logic.validStatus({packages: {state: "absent"}, firmware: {state: "timeout"}}));
    assert.ok(logic.validStatus({packages: {state: "ok", count: 0, security: 0, refreshedAgo: null},
                                 firmware: {state: "failed"}}));
    for (const mutate of [
        r => r.packages.count = -1, r => r.packages.count = 1.5, r => r.packages.count = "12",
        r => r.packages.security = 13, r => r.packages.refreshedAgo = -5, r => r.packages.refreshedAgo = 4294967295,
        r => delete r.packages.refreshedAgo, r => r.packages.state = "installing", r => r.firmware.count = null,
        r => r.firmware.rebootPending = "no", r => r.firmware.state = "", r => delete r.firmware,
    ]) {
        const reply = ok();
        mutate(reply);
        assert.equal(logic.validStatus(reply), null, String(mutate));
    }
    for (const bad of [null, [], "ok", 3, {}]) assert.equal(logic.validStatus(bad), null);
});

test("counts, security updates and reasons read as Korean sentences", () => {
    const status = ok();
    assert.equal(logic.packageText(status.packages), "시스템 업데이트 12개(보안 3개)");
    assert.equal(logic.packageText({state: "ok", count: 4, security: 0, refreshedAgo: null}), "시스템 업데이트 4개");
    assert.equal(logic.packageText({state: "ok", count: 0, security: 0, refreshedAgo: 5}), "시스템 업데이트 없음");
    assert.match(logic.packageText({state: "absent"}), /PackageKit이 없어/);
    assert.match(logic.packageText({state: "timeout"}), /제때 응답하지/);
    assert.match(logic.packageText({state: "failed"}), /확인하지 못했습니다/);
    assert.match(logic.packageText(null), /확인되지 않음/);
    assert.equal(logic.firmwareText(status.firmware), "펌웨어 업데이트 1개");
    assert.equal(logic.firmwareText({state: "ok", count: 0, rebootPending: true}), "펌웨어 업데이트 없음");
    assert.match(logic.firmwareText({state: "absent"}), /fwupd가 없어/);
    assert.equal(logic.rebootText(status.firmware), "");
    assert.match(logic.rebootText({state: "ok", count: 0, rebootPending: true}), /재시작/);
    assert.equal(logic.rebootText({state: "failed"}), "");
});

test("refresh age and check time", () => {
    assert.equal(logic.refreshedText(ok().packages), "패키지 목록 갱신: 2시간 전");
    assert.equal(logic.refreshedText({state: "ok", count: 0, security: 0, refreshedAgo: null}), "패키지 목록 갱신: 알 수 없음");
    assert.equal(logic.refreshedText({state: "absent"}), "");
    assert.deepEqual([0, 59, 60, 3599, 3600, 86399, 86400, 864000].map(logic.ageText),
        ["방금", "방금", "1분 전", "59분 전", "1시간 전", "23시간 전", "1일 전", "10일 전"]);
    assert.equal(logic.ageText(-1), "알 수 없음");
    assert.equal(logic.checkedText(new Date(2026, 11, 13, 9, 5)), "확인 시각 09:05");
    assert.equal(logic.checkedText(new Date(NaN)), "");
    assert.equal(logic.checkedText(null), "");
});

test("the preferred installed update tool is offered, never a hidden or unknown entry", () => {
    const discover = {id: "org.kde.discover", name: "Discover"};
    const software = {id: "org.gnome.Software", name: "소프트웨어"};
    const updater = {id: "update-manager", name: "소프트웨어 업데이트"};
    assert.equal(logic.updateTool([{id: "firefox", name: "Firefox"}, discover, software]), software);
    assert.equal(logic.updateTool([discover, updater, software]), updater);
    assert.equal(logic.updateTool([{id: "update-manager", name: "숨김", noDisplay: true}, discover]), discover);
    assert.equal(logic.updateTool([{id: "org.gnome.Software.desktop"}, {id: "gnome-terminal"}]), null);
    assert.equal(logic.updateTool(null), null);
    assert.equal(logic.toolText(discover), "Discover 열기");
    assert.equal(logic.toolText({id: "mintupdate", name: "bad\u202ename"}), "업데이트 도구 열기");
    assert.match(logic.toolText(null), /찾지 못했습니다/);
});
