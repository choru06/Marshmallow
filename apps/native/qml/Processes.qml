import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window
import Marshmallow.Kit 1.0

MallowWindow {
    id: root
    title: qsTr("마시멜로 작업 관리자")
    width: 600
    height: 680
    property bool liveRefresh: false
    readonly property bool liveRunning: liveTimer.running
    Component.onCompleted: host.refreshProcesses()
    onClosing: {
        liveRefresh = false
        host.closeMonitor()
    }

    Timer {
        id: liveTimer
        interval: 2000
        repeat: true
        running: root.liveRefresh && root.visible && root.visibility !== Window.Minimized
            && root.active && !root.host.busy && !root.host.failed
        onTriggered: root.host.refreshProcesses()
    }
    Connections {
        target: root.host
        function onSnapshotChanged() {
            if (root.host.failed)
                root.liveRefresh = false
        }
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

        MallowLabel {
            theme: root.theme
            heading: true
            text: qsTr("작업 관리자")
            Layout.fillWidth: true
        }
        MallowLabel {
            theme: root.theme
            text: qsTr("내 계정의 프로세스 · CPU와 실제 메모리(RSS)")
            Layout.fillWidth: true
        }
        MallowField {
            id: search
            objectName: "processSearch"
            theme: root.theme
            Layout.fillWidth: true
            maximumLength: 128
            placeholderText: qsTr("프로세스 이름 또는 PID")
            Accessible.name: qsTr("프로세스 검색")
            onTextChanged: if (!inputMethodComposing) root.host.searchProcesses(text)
            onInputMethodComposingChanged: if (!inputMethodComposing) root.host.searchProcesses(text)
            Keys.onEscapePressed: clear()
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 6
            MallowButton {
                objectName: "sortMemory"
                theme: root.theme
                Layout.fillWidth: true
                text: root.host.order === "memory" ? qsTr("메모리순 ✓") : qsTr("메모리순")
                Accessible.name: qsTr("메모리 사용량순 정렬")
                onClicked: root.host.sortProcesses("memory")
            }
            MallowButton {
                objectName: "sortCpu"
                theme: root.theme
                Layout.fillWidth: true
                text: root.host.order === "cpu" ? qsTr("CPU순 ✓") : qsTr("CPU순")
                Accessible.name: qsTr("CPU 사용량순 정렬")
                onClicked: root.host.sortProcesses("cpu")
            }
        }
        MallowButton {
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
            objectName: "refreshProcesses"
            theme: root.theme
            Layout.fillWidth: true
            text: root.host.busy ? qsTr("조회 중…") : qsTr("새로 고침")
            enabled: !root.host.busy
            onClicked: root.host.refreshProcesses()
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
            Accessible.name: qsTr("프로세스 목록")
            ScrollBar.vertical: ScrollBar {}
            delegate: ItemDelegate {
                id: item
                required property var modelData
                required property int index
                width: ListView.view.width
                implicitHeight: Math.max(64, details.implicitHeight + 16)
                highlighted: ListView.isCurrentItem && processes.activeFocus
                Accessible.name: modelData.name + ", PID " + modelData.pid + ", " + root.stateName(modelData.state)
                    + ", " + (modelData.rssBytes / 1048576).toFixed(1) + " MiB, CPU " + root.cpuText(modelData.cpuPercent)
                background: MallowCard {
                    theme: root.theme
                    color: item.highlighted ? root.theme.tint : root.theme.card
                }
                contentItem: ColumnLayout {
                    id: details
                    spacing: 3
                    MallowLabel {
                        theme: root.theme
                        Layout.fillWidth: true
                        text: item.modelData.name || qsTr("이름 없음")
                        elide: Text.ElideRight
                        wrapMode: Text.NoWrap
                    }
                    MallowLabel {
                        theme: root.theme
                        Layout.fillWidth: true
                        text: "PID " + item.modelData.pid + " · " + root.stateName(item.modelData.state)
                            + " · " + (item.modelData.rssBytes / 1048576).toFixed(1) + " MiB"
                            + " · CPU " + root.cpuText(item.modelData.cpuPercent)
                    }
                }
                onClicked: {
                    processes.currentIndex = index
                    processes.forceActiveFocus()
                }
            }
        }
        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            text: qsTr("CPU: 논리 코어 1개 = 100%. 공유 메모리는 중복 계산될 수 있습니다. 읽기 전용.")
        }
    }
}
