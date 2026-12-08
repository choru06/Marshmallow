import QtQuick
import QtQuick.Layouts
import Marshmallow.Kit 1.0

ColumnLayout {
    id: panel
    required property var theme
    required property var snapshot
    required property var history
    required property string group
    objectName: group + "IoPanel"
    required property string label
    required property string firstName
    required property string secondName
    readonly property var devices: snapshot.devices || []
    property string selectedId: ""
    readonly property int selectedIndex: devices.findIndex(row => row.id === selectedId)
    readonly property int activeIndex: selectedIndex >= 0 ? selectedIndex : 0
    onDevicesChanged: {
        if (devices.length && selectedIndex < 0) {
            const preferred = devices.find(row => group === "disk"
                ? !/^(loop|ram)[0-9]+$/.test(row.name) : row.name !== "lo")
            selectedId = (preferred || devices[0]).id
        }
    }
    readonly property var device: devices.length ? devices[activeIndex] : ({})
    readonly property var series: history.map(sample => {
        const rows = ((sample.io || {})[group] || {}).devices || []
        const row = rows.find(item => item.id === device.id)
        return row ? { first: row.first, second: row.second } : { first: null, second: null }
    })
    readonly property real peak: series.reduce((maximum, row) =>
        Math.max(maximum, typeof row.first === "number" ? row.first : 0,
                 typeof row.second === "number" ? row.second : 0), 1024)
    spacing: 6

    function rate(value) {
        if (typeof value !== "number" || !isFinite(value)) return qsTr("미확인")
        if (value >= 1073741824) return (value / 1073741824).toFixed(2) + " GiB/s"
        if (value >= 1048576) return (value / 1048576).toFixed(2) + " MiB/s"
        if (value >= 1024) return (value / 1024).toFixed(1) + " KiB/s"
        return value.toFixed(0) + " B/s"
    }

    function step(direction) {
        if (!devices.length) return
        selectedId = devices[(activeIndex + direction + devices.length) % devices.length].id
    }

    MallowLabel {
        theme: panel.theme
        heading: true
        Layout.fillWidth: true
        text: panel.label
    }
    RowLayout {
        Layout.fillWidth: true
        visible: panel.devices.length > 0
        MallowButton {
            theme: panel.theme
            objectName: panel.group + "PreviousDevice"
            text: "‹"
            Accessible.name: qsTr("%1 이전 장치").arg(panel.label)
            enabled: panel.devices.length > 1
            onClicked: panel.step(-1)
        }
        MallowLabel {
            theme: panel.theme
            objectName: panel.group + "DeviceName"
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            textFormat: Text.PlainText
            wrapMode: Text.NoWrap
            elide: Text.ElideMiddle
            text: (panel.device.name || "") + " · " + (panel.activeIndex + 1) + "/" + panel.devices.length
        }
        MallowButton {
            theme: panel.theme
            objectName: panel.group + "NextDevice"
            text: "›"
            Accessible.name: qsTr("%1 다음 장치").arg(panel.label)
            enabled: panel.devices.length > 1
            onClicked: panel.step(1)
        }
    }
    MallowLabel {
        theme: panel.theme
        Layout.fillWidth: true
        visible: panel.snapshot.status === "limited" || !panel.devices.length
        text: panel.snapshot.status === "limited" ? qsTr("최대 32개 장치만 표시합니다.")
            : panel.snapshot.status === "ok" ? qsTr("장치가 없습니다.") : qsTr("장치 정보 미확인")
    }
    GridLayout {
        Layout.fillWidth: true
        visible: panel.devices.length > 0
        columns: width >= 560 ? 2 : 1
        columnSpacing: 8
        rowSpacing: 6
        ResourceGraph {
            theme: panel.theme
            objectName: panel.group + "FirstGraph"
            Layout.fillWidth: true
            samples: panel.series
            metric: "first"
            metricName: panel.firstName
            currentText: panel.rate(panel.device.first)
            maximum: panel.peak
            scaleText: qsTr("0–%1").arg(panel.rate(panel.peak))
        }
        ResourceGraph {
            theme: panel.theme
            objectName: panel.group + "SecondGraph"
            Layout.fillWidth: true
            samples: panel.series
            metric: "second"
            metricName: panel.secondName
            currentText: panel.rate(panel.device.second)
            maximum: panel.peak
            scaleText: qsTr("0–%1").arg(panel.rate(panel.peak))
        }
    }
}
