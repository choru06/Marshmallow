import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "MallowDialogGeometry.js" as Geometry

Dialog {
    id: control
    required property var theme
    property string message
    property string confirmationText: qsTr("확인")
    property string cancelText: qsTr("취소")
    // Action sheets can share the same modal motion with only a close button.
    property bool confirmationVisible: true
    // Input dialogs may keep the action visible while draft input is invalid.
    property bool confirmationEnabled: true
    // Qt owns modal lifetime, escape/accept/reject and focus restoration.
    // The shared controller owns the painted pose. No deferred data action.
    property bool presentationRequested: false
    readonly property bool presentationRunning: dialogMotion.running
    readonly property real presentationScale: dialogMotion.scale
    readonly property real presentationY: dialogMotion.y
    MallowPageMotion {
        id: dialogMotion
        theme: control.theme
        active: control.presentationRequested
        // Reduced motion uses immediate native popup lifecycle (0ms).
        allowReducedFade: false
    }
    x: parent ? Math.round((parent.width - width) / 2) + dialogMotion.x : 0
    y: parent ? Math.round((parent.height - height) / 2) + dialogMotion.y : 0
    scale: dialogMotion.scale
    opacity: presentationRequested || dialogMotion.running ? dialogMotion.opacity : 0
    transformOrigin: Popup.Center
    onAboutToShow: presentationRequested = true
    onAboutToHide: presentationRequested = false
    // Keep the actual popup alive while the common controller paints the
    // transition; Qt retains modal input ownership until the exit finishes.
    enter: Transition {
        PauseAnimation { duration: Math.max(dialogMotion.enterMs, dialogMotion.plannedDuration) }
    }
    exit: Transition {
        PauseAnimation { duration: Math.max(dialogMotion.exitMs, dialogMotion.plannedDuration) }
    }
    modal: true
    focus: true
    closePolicy: presentationRequested ? Popup.CloseOnEscape : Popup.NoAutoClose
    padding: 16
    standardButtons: Dialog.NoButton
    background: MallowMaterialSurface {
        theme: control.theme
        material: control.theme.panelMaterial || "milk"
        effectOpacity: control.theme.panelFxOpacity || 0
        backdrop: ApplicationWindow.window ? ApplicationWindow.window.background : null
        allowLocalBlur: true
        color: control.theme.window
        radius: Math.min(control.theme.radius, width / 2, height / 2)
        border.width: 1
        border.color: control.theme.tint
    }
    header: MallowLabel {
        theme: control.theme
        text: control.title
        heading: true
        padding: 16
        // Paths, IDs and localized words must remain readable even if they
        // cannot break at a conventional whitespace boundary.
        wrapMode: Text.WrapAtWordBoundaryOrAnywhere
    }
    // Default message-only dialogs can receive a long path, warning or
    // translated paragraph. Reserve the actual action/header height before
    // sizing the body. Custom contentItem callers keep their own layout.
    contentItem: ScrollView {
        id: messageView
        objectName: "mallowDialogMessageView"
        readonly property real bodyBudget: control.parent
            ? Geometry.bodyBudget(control.parent.height, control.implicitHeaderHeight,
                control.implicitFooterHeight, control.padding, control.spacing, 16)
            : messageLabel.implicitHeight
        implicitWidth: 240
        implicitHeight: Math.min(messageLabel.implicitHeight, bodyBudget)
        // Measure wrapped text from the dialog width, independent of the
        // scroll view's content measurement and scrollbar visibility.
        readonly property real readingWidth: Math.max(0, control.availableWidth - leftPadding - rightPadding)
        contentWidth: readingWidth
        contentHeight: messageLabel.implicitHeight
        clip: true
        rightPadding: Math.max(8, messageScrollBar.implicitWidth)
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
        ScrollBar.vertical: ScrollBar {
            id: messageScrollBar
            policy: ScrollBar.AsNeeded
        }
        focusPolicy: contentHeight > availableHeight + 1 ? Qt.StrongFocus : Qt.NoFocus
        Accessible.name: qsTr("확인 내용")
        function stopReadingMovement() {
            if (contentItem && typeof contentItem.cancelFlick === "function")
                contentItem.cancelFlick();
        }
        function resetReadingPosition() {
            stopReadingMovement();
            if (contentItem && typeof contentItem.contentY === "number")
                contentItem.contentY = contentItem.originY;
        }
        Connections {
            target: control
            function onAboutToShow() { messageView.resetReadingPosition(); }
            function onAboutToHide() { messageView.stopReadingMovement(); }
        }
        Keys.onPressed: event => {
            if (event.modifiers !== Qt.NoModifier || !control.presentationRequested
                    || !contentItem || contentHeight <= availableHeight + 1) {
                event.accepted = false;
                return;
            }
            const commands = {};
            commands[Qt.Key_Home] = "home";
            commands[Qt.Key_End] = "end";
            commands[Qt.Key_Up] = "up";
            commands[Qt.Key_Down] = "down";
            commands[Qt.Key_PageUp] = "pageUp";
            commands[Qt.Key_PageDown] = "pageDown";
            const command = commands[event.key];
            if (!command) { event.accepted = false; return; }
            contentItem.cancelFlick();
            contentItem.contentY = Geometry.scrollTarget(contentItem.originY,
                contentHeight, availableHeight, contentItem.contentY, command);
            event.accepted = true;
        }
        MallowLabel {
            id: messageLabel
            objectName: "mallowDialogMessage"
            width: messageView.readingWidth
            theme: control.theme
            text: control.message
            wrapMode: Text.WrapAtWordBoundaryOrAnywhere
        }
    }
    Binding {
        target: control.contentItem
        property: "enabled"
        value: control.presentationRequested
        when: control.contentItem !== null
    }
    footer: Item {
        enabled: control.presentationRequested
        implicitHeight: actions.implicitHeight + 24
        GridLayout {
            id: actions
            anchors.fill: parent
            anchors.margins: 12
            columnSpacing: 8
            rowSpacing: 8
            // Use intrinsic button widths, not their assigned layout widths.
            // Reflow in place so text scaling and resizing preserve focus.
            columns: control.confirmationVisible
                && width >= cancelButton.implicitWidth + confirmButton.implicitWidth + columnSpacing
                ? 2 : 1
            MallowButton {
                id: cancelButton
                objectName: "cancelButton"
                theme: control.theme
                text: control.cancelText
                Layout.fillWidth: true
                onClicked: control.reject()
            }
            MallowButton {
                id: confirmButton
                objectName: control.confirmationVisible ? "confirmButton" : ""
                visible: control.confirmationVisible
                enabled: control.confirmationVisible && control.confirmationEnabled
                theme: control.theme
                text: control.confirmationText
                primary: true
                Layout.fillWidth: true
                onClicked: control.accept()
            }
        }
    }
    function focusOwnedByDialog() {
        const body = control.contentItem;
        const window = body ? body.Window.window : null;
        return Geometry.focusWithin(window ? window.activeFocusItem : null,
            [body, control.header, control.footer]);
    }
    // Safe default on entrance. The end of the paint transition is not a
    // second navigation event: preserve a Tab, click or editor focus that
    // occurred while the sheet was opening. Fall back only if none survived.
    onOpened: if (presentationRequested && !focusOwnedByDialog()) cancelButton.forceActiveFocus()
    onVisibleChanged: if (visible && presentationRequested) cancelButton.forceActiveFocus()
}
