// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Layouts
import "shell" as Shell

Rectangle {
    id: root
    width: 440
    height: 780
    property string section: "units"
    property bool night: false
    property string previewFont: "sans"
    color: sampleTheme.paper
    EverydayTheme { id: sampleTheme; isDark: root.night; fontFamily: root.previewFont }
    EverydayState { id: sampleState; theme: sampleTheme; toolTab: root.section }
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 24
        spacing: 16
        Text {
            Layout.fillWidth: true
            text: root.section === "capture" ? "화면 캡처" : "빠른 도구"
            color: sampleTheme.ink
            font.family: sampleTheme.fontFamily
            font.weight: Font.Bold
            font.pixelSize: 26
        }
        Loader {
            Layout.fillWidth: true
            Layout.fillHeight: true
            sourceComponent: root.section === "capture" ? capture : tools
        }
    }
    Component { id: tools; Shell.ToolsPanel { stateModel: sampleState } }
    Component { id: capture; Shell.CapturePanel { theme: sampleTheme; captureState: sampleState.captureTool } }
}
