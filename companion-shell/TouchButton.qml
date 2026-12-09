import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import "design.js" as Design
import "icons/Fluent.js" as Fluent

Button {
    id: control
    required property var theme
    property string symbol: ""
    property bool accent: false
    property bool filled: true
    property bool raised: false
    // Plain buttons have no resting surface, for text tabs and quiet actions.
    property bool plain: false
    property bool strong: false
    property int curve: theme.radius
    property int iconSize: 21
    property string label: text
    // Why the action is unavailable, read to assistive technology only while disabled.
    property string disabledReason: ""
    property bool animateAvailability: true

    property int baseHeight: 50
    implicitHeight: Math.max(Design.touchTarget, baseHeight)
    implicitWidth: Math.max(Design.touchTarget, contentRow.implicitWidth + 28)
    Layout.minimumWidth: Design.touchTarget
    Layout.minimumHeight: Design.touchTarget
    leftPadding: 10
    rightPadding: 10
    focusPolicy: Qt.StrongFocus
    Accessible.name: label
    Accessible.description: enabled ? "" : disabledReason
    opacity: enabled ? 1 : 0.48
    // Disabling eases the dim instead of snapping; an effect, so no overshoot.
    Behavior on opacity {
        enabled: control.animateAvailability && dimMotion.enabled
        NumberAnimation { duration: dimMotion.duration("fade"); easing.type: Easing.OutCubic }
    }
    MotionStyle {
        id: dimMotion
        theme: control.theme
        channel: "controls"
    }
    z: (pressed || down || buttonSurface.pullActive) ? 20 : 0

    // Return and keypad Enter activate the focused button, like Space. A held
    // key repeats nothing; a page's own Keys.onReturnPressed still wins.
    function handleActivationKey(event) {
        if (event.key !== Qt.Key_Return && event.key !== Qt.Key_Enter && event.key !== Qt.Key_Select) return false;
        if ((event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) return false;
        event.accepted = true;
        if (!event.isAutoRepeat && control.enabled) control.click();
        return true;
    }
    Keys.onPressed: event => control.handleActivationKey(event)
    Keys.onReleased: event => {
        if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Select)
                && (event.modifiers & ~Qt.KeypadModifier) === Qt.NoModifier) event.accepted = true;
    }

    background: PressSurface {
        id: buttonSurface
        theme: control.theme
        pressed: control.pressed || control.down
        hovered: control.hovered
        selected: control.accent
        strong: control.strong
        keyboardFocus: control.visualFocus
        filled: control.filled
        raised: control.raised
        baseColor: control.strong ? control.theme.berry : control.plain ? "transparent"
                 : control.filled ? control.theme.card : control.theme.paper
        curve: control.curve
    }
    contentItem: Item {
        transform: Translate { x: buttonSurface.contentOffsetX; y: buttonSurface.contentOffset }
        RowLayout {
            id: contentRow
            anchors.centerIn: parent
            width: Math.min(parent.width, implicitWidth)
            spacing: 8
            ShellGlyph {
                theme: control.theme
                tone: buttonSurface.foreground
                monochrome: !!Fluent.urlFor(control.symbol) || control.symbol === "notifications"
                visible: control.symbol !== ""
                source: visible ? (Fluent.urlFor(control.symbol) || Quickshell.iconPath(control.symbol, "application-x-executable")) : ""
                Layout.preferredWidth: control.iconSize
                Layout.preferredHeight: control.iconSize
            }
            Text {
                visible: control.text !== ""
                Layout.fillWidth: true
                text: control.text
                textFormat: Text.PlainText
                font.family: control.theme.fontFamily
                font.variableAxes: control.theme.fontAxes(Font.DemiBold)
                font.pixelSize: control.theme.typeScale.control
                font.weight: Font.DemiBold
                elide: Text.ElideRight
                color: !control.strong && control.plain && !control.accent && !control.pressed && !control.down && !control.visualFocus ? control.theme.secondary
                     : buttonSurface.foreground
            }
        }
    }
}
