import QtQuick
import QtQuick.Layouts
import Marshmallow.Kit 1.0

MallowCard {
    id: graph
    required property var samples
    required property string metric
    required property string metricName
    required property string currentText
    implicitHeight: content.implicitHeight + 24

    ColumnLayout {
        id: content
        anchors.fill: parent
        anchors.margins: 12
        spacing: 6

        MallowLabel {
            theme: graph.theme
            heading: true
            text: graph.metricName + " · " + graph.currentText
            Layout.fillWidth: true
        }
        Rectangle {
            id: plot
            Layout.fillWidth: true
            Layout.preferredHeight: 68
            color: graph.theme.view
            radius: 6
            Accessible.role: Accessible.Graphic
            Accessible.name: graph.metricName + " · " + graph.currentText
            clip: true

            Repeater {
                model: 60
                delegate: Rectangle {
                    required property int index
                    readonly property int sampleIndex: index - (60 - graph.samples.length)
                    readonly property var value: sampleIndex >= 0 ? graph.samples[sampleIndex][graph.metric] : null
                    readonly property bool known: typeof value === "number" && isFinite(value)
                    visible: known
                    width: Math.max(1, plot.width / 60 - 1)
                    height: known ? Math.max(1, plot.height * Math.max(0, Math.min(100, value)) / 100) : 0
                    x: index * plot.width / 60
                    y: plot.height - height
                    color: graph.theme.accent
                }
            }
        }
        MallowLabel {
            theme: graph.theme
            Layout.fillWidth: true
            text: qsTr("0–100% · 최근 최대 60개 샘플 · 빈 칸: 미확인/중단")
        }
    }
}
