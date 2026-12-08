// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "design.js" as Design

ComboBox {
    id: choice
    required property var theme
    property string label: ""
    property real popupWidth: width
    property real popupMaximumHeight: 280
    Layout.fillWidth: true
    implicitHeight: Design.touchTarget + Design.spacing[0]
    implicitWidth: 160
    leftPadding: mirrored ? Design.spacing[5] + Design.spacing[0] : Design.spacing[2]
    rightPadding: mirrored ? Design.spacing[2] : Design.spacing[5] + Design.spacing[0]
    textRole: "label"
    valueRole: "id"
    Accessible.name: label
    // The chevron follows the real popup state. Keep a single retargetable
    // animation, and settle it immediately when the accessibility policy changes.
    property bool motionReady: false
    property real disclosureAngle: 0
    readonly property real targetAngle: popup && popup.visible ? 180 : 0
    function syncDisclosure(immediate) {
        if (!motionReady) return;
        disclosureClock.stop();
        const duration = motion.duration("press");
        if (immediate || !motion.spatial || !visible || !enabled || !duration) {
            disclosureAngle = targetAngle;
        } else if (disclosureAngle !== targetAngle) {
            disclosureClock.duration = duration;
            disclosureClock.to = targetAngle;
            disclosureClock.start();
        }
    }
    Component.onCompleted: { motionReady = true; syncDisclosure(true); }
    onTargetAngleChanged: syncDisclosure(false)
    onVisibleChanged: if (!visible) syncDisclosure(true)
    onEnabledChanged: if (!enabled) syncDisclosure(true)
    MotionStyle {
        id: motion
        theme: choice.theme
        channel: "controls"
        onSignatureChanged: choice.syncDisclosure(true)
    }
    NumberAnimation {
        id: disclosureClock
        target: choice; property: "disclosureAngle"
        easing.type: Easing.OutCubic
    }
    contentItem: Text {
        text: choice.displayText
        textFormat: Text.PlainText
        elide: choice.mirrored ? Text.ElideLeft : Text.ElideRight
        horizontalAlignment: choice.mirrored ? Text.AlignRight : Text.AlignLeft
        verticalAlignment: Text.AlignVCenter
        color: choice.theme.ink
        font.family: choice.theme.fontFamily
        font.variableAxes: choice.theme.fontAxes(Font.Normal)
        font.pixelSize: choice.theme.typeScale.control
    }
    indicator: Text {
        objectName: "toolChoiceChevron"
        x: choice.mirrored ? Design.spacing[2] : choice.width - width - Design.spacing[2]
        anchors.verticalCenter: parent.verticalCenter
        text: "⌄"
        rotation: choice.disclosureAngle
        color: choice.theme.berry
        font.family: choice.theme.fontFamily
        font.pixelSize: 22
        Accessible.ignored: true
    }
    background: ToolWell {
        theme: choice.theme
        focused: choice.activeFocus || choice.popup.visible
        available: choice.enabled
        pressed: choice.down
        recessed: false
    }
    delegate: ItemDelegate {
        id: option
        required property var modelData
        required property int index
        width: ListView.view ? ListView.view.width : choice.width
        height: Design.touchTarget + Design.spacing[0]
        highlighted: choice.highlightedIndex === index
        text: modelData.label
        Accessible.name: text
        Accessible.selected: choice.currentIndex === index
        contentItem: Text {
            text: option.text
            textFormat: Text.PlainText
            color: choice.theme.ink
            elide: choice.mirrored ? Text.ElideLeft : Text.ElideRight
            leftPadding: choice.mirrored ? Design.spacing[5] : 0
            rightPadding: choice.mirrored ? 0 : Design.spacing[5]
            horizontalAlignment: choice.mirrored ? Text.AlignRight : Text.AlignLeft
            verticalAlignment: Text.AlignVCenter
            font.family: choice.theme.fontFamily
            font.variableAxes: choice.theme.fontAxes(Font.Normal)
            font.pixelSize: choice.theme.typeScale.control
        }
        Rectangle {
            objectName: "toolChoiceSelectionStamp"
            visible: choice.currentIndex === option.index
            x: choice.mirrored ? Design.spacing[2] : parent.width - width - Design.spacing[2]
            anchors.verticalCenter: parent.verticalCenter
            width: 24
            height: 24
            radius: 12
            color: "transparent"
            border.width: choice.theme.highContrast === true ? 2 : 1
            border.color: choice.theme.berry
            enabled: false
            Accessible.ignored: true
            Text {
                anchors.centerIn: parent
                text: "✓"
                color: choice.theme.berry
                font.family: choice.theme.fontFamily
                font.pixelSize: choice.theme.typeScale.control
                Accessible.ignored: true
            }
        }
        background: Rectangle {
            radius: Math.min(12, height / 2, width / 2)
            color: option.highlighted ? choice.theme.tint : choice.theme.paper
            // Highlight is prospective; the separate stamp is the committed
            // value. Never interpolate semantic focus/contrast between rows.
            border.width: option.highlighted ? 2 : 0
            border.color: choice.theme.berry
        }
    }
    popup: Popup {
        y: choice.height + Design.spacing[0]
        x: choice.mirrored ? 0 : Math.min(0, choice.width - width)
        width: choice.popupWidth
        padding: Design.spacing[0]
        implicitHeight: Math.min(contentItem.implicitHeight + 2 * padding, choice.popupMaximumHeight,
                                 choice.Window.window ? Math.max(choice.implicitHeight, choice.Window.window.height - Design.spacing[3]) : choice.popupMaximumHeight)
        contentItem: ListView {
            clip: true
            implicitHeight: contentHeight
            model: choice.popup.visible ? choice.delegateModel : null
            currentIndex: choice.highlightedIndex
            boundsBehavior: Flickable.StopAtBounds
            ScrollIndicator.vertical: ScrollIndicator {}
        }
        background: Rectangle {
            radius: Math.max(0, Math.min(choice.theme.radius ?? Design.radius, width / 2, height / 2))
            color: choice.theme.paper
            border.width: choice.theme.highContrast === true ? 2 : 1
            border.color: choice.theme.highContrast === true ? choice.theme.berry : choice.theme.stroke
        }
    }
}
