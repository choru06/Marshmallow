import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

Dialog {
    id: panel
    required property var theme
    required property var host
    readonly property var dataSnapshot: host.resources
    readonly property var memory: dataSnapshot.memory || ({})
    readonly property var gpu: dataSnapshot.gpu || ({ status: "unavailable", devices: [] })
    readonly property var processGpu: dataSnapshot.processGpu || ({})
    objectName: "resourceDialog"
    anchors.centerIn: parent
    modal: true
    focus: true
    closePolicy: Popup.CloseOnEscape
    padding: 12
    title: qsTr("시스템 성능")

    function percent(value) {
        return typeof value === "number" && isFinite(value) ? value.toFixed(1) + "%" : qsTr("미확인")
    }
    function memorySize(value) {
        return typeof value === "number" && isFinite(value)
                ? (value / 1073741824).toFixed(2) + " GiB" : qsTr("미확인")
    }
    function vendorName(value) {
        switch (value) {
        case "0x1002": return "AMD"
        case "0x10de": return "NVIDIA"
        case "0x8086": return "Intel"
        default: return qsTr("제조사 미확인")
        }
    }

    background: Rectangle {
        color: panel.theme.window
        radius: panel.theme.radius
        border.color: panel.theme.tint
        border.width: 1
    }
    header: MallowLabel {
        theme: panel.theme
        heading: true
        padding: 12
        text: panel.title
    }
    contentItem: ScrollView {
        id: scroll
        contentWidth: availableWidth
        clip: true

        ColumnLayout {
            width: scroll.availableWidth
            spacing: 8

            MallowLabel {
                theme: panel.theme
                Layout.fillWidth: true
                text: panel.host.busy ? qsTr("조회 중… · 직전 측정값") : qsTr("호스트 전체 자원 · 조회 시점의 값")
            }
            ResourceGraph {
                objectName: "systemCpuGraph"
                theme: panel.theme
                Layout.fillWidth: true
                samples: panel.host.resourceHistory
                metric: "cpu"
                metricName: qsTr("CPU 전체")
                currentText: panel.percent(panel.dataSnapshot.cpuPercent)
            }
            ResourceGraph {
                objectName: "systemMemoryGraph"
                theme: panel.theme
                Layout.fillWidth: true
                samples: panel.host.resourceHistory
                metric: "memory"
                metricName: qsTr("RAM")
                currentText: panel.percent(panel.memory.percent)
            }
            MallowLabel {
                theme: panel.theme
                objectName: "systemMemoryDetail"
                Layout.fillWidth: true
                text: qsTr("RAM 사용 %1 / 전체 %2").arg(panel.memorySize(panel.memory.usedBytes))
                    .arg(panel.memorySize(panel.memory.totalBytes))
            }
            MallowLabel {
                theme: panel.theme
                heading: true
                Layout.fillWidth: true
                text: qsTr("그래픽 장치")
            }
            MallowLabel {
                theme: panel.theme
                Layout.fillWidth: true
                visible: panel.gpu.status !== "ok"
                text: panel.gpu.status === "empty" ? qsTr("DRM 장치를 찾지 못했습니다.")
                    : panel.gpu.status === "limited" ? qsTr("일부 장치만 확인했습니다.")
                    : qsTr("GPU 정보를 조회할 수 없습니다.")
            }
            MallowButton {
                objectName: "refreshNvidia"
                theme: panel.theme
                Layout.fillWidth: true
                visible: (panel.gpu.devices || []).some(row => row.vendor === "0x10de")
                enabled: !panel.host.busy && !panel.host.stopPending
                text: qsTr("NVIDIA 상세 1회 조회")
                Accessible.description: qsTr("드라이버가 절전 중인 GPU를 깨울 수 있습니다.")
                onClicked: panel.host.refreshNvidia()
            }
            Repeater {
                model: panel.gpu.devices || []
                delegate: MallowCard {
                    id: deviceCard
                    required property var modelData
                    theme: panel.theme
                    Layout.fillWidth: true
                    implicitHeight: deviceContent.implicitHeight + 24
                    ColumnLayout {
                        id: deviceContent
                        anchors.fill: parent
                        anchors.margins: 12
                        MallowLabel {
                            theme: panel.theme
                            Layout.fillWidth: true
                            heading: true
                            text: panel.vendorName(deviceCard.modelData.vendor) + " · " + deviceCard.modelData.card
                                + (deviceCard.modelData.device ? " · " + deviceCard.modelData.device : "")
                        }
                        MallowLabel {
                            theme: panel.theme
                            Layout.fillWidth: true
                            text: qsTr("GPU 사용률 %1").arg(panel.percent(deviceCard.modelData.busyPercent))
                        }
                        MallowLabel {
                            theme: panel.theme
                            Layout.fillWidth: true
                            visible: deviceCard.modelData.vendor === "0x8086"
                            text: qsTr("GT0 클럭 %1").arg(typeof deviceCard.modelData.clockMHz === "number"
                                ? deviceCard.modelData.clockMHz + " MHz" : qsTr("미확인"))
                        }
                        MallowLabel {
                            theme: panel.theme
                            Layout.fillWidth: true
                            text: qsTr("VRAM %1 / %2").arg(panel.memorySize(deviceCard.modelData.vramUsedBytes))
                                .arg(panel.memorySize(deviceCard.modelData.vramTotalBytes))
                        }
                    }
                }
            }
            MallowLabel {
                theme: panel.theme
                heading: true
                Layout.fillWidth: true
                visible: panel.processGpu.pid !== undefined
                text: qsTr("선택한 프로세스 GPU · PID %1").arg(panel.processGpu.pid || "")
            }
            MallowLabel {
                theme: panel.theme
                Layout.fillWidth: true
                visible: panel.processGpu.pid !== undefined
                text: (panel.processGpu.name || "") + " · " + (panel.processGpu.status === "ok"
                    ? qsTr("DRM 클라이언트 조회 완료")
                    : panel.processGpu.status === "limited" ? qsTr("일부만 조회")
                    : panel.processGpu.status === "empty" ? qsTr("지원되는 클라이언트 없음") : qsTr("조회 불가 또는 대상 변경"))
            }
            Repeater {
                model: panel.processGpu.clients || []
                delegate: MallowCard {
                    id: clientCard
                    required property var modelData
                    required property int index
                    theme: panel.theme
                    Layout.fillWidth: true
                    implicitHeight: clientContent.implicitHeight + 24
                    ColumnLayout {
                        id: clientContent
                        anchors.fill: parent
                        anchors.margins: 12
                        MallowLabel {
                            theme: panel.theme
                            Layout.fillWidth: true
                            text: qsTr("클라이언트 %1 · %2 · %3").arg(clientCard.index + 1)
                                .arg(clientCard.modelData.driver).arg(clientCard.modelData.pci)
                        }
                        MallowLabel {
                            theme: panel.theme
                            Layout.fillWidth: true
                            text: (clientCard.modelData.engines || []).map(e => e.name + ": " + panel.percent(e.percent)).join("\n")
                                || qsTr("엔진 사용률 미확인")
                        }
                        MallowLabel {
                            theme: panel.theme
                            Layout.fillWidth: true
                            text: (clientCard.modelData.memory || []).map(m => m.region + ": " + panel.memorySize(m.bytes)).join("\n")
                                || qsTr("상주 메모리 미확인")
                        }
                    }
                }
            }
            MallowLabel {
                theme: panel.theme
                Layout.fillWidth: true
                visible: panel.processGpu.pid !== undefined
                text: qsTr("선택한 프로세스가 보유한 DRM 클라이언트의 1회 관측입니다. 공유 클라이언트·버퍼는 다른 프로세스와 겹칠 수 있습니다. 장치 전체나 독점 VRAM 사용량이 아니며 일반 갱신 시 초기화됩니다.")
            }
            MallowLabel {
                theme: panel.theme
                Layout.fillWidth: true
                text: qsTr("AMDGPU와 NVIDIA 상세 1회 조회는 GPU/VRAM 수치를 제공합니다. 일반 갱신 시 NVIDIA 수치는 초기화됩니다. Intel GT0 클럭은 사용률이 아닙니다. 호스트 RAM은 컨테이너 제한과 다를 수 있습니다.")
            }
        }
    }
    footer: RowLayout {
        MallowButton {
            theme: panel.theme
            Layout.fillWidth: true
            text: qsTr("새로 고침")
            enabled: !panel.host.busy && !panel.host.stopPending
            onClicked: panel.host.refreshProcesses()
        }
        MallowButton {
            theme: panel.theme
            Layout.fillWidth: true
            text: qsTr("닫기")
            onClicked: panel.close()
        }
    }
}
