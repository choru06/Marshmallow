// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import "FavoriteFolderLogic.js" as Folders

Group {
    id: card
    property bool requested: false
    property var settings: theme
    property var openUri: uri => Qt.openUrlExternally(uri)
    property string message: ""
    property int generation: 0
    property var pendingFolders: null
    property bool pendingAdd: false
    readonly property var folders: settings && Array.isArray(settings.favoriteFolders) ? settings.favoriteFolders : []
    readonly property bool busy: request.running || pendingFolders !== null || (!!settings && settings.savingSettings === true)
    readonly property bool canEdit: requested && !!settings && settings.settingsLoaded === true
        && settings.settingsWritable === true && !busy

    function start(kind, path) {
        if (!requested || busy || !path) return false;
        request.generation = generation;
        request.kind = kind;
        request.path = path;
        message = "";
        if (request.start(["python3", "-B", Quickshell.shellPath("favorite_folders.py"), kind, path])) return true;
        message = qsTr("폴더 확인을 시작하지 못했습니다.");
        return false;
    }
    function add() {
        if (!canEdit) return;
        const path = Folders.folderPath(pathField.text);
        if (!path) {
            message = qsTr("로컬 폴더의 절대 경로를 입력하세요.");
            return;
        }
        if (folders.length >= Folders.limit || folders.includes(path)) {
            message = qsTr("이미 등록된 폴더이거나 즐겨찾기 한도에 도달했습니다.");
            return;
        }
        start("validate", path);
    }
    function select(path) {
        if (folders.includes(path)) start("resolve", path);
    }
    function remove(path) {
        if (!canEdit) return;
        const next = Folders.removeFolder(folders, path);
        if (next !== null) save(next, false);
    }
    function save(next, adding) {
        if (!canEdit) {
            message = qsTr("설정 저장을 마친 뒤 다시 시도하세요.");
            return;
        }
        pendingFolders = next;
        pendingAdd = adding;
        message = qsTr("즐겨찾기 저장 중…");
        if (!settings.setOptions({favoriteFolders: next})) {
            pendingFolders = null;
            pendingAdd = false;
            message = qsTr("즐겨찾기를 저장하지 못했습니다. 다시 시도하세요.");
        }
    }
    function acceptedUri(uri, path) {
        if (typeof uri !== "string" || !uri.startsWith("file:///") || /[?#\x00-\x1f]/.test(uri)) return false;
        try { return decodeURIComponent(uri.slice(7)) === path; } catch (_) { return false; }
    }
    onRequestedChanged: {
        generation++;
        message = "";
        pendingFolders = null;
        pendingAdd = false;
        if (!requested && pathField) pathField.clear();
    }
    Connections {
        target: card.settings
        ignoreUnknownSignals: true
        function onOptionsSaved(snapshot) {
            if (!card.requested || card.pendingFolders === null) return;
            if (JSON.stringify(snapshot.favoriteFolders) !== JSON.stringify(card.pendingFolders)) return;
            if (card.pendingAdd) pathField.clear();
            card.message = card.pendingAdd ? qsTr("폴더를 즐겨찾기에 추가했습니다.") : qsTr("즐겨찾기를 해제했습니다.");
            card.pendingFolders = null;
            card.pendingAdd = false;
        }
        function onOptionsSaveFailed() {
            if (!card.requested || card.pendingFolders === null) return;
            card.pendingFolders = null;
            card.pendingAdd = false;
            card.message = qsTr("저장하지 못했습니다. 이전 즐겨찾기를 유지합니다.");
        }
    }
    BridgeProcess {
        id: request
        objectName: "favoriteFoldersRequest"
        timeoutMs: 5000
        property int generation: -1
        property string kind: ""
        property string path: ""
        onFinished: result => {
            if (!card.requested || generation !== card.generation) return;
            if (!result.ok || !result.value) {
                card.message = result.message || qsTr("폴더를 확인하지 못했습니다.");
                return;
            }
            if (kind === "validate") {
                const next = Folders.addFolder(card.folders, result.value.path);
                if (next === null) {
                    card.message = qsTr("이미 등록된 폴더이거나 경로를 저장할 수 없습니다.");
                    return;
                }
                card.save(next, true);
            } else if (kind === "resolve") {
                if (!card.folders.includes(path) || !card.acceptedUri(result.value.uri, path) || !card.openUri(result.value.uri)) {
                    card.message = qsTr("폴더를 열지 못했습니다. 다시 확인하세요.");
                    return;
                }
                card.message = qsTr("폴더 열기 요청을 전달했습니다.");
            }
        }
    }
    ColumnLayout {
        Layout.fillWidth: true
        Layout.margins: 12
        spacing: 8
        ToolLabel {
            theme: card.theme
            text: qsTr("자주 쓰는 폴더의 절대 경로를 등록하세요. 최대 %1개까지 보관합니다.").arg(Folders.limit)
        }
        ToolField {
            id: pathField
            objectName: "favoriteFolderPath"
            theme: card.theme
            label: qsTr("추가할 로컬 폴더 경로")
            placeholderText: "/home/user/Projects"
            maximumLength: 4096
            enabled: card.canEdit && card.folders.length < Folders.limit
            onAccepted: if (!inputMethodComposing) card.add()
        }
        TouchButton {
            objectName: "favoriteFolderAdd"
            theme: card.theme
            Layout.fillWidth: true
            text: qsTr("즐겨찾기에 추가")
            enabled: card.canEdit && pathField.text.length > 0 && !pathField.inputMethodComposing
                     && card.folders.length < Folders.limit
            onClicked: card.add()
        }
        ToolLabel {
            objectName: "favoriteFoldersMessage"
            theme: card.theme
            visible: text.length > 0
            text: card.message
            Accessible.role: Accessible.AlertMessage
        }
        ToolLabel {
            theme: card.theme
            visible: card.folders.length === 0
            text: qsTr("등록한 폴더가 없습니다.")
        }
        Repeater {
            model: card.requested ? card.folders : []
            ColumnLayout {
                id: entry
                required property string modelData
                required property int index
                Layout.fillWidth: true
                spacing: 4
                ToolLabel {
                    theme: card.theme
                    heading: true
                    text: entry.modelData === "/" ? "/" : entry.modelData.split("/").pop()
                }
                ToolLabel {
                    theme: card.theme
                    text: entry.modelData
                    maximumLineCount: 2
                    elide: Text.ElideRight
                    Accessible.name: entry.modelData
                }
                GridLayout {
                    Layout.fillWidth: true
                    columns: card.width < 320 || card.theme.typeScale.control > 18 ? 1 : 2
                    columnSpacing: 4
                    rowSpacing: 4
                    TouchButton {
                        objectName: "favoriteFolderOpen_" + entry.index
                        theme: card.theme
                        Layout.fillWidth: true
                        enabled: !card.busy
                        text: qsTr("폴더 열기")
                        label: qsTr("%1 열기").arg(entry.modelData)
                        onClicked: card.select(entry.modelData)
                    }
                    TouchButton {
                        objectName: "favoriteFolderRemove_" + entry.index
                        theme: card.theme
                        Layout.fillWidth: true
                        enabled: card.canEdit
                        text: qsTr("해제")
                        label: qsTr("%1 즐겨찾기 해제 (파일 삭제 안 함)").arg(entry.modelData)
                        onClicked: card.remove(entry.modelData)
                    }
                }
            }
        }
    }
}
