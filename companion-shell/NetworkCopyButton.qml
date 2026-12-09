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
    property double revision: 0
    readonly property var live: ({
        observation: observation, payload: payload,
        allowed: observation !== null && observation !== undefined && payload !== ""
            && visible && enabled && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    })
    signal observedCopy(string payload)
    onLiveChanged: {
        revision += 1;
        if (held && !Observation.sameCopy(held,live)) invalidated=true;
    }
    onPressed: { held=live; invalidated=!live.allowed; }
    onCanceled: { held=null; invalidated=false; }
    onClicked: {
        if (dispatching) return;
        const expected=held || live;
        const observedRevision=revision;
        const accepted=!invalidated && Observation.sameCopy(expected,live);
        dispatching=true;
        try {
            held=null;
            invalidated=false;
            if (accepted && observedRevision===revision && Observation.sameCopy(expected,live)) observedCopy(expected.payload);
        } finally { dispatching=false; }
    }
}
