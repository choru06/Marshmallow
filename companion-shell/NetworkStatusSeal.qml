// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick

Rectangle {
    id: seal
    required property var theme
    property string kind: "unknown"
    implicitWidth: 20; implicitHeight: 20
    width: implicitWidth; height: implicitHeight; radius: 10
    color: theme.paper
    border.width: theme.highContrast === true ? 2 : 1
    border.color: theme.berry
    Accessible.ignored: true
    ControlTileMark {
        anchors.centerIn: parent
        visible: seal.kind === "check"
        color: "transparent"
        markColor: seal.theme.berry
    }
    Rectangle {
        anchors.centerIn: parent
        visible: seal.kind === "unknown" || seal.kind === "cross"
        width: 9; height: 2; radius: 1
        rotation: seal.kind === "cross" ? 45 : 0
        color: seal.theme.berry
    }
    Rectangle {
        anchors.centerIn: parent
        visible: seal.kind === "cross"
        width: 9; height: 2; radius: 1; rotation: -45
        color: seal.theme.berry
    }
    Rectangle {
        anchors.horizontalCenter: parent.horizontalCenter
        visible: seal.kind === "attention"
        y: 4; width: 2; height: 7; radius: 1
        color: seal.theme.berry
    }
    Rectangle {
        anchors.horizontalCenter: parent.horizontalCenter
        visible: seal.kind === "attention"
        y: 13; width: 2; height: 2; radius: 1
        color: seal.theme.berry
    }
}
