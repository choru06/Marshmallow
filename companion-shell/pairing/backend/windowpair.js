// Loaded for one request. Window captions never enter executable code.
"use strict";

const service = "org.marshmallow.WindowPairing";
const path = "/org/marshmallow/WindowPairing";
const iface = service + ".Request1";
const keys = ["x", "y", "width", "height"];
const ratios = ["1:1", "2:1", "1:2"];
const idPattern = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;
let receiver;
let timer;
let selectedKey;
let finished = false;

function reject(code, message) {
    const problem = new Error(message);
    problem.code = code;
    throw problem;
}

function failure(problem) {
    if (problem.code)
        return { ok: false, code: problem.code, message: problem.message };
    console.warn("Marshmallow window pairing:", String(problem));
    return { ok: false, code: "api", message: "이 KWin에서 창의 상태나 배치 API를 확인할 수 없습니다." };
}

function finish(reply) {
    if (finished)
        return;
    finished = true;
    if (timer)
        timer.stop();
    if (selectedKey !== undefined)
        reply.scopeKey = selectedKey;
    callDBus(receiver, path, iface, "Finish", JSON.stringify(reply));
}

function rect(value) {
    const copy = { x: value.x, y: value.y, width: value.width, height: value.height };
    if (!keys.every(key => Number.isFinite(copy[key])) || copy.width <= 0 || copy.height <= 0)
        reject("geometry", "창 또는 화면의 논리 좌표를 읽을 수 없습니다.");
    return copy;
}

function equal(a, b, tolerance) {
    // Keep fractional logical coordinates in the journal, including on exact restore.
    const limit = tolerance || 0.001;
    return keys.every(key => Math.abs(a[key] - b[key]) < limit);
}

function gridScale(s) {
    const value = Number(s && s.scale);
    return Number.isFinite(value) && value > 0 ? value : 1;
}

function frameTolerance(s) {
    // KWin places frames on the output's device-pixel grid: allow half a device pixel.
    return Math.max(0.001, 0.5 / gridScale(s));
}

function findOutput(name) {
    // The panel names its own output. Touch input does not move KWin's active
    // screen, which follows the pointer, so it is only the fallback.
    if (!name)
        return workspace.activeScreen;
    const outputs = workspace.screens ? Array.from(workspace.screens) : [workspace.activeScreen];
    return outputs.find(o => o && String(o.name) === name);
}

function scope(name) {
    const output = findOutput(name);
    if (!output)
        reject("scope", "창 목록을 연 화면을 찾을 수 없습니다. 창 목록을 다시 열어 주세요.");
    if (typeof workspace.currentDesktopForScreen !== "function")
        reject("api", "출력별 현재 데스크톱을 읽을 수 있는 KWin이 필요합니다.");
    const desktop = workspace.currentDesktopForScreen(output);
    if (!desktop || !desktop.id || !output.name)
        reject("scope", "현재 화면과 데스크톱을 확인할 수 없습니다.");
    return {
        output: String(output.name), desktop: String(desktop.id),
        activity: String(workspace.currentActivity || ""), screen: rect(output.geometry),
        area: rect(workspace.clientArea(KWin.MaximizeArea, output, desktop)),
        scale: gridScale(output)
    };
}

function scopeKey(s) {
    return JSON.stringify([s.output, s.desktop, s.activity]);
}

function atOutputOrigin(entry, current) {
    // Unplugging a neighbor can move a still-connected output in logical space.
    const dx = current.screen.x - entry.scope.screen.x;
    const dy = current.screen.y - entry.scope.screen.y;
    if (!dx && !dy)
        return entry;
    const offset = frame => Object.assign({}, frame, {x: frame.x + dx, y: frame.y + dy});
    return Object.assign({}, entry, {
        scope: Object.assign({}, entry.scope, {screen: offset(entry.scope.screen), area: offset(entry.scope.area)}),
        before: entry.before.map(offset)
    });
}

