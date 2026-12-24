// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "design.js" as Design
import "Format.js" as Format

// A manual snapshot of mounted filesystems. Opening the disclosure, search,
// unlock and resume are not permission to start or repeat a measurement.
Group {
    id: card
    required property bool requested
    property bool sessionActive: true
    readonly property bool presented: requested && sessionActive && visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    property var snapshot: null
    property bool attempted: false

    function validRow(row) {
        // The Rust helper owns thresholds; never infer a second warning from
        // rounded GB or a usage percentage that excludes reserved blocks.
        return Format.storageSpace(row) !== null
            && typeof row.mountPoint === "string" && row.mountPoint.startsWith("/") && row.mountPoint.length <= 4096
            && !/[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u2028-\u202e\u2066-\u2069]/.test(row.mountPoint)
            && Number.isSafeInteger(row.used) && row.used >= 0 && row.used <= row.total - row.available
            && row.reserved === row.total - row.available - row.used
            && Number.isInteger(row.usedPercent) && row.usedPercent >= 0 && row.usedPercent <= 100
            && ["ok", "low", "critical", "read-only"].includes(row.level)
            && row.readOnly === (row.level === "read-only")
            && (row.readOnly || row.available > 0 || row.level === "critical");
    }
    function observed(value) {
        if (!value || typeof value.partial !== "boolean" || !Array.isArray(value.filesystems)
                || !Array.isArray(value.unmeasured) || value.filesystems.length + value.unmeasured.length > 64)
            return null;
        const critical = [], low = [], other = [], seen = new Set();
        let partial = value.partial || value.unmeasured.length > 0;
        for (const row of value.filesystems) {
            if (!validRow(row) || seen.has(row.mountPoint)) {
                partial = true;
                continue;
            }
            seen.add(row.mountPoint);
            const rows = row.level === "critical" ? critical : row.level === "low" ? low : other;
            rows.push({path: row.mountPoint, level: row.level, total: row.total, available: row.available});
        }
        // A healthy root must not bury a nearly full data volume.
        return {rows: critical.concat(low, other), warnings: critical.length + low.length,
                partial: partial, time: Qt.formatTime(new Date(), "HH:mm")};
    }
    function stateText() {
        if (!sessionActive) return qsTr("디스크 공간 확인 일시 중지");
        if (request.running) return qsTr("디스크 공간 확인 중…");
        if (!attempted) return qsTr("연결된 디스크의 여유 공간을 확인하세요.");
        if (!snapshot) return qsTr("디스크 공간 확인 불가");
        if (!snapshot.rows.length)
            return snapshot.partial ? qsTr("확인된 디스크가 없습니다.") : qsTr("표시할 디스크가 없습니다.");
        if (snapshot.warnings)
            return qsTr("공간 부족 %1개 · %2").arg(snapshot.warnings).arg(snapshot.time);
        return qsTr("%1 · 파일 시스템 %2개").arg(snapshot.time).arg(snapshot.rows.length);
    }
    function amount(bytes) {
        // Keep the unit with its quantity when large type forces a line break.
        return Format.storageBytes(bytes).replace(" ", "\u00a0");
    }
    function levelText(level) {
        switch (level) {
        case "critical": return qsTr("공간 매우 부족");
        case "low": return qsTr("공간 부족");
        case "read-only": return qsTr("읽기 전용");
        default: return qsTr("여유 있음");
        }
    }
    function refresh() {
        if (!presented || request.running) return false;
        snapshot = null;
        attempted = true;
        return request.start([request.daemon || "marshmallow-daemon", "--helper", "disk-space"]);
    }
    onPresentedChanged: if (!presented) {
        // BridgeProcess permits only one outstanding request. Clearing its
        // acceptance here also retires late replies after a quick reopen.
        attempted = false;
        snapshot = null;
    }
    BridgeProcess {
        id: request
        objectName: "diskSpaceRequest"
        timeoutMs: 10000
        onFinished: result => {
            if (!card.presented || !card.attempted) return;
            card.snapshot = result.ok === true ? card.observed(result.value) : null;
        }
    }
    ColumnLayout {
        Layout.fillWidth: true
        Layout.margins: Design.spacing[2]
        spacing: Design.spacing[1]
        ToolLabel {
            objectName: "diskSpaceState"
            theme: card.theme
            heading: !!card.snapshot?.warnings
            text: card.stateText()
        }
        TouchButton {
            objectName: "diskSpaceRefresh"
            theme: card.theme
            Layout.fillWidth: true
            text: card.attempted ? qsTr("다시 확인") : qsTr("확인")
            label: card.attempted ? qsTr("저장 장치별 여유 공간 다시 확인") : qsTr("저장 장치별 여유 공간 확인")
            enabled: card.presented && !request.running
            onClicked: card.refresh()
        }
        ToolLabel {
            objectName: "diskSpacePartial"
            theme: card.theme
            color: card.theme.ink
            visible: text !== ""
            text: card.snapshot?.partial ? qsTr("일부 디스크의 여유 공간을 확인하지 못했습니다. 다시 확인하세요.") : ""
        }
        Repeater {
            model: card.snapshot?.rows ?? []
            ColumnLayout {
                id: volume
                required property int index
                required property var modelData
                objectName: "diskSpaceRow-" + index
                Layout.fillWidth: true
                Layout.topMargin: Design.spacing[1]
                spacing: Design.spacing[1]
                ToolLabel {
                    objectName: "diskSpaceMount-" + volume.index
                    theme: card.theme
                    heading: true
                    text: volume.modelData.path
                }
                ToolLabel {
                    objectName: "diskSpaceLevel-" + volume.index
                    theme: card.theme
                    color: volume.modelData.level === "ok" ? card.theme.secondary : card.theme.ink
                    text: card.levelText(volume.modelData.level)
                }
                ToolLabel {
                    objectName: "diskSpaceUsage-" + volume.index
                    theme: card.theme
                    text: (volume.modelData.level === "read-only" ? qsTr("%1 남음 · 총 %2") : qsTr("여유 %1 · 총 %2"))
                        .arg(card.amount(volume.modelData.available)).arg(card.amount(volume.modelData.total))
                }
                StorageMeter {
                    objectName: "diskSpaceTrack-" + volume.index
                    fillName: "diskSpaceUnavailableFill-" + volume.index
                    theme: card.theme
                    visible: volume.modelData.level !== "read-only"
                    availableFraction: volume.modelData.available / volume.modelData.total
                }
            }
        }
    }
}
