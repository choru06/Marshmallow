import QtQuick
import QtQuick.Layouts
import Marshmallow.Kit 1.0

MallowCard {
    id: graph
    required property var samples
    required property string metric
    required property string metricName
    required property string currentText
    property real maximum: 100
    property string scaleText: "0–100%"
    readonly property int sampleCount: Math.min(60, samples.length)
    readonly property int sampleDelegateCount: bars.count
    readonly property bool graphPresentation: visible
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    // A physical slot belongs to exactly one observation. In a very narrow
    // viewport do not force a one-pixel bar into a subpixel slot.
    function barPose(width, height, count, index, value, maximum) {
        const w = Number.isFinite(width) ? Math.max(0, width) : 0;
        const h = Number.isFinite(height) ? Math.max(0, height) : 0;
        const slot = w / 60;
        const validIndex = Number.isInteger(count) && count > 0 && count <= 60
            && Number.isInteger(index) && index >= 0 && index < count;
        const known = validIndex && Number.isFinite(value) && value >= 0
            && Number.isFinite(maximum) && maximum > 0 && value <= maximum;
        const gap = Math.min(1, slot / 3);
        const barWidth = validIndex ? Math.max(0, slot - gap) : 0;
        const zero = known && value === 0;
        const barHeight = known ? Math.min(h, Math.max(Math.min(1, h), h * (value / maximum))) : 0;
        return {known:known, zero:zero, width:barWidth, height:barHeight,
            x:validIndex ? (60 - count + index) * slot + gap / 2 : 0,
            y:h - barHeight};
    }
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
            objectName: "resourceObservationPlot"
            color: graph.theme.view
            radius: 6
            Accessible.role: Accessible.Graphic
            Accessible.name: graph.metricName + " · " + graph.currentText
            clip: true

            Repeater {
                id: bars
                model: graph.graphPresentation ? graph.sampleCount : 0
                delegate: Rectangle {
                    required property int index
                    readonly property int sampleIndex: graph.samples.length - graph.sampleCount + index
                    objectName: "resourceObservation_" + index
                    readonly property var value: sampleIndex >= 0 && sampleIndex < graph.samples.length
                        && graph.samples[sampleIndex] ? graph.samples[sampleIndex][graph.metric] : null
                    readonly property var pose: graph.barPose(plot.width, plot.height,
                        graph.sampleCount, index, value, graph.maximum)
                    visible: pose.known && width > 0 && height > 0
                    width: pose.width
                    height: pose.height
                    x: pose.x
                    y: pose.y
                    // Zero is a real baseline mark, not a missing sample.
                    color: pose.zero ? graph.theme.muted : graph.theme.accent
                    radius: Math.min(width / 2, height / 2, 2)
                    Accessible.ignored: true
                }
            }
        }
        MallowLabel {
            theme: graph.theme
            Layout.fillWidth: true
            text: graph.scaleText + qsTr(" · 최근 최대 60개 샘플 · 바닥 점: 0 · 빈 칸: 미확인/중단")
        }
    }
}
