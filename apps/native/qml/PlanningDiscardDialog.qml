import QtQuick
import QtQuick.Controls
import Marshmallow.Kit 1.0

// The actual edit popup remains open. Closing the window is an additional
// destructive operation, not an implicit click on the editor's Cancel.
MallowConfirmDialog {
    id: guard
    required property var ownerWindow
    required property var editor
    property bool closeApproved: false
    property var priorFocus: null
    width: Math.min(ownerWindow.width - 24, 440)
    title: qsTr("저장하지 않은 변경")
    message: qsTr("앱을 닫으면 편집 중인 내용이 사라집니다.")
    confirmationText: qsTr("저장하지 않고 닫기")
    cancelText: qsTr("편집 계속")
    objectName: "planningDiscardDraftDialog"

    function closeDecision(approved, composing, dirty, confirming) {
        if (approved) return "close"
        if (composing || confirming) return "wait"
        return dirty ? "confirm" : "close"
    }

    function intercept(event) {
        const decision = closeDecision(closeApproved, editor.visible && editor.composing,
            editor.visible && editor.dirty, visible)
        if (decision === "close") {
            closeApproved = false
            return
        }
        event.accepted = false
        if (decision === "confirm") {
            priorFocus = ownerWindow.activeFocusItem
            open()
        }
    }
    onAccepted: closeApproved = true
    onClosed: {
        const item = priorFocus
        priorFocus = null
        if (closeApproved) Qt.callLater(ownerWindow.close)
        else if (editor.visible) Qt.callLater(() => {
            if (!editor.visible || guard.visible) return
            if (item && item.visible && item.enabled) item.forceActiveFocus()
            else editor.focusEditor()
        })
    }
}
