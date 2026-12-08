// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "SystemMetrics.js" as Metrics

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
    // A fixed time axis, not an assumed 3 s spacing. The provider can sample
    // early during startup or late after scheduling delays.
    readonly property int historyLimit: 60
    readonly property int historyWindowMs: 60000
    property double lastSampleAt: -1
    property var cpuSamples: []
    property var memorySamples: []
    readonly property var cpuHistory: cpuSamples.map(sample => sample.value)
    readonly property var memoryHistory: memorySamples.map(sample => sample.value)
    readonly property string trendDescription: [Metrics.trendSummary(cpuHistory, "CPU"),
        Metrics.trendSummary(memoryHistory, "RAM")].filter(value => value).join(", ")
    function resetHistory() {
        lastSampleAt = -1;
        cpuSamples = [];
        memorySamples = [];
    }
    // Only actual local observations advance the graph, not changes to a
    // fallback snapshot. Never join two segments across a pause or clock jump.
    function recordSample(reading, timestamp) {
        if (!Number.isFinite(timestamp) || timestamp < 0) return;
        if (lastSampleAt >= 0 && (timestamp < lastSampleAt || timestamp - lastSampleAt > 4500))
            resetHistory();
        lastSampleAt = timestamp;
        cpuSamples = Metrics.timedSample(cpuSamples, reading ? reading.cpuPercent : null,
            timestamp, historyWindowMs, historyLimit);
        memorySamples = Metrics.timedSample(memorySamples, reading ? reading.memPercent : null,
            timestamp, historyWindowMs, historyLimit);
    }
    Accessible.description: trendDescription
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
        Repeater {
            // Stable series identities: updating the histories must not
            // rebuild the two Canvas delegates or their rendering resources.
            model: ["cpu", "memory"]
            Canvas {
                id: spark
                required property string modelData
                readonly property var timedSamples: modelData === "cpu" ? widget.cpuSamples : widget.memorySamples
                readonly property var samples: timedSamples.map(sample => sample.value)
                readonly property var points: Metrics.sparkPoints(timedSamples, widget.lastSampleAt,
                    widget.historyWindowMs, width, height)
                readonly property color lineColor: widget.theme.highContrast === true ? widget.theme.ink : widget.theme.secondary
                objectName: "systemSparkline_" + modelData
                visible: samples.length >= 2
                width: 40
                height: widget.theme.typeScale.control
                renderStrategy: Canvas.Cooperative
                function repaintVisible() { if (available && visible && widget.visible) requestPaint(); }
                onPointsChanged: repaintVisible()
                onVisibleChanged: repaintVisible()
                onAvailableChanged: repaintVisible()
                onLineColorChanged: repaintVisible()
                onWidthChanged: repaintVisible()
                onHeightChanged: repaintVisible()
                onPaint: {
                    const context = getContext("2d");
                    context.reset();
                    if (points.length < 2) return;
                    context.strokeStyle = lineColor;
                    context.lineWidth = 1.5;
                    context.lineJoin = "round";
                    context.beginPath();
                    for (let index = 0; index < points.length; index++) {
                        const point = points[index];
                        if (index === 0) context.moveTo(point.x, point.y);
                        else context.lineTo(point.x, point.y);
                    }
                    context.stroke();
                }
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