function sameScope(previous, current, checkArea) {
    if (!previous || scopeKey(previous) !== scopeKey(current) || !equal(previous.screen, current.screen) ||
            (checkArea && !equal(previous.area, current.area)))
        reject("scope-changed", "목록을 열었을 때의 화면·데스크톱·배율 또는 작업 영역이 달라졌습니다.");
}

function orientation(s) {
    return s.screen.width >= s.screen.height ? "landscape" : "portrait";
}

function slotsFor(s, ratio, swapped) {
    if (!ratios.includes(ratio))
        reject("invalid-ratio", "지원하는 비율을 선택하세요.");
    const parts = ratio.split(":").map(Number);
    // Every edge sits on the output's device-pixel grid, where KWin will place it.
    // At 1.5x a 2560 px output is 1706.67 logical px wide; an integer split at 853
    // would come back as 853.33 and look like a refused geometry.
    const scale = gridScale(s);
    const area = rect(s.area);
    const snap = value => Math.round(value * scale) / scale;
    const left = snap(area.x), top = snap(area.y);
    const right = snap(area.x + area.width), bottom = snap(area.y + area.height);
    const split = (start, end) => Math.floor((start + (end - start) * parts[0] / (parts[0] + parts[1])) * scale + 1e-6) / scale;
    let a, b;
    if (orientation(s) === "landscape") {
        const edge = split(left, right);
        a = { x: left, y: top, width: edge - left, height: bottom - top };
        b = { x: edge, y: top, width: right - edge, height: bottom - top };
    } else {
        const edge = split(top, bottom);
        a = { x: left, y: top, width: right - left, height: edge - top };
        b = { x: left, y: edge, width: right - left, height: bottom - edge };
    }
    return swapped ? [rect(b), rect(a)] : [rect(a), rect(b)];
}

function observedLayout(pair, s) {
    if (pair.some(w => Number(w.maximizeMode) !== 0))
        return null;
    const current = pair.map(w => rect(w.frameGeometry));
    for (const ratio of ratios) {
        for (const swapped of [false, true]) {
            if (slotsFor(s, ratio, swapped).every((target, i) => equal(current[i], target, frameTolerance(s))))
                return { ratio: ratio, swapped: swapped };
        }
    }
    return null;
}

function idOf(w) {
    return String(w.internalId).replace(/^\{|\}$/g, "").toLowerCase();
}

function visibleParents(windows) {
    return new Set(windows.filter(w => !w.deleted && !w.hidden && !w.minimized && w.transientFor)
                          .map(w => idOf(w.transientFor)));
}

function outsideScope(w, s) {
    if (!w.output || w.output.name !== s.output)
        return ["other-output", "다른 화면의 창입니다."];
    if (w.onAllDesktops || w.desktops.length !== 1 || String(w.desktops[0].id) !== s.desktop)
        return ["other-desktop", "현재 데스크톱 한 곳에만 있는 창을 선택하세요."];
    if (w.activities.length && !w.activities.includes(s.activity))
        return ["other-activity", "다른 활동의 창입니다."];
    return null;
}

function ineligible(w, s, parents) {
    if (!w.normalWindow || !w.managed || w.specialWindow || w.dialog || w.transient ||
            w.modal || w.popupWindow || w.inputMethod || w.skipTaskbar || w.skipSwitcher)
        return ["special", "일반 앱의 독립된 작업 창만 선택할 수 있습니다."];
    const outside = outsideScope(w, s);
    if (outside)
        return outside;
    if (parents.has(idOf(w)))
        return ["has-transient", "이 창에 열린 대화 상자나 팝업을 먼저 닫으세요."];
    if (w.fullScreen)
        return ["fullscreen", "전체 화면을 해제한 뒤 선택하세요."];
    const mode = Number(w.maximizeMode);
    if (![0, 1, 2, 3].includes(mode) || (mode !== 0 && typeof w.setMaximize !== "function"))
        return ["api", "이 KWin에서는 창의 최대화 상태를 확인할 수 없습니다."];
    if (w.minimized)
        return ["minimized", "최소화한 창을 먼저 화면에 표시하세요."];
    if (w.deleted || w.hidden || w.unresponsive || w.move || w.resize)
        return ["unavailable", "창이 닫혔거나 숨겨졌거나 다른 작업에 응답하는 중입니다."];
    if (w.tile)
        return ["tiled", "KWin의 기존 타일 배치를 먼저 해제하세요."];
    if (!w.moveable || !w.resizeable)
        return ["fixed", "이 창은 위치 또는 크기가 고정되어 있습니다."];
    return null;
}

