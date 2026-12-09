// SPDX-License-Identifier: MIT
import QtQuick
import "SettingIntent.js" as Intent

// The command belongs to the displayed selection at contact, not a newly
// auto-selected row after the compositor or profile worker replies.
TouchButton {
    id: control
    required property string actionIntent
    signal intentAccepted()
    property bool armed: false
    property bool invalidated: false
    property string heldIntent: ""
    onActionIntentChanged: if (armed && actionIntent !== heldIntent) invalidated = true
    function resetIntent() {
        armed=false; invalidated=false; heldIntent="";
    }
    onPressed: {
        heldIntent=actionIntent; invalidated=heldIntent===""; armed=true;
    }
    onCanceled: resetIntent()
    onClicked: {
        const valid=Intent.accepts(armed ? heldIntent : "",actionIntent,invalidated)
            && (!armed || heldIntent!=="");
        resetIntent();
        if (valid) intentAccepted();
    }
}
