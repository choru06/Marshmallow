// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import "RecordingOptions.js" as Options

// Choices before a portal recording starts: sound, what to record, and a line
// from `portal_record.py --plan --json` saying roughly how long fits. Writes
// the choices into the shared RecordingState; its start button stays the
// card's own "녹화 시작". The last sound choice is kept in shell settings.
ColumnLayout {
    id: sheet
    objectName: "recordingSheet"
    required property var theme
    property var recording: null
    // Options.readPlan() of the last reply, or null.
    property var plan: null
    // "idle" | "loading" | "ready" | "failed"
    property string planState: "idle"
    property double plannedAt: 0
    property bool ready: false
    readonly property bool shown: visible && !!recording && !recording.busy && !recording.nativeMode
    readonly property string savedAudio: Options.audioChoice(theme.editingOptions
        ? theme.editingOptions.recordingAudio : theme.recordingAudio)
    readonly property string audio: recording ? Options.audioChoice(recording.audioChoice) : "none"
    readonly property string target: recording ? Options.targetChoice(recording.targetKind) : "monitor"
    readonly property var audioOptions: Options.audioOptions(plan)
    readonly property var targetOptions: Options.targetOptions(plan)
    readonly property string planLine: Options.planLine(plan, audio, planState)
    readonly property string deviceLine: Options.deviceLine(plan, audio)
    readonly property var notes: Options.planNotes(plan, savedAudio)
    spacing: 8

    // Saved choice first, then whatever the plan says is on offer now. The
    // setting itself is never rewritten because a device is missing today.
    function adopt() {
        if (!recording || recording.busy) return;
        const wanted = Options.audioAvailable(plan, savedAudio) ? savedAudio : "none";
        if (recording.audioChoice !== wanted) recording.audioChoice = wanted;
        if (!targetOptions.some(option => option[0] === recording.targetKind)) recording.targetKind = "monitor";
    }
    function chooseAudio(value) {
        if (!recording || recording.busy || !Options.audioAvailable(plan, value)) return false;
        recording.audioChoice = Options.audioChoice(value);
        if (savedAudio !== recording.audioChoice && typeof theme.setOption === "function")
            theme.setOption("recordingAudio", recording.audioChoice);
        return true;
    }
    function chooseTarget(value) {
        if (!recording || recording.busy || !targetOptions.some(option => option[0] === value)) return false;
        recording.targetKind = value;
        return true;
    }
    // Read-only: wpctl, gst-inspect, free space and the portal's source types.
    // Asked when the sheet appears, at most every ten seconds.
    function refresh() {
        if (!ready || !shown || planner.running || (plannedAt > 0 && Date.now() - plannedAt < 10000)) return false;
        if (!planner.start(["python3", "-B", Quickshell.shellPath("portal_record.py"), "--plan", "--json"])) return false;
        planState = "loading";
        return true;
    }
    function accept(result) {
        plannedAt = Date.now();
        const next = Options.readPlan(result);
        plan = next;
        planState = next ? "ready" : "failed";
        adopt();
    }
    onShownChanged: if (shown) { adopt(); refresh(); }
    onSavedAudioChanged: adopt()
    Component.onCompleted: {
        ready = true;
        if (shown) { adopt(); Qt.callLater(refresh); }
    }

    BridgeProcess {
        id: planner
        objectName: "recordingPlanRequest"
        timeoutMs: 15000
        onFinished: result => sheet.accept(result)
    }

    ToolLabel {
        theme: sheet.theme
        text: "소리"
        Accessible.ignored: true
    }
    Segmented {
        objectName: "recordingAudioChoice"
        Layout.fillWidth: true
        theme: sheet.theme
        label: "녹화할 소리"
        options: sheet.audioOptions
        current: sheet.audio
        onChosen: value => sheet.chooseAudio(value)
    }
    ToolLabel {
        theme: sheet.theme
        text: "대상"
        visible: sheet.targetOptions.length > 1
        Accessible.ignored: true
    }
    Segmented {
        objectName: "recordingTargetChoice"
        Layout.fillWidth: true
        visible: sheet.targetOptions.length > 1
        theme: sheet.theme
        label: "녹화 대상"
        options: sheet.targetOptions
        current: sheet.target
        onChosen: value => sheet.chooseTarget(value)
    }
    ListRow {
        objectName: "recordingMultipleToggle"
        theme: sheet.theme
        toggle: true
        divider: false
        text: "여러 개 선택"
        note: sheet.target === "window" ? "창을 나란히 한 영상에 담습니다." : "화면을 나란히 한 영상에 담습니다."
        current: !!sheet.recording && sheet.recording.multipleSources
        enabled: !!sheet.recording && !sheet.recording.busy
        onClicked: if (sheet.recording && !sheet.recording.busy) sheet.recording.multipleSources = !current
    }
    ToolLabel {
        objectName: "recordingPlanLine"
        theme: sheet.theme
        color: sheet.theme.ink
        text: sheet.planLine
    }
    ToolLabel {
        objectName: "recordingDeviceLine"
        theme: sheet.theme
        visible: text !== ""
        text: sheet.deviceLine
    }
    Repeater {
        model: sheet.notes
        delegate: ToolLabel {
            required property var modelData
            required property int index
            objectName: "recordingPlanNote" + index
            theme: sheet.theme
            text: modelData
            font.pixelSize: sheet.theme.typeScale.caption
        }
    }
}
