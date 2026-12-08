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
    spacing: 8

    onSegmentsChanged: if (ring && ring.available) ring.requestPaint()
    onTotalChanged: if (ring && ring.available) ring.requestPaint()
    onMetricChanged: if (ring && ring.available) ring.requestPaint()
    onShadesChanged: if (ring && ring.available) ring.requestPaint()
    onRemainingChanged: if (ring && ring.available) ring.requestPaint()
    Component.onCompleted: if (ring.available) ring.requestPaint()

    Canvas {
        id: ring
        objectName: "diskRing"
        Layout.preferredWidth: 104
        Layout.preferredHeight: 104
        Accessible.role: Accessible.StaticText
        Accessible.name: qsTr("용량 비중: %1 · 기타 %2").arg(panel.segments.map(r => r.name + " " + (panel.total > 0 ? r[panel.metric] / panel.total * 100 : 0).toFixed(1) + "%").join(", ")).arg(panel.formatBytes(panel.remaining))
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
            if (panel.total <= 0) return
            let angle = -Math.PI/2
            const last = angle+2*Math.PI
            for (let i=0; i<panel.segments.length; i++) {
                const fraction = Math.max(0,Number(panel.segments[i][panel.metric])/panel.total)
                const end = Math.min(last,angle+fraction*2*Math.PI)
                if (end <= angle) continue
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
                angle = end
            }
        }
        MouseArea {
            anchors.fill: parent
            enabled: panel.interactive && panel.total > 0
            cursorShape: Qt.PointingHandCursor
            onClicked: mouse => {
                const x = mouse.x - ring.width/2, y = mouse.y - ring.height/2
                const distance = Math.sqrt(x*x+y*y)
                const radius = Math.min(ring.width,ring.height)/2-10
                if (distance < radius-8 || distance > radius+8) return
                let angle = (Math.atan2(y,x) + Math.PI/2 + 2*Math.PI) % (2*Math.PI)
                let end = 0
                for (let i=0; i<panel.segments.length; i++) {
                    end += Math.max(0, Number(panel.segments[i][panel.metric])/panel.total)*2*Math.PI
                    if (angle < end) { panel.segmentPicked(i); return }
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
            text: qsTr("상위 8개 · 원형 영역을 선택해 이동")
        }
        MallowLabel {
            theme: panel.theme
            Layout.fillWidth: true
            text: panel.total > 0 ? qsTr("기타 %1 · %2%").arg(panel.formatBytes(panel.remaining)).arg((panel.remaining/panel.total*100).toFixed(1))
                : qsTr("크기가 0이거나 아직 결과가 없습니다.")
        }
    }
}
