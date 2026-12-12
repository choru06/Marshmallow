import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs as NativeDialogs
import Marshmallow.Kit 1.0

MallowWindow {
    id: root
    title: qsTr("마시멜로 디스크 공간")
    width: 980
    height: 720
    minimumHeight: 520
    readonly property var result: host.diskResult
    readonly property bool hasResult: !!result.path
    property bool largest: false
    property bool logicalMode: false
    property bool typeMode: false
    property string filterText: ""
    property int selectedRank: -1
    property int actionEpoch: 0
    onLogicalModeChanged: actionEpoch += 1
    onLargestChanged: actionEpoch += 1
    onTypeModeChanged: actionEpoch += 1
    onFilterTextChanged: actionEpoch += 1
    readonly property var categoryLabels: ({images:qsTr("이미지·텍스처"), models:qsTr("3D 모델·프로젝트"), video:qsTr("동영상"), audio:qsTr("음악·오디오"), archives:qsTr("압축 파일"), documents:qsTr("문서"), code:qsTr("코드·설정"), other:qsTr("기타 파일")})
    readonly property string metric: logicalMode ? "logical" : "allocated"
    readonly property real total: hasResult ? Number(result[metric]) : 0
    readonly property var childRows: hasResult ? (logicalMode ? result.logicalChildren : result.children) : []
    readonly property var sourceRows: hasResult ? (largest ? (logicalMode ? result.logicalFiles : result.files) : childRows) : []
    readonly property var rows: typeMode && hasResult ? result.categories.slice().sort((a,b) => b[metric]-a[metric])
        : sourceRows.filter(r => !filterText || r.name.toLocaleLowerCase().includes(filterText.toLocaleLowerCase()) || r.path.toLocaleLowerCase().includes(filterText.toLocaleLowerCase()))
    readonly property var reasons: ({
        "cancelled": qsTr("사용자 중단"), "entry-limit": qsTr("항목 한도"),
        "time-limit": qsTr("시간 한도")
    })

    function rowAction(row) {
        if (!row || !hasResult || host.diskBusy || typeMode
                || !Number.isInteger(result.generation)) return null
        const rank = row.rankIndex
        if (!Number.isInteger(rank) || rank < 0) return null
        const current = sourceRows[rank]
        if (!current || current.rankIndex !== rank || current.path !== row.path
                || current.directory !== row.directory
                || !rows.some(value => value.rankIndex === rank && value.path === row.path)) return null
        return {epoch:actionEpoch, generation:result.generation, rank:rank,
            logical:logicalMode, largest:largest, path:row.path,
            action:row.directory && !largest ? "drill" : "copy"}
    }
    function applyRowAction(expected, row) {
        const current = rowAction(row)
        if (!expected || !current || expected.epoch !== current.epoch
                || expected.generation !== current.generation || expected.rank !== current.rank
                || expected.logical !== current.logical || expected.largest !== current.largest
                || expected.path !== current.path || expected.action !== current.action) return false
        if (expected.action === "drill")
            return host.drillDiskRank(expected.rank, expected.logical, expected.generation)
        const copied = host.copyDiskPath(expected.rank, expected.logical, expected.largest, expected.generation)
        if (copied && expected.epoch === actionEpoch && expected.generation === result.generation)
            selectedRank = expected.rank
        return copied
    }
    function clearFilter() {
        filterText = ""
        filter.clear()
    }
    function bytes(value) {
        let v = Math.max(0, Number(value) || 0)
        const units = ["B", "KiB", "MiB", "GiB", "TiB", "PiB"]
        let i = 0
        while (v >= 1024 && i < units.length-1) { v /= 1024; i += 1 }
        return v.toFixed(i ? 1 : 0) + " " + units[i]
    }
    function detail() {
        if (!hasResult) return ""
        const c = result.counters
        return qsTr("%1개 조사 · 오류 %2 · 깊이 제한 %3 · 변경 %4\n링크 %5 · 다른 장치 %6 · 중복 %7 · 특수 파일 %8 제외")
            .arg(c.entries).arg(c.errors).arg(c.depth).arg(c.changed).arg(c.links).arg(c.mounts).arg(c.duplicates).arg(c.special)
    }
    Connections {
        target: root.host
        function onDiskLocationChanged() { root.clearFilter() }
        function onDiskChanged() { root.selectedRank = -1; list.positionViewAtBeginning() }
    }
    NativeDialogs.FolderDialog {
        id: folderDialog
        title: qsTr("분석할 로컬 폴더 선택")
        onAccepted: root.host.scanDisk(selectedFolder)
    }
    Shortcut {
        sequences: [StandardKey.Open]
        enabled: !root.host.diskBusy && !folderDialog.visible
        onActivated: folderDialog.open()
    }
    Shortcut {
        sequence: "F5"
        enabled: !root.host.diskBusy && !folderDialog.visible && root.hasResult
        onActivated: root.host.refreshDisk()
    }
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 10
        spacing: 6
        RowLayout {
            Layout.fillWidth: true
            MallowLabel {
                theme: root.theme
                heading: true
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                text: qsTr("디스크 공간")
                wrapMode: Text.NoWrap
                elide: Text.ElideRight
            }
            MallowButton {
                theme: root.theme
                objectName: "diskOpen"
                text: qsTr("폴더")
                primary: true
                enabled: !root.host.diskBusy
                onClicked: folderDialog.open()
            }
            MallowButton {
                theme: root.theme
                objectName: "diskCancel"
                text: root.host.diskBusy ? qsTr("중단") : qsTr("갱신")
                enabled: root.host.diskBusy || root.hasResult
                onClicked: root.host.diskBusy ? root.host.cancelDisk() : root.host.refreshDisk()
            }
        }
        RowLayout {
            Layout.fillWidth: true
            MallowButton {
                theme: root.theme
                objectName: "diskBack"
                text: "‹"
                Accessible.name: qsTr("이전 분석 폴더")
                enabled: root.host.diskCanBack
                onClicked: root.host.backDisk()
            }
            MallowButton {
                theme: root.theme
                objectName: "diskParent"
                text: "↑"
                Accessible.name: qsTr("상위 폴더 분석")
                enabled: root.hasResult && root.result.hasParent && !root.host.diskBusy
                onClicked: root.host.parentDisk()
            }
            MallowLabel {
                theme: root.theme
                objectName: "diskPath"
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                text: root.hasResult ? root.result.path : qsTr("분석할 폴더를 선택하세요.")
                wrapMode: Text.NoWrap
                elide: Text.ElideMiddle
            }
            MallowButton {
                theme: root.theme
                objectName: "diskCopySummary"
                text: qsTr("요약 복사")
                enabled: root.hasResult && !root.host.diskBusy
                onClicked: root.host.copyDiskSummary(root.logicalMode)
            }
        }
        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            objectName: "diskStatus"
            textFormat: Text.PlainText
            Accessible.role: Accessible.AlertMessage
            visible: text.length > 0
            text: root.host.diskStatus + (root.host.diskBusy ? " · " + qsTr("%1개 조사").arg(root.host.diskEntries) : "")
            maximumLineCount: 2
            elide: Text.ElideRight
        }
        MallowLabel {
            theme: root.theme
            objectName: "diskPartial"
            Layout.fillWidth: true
            visible: root.hasResult && !root.result.complete
            text: visible ? qsTr("부분 결과 · %1").arg(root.reasons[root.result.reason] || (root.result.counters.changed ? qsTr("분석 중 폴더 변경 감지") : qsTr("접근 오류 또는 깊이 제한"))) : ""
            maximumLineCount: 2
            elide: Text.ElideRight
        }
        MallowCard {
            theme: root.theme
            Layout.fillWidth: true
            visible: root.hasResult
            implicitHeight: summary.implicitHeight+16
            ColumnLayout {
                id: summary
                anchors.fill: parent
                anchors.margins: 8
                spacing: 4
                MallowLabel {
                    theme: root.theme
                    heading: true
                    Layout.fillWidth: true
                    text: qsTr("할당량 %1 · 논리 크기 %2").arg(root.bytes(root.result.allocated)).arg(root.bytes(root.result.logical))
                }
                DiskBreakdown {
                    id: breakdown
                    theme: root.theme
                    Layout.fillWidth: true
                    rows: root.childRows
                    metric: root.metric
                    total: root.total
                    formatBytes: root.bytes
                    interactive: !root.host.diskBusy
                    snapshotGeneration: root.result.generation || 0
                    onSegmentPicked: (index, generation, metric) => {
                        if (root.host.diskBusy || generation !== root.result.generation || metric !== root.metric) return
                        const row = root.childRows[index]
                        if (!row || row.rankIndex !== index) return
                        if (row.directory) root.host.drillDiskRank(index, metric === "logical", generation)
                        else {
                            root.typeMode = false; root.largest = false; root.clearFilter()
                            if (generation !== root.result.generation || metric !== root.metric) return
                            root.selectedRank = row.rankIndex
                            list.positionViewAtIndex(index, ListView.Contain)
                        }
                    }
                }
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    font.pixelSize: root.theme.caption
                    text: root.detail()
                    maximumLineCount: root.width >= 640 ? 2 : 1
                    elide: Text.ElideRight
                    Accessible.name: root.detail()
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            MallowButton {
                theme: root.theme
                objectName: "diskAllocatedMode"
                text: qsTr("할당량")
                primary: !root.logicalMode
                Layout.fillWidth: true
                onClicked: { root.logicalMode = false; root.selectedRank = -1; list.positionViewAtBeginning() }
            }
            MallowButton {
                theme: root.theme
                objectName: "diskLogicalMode"
                text: qsTr("논리 크기")
                primary: root.logicalMode
                Layout.fillWidth: true
                onClicked: { root.logicalMode = true; root.selectedRank = -1; list.positionViewAtBeginning() }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            MallowButton {
                theme: root.theme
                objectName: "diskChildren"
                Layout.fillWidth: true
                text: qsTr("하위 항목")
                primary: !root.largest && !root.typeMode
                onClicked: { root.typeMode = false; root.largest = false; root.selectedRank = -1; list.positionViewAtBeginning() }
            }
            MallowButton {
                theme: root.theme
                objectName: "diskLargest"
                Layout.fillWidth: true
                text: qsTr("대용량 파일")
                primary: root.largest && !root.typeMode
                onClicked: { root.typeMode = false; root.largest = true; root.selectedRank = -1; list.positionViewAtBeginning() }
            }
            MallowButton {
                theme: root.theme
                Layout.fillWidth: true
                objectName: "diskTypes"
                text: qsTr("파일 유형")
                primary: root.typeMode
                onClicked: { root.typeMode = true; list.positionViewAtBeginning() }
            }
        }
        MallowField {
            id: filter
            objectName: "diskFilter"
            theme: root.theme
            Layout.fillWidth: true
            visible: root.hasResult && !root.typeMode
            maximumLength: 120
            placeholderText: qsTr("상위 목록의 파일명·경로 검색")
            Accessible.name: placeholderText
            onTextEdited: if (!inputMethodComposing) root.filterText = text
            onInputMethodComposingChanged: if (!inputMethodComposing) root.filterText = text
        }
        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            visible: root.hasResult
            text: root.typeMode ? qsTr("확장자 기준 파일 분류 · 디렉터리 자체 할당량 제외") : qsTr("%1 기준 상위 %2개 중 %3개 표시 · %4").arg(root.logicalMode ? qsTr("논리 크기") : qsTr("할당량")).arg(root.sourceRows.length).arg(root.rows.length)
                .arg(root.largest ? qsTr("전체 하위 파일") : qsTr("직접 하위 항목"))
            font.pixelSize: root.theme.caption
        }
        ListView {
            id: list
            objectName: "diskRows"
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: 100
            clip: true
            model: root.rows
            spacing: 4
            reuseItems: true
            ScrollBar.vertical: ScrollBar {}
            delegate: MallowButton {
                id: entry
                required property var modelData
                required property int index
                objectName: "diskRow" + index
                theme: root.theme
                width: list.width
                height: Math.max(66, implicitHeight)
                text: root.typeMode ? (root.categoryLabels[modelData.name] || modelData.name) : root.largest ? modelData.path : modelData.name
                Accessible.name: (root.typeMode ? qsTr("파일 유형: ") : modelData.directory ? qsTr("폴더 분석: ") : qsTr("파일 경로 복사: ")) + text
                    + " · " + root.bytes(modelData[root.metric])
                primary: !root.typeMode && root.selectedRank === modelData.rankIndex
                enabled: !root.host.diskBusy && !root.typeMode
                contentItem: ColumnLayout {
                    // Match the shared button's press displacement without moving the hit target.
                    transform: Translate { y: entry.paintedY }
                    spacing: 3
                    Text {
                        Layout.fillWidth: true
                        text: (!root.typeMode && !root.filterText && !root.largest && entry.index < 8 ? String(entry.index + 1) + ". " : "") + (entry.modelData.directory ? "▸ " : "") + entry.text
                        textFormat: Text.PlainText
                        objectName: "diskRowTitle"
                        color: root.typeMode ? root.theme.ink : entry.contentInk
                        font.pixelSize: root.theme.body
                        elide: Text.ElideMiddle
                    }
                    Text {
                        Layout.fillWidth: true
                        text: (root.typeMode ? qsTr("%1개 · ").arg(entry.modelData.count) : "") + qsTr("%1 할당 · %2 논리 · %3%").arg(root.bytes(entry.modelData.allocated)).arg(root.bytes(entry.modelData.logical))
                            .arg((root.total > 0 ? entry.modelData[root.metric] / root.total * 100 : 0).toFixed(1))
                        textFormat: Text.PlainText
                        objectName: "diskRowDetail"
                        color: root.typeMode ? root.theme.muted : entry.secondaryContentInk
                        font.pixelSize: root.theme.caption
                        elide: Text.ElideRight
                    }
                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 5
                        color: root.theme.view
                        radius: 2
                        Rectangle {
                            height: parent.height
                            width: parent.width * (root.total > 0 ? Math.min(1, entry.modelData[root.metric] / root.total) : 0)
                            color: !root.typeMode && !root.filterText && !root.largest && entry.index < 8 ? breakdown.shades[entry.index % breakdown.shades.length] : root.theme.accent
                            opacity: !root.typeMode && !root.filterText && !root.largest && entry.index >= 4 && entry.index < 8 ? 0.65 : 1
                            radius: 2
                        }
                    }
                }
                // Keep the original observation across the native press/release.
                // Keyboard and accessibility activation may acquire a fresh intent.
                property var heldAction: undefined
                onPressed: heldAction = root.rowAction(modelData)
                onCanceled: heldAction = undefined
                onClicked: {
                    const expected = heldAction === undefined ? root.rowAction(modelData) : heldAction
                    heldAction = undefined
                    root.applyRowAction(expected, modelData)
                }
            }
        }
        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            font.pixelSize: root.theme.caption
            text: qsTr("읽기 전용 · 파일 선택 시 경로 복사 · 실제 볼륨 사용량과 다를 수 있습니다.")
        }
    }
}