function sizeHints(w) {
    const frame = rect(w.frameGeometry);
    const client = rect(w.clientGeometry);
    const lo = w.minSize;
    const hi = w.maxSize;
    return [lo.width, lo.height, hi.width, hi.height, frame.width - client.width, frame.height - client.height];
}

function sizeIssue(w, target, provenHints) {
    // A client can map smaller than KWin's interactive minimum. On restore only,
    // a measured frame is known to fit if both limits and decorations still match.
    const hints = sizeHints(w);
    if (!hints.every(Number.isFinite))
        return ["size-unknown", "이 창의 최소·최대 크기를 확인할 수 없습니다."];
    if (provenHints && hints.every((n, i) => Math.abs(n - provenHints[i]) < 0.001))
        return null;
    const [minWidth, minHeight, maxWidth, maxHeight, borderWidth, borderHeight] = hints;
    const width = target.width - borderWidth;
    const height = target.height - borderHeight;
    if (width + 0.001 < minWidth || height + 0.001 < minHeight)
        return ["too-small", "배치할 공간이 앱의 최소 크기보다 작습니다."];
    if (width - 0.001 > maxWidth || height - 0.001 > maxHeight)
        return ["too-large", "배치할 공간이 앱의 최대 크기보다 큽니다."];
    return null;
}

function findWindows(ids, windows) {
    if (!Array.isArray(ids) || !ids.length || ids.length > 2 || new Set(ids).size !== ids.length ||
            !ids.every(id => idPattern.test(id)))
        reject("invalid-id", "목록에 표시된 서로 다른 창 두 개를 선택하세요.");
    const pair = ids.map(id => windows.find(w => !w.deleted && idOf(w) === id));
    if (!pair.every(Boolean))
        reject("closed", "선택한 창이 닫혔습니다. 창 목록을 다시 열어 주세요.");
    return pair;
}

function findPair(ids, windows) {
    if (!Array.isArray(ids) || ids.length !== 2)
        reject("invalid-id", "목록에 표시된 서로 다른 창 두 개를 선택하세요.");
    return findWindows(ids, windows);
}

function liveWindows(ids, windows) {
    return ids.map(id => windows.find(w => !w.deleted && idOf(w) === id)).filter(Boolean);
}

function recoveryStatus(ids, s, windows) {
    const remaining = liveWindows(ids, windows);
    return { expired: remaining.length === 0,
             liveIds: remaining.filter(w => !outsideScope(w, s)).map(idOf) };
}

function recoverClosed(problem, saved) {
    return problem.code === "closed" && saved ? recoveryStatus(saved.ids, saved.scope, workspace.windowList()) : {};
}

function validate(pair, s, targets, measuredHints) {
    const parents = visibleParents(workspace.windowList());
    pair.forEach((w, i) => {
        const issue = ineligible(w, s, parents) || sizeIssue(w, rect(targets[i]), measuredHints && measuredHints[i]);
        if (issue)
            reject(issue[0], issue[1]);
    });
}

