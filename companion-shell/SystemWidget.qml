// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts

TouchButton {
    id: widget
    required property var metrics
    required property var battery
    property string powerProfile: ""
    signal controlsRequested()

    function percent(value) {
        return Number.isFinite(value) && value >= 0 && value <= 100 ? Math.round(value) + "%" : "";
    }

    readonly property string cpu: metrics ? percent(metrics.cpuPercent) : ""
    readonly property string memory: metrics ? percent(metrics.memPercent) : ""
    readonly property string charge: battery && battery.present === true ? percent(battery.percent) : ""
    readonly property string profile: ({
        "power-saver": "절전", "balanced": "균형", "performance": "성능"
    })[powerProfile] || ""
    readonly property var readings: [
        charge ? "배터리 " + charge : "",
        cpu ? "CPU " + cpu : "",
        memory ? "RAM " + memory : ""
    ].filter(value => value !== "")
    readonly property string usageMessage: !cpu && !memory ? "사용량 정보 없음" : ""

    objectName: "widgetSystemControls"
    implicitWidth: 48
    implicitHeight: Math.max(48, implicitContentHeight + topPadding + bottomPadding)
    baseHeight: 48
    label: [readings.join(", "), usageMessage, profile, "제어 센터 열기"].filter(value => value).join(", ")
    onClicked: controlsRequested()

    contentItem: Flow {
        spacing: 8
        transform: Translate { x: widget.background.contentOffsetX; y: widget.background.contentOffset }
        Repeater {
            model: widget.readings
            Text {
                required property string modelData
                text: modelData
                color: widget.theme.ink
                font.family: widget.theme.fontFamily
                font.pixelSize: widget.theme.typeScale.control
                font.weight: Font.DemiBold
                font.variableAxes: widget.theme.fontAxes(Font.DemiBold)
                font.features: ({"tnum": 1})
            }
        }
        Text {
            visible: text !== ""
            text: widget.usageMessage
            color: widget.theme.secondary
            font.family: widget.theme.fontFamily
            font.pixelSize: widget.theme.typeScale.control
        }
        Rectangle {
            visible: widget.profile !== ""
            width: badge.implicitWidth + 14
            height: badge.implicitHeight + 4
            radius: height / 2
            color: widget.theme.tint
            Text {
                id: badge
                anchors.centerIn: parent
                text: widget.profile
                color: widget.theme.ink
                font.family: widget.theme.fontFamily
                font.pixelSize: widget.theme.typeScale.caption
            }
        }
    }
}
