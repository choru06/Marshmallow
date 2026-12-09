// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import "SnapZoneLogic.js" as Logic

ToolPage {
    id: editor
    required property var theme
    property bool active: false
    property var rows: []
    property string revision: ""
    property string savedRows: "[]"
    property int selected: -1
    property string operation: ""
    property string pendingSlotId: ""
    property string message: ""
    property bool ready: false
    readonly property var slotLabels: ["3D 작업", "개발", "일상"]
    property var slots: []
    property int profileSlot: 0
    readonly property var slot: slots[profileSlot] || null
    property bool drawing: false
    property var startPoint: null
    property var draftBounds: null
    readonly property var fieldTexts: {
        const values = [];
        if (coords.count !== 4) return values;
        for (let i=0;i<4;i++) {
            const field=coords.itemAt(i);
            if (!field) return [];
            values.push(field.text);
        }
        return values;
    }
    readonly property bool dirty: JSON.stringify(rows)!==savedRows
        || Logic.fieldsChanged(current,nameField.text,fieldTexts)
    readonly property bool editable: ready&&!request.running
    readonly property var current: selected>=0&&selected<rows.length?rows[selected]:null

    function readProfile() {
        if (request.running) return;
        operation="read";
        if (!request.start(["python3","-B",Quickshell.shellPath("snap_zone_profile.py"),"read"]))
            message="프로필을 읽지 못했어요.";
    }
    function saveProfile() {
        if (!editable) return;
        // Do not silently discard text still present in the selected fields.
        if (current && !applyFields()) return;
        if (!dirty||!Logic.validRows(rows)) return;
        select(-1);
        operation="save";
        if (!request.startWithEnvironment(["python3","-B",Quickshell.shellPath("snap_zone_profile.py"),"save"],
                {"MARSHMALLOW_ZONE_DRAFT":JSON.stringify({rows:rows,revision:revision})}))
            message="저장을 시작하지 못했어요.";
    }
    function refreshSlots() {
        if (request.running) return;
        operation="slots";
        if (!request.start(["python3","-B",Quickshell.shellPath("snap_zone_profile.py"),"slots"]))
            message="슬롯 상태를 읽지 못했어요.";
    }
    function usePreset() {
        if (!editable || !slot) return;
        const next=Logic.preset(slot.id);
        if (!next) return;
        rows=next;
        select(-1);
        message="기본 예시를 초안으로 불러왔어요. 프로필 저장 전까지 활성 배치는 바뀌지 않아요.";
    }
    function loadSlot() {
        if (!editable||!slot||!slot.revision||slot.revision==="missing") return;
        operation="slot-read";
        pendingSlotId=slot.id;
        if (!request.start(["python3","-B",Quickshell.shellPath("snap_zone_profile.py"),"slot-read",pendingSlotId])) {
            pendingSlotId="";
            message="슬롯을 읽지 못했어요.";
        }
    }
    function saveSlot() {
        if (!editable||!slot||!slot.revision) return;
        if (current&&!applyFields()) return;
        if (!Logic.validRows(rows)) return;
        operation="slot-save";
        pendingSlotId=slot.id;
        if (!request.startWithEnvironment(["python3","-B",Quickshell.shellPath("snap_zone_profile.py"),"slot-save",pendingSlotId],
                {"MARSHMALLOW_ZONE_DRAFT":JSON.stringify({rows:rows,revision:slot.revision})})) {
            pendingSlotId="";
            message="슬롯 저장을 시작하지 못했어요.";
        }
    }
    function select(index) {
        selected=index;
        drawing=false;
        startPoint=null;
        draftBounds=null;
        nameField.text=current?current.name:"";
        for (let i=0;i<4;i++) {
            const field=coords.itemAt(i);
            if (field) field.text=current?String(current.bounds[i]/100):"";
        }
    }
    function beginDraw() {
        if (!editable||rows.length>=32) return;
        if (current && !applyFields()) return;
        select(-1);
        drawing=true;
        message="미리보기에서 사각형을 드래그하세요.";
    }
    function addBounds(bounds) {
        drawing=false;
        startPoint=null;
        draftBounds=null;
        if (!editable||!bounds) return;
        if (current && !applyFields()) return;
        const next=Logic.put(rows,-1,Logic.nextName(rows),bounds);
        if (next) {
            rows=next;
            select(rows.length-1);
            message="영역을 추가했어요. 저장 전까지 적용되지 않아요.";
        }
    }
    function applyFields() {
        if (!editable||!current) return false;
        const values=[];
        for (let i=0;i<4;i++) values.push(Logic.percent(coords.itemAt(i).text));
        const next=Logic.put(rows,selected,nameField.text,values);
        if (!next) { message="이름 중복 또는 좌표 범위를 확인하세요."; return false; }
        rows=next;
        select(selected);
        message="영역을 수정했어요.";
        return true;
    }
    onActiveChanged: {
        if (active&&!ready&&!request.running) readProfile();
        if (!active) { drawing=false; startPoint=null; draftBounds=null; }
    }
    Component.onCompleted: if (active&&!request.running&&!ready) readProfile()
    BridgeProcess {
        id: request
        timeoutMs: 5000
        onFinished: result => {
            const operation = editor.operation;
            const slotId = editor.pendingSlotId;
            editor.pendingSlotId = "";
            const listing = operation === "slots";
            if (!result.ok || ((listing || operation === "read") && !Logic.validSlots(result.slots))
                    || (!listing && (!Logic.validRows(result.rows) || !Logic.validRevision(result.revision,result.rows,operation === "read")))) {
                editor.message=result.error==="conflict"
                    ?"다른 편집기가 먼저 저장했어요. 슬롯은 상태 새로고침, 활성 배치는 다시 읽기로 확인하세요."
                    :"프로필을 읽거나 저장하지 못했어요. 기존 파일은 임의로 덮어쓰지 않아요.";
                return;
            }
            if (listing) {
                editor.slots = result.slots;
                editor.message="슬롯 상태를 새로 읽었어요.";
                return;
            }
            if (operation === "slot-save" || operation === "slot-read") {
                // Only accept a new overwrite revision for the slot the user operated on.
                const slots = Logic.updateSlot(editor.slots,slotId,result.revision,result.rows);
                if (!slots) { editor.message="슬롯 응답을 확인하지 못했어요. 상태를 새로 읽어 주세요."; return; }
                editor.slots = slots;
                if (operation === "slot-read" && (!editor.slot || editor.slot.id !== slotId)) {
                    editor.message="슬롯 상태만 갱신했어요. 현재 초안은 유지됩니다.";
                    return;
                }
                if (operation === "slot-read") {
                    editor.rows=result.rows;
                    editor.select(-1);
                    editor.message="슬롯을 초안으로 불러왔어요. 프로필 저장 후 자체 컴포지터에서 적용됩니다.";
                } else {
                    editor.message="슬롯에 복사했어요. 활성 배치는 바뀌지 않았어요.";
                }
                return;
            }
            if (operation === "read") editor.slots = result.slots;
            editor.rows=result.rows;
            editor.revision=result.revision;
            editor.savedRows=JSON.stringify(result.rows);
            editor.ready=true;
            editor.select(-1);
            editor.message=editor.operation==="save"?"저장했어요. 자체 컴포지터의 다음 안전한 시점에 적용됩니다. 수동 설정이 우선해요.":"프로필을 읽었어요.";
        }
    }
    ToolLabel { theme: editor.theme; heading: true; text: "사용자 정의 창 배치" }
    ToolLabel { theme: editor.theme; text: "자체 컴포지터 전용 · Shift를 누르고 창을 드래그해 영역에 배치합니다. 기존 수동 스냅 규칙이 우선합니다." }
    ToolLabel { theme: editor.theme; heading: true; text: "배치 프리셋 슬롯" }
    ToolLabel { theme: editor.theme; text: "세 슬롯은 독립적으로 저장됩니다. 불러오기는 현재 초안만 교체하며, 아래 프로필 저장으로 활성 배치를 지정합니다." }
    ToolChoice {
        objectName: "zoneProfileSlot"
        theme: editor.theme
        label: "배치 프리셋 슬롯"
        model: editor.slots.map((entry,index)=>({id:index,label:editor.slotLabels[index]+" · "+
            (entry.revision===null?"읽기 오류":entry.revision==="missing"?"비어 있음":"영역 "+entry.count+"개")}))
        enabled: editor.editable&&editor.slots.length>0
        currentIndex: editor.slots.length>0?editor.profileSlot:-1
        onModelChanged: currentIndex=Qt.binding(()=>editor.slots.length>0?editor.profileSlot:-1)
        onActivated: index => { editor.profileSlot=index; currentIndex=Qt.binding(()=>editor.slots.length>0?editor.profileSlot:-1); }
    }
    GridLayout {
        Layout.fillWidth: true
        columns: width>=250?2:1
        TouchButton {
            objectName: "zonePresetExample"
            theme: editor.theme
            Layout.fillWidth: true
            text: "기본 예시로 초안 교체"
            enabled: editor.editable&&!!editor.slot
            onClicked: editor.usePreset()
        }
        TouchButton {
            objectName: "zoneSlotLoad"
            theme: editor.theme
            Layout.fillWidth: true
            text: "슬롯으로 초안 교체"
            enabled: editor.editable&&!!editor.slot&&!!editor.slot.revision&&editor.slot.revision!=="missing"
            onClicked: editor.loadSlot()
        }
        TouchButton {
            objectName: "zoneSlotSave"
            theme: editor.theme
            Layout.fillWidth: true
            text: editor.slot&&editor.slot.revision!=="missing"?"선택 슬롯 덮어쓰기":"선택 슬롯에 복사"
            enabled: editor.editable&&!!editor.slot&&!!editor.slot.revision
            onClicked: editor.saveSlot()
        }
        TouchButton {
            theme: editor.theme
            Layout.fillWidth: true
            text: "슬롯 상태 새로고침"
            enabled: !request.running
            onClicked: editor.refreshSlots()
        }
    }
    Rectangle {
        id: preview
        objectName: "snapZonePreview"
        Layout.fillWidth: true
        implicitHeight: Math.max(120,width*0.56)
        radius: editor.theme.radius
        color: editor.theme.card
        border.color: editor.theme.stroke
        clip: true
        Repeater {
            model: editor.rows
            Rectangle {
                id: zone
                required property var modelData
                required property int index
                x: preview.width*modelData.bounds[0]/10000
                y: preview.height*modelData.bounds[1]/10000
                width: preview.width*(modelData.bounds[2]-modelData.bounds[0])/10000
                height: preview.height*(modelData.bounds[3]-modelData.bounds[1])/10000
                color: index===editor.selected?editor.theme.tint:"transparent"
                border.color: editor.theme.berry
                border.width: index===editor.selected?3:1
                clip: true
                Text {
                    anchors.centerIn: parent
                    width: parent.width
                    text: zone.modelData.name
                    textFormat: Text.PlainText
                    horizontalAlignment: Text.AlignHCenter
                    elide: Text.ElideRight
                    color: editor.theme.ink
                    font.pixelSize: editor.theme.typeScale.caption
                }
            }
        }
        Rectangle {
            visible: editor.draftBounds!==null
            x: visible?preview.width*editor.draftBounds[0]/10000:0
            y: visible?preview.height*editor.draftBounds[1]/10000:0
            width: visible?preview.width*(editor.draftBounds[2]-editor.draftBounds[0])/10000:0
            height: visible?preview.height*(editor.draftBounds[3]-editor.draftBounds[1])/10000:0
            color: editor.theme.tint
            opacity: 0.65
            border.color: editor.theme.berry
            border.width: 2
        }
        MouseArea {
            anchors.fill: parent
            enabled: editor.editable&&editor.drawing
            preventStealing: true
            onPressed: mouse => editor.startPoint=Logic.point(mouse.x,mouse.y,width,height)
            onPositionChanged: mouse => {
                if (pressed) editor.draftBounds=Logic.dragBounds(editor.startPoint,Logic.point(mouse.x,mouse.y,width,height));
            }
            onReleased: mouse => editor.addBounds(Logic.dragBounds(editor.startPoint,Logic.point(mouse.x,mouse.y,width,height)))
            onCanceled: { editor.startPoint=null; editor.draftBounds=null; editor.drawing=false; }
        }
    }
    GridLayout {
        Layout.fillWidth: true
        columns: width>=250?2:1
        TouchButton { objectName: "zoneDraw"; theme: editor.theme; Layout.fillWidth: true; text: editor.drawing?"그리기 취소":"영역 그리기"; enabled: editor.editable&&editor.rows.length<32; onClicked: if (editor.drawing) editor.select(-1); else editor.beginDraw() }
        TouchButton { objectName: "zoneAdd"; theme: editor.theme; Layout.fillWidth: true; text: "영역 추가"; enabled: editor.editable&&editor.rows.length<32; onClicked: editor.addBounds([0,0,5000,5000]) }
    }
    ToolChoice {
        theme: editor.theme
        label: "수정할 배치 영역"
        enabled: editor.editable&&editor.rows.length>0
        model: editor.rows.map((row,index)=>({id:index,label:row.name}))
        currentIndex: editor.selected
        onModelChanged: currentIndex=Qt.binding(()=>editor.selected)
        onActivated: index => {
            if (index !== editor.selected && (!editor.current || editor.applyFields()))
                editor.select(index);
            currentIndex = Qt.binding(() => editor.selected);
        }
    }
    ColumnLayout {
        Layout.fillWidth: true
        visible: !!editor.current
        enabled: editor.editable
        ToolField { id: nameField; objectName: "zoneName"; theme: editor.theme; label: "영역 이름"; placeholderText: "zone1"; maximumLength: 32 }
        GridLayout {
            Layout.fillWidth: true
            columns: width>=260?2:1
            Repeater {
                id: coords
                model: ["왼쪽 (%)","위 (%)","오른쪽 (%)","아래 (%)"]
                ColumnLayout {
                    id: coordinate
                    required property string modelData
                    required property int index
                    Layout.fillWidth: true
                    property alias text: field.text
                    ToolLabel { theme: editor.theme; text: coordinate.modelData }
                    ToolField { id: field; objectName: "zoneCoordinate"+coordinate.index; theme: editor.theme; label: coordinate.modelData; maximumLength: 6; inputMethodHints: Qt.ImhFormattedNumbersOnly }
                }
            }
        }
        GridLayout {
            Layout.fillWidth: true
            columns: width>=250?2:1
            TouchButton { objectName: "zoneApply"; theme: editor.theme; Layout.fillWidth: true; text: "영역 수정"; onClicked: editor.applyFields() }
            TouchButton { theme: editor.theme; Layout.fillWidth: true; text: "영역 삭제"; onClicked: { editor.rows=Logic.remove(editor.rows,editor.selected); editor.select(-1); } }
        }
    }
    ToolLabel { theme: editor.theme; text: "영역 "+editor.rows.length+"/32"+(editor.dirty?" · 저장되지 않은 변경":"") }
    GridLayout {
        Layout.fillWidth: true
        columns: width>=250?2:1
        TouchButton { objectName: "zoneSave"; theme: editor.theme; Layout.fillWidth: true; text: "프로필 저장"; enabled: editor.editable&&(editor.dirty||!!editor.current); onClicked: editor.saveProfile() }
        TouchButton { objectName: "zoneReload"; theme: editor.theme; Layout.fillWidth: true; text: editor.dirty?"초안 버리고 다시 읽기":"다시 읽기"; enabled: !request.running; onClicked: editor.readProfile() }
    }
    ToolLabel { theme: editor.theme; text: editor.message; visible: text!==""; Accessible.role: Accessible.AlertMessage }
}
