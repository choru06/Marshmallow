// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "design.js" as Design

Rectangle {
    id: result
    required property var theme
    property bool valid: false
    property string value: ""
    property string detail: ""
    property string error: ""
    property string copyValue: value
    property string copyLabel: "계산 결과 복사"
    signal copyRequested(string text)
    readonly property bool canCopy: valid && copyValue !== "" && visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    // Bind the payload to the result the user actually saw. The visible
    // number, detail and units/label are part of the meaning, not just text
    // destined for the clipboard.
    readonly property var copySnapshot: canCopy
        ? {value: value, detail: detail, label: copyLabel, payload: copyValue} : null
    property bool copyHeld: false
    property bool copyInvalidated: false
    property bool copyDispatching: false
    property var copyAdmission: null
    property bool copyNeedsRetry: false
    property double copyRevision: 0
    property var heldCopy: null
    function sameCopy(a, b) {
        return !!a && !!b && a.value === b.value && a.detail === b.detail
            && a.label === b.label && a.payload === b.payload;
    }
    onCopySnapshotChanged: {
        copyRevision += 1;
        if (copyHeld && !sameCopy(heldCopy, copySnapshot)) copyInvalidated = true;
        if (!copySnapshot) copyNeedsRetry = false;
    }
    function beginCopy() {
        if (copyDispatching || copyAdmission !== null) return;
        const expected = copySnapshot;
        const revision = copyRevision;
        const admission = {revoked:false};
        copyAdmission = admission;
        try {
            if (admission.revoked) return;
            copyNeedsRetry = false;
            if (admission.revoked) return;
            heldCopy = expected;
            if (admission.revoked) return;
            copyInvalidated = !expected || revision !== copyRevision || !sameCopy(expected, copySnapshot);
            if (admission.revoked) return;
            copyHeld = true;
            // A change/restore while opening the press also retires its intent.
            if (!admission.revoked && (revision !== copyRevision || !sameCopy(expected, copySnapshot)))
                copyInvalidated = true;
        } finally {
            copyAdmission = null;
        }
    }
    function cancelCopy() {
        if (copyAdmission !== null) copyAdmission.revoked = true;
        copyHeld = false;
        heldCopy = null;
        copyInvalidated = false;
    }
    function finishCopy() {
        if (copyDispatching || copyAdmission !== null) return false;
        const expected = copyHeld ? heldCopy : copySnapshot;
        const observed = copyRevision;
        const accepted = !copyInvalidated && sameCopy(expected, copySnapshot);
        // Clear transient state before calling the owner; guard against
        // reentrant clicks or a result change during property publication.
        copyDispatching = true;
        try {
            cancelCopy();
            copyNeedsRetry = false;
            if (!accepted || observed !== copyRevision || !sameCopy(expected, copySnapshot)) {
                copyNeedsRetry = !!copySnapshot;
                return false;
            }
            copyRequested(expected.payload);
            return true;
        } finally {
            copyDispatching = false;
        }
    }
    Layout.fillWidth: true
    implicitHeight: content.implicitHeight + 2 * Design.spacing[3]
    color: theme.card
    radius: Math.max(0, Math.min(theme.surfaceRoundness ?? theme.radius ?? Design.radius, width / 2, height / 2))
    // Error is communicated by text and the alert role, not color alone.
    border.width: !valid && error !== "" ? (theme.highContrast === true ? 2 : 1) : 0
    border.color: theme.berry
    ColumnLayout {
        id: content
        anchors.fill: parent
        anchors.margins: Design.spacing[3]
        spacing: Design.spacing[2]
        Text {
            objectName: "toolResultText"
            Layout.fillWidth: true
            text: result.valid ? result.value : result.error
            textFormat: Text.PlainText
            wrapMode: Text.WrapAnywhere
            // An input problem reads and is announced as one, like other pages' errors.
            color: result.valid ? result.theme.ink : result.theme.berry
            Accessible.role: result.valid ? Accessible.StaticText : Accessible.AlertMessage
            font.family: result.theme.fontFamily
            font.variableAxes: result.theme.fontAxes(result.valid ? Font.Bold : Font.Normal)
            font.weight: result.valid ? Font.Bold : Font.Normal
            // Digits keep a steady typographic rhythm as calculations update.
            font.features: result.valid ? ({"tnum": 1}) : ({})
            font.pixelSize: result.valid ? Math.round((result.theme.typeScale.section ?? Design.typeScale.section) * 7 / 6) : result.theme.typeScale.control
            Accessible.name: result.valid ? "결과 " + text : text
        }
        ToolLabel { theme: result.theme; visible: result.valid && text !== ""; text: result.detail }
        TouchButton {
            objectName: "copyResult"
            theme: result.theme
            visible: result.valid
            enabled: result.canCopy
            Layout.fillWidth: true
            text: result.copyNeedsRetry ? qsTr("다시 복사") : qsTr("복사")
            label: result.copyNeedsRetry
                ? result.copyLabel + qsTr(", 결과가 바뀌었습니다. 다시 복사하세요.")
                : result.copyLabel
            onPressed: result.beginCopy()
            onCanceled: result.cancelCopy()
            onClicked: result.finishCopy()
        }
    }
}
