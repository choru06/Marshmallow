.pragma library
// SPDX-License-Identifier: MIT
// Printers and this user's print jobs from `marshmallow-daemon --helper printers`.
// Every reply is validated here before it reaches the card; anything outside
// the fixed vocabulary is refused rather than shown.

const unsafeText = /[\x00-\x1f\x7f-\x9f\u00ad\u061c\u180e\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff]/;

function own(object, key) { return object !== null && typeof object === "object" && Object.prototype.hasOwnProperty.call(object, key); }
function text(value, least, most) {
    return typeof value === "string" && value.length >= least && value.length <= most && !unsafeText.test(value);
}
function count(value, most) { return Number.isInteger(value) && value >= 0 && value <= most; }
function queueName(value) { return text(value, 1, 127) && !/[\s/\\#?'"]/.test(value) && value[0] !== "-"; }

function decodeTools(value) {
    if (!value || typeof value !== "object" || typeof value.available !== "boolean"
            || typeof value.canCancel !== "boolean" || typeof value.managerApp !== "boolean") return null;
    return {available: value.available, canCancel: value.available && value.canCancel, managerApp: value.managerApp};
}

// Lengths are in UTF-16 units here; the daemon already cut them to 120/160 characters.
function decodePrinter(row) {
    if (!row || typeof row !== "object" || !queueName(row.name) || !text(row.description, 0, 240)
            || !text(row.location, 0, 240) || !text(row.message, 0, 320)
            || !["idle", "printing", "stopped", "unknown"].includes(row.state)
            || typeof row.isDefault !== "boolean" || !Array.isArray(row.reasons) || row.reasons.length > 16
            || !row.reasons.every(reason => typeof reason === "string" && /^[a-z0-9][a-z0-9-]{0,63}$/.test(reason))) return null;
    return {name: row.name, description: row.description, location: row.location, state: row.state,
        message: row.message, reasons: row.reasons.slice(), isDefault: row.isDefault};
}

function decodeJob(row, canCancel) {
    if (!row || typeof row !== "object" || !Number.isInteger(row.id) || row.id < 1 || row.id > 4294967295
            || !queueName(row.printer) || !count(row.size, Number.MAX_SAFE_INTEGER)) return null;
    let submitted = null;
    if (row.submitted !== null) {
        const s = row.submitted;
        if (!s || typeof s !== "object" || !Number.isInteger(s.month) || s.month < 1 || s.month > 12
                || !Number.isInteger(s.day) || s.day < 1 || s.day > 31 || !count(s.hour, 23) || !count(s.minute, 59)) return null;
        submitted = {month: s.month, day: s.day, hour: s.hour, minute: s.minute};
    }
    const job = {id: row.id, printer: row.printer, size: row.size, submitted: submitted, cancelToken: ""};
    if (own(row, "cancelToken")) {
        if (!canCancel || typeof row.cancelToken !== "string" || !/^[0-9a-f]{64}$/.test(row.cancelToken)) return null;
        job.cancelToken = row.cancelToken;
    }
    return job;
}

function decodeList(value) {
    if (!value || typeof value !== "object" || !["running", "stopped"].includes(value.scheduler)
            || !Array.isArray(value.printers) || value.printers.length > 64 || typeof value.printersTruncated !== "boolean"
            || !count(value.skippedPrinters, 100000) || !Array.isArray(value.jobs) || value.jobs.length > 50
            || typeof value.jobsTruncated !== "boolean" || !count(value.otherJobs, 1000000)
            || typeof value.canCancel !== "boolean") return null;
    const printers = [], jobs = [], names = new Set(), ids = new Set();
    let defaults = 0;
    for (const row of value.printers) {
        const printer = decodePrinter(row);
        if (!printer || names.has(printer.name.toLowerCase())) return null;
        names.add(printer.name.toLowerCase());
        if (printer.isDefault) defaults += 1;
        printers.push(printer);
    }
    if (defaults > 1) return null;
    for (const row of value.jobs) {
        const job = decodeJob(row, value.canCancel);
        if (!job || ids.has(job.id)) return null;
        ids.add(job.id);
        jobs.push(job);
    }
    return {running: value.scheduler === "running", printers: printers, printersTruncated: value.printersTruncated,
        skippedPrinters: value.skippedPrinters, jobs: jobs, jobsTruncated: value.jobsTruncated,
        otherJobs: value.otherJobs, canCancel: value.canCancel};
}

// printer-state-reasons keywords (RFC 8011 and CUPS), with their severity suffix removed.
const reasonLabels = {
    "media-empty": "용지 없음", "media-needed": "용지 없음", "media-low": "용지 부족", "media-jam": "용지 걸림",
    "toner-empty": "토너 없음", "toner-low": "토너 부족", "marker-supply-empty": "잉크·토너 없음",
    "marker-supply-low": "잉크·토너 부족", "marker-waste-full": "폐토너·폐잉크 통 가득 참",
    "door-open": "덮개 열림", "cover-open": "덮개 열림", "interlock-open": "덮개 열림",
    "input-tray-missing": "용지함 없음", "output-tray-missing": "출력 용지함 없음", "output-area-full": "출력 용지함 가득 참",
    "offline": "오프라인", "shutdown": "꺼짐", "paused": "일시 중지됨", "moving-to-paused": "일시 중지하는 중",
    "connecting-to-device": "기기에 연결하는 중", "timed-out": "응답 없음", "stopped-partly": "일부 기능 중지",
    "spool-area-full": "인쇄 대기 공간 부족", "hold-new-jobs": "새 작업 보류 중",
    "cups-missing-filter": "드라이버 필터 없음", "cups-insecure-filter": "드라이버 필터 권한 문제",
    "cups-waiting-for-job-completed": "작업 완료 기다리는 중", "other": "기타 문제"
};

function reasonInfo(keyword) {
    const match = /^(.*?)(?:-(error|warning|report))?$/.exec(keyword);
    const base = match[1], severity = match[2] || "";
    const label = own(reasonLabels, base) ? reasonLabels[base] : "";
    // offline is reported, not raised as an error, but nothing can print then.
    const error = severity === "error" || (base === "offline" && severity !== "warning");
    return {base: base, severity: severity, label: label, error: error};
}

// The state shown for one printer: 대기 / 인쇄 중 / 중지됨 / 오류, with the reason in words.
function printerStatus(printer) {
    const infos = printer.reasons.map(reasonInfo);
    const errors = infos.filter(info => info.error);
    const notes = infos.filter(info => !info.error && info.label && info.base !== "paused" && info.base !== "none");
    const named = list => list.map(info => info.label || "기타 문제").filter((label, index, all) => all.indexOf(label) === index);
    let kind, label, reasons;
    if (printer.state === "stopped") {
        kind = "stopped"; label = "중지됨";
        reasons = named(errors).concat(infos.some(info => info.base === "paused") ? ["일시 중지됨"] : []);
    } else if (errors.length) {
        kind = "error"; label = "오류"; reasons = named(errors);
    } else if (printer.state === "printing") {
        kind = "printing"; label = "인쇄 중"; reasons = [];
    } else if (printer.state === "idle") {
        kind = "idle"; label = "대기"; reasons = [];
    } else {
        kind = "unknown"; label = "상태 알 수 없음"; reasons = [];
    }
    const parts = reasons.concat(named(notes).filter(note => !reasons.includes(note)));
    // The scheduler's own message is in English (C locale): keep it, but after the Korean reasons.
    if (printer.message && (kind === "stopped" || kind === "error" || parts.length === 0)) parts.push(printer.message);
    if (kind === "stopped" && parts.length === 0) parts.push("이유를 알 수 없음");
    return {kind: kind, label: label, detail: parts.join(" · ")};
}

function sizeLabel(bytes) {
    // lpstat lists whole kilobytes as bytes; round like a file manager.
    if (bytes < 1000) return bytes + "B";
    const units = ["KB", "MB", "GB", "TB"];
    let value = bytes / 1000, unit = 0;
    while (value >= 1000 && unit < units.length - 1) { value /= 1000; unit += 1; }
    return (value >= 100 ? Math.round(value) : Math.round(value * 10) / 10) + units[unit];
}

function jobSummary(job) {
    const parts = ["작업 " + job.id, job.printer, sizeLabel(job.size)];
    if (job.submitted) {
        const pad = value => (value < 10 ? "0" : "") + value;
        parts.push(job.submitted.month + "월 " + job.submitted.day + "일 " + pad(job.submitted.hour) + ":" + pad(job.submitted.minute));
    }
    return parts.join(" · ");
}

// The job the user confirms must still be the same, cancellable row of the current list.
function cancellableJob(list, id, token) {
    if (!list || !list.canCancel || typeof token !== "string" || !token) return null;
    return list.jobs.find(job => job.id === id && job.cancelToken === token) || null;
}

function listMessage(error) {
    if (error === "printers-unavailable") return "CUPS 인쇄 도구(lpstat)가 없어 프린터를 확인할 수 없습니다.";
    return "프린터 상태를 확인하지 못했습니다. 다시 확인하세요.";
}

function cancelMessage(error) {
    switch (error) {
    case "print-job-changed": return "인쇄 작업이 이미 끝났거나 바뀌었습니다. 목록을 다시 확인하세요.";
    case "print-cancel-failed": return "인쇄 작업을 취소하지 못했습니다. 인쇄 서비스 상태를 확인하세요.";
    case "print-cancel-unavailable": return "CUPS 취소 도구(cancel)가 없어 작업을 취소할 수 없습니다.";
    case "print-cancel-unconfirmed": return "취소 결과를 확인하지 못했습니다. 목록을 다시 확인하세요.";
    default: return "취소 결과를 확인하지 못했습니다. 목록을 다시 확인하세요.";
    }
}

function manageMessage(result) {
    if (result && result.ok && result.value && result.value.opened === "web")
        return "CUPS 웹 관리 화면을 열었습니다. 열리지 않으면 CUPS 웹 인터페이스가 켜져 있는지 확인하세요.";
    if (result && result.ok) return "프린터 관리 도구를 열었습니다.";
    if (result && result.error === "printer-manager-unavailable")
        return "프린터 관리 도구가 없습니다. 배포판의 프린터 설정 도구(system-config-printer 등)를 설치하세요.";
    return "프린터 관리 도구를 열지 못했습니다. 다시 시도하세요.";
}
