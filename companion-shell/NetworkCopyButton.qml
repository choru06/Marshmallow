// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import "NetworkObservation.js" as Observation

TouchButton {
    id: button
    property var observation: null
    property string payload: ""
    property var held: null
    property bool invalidated: false
    property bool dispatching: false
    readonly property var live: ({
        observation: observation, payload: payload,
        allowed: observation !== null && observation !== undefined && payload !== ""
            && visible && enabled && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    })
    signal observedCopy(string payload)
    onLiveChanged: if (held && !Observation.sameCopy(held,live)) invalidated=true
    onPressed: { held=live; invalidated=!live.allowed; }
    onCanceled: { held=null; invalidated=false; }
    onClicked: {
        if (dispatching) return;
        const expected=held || live;
        const accepted=!invalidated && Observation.sameCopy(expected,live);
        dispatching=true;
        try {
            held=null;
            invalidated=false;
            if (accepted && Observation.sameCopy(expected,live)) observedCopy(expected.payload);
        } finally { dispatching=false; }
    }
}
