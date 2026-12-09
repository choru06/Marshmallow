import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0
import "MemoryFormat.js" as MemoryFormat

Dialog {
    id: panel
    required property var theme
    required property var host
    // The host always retains its bounded history. Only an open dashboard
    // needs to marshal that history or build visual resource delegates.
    readonly property var dataSnapshot: visible ? host.resources : ({})
    readonly property var historySnapshot: visible ? host.resourceHistory : []
    property bool liveRefresh: false
    signal liveRequested(bool enabled)
    readonly property var io: dataSnapshot.io || ({})
    readonly property var memory: dataSnapshot.memory || ({})
    readonly property var swap: dataSnapshot.swap || ({})
    property bool showCores: false
    readonly property var gpu: dataSnapshot.gpu || ({ status: "unavailable", devices: [] })
    readonly property var processGpu: dataSnapshot.processGpu || ({})
    readonly property var processNvidia: processGpu.nvidia || ({})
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
        return MemoryFormat.memoryBytes(value) || qsTr("미확인")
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
        objectName: "resourceScroll"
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
            MallowSwitch {
                theme: panel.theme
                objectName: "resourceLiveRefresh"
                Layout.fillWidth: true
                text: qsTr("자동 갱신 · 2초")
                checked: panel.liveRefresh
                enabled: !panel.host.failed && !panel.host.stopPending
                onToggled: panel.liveRequested(checked)
            }
            GridLayout {
                Layout.fillWidth: true
                columns: width >= 560 ? 2 : 1
                columnSpacing: 8
                rowSpacing: 6
                ResourceGraph {
                    objectName: "systemCpuGraph"
                    theme: panel.theme
                    Layout.fillWidth: true
                    samples: panel.historySnapshot
                    metric: "cpu"
                    metricName: qsTr("CPU 전체")
                    currentText: panel.percent(panel.dataSnapshot.cpuPercent)
                }
                ResourceGraph {
                    objectName: "systemMemoryGraph"
                    theme: panel.theme
                    Layout.fillWidth: true
                    samples: panel.historySnapshot
                    metric: "memory"
                    metricName: qsTr("RAM")
                    currentText: panel.percent(panel.memory.percent)
                }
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
                Layout.fillWidth: true
                text: panel.swap.totalBytes === 0 ? qsTr("스왑 없음") : qsTr("스왑 사용 %1 / 전체 %2 · %3").arg(panel.memorySize(panel.swap.usedBytes)).arg(panel.memorySize(panel.swap.totalBytes)).arg(panel.percent(panel.swap.percent))
            }
            MallowLabel {
                theme: panel.theme
                Layout.fillWidth: true
                text: qsTr("평균 부하 (1 / 5 / 15분): %1").arg(panel.dataSnapshot.load ? panel.dataSnapshot.load.map(v => v.toFixed(2)).join(" / ") : qsTr("미확인"))
            }
            MallowButton {
                theme: panel.theme
                Layout.fillWidth: true
                text: panel.showCores ? qsTr("논리 CPU 접기") : qsTr("논리 CPU %1개 보기").arg((panel.dataSnapshot.cores || []).length)
                enabled: (panel.dataSnapshot.cores || []).length > 0
                onClicked: panel.showCores = !panel.showCores
            }
            GridLayout {
                Layout.fillWidth: true
                columns: width >= 560 ? 4 : width >= 280 ? 2 : 1
                visible: panel.showCores
                Repeater {
                    model: panel.showCores ? (panel.dataSnapshot.cores || []) : []
                    delegate: ColumnLayout {
                        required property var modelData
                        Layout.fillWidth: true
                        spacing: 2
                        MallowLabel { theme: panel.theme; Layout.fillWidth: true; text: modelData.name.toUpperCase() + " · " + panel.percent(modelData.percent); font.pixelSize: panel.theme.caption }
                        Rectangle {
                            Layout.fillWidth: true
                            Layout.preferredHeight: 6
                            radius: 3
                            color: panel.theme.view
                            Rectangle {
                                height: parent.height
                                width: typeof modelData.percent === "number" ? parent.width * Math.max(0, Math.min(1, modelData.percent/100)) : 0
                                radius: 3
                                color: panel.theme.accent
                            }
                        }
                    }
                }
            }
            ResourceIoPanel {
                theme: panel.theme
                Layout.fillWidth: true
                snapshot: panel.io.disk || ({})
                history: panel.historySnapshot
                group: "disk"
                label: qsTr("디스크 I/O")
                firstName: qsTr("읽기")
                secondName: qsTr("쓰기")
            }
            ResourceIoPanel {
                theme: panel.theme
                Layout.fillWidth: true
                snapshot: panel.io.network || ({})
                history: panel.historySnapshot
                group: "network"
                label: qsTr("네트워크")
                firstName: qsTr("수신")
                secondName: qsTr("송신")
            }
            MallowLabel {
                theme: panel.theme
                Layout.fillWidth: true
                text: qsTr("장치별 전송량입니다. 파티션·가상 장치를 합산하지 않습니다. 첫 조회 또는 5초 초과 중단 시 미확인으로 표시합니다.")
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
            MallowButton {
                objectName: "refreshIntel"
                theme: panel.theme
                Layout.fillWidth: true
                visible: (panel.gpu.devices || []).some(row => row.vendor === "0x8086")
                enabled: !panel.host.busy && !panel.host.stopPending
                text: qsTr("Intel 상세 1회 조회")
                Accessible.description: qsTr("드라이버 및 성능 카운터 접근 권한에 따라 일부 정보가 표시되지 않을 수 있습니다.")
                onClicked: panel.host.refreshIntel()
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
                            visible: deviceCard.modelData.vendor !== "0x8086"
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
                            visible: deviceCard.modelData.vendor === "0x8086"
                            text: !deviceCard.modelData.intelSampled ? qsTr("엔진별 사용률: 상세 조회 필요")
                                : (deviceCard.modelData.engines || []).map(e => e.name + ": " + panel.percent(e.percent)).join("\n")
                                    || qsTr("엔진 사용률 미확인")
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
                heading: true
                Layout.fillWidth: true
                visible: panel.processNvidia.status !== undefined
                text: qsTr("선택한 프로세스 NVIDIA · PID %1").arg(panel.processGpu.pid || "")
            }
            MallowLabel {
                theme: panel.theme
                Layout.fillWidth: true
                visible: panel.processNvidia.status !== undefined
                text: panel.processNvidia.status === "ok" ? qsTr("드라이버 1회 관측")
                    : panel.processNvidia.status === "empty" ? qsTr("관측된 프로세스 없음 · 0%를 뜻하지 않음")
                    : qsTr("조회 불가 · 드라이버/권한/대상/네임스페이스 확인")
            }
            Repeater {
                model: panel.processNvidia.devices || []
                delegate: MallowCard {
                    id: nvCard
                    required property var modelData
                    theme: panel.theme
                    Layout.fillWidth: true
                    implicitHeight: nvContent.implicitHeight + 24
                    ColumnLayout {
                        id: nvContent
                        anchors.fill: parent
                        anchors.margins: 12
                        MallowLabel {
                            theme: panel.theme
                            Layout.fillWidth: true
                            text: "NVIDIA · " + nvCard.modelData.pci + " · " + nvCard.modelData.type
                        }
                        MallowLabel {
                            theme: panel.theme
                            Layout.fillWidth: true
                            text: qsTr("SM (그래픽/컴퓨팅) %1 · 메모리 인터페이스 %2")
                                .arg(panel.percent(nvCard.modelData.metrics.sm)).arg(panel.percent(nvCard.modelData.metrics.mem))
                        }
                        MallowLabel {
                            theme: panel.theme
                            Layout.fillWidth: true
                            text: qsTr("인코딩 %1 · 디코딩 %2")
                                .arg(panel.percent(nvCard.modelData.metrics.enc)).arg(panel.percent(nvCard.modelData.metrics.dec))
                        }
                        MallowLabel {
                            theme: panel.theme
                            Layout.fillWidth: true
                            text: qsTr("프레임버퍼 %1").arg(typeof nvCard.modelData.framebuffer === "number"
                                ? nvCard.modelData.framebuffer + " " + nvCard.modelData.unit : qsTr("미확인"))
                        }
                    }
                }
            }
            MallowLabel {
                theme: panel.theme
                Layout.fillWidth: true
                visible: panel.processNvidia.status !== undefined
                text: qsTr("NVIDIA pmon 표본입니다. 메모리 인터페이스 사용률은 VRAM 점유율이 아니며 프레임버퍼는 드라이버 표시 단위를 유지합니다.")
            }
            MallowLabel {
                theme: panel.theme
                Layout.fillWidth: true
                text: qsTr("AMDGPU와 NVIDIA 상세 1회 조회는 GPU/VRAM 수치를 제공합니다. 일반 갱신 시 NVIDIA 수치는 초기화됩니다. Intel 상세는 물리 엔진별 사용률과 전용 VRAM을 조회합니다. 통합 GPU의 공유 RAM은 VRAM으로 합산하지 않습니다. 권한 제한으로 VRAM 0이 실제 값인지 알 수 없으면 미확인으로 표시합니다. 일반 갱신 시 상세 수치는 초기화됩니다. 호스트 RAM은 컨테이너 제한과 다를 수 있습니다.")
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
