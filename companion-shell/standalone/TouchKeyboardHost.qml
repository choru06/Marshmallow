// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Wayland
import ".." as Shell
import "PolkitLogic.js" as Placement

// 화면 자판 for ordinary apps. shell.qml loads this only in the standalone
// session and only while the setting is not "끄기". Whether the keyboard is
// really on is decided here (TouchKeyboardControl): always with "항상 켜기",
// and with "자동" only while the compositor reports a touch screen
// (CompositorInputState). While it is off there is no helper and no window.
//
// The keys are typed by the daemon's virtual-keyboard helper
// (TouchKeyboardState); until that helper is ready there is no button and
// nothing can be shown.
//
// Two layer surfaces on the output in use, neither of which ever takes
// keyboard focus, or the keyboard would type into itself:
// - the keyboard along the bottom edge, above fullscreen windows. While it is
//   shown its exclusive zone makes maximized and snapped windows end above it,
//   and the compositor moves floating windows by the surface's namespace.
// - a small button in a bottom corner that opens it. With "자동" it shows
//   only while the user is using touch.
Scope {
    id: host
    // Bound by shell.qml after loading; nothing is drawn before it arrives.
    property var theme: null
    // The output in use. An open keyboard stays where it was opened.
    property string outputName: ""
    property alias sessionAllowed: keys.sessionAllowed
    property alias focusContext: keys.focusContext
    readonly property alias keyboard: keys
    readonly property alias control: presence
    readonly property alias input: reported
    property var targetScreen: null

    // show, hide or toggle from the shell's IPC handler.
    function request(action) { return presence.request(action); }

    function place(keepCurrent) {
        const next = Placement.screenFor(Quickshell.screens, host.outputName,
                                         keepCurrent ? host.targetScreen : null);
        if (next !== host.targetScreen) host.targetScreen = next;
    }
    onOutputNameChanged: if (!keys.shown) place(false)
    Component.onCompleted: place(false)
    Connections {
        target: Quickshell
        function onScreensChanged() { host.place(keys.shown); }
    }

    // Tablet mode, touch screen, pointing device and text-field focus, as
    // the Marshmallow compositor reports them. Elsewhere it stays unavailable.
    CompositorInputState {
        id: reported
        wanted: presence.needsInput
    }
    TouchKeyboardState {
        id: keys
        wanted: presence.active
        // Closed again: the button follows the output in use.
        onShownChanged: if (!shown) host.place(false)
    }
    TouchKeyboardControl {
        id: presence
        keyboard: keys
        inputFacts: reported.facts
        mode: host.theme ? host.theme.touchKeyboardMode : "off"
        autoShow: !!host.theme && host.theme.touchKeyboardAutoShow === true
    }

    Loader {
        active: host.theme !== null && presence.active
        sourceComponent: PanelWindow {
            id: window
            screen: host.targetScreen
            visible: (keys.presented || sheet.settling) && host.targetScreen !== null
            anchors { left: true; right: true; bottom: true }
            // Short landscape screens scroll the keys instead of covering the app.
            implicitHeight: Math.min(sheet.implicitHeight, Math.max(120,
                Math.round((host.targetScreen ? host.targetScreen.height : 480) * 0.6)))
            color: "transparent"
            exclusionMode: ExclusionMode.Normal
            exclusiveZone: keys.presented ? window.implicitHeight : 0
            // A closing keyboard passes taps through to the app.
            mask: Region {
                width: keys.presented ? window.width : 0
                height: keys.presented ? window.height : 0
            }
            WlrLayershell.namespace: "marshmallow-touch-keyboard"
            WlrLayershell.layer: WlrLayer.Overlay
            WlrLayershell.keyboardFocus: WlrKeyboardFocus.None

            TouchKeyboardSheet {
                id: sheet
                anchors.fill: parent
                theme: host.theme
                keyboard: keys
                widthHint: host.targetScreen ? host.targetScreen.width : 0
            }
        }
    }

    Loader {
        active: host.theme !== null && presence.active
        sourceComponent: PanelWindow {
            id: launcher
            readonly property bool leftHanded: host.theme.reachHand === "left"
            screen: host.targetScreen
            visible: presence.buttonVisible && host.targetScreen !== null
            anchors { bottom: true; left: launcher.leftHanded; right: !launcher.leftHanded }
            margins.bottom: 12
            margins.left: 12
            margins.right: 12
            implicitWidth: opener.width
            implicitHeight: opener.height
            color: "transparent"
            exclusionMode: ExclusionMode.Ignore
            // Below fullscreen windows; "dock" keeps it through Show Desktop.
            WlrLayershell.namespace: "dock"
            WlrLayershell.layer: WlrLayer.Top
            WlrLayershell.keyboardFocus: WlrKeyboardFocus.None

            Shell.TouchButton {
                id: opener
                objectName: "touchKeyboardOpen"
                theme: host.theme
                symbol: "keyboard"
                label: "화면 자판 열기"
                width: 52
                height: 52
                circular: true
                focusPolicy: Qt.NoFocus
                onClicked: keys.show()
            }
        }
    }
}
