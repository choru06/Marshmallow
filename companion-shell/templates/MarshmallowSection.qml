// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Layouts
import Quickshell
import ".."
import "../design.js" as Design
import "../icons/Fluent.js" as Fluent

// A quiet card for one group of controls: a 1-3 word title, an optional icon
// and badge, then whatever the screen puts inside. Every colour, radius, type
// size and duration comes from the theme, so it follows any palette, custom
// colour, dark mode, roundness and text scale.
//
//     MarshmallowSection {
//         theme: page.theme
//         title: "소리"
//         symbol: "speaker"
//         badge: "35%"
//         AdjustRow { ... }
//     }
MaterialSurface {
    id: section
    // 1-3 words. Say more with the controls inside, not with a sentence here.
    property string title: ""
    // A bundled glyph name ("speaker", "wifi", ...) or a desktop icon name.
    property string symbol: ""
    // A live value or count, e.g. "35%" or "3". Empty hides the badge.
    property string badge: ""
    property int padding: Design.spacing[3]
    property int spacing: Design.spacing[2]
    // The card arrives slightly small from just below and grows into place.
    property bool animateEntry: true
    // Position among sibling sections; later ones arrive a moment later.
    property int order: 0
    default property alias content: body.data
    readonly property bool hasHeader: title !== "" || symbol !== "" || badge !== ""
    readonly property bool withinCopyBudget: title.trim() === "" || title.trim().split(/\s+/).length <= 3

    // 0 = waiting to arrive, 1 = at rest. Geometry may overshoot; paint may not.
    property real reveal: 1
    readonly property real shown: Math.max(0, Math.min(1, reveal))
    property bool motionReady: false
    readonly property real entryScale: 0.96
    readonly property real entryTravel: Math.min(Design.travel, motion.travel)

    surfaceRole: "panel"
    decorative: false
    color: theme.card
    radius: Math.max(0, Math.min(typeof theme.surfaceRoundness === "number" ? theme.surfaceRoundness : theme.radius,
                                 width / 2, height / 2))
    Layout.fillWidth: true
    implicitWidth: column.implicitWidth + 2 * padding
    implicitHeight: column.implicitHeight + 2 * padding
    Accessible.role: Accessible.Grouping
    Accessible.name: title

    opacity: motion.fade ? shown : 1
    transform: [
        Scale {
            origin.x: section.width / 2
            origin.y: 0
            xScale: motion.spatial ? section.entryScale + (1 - section.entryScale) * section.reveal : 1
            yScale: xScale
        },
        Translate { y: motion.spatial ? (1 - section.reveal) * section.entryTravel : 0 }
    ]

    MotionStyle {
        id: motion
        theme: section.theme
        channel: "controls"
        // A changed recipe never continues an arrival started with the old one.
        onSignatureChanged: if (section.motionReady) section.settle()
    }
    function settle() {
        entry.stop();
        reveal = 1;
    }
    function playEntry() {
        entry.stop();
        if (!animateEntry || motion.duration("enter") <= 0) {
            reveal = 1;
            return;
        }
        reveal = 0;
        entry.restart();
    }
    SequentialAnimation {
        id: entry
        PauseAnimation { duration: motion.stagger(section.order) }
        NumberAnimation {
            target: section
            property: "reveal"
            from: 0
            to: 1
            duration: motion.duration("enter")
            easing.type: motion.easing("enter")
            easing.bezierCurve: motion.bezierCurve("enter")
        }
    }
    Component.onCompleted: {
        motionReady = true;
        playEntry();
    }

    ColumnLayout {
        id: column
        anchors.fill: parent
        anchors.margins: section.padding
        spacing: section.spacing

        RowLayout {
            objectName: "sectionHeader"
            visible: section.hasHeader
            Layout.fillWidth: true
            spacing: Design.spacing[1]
            ShellGlyph {
                theme: section.theme
                tone: section.theme.berry
                visible: section.symbol !== ""
                monochrome: !!Fluent.urlFor(section.symbol)
                source: visible ? (Fluent.urlFor(section.symbol) || Quickshell.iconPath(section.symbol, "application-x-executable")) : ""
                Layout.preferredWidth: 20
                Layout.preferredHeight: 20
            }
            Text {
                objectName: "sectionTitle"
                Layout.fillWidth: true
                text: section.title
                textFormat: Text.PlainText
                elide: Text.ElideRight
                color: section.theme.ink
                font.family: section.theme.fontFamily
                font.variableAxes: section.theme.fontAxes(Font.Bold)
                font.pixelSize: section.theme.typeScale.body
                font.weight: Font.Bold
                Accessible.role: Accessible.Heading
                Accessible.name: section.title
            }
            Rectangle {
                objectName: "sectionBadge"
                visible: section.badge !== ""
                implicitWidth: Math.max(implicitHeight, badgeText.implicitWidth + 16)
                implicitHeight: badgeText.implicitHeight + 8
                radius: height / 2
                color: section.theme.tint
                Text {
                    id: badgeText
                    anchors.centerIn: parent
                    text: section.badge
                    textFormat: Text.PlainText
                    color: section.theme.ink
                    font.family: section.theme.fontFamily
                    font.variableAxes: section.theme.fontAxes(Font.DemiBold)
                    font.pixelSize: section.theme.typeScale.caption
                    font.weight: Font.DemiBold
                }
            }
        }
        ColumnLayout {
            id: body
            Layout.fillWidth: true
            spacing: section.spacing
        }
    }
}
