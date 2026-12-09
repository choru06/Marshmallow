import QtQuick
import QtQuick.Layouts
import Marshmallow.Kit 1.0

RowLayout {
    id: panel
    required property var theme
    required property var rows
    required property real total
    required property string metric
    required property var formatBytes
    property bool interactive: false
    signal segmentPicked(int index)
    readonly property var segments: rows.slice(0, 8)
    readonly property real remaining: Math.max(0, total-segments.reduce((s, r) => s+Number(r[metric]), 0))
    readonly property var shades: [theme.accent, theme.ink, theme.muted, theme.tint]
    readonly property var ranges: arcPlan(segments, metric, total)
    property int activeSegment: -1
    property int pressedSegment: -1
    spacing: 8

    // A single normalized arc plan serves painting, hit-testing and keyboard
    // traversal, including zero-size rows and totals smaller than their sum.
    function arcPlan(rows, metric, total) {
        const ranges = []
        if (!Number.isFinite(total) || total <= 0) return ranges
        let start = 0
        for (let i = 0; i < rows.length && start < 1; ++i) {
            const value = Number(rows[i][metric])
            if (!Number.isFinite(value) || value <= 0) continue
            const end = Math.min(1, start + value / total)
            if (end > start) ranges.push({index:i, start:start, end:end})
            start = end
        }
        return ranges
    }
    function segmentAt(ranges, x, y, width, height) {
        const dx = x - width / 2, dy = y - height / 2
        const radius = Math.min(width, height) / 2 - 10
        if (radius <= 0) return -1
        const distance = Math.sqrt(dx * dx + dy * dy)
        if (distance < radius - 8 || distance > radius + 8) return -1
        const angle = (Math.atan2(dy, dx) + Math.PI / 2 + 2 * Math.PI) % (2 * Math.PI) / (2 * Math.PI)
        const arc = ranges.find(a => angle >= a.start && angle < a.end)
        return arc ? arc.index : -1
    }
    function nextSegment(ranges, current, command) {
        if (!ranges.length) return -1
        const i = ranges.findIndex(a => a.index === current)
        if (command === "home") return ranges[0].index
        if (command === "end") return ranges[ranges.length - 1].index
        if (i < 0) return ranges[command === "previous" ? ranges.length - 1 : 0].index
        return ranges[Math.max(0, Math.min(ranges.length - 1, i + (command === "previous" ? -1 : 1)))].index
    }

    function resetArcs() {
        pressedSegment = -1
        activeSegment = nextSegment(ranges, -1, "home")
        if (ring && ring.available) ring.requestPaint()
    }
    function activateSegment() {
        if (interactive && ranges.some(a => a.index === activeSegment))
            segmentPicked(activeSegment)
    }
    onRangesChanged: resetArcs()
    onInteractiveChanged: pressedSegment = -1
    onActiveSegmentChanged: if (ring && ring.available) ring.requestPaint()
    onShadesChanged: if (ring && ring.available) ring.requestPaint()
    onRemainingChanged: if (ring && ring.available) ring.requestPaint()
    Component.onCompleted: resetArcs()

    Canvas {
        id: ring
        objectName: "diskRing"
        Layout.preferredWidth: 104
        Layout.preferredHeight: 104
        readonly property int focusedSegment: panel.activeSegment
        readonly property bool navigable: panel.interactive && panel.ranges.length > 0
        // Qt forbids clearing activeFocusOnTab while the item owns focus.
        // Keep the current focus through a scan, but block its actions.
        activeFocusOnTab: navigable || activeFocus
        Accessible.role: navigable ? Accessible.Button : Accessible.StaticText
        Accessible.name: qsTr("용량 비중: %1 · 기타 %2").arg(panel.segments.map(r => r.name + " " + (panel.total > 0 ? r[panel.metric] / panel.total * 100 : 0).toFixed(1) + "%").join(", ")).arg(panel.formatBytes(panel.remaining))
            + (panel.activeSegment >= 0 && panel.segments[panel.activeSegment]
                ? qsTr(" · 선택: %1").arg(panel.segments[panel.activeSegment].name) : "")
        Accessible.description: qsTr("방향키로 항목 선택, Enter 또는 Space로 이동")
        Accessible.onPressAction: panel.activateSegment()
        onActiveFocusChanged: requestPaint()
        Keys.onPressed: event => {
            if (!navigable || (event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) {
                event.accepted = false
                return
            }
            const command = event.key === Qt.Key_Left || event.key === Qt.Key_Up ? "previous"
                : event.key === Qt.Key_Right || event.key === Qt.Key_Down ? "next"
                : event.key === Qt.Key_Home ? "home" : event.key === Qt.Key_End ? "end" : ""
            if (command) {
                panel.activeSegment = panel.nextSegment(panel.ranges, panel.activeSegment, command)
                event.accepted = true
            } else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Space) {
                event.accepted = true
                if (!event.isAutoRepeat) panel.activateSegment()
            } else event.accepted = false
        }
        onAvailableChanged: if (available) requestPaint()
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        onPaint: {
            const ctx = getContext("2d")
            if (!ctx) return
            ctx.clearRect(0, 0, width, height)
            const cx = width/2, cy = height/2
            const thick = 16
            const radius = Math.min(width,height)/2-thick/2-2
            if (radius <= 0) return
            ctx.lineWidth = thick
            ctx.lineCap = "butt"
            ctx.globalAlpha = 1
            ctx.strokeStyle = panel.theme.tint
            ctx.beginPath()
            ctx.arc(cx,cy,radius,0,2*Math.PI)
            ctx.stroke()
            for (const arc of panel.ranges) {
                const i = arc.index
                const angle = -Math.PI / 2 + arc.start * 2 * Math.PI
                const end = -Math.PI / 2 + arc.end * 2 * Math.PI
                ctx.strokeStyle = panel.shades[i % panel.shades.length]
                ctx.globalAlpha = i >= 4 ? 0.65 : 1
                ctx.beginPath()
                ctx.arc(cx,cy,radius,angle,end)
                ctx.stroke()
                ctx.globalAlpha = 1
                if (end-angle >= 0.43) {
                    const middle = (angle+end)/2
                    ctx.font = "bold 11px sans-serif"
                    ctx.textAlign = "center"
                    ctx.textBaseline = "middle"
                    ctx.fillStyle = i % panel.shades.length === 0 ? panel.theme.onAccent
                        : i % panel.shades.length === 1 ? panel.theme.window : panel.theme.ink
                    ctx.fillText(String(i+1),cx+radius*Math.cos(middle),cy+radius*Math.sin(middle))
                }
                if (ring.activeFocus && i === panel.activeSegment) {
                    // Draw the keyboard focus outline outside the data arc.
                    ctx.lineWidth = 2
                    ctx.strokeStyle = panel.theme.ink
                    ctx.beginPath()
                    ctx.arc(cx, cy, radius + thick/2 + 1, angle, end)
                    ctx.stroke()
                    ctx.lineWidth = thick
                }
            }
        }
        MouseArea {
            anchors.fill: parent
            enabled: panel.interactive && panel.ranges.length > 0
            cursorShape: Qt.PointingHandCursor
            onPressed: mouse => {
                panel.pressedSegment = panel.segmentAt(panel.ranges, mouse.x, mouse.y, ring.width, ring.height)
                if (panel.pressedSegment >= 0) {
                    panel.activeSegment = panel.pressedSegment
                    ring.forceActiveFocus(Qt.MouseFocusReason)
                }
            }
            onCanceled: panel.pressedSegment = -1
            onClicked: mouse => {
                const target = panel.segmentAt(panel.ranges, mouse.x, mouse.y, ring.width, ring.height)
                const approved = panel.pressedSegment === target && target >= 0
                panel.pressedSegment = -1
                if (approved) {
                    panel.activeSegment = target
                    panel.activateSegment()
                }
            }
        }
        Text {
            anchors.centerIn: parent
            width: 66
            horizontalAlignment: Text.AlignHCenter
            text: panel.total > 0 ? panel.formatBytes(panel.total) : "—"
            textFormat: Text.PlainText
            font.pixelSize: panel.theme.caption
            font.bold: true
            color: panel.theme.ink
            elide: Text.ElideRight
        }
    }

    ColumnLayout {
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        spacing: 4
        MallowLabel {
            theme: panel.theme
            Layout.fillWidth: true
            text: panel.metric === "logical" ? qsTr("논리 크기 비중") : qsTr("할당량 비중")
            heading: true
        }
        MallowLabel {
            theme: panel.theme
            Layout.fillWidth: true
            text: qsTr("상위 8개 · 클릭 또는 방향키로 선택 후 Enter")
        }
        MallowLabel {
            theme: panel.theme
            Layout.fillWidth: true
            text: panel.total > 0 ? qsTr("기타 %1 · %2%").arg(panel.formatBytes(panel.remaining)).arg((panel.remaining/panel.total*100).toFixed(1))
                : qsTr("크기가 0이거나 아직 결과가 없습니다.")
        }
    }
}
