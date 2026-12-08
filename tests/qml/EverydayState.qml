// SPDX-License-Identifier: MIT
import QtQuick

QtObject {
    id: state
    required property var theme
    property string page: "tools"
    property string displayedPage: page
    property string toolTab: "units"
    property string actionMessage: ""
    property color panelColor: theme.paper
    property bool blurAvailable: false
    property bool calendarOpen: false
    property bool captureReady: true
    property bool notificationBusy: false
    property bool quiet: false
    property var notify: null
    property var device: null
    property var modules: []
    property var sessionActions: []
    property QtObject clock: QtObject { property date date: new Date(2026, 11, 2, 10, 30) }
    // Page stubs (tests/qml/everyday_tools-stubs) read this flag.
    property bool busy: false
    property QtObject shellTimer: QtObject {
        property bool running: false
        property bool paused: false
        property bool finished: false
        function start(minutes) {}
        function startFocus(minutes) {}
    }
    // Only the system capture boundary is fake, never a real Spectacle invocation.
    property QtObject captureTool: QtObject {
        // Match CaptureState's completion contract without invoking system capture.
        signal markPreviewFinished(var owner, var source, var value)
        signal markSaved(var owner, var source, var value)
        property bool available: true
        property bool busy: false
        property bool opening: false
        property string mode: "full"
        property int delaySeconds: 0
        property bool includePointer: false
        property string phase: "idle"
        property int remainingSeconds: 0
        property string statusText: "전체 화면·영역·활성 창을 사진 폴더에 저장합니다."
        property string errorMessage: ""
        property var recentCaptures: []
        property var forgetUndo: null
        readonly property bool canUndoForget: false
        signal forgetUndoAboutToDisappear()
        readonly property var lastCapture: recentCaptures.length ? recentCaptures[0] : null
        function lookupCapture(path) { return recentCaptures.find(entry => entry.path === path) || null; }
        function openCapture(kind, path) { return false; }
        function copyCapturePath(path) { return false; }
        function copyCaptureImage(path) { return false; }
        function clearRecent() { recentCaptures = []; return true; }
        function start(mode, seconds, pointer) { busy = true; phase = "waiting"; return true; }
        function cancel() { busy = false; phase = "idle"; }
        function openLastFile() {}
        function openLastFolder() {}
        function copyLastPath() {}
    }
    function openPage(name) { page = name; }
    function openTools(tab) { toolTab = tab; page = "tools"; }
    function openNotifications() {}
    function showDockFromControls() {}
}
