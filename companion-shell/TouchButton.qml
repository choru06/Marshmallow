import QtQuick
import "ThemeCatalog.js" as Catalog
import QtQuick.Controls
import "SemanticKeys.js" as SemanticKeys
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
    // Concentric control radius: crisp 8..12px inside 14..20px cards. A caller
    // may set `curve` directly or ask for a full capsule with `circular`.
    property bool circular: false
    property int curve: circular ? Math.round(height / 2)
        : Catalog.roleRadius(theme,"control",Math.min(12, Math.max(8, Math.round((theme.surfaceRoundness ?? theme.radius ?? 16) - 4))))
    // Calm frosted pastel face so a normal button never disappears into its card.
    readonly property color frostedFill: {
        const c = theme.card;
        const w = theme.isDark ? 0.07 : 0.55;
        return Qt.rgba(c.r + (1 - c.r) * w, c.g + (1 - c.g) * w, c.b + (1 - c.b) * w, 1);
    }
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
    // High contrast is a presentation boundary, not an animated dim.
    // Keep opacity a binding so callers may still supply their own opacity.
    readonly property bool contrastMode: theme.highContrast === true
    readonly property bool contrastUnavailable: contrastMode && !enabled
    readonly property real availabilityTarget: enabled || contrastMode ? 1 : 0.48
    readonly property bool availabilityFade: visible && animateAvailability && dimMotion.enabled && !contrastMode
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    property real availabilityAmount: availabilityTarget
    property bool availabilityReady: false
    opacity: contrastMode ? 1 : availabilityAmount
    function syncAvailability(immediate) {
        if (!availabilityReady) return;
        availabilityMotion.stop();
        if (immediate || !availabilityFade || !availabilityMotion.duration
                || Math.abs(availabilityAmount - availabilityTarget) < 0.000001) {
            availabilityAmount = availabilityTarget;
        } else {
            availabilityMotion.to = availabilityTarget;
            availabilityMotion.start();
        }
    }
    onAvailabilityTargetChanged: syncAvailability(false)
    onAvailabilityFadeChanged: syncAvailability(true)
    Component.onCompleted: { availabilityReady = true; syncAvailability(true); }
    NumberAnimation {
        id: availabilityMotion
        target: control; property: "availabilityAmount"
        duration: dimMotion.duration("fade")
        easing.type: Easing.OutCubic
    }
    MotionStyle {
        id: dimMotion
        theme: control.theme
        channel: "controls"
        onSignatureChanged: control.syncAvailability(true)
    }
    z: (pressed || down || buttonSurface.pullActive) ? 20 : 0

    // Return and keypad Enter activate the focused button, like Space. A held
    // key repeats nothing; a page's own Keys.onReturnPressed still wins.
    function handleActivationKey(event) {
        return SemanticKeys.buttonPress(event, control.enabled, () => control.click());
    }
    Keys.onPressed: event => control.handleActivationKey(event)
    Keys.onReleased: event => SemanticKeys.buttonRelease(event)

    background: PressSurface {
        id: buttonSurface
        theme: control.theme
        pressed: control.enabled && (control.pressed || control.down)
        hovered: control.enabled && control.hovered
        selected: control.accent
        strong: control.strong && !control.contrastUnavailable
        keyboardFocus: control.visualFocus
        filled: control.filled
        raised: control.raised && !control.contrastUnavailable
        baseColor: control.contrastUnavailable ? control.theme.card
                 : control.strong ? control.theme.berry : control.plain ? "transparent"
                 : control.filled ? control.frostedFill : control.theme.paper
        // A thinner outline and no raised/accent-action face distinguish an
        // unavailable action without dimming its label. Selection stays intact.
        border.width: control.contrastUnavailable ? 1 : control.contrastMode ? 2 : 0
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
                color: !control.contrastUnavailable && !control.strong && control.plain && !control.accent && !control.pressed && !control.down && !control.visualFocus ? control.theme.secondary
                     : buttonSurface.foreground
            }
        }
    }
}