function list(request, s, entry) {
    const windows = workspace.windowList();
    const {expired, liveIds} = entry ? recoveryStatus(entry.ids, s, windows) : {expired: false, liveIds: []};
    const canClear = !!entry && !expired && (!liveIds.length || !equal(entry.scope.screen, s.screen));
    let observed = null;
    if (entry && !canClear && liveIds.length === 2 && equal(entry.scope.area, s.area)) {
        try {
            observed = observedLayout(findPair(entry.ids, windows), s);
        } catch (_) {
            // Invalid transient geometry must not hide the surviving recovery controls.
        }
    }
    const ratio = (observed && observed.ratio) || request.ratio || (entry && !expired && entry.ratio) || "1:1";
    const slots = slotsFor(s, ratio, false);
    const parents = visibleParents(windows);
    const rows = [];
    for (const w of windows) {
        const id = idOf(w);
        // Layer-shell panels can report NormalWindow. Their task and placement flags
        // keep fixed desktop chrome out of the picker without consulting a title.
        const desktopSurface = w.skipTaskbar && w.skipSwitcher && w.onAllDesktops &&
                               !w.moveable && !w.resizeable && !w.transient;
        if (w.deleted || !w.normalWindow || desktopSurface || !idPattern.test(id))
            continue;
        let issue;
        let fits = [false, false];
        let geometry = null;
        // An unmapped/closing client can temporarily have no valid frame or size
        // hints. Keep the other windows selectable while explaining this row.
        try {
            issue = ineligible(w, s, parents);
            const issues = slots.map(slot => issue || sizeIssue(w, slot));
            fits = issues.map(item => !item);
            if (!fits.some(Boolean))
                issue = issues[0];
            geometry = rect(w.frameGeometry);
        } catch (problem) {
            const detail = failure(problem);
            issue = [detail.code, detail.message];
            fits = [false, false];
        }
        rows.push({
            id: id, title: String(w.caption || w.resourceClass || "이름 없는 창"),
            output: w.output ? String(w.output.name) : "",
            desktop: w.desktops.length === 1 ? String(w.desktops[0].id) : "",
            eligible: !issue, fits: fits, reason: issue ? issue[1] : "", code: issue ? issue[0] : "",
            geometry: geometry, maximized: Number(w.maximizeMode) > 0
        });
    }
    finish({
        ok: true, capability: true, scope: s, output: s.output, desktop: s.desktop,
        orientation: orientation(s), selectionRatio: ratio, area: s.area, windows: rows,
        expired: expired, observedLayout: observed, liveIds: liveIds, canAdjust: observed !== null, canClear: canClear,
        message: expired ? "이전 두 창이 닫혀 복원 기록을 해제했습니다."
                 : canClear ? "화면 구성이 달라져 이전 배치 기록을 지울 수 있습니다."
                 : entry && liveIds.length === 1 ? "이 화면에 남은 창을 복원할 수 있습니다." : ""
    });
}

// Wayland clients acknowledge size changes asynchronously. Observe both frames over
// successive compositor turns before reporting success or confirming a rollback.
function waitForFrames(ids, expected, modes, s, callback) {
    let ticks = 0;
    let matches = 0;
    timer = new QTimer();
    timer.interval = 45;
    timer.timeout.connect(function () {
        let issue = null;
        try {
            const pair = findWindows(ids, workspace.windowList());
            matches = pair.every((w, i) => Number(w.maximizeMode) === modes[i] &&
                equal(rect(w.frameGeometry), expected[i], frameTolerance(s))) ? matches + 1 : 0;
        } catch (problem) {
            issue = failure(problem);
        }
        ticks++;
        if (matches < 2 && !issue && ticks < 34)
            return;
        timer.stop();
        if (!issue && matches < 2)
            issue = { ok: false, code: "geometry-refused", message: "앱이 요청한 위치 또는 크기를 수락하지 않았습니다." };
        callback(issue);
    });
    timer.start();
}

function applyFrames(pair, frames, modes) {
    pair.forEach((w, i) => {
        const previous = Number(w.maximizeMode);
        if (previous === modes[i] && equal(rect(w.frameGeometry), frames[i])) return;
        if (previous) w.setMaximize(false, false);
        w.frameGeometry = frames[i];
        // KWin's flags are vertical=1 and horizontal=2. The arguments follow
        // that same order, which matters for partially maximized windows.
        if (modes[i]) w.setMaximize((modes[i] & 1) !== 0, (modes[i] & 2) !== 0);
    });
}

