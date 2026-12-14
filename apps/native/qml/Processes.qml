import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window
import Marshmallow.Kit 1.0
import "../../../companion-shell/mallow-kit/SemanticKeys.js" as Activation
import "MemoryFormat.js" as MemoryFormat
import "ProcessUsage.js" as Usage

MallowWindow {
    id: root
    title: qsTr("마시멜로 작업 관리자")
    width: 600
    height: 680
    readonly property var selectedProcess: root.host.selection
    readonly property int selectedPid: typeof selectedProcess.pid === "number" ? selectedProcess.pid : -1
    readonly property string selectedToken: selectedProcess.selectionToken || ""
    readonly property string selectedName: selectedProcess.name || ""
    readonly property bool selectedStopAllowed: selectedProcess.stopAllowed === true
    readonly property bool selectedGpuAllowed: selectedProcess.gpuDetailAllowed === true
    readonly property var totalMemoryBytes: (host.resources.memory || {}).totalBytes
    property bool liveRefresh: false
    readonly property bool liveRunning: liveTimer.running
    Component.onCompleted: host.refreshProcesses()
    onActiveChanged: if (!active) host.cancelStop()
    onVisibilityChanged: if (!root.visible || root.visibility === Window.Minimized) root.host.cancelStop()
    onClosing: {
        liveRefresh = false
        host.closeMonitor()
    }

    Timer {
        id: liveTimer
        interval: 2000
        repeat: true
        running: root.liveRefresh && root.visible && root.visibility !== Window.Minimized
            && root.active && !root.host.busy && !root.host.failed && !root.host.stopPending && !stopDialog.visible
        onTriggered: root.host.refreshProcesses()
    }
    Connections {
        target: root.host
        function onSnapshotChanged() {
            if (root.host.failed)
                root.liveRefresh = false
        }
        function onStopChanged() {
            if (!root.host.stopPending && stopDialog.visible)
                Qt.callLater(() => { if (!root.host.stopPending && stopDialog.visible) stopDialog.close() })
        }
    }

    ResourceDialog {
        id: resourceDialog
        parent: Overlay.overlay
        theme: root.theme
        host: root.host
        liveRefresh: root.liveRefresh
        onLiveRequested: enabled => root.liveRefresh = enabled
        width: Math.min(960, parent.width - 24)
        height: Math.min(620, parent.height - 24)
    }

    MallowConfirmDialog {
        id: stopDialog
        objectName: "stopDialog"
        parent: Overlay.overlay
        width: Math.min(420, parent.width - 32)
        theme: root.theme
        title: qsTr("프로세스 종료 요청")
        message: root.host.stopTarget + "\n" + qsTr("저장하지 않은 작업이 사라질 수 있습니다. 이 프로세스에만 종료 신호(SIGTERM)를 보냅니다.")
        confirmationText: qsTr("종료 요청")
        onAccepted: {
            if (root.visible && root.active && root.visibility !== Window.Minimized)
                root.host.confirmStop()
            else root.host.cancelStop()
        }
        onRejected: root.host.cancelStop()
        onClosed: root.host.cancelStop()
    }

    // Window shortcuts must not bypass modal focus, pending termination or IME.
    readonly property bool navigationShortcutsAllowed: !resourceDialog.visible && !stopDialog.visible
        && !root.host.stopPending && !search.inputMethodComposing
    Shortcut {
        sequence: "Ctrl+F"
        autoRepeat: false
        enabled: root.navigationShortcutsAllowed
        onActivated: {
            search.forceActiveFocus(Qt.ShortcutFocusReason)
            search.selectAll()
        }
    }
    Shortcut {
        sequence: "F5"
        autoRepeat: false
        enabled: root.navigationShortcutsAllowed && !root.host.busy
        onActivated: root.host.refreshProcesses()
    }

    function cpuText(value) {
        return typeof value === "number" && isFinite(value)
            ? value.toFixed(1) + "%" : qsTr("미확인")
    }

    function stateName(code) {
        switch (code) {
        case "R": return qsTr("실행 중")
        case "S": return qsTr("대기")
        case "D": return qsTr("입출력 대기")
        case "Z": return qsTr("종료 대기")
        case "T": case "t": return qsTr("정지")
        case "I": return qsTr("유휴")
        default: return qsTr("기타")
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 12
        spacing: 8

        RowLayout {
            Layout.fillWidth: true
            MallowLabel {
                theme: root.theme
                heading: true
                text: qsTr("작업 관리자")
                Layout.fillWidth: true
            }
            MallowButton {
                objectName: "toggleProcessTree"
                theme: root.theme
                text: root.host.treeMode ? qsTr("목록 보기") : qsTr("트리 보기")
                Accessible.name: text
                enabled: !root.host.stopPending
                onClicked: root.host.setTreeMode(!root.host.treeMode)
            }
        }
        MallowButton {
            objectName: "openResources"
            theme: root.theme
            Layout.fillWidth: true
            text: qsTr("시스템 성능 · CPU / RAM / I/O / GPU")
            enabled: !root.host.stopPending
            onClicked: resourceDialog.open()
        }
        MallowField {
            id: search
            objectName: "processSearch"
            theme: root.theme
            Layout.fillWidth: true
            maximumLength: 128
            placeholderText: qsTr("이름, PID, 상태 (상태:정지)")
            Accessible.name: qsTr("프로세스 검색")
            Accessible.description: qsTr("이름, pid:42 또는 상태:정지처럼 검색하세요. 상태는 실행중, 대기, 입출력대기, 종료대기, 정지, 유휴, 기타를 지원합니다. 여러 조건은 공백으로 구분하세요.")
            onTextChanged: if (!inputMethodComposing) root.host.searchProcesses(text)
            onInputMethodComposingChanged: if (!inputMethodComposing) root.host.searchProcesses(text)
            Keys.onEscapePressed: event => {
                if (inputMethodComposing || !text.length) {
                    event.accepted = false
                    return
                }
                clear()
                event.accepted = true
            }
            Keys.onDownPressed: event => {
                // Do not take the Korean IME candidate navigation away from the field.
                if (inputMethodComposing || processes.count === 0
                        || (event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) {
                    event.accepted = false
                    return
                }
                processes.currentIndex = 0
                processes.forceActiveFocus(Qt.TabFocusReason)
                event.accepted = true
            }
        }
        GridLayout {
            objectName: "processSortGrid"
            Layout.fillWidth: true
            // Keep the existing full-size touch buttons; reflow on narrow or
            // enlarged-text windows instead of compressing the four choices.
            columns: width >= Math.max(480, root.theme.body * 28) ? 4 : 2
            columnSpacing: 6
            rowSpacing: 6
            Repeater {
                model: [
                    {order: "memory", key: "sortMemory", label: qsTr("메모리순"), spoken: qsTr("메모리 사용량순 정렬")},
                    {order: "cpu", key: "sortCpu", label: qsTr("CPU순"), spoken: qsTr("CPU 사용량순 정렬")},
                    {order: "name", key: "sortName", label: qsTr("이름순"), spoken: qsTr("프로세스 이름순 정렬")},
                    {order: "pid", key: "sortPid", label: qsTr("PID순"), spoken: qsTr("프로세스 번호순 정렬")}
                ]
                MallowButton {
                    required property var modelData
                    objectName: modelData.key
                    theme: root.theme
                    Layout.fillWidth: true
                    enabled: !root.host.stopPending
                    text: modelData.label + (root.host.order === modelData.order ? " ✓" : "")
                    Accessible.name: modelData.spoken
                    Accessible.role: Accessible.RadioButton
                    Accessible.checkable: true
                    Accessible.checked: root.host.order === modelData.order
                    Accessible.onToggleAction: if (enabled) root.host.sortProcesses(modelData.order)
                    onClicked: root.host.sortProcesses(modelData.order)
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            visible: root.host.treeMode && search.text.trim().length === 0
            MallowButton {
                objectName: "expandAllBranches"
                theme: root.theme
                Layout.fillWidth: true
                text: qsTr("모두 펼치기")
                enabled: !root.host.stopPending
                onClicked: root.host.expandAllBranches()
            }
        }
        GridLayout {
            objectName: "processRefreshGrid"
            Layout.fillWidth: true
            columnSpacing: 8
            rowSpacing: 8
            columns: width >= liveButton.implicitWidth + refreshButton.implicitWidth + columnSpacing ? 2 : 1
            MallowButton {
                id: liveButton
                objectName: "liveRefresh"
                theme: root.theme
                Layout.fillWidth: true
                text: root.liveRefresh ? qsTr("자동 갱신 끄기") : qsTr("자동 갱신 켜기")
                Accessible.description: qsTr("창이 활성 상태일 때만 2초마다 조회합니다.")
                onClicked: {
                    root.liveRefresh = !root.liveRefresh
                    if (root.liveRefresh && root.host.failed)
                        root.host.refreshProcesses()
                }
            }
            MallowButton {
                id: refreshButton
                objectName: "refreshProcesses"
                theme: root.theme
                Layout.fillWidth: true
                text: root.host.busy ? qsTr("조회 중…") : qsTr("새로 고침")
                enabled: !root.host.busy && !root.host.stopPending
                onClicked: root.host.refreshProcesses()
            }
        }
        MallowLabel {
            objectName: "processStatus"
            theme: root.theme
            Layout.fillWidth: true
            text: root.host.busy ? qsTr("프로세스를 조회하고 있습니다.")
                : root.host.status + (root.liveRefresh && !root.liveRunning ? qsTr(" · 자동 갱신 대기") : "")
        }
        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            visible: !root.host.busy && !root.host.failed && processes.count === 0
            text: search.text.length > 0 ? qsTr("검색 결과가 없습니다.") : qsTr("표시할 프로세스가 없습니다.")
        }
        ListView {
            id: processes
            objectName: "processList"
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: 4
            model: root.host.rows
            activeFocusOnTab: true
            Accessible.name: root.host.treeMode ? qsTr("부모·자식 프로세스 트리") : qsTr("프로세스 목록")
            Accessible.description: qsTr("방향키로 이동하고 Enter 또는 Space로 프로세스를 선택합니다.")
            function selectCurrent(event) {
                const plainSpace = event.key === Qt.Key_Space
                    && (event.modifiers & ~Qt.KeypadModifier) === Qt.NoModifier
                if (!Activation.activation(event) && !plainSpace)
                    return
                event.accepted = true
                if (!event.isAutoRepeat && currentItem && !root.host.stopPending)
                    root.host.selectProcess(currentItem.modelData.pid, currentItem.modelData.selectionToken)
            }
            Keys.onPressed: event => selectCurrent(event)
            Keys.onEscapePressed: event => {
                if (!root.navigationShortcutsAllowed
                        || (event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) {
                    event.accepted = false
                    return
                }
                search.forceActiveFocus(Qt.TabFocusReason)
                event.accepted = true
            }
            ScrollBar.vertical: ScrollBar {}
            delegate: ItemDelegate {
                id: item
                required property var modelData
                required property int index
                objectName: "processRow" + modelData.pid
                width: ListView.view.width
                readonly property string memoryText: MemoryFormat.memoryBytes(modelData.rssBytes) || qsTr("미확인")
                readonly property real cpuFraction: Usage.cpuFraction(modelData.cpuPercent)
                readonly property real memoryFraction: Usage.memoryFraction(modelData.rssBytes, root.totalMemoryBytes)
                readonly property bool contextOnly: root.host.treeMode && modelData.contextOnly === true
                readonly property int depth: root.host.treeMode ? (modelData.treeDepth || 0) : 0
                implicitHeight: Math.max(64, details.implicitHeight + 16)
                leftPadding: 12 + Math.min(depth, 4) * 8
                rightPadding: 12
                highlighted: root.selectedPid === modelData.pid && root.selectedToken === modelData.selectionToken
                Keys.onPressed: event => processes.selectCurrent(event)
                Accessible.name: modelData.name + ", PID " + modelData.pid + ", " + root.stateName(modelData.state)
                    + ", " + item.memoryText + ", CPU " + root.cpuText(modelData.cpuPercent)
                    + (root.host.treeMode ? ", " + qsTr("깊이 %1, 자식 %2").arg(depth).arg(modelData.treeChildren || 0) : "")
                    + (contextOnly ? ", " + qsTr("검색 맥락만 표시, 종료 불가") : "")
                background: MallowCard {
                    theme: root.theme
                    color: item.highlighted ? root.theme.tint : root.theme.card
                    border.width: item.ListView.isCurrentItem && processes.activeFocus ? 2
                        : (root.theme.highContrast || material !== "milk" ? 1 : 0)
                }
                contentItem: ColumnLayout {
                    id: details
                    spacing: 3
                    RowLayout {
                        Layout.fillWidth: true
                        MallowButton {
                            objectName: "branchToggle" + item.modelData.pid
                            theme: root.theme
                            visible: root.host.treeMode && search.text.trim().length === 0 && item.modelData.treeChildren > 0
                            enabled: !root.host.busy && !root.host.stopPending
                            text: item.modelData.treeCollapsed ? "+" : "−"
                            Accessible.name: (item.modelData.treeCollapsed ? qsTr("가지 펼치기: ") : qsTr("가지 접기: ")) + item.modelData.name
                            onClicked: {
                                processes.forceActiveFocus()
                                root.host.toggleBranch(item.modelData.pid, item.modelData.selectionToken)
                            }
                        }
                        MallowLabel {
                            theme: root.theme
                            Layout.fillWidth: true
                            text: (item.depth > 0 ? "↳ " : "") + (item.modelData.name || qsTr("이름 없음"))
                            elide: Text.ElideRight
                            wrapMode: Text.NoWrap
                        }
                    }
                    MallowLabel {
                        theme: root.theme
                        Layout.fillWidth: true
                        text: "PID " + item.modelData.pid + " · " + root.stateName(item.modelData.state)
                            + " · " + item.memoryText
                            + " · CPU " + root.cpuText(item.modelData.cpuPercent)
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        // The text above is authoritative. These paint-only tracks
                        // use a fixed scale, no animations or extra sampling.
                        Repeater {
                            model: [item.memoryFraction, item.cpuFraction]
                            delegate: Rectangle {
                                required property real modelData
                                required property int index
                                objectName: (index === 0 ? "processMemoryTrack" : "processCpuTrack") + item.modelData.pid
                                Layout.fillWidth: true
                                Layout.preferredHeight: 5
                                radius: height / 2
                                color: modelData >= 0 ? root.theme.view : "transparent"
                                border.width: modelData >= 0 ? 1 : 0
                                border.color: root.theme.muted
                                Accessible.ignored: true
                                Rectangle {
                                    x: 1; y: 1
                                    width: Math.max(0, parent.width - 2) * Math.max(0, parent.modelData)
                                    height: parent.height - 2
                                    radius: height / 2
                                    color: root.theme.accent
                                    visible: width > 0
                                }
                            }
                        }
                    }
                    MallowLabel {
                        theme: root.theme
                        Layout.fillWidth: true
                        visible: item.contextOnly
                        text: qsTr("검색 맥락 · 종료 불가")
                    }
                    MallowLabel {
                        theme: root.theme
                        Layout.fillWidth: true
                        visible: typeof item.modelData.parentPid === "number"
                        text: visible ? qsTr("부모 PID %1 · 스레드 %2").arg(item.modelData.parentPid).arg(item.modelData.threads)
                            + (root.host.treeMode && item.modelData.treeChildren > 0 ? qsTr(" · 자식 %1").arg(item.modelData.treeChildren) : "") : ""
                    }
                }
                onClicked: {
                    processes.currentIndex = index
                    root.host.selectProcess(modelData.pid, modelData.selectionToken)
                    processes.forceActiveFocus()
                }
            }
        }
        GridLayout {
            objectName: "processGpuActionsGrid"
            Layout.fillWidth: true
            columnSpacing: 8
            rowSpacing: 8
            columns: nvidiaButton.visible && width >= gpuButton.implicitWidth + nvidiaButton.implicitWidth + columnSpacing ? 2 : 1
            MallowButton {
                id: gpuButton
                objectName: "selectedGpuDetail"
                theme: root.theme
                Layout.fillWidth: true
                text: qsTr("선택한 프로세스 GPU 상세…")
                enabled: root.selectedGpuAllowed && !root.host.busy && !root.host.stopPending
                onClicked: {
                    if (root.host.refreshProcessGpu(root.selectedPid, root.selectedToken)) {
                        root.liveRefresh = false
                        resourceDialog.open()
                    }
                }
            }
            MallowButton {
                id: nvidiaButton
                objectName: "selectedNvidiaDetail"
                theme: root.theme
                Layout.fillWidth: true
                visible: ((root.host.resources.gpu || {}).devices || []).some(row => row.vendor === "0x10de")
                text: qsTr("선택한 프로세스 NVIDIA 상세…")
                Accessible.description: qsTr("절전 중인 GPU가 깨어날 수 있습니다.")
                enabled: root.selectedGpuAllowed && !root.host.busy && !root.host.stopPending
                onClicked: {
                    if (root.host.refreshProcessNvidia(root.selectedPid, root.selectedToken)) {
                        root.liveRefresh = false
                        resourceDialog.open()
                    }
                }
            }
        }
        MallowButton {
            objectName: "stopProcess"
            theme: root.theme
            Layout.fillWidth: true
            enabled: root.selectedStopAllowed && !root.host.busy && !root.host.stopPending
            text: root.selectedPid > 0 ? qsTr("PID %1 종료…").arg(root.selectedPid) : qsTr("선택한 프로세스 종료…")
            Accessible.description: root.selectedPid > 0 ? root.selectedName + " (PID " + root.selectedPid + ")" : qsTr("종료할 프로세스를 먼저 선택하세요.")
            onClicked: if (root.host.prepareStop(root.selectedPid, root.selectedToken)) stopDialog.open()
        }
        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            visible: root.host.stopMessage.length > 0
            text: root.host.stopMessage
        }
        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            text: qsTr("막대: RAM 대비 RSS(왼쪽) · CPU 1코어=100%(오른쪽, 초과 시 가득 표시). 미확인은 막대 없음. 공유 메모리는 중복 계산될 수 있습니다.")
        }
    }
}
