// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls as QQC
import "design.js" as Design
import "icons/Fluent.js" as Fluent
import "MediaPrivacyLogic.js" as Logic

// The top-bar chip that is up while a microphone, camera or screen share is
// in use. Tap, Enter or Space opens a short list ("카메라 · 앱 이름"). It only
// tells: nothing is stopped or revoked from here.
FocusScope {
    id: indicator
    required property var theme
    // MediaPrivacyLogic.entries rows.
    property var entries: []
    // Shown under the list when camera or screen sharing cannot be observed.
    property string unknownNote: ""
    // Where the 32px pill sits inside the 48px touch target, to line up with the status chip.
    property real pillY: 8
    property bool expanded: false
    readonly property bool shown: entries.length > 0
    readonly property var inUse: Logic.kinds(entries)
    readonly property bool motionAllowed: theme.motionEnabled === true && theme.reducedMotion !== true
    readonly property real listWidth: 248
    // True only during the short arrival pulse.
    readonly property bool pulsing: arrival.running
    implicitWidth: expanded ? Math.max(chip.width, listWidth) : chip.width
    implicitHeight: expanded ? list.y + list.height : chip.height
    visible: shown

    onShownChanged: {
        if (!shown) expanded = false;
        else if (motionAllowed) arrival.restart();
    }
    // A newly used kind draws the eye once. Reduced motion keeps it still.
    onInUseChanged: if (shown && motionAllowed) arrival.restart()
    onMotionAllowedChanged: if (!motionAllowed) { arrival.stop(); pill.scale = 1; }

    function toggle() {
        expanded = shown && !expanded;
        if (!expanded) chip.forceActiveFocus(Qt.OtherFocusReason);
    }
    function close() {
        if (!expanded) return;
        expanded = false;
        chip.forceActiveFocus(Qt.OtherFocusReason);
    }

    QQC.AbstractButton {
        id: chip
        objectName: "privacyIndicatorChip"
        x: indicator.width - width
        width: Math.max(Design.touchTarget, glyphs.implicitWidth + 24)
        height: Design.touchTarget
        focus: true
        focusPolicy: Qt.StrongFocus
        hoverEnabled: true
        text: Logic.chipName(indicator.entries, indicator.expanded)
        Accessible.role: Accessible.Button
        Accessible.name: text
        onClicked: indicator.toggle()
        Keys.onReturnPressed: event => { event.accepted = true; if (!event.isAutoRepeat) indicator.toggle(); }
        Keys.onEnterPressed: event => { event.accepted = true; if (!event.isAutoRepeat) indicator.toggle(); }
        Keys.onEscapePressed: event => { event.accepted = indicator.expanded; indicator.close(); }
        Keys.onDownPressed: event => {
            event.accepted = indicator.expanded && rows.count > 0;
            if (event.accepted) rows.itemAt(0).forceActiveFocus(Qt.TabFocusReason);
        }
        contentItem: null
        background: Rectangle {
            id: pill
            objectName: "privacyIndicatorPill"
            y: indicator.pillY
            width: chip.width
            height: 32
            radius: height / 2
            antialiasing: true
            color: chip.down ? indicator.theme.pressed : chip.hovered ? indicator.theme.hover : indicator.theme.card
            border.width: chip.visualFocus ? (indicator.theme.highContrast === true ? 3 : 2) : 1
            border.color: chip.visualFocus || indicator.theme.highContrast === true ? indicator.theme.ink : indicator.theme.berry
            Row {
                id: glyphs
                anchors.centerIn: parent
                spacing: 6
                Repeater {
                    model: [["microphone", "microphone"], ["camera", "camera"], ["screen", "display"]]
                    delegate: ShellGlyph {
                        required property var modelData
                        objectName: "privacyGlyph-" + modelData[0]
                        visible: indicator.inUse[modelData[0]] === true
                        theme: indicator.theme
                        tone: indicator.theme.berry
                        source: Fluent.urlFor(modelData[1])
                        width: 18
                        height: 18
                    }
                }
            }
            SequentialAnimation {
                id: arrival
                loops: 2
                NumberAnimation { target: pill; property: "scale"; to: 1.08; duration: indicator.theme.duration ? indicator.theme.duration(180) : 180; easing.type: Easing.OutCubic }
                NumberAnimation { target: pill; property: "scale"; to: 1; duration: indicator.theme.duration ? indicator.theme.duration(320) : 320; easing.type: Easing.OutBack }
            }
        }
    }

    Rectangle {
        id: list
        objectName: "privacyIndicatorList"
        visible: indicator.expanded
        x: indicator.width - width
        y: chip.height + 4
        width: indicator.listWidth
        height: column.implicitHeight + 16
        radius: Design.radius
        color: indicator.theme.card
        border.width: indicator.theme.highContrast === true ? 2 : 1
        border.color: indicator.theme.highContrast === true ? indicator.theme.ink : Qt.rgba(0, 0, 0, 0.12)
        Accessible.role: Accessible.List
        Accessible.name: "사용 중인 앱"
        Column {
            id: column
            x: 8
            y: 8
            width: parent.width - 16
            Repeater {
                id: rows
                model: indicator.expanded ? indicator.entries : []
                delegate: FocusScope {
                    id: row
                    required property var modelData
                    required property int index
                    objectName: "privacyRow-" + modelData.kind
                    width: column.width
                    height: Design.touchTarget
                    activeFocusOnTab: true
                    Accessible.role: Accessible.ListItem
                    Accessible.name: modelData.text
                    Keys.onEscapePressed: indicator.close()
                    Keys.onUpPressed: (index > 0 ? rows.itemAt(index - 1) : chip).forceActiveFocus(Qt.BacktabFocusReason)
                    Keys.onDownPressed: if (index + 1 < rows.count) rows.itemAt(index + 1).forceActiveFocus(Qt.TabFocusReason)
                    Rectangle {
                        anchors.fill: parent
                        radius: Design.radius / 2
                        color: row.activeFocus ? indicator.theme.pressed : "transparent"
                        border.width: row.activeFocus ? 2 : 0
                        border.color: indicator.theme.ink
                    }
                    Row {
                        x: 12
                        anchors.verticalCenter: parent.verticalCenter
                        width: parent.width - 24
                        spacing: 10
                        ShellGlyph {
                            anchors.verticalCenter: parent.verticalCenter
                            theme: indicator.theme
                            tone: indicator.theme.berry
                            source: Fluent.urlFor(row.modelData.kind === "screen" ? "display" : row.modelData.kind)
                            width: 18
                            height: 18
                        }
                        Text {
                            anchors.verticalCenter: parent.verticalCenter
                            width: parent.width - 28
                            text: row.modelData.kindLabel + " · " + row.modelData.app
                            elide: Text.ElideRight
                            textFormat: Text.PlainText
                            color: indicator.theme.ink
                            font.family: indicator.theme.fontFamily
                            font.pixelSize: Design.typeScale.control
                            Accessible.ignored: true
                        }
                    }
                }
            }
            Text {
                objectName: "privacyUnknownNote"
                visible: indicator.unknownNote !== ""
                width: column.width
                topPadding: 4
                leftPadding: 12
                rightPadding: 12
                text: indicator.unknownNote
                wrapMode: Text.Wrap
                textFormat: Text.PlainText
                color: indicator.theme.secondary
                font.family: indicator.theme.fontFamily
                font.pixelSize: Design.typeScale.caption
                Accessible.role: Accessible.StaticText
                Accessible.name: text
            }
        }
    }
}
