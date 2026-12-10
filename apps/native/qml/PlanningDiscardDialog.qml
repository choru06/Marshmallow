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
    property var closeSnapshot: null
    property var priorFocus: null
    width: Math.min(ownerWindow.width - 24, 440)
    title: qsTr("저장하지 않은 변경")
    message: approvalCurrent() ? qsTr("앱을 닫으면 편집 중인 내용이 사라집니다.")
        : qsTr("편집 상태가 변경되었습니다. 편집을 계속한 뒤 다시 확인하세요.")
    confirmationEnabled: approvalCurrent()
    confirmationText: qsTr("저장하지 않고 닫기")
    cancelText: qsTr("편집 계속")
    objectName: "planningDiscardDraftDialog"

    function closeDecision(approved, composing, dirty, confirming) {
        if (composing || confirming) return "wait"
        if (approved) return "close"
        return dirty ? "confirm" : "close"
    }

    function captureApproval() {
        return {generation: editor.draftGeneration, revision: editor.revision,
            draft: editor.currentDraft}
    }

    function approvalCurrent() {
        return closeSnapshot !== null && editor.visible && editor.dirty && !editor.composing
            && closeSnapshot.generation === editor.draftGeneration
            && closeSnapshot.revision === editor.revision
            && closeSnapshot.draft === editor.currentDraft
    }

    function intercept(event) {
        const approved = closeApproved && approvalCurrent()
        if (!approved) closeApproved = false
        const decision = closeDecision(approved, editor.visible && editor.composing,
            editor.visible && editor.dirty, visible)
        if (decision === "close") {
            closeApproved = false
            closeSnapshot = null
            return
        }
        event.accepted = false
        if (decision === "confirm") {
            priorFocus = ownerWindow.activeFocusItem
            closeSnapshot = captureApproval()
            open()
        }
    }

    function finishClose() {
        const snapshot = closeSnapshot
        const item = priorFocus
        priorFocus = null
        // The exit animation and callLater are an ownership boundary. A new
        // confirmation (even for the same text) must not inherit this callback.
        Qt.callLater(() => {
            if (guard.visible || guard.closeSnapshot !== snapshot) return
            if (guard.closeApproved && guard.approvalCurrent() && ownerWindow.visible) {
                ownerWindow.close()
                return
            }
            guard.closeApproved = false
            guard.closeSnapshot = null
            if (!snapshot || !ownerWindow.visible || !editor.visible
                    || editor.draftGeneration !== snapshot.generation) return
            if (item && item.visible && item.enabled) item.forceActiveFocus()
            else editor.focusEditor()
        })
    }

    onAccepted: closeApproved = approvalCurrent()
    onRejected: closeApproved = false
    onClosed: finishClose()
}
