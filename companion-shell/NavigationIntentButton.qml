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
    property double intentRevision: 0
    property bool finishing: false
    function retireIntent() {
        intentRevision += 1;
        if (armed) invalidated = true;
    }
    onActionIntentChanged: retireIntent()
    onEnabledChanged: if (!enabled) retireIntent()
    onVisibleChanged: if (!visible) retireIntent()
    function resetIntent() {
        armed=false; invalidated=false; heldIntent="";
    }
    onPressed: {
        if (finishing) return;
        const revision = intentRevision;
        const expected = actionIntent;
        heldIntent=expected;
        invalidated=expected==="";
        armed=true;
        if (revision !== intentRevision) invalidated=true;
    }
    onCanceled: {
        retireIntent();
        resetIntent();
    }
    onClicked: {
        if (finishing) return;
        const revision = intentRevision;
        const expected = actionIntent;
        const valid=Intent.accepts(armed ? heldIntent : "",expected,invalidated)
            && (!armed || heldIntent!=="");
        finishing=true;
        try {
            resetIntent();
            // Reset notifications can synchronously replace or restore the
            // selected row. Dispatch only the still-current authorization.
            if (valid && revision===intentRevision && expected===actionIntent
                    && enabled && visible) intentAccepted();
        } finally {
            finishing=false;
        }
    }
}
