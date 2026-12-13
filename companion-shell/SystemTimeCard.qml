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
    // timedate1 is absent: the controls are hidden and only the reason stays.
    property bool serviceMissing: false
    property string unavailableReason: ""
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
    function validLocaleName(value) {
        return value === null || (typeof value === "string" && /^[A-Za-z0-9_.@-]{1,64}$/.test(value));
    }
    // localRtc and locale are optional: an older provider may not report them.
    function validSnapshot(value) {
        return value && validZone(value.zone) && typeof value.canNtp === "boolean"
            && typeof value.ntp === "boolean" && typeof value.synchronized === "boolean"
            && (value.localRtc === undefined || value.localRtc === null || typeof value.localRtc === "boolean")
            && (value.locale === undefined || value.locale === null || (typeof value.locale === "object"
                && validLocaleName(value.locale.lang) && validLocaleName(value.locale.time)))
            && Array.isArray(value.zones) && value.zones.length > 0 && value.zones.length <= 1024
            && value.zones.every(validZone) && new Set(value.zones).size === value.zones.length;
    }
    function localeLabel(value) {
        return value ? value : qsTr("시스템 기본값");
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
        // One request per press. polkit may open the session's authentication dialog.
        message = kind === "read" ? qsTr("확인하는 중…") : qsTr("변경하는 중… 관리자 인증 창이 열리면 인증하세요.");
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
        serviceMissing = false;
        unavailableReason = "";
        if (presentationActive && !busy) start("read", "");
    }
    BridgeProcess {
        id: request
        objectName: "systemTimeRequest"
        // A write may wait while the person types a password (helper limit 135 s).
        timeoutMs: 150000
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
            card.serviceMissing = !result.ok && result.error === "time-missing" && !observed;
            card.unavailableReason = card.serviceMissing ? (result.message
                || qsTr("이 시스템에는 날짜·시간 서비스가 없어 여기서 바꿀 수 없습니다.")) : "";
            if (card.serviceMissing) {
                card.message = "";
                return;
            }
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
            objectName: "systemTimeUnavailable"
            theme: card.theme
            heading: true
            visible: card.serviceMissing
            text: card.unavailableReason
            Accessible.role: Accessible.AlertMessage
        }
        ColumnLayout {
            objectName: "systemTimeControls"
            Layout.fillWidth: true
            spacing: 8
            visible: !card.serviceMissing
            ToolLabel {
                theme: card.theme
                heading: true
                text: card.snapshot ? qsTr("시간대: %1").arg(WorldClock.systemZoneLabel(card.snapshot.zone)) : qsTr("시간대: 확인되지 않음")
            }
            ToolLabel {
                objectName: "systemTimeRtcWarning"
                theme: card.theme
                heading: true
                visible: !!card.snapshot && card.snapshot.localRtc === true
                text: qsTr("주의: 하드웨어 시계가 현지 시간으로 설정되어 있습니다. 다른 운영체제와 함께 쓰지 않는다면 UTC가 안전합니다. 이 설정은 여기서 바꾸지 않습니다.")
                Accessible.role: Accessible.AlertMessage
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
                    : !card.snapshot.canNtp ? qsTr("이 시스템에서는 자동 시간 동기화를 쓸 수 없습니다.")
                    : card.snapshot.ntp ? qsTr("켜짐") : qsTr("꺼짐")
            }
            ToolLabel {
                objectName: "systemTimeSyncStatus"
                theme: card.theme
                text: !card.snapshot ? qsTr("시계 동기화: 확인되지 않음")
                    : card.snapshot.synchronized ? qsTr("시계 동기화: 완료")
                    : card.snapshot.ntp ? qsTr("시계 동기화: 아직 안 됨 (시간 서버 응답 대기 중)")
                    : qsTr("시계 동기화: 안 됨")
            }
            ObservedButton {
                objectName: "systemTimeNtp"
                theme: card.theme
                Layout.fillWidth: true
                text: card.snapshot && card.snapshot.ntp ? qsTr("자동 동기화 끄기") : qsTr("자동 동기화 켜기")
                // Only a control this system can use is shown.
                visible: !card.snapshot || card.snapshot.canNtp
                enabled: card.presentationActive && !card.busy && !!card.snapshot && card.snapshot.canNtp
                intent: Intent.intent(card.generation,"ntp",card.snapshot && card.snapshot.ntp ? "off" : "on",
                    card.snapshot && card.snapshot.ntp ? "on" : "off",enabled && visible)
                onAccepted: card.start("ntp", card.snapshot.ntp ? "off" : "on")
            }
            ToolLabel {
                theme: card.theme
                text: qsTr("시스템 전체에 적용됩니다. 바꿀 때 관리자 인증 창이 열릴 수 있습니다.")
            }
            ToolLabel {
                objectName: "systemTimeLocale"
                theme: card.theme
                visible: !!card.snapshot && !!card.snapshot.locale
                text: card.snapshot && card.snapshot.locale ? qsTr("언어: %1 · 날짜와 시간 형식: %2 (보기 전용, 여기서는 바꿀 수 없습니다)")
                    .arg(card.localeLabel(card.snapshot.locale.lang)).arg(card.localeLabel(card.snapshot.locale.time)) : ""
            }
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
