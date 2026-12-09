// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell

// An explicit "paste into previous window" gesture, never a global keyboard
// hook. Cancel if any different task is activated, the clipboard changes,
// or focus did not actually leave the shell and return within two seconds.
QtObject {
    id: gate
    property bool allowed: false
    // Null is the unbound/test mode. The shell binds this to the shared history.
    property var eligibleValues: null
    function eligible(value) { return eligibleValues === null || eligibleValues.includes(value); }
    property string activeKey: ""
    property bool shellFocused: false
    property string target: ""
    property string expected: ""
    property bool pending: false
    // Keep the dispatch snapshot only during the synchronous hand-off.
    // Its retirement is monotonic even if focus/privacy changes back.
    property var handoff: null
    // Reserve before publishing any field; observed retirement is monotonic.
    property var arming: null
    property bool cancelling: false
    // Absolute request time is carried through the helper launch. A delayed
    // event-loop callback must not beat the timer after resume.
    property double armedAt: 0
    property bool observedLoss: false
    property string message: ""
    readonly property bool busy: pending || worker.running

    function arm(key, value) {
        if (!allowed || busy || handoff || arming || cancelling || !key || typeof value !== "string" || !value || !eligible(value) || !shellFocused || activeKey !== "") return false;
        const intent = {value:value, retired:false};
        arming = intent;
        try {
            target = key;
            expected = value;
            observedLoss = true;
            armedAt = Date.now();
            message = "";
            pending = true;
            if (!armCurrent(intent)) return false;
            deadline.restart();
            return armCurrent(intent);
        } finally {
            if (!armCurrent(intent)) {
                pending = false;
                armedAt = 0;
                target = "";
                expected = "";
                observedLoss = false;
                deadline.stop();
            }
            arming = null;
        }
    }
    function armCurrent(intent) {
        return !intent.retired && allowed && eligible(intent.value) && shellFocused && activeKey === "";
    }
    function cancel(reason) {
        if (handoff) handoff.retired = true;
        if (arming) { arming.retired = true; return; }
        if (!pending || cancelling) return;
        cancelling = true;
        try {
            pending = false;
            armedAt = 0;
            target = "";
            expected = "";
            observedLoss = false;
            deadline.stop();
            message = reason || "자동 붙여넣기를 취소했습니다. 직접 붙여넣으세요.";
        } finally {
            cancelling = false;
        }
    }
    function clipboardChanged(value) {
        if (arming) {
            if (value !== arming.value) arming.retired = true;
            return;
        }
        if (handoff) {
            if (value !== handoff.value) handoff.retired = true;
            return;
        }
        if (!pending || value === expected) return;
        // Wayland can report empty text simply because the shell lost focus.
        // Keep the existing final comparison for that unobservable interval.
        if (value === "" && !shellFocused) return;
        cancel("클립보드가 바뀌어 붙여넣기를 취소했습니다.");
    }
    readonly property Connections clipboardConnection: Connections {
        target: Quickshell
        enabled: gate.pending || gate.handoff !== null || gate.arming !== null
        function onClipboardTextChanged() { gate.clipboardChanged(Quickshell.clipboardText); }
    }
    function currentHandoff(intent) {
        const now = Date.now();
        return !intent.retired && allowed && eligible(intent.value)
            && !shellFocused && activeKey === intent.key
            && now >= intent.at && now < intent.at + 2000
            && Quickshell.clipboardText === intent.value;
    }
    function check() {
        if (cancelling) return;
        if (arming) {
            if (!armCurrent(arming)) arming.retired = true;
            return;
        }
        if (handoff) {
            if (!currentHandoff(handoff)) handoff.retired = true;
            return;
        }
        if (!pending) return;
        if (!allowed) { cancel("기록이 중지되어 붙여넣기를 취소했습니다."); return; }
        const now = Date.now();
        if (armedAt <= 0 || now < armedAt || now >= armedAt + 2000) {
            cancel("붙여넣기 요청 시간이 지났습니다. 직접 붙여넣으세요.");
            return;
        }
        if (!eligible(expected)) { cancel("기록이 삭제되어 붙여넣기를 취소했습니다."); return; }
        if (activeKey && activeKey !== target) { cancel("다른 창이 활성화되어 붙여넣기를 취소했습니다."); return; }
        if (shellFocused || !observedLoss || activeKey !== target) return;
        if (Quickshell.clipboardText !== expected) { cancel("클립보드가 바뀌어 붙여넣기를 취소했습니다."); return; }
        const intent = {key:target, value:expected, at:armedAt, retired:false};
        handoff = intent;
        try {
            pending = false;
            armedAt = 0;
            expected = "";
            target = "";
            observedLoss = false;
            deadline.stop();
            // Clearing pending/expected/etc publishes synchronous signals.
            // Do not allow a privacy or focus transition to revive this intent.
            if (!currentHandoff(intent)) {
                message = "붙여넣기 대상이나 기록이 바뀌어 취소했습니다. 직접 붙여넣으세요.";
                return;
            }
            if (!worker.start(["python3", "-B", Quickshell.shellPath("session_extras.py"), "paste-key", intent.key, String(intent.at)]))
                message = "붙여넣기 도구를 실행하지 못했습니다.";
        } finally {
            handoff = null;
        }
    }
    onAllowedChanged: if (!allowed) cancel("기록이 중지되어 붙여넣기를 취소했습니다.")
    function historyChanged() {
        if (arming) {
            if (!eligible(arming.value)) arming.retired = true;
        } else if (handoff && !eligible(handoff.value)) handoff.retired = true;
        else if (pending && !eligible(expected)) cancel("기록이 삭제되어 붙여넣기를 취소했습니다.");
    }
    onEligibleValuesChanged: historyChanged()
    onActiveKeyChanged: check()
    onShellFocusedChanged: check()
    readonly property Timer deadline: Timer {
        interval: 2000
        onTriggered: gate.cancel("이전 창에 포커스가 돌아오지 않았습니다. 직접 붙여넣으세요.")
    }
    readonly property BridgeProcess worker: BridgeProcess {
        objectName: "pasteWorker"
        timeoutMs: 3000
        onFinished: result => gate.message = result.ok ? "이전 창에 붙여넣기 단축키를 보냈습니다."
            : "붙여넣기 시간이 지났거나 도구를 사용할 수 없습니다. 직접 붙여넣으세요."
    }
}
