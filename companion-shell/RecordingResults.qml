// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "CaptureHistory.js" as History

ColumnLayout {
    id: results
    required property var theme
    required property var recording
    property string selectedPath: ""
    readonly property var rows: recording ? recording.recentRecordings : []
    readonly property var selected: History.find(rows, selectedPath || (rows.length ? rows[0].path : ""))
    readonly property var info: recording && recording.resultInfo && recording.resultInfo.target===selected
        ? recording.resultInfo : null
    readonly property bool usable: !!selected && !!recording && recording.canUseResult(selected.path)
    visible: rows.length>0
    spacing: 8

    function choose(path) {
        if (History.find(rows,path)) selectedPath=path;
    }
    function labelFor(row) {
        const stamp=Qt.formatDateTime(new Date(row.savedAt),"M월 d일 HH:mm:ss");
        return stamp + (row.path.includes("/marshmallow-native-") ? " · 자체 녹화" : " · 화면 녹화");
    }
    function sizeText(bytes) {
        return bytes>=1048576 ? (bytes/1048576).toFixed(1)+" MiB"
            : bytes>=1024 ? (bytes/1024).toFixed(1)+" KiB" : bytes+" B";
    }
    function durationText(seconds) {
        if (seconds===null) return "길이 확인 불가";
        if (seconds<1) return seconds.toFixed(1)+"초";
        const rounded=Math.round(seconds);
        return Math.floor(rounded/60)+"분 "+String(rounded%60).padStart(2,"0")+"초";
    }
    function action(kind,target) {
        if (!usable || !History.sameTarget(rows,selected,target)) return;
        if (kind==="folder") recording.openFolder(target.path);
        else if (kind==="copy") recording.copyPath(target.path);
        else recording.runResult(kind,target.path);
    }

    ToolLabel {
        theme: results.theme
        heading: true
        text: "최근 녹화 · " + results.rows.length + "개"
    }
    ToolChoice {
        id: choice
        objectName: "recordingHistoryChoice"
        theme: results.theme
        label: "최근 녹화 선택"
        model: results.rows.map(row=>({id:row.path,label:results.labelFor(row)}))
        currentIndex: results.rows.findIndex(row=>row===results.selected)
        enabled: !!results.recording && results.recording.allowed && !results.recording.busy && !results.recording.resultBusy
        onActivated: results.choose(currentValue)
    }
    ToolLabel {
        theme: results.theme
        text: results.selected ? results.selected.path.slice(results.selected.path.lastIndexOf("/")+1)
            : "선택한 영상이 목록에 없습니다."
    }
    TouchButton {
        theme: results.theme
        Layout.fillWidth: true
        visible: results.selectedPath!=="" && (results.rows.length===0 || results.selected!==results.rows[0])
        enabled: !!results.recording && results.recording.allowed && !results.recording.busy && !results.recording.resultBusy
        text: "최신 영상 보기"
        onClicked: results.selectedPath=""
    }
    ToolLabel {
        theme: results.theme
        visible: !!results.info
        text: results.info ? "확인한 정보 · "+results.sizeText(results.info.bytes)+" · "
            +results.durationText(results.info.duration) : ""
    }
    GridLayout {
        Layout.fillWidth: true
        columns: width>=260 && results.theme.typeScale.control<=18 ? 2 : 1
        uniformCellWidths: true
        Repeater {
            model: [{id:"play",label:"영상 재생"},{id:"inspect",label:"파일 정보"},
                    {id:"folder",label:"저장 폴더"},{id:"copy",label:"영상 경로 복사"}]
            TouchButton {
                required property var modelData
                property var pressedTarget
                objectName: "recordingResult_"+modelData.id
                theme: results.theme
                Layout.fillWidth: true
                text: modelData.label
                enabled: results.usable
                onPressed: pressedTarget=results.selected
                onCanceled: pressedTarget=undefined
                onClicked: {
                    const target=pressedTarget===undefined ? results.selected : pressedTarget;
                    pressedTarget=undefined;
                    results.action(modelData.id,target);
                }
            }
        }
    }
}
