// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Layouts
import ".."
import "../design.js" as Design
import "../StatusChipLogic.js" as Logic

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
    readonly property string kind: Logic.kind(status)
    // The chip's own visibility follows reveal. Observe the host instead.
    readonly property bool presentationActive: !!parent && parent.visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    property bool ready: false
    readonly property bool savingMotion: Logic.animateSaving(kind, active, presentationActive,
        motion.ambient && motion.spatial && motion.duration("ambient") > 0, theme.highContrast)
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

    function settlePresentation() {
        if (!ready) return;
        nudgeMotion.stop();
        nudge = 1;
        snappingMotion = true;
        reveal = Qt.binding(() => chip.active ? 1 : 0);
        snappingMotion = false;
    }
    // A receipt earns its reading interval after BOTH its entry and state
    // nudge have settled. An overshooting curve crossing 1 is not a rest.
    readonly property bool readingSettled: reveal === 1 && nudge === 1
        && !revealMotion.running && !nudgeMotion.running
    readonly property bool restEligible: Logic.shouldRest(kind, rested, presentationActive, restMs, readingSettled)
    onPresentationActiveChanged: if (!presentationActive) settlePresentation()
    onRestMsChanged: if (ready && restEligible) rest.restart()
    function refresh() {
        if (!ready) return;
        const changed = kind !== "" && paintedKind !== "" && kind !== paintedKind;
        if (kind !== "") {
            paintedKind = kind;
            paintedLabel = label;
        }
        rested = false;
        // The owned timer follows restEligible; hidden receipts never expire.
        // A failure is an immediate semantic alert, not a decorative arrival.
        if (kind === "failed" || !presentationActive) { settlePresentation(); return; }
        if (kind === "") { nudgeMotion.stop(); nudge = 1; return; }
        if (changed && shown > 0 && motion.spatial) {
            nudgeMotion.stop();
            nudge = 0;
            nudgeMotion.restart();
        }
    }
    onKindChanged: refresh()
    onLabelChanged: if (kind !== "") paintedLabel = label
    Component.onCompleted: { ready = true; refresh(); }
    Timer {
        id: rest
        interval: Math.max(1, chip.restMs)
        running: chip.ready && chip.restEligible
        onTriggered: if (chip.restEligible) chip.rested = true
    }

    visible: reveal > 0
    implicitWidth: visible ? pill.implicitWidth : 0
    implicitHeight: pill.implicitHeight
    Accessible.role: kind === "failed" ? Accessible.AlertMessage : Accessible.StaticText
    Accessible.name: active ? label : ""
    Accessible.ignored: !active

    MotionStyle {
        id: motion
        theme: chip.theme
        channel: "controls"
        onSignatureChanged: chip.settlePresentation()
    }
    Behavior on reveal {
        enabled: chip.presentationActive && chip.kind !== "failed"
            && !chip.snappingMotion && motion.duration("enter") > 0
        NumberAnimation {
            id: revealMotion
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
        x: chip.LayoutMirroring.enabled ? 0 : parent.width - width
        anchors.verticalCenter: parent.verticalCenter
        implicitWidth: row.implicitWidth + 2 * Design.spacing[2]
        implicitHeight: Math.max(28, row.implicitHeight + Design.spacing[1])
        width: implicitWidth
        height: implicitHeight
        radius: height / 2
        color: chip.failed ? chip.theme.berry : chip.theme.tint
        opacity: chip.kind === "failed" ? 1 : motion.fade ? chip.shown : 1
        border.width: chip.theme.highContrast === true ? 2 : 0
        border.color: chip.foreground
        transform: [
            Scale {
                origin.x: chip.LayoutMirroring.enabled ? 0 : pill.width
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
                Accessible.ignored: true
                spacing: 3
                Layout.alignment: Qt.AlignVCenter
                property real phase: 0
                readonly property bool animating: chip.savingMotion && dots.visible && chip.visible
                NumberAnimation on phase {
                    running: dots.animating
                    loops: Animation.Infinite
                    from: 0
                    to: 3
                    duration: Math.max(1, motion.duration("ambient"))
                    onRunningChanged: if (!running) dots.phase = 0
                }
                Repeater {
                    model: 3
                    Rectangle {
                        required property int index
                        readonly property var pose: Logic.beadPose(dots.phase,index,
                            motion.ambientAmplitude*4,motion.travel*0.25,dots.animating)
                        width: 4
                        height: 4
                        radius: 2
                        color: chip.foreground
                        transform: [
                            Scale { origin.x: 2; origin.y: 2; xScale: pose.xScale; yScale: pose.yScale },
                            Translate { y: -pose.lift }
                        ]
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
