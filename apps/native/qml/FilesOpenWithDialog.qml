// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

MallowConfirmDialog {
    id: dialog
    objectName: "filesOpenWithDialog"
    required property var host
    required property string selectedPath
    property string selectedId: ""
    property bool invalidated: false
    readonly property var info: host.openWithInfo
    readonly property var apps: info.state === "ready" ? info.apps : []
    readonly property bool current: !!info.state && selectedPath.length > 0 && info.path === selectedPath
    readonly property var duplicateNames: {
        const seen = new Set()
        const duplicates = new Set()
        for (const app of apps) {
            if (seen.has(app.name)) duplicates.add(app.name)
            seen.add(app.name)
        }
        return duplicates
    }
    title: qsTr("다른 앱으로 열기")
    confirmationText: qsTr("이번만 열기")
    confirmationEnabled: current && !invalidated && !host.openWithPending && selectedId.length > 0
        && apps.some(app => app.id === selectedId)
    // Keep the footer outside the moving content, even on narrow displays.
    width: parent ? Math.max(0, Math.min(theme.target * 10, parent.width - 2 * theme.spacing[1])) : 0
    height: parent ? Math.max(0, Math.min(parent.height - 2 * theme.spacing[1],
        implicitHeaderHeight + implicitFooterHeight + topPadding + bottomPadding
            + 2 * spacing + Math.max(theme.target * 3, body.implicitHeight))) : 0

    // Closing clears the host snapshot. Don't write it back from inside the
    // binding that observed it; latch an invalidation even if selection returns.
    onCurrentChanged: if (!current && presentationRequested) {
        invalidated = true
        Qt.callLater(() => { if (invalidated && presentationRequested) close() })
    }
    onAccepted: if (confirmationEnabled) host.confirmOpenWith(selectedPath, selectedId)
    onClosed: {
        selectedId = ""
        invalidated = false
        host.cancelOpenWith()
        viewport.cancelFlick()
        viewport.contentY = viewport.originY
    }

    contentItem: Flickable {
        id: viewport
        objectName: "filesOpenWithViewport"
        clip: true
        contentWidth: width
        contentHeight: body.implicitHeight
        boundsBehavior: Flickable.StopAtBounds
        flickableDirection: Flickable.VerticalFlick
        ScrollBar.vertical: ScrollBar { id: bar }
        // A shorter viewport can hide the focused app's identifier even if
        // the row did not resize. Resolve focus after layout, not from an
        // earlier snapshot: it may already be on Cancel or another app.
        function revealFocused() {
            const window = viewport.Window.window
            const item = window ? window.activeFocusItem : null
            if (item && item.parent === body) reveal(item)
        }
        onHeightChanged: if (dialog.presentationRequested) Qt.callLater(revealFocused)
        function reveal(item) {
            if (!item || !item.activeFocus || !dialog.presentationRequested) return
            const top = item.mapToItem(body, 0, 0).y
            cancelFlick()
            if (top < contentY || item.height > height) contentY = top
            else if (top + item.height > contentY + height) contentY = top + item.height - height
        }

        ColumnLayout {
            id: body
            width: Math.max(0, viewport.width - Math.max(dialog.theme.spacing[1], bar.implicitWidth))
            spacing: dialog.theme.spacing[1]
            MallowLabel {
                objectName: "filesOpenWithFile"
                theme: dialog.theme
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                text: (dialog.info.path || "").split("/").pop()
                textFormat: Text.PlainText
                wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                font.bold: true
            }
            MallowLabel {
                objectName: "filesOpenWithStatus"
                theme: dialog.theme
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                text: dialog.info.message || (dialog.info.state === "loading"
                    ? qsTr("이 파일을 열 수 있는 앱을 찾는 중…")
                    : dialog.apps.length ? qsTr("기본 앱은 바뀌지 않습니다.")
                    : qsTr("이 파일을 열 수 있는 앱을 찾지 못했습니다."))
                color: dialog.theme.muted
                wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                Accessible.role: dialog.info.state === "error" ? Accessible.AlertMessage : Accessible.StaticText
            }
            Repeater {
                model: dialog.apps
                delegate: MallowButton {
                    id: appButton
                    required property var modelData
                    required property int index
                    readonly property bool showId: dialog.duplicateNames.has(modelData.name)
                    objectName: "filesOpenWithApp" + index
                    theme: dialog.theme
                    Layout.fillWidth: true
                    text: modelData.name
                    checked: dialog.selectedId === modelData.id
                    Accessible.name: showId ? text + " · " + modelData.id : text
                    Accessible.role: Accessible.RadioButton
                    Accessible.checkable: true
                    Accessible.checked: checked
                    onClicked: dialog.selectedId = modelData.id
                    onActiveFocusChanged: if (activeFocus) viewport.reveal(appButton)
                    onHeightChanged: if (activeFocus) Qt.callLater(viewport.revealFocused)
                    onYChanged: if (activeFocus) Qt.callLater(viewport.revealFocused)
                    contentItem: RowLayout {
                        spacing: dialog.theme.spacing[1]
                        transform: Translate { y: appButton.paintedY }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: dialog.theme.spacing[0]
                            MallowLabel {
                                theme: dialog.theme
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                text: appButton.text
                                color: appButton.contentInk
                                wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                            }
                            MallowLabel {
                                objectName: "filesOpenWithId" + appButton.index
                                theme: dialog.theme
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                visible: appButton.showId
                                text: appButton.modelData.id
                                font.pixelSize: dialog.theme.caption
                                color: appButton.secondaryContentInk
                                wrapMode: Text.WrapAnywhere
                            }
                        }
                        MallowLabel {
                            theme: dialog.theme
                            text: "✓"
                            opacity: appButton.checked ? 1 : 0
                            color: appButton.contentInk
                            Accessible.ignored: true
                        }
                    }
                }
            }
        }
    }
}
