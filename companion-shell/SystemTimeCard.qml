// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import "SettingIntent.js" as Intent
import "WorldClock.js" as WorldClock

Group {
    id: card
    property bool requested: false
    property bool ready: false
    readonly property bool presentationActive: requested && visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    property int generation: 0
    property var snapshot: null
    property string chosen: ""
    property string message: ""
    readonly property bool busy: request.running
    readonly property var zoneIndex: WorldClock.buildSystemZoneIndex(snapshot ? snapshot.zones : [])
    readonly property var visibleZoneRows: WorldClock.filterSystemZoneIndex(zoneIndex, zoneSearch ? zoneSearch.text : "")
    readonly property var visibleZones: visibleZoneRows.map(row => row.id)
    readonly property bool zoneSearchReady: presentationActive && !!snapshot && !busy
    readonly property bool zoneSelectionReady: zoneSearchReady && !!zoneSearch && !zoneSearch.inputMethodComposing

    function validZone(value) {
        return typeof value === "string" && value.length <= 128
            && /^[A-Za-z0-9_][A-Za-z0-9_+.-]*(\/[A-Za-z0-9_][A-Za-z0-9_+.-]*){0,7}$/.test(value)
            && !/[\r\n]/.test(value);
    }
    function validSnapshot(value) {
        return value && validZone(value.zone) && typeof value.canNtp === "boolean"
            && typeof value.ntp === "boolean" && typeof value.synchronized === "boolean"
            && Array.isArray(value.zones) && value.zones.length > 0 && value.zones.length <= 1024
            && value.zones.every(validZone) && new Set(value.zones).size === value.zones.length;
    }
    function start(kind, target) {
        if (!presentationActive || busy) return false;
        const args = ["python3", "-B", Quickshell.shellPath("bridge.py"), "time-settings"];
        if (kind !== "read") {
            if (!snapshot) return false;
            const current = kind === "zone" ? snapshot.zone : snapshot.ntp ? "on" : "off";
            if (kind === "zone") {
                if (!zoneSelectionReady || target !== chosen || !visibleZones.includes(target) || target === current) return false;
            } else if (kind !== "ntp" || !snapshot.canNtp || !["on","off"].includes(target) || target === current) {
                return false;
            }
            args.push(kind, target, current);
        }
        request.generation = generation;
        request.kind = kind;
        request.target = target;
        chosen = "";
        message = kind === "read" ? qsTr("확인하는 중…") : qsTr("변경하는 중…");
        if (request.start(args)) return true;
        snapshot = null;
        message = qsTr("요청을 시작하지 못했습니다. 새로 고침하세요.");
        return false;
    }
    Component.onCompleted: { ready = true; resetPresentation(); }
    onPresentationActiveChanged: if (ready) resetPresentation()
    function resetPresentation() {
        generation = generation === 2147483647 ? 0 : generation + 1;
        snapshot = null;
        chosen = "";
        if (zoneSearch) zoneSearch.text = "";
        message = "";
        if (presentationActive && !busy) start("read", "");
    }
    BridgeProcess {
        id: request
        objectName: "systemTimeRequest"
        timeoutMs: 35000
        property int generation: -1
        property string kind: ""
        property string target: ""
        onFinished: result => {
            if (!card.presentationActive) return;
            if (generation !== card.generation) {
                Qt.callLater(() => card.start("read", ""));
                return;
            }
            const observed = card.validSnapshot(result.value) ? result.value : null;
            card.snapshot = observed;
            card.chosen = "";
            const confirmed = observed && (kind === "read" || (kind === "zone" && observed.zone === target)
                || (kind === "ntp" && observed.ntp === (target === "on")));
            if (!result.ok || !confirmed) {
                card.message = result.message || qsTr("시간 설정을 확인하지 못했습니다. 새로 고침하세요.");
                return;
            }
            card.message = kind === "zone" ? qsTr("시간대를 변경했습니다.")
                : kind === "ntp" ? qsTr("자동 시간 동기화 설정을 변경했습니다.") : "";
        }
    }

    // The release belongs to the action shown at the start of contact.
    component ObservedButton: TouchButton {
        property string intent: ""
        property string heldIntent: ""
        property bool invalidated: false
        signal accepted()
        onIntentChanged: if (heldIntent !== "" && heldIntent !== intent) invalidated = true
        onPressed: { heldIntent = intent; invalidated = intent === ""; }
        onCanceled: { heldIntent = ""; invalidated = false; }
        onClicked: {
            const valid = Intent.accepts(heldIntent,intent,invalidated);
            heldIntent = "";
            invalidated = false;
            if (valid && enabled && visible) accepted();
        }
    }
    ColumnLayout {
        Layout.fillWidth: true
        Layout.margins: 12
        spacing: 8
        ToolLabel {
            theme: card.theme
            heading: true
            text: card.snapshot ? qsTr("시간대: %1").arg(WorldClock.systemZoneLabel(card.snapshot.zone)) : qsTr("시간대: 확인되지 않음")
        }
        ToolField {
            id: zoneSearch
            objectName: "systemTimeZoneSearch"
            theme: card.theme
            label: qsTr("시간대 검색")
            placeholderText: qsTr("도시 또는 지역 (예: 서울, Seoul)")
            maximumLength: 128
            enabled: card.zoneSearchReady
            onTextChanged: card.chosen = ""
            onInputMethodComposingChanged: if (inputMethodComposing) card.chosen = ""
            Keys.onEscapePressed: event => {
                if (inputMethodComposing || !text.length) { event.accepted = false; return; }
                clear();
                event.accepted = true;
            }
        }
        ToolChoice {
            id: zoneChoice
            objectName: "systemTimeZoneChoice"
            theme: card.theme
            label: qsTr("시간대 선택")
            model: [{id:"", label:qsTr("시간대 선택")}].concat(card.visibleZoneRows)
            currentIndex: Math.max(0, model.findIndex(row => row.id === card.chosen))
            onModelChanged: currentIndex = Qt.binding(() => Math.max(0, zoneChoice.model.findIndex(row => row.id === card.chosen)))
            enabled: card.zoneSelectionReady && card.visibleZones.length > 0
            onActivated: index => {
                if (enabled && index >= 0 && index < model.length) card.chosen = model[index].id;
                currentIndex = Qt.binding(() => Math.max(0, zoneChoice.model.findIndex(row => row.id === card.chosen)));
            }
        }
        ToolLabel {
            objectName: "systemTimeZoneSearchCount"
            theme: card.theme
            visible: !!card.snapshot && (zoneSearch.text.trim() !== "" || !card.visibleZones.length)
            text: card.visibleZones.length
                ? qsTr("검색 결과 %1개 / %2개").arg(card.visibleZones.length).arg(card.snapshot ? card.snapshot.zones.length : 0)
                : qsTr("일치하는 시간대가 없습니다. 다른 도시나 지역 이름을 입력하세요.")
            Accessible.role: Accessible.AlertMessage
        }
        ToolLabel {
            objectName: "systemTimeZoneSelected"
            theme: card.theme
            visible: !!card.snapshot && card.visibleZones.includes(card.chosen)
            text: visible ? qsTr("선택한 시간대: %1").arg(WorldClock.systemZoneLabel(card.chosen)) : ""
        }
        TouchButton {
            objectName: "systemTimeClearSearch"
            theme: card.theme
            Layout.fillWidth: true
            visible: zoneSearch.text !== ""
            enabled: card.presentationActive && !card.busy
            text: qsTr("검색어 지우기")
            onClicked: {
                zoneSearch.forceActiveFocus(Qt.TabFocusReason);
                zoneSearch.clear();
            }
        }
        ObservedButton {
            objectName: "systemTimeApply"
            theme: card.theme
            Layout.fillWidth: true
            text: qsTr("시간대 적용")
            enabled: !!card.snapshot && card.zoneSelectionReady && card.chosen !== card.snapshot.zone
                && card.visibleZones.includes(card.chosen)
            intent: Intent.intent(card.generation,"zone",card.chosen,card.snapshot ? card.snapshot.zone : "",enabled && visible)
            onAccepted: card.start("zone", card.chosen)
        }
        ToolLabel {
            theme: card.theme
            heading: true
            text: qsTr("자동 시간 동기화")
        }
        ToolLabel {
            objectName: "systemTimeNtpStatus"
            theme: card.theme
            text: !card.snapshot ? qsTr("확인되지 않음")
                : !card.snapshot.canNtp ? qsTr("지원하지 않는 시스템")
                : card.snapshot.ntp ? qsTr("켜짐") : qsTr("꺼짐")
        }
        ToolLabel {
            objectName: "systemTimeSyncStatus"
            theme: card.theme
            text: !card.snapshot ? qsTr("시계 동기화: 확인되지 않음")
                : card.snapshot.synchronized ? qsTr("시계 동기화: 완료") : qsTr("시계 동기화: 안 됨")
        }
        ObservedButton {
            objectName: "systemTimeNtp"
            theme: card.theme
            Layout.fillWidth: true
            text: card.snapshot && card.snapshot.ntp ? qsTr("자동 동기화 끄기") : qsTr("자동 동기화 켜기")
            enabled: card.presentationActive && !card.busy && !!card.snapshot && card.snapshot.canNtp
            intent: Intent.intent(card.generation,"ntp",card.snapshot && card.snapshot.ntp ? "off" : "on",
                card.snapshot && card.snapshot.ntp ? "on" : "off",enabled && visible)
            onAccepted: card.start("ntp", card.snapshot.ntp ? "off" : "on")
        }
        ToolLabel {
            theme: card.theme
            text: qsTr("시스템 전체에 적용됩니다. 변경 권한이 필요할 수 있습니다.")
        }
        TouchButton {
            objectName: "systemTimeRefresh"
            theme: card.theme
            Layout.fillWidth: true
            text: qsTr("새로 고침")
            enabled: card.presentationActive && !card.busy
            onClicked: card.start("read", "")
        }
        ToolLabel {
            objectName: "systemTimeMessage"
            theme: card.theme
            visible: card.message !== ""
            text: card.message
            Accessible.role: Accessible.AlertMessage
        }
    }
}
