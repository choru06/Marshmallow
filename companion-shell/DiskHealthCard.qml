// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "design.js" as Design
import "Format.js" as Format
import "DiskHealthLogic.js" as Health

// This button reads an existing record, it never orders a disk test. No
// lookup on expansion, search, unlock, or wake, and no background polling.
Group {
    id: card
    required property bool requested
    property bool sessionActive: true
    readonly property bool presented: requested && sessionActive && visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    property var snapshot: null
    property bool attempted: false
    property string refusal: ""

    function stateText() {
        if (!sessionActive) return qsTr("디스크 상태 확인 일시 중지");
        if (request.running) return qsTr("디스크 기록 확인 중…");
        if (!attempted) return qsTr("저장된 SMART 기록만 읽습니다. 새 검사는 실행하지 않습니다.");
        if (refusal === "disk-health-denied") return qsTr("디스크 기록을 읽을 권한이 없습니다.");
        if (refusal === "disk-health-no-service") return qsTr("디스크 관리 서비스가 실행 중이 아닙니다.");
        if (!snapshot) return qsTr("디스크 기록 확인 불가");
        if (!snapshot.rows.length)
            return snapshot.partial ? qsTr("확인된 디스크가 없습니다.") : qsTr("표시할 디스크가 없습니다.");
        if (snapshot.warnings)
            return qsTr("기록에 경고 %1개 · 중요한 파일부터 백업하세요.").arg(snapshot.warnings);
        return qsTr("디스크 %1개의 저장된 기록").arg(snapshot.rows.length);
    }
    function levelText(state) {
        switch (state) {
        case "failing": return qsTr("고장 위험");
        case "warning": return qsTr("주의");
        case "ok": return qsTr("기록상 경고 없음");
        case "disabled": return qsTr("SMART 꺼짐");
        case "unsupported": return qsTr("SMART 미지원");
        case "not-collected": return qsTr("SMART 기록 수집 전");
        case "not-reported": return qsTr("SMART 정보 미제공");
        default: return qsTr("판단 불가");
        }
    }
    function diskName(row) {
        const name = row.node || qsTr("디스크 %1").arg(row.ordinal);
        const kind = row.source === "nvme" ? "NVMe" : row.source === "ata" ? "ATA" : "";
        return [name, kind, Format.storageBytes(row.size).replace(" ", "\u00a0")].filter(Boolean).join(" · ");
    }
    function detailText(row) {
        const info = [];
        if (row.badSectors > 0) info.push(qsTr("불량 섹터 %1개").arg(row.badSectors));
        if (row.mediaErrors > 0) info.push(qsTr("미디어 오류 %1건").arg(row.mediaErrors));
        if (row.percentUsed !== null) info.push(qsTr("예상 수명 %1% 사용").arg(row.percentUsed));
        if (row.temperatureC !== null) info.push(qsTr("%1 °C").arg(row.temperatureC));
        if (row.powerOnHours !== null) info.push(qsTr("사용 %1시간").arg(row.powerOnHours));
        return info.join(" · ");
    }
    function logText(log) {
        switch (log) {
        case "denied": return qsTr("NVMe 상세 기록을 읽을 권한이 없습니다.");
        case "unavailable": return qsTr("NVMe 상세 기록을 읽지 못했습니다.");
        case "skipped": return qsTr("NVMe 상세 기록을 조회하지 않았습니다.");
        default: return "";
        }
    }
    function refresh() {
        if (!presented || request.running) return false;
        snapshot = null;
        refusal = "";
        attempted = true;
        return request.start([request.daemon || "marshmallow-daemon", "--helper", "disk-health"]);
    }
    onPresentedChanged: if (!presented) {
        // BridgeProcess permits a single request. Closing retires that read,
        // even if the user reopens the card before it finishes.
        attempted = false;
        snapshot = null;
        refusal = "";
    }
    BridgeProcess {
        id: request
        objectName: "diskHealthRequest"
        timeoutMs: 15000
        onFinished: result => {
            if (!card.presented || !card.attempted) return;
            if (result.ok === true) card.snapshot = Health.observed(result.value);
            else if (["disk-health-denied", "disk-health-no-service"].includes(result.error))
                card.refusal = result.error;
        }
    }
    ColumnLayout {
        Layout.fillWidth: true
        Layout.margins: Design.spacing[2]
        spacing: Design.spacing[1]
        ToolLabel {
            objectName: "diskHealthState"
            theme: card.theme
            heading: !!card.snapshot?.warnings
            text: card.stateText()
        }
        TouchButton {
            objectName: "diskHealthRefresh"
            theme: card.theme
            Layout.fillWidth: true
            text: card.attempted ? qsTr("다시 보기") : qsTr("기록 보기")
            label: card.attempted ? qsTr("디스크 상태 기록 다시 보기") : qsTr("디스크 상태 기록 보기")
            enabled: card.presented && !request.running
            onClicked: card.refresh()
        }
        ToolLabel {
            objectName: "diskHealthPartial"
            theme: card.theme
            color: card.theme.ink
            visible: text !== ""
            text: card.snapshot?.truncated ? qsTr("일부 항목만 표시합니다. 전체 상태를 판단할 수 없습니다.")
                : card.snapshot?.partial ? qsTr("일부 기록은 확인할 수 없습니다.") : ""
        }
        Repeater {
            model: card.snapshot?.rows ?? []
            ColumnLayout {
                id: disk
                required property int index
                required property var modelData
                objectName: "diskHealthRow-" + index
                Layout.fillWidth: true
                Layout.topMargin: Design.spacing[1]
                spacing: Design.spacing[1]
                ToolLabel {
                    objectName: "diskHealthName-" + disk.index
                    theme: card.theme
                    heading: true
                    text: card.diskName(disk.modelData)
                }
                ToolLabel {
                    objectName: "diskHealthLevel-" + disk.index
                    theme: card.theme
                    color: card.theme.ink
                    text: card.levelText(disk.modelData.state)
                }
                ToolLabel {
                    objectName: "diskHealthUpdated-" + disk.index
                    theme: card.theme
                    text: disk.modelData.updatedMs === null ? qsTr("기록 시각 미상")
                        : qsTr("기록 시각 %1").arg(Qt.formatDateTime(new Date(disk.modelData.updatedMs), "yyyy-MM-dd HH:mm"))
                }
                ToolLabel {
                    objectName: "diskHealthLog-" + disk.index
                    theme: card.theme
                    visible: text !== ""
                    text: card.logText(disk.modelData.log)
                }
                ToolLabel {
                    objectName: "diskHealthDetail-" + disk.index
                    theme: card.theme
                    visible: text !== ""
                    text: card.detailText(disk.modelData)
                }
            }
        }
    }
}