function change(request, saved, expected, previous, layout) {
    const isPair = request.action === "pair";
    const isRestore = request.action === "restore";
    const originalHints = isRestore ? saved.hints : null;
    const modes = saved.ids.map((_, i) => isRestore && saved.maximizeModes ? saved.maximizeModes[i] : 0);
    let pair;
    let previousHints;
    let previousModes;
    try {
        const current = scope(saved.scope.output);
        sameScope(saved.scope, current, !isRestore);
        pair = findWindows(saved.ids, workspace.windowList());
        previousModes = pair.map(w => Number(w.maximizeMode));
        if (isRestore && !equal(saved.scope.area, current.area)) {
            expected = expected.map((frame, i) => Object.assign({}, frame,
                modes[i] & 1 ? { y: current.area.y, height: current.area.height } : {},
                modes[i] & 2 ? { x: current.area.x, width: current.area.width } : {}));
        }
        validate(pair, current, expected, originalHints);
        if (!pair.every((w, i) => equal(rect(w.frameGeometry), previous[i]) &&
            (!isPair || previousModes[i] === saved.maximizeModes[i])))
            reject("moved", "선택한 창의 위치가 달라졌습니다. 창 목록을 새로 열어 주세요.");
        if (modes.some((mode, i) => mode && typeof pair[i].setMaximize !== "function"))
            reject("api", "이 KWin에서는 창의 최대화 상태를 복원할 수 없습니다.");
        previousHints = pair.map(sizeHints);
    } catch (problem) {
        finish(Object.assign(failure(problem), { resetPair: isPair }, recoverClosed(problem, saved)));
        return;
    }
    function rollback(issue) {
        if (issue.code === "closed") {
            finish(Object.assign(issue, recoverClosed(issue, saved)));
            return;
        }
        try {
            const current = scope(saved.scope.output);
            sameScope(saved.scope, current, !isRestore);
            const live = findWindows(saved.ids, workspace.windowList());
            validate(live, current, previous, previousHints);
            applyFrames(live, previous, previousModes);
            waitForFrames(saved.ids, previous, previousModes, saved.scope, undoIssue => {
                if (undoIssue)
                    finish(Object.assign({ ok: false, code: "recovery", message: "원래 프레임을 모두 확인하지 못했습니다. 두 창을 확인한 뒤 복원을 다시 누르세요." },
                                         recoverClosed(undoIssue, saved)));
                else
                    finish(Object.assign(issue, { resetPair: isPair, message: issue.message + " 실행 직전 배치로 돌렸습니다." }));
            });
        } catch (problem) {
            finish(Object.assign({ ok: false, code: "recovery", message: "창 또는 화면 상태가 달라져 배치를 중단했습니다. 원래 화면에서 복원을 다시 누르세요." },
                                 recoverClosed(problem, saved)));
        }
    }
    try {
        applyFrames(pair, expected, modes);
        waitForFrames(saved.ids, expected, modes, saved.scope, issue => {
            if (issue) {
                rollback(issue);
                return;
            }
            try {
                const current = scope(saved.scope.output);
                sameScope(saved.scope, current, !isRestore);
                validate(findWindows(saved.ids, workspace.windowList()), current, expected, originalHints);
                const messages = { pair: "두 창을 나란히 배치했습니다.", restore: "두 창을 원래 배치로 돌렸습니다.",
                                   swap: "두 창의 자리를 바꿨습니다.", ratio: "두 칸의 비율을 바꿨습니다." };
                finish({ ok: true, orientation: orientation(saved.scope), observedLayout: layout,
                         liveIds: saved.ids,
                         message: isRestore && saved.ids.length === 1 ? "남은 창을 원래 배치로 돌렸습니다." : messages[request.action] });
            } catch (problem) {
                rollback(failure(problem));
            }
        });
    } catch (problem) {
        rollback(failure(problem));
    }
}

function clearDisplacedPair() {
    finish({ ok: true, expired: true, liveIds: [], message: "이전 창 배치 기록을 지웠습니다." });
}

