// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick

// Shared disclosure controller: the layout never follows an effect curve,
// and a closing surface cannot take input. The host owns layout and content
// lifetime, so a search field can reserve its final space before taking focus.
MotionTransition {
    id: disclosure
    visible: false
    animateOnCompleted: false
    property bool reserveOnOpen: false
    property real travelLimit: 8
    property real direction: -1
    property real collapsedScale: 0.96

    // Reduced motion snaps layout even if the Effects track is still running.
    readonly property real progress: !style.spatial || (reserveOnOpen && shown)
        ? (shown ? 1 : 0) : Math.max(0, Math.min(1, reveal))
    readonly property bool retained: shown || running
    readonly property bool paintVisible: shown || (style.spatial && running && progress > 0)
    readonly property real paintScale: style.spatial ? poseScale : 1
    readonly property real paintY: style.spatial ? poseY : 0
    readonly property real paintOpacity: style.fade ? Math.max(0, Math.min(1, fadeAmount)) : 1

    entryX: 0
    exitX: 0
    entryY: style.spatial ? direction * Math.min(Math.max(0, travelLimit), style.travel) : 0
    exitY: entryY
    entryScale: style.spatial ? collapsedScale : 1
    exitScale: entryScale
}
