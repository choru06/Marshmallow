// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import ".."
import "../design.js" as Design
import "../icons/Fluent.js" as Fluent

// A card whose header opens and closes what is inside it. Details, advanced
// options and diagnostics start closed here instead of filling the screen.
// The body grows from under the header: 0.96 -> 1 scale, a short downward
// slide and a height reveal on one clock. Reduced motion keeps a short fade.
//
//     DisclosureSection {
//         theme: page.theme
//         title: "자세히"
//         summary: "3개"
//         ListRow { ... }
//     }
MaterialSurface {
    id: disclosure
    // 1-3 words.
    property string title: ""
    property string symbol: ""
    // A short live value shown beside the chevron while closed or open.
    property string summary: ""
    property bool expanded: false
    // Esc pressed inside the open body closes it and returns to the header.
    property bool escapeCollapses: true
    property int padding: Design.spacing[3]
    property int spacing: Design.spacing[2]
    default property alias content: body.data
    readonly property alias header: headerButton
    readonly property bool withinCopyBudget: title.trim() === "" || title.trim().split(/\s+/).length <= 3
    signal toggled(bool expanded)

    property bool snappingMotion: false
    property real reveal: expanded ? 1 : 0
    // Effects are independently monotone; a spatial spring may reverse.
    property real effectProgress: expanded ? 1 : 0
    readonly property real shown: Math.max(0, Math.min(1, reveal))
    readonly property real collapsedScale: 0.96
    readonly property real slide: Math.min(Design.travel, motion.travel)

    function toggle() {
        expanded = !expanded;
        toggled(expanded);
    }
    function open() { if (!expanded) toggle(); }
    function close(restoreFocus) {
        const inside = bodyClip.containsFocus();
        if (expanded) toggle();
        if (restoreFocus === true || inside) headerButton.forceActiveFocus(Qt.TabFocusReason);
    }

    surfaceRole: "panel"
    decorative: false
    color: theme.card
    radius: Math.max(0, Math.min(typeof theme.surfaceRoundness === "number" ? theme.surfaceRoundness : theme.radius,
                                 width / 2, height / 2))
    Layout.fillWidth: true
    implicitWidth: Math.max(headerButton.implicitWidth, body.implicitWidth + 2 * padding)
    implicitHeight: headerButton.height + bodyClip.height
    Accessible.role: Accessible.Grouping
    Accessible.name: title

    Keys.onEscapePressed: event => {
        if (escapeCollapses && expanded && bodyClip.containsFocus()) close(true);
        else event.accepted = false;
    }

    MotionStyle {
        id: motion
        theme: disclosure.theme
        channel: "controls"
        onSignatureChanged: {
            if (!bodyClip) return;
            disclosure.snappingMotion = true;
            disclosure.reveal = Qt.binding(() => disclosure.expanded ? 1 : 0);
            disclosure.effectProgress = Qt.binding(() => disclosure.expanded ? 1 : 0);
            disclosure.snappingMotion = false;
        }
    }
    Behavior on effectProgress {
        enabled: !disclosure.snappingMotion && motion.fade && motion.duration("fade") > 0
        NumberAnimation {
            duration: motion.duration("fade")
            easing.bezierCurve: motion.fadeCurve(disclosure.expanded)
        }
    }
    Behavior on reveal {
        enabled: !disclosure.snappingMotion && motion.spatial && motion.duration(disclosure.expanded ? "enter" : "exit") > 0
        NumberAnimation {
            duration: motion.duration(disclosure.expanded ? "enter" : "exit")
            easing.type: motion.easing(disclosure.expanded ? "enter" : "exit")
            easing.bezierCurve: motion.bezierCurve(disclosure.expanded ? "enter" : "exit")
        }
    }

    Button {
        id: headerButton
        objectName: "disclosureHeader"
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        implicitHeight: Math.max(Design.touchTarget, headerRow.implicitHeight + 2 * Design.spacing[2])
        implicitWidth: headerRow.implicitWidth + 2 * disclosure.padding
        height: implicitHeight
        padding: 0
        focusPolicy: Qt.StrongFocus
        Accessible.role: Accessible.Button
        Accessible.checkable: true
        Accessible.checked: disclosure.expanded
        Accessible.name: disclosure.title + (disclosure.summary !== "" ? ", " + disclosure.summary : "")
            + ", " + (disclosure.expanded ? "접기" : "펼치기")
        onClicked: disclosure.toggle()
        // Return and keypad Enter act like Space; a held key repeats nothing.
        Keys.onPressed: event => {
            if (event.key !== Qt.Key_Return && event.key !== Qt.Key_Enter) return;
            if ((event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) return;
            event.accepted = true;
            if (!event.isAutoRepeat) headerButton.click();
        }
        background: PressSurface {
            id: headerSurface
            theme: disclosure.theme
            pressed: headerButton.down
            hovered: headerButton.hovered
            keyboardFocus: headerButton.visualFocus
            baseColor: "transparent"
            curve: disclosure.radius
        }
        contentItem: Item {
            transform: Translate { x: headerSurface.contentOffsetX; y: headerSurface.contentOffset }
            RowLayout {
                id: headerRow
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                anchors.leftMargin: disclosure.padding
                anchors.rightMargin: disclosure.padding - 4
                spacing: Design.spacing[1]
                ShellGlyph {
                    theme: disclosure.theme
                    tone: disclosure.theme.berry
                    visible: disclosure.symbol !== ""
                    monochrome: !!Fluent.urlFor(disclosure.symbol)
                    source: visible ? (Fluent.urlFor(disclosure.symbol) || Quickshell.iconPath(disclosure.symbol, "application-x-executable")) : ""
                    Layout.preferredWidth: 20
                    Layout.preferredHeight: 20
                }
                Text {
                    objectName: "disclosureTitle"
                    Layout.fillWidth: true
                    text: disclosure.title
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    color: disclosure.theme.ink
                    font.family: disclosure.theme.fontFamily
                    font.variableAxes: disclosure.theme.fontAxes(Font.Bold)
                    font.pixelSize: disclosure.theme.typeScale.body
                    font.weight: Font.Bold
                }
                Text {
                    objectName: "disclosureSummary"
                    visible: text !== ""
                    text: disclosure.summary
                    textFormat: Text.PlainText
                    color: disclosure.theme.secondary
                    font.family: disclosure.theme.fontFamily
                    font.variableAxes: disclosure.theme.fontAxes(Font.Normal)
                    font.pixelSize: disclosure.theme.typeScale.control
                }
                ShellGlyph {
                    objectName: "disclosureChevron"
                    theme: disclosure.theme
                    tone: disclosure.theme.secondary
                    source: Fluent.urlFor("next")
                    Layout.preferredWidth: 20
                    Layout.preferredHeight: 20
                    // Points right while closed, down while open.
                    rotation: 90 * (motion.spatial ? disclosure.reveal : disclosure.expanded ? 1 : 0)
                }
            }
        }
    }

    Item {
        id: bodyClip
        objectName: "disclosureBody"
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: headerButton.bottom
        height: (body.implicitHeight + disclosure.padding) * disclosure.shown
        visible: disclosure.reveal > 0
        // A closed or closing body takes neither pointer nor keyboard.
        enabled: disclosure.expanded
        clip: disclosure.shown < 1
        function containsFocus() {
            const window = disclosure.Window.window;
            for (let item = window ? window.activeFocusItem : null; item; item = item.parent)
                if (item === bodyClip) return true;
            return false;
        }
        ColumnLayout {
            id: body
            x: disclosure.padding
            width: parent.width - 2 * disclosure.padding
            spacing: disclosure.spacing
            opacity: motion.fade ? disclosure.effectProgress : 1
            transform: [
                Scale {
                    origin.x: body.width / 2
                    origin.y: 0
                    xScale: motion.spatial ? disclosure.collapsedScale + (1 - disclosure.collapsedScale) * disclosure.reveal : 1
                    yScale: xScale
                },
                Translate { y: motion.spatial ? -(1 - disclosure.reveal) * disclosure.slide : 0 }
            ]
        }
    }
}
