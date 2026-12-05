// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Layouts
import ".."
import "../design.js" as Design

// A small pill that says what a save is doing, so no change is ever silent:
// "저장 중…" -> "적용됨" (leaves by itself) or "저장 실패" (stays, and is
// announced as an alert). It pops in with a scale and a short drop, and each
// new state nudges the label into place. It is a status, not a button: put the
// "무슨 일 + 다음 행동" sentence and the retry action beside it.
//
//     StatusChip { theme: page.theme; status: page.saveState }
Item {
    id: chip
    required property var theme
    // "" (hidden), "saving", "applied" or "failed".
    property string status: ""
    // Leave empty for the standard wording of each state.
    property string text: ""
    // How long "적용됨" rests before it leaves; 0 keeps it.
    property int restMs: 2400
    readonly property string kind: ["saving", "applied", "failed"].includes(status) ? status : ""
    readonly property bool active: kind !== "" && !rested
    readonly property string label: text !== "" ? text
        : kind === "saving" ? "저장 중…" : kind === "applied" ? "적용됨" : kind === "failed" ? "저장 실패" : ""
    // What is painted; it outlives `kind` while the chip leaves.
    property string paintedKind: ""
    property string paintedLabel: ""
    readonly property bool failed: paintedKind === "failed"
    readonly property color foreground: failed ? theme.paper : theme.ink

    property bool rested: false
    property bool snappingMotion: false
    property real reveal: active ? 1 : 0
    readonly property real shown: Math.max(0, Math.min(1, reveal))
    // 0 -> 1 each time the state changes while visible.
    property real nudge: 1
    readonly property real hiddenScale: 0.9
    readonly property real drop: Math.min(Design.spacing[1], motion.travel)

    function refresh() {
        const changed = kind !== "" && paintedKind !== "" && kind !== paintedKind;
        if (kind !== "") {
            paintedKind = kind;
            paintedLabel = label;
        }
        rested = false;
        if (kind === "applied" && restMs > 0) rest.restart();
        else rest.stop();
        if (changed && shown > 0 && motion.spatial) {
            nudgeMotion.stop();
            nudge = 0;
            nudgeMotion.restart();
        }
    }
    onKindChanged: refresh()
    onLabelChanged: if (kind !== "") paintedLabel = label
    Component.onCompleted: refresh()
    Timer { id: rest; interval: Math.max(1, chip.restMs); onTriggered: chip.rested = true }

    visible: reveal > 0
    implicitWidth: visible ? pill.implicitWidth : 0
    implicitHeight: pill.implicitHeight
    Accessible.role: failed ? Accessible.AlertMessage : Accessible.StaticText
    Accessible.name: paintedLabel
    Accessible.ignored: !active

    MotionStyle {
        id: motion
        theme: chip.theme
        channel: "controls"
        onSignatureChanged: {
            if (!pill) return;
            nudgeMotion.stop();
            chip.nudge = 1;
            chip.snappingMotion = true;
            chip.reveal = Qt.binding(() => chip.active ? 1 : 0);
            chip.snappingMotion = false;
        }
    }
    Behavior on reveal {
        enabled: !chip.snappingMotion && motion.duration("enter") > 0
        NumberAnimation {
            duration: motion.duration(chip.active ? "enter" : "exit")
            easing.type: motion.easing(chip.active ? "enter" : "exit")
            easing.bezierCurve: motion.bezierCurve(chip.active ? "enter" : "exit")
        }
    }
    NumberAnimation {
        id: nudgeMotion
        target: chip
        property: "nudge"
        from: 0
        to: 1
        duration: motion.duration("settle")
        easing.type: motion.easing("settle")
        easing.bezierCurve: motion.bezierCurve("settle")
    }

    Rectangle {
        id: pill
        objectName: "statusChipPill"
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        implicitWidth: row.implicitWidth + 2 * Design.spacing[2]
        implicitHeight: Math.max(28, row.implicitHeight + Design.spacing[1])
        width: implicitWidth
        height: implicitHeight
        radius: height / 2
        color: chip.failed ? chip.theme.berry : chip.theme.tint
        opacity: motion.fade ? chip.shown : 1
        Behavior on color {
            enabled: motion.enabled
            ColorAnimation { duration: motion.duration("fade") }
        }
        transform: [
            Scale {
                origin.x: pill.width
                origin.y: pill.height / 2
                xScale: motion.spatial ? (chip.hiddenScale + (1 - chip.hiddenScale) * chip.reveal) * (0.96 + 0.04 * chip.nudge) : 1
                yScale: xScale
            },
            Translate { y: motion.spatial ? -(1 - chip.reveal) * chip.drop : 0 }
        ]
        RowLayout {
            id: row
            anchors.centerIn: parent
            spacing: 6
            transform: Translate { y: motion.spatial ? (1 - chip.nudge) * 6 : 0 }

            // Saving: three dots take turns hopping. Still when motion is off.
            Row {
                id: dots
                objectName: "statusChipDots"
                visible: chip.paintedKind === "saving"
                spacing: 3
                Layout.alignment: Qt.AlignVCenter
                property real phase: 0
                NumberAnimation on phase {
                    running: dots.visible && chip.visible && motion.spatial
                    loops: Animation.Infinite
                    from: 0
                    to: 3
                    duration: 900
                    onRunningChanged: if (!running) dots.phase = 0
                }
                Repeater {
                    model: 3
                    Rectangle {
                        required property int index
                        readonly property real lift: Math.max(0, 1 - Math.abs(((dots.phase - index + 3) % 3) - 0.5) * 2)
                        width: 4
                        height: 4
                        radius: 2
                        color: chip.foreground
                        transform: Translate { y: -3 * lift }
                    }
                }
            }
            // Applied: a tick. Failed: an exclamation mark. Drawn, so they take
            // the theme's colours and need no font glyph.
            Item {
                objectName: "statusChipMark"
                visible: chip.paintedKind === "applied" || chip.failed
                implicitWidth: 12
                implicitHeight: 12
                Layout.alignment: Qt.AlignVCenter
                Item {
                    visible: chip.paintedKind === "applied"
                    anchors.fill: parent
                    Rectangle {
                        x: 0.5; y: 6.2; width: 5.4; height: 2; radius: 1
                        color: chip.foreground
                        rotation: 45
                    }
                    Rectangle {
                        x: 3.4; y: 5; width: 9; height: 2; radius: 1
                        color: chip.foreground
                        rotation: -50
                    }
                }
                Item {
                    visible: chip.failed
                    anchors.fill: parent
                    Rectangle { x: 5; y: 0.5; width: 2; height: 7; radius: 1; color: chip.foreground }
                    Rectangle { x: 5; y: 9.5; width: 2; height: 2; radius: 1; color: chip.foreground }
                }
            }
            Text {
                objectName: "statusChipLabel"
                text: chip.paintedLabel
                textFormat: Text.PlainText
                color: chip.foreground
                font.family: chip.theme.fontFamily
                font.variableAxes: chip.theme.fontAxes(Font.DemiBold)
                font.pixelSize: chip.theme.typeScale.caption
                font.weight: Font.DemiBold
                Accessible.ignored: true
            }
        }
    }
}