function execute(request) {
    if (request.action === "restore" && request.output && !findOutput(request.output)) {
        // There is no current desktop for an unplugged output. Clear one of its
        // saved scopes per explicit restore, leaving all connected outputs alone.
        selectedKey = Object.keys(request.pairs).find(key => request.pairs[key].scope.output === request.output);
        if (selectedKey !== undefined) {
            clearDisplacedPair();
            return;
        }
    }
    const s = scope(request.output);
    selectedKey = scopeKey(s);
    const stored = request.pairs[selectedKey];
    const entry = stored && atOutputOrigin(stored, s);
    if (request.action === "list") {
        list(request, s, entry);
        return;
    }
    if (["restore", "ratio", "swap"].includes(request.action)) {
        if (!entry)
            reject("no-pair", "먼저 두 창을 나란히 배치하세요.");
        if (request.action === "restore") {
            const windows = workspace.windowList();
            const status = recoveryStatus(entry.ids, s, windows);
            if (status.expired)
                reject("closed", "선택한 창이 닫혔습니다. 창 목록을 다시 열어 주세요.");
            const remaining = status.liveIds;
            if (!remaining.length || !equal(entry.scope.screen, s.screen)) {
                clearDisplacedPair();
                return;
            }
            const positions = remaining.map(id => entry.ids.indexOf(id));
            const surviving = Object.assign({}, entry, {
                ids: remaining, before: positions.map(i => entry.before[i]),
                hints: positions.map(i => entry.hints[i]),
                maximizeModes: positions.map(i => entry.maximizeModes ? entry.maximizeModes[i] : 0)
            });
            const pair = findWindows(remaining, windows);
            change(request, surviving, surviving.before, pair.map(w => rect(w.frameGeometry)), null);
            return;
        }
        const pair = findPair(entry.ids, workspace.windowList());
        const previous = pair.map(w => rect(w.frameGeometry));
        sameScope(entry.scope, s, true);
        validate(pair, s, previous, pair.map(sizeHints));
        // Recover the observed slot order even if a previous helper exited before journaling success.
        const layout = observedLayout(pair, s);
        if (!layout)
            reject("layout-changed", "두 창의 나란히 배치가 달라졌습니다. 원래 배치로 복원한 뒤 다시 선택하세요.");
        if (request.action === "swap")
            layout.swapped = !layout.swapped;
        else
            layout.ratio = request.ratio;
        change(request, entry, slotsFor(s, layout.ratio, layout.swapped), previous, layout);
        return;
    }
    if (request.action !== "pair")
        reject("action", "지원하지 않는 창 배치 요청입니다.");
    if (entry)
        reject("active-pair", "먼저 기존 창 배치를 복원하세요.");
    const listing = request.lists[selectedKey];
    for (const id of request.ids) {
        if (listing && listing.allowed.includes(id))
            continue;
        const disabled = listing && listing.disabled && listing.disabled[id];
        if (disabled)
            reject(disabled.code, disabled.reason);
        reject("not-listed", "창 목록을 새로 열고 선택 가능한 두 창을 고르세요.");
    }
    sameScope(listing.scope, s, true);
    const pair = findPair(request.ids, workspace.windowList());
    const layout = { ratio: request.ratio, swapped: false };
    const targets = slotsFor(s, layout.ratio, layout.swapped);
    validate(pair, s, targets);
    const before = pair.map(w => rect(w.frameGeometry));
    const saved = { ids: request.ids, scope: s, before: before, hints: pair.map(sizeHints),
                    maximizeModes: pair.map(w => Number(w.maximizeMode)),
                    ratio: layout.ratio, swapped: layout.swapped };
    callDBus(receiver, path, iface, "Save", JSON.stringify(saved), function (stored) {
        if (stored === true)
            change(request, saved, targets, before, layout);
        else
            finish({ ok: false, code: "storage", message: "원래 배치를 저장할 수 없습니다." });
    });
}

callDBus(service, path, iface, "Take", function (payload) {
    const request = JSON.parse(payload);
    if (!request.receiver)
        return;
    receiver = request.receiver;
    try {
        execute(request);
    } catch (problem) {
        finish(Object.assign(failure(problem), recoverClosed(problem, request.pairs[selectedKey])));
    }
});

