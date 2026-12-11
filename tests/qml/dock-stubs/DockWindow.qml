// SPDX-License-Identifier: MIT
import QtQuick

Rectangle {
    required property var output
    required property Item bodyItem
    required property Item bubbleItemForMask
    required property Item edgeItem
    required property bool menuVisible
    required property bool shown
    required property bool blurEnabled
    required property bool keyboardGranted
    required property bool keyboardRequested
    anchors.bottom: parent.bottom
    anchors.horizontalCenter: parent.horizontalCenter
    color: "transparent"
}
