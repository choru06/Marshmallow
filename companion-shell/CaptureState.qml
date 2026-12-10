// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io
import "CaptureHistory.js" as History
import "Format.js" as Format

// Share one instance between screens. Closing a panel never destroys a capture.
Scope {
    id: capture
    property bool available: false
    // A non-notifying reservation covers launch publication, including the
    // interval before the worker is running. A retired intent cannot revive.
    readonly property var launchGate: ({attempt:null})
    onAvailableChanged: if (!available) captureBackendChanged()
    onStandaloneModeChanged: captureBackendChanged()
    onPortalModeChanged: captureBackendChanged()
    // The shared shell supplies the existing session lifecycle policy.
    property bool sessionAllowed: true
    onSessionAllowedChanged: if (!sessionAllowed) revokeCapture()
    property bool standaloneMode: false
    property string outputName: ""
    property string captureOutput: ""
    // Explicit opt-in: the portal owns capture target and cursor selection.
    property bool portalMode: false
    readonly property var supportedModes: portalMode ? ["portal"] : standaloneMode ? ["full", "current", "region"] : ["full", "current", "region", "window"]
    property string mode: portalMode ? "portal" : "full"
    property int delaySeconds: 0
    property bool includePointer: false
    property string phase: "idle"
    readonly property bool busy: phase !== "idle"
    property int remainingSeconds: 0
    property string statusText: ""
    property string errorMessage: ""
    property var recentCaptures: []
    readonly property var lastCapture: recentCaptures.length ? recentCaptures[0] : null
    // Shared across outputs; never persisted or used to restore files.
    property var forgetUndo: null
    readonly property bool canUndoForget: !!forgetUndo && !busy && !opening && !opener.running
    signal forgetUndoAboutToDisappear()
    onRecentCapturesChanged: discardForgetUndo()
    function discardForgetUndo() {
        if (forgetUndoDeadline) forgetUndoDeadline.stop();
        if (forgetUndo) {
            forgetUndoAboutToDisappear();
            forgetUndo = null;
        }
    }
    function undoForget(expected) {
        if (!canUndoForget || expected !== forgetUndo) return false;
        const restored = History.restoreForgotten(recentCaptures,expected,Date.now());
        discardForgetUndo();
        if (!restored) return false;
        recentCaptures = restored;
        statusText = "캡처 기록을 복원했습니다.";
        return true;
    }
    // Retry belongs to the shared request, not to a transient panel instance.
    property var activeRequest: null
    property var failedRequest: null
    // Current-output capture owns the live screen object, not its reusable name.
    property var outputScreens: []
    property var activeScreen: null
    property var failedScreen: null
    onFailedRequestChanged: if (!failedRequest) failedScreen = null
    onOutputScreensChanged: checkOutputIdentity()
    property bool opening: false
    readonly property bool copyingImage: opening && opener.copyImage
    readonly property bool editingImage: opening && opener.editSource !== null
    readonly property string helper: Quickshell.shellPath("capture.py")
    // The standalone session always exports the Rust daemon, which handles every
    // capture action. Plasma keeps the Python helper until it is removed.
    readonly property string daemon: Quickshell.env("MARSHMALLOW_DAEMON") || ""
    readonly property var actionCommand: daemon ? [daemon, "--capture"] : ["python3", helper]
    property double scheduledAt: 0
    property double lastClockAt: 0
    property bool cancelRequested: false
    property bool timedOut: false
    property int serial: 0
    property var surfaces: []
    readonly property string busyMessage: "다른 화면에서 창 배치나 알림 전환이 진행 중입니다. 끝난 뒤 다시 캡처하세요."
    signal hideRequested()
    signal completed(var result)
    signal markPreviewFinished(var owner, var source, var value)
    signal markSaved(var owner, var source, var value)

    function registerSurface(surface) {
        if (!surface || surfaces.indexOf(surface) !== -1) return;
        surfaces = surfaces.concat([surface]);
        if (phase === "settling") {
            settle.stop();
            hideRequested();
            refreshSurfaces();
        }
    }

    function unregisterSurface(surface) {
        surfaces = surfaces.filter(item => item !== surface);
        if (phase === "settling") {
            settle.stop();
            refreshSurfaces();
        }
    }

    function operationBlocked() {
        for (const surface of surfaces)
            if (surface && surface.operationBusy) return true;
        return false;
    }

    function surfacesReady() {
        for (const surface of surfaces)
            if (!surface || !surface.readyForCapture) return false;
        return true;
    }

    function refreshSurfaces() {
        if (launchGate.attempt && !launchGate.attempt.dispatched
                && launchGate.attempt.stage === "dispatch" && (operationBlocked() || !surfacesReady()))
            retireLaunch("busy");
        if (phase !== "settling") return;
        if (operationBlocked()) {
            if (launchGate.attempt && !launchGate.attempt.dispatched) {
                retireLaunch("busy");
                return;
            }
            settle.stop();
            preparationDeadline.stop();
            presentResult({ok: false, error: "busy", message: busyMessage});
            return;
        }
        if (!surfacesReady()) settle.stop();
        else if (!settle.running) settle.start();
    }

    function currentScreen(name) {
        if (typeof name !== "string" || !name) return null;
        const matches = outputScreens.filter(screen => screen && screen.name === name);
        return matches.length === 1 ? matches[0] : null;
    }
    function requestScreenCurrent(request, screen) {
        return !request || !request.standalone || request.mode !== "current"
            || (!!screen && currentScreen(request.output) === screen);
    }
    function checkOutputIdentity() {
        const attempt = launchGate.attempt;
        if (attempt && !attempt.dispatched && attempt.request
                && !requestScreenCurrent(attempt.request, attempt.screen))
            retireLaunch("output-changed");
        if (failedRequest && !requestScreenCurrent(failedRequest, failedScreen))
            failedScreen = null;
        if (activeRequest && !requestScreenCurrent(activeRequest, activeScreen)) {
            // Retire the identity even if a helper has already started.
            // Its result may still describe a saved file, but a failed result
            // must not revive the old output's retry offer.
            activeScreen = null;
            if (phase === "waiting" || phase === "settling") {
                if (attempt && !attempt.dispatched && attempt.request === activeRequest) {
                    retireLaunch("output-changed");
                    return false;
                }
                rejectPendingCapture("output-changed", "캡처할 화면 연결이 바뀌었습니다. 화면을 다시 선택하세요.");
                return false;
            }
        }
        return true;
    }

    function start(selectedMode, seconds, pointer) {
        return startForOutput(selectedMode, seconds, pointer, outputName);
    }
    function canRetry(selectedMode, seconds, pointer, selectedOutput) {
        const failed = failedRequest;
        return !!failed && !busy && !opening && !opener.running && available && sessionAllowed && errorMessage !== ""
            && failed.standalone === standaloneMode && failed.portal === portalMode
            && failed.mode === selectedMode && failed.delay === seconds && failed.pointer === pointer
            && (failed.mode !== "current" || !failed.standalone || failed.output === selectedOutput)
            && requestScreenCurrent(failed, failedScreen);
    }
    function retryFailed(selectedMode, seconds, pointer, selectedOutput) {
        if (!canRetry(selectedMode, seconds, pointer, selectedOutput)) return false;
        const failed = failedRequest;
        return startForOutput(failed.mode, failed.delay, failed.pointer, failed.output);
    }
    function retireLaunch(reason) {
        const attempt = launchGate.attempt;
        if (attempt && !attempt.dispatched && !attempt.retired) attempt.retired = reason;
    }
    function captureBackendChanged() {
        if (launchGate.attempt && !launchGate.attempt.dispatched) {
            retireLaunch("backend-changed");
            return;
        }
        if (phase === "waiting" || phase === "settling")
            rejectPendingCapture("backend-changed", "캡처 환경이 바뀌었습니다. 다시 선택하세요.");
    }
    function launchCurrent(attempt, expectedPhase) {
        return launchGate.attempt === attempt && !attempt.retired && sessionAllowed && available
            && attempt.request && attempt.request.standalone === standaloneMode
            && attempt.request.portal === portalMode
            && requestScreenCurrent(attempt.request, attempt.screen)
            && (expectedPhase === undefined || phase === expectedPhase);
    }
    function abortLaunch(attempt) {
        // Retire only this publication. A result already presented by an
        // existing lifecycle handler must never be presented a second time.
        if (attempt.request && activeRequest === attempt.request && !attempt.dispatched) {
            countdown.stop(); settle.stop(); preparationDeadline.stop();
            launchCheck.stop(); deadline.stop(); cancellation.stop();
            const reason = attempt.retired || "backend-changed";
            if (reason === "cancelled") presentResult({ok:false,cancelled:true});
            else {
                const messages = {"session-changed":"세션 상태가 바뀌어 캡처를 중단했습니다. 다시 시작하세요.",
                    "output-changed":"캡처할 화면 연결이 바뀌었습니다. 화면을 다시 선택하세요.",
                    "busy":busyMessage, "backend-changed":"캡처 환경이 바뀌었습니다. 다시 선택하세요."};
                if (reason === "output-changed") activeScreen = null;
                presentResult({ok:false,error:reason,message:messages[reason] || messages["backend-changed"]});
            }
        }
    }
    function startForOutput(selectedMode, seconds, pointer, selectedOutput) {
        if (busy || opening || opener.running || worker.running || launchGate.attempt) return false;
        const attempt = {stage:"start",request:null,screen:null,retired:null,dispatched:false};
        launchGate.attempt = attempt;
        try { return startOwned(attempt, selectedMode, seconds, pointer, selectedOutput); }
        finally {
            if (attempt.retired) abortLaunch(attempt);
            launchGate.attempt = null;
        }
    }
    function startOwned(attempt, selectedMode, seconds, pointer, selectedOutput) {
        if (!sessionAllowed) {
            errorMessage = "활성 상태이며 잠금 해제된 세션에서 다시 캡처하세요.";
            return false;
        }
        if (!available) {
            failedRequest = null;
            errorMessage = portalMode ? "실행 중인 Screenshot Portal을 확인하세요."
                : standaloneMode ? "grim과 slurp를 설치한 뒤 다시 시도하세요." : "Spectacle을 설치한 뒤 다시 시도하세요.";
            return false;
        }
        if (!supportedModes.includes(selectedMode)
                || !Format.validCaptureDelay(seconds) || typeof pointer !== "boolean" || (portalMode && pointer)) {
            failedRequest = null;
            errorMessage = "캡처 설정을 다시 선택하세요.";
            return false;
        }
        if (standaloneMode && selectedMode === "current" && (typeof selectedOutput !== "string" || !selectedOutput || selectedOutput.length > 128 || /[\x00-\x1f\x7f]/.test(selectedOutput))) {
            failedRequest = null;
            errorMessage = "캡처할 화면을 확인할 수 없습니다.";
            return false;
        }
        const screen = standaloneMode && selectedMode === "current" ? currentScreen(selectedOutput) : null;
        if (standaloneMode && selectedMode === "current" && !screen) {
            failedRequest = null;
            errorMessage = "캡처할 화면 연결을 확인할 수 없습니다.";
            return false;
        }
        // Another output's window arrangement or notification hand-off must not
        // be interrupted by hiding its page. Refuse before touching any screen.
        if (operationBlocked()) {
            failedRequest = null;
            errorMessage = busyMessage;
            return false;
        }
        attempt.screen = screen;
        attempt.request = {mode:selectedMode,delay:seconds,pointer:pointer,
            output:standaloneMode && selectedMode === "current" ? selectedOutput : "",
            standalone:standaloneMode,portal:portalMode};
        // Snapshot the exact screen before clearing the previous retry offer:
        // its change signal may itself replace a same-name output.
        failedRequest = null;
        if (!launchCurrent(attempt,"idle")) return false;
        mode = selectedMode;
        // Freeze the panel output at the user gesture, not the current pointer or focus.
        captureOutput = attempt.request.output;
        delaySeconds = seconds;
        includePointer = pointer;
        activeScreen = screen;
        activeRequest = attempt.request;
        errorMessage = "";
        cancelRequested = false;
        timedOut = false;
        serial += 1;
        phase = "waiting";
        statusText = seconds ? seconds + "초 뒤에 캡처합니다." : "캡처를 준비하고 있습니다.";
        lastClockAt = Date.now();
        scheduledAt = lastClockAt + seconds * 1000;
        remainingSeconds = seconds;
        if (!launchCurrent(attempt,"waiting")) { retireLaunch("backend-changed"); return false; }
        if (operationBlocked()) { retireLaunch("busy"); return false; }
        hideRequested();
        if (!launchCurrent(attempt,"waiting")) { retireLaunch("backend-changed"); return true; }
        if (seconds === 0) prepareCapture(false);
        else {
            countdown.interval = seconds * 1000;
            countdown.start();
        }
        return true;
    }

    // The Qt timer remains the trigger. Wall time is a fail-safe veto,
    // not permission to capture early; sleep or a clock correction can
    // make the visible countdown and a delayed timer callback disagree.
    function rejectPendingCapture(error, message) {
        countdown.stop();
        settle.stop();
        preparationDeadline.stop();
        presentResult({ok: false, error: error, message: message});
    }
    function revokeCapture() {
        if (launchGate.attempt && !launchGate.attempt.dispatched) {
            retireLaunch("session-changed");
            return;
        }
        if (phase === "waiting" || phase === "settling")
            rejectPendingCapture("session-changed", "세션 상태가 바뀌어 예약 캡처를 중단했습니다. 다시 시작하세요.");
        else if (phase === "capturing")
            cancel();
    }
    function checkPendingCapture(now, maxLate) {
        if (phase !== "waiting" && phase !== "settling") return false;
        if (!checkOutputIdentity()) return false;
        if (!sessionAllowed) {
            revokeCapture();
            return false;
        }
        if (!Number.isFinite(now) || now < lastClockAt - 1000 || now > scheduledAt + maxLate) {
            rejectPendingCapture("schedule-expired", "캡처 예정 시간이 바뀌었거나 지났습니다. 다시 시작하세요.");
            return false;
        }
        lastClockAt = Math.max(lastClockAt, now);
        return true;
    }
    function tickWaiting(now) {
        if (phase !== "waiting" || !checkPendingCapture(now, 2000)) return;
        // A small backwards clock correction must not grow the shown delay.
        remainingSeconds = Math.min(remainingSeconds, Math.max(0, Math.ceil((scheduledAt - now) / 1000)));
    }

    function prepareCapture(hideAgain) {
        if (phase !== "waiting" || !activeRequest) return;
        const prior = launchGate.attempt;
        if (prior) {
            if (prior.stage === "start" && prior.request === activeRequest)
                prepareOwned(prior, hideAgain);
            return;
        }
        const attempt = {stage:"prepare",request:activeRequest,screen:activeScreen,retired:null,dispatched:false};
        launchGate.attempt = attempt;
        try { prepareOwned(attempt, hideAgain); }
        finally {
            if (attempt.retired) abortLaunch(attempt);
            launchGate.attempt = null;
        }
    }
    function prepareOwned(attempt, hideAgain) {
        if (!checkPendingCapture(Date.now(), 2000)) return;
        if (activeRequest !== attempt.request || !launchCurrent(attempt,"waiting")) {
            retireLaunch("backend-changed"); return;
        }
        if (operationBlocked()) { retireLaunch("busy"); return; }
        phase = "settling";
        if (!launchCurrent(attempt,"settling")) { retireLaunch("backend-changed"); return; }
        remainingSeconds = 0;
        statusText = "캡처를 준비하고 있습니다.";
        if (!launchCurrent(attempt,"settling")) { retireLaunch("backend-changed"); return; }
        // The user may reopen a panel during the countdown to cancel it. Hide
        // surfaces again before the final settle, without racing their animation.
        if (operationBlocked()) { retireLaunch("busy"); return; }
        if (hideAgain) hideRequested();
        if (!launchCurrent(attempt,"settling")) { retireLaunch("backend-changed"); return; }
        preparationDeadline.restart();
        if (!launchCurrent(attempt,"settling")) { retireLaunch("backend-changed"); return; }
        refreshSurfaces();
    }

    function beginCapture() {
        if (launchGate.attempt || phase !== "settling" || !activeRequest) return;
        const attempt = {stage:"dispatch",request:activeRequest,screen:activeScreen,retired:null,dispatched:false};
        launchGate.attempt = attempt;
        let publishing = false;
        try {
            // checkPendingCapture updates a notifying clock property. Reserve
            // the request first so a stale timer cannot adopt a new capture.
            if (!checkPendingCapture(Date.now(), 10000)) return;
            if (!launchCurrent(attempt,"settling") || activeRequest !== attempt.request) {
                retireLaunch("backend-changed"); return;
            }
            if (operationBlocked()) { retireLaunch("busy"); return; }
            if (!surfacesReady()) return;
            publishing = true;
            dispatchCapture(attempt);
        } finally {
            if (!attempt.dispatched && (publishing || attempt.retired)) abortLaunch(attempt);
            launchGate.attempt = null;
        }
    }
    function dispatchCapture(attempt) {
        const request = attempt.request;
        preparationDeadline.stop();
        if (!launchCurrent(attempt,"settling") || activeRequest !== request) return;
        phase = "capturing";
        remainingSeconds = 0;
        statusText = request.mode === "portal" ? "시스템 캡처 창에서 범위를 선택하세요."
            : request.mode === "region" ? "영역을 고른 뒤 Enter. 취소는 Esc." : "저장하고 있습니다.";
        worker.reply = "";
        worker.outputDone = false;
        worker.exitDone = false;
        worker.ticket = serial;
        worker.command = request.mode === "portal" ? actionCommand.concat(["capture-portal"])
            : request.standalone ? actionCommand.concat(["capture-wayland", request.mode, request.pointer ? "true" : "false", request.output])
            : actionCommand.concat(["capture", request.mode, request.pointer ? "true" : "false"]);
        // Phase/command property changes can deliver synchronous signals.
        // Recheck the exact request and output immediately before starting
        // the process, not only when entering beginCapture().
        if (!dispatchCurrent(attempt)) return;
        // Arm the watchdogs first: a synchronous exit must be able to stop them.
        launchCheck.restart();
        if (!dispatchCurrent(attempt)) return;
        deadline.restart();
        if (!dispatchCurrent(attempt)) return;
        attempt.dispatched = true;
        worker.running = true;
    }
    function dispatchCurrent(attempt) {
        if (activeRequest !== attempt.request || !launchCurrent(attempt,"capturing")) return false;
        if (!requestScreenCurrent(attempt.request, activeScreen)) {
            retireLaunch("output-changed");
            return false;
        }
        if (operationBlocked() || !surfacesReady()) {
            retireLaunch("busy");
            return false;
        }
        return true;
    }

    function cancel() {
        if (launchGate.attempt && !launchGate.attempt.dispatched) {
            if (launchGate.attempt.retired) return false;
            retireLaunch("cancelled");
            return true;
        }
        if (!busy || phase === "cancelling") return false;
        if (phase === "waiting" || phase === "settling") {
            countdown.stop();
            settle.stop();
            preparationDeadline.stop();
            presentResult({ok: false, cancelled: true});
        } else {
            cancelRequested = true;
            phase = "cancelling";
            statusText = "캡처를 취소하고 있습니다.";
            if (worker.running) worker.signal(15);
            // running can already be false while the final stdout chunk is
            // still queued. Preserve a successful file from that interval.
            else maybeFinish(worker.ticket);
            if (busy) cancellation.restart();
        }
        return true;
    }

    function decode(reply, exitCode, exitStatus) {
        let result = null;
        try { result = JSON.parse(reply); } catch (_) {}
        const valid = result && typeof result === "object" && !Array.isArray(result)
                      && typeof result.ok === "boolean";
        if (exitStatus !== 0 || (exitCode !== 0 && (!valid || result.ok)))
            return {ok: false, error: "process-exit", message: "캡처 도구를 실행하지 못했습니다. 다시 시도하세요."};
        return valid ? result : {ok: false, error: "invalid-response", message: "캡처 결과를 확인하지 못했습니다."};
    }

    function validImage(value) {
        return value && typeof value === "object" && !Array.isArray(value)
            && typeof value.file === "string" && /^marshmallow-\d{8}-\d{6}-[a-zA-Z0-9_-]+\.png$/.test(value.file)
            && typeof value.folder === "string" && value.folder.startsWith("/")
            && value.path === value.folder + "/" + value.file
            && typeof value.url === "string" && value.url.startsWith("file:///");
    }

    function finish(ticket, exitCode, exitStatus) {
        if (!busy || phase === "waiting" || phase === "settling" || ticket !== serial) return;
        launchCheck.stop(); deadline.stop(); cancellation.stop(); resultDrain.stop();
        let result = decode(worker.reply, exitCode, exitStatus);
        // A file the helper saved and reported counts, even when it reported
        // only after the deadline stopped it: the picture is in Pictures.
        if (result.ok && validImage(result.value)) {}
        else if (timedOut)
            result = {ok: false, error: "timeout", message: "캡처 시간이 초과되었습니다. 다시 시도하세요."};
        else if (result.ok)
            result = {ok: false, error: "invalid-response", message: "저장된 파일 경로를 확인하지 못했습니다."};
        else if (cancelRequested && !result.ok)
            result = {ok: false, cancelled: true};
        presentResult(result);
    }

    function presentResult(result) {
        remainingSeconds = 0;
        if (result.ok && !validImage(result.value))
            result = {ok: false, error: "invalid-response", message: "저장된 파일 경로를 확인하지 못했습니다."};
        if (result.ok) {
            recentCaptures = History.remember(recentCaptures, result.value);
            // Also the toast text after the panel has closed: no "아래에서".
            statusText = "스크린샷을 저장했습니다 · " + result.value.file;
            errorMessage = "";
        } else if (result.cancelled === true) {
            statusText = "캡처를 취소했습니다.";
            errorMessage = "";
        } else {
            statusText = "";
            errorMessage = result.message || "캡처하지 못했습니다. 다시 시도하세요.";
        }
        failedScreen = !result.ok && result.cancelled !== true && requestScreenCurrent(activeRequest, activeScreen) ? activeScreen : null;
        failedRequest = !result.ok && result.cancelled !== true ? activeRequest : null;
        activeScreen = null;
        activeRequest = null;
        phase = "idle";
        completed(result);
    }

    function maybeFinish(ticket) {
        if (worker.outputDone && worker.exitDone)
            finish(ticket, worker.exitCode, worker.exitStatus);
    }

    function lookupCapture(path) { return History.find(recentCaptures, path); }
    function openCapture(kind, path) {
        const entry = lookupCapture(path);
        if (!["file", "folder"].includes(kind) || !entry) return false;
        return runResultAction(["open-path", kind, entry.path]);
    }
    function openLast(kind) {
        return !!lastCapture && openCapture(kind, lastCapture.path);
    }
    function forgetRecent(path) {
        if (busy || opening || opener.running) return false;
        const snapshot = History.forgetSnapshot(recentCaptures,path,Date.now());
        if (!snapshot) return false;
        recentCaptures = snapshot.after;
        forgetUndo = snapshot;
        forgetUndoDeadline.restart();
        failedRequest = null;
        errorMessage = "";
        statusText = "캡처 기록에서 제외했습니다. 저장한 파일은 남습니다.";
        return true;
    }
    function clearRecent() {
        if (busy || opening || opener.running) return false;
        discardForgetUndo();
        recentCaptures = [];
        failedRequest = null;
        statusText = "";
        errorMessage = "";
        return true;
    }
    function runResultAction(args, markOwner) {
        if (busy || opening || opener.running || launchGate.attempt) return false;
        failedRequest = null;
        errorMessage = "";
        opener.copyImage = args[0] === "copy-image";
        opener.editSource = args[0] === "edit-copy" ? lookupCapture(args[1]) : null;
        opener.editKind = args[0] === "edit-copy" ? args[2] : "";
        opener.markOwner = markOwner || null;
        opener.timedOut = false;
        opening = true;
        statusText = opener.editKind === "mark-preview" ? "미리보기를 불러오고 있습니다."
            : editingImage ? "편집본을 저장하고 있습니다."
            : copyingImage ? "이미지를 복사하고 있습니다." : "열기 요청을 보내고 있습니다.";
        opener.ticket++;
        opener.reply = "";
        opener.outputDone = false;
        opener.exitDone = false;
        opener.command = actionCommand.concat(args);
        openLaunchCheck.restart();
        openDeadline.restart();
        opener.running = true;
        return true;
    }
    function openLastFile() { return openLast("file"); }
    function openLastFolder() { return openLast("folder"); }
    function copyCaptureImage(path) {
        const entry = lookupCapture(path);
        return !!entry && runResultAction(["copy-image", entry.path]);
    }
    function editCapture(path, kind) {
        const entry = lookupCapture(path);
        return !!entry && ["rotate-left", "rotate-right", "crop-square"].includes(kind)
            && runResultAction(["edit-copy", entry.path, kind]);
    }
    function previewMark(path, owner) {
        const entry = lookupCapture(path);
        return !!entry && !!owner && runResultAction(["edit-copy", entry.path, "mark-preview"], owner);
    }
    function saveMark(path, kind, values, preview, owner) {
        const entry = lookupCapture(path);
        const rect = History.markRect(values, preview);
        return !!entry && !!owner && !!rect && History.validMarkPreview(preview) && ["redact", "outline"].includes(kind)
            && runResultAction(["edit-copy", entry.path, kind, values.join(","), preview.token], owner);
    }
    function copyLastImage() { return !!lastCapture && copyCaptureImage(lastCapture.path); }
    function copyLastPath() { return !!lastCapture && copyCapturePath(lastCapture.path); }
    function copyCapturePath(path) {
        const entry = lookupCapture(path);
        if (!entry || busy || opening || opener.running) return false;
        Quickshell.clipboardText = entry.path;
        failedRequest = null;
        errorMessage = "";
        statusText = "경로를 복사했습니다.";
        return true;
    }
    function finishOpen(exitCode, exitStatus) {
        if (!opening) return;
        openLaunchCheck.stop(); openDeadline.stop(); openResultDrain.stop();
        const result = opener.timedOut
            ? {ok: false, message: "결과 작업 시간이 초과되었습니다. 다시 시도하세요."}
            : decode(opener.reply, exitCode, exitStatus);
        opener.reply = "";
        const copied = copyingImage;
        const edited = editingImage;
        const source = opener.editSource;
        const markOwner = opener.markOwner;
        const kind = opener.editKind;
        if (kind === "mark-preview") {
            const value = result.ok && History.validMarkPreview(result.value)
                && lookupCapture(source.path) === source ? result.value : null;
            statusText = value ? "영역을 선택하세요." : "";
            errorMessage = value ? "" : result.message || "미리보기를 확인하지 못했습니다.";
            opening = false;
            opener.editSource = null;
            opener.editKind = "";
            opener.markOwner = null;
            markPreviewFinished(markOwner, source, value);
            return;
        }
        const validEdit = edited && result.ok && validImage(result.value)
            && result.value.folder === source.folder
            && result.value.path !== source.path
            && result.value.file.includes("-" + opener.editKind + "-")
            && !lookupCapture(result.value.path);
        if (validEdit) {
            // Notify the requesting panel before inserting the result: insertion
            // can evict the oldest source or replace the implicit latest selection.
            if (["redact", "outline"].includes(kind)) markSaved(markOwner, source, result.value);
            recentCaptures = History.remember(recentCaptures, result.value);
            statusText = "편집본을 저장했습니다 · " + result.value.file;
        } else if (result.ok && !edited) {
            statusText = copied ? "이미지를 복사했습니다." : "열기 요청을 전달했습니다.";
        } else {
            statusText = "";
            errorMessage = result.message || (edited ? "편집본을 확인하지 못했습니다. 저장 폴더를 확인하세요."
                : copied ? "이미지를 복사하지 못했습니다." : "파일을 열지 못했습니다.");
        }
        opening = false;
        opener.editSource = null;
        opener.editKind = "";
        opener.markOwner = null;
    }

    Timer {
        id: forgetUndoDeadline
        objectName: "captureForgetUndoDeadline"
        interval: History.forgetUndoMilliseconds
        onTriggered: capture.discardForgetUndo()
    }
    Timer { id: countdown; objectName: "captureCountdown"; onTriggered: capture.prepareCapture(true) }
    // All outputs must remain ready for a few frames. Reopening a surface stops
    // this timer; animation and focus-release timing belong to each output.
    Timer { id: settle; objectName: "captureSettle"; interval: 64; onTriggered: capture.beginCapture() }
    Timer {
        id: preparationDeadline; objectName: "capturePreparationDeadline"; interval: 10000
        onTriggered: {
            if (capture.phase !== "settling") return;
            settle.stop();
            capture.presentResult({ok: false, error: "surface-timeout",
                message: "화면이 준비되지 않았습니다. 열린 패널을 닫은 뒤 다시 시도하세요."});
        }
    }
    Timer {
        interval: 100; repeat: true; running: capture.phase === "waiting"
        onTriggered: capture.tickWaiting(Date.now())
    }
    Process {
        id: worker
        objectName: "captureWorker"
        property string reply: ""
        property int ticket: 0
        property bool outputDone: false
        property bool exitDone: false
        property int exitCode: -1
        property int exitStatus: -1
        stdout: StdioCollector {
            onStreamFinished: {
                if (!capture.busy || worker.outputDone) return;
                worker.reply = text;
                worker.outputDone = true;
                capture.maybeFinish(worker.ticket);
            }
        }
        onExited: (exitCode, exitStatus) => {
            if (!capture.busy || worker.exitDone) return;
            worker.exitCode = exitCode;
            worker.exitStatus = exitStatus;
            worker.exitDone = true;
            const done = ticket;
            if (capture.busy && done === capture.serial) {
                // Process lifetime has ended; only the bounded stdout drain
                // remains. A process timeout must not discard its saved file.
                launchCheck.stop(); deadline.stop(); cancellation.stop();
                if (!outputDone) {
                    resultDrain.ticket = done;
                    resultDrain.restart();
                }
            }
            Qt.callLater(() => capture.maybeFinish(done));
        }
    }
    Timer {
        id: launchCheck; objectName: "captureLaunchCheck"; interval: 1000
        onTriggered: if (capture.busy && !worker.running && !worker.exitDone) capture.finish(worker.ticket, -1, 0)
    }
    Timer {
        id: resultDrain; objectName: "captureResultDrain"; interval: 2000
        property int ticket: 0
        onTriggered: {
            if (capture.busy && ticket === capture.serial && worker.exitDone)
                capture.finish(ticket, worker.exitCode, worker.exitStatus);
        }
    }
    Timer {
        id: deadline; objectName: "captureDeadline"; interval: 125000
        onTriggered: {
            if (!capture.busy || worker.ticket !== capture.serial || worker.exitDone) return;
            capture.timedOut = true;
            capture.cancel();
        }
    }
    Timer {
        id: cancellation; objectName: "captureCancellation"; interval: 4000
        onTriggered: {
            if (capture.phase !== "cancelling" || worker.ticket !== capture.serial) return;
            if (worker.running) worker.signal(9);
            else if (worker.exitDone) capture.maybeFinish(worker.ticket);
            else capture.finish(worker.ticket, -1, 0);
        }
    }
    Process {
        id: opener; objectName: "captureOpener"
        property bool copyImage: false
        property var editSource: null
        property string editKind: ""
        property var markOwner: null
        property bool timedOut: false
        property int ticket: 0
        property string reply: ""
        property bool outputDone: false
        property bool exitDone: false
        property int exitCode: -1
        property int exitStatus: -1
        stdout: StdioCollector {
            onStreamFinished: {
                if (!capture.opening || opener.outputDone) return;
                opener.reply = text;
                opener.outputDone = true;
                if (opener.exitDone) capture.finishOpen(opener.exitCode, opener.exitStatus);
            }
        }
        onExited: (exitCode, exitStatus) => {
            if (!capture.opening || opener.exitDone) return;
            opener.exitCode = exitCode;
            opener.exitStatus = exitStatus;
            opener.exitDone = true;
            openLaunchCheck.stop(); openDeadline.stop();
            const done = ticket;
            // Exit can arrive before the final JSON. Give it a separate,
            // bounded drain, not the original process deadline.
            if (!opener.outputDone && !opener.timedOut) {
                openResultDrain.ticket = done;
                openResultDrain.restart();
            }
            Qt.callLater(() => {
                if (opener.ticket === done && (opener.outputDone || opener.timedOut))
                    capture.finishOpen(exitCode, exitStatus);
            });
        }
    }
    Timer {
        id: openLaunchCheck; objectName: "captureOpenLaunchCheck"; interval: 1000
        onTriggered: if (capture.opening && !opener.running && !opener.exitDone) capture.finishOpen(-1, 0)
    }
    Timer {
        id: openResultDrain; objectName: "captureOpenResultDrain"; interval: 2000
        property int ticket: 0
        onTriggered: {
            if (capture.opening && opener.ticket === ticket && opener.exitDone)
                capture.finishOpen(opener.exitCode, opener.exitStatus);
        }
    }
    Timer {
        id: openDeadline; objectName: "captureOpenDeadline"; interval: 12000
        onTriggered: {
            // A completed process owns only the bounded stdout drain.
            if (!capture.opening || opener.exitDone) return;
            if (opener.running) {
                opener.timedOut = true;
                capture.statusText = "시간 초과 · 결과 작업을 종료하고 있습니다.";
                // Keep the shared action lease until the process exits.
                opener.signal(9);
                return;
            }
            capture.finishOpen(-1, 0);
        }
    }
    Component.onDestruction: {
        if (worker.running) worker.signal(15);
        if (opener.running) opener.signal(15);
    }
}
