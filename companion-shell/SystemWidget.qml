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
    readonly property string trendDescription: [Metrics.timedTrendSummary(cpuSamples, "CPU"),
        Metrics.timedTrendSummary(memorySamples, "RAM")].filter(value => value).join(", ")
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
        id: readingsFlow
        objectName: "systemReadingsFlow"
        spacing: 8
        transform: Translate { x: widget.background.contentOffsetX; y: widget.background.contentOffset }
        // Keep each graph attached to its own reading, including when a
        // battery is absent or the Flow wraps at a narrow widget width.
        Text {
            visible: widget.charge !== ""
            text: visible ? "배터리 " + widget.charge : ""
            width: Math.min(implicitWidth, Math.max(0, readingsFlow.width))
            wrapMode: Text.WrapAnywhere
            color: widget.theme.ink
            font.family: widget.theme.fontFamily
            font.pixelSize: widget.theme.typeScale.control
            font.weight: Font.DemiBold
            font.variableAxes: widget.theme.fontAxes(Font.DemiBold)
            font.features: ({"tnum": 1})
            Accessible.ignored: true
        }
        Repeater {
            model: ["cpu", "memory"]
            Item {
                id: metric
                required property string modelData
                readonly property string prefix: modelData === "cpu" ? "CPU " : "RAM "
                readonly property string readingText: modelData === "cpu" ? (widget.cpu ? prefix + widget.cpu : "")
                    : (widget.memory ? prefix + widget.memory : "")
                // Measure all possible whole-percent strings once per font,
                // not on each reading. This also works with non-tabular fonts.
                FontMetrics { id: readoutMetrics; font: readout.font }
                readonly property real reservedLabelWidth: {
                    let maximum = 0;
                    for (let value = 0; value <= 100; ++value)
                        maximum = Math.max(maximum, readoutMetrics.advanceWidth(prefix + value + "%"));
                    return Math.ceil(maximum);
                }
                readonly property var slot: Metrics.metricLayout(widget.availableWidth,
                    reservedLabelWidth, Metrics.sparklineWidth(readingsFlow.width, reservedLabelWidth, 4,
                        (widget.theme.effectiveGraphicsQuality || widget.theme.graphicsQuality) !== "simple"), 4, widget.mirrored)
                readonly property real graphWidth: slot.graphWidth
                objectName: "systemMetric_" + modelData
                visible: readingText !== ""
                width: slot.width
                height: Math.max(readout.implicitHeight, widget.theme.typeScale.control)
                Text {
                    id: readout
                    objectName: "systemMetricReadout_" + metric.modelData
                    anchors.verticalCenter: parent.verticalCenter
                    x: metric.slot.labelX
                    width: metric.slot.labelWidth
                    wrapMode: Text.WrapAnywhere
                    text: metric.readingText
                    color: widget.theme.ink
                    font.family: widget.theme.fontFamily
                    font.pixelSize: widget.theme.typeScale.control
                    font.weight: Font.DemiBold
                    font.variableAxes: widget.theme.fontAxes(Font.DemiBold)
                    font.features: ({"tnum": 1})
                    Accessible.ignored: true
                }
                Canvas {
                    id: spark
                    readonly property var timedSamples: metric.modelData === "cpu" ? widget.cpuSamples
                        : widget.memorySamples
                    readonly property var samples: timedSamples.map(point => point.value)
                    readonly property var points: Metrics.sparkPoints(timedSamples, widget.lastSampleAt,
                        widget.historyWindowMs, width, height)
                    readonly property color lineColor: widget.theme.highContrast === true ? widget.theme.ink : widget.theme.secondary
                    readonly property real lineWidth: widget.theme.highContrast === true ? 2 : 1.5
                    objectName: "systemSparkline_" + metric.modelData
                    visible: points.length >= 2 && metric.slot.graphWidth > 0
                    anchors.verticalCenter: parent.verticalCenter
                    x: metric.slot.graphX
                    width: metric.slot.graphWidth
                    height: widget.theme.typeScale.control
                    Accessible.ignored: true
                    renderStrategy: Canvas.Cooperative
                    function repaintVisible() { if (available && visible && widget.visible) requestPaint(); }
                    onPointsChanged: repaintVisible()
                    onVisibleChanged: repaintVisible()
                    onAvailableChanged: repaintVisible()
                    onLineColorChanged: repaintVisible()
                    onLineWidthChanged: repaintVisible()
                    onWidthChanged: repaintVisible()
                    onHeightChanged: repaintVisible()
                    onPaint: {
                        const context = getContext("2d");
                        context.reset();
                        if (points.length < 2) return;
                        context.strokeStyle = lineColor;
                        context.lineWidth = lineWidth;
                        context.lineJoin = "round";
                        context.beginPath();
                        for (let index = 0; index < points.length; index++) {
                            const point = points[index];
                            const x = point.x;
                            const y = point.y;
                            if (index === 0) context.moveTo(x, y); else context.lineTo(x, y);
                        }
                        context.stroke();
                        // A small solid endpoint identifies the actual latest
                        // observation without inventing an interpolated value.
                        const latest = points[points.length - 1];
                        context.fillStyle = lineColor;
                        context.beginPath();
                        context.arc(latest.x, latest.y, 1, 0, Math.PI * 2);
                        context.fill();
                    }
                }
            }
        }
        Text {
            visible: text !== ""
            text: widget.usageMessage
            width: Math.min(implicitWidth, Math.max(0, readingsFlow.width))
            wrapMode: Text.WrapAnywhere
            color: widget.theme.secondary
            font.family: widget.theme.fontFamily
            font.pixelSize: widget.theme.typeScale.control
        }
        Rectangle {
            visible: widget.profile !== ""
            width: Math.min(badge.implicitWidth + 14, Math.max(0, readingsFlow.width))
            height: badge.height + 4
            radius: height / 2
            color: widget.theme.tint
            Text {
                id: badge
                width: Math.min(implicitWidth, Math.max(0, parent.width - 14))
                wrapMode: Text.WrapAnywhere
                anchors.centerIn: parent
                text: widget.profile
                color: widget.theme.ink
                font.family: widget.theme.fontFamily
                font.pixelSize: widget.theme.typeScale.caption
            }
        }
    }
}
