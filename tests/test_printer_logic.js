// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const test = require("node:test");
const context = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, "../companion-shell/PrinterLogic.js"), "utf8")
    .replace(/^\.pragma library\s*$/m, ""), context);
const plain = value => JSON.parse(JSON.stringify(value));
const token = "0a".repeat(32);
const printer = {name: "Office", description: "사무실", location: "", state: "idle", message: "", reasons: [], isDefault: true};
const job = {id: 12, printer: "Office", size: 1024, submitted: {month: 12, day: 13, hour: 9, minute: 5}, cancelToken: token};
const listing = {scheduler: "running", printers: [printer], printersTruncated: false, skippedPrinters: 0,
    jobs: [job], jobsTruncated: false, otherJobs: 0, canCancel: true};

test("tool probes are exact", () => {
    assert.deepEqual(plain(context.decodeTools({available: true, canCancel: true, managerApp: false})),
        {available: true, canCancel: true, managerApp: false});
    // No cancelling without listing.
    assert.equal(context.decodeTools({available: false, canCancel: true, managerApp: true}).canCancel, false);
    for (const bad of [null, {}, {available: "yes", canCancel: true, managerApp: true}, {available: true, canCancel: true}])
        assert.equal(context.decodeTools(bad), null);
});

test("a listing is validated as a whole", () => {
    const decoded = plain(context.decodeList(listing));
    assert.equal(decoded.running, true);
    assert.equal(decoded.printers[0].name, "Office");
    assert.equal(decoded.jobs[0].cancelToken, token);
    // Korean and unusual queue names are kept.
    assert.ok(context.decodeList({...listing, printers: [{...printer, name: "프린터-한글_2.x+y"}]}));
    const broken = [
        {...listing, scheduler: "maybe"},
        {...listing, printers: [{...printer, name: "-opt"}]},
        {...listing, printers: [{...printer, name: "a b"}]},
        {...listing, printers: [{...printer, name: "a/b"}]},
        {...listing, printers: [{...printer, description: "a\u202eb"}]},
        {...listing, printers: [{...printer, state: "busy"}]},
        {...listing, printers: [{...printer, reasons: ["Media-Jam"]}]},
        {...listing, printers: [printer, {...printer, name: "OFFICE"}]},
        {...listing, printers: [printer, {...printer, name: "Other"}]},
        {...listing, jobs: [job, job]},
        {...listing, jobs: [{...job, id: 0}]},
        {...listing, jobs: [{...job, size: -1}]},
        {...listing, jobs: [{...job, submitted: {month: 13, day: 1, hour: 0, minute: 0}}]},
        {...listing, jobs: [{...job, cancelToken: "x"}]},
        {...listing, canCancel: false},
        {...listing, otherJobs: -1}];
    for (const bad of broken) assert.equal(context.decodeList(bad), null, JSON.stringify(bad));
    // Without the cancel tool a job is listed but offers nothing.
    const { cancelToken, ...listed } = job;
    assert.equal(context.decodeList({...listing, canCancel: false, jobs: [listed]}).jobs[0].cancelToken, "");
    assert.equal(context.decodeList({...listing, jobs: [{...job, submitted: null}]}).jobs[0].submitted, null);
});

test("printer states read as 대기, 인쇄 중, 중지됨 or 오류 with a reason", () => {
    const status = row => plain(context.printerStatus({...printer, ...row}));
    assert.deepEqual(status({}), {kind: "idle", label: "대기", detail: ""});
    assert.deepEqual(status({state: "printing", message: "Sending data to printer."}),
        {kind: "printing", label: "인쇄 중", detail: "Sending data to printer."});
    assert.deepEqual(status({state: "stopped", reasons: ["paused"], message: "Paused"}),
        {kind: "stopped", label: "중지됨", detail: "일시 중지됨 · Paused"});
    assert.deepEqual(status({state: "stopped"}), {kind: "stopped", label: "중지됨", detail: "이유를 알 수 없음"});
    assert.deepEqual(status({reasons: ["media-empty-error", "toner-low-warning"]}),
        {kind: "error", label: "오류", detail: "용지 없음 · 토너 부족"});
    assert.deepEqual(status({state: "printing", reasons: ["offline-report"], message: "Unable to connect"}),
        {kind: "error", label: "오류", detail: "오프라인 · Unable to connect"});
    assert.deepEqual(status({reasons: ["something-new-error"]}), {kind: "error", label: "오류", detail: "기타 문제"});
    assert.deepEqual(status({reasons: ["hold-new-jobs"]}), {kind: "idle", label: "대기", detail: "새 작업 보류 중"});
    assert.deepEqual(status({state: "unknown"}), {kind: "unknown", label: "상태 알 수 없음", detail: ""});
    // Unknown warnings are not shown as words nobody can read.
    assert.deepEqual(status({reasons: ["vendor-thing-warning"]}), {kind: "idle", label: "대기", detail: ""});
});

test("jobs read in Korean and a cancel needs the exact row", () => {
    assert.equal(context.jobSummary(job), "작업 12 · Office · 1KB · 12월 13일 09:05");
    assert.equal(context.jobSummary({...job, size: 0, submitted: null}), "작업 12 · Office · 0B");
    assert.equal(context.sizeLabel(999), "999B");
    assert.equal(context.sizeLabel(123456789), "123MB");
    assert.equal(context.sizeLabel(1500000), "1.5MB");
    const list = context.decodeList(listing);
    assert.equal(context.cancellableJob(list, 12, token).id, 12);
    assert.equal(context.cancellableJob(list, 12, "ff".repeat(32)), null);
    assert.equal(context.cancellableJob(list, 13, token), null);
    assert.equal(context.cancellableJob(null, 12, token), null);
    assert.equal(context.cancellableJob({...list, canCancel: false}, 12, token), null);
});

test("messages name the cause in Korean", () => {
    assert.match(context.listMessage("printers-unavailable"), /lpstat/);
    assert.match(context.cancelMessage("print-job-changed"), /바뀌었습니다/);
    assert.match(context.cancelMessage("print-cancel-failed"), /취소하지 못했습니다/);
    assert.match(context.manageMessage({ok: true, value: {opened: "web"}}), /웹 관리/);
    assert.match(context.manageMessage({ok: true, value: {opened: "app"}}), /열었습니다/);
    assert.match(context.manageMessage({ok: false, error: "printer-manager-unavailable"}), /설치하세요/);
    assert.match(context.manageMessage(null), /열지 못했습니다/);
});
