// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import "AppManagementLogic.js" as Logic

// Installed Flatpak apps: list, update, remove and read-only permissions.
// The list is read when the card is shown and on "다시 확인", never in the
// background. Each update or removal is one request the person made; nothing
// is retried by itself. Installing new apps stays with the app manager.
Group {
    id: card
    property bool requested: false
    property bool ready: false
    readonly property bool presentationActive: requested && visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    property int generation: 0
    property var list: null
    // flatpak itself is not installed: the list and its actions are hidden.
    property bool missing: false
    property string listMessage: ""
    property bool listQueued: false
    property bool queuedOnline: false
    property var store: null
    property bool storeChecked: false
    property string message: ""
    // A change that finished while the card was closed, shown when it reopens.
    property string pendingResult: ""
    // Desktop entries the app manager is looked up in, and what opens one.
    property var entries: Array.from(DesktopEntries.applications.values)
    property var launcher: null
    readonly property var manager: Logic.managerEntry(store, entries)
    readonly property string daemon: Quickshell.env("MARSHMALLOW_DAEMON") || "marshmallow-daemon"
    // "update" (one app or several, one after another) or "uninstall".
    property string changeMode: ""
    property var queue: []
    property var current: null
    property int batchTotal: 0
    property int batchDone: 0
    property bool cancelRequested: false
    // The change was started from the keyboard focus: give it back at the end.
    property bool restoreFocus: false
    readonly property bool changing: changeMode !== ""
    readonly property var pendingUpdates: Logic.updatable(list)
    // The removal being confirmed, and whether its data goes too (off by default).
    property string confirmKey: ""
    property bool deleteData: false
    property string permissionKey: ""
    property var permissions: null
    property string permissionMessage: ""

    Component.onCompleted: { ready = true; resetPresentation(); }
    onPresentationActiveChanged: if (ready) resetPresentation()
    function resetPresentation() {
        generation = generation === 2147483647 ? 0 : generation + 1;
        confirmKey = "";
        deleteData = false;
        closePermissions();
        listQueued = false;
        queuedOnline = false;
        list = null;
        missing = false;
        listMessage = "";
        store = null;
        storeChecked = false;
        if (!changing) message = "";
        if (!presentationActive) return;
        if (pendingResult !== "") {
            message = pendingResult;
            pendingResult = "";
        }
        readList(false);
        readStore();
    }

    // ---- list ------------------------------------------------------------------
    function readList(online) {
        if (!presentationActive) return false;
        if (listRequest.running) {
            listQueued = true;
            queuedOnline = queuedOnline || online;
            return false;
        }
        listRequest.generation = generation;
        listMessage = online ? qsTr("원격 저장소에 업데이트를 묻는 중…")
            : list === null ? qsTr("Flatpak 앱을 확인하는 중…") : "";
        if (listRequest.start([daemon, "--helper", "flatpak-apps"].concat(online ? ["--online"] : []))) return true;
        listMessage = qsTr("요청을 시작하지 못했습니다. 다시 확인하세요.");
        return false;
    }
    function refresh() {
        if (!presentationActive || changing) return false;
        message = "";
        return readList(true);
    }
    // Reassigning an identical list would rebuild the rows and drop keyboard focus.
    function showList(next) {
        if (list === null || JSON.stringify(next) !== JSON.stringify(list)) list = next;
        if (confirmKey !== "" && !Logic.changeable(Logic.findApp(list, confirmKey))) {
            confirmKey = "";
            deleteData = false;
        }
        if (permissionKey !== "" && !Logic.findApp(list, permissionKey)) closePermissions();
    }
    BridgeProcess {
        id: listRequest
        objectName: "appListRequest"
        // The daemon allows 10 s for the list and 30 s for the remotes.
        timeoutMs: 50000
        property int generation: -1
        onFinished: result => {
            if (!card.presentationActive) return;
            if (generation !== card.generation || card.listQueued) {
                const online = card.queuedOnline;
                card.listQueued = false;
                card.queuedOnline = false;
                Qt.callLater(() => card.readList(online));
                return;
            }
            if (!result.ok && result.error === "flatpak-missing") {
                card.missing = true;
                card.list = null;
                card.closePermissions();
                card.confirmKey = "";
                card.listMessage = "";
                return;
            }
            card.missing = false;
            const next = result.ok ? Logic.validApps(result.value) : null;
            if (next !== null) card.showList(next);
            // A failed refresh keeps the last list; the message says it is not new.
            card.listMessage = next !== null ? ""
                : result.ok ? qsTr("Flatpak 앱 목록을 확인하지 못했습니다. 다시 확인하세요.") : Logic.listFailure(result);
        }
    }

    // ---- app manager -----------------------------------------------------------
    function readStore() {
        if (!presentationActive || storeRequest.running) return false;
        storeRequest.generation = generation;
        return storeRequest.start([daemon, "--helper", "apps-store-status"]);
    }
    function openManager() {
        const entry = manager;
        if (!presentationActive || !entry || !launcher || typeof launcher.launch !== "function") return false;
        launcher.launch(entry, false, "");
        message = qsTr("%1을(를) 열었습니다. 새 앱 설치는 그곳에서 진행하세요.").arg(Logic.managerName(entry) || qsTr("앱 관리자"));
        return true;
    }
    BridgeProcess {
        id: storeRequest
        objectName: "appStoreRequest"
        timeoutMs: 15000
        property int generation: -1
        onFinished: result => {
            if (!card.presentationActive || generation !== card.generation) return;
            card.store = result.ok ? Logic.validStore(result.value) : null;
            card.storeChecked = true;
        }
    }

    // ---- updating and removing -------------------------------------------------
    function startUpdates(apps, focusCancel) {
        if (!presentationActive || changing || apps.length === 0 || !apps.every(Logic.changeable)) return false;
        confirmKey = "";
        deleteData = false;
        message = "";
        queue = apps.slice();
        batchTotal = apps.length;
        batchDone = 0;
        cancelRequested = false;
        restoreFocus = focusCancel === true;
        changeMode = "update";
        if (focusCancel) Qt.callLater(() => cancelButton.forceActiveFocus(Qt.OtherFocusReason));
        return runNext();
    }
    function updateApp(app, focusCancel) { return startUpdates([app], focusCancel); }
    function updateAll(focusCancel) { return startUpdates(pendingUpdates, focusCancel); }
    function runNext() {
        if (queue.length === 0) {
            finishChange(Logic.updateResult(batchDone, batchTotal, null, "", false));
            return false;
        }
        const next = queue[0];
        queue = queue.slice(1);
        current = next;
        if (changeRequest.start([daemon, "--helper", "flatpak-update", next.ref, next.installation])) return true;
        finishChange(Logic.updateResult(batchDone, batchTotal, next, qsTr("요청을 시작하지 못했습니다."), false));
        return false;
    }
    // Stops flatpak; whatever it already finished stays applied.
    function cancelUpdates() {
        if (changeMode !== "update" || cancelRequested || !changeRequest.running) return false;
        cancelRequested = true;
        queue = [];
        return changeRequest.cancel();
    }
    function chooseRemove(app) {
        if (!presentationActive || changing || !Logic.changeable(app)) return false;
        confirmKey = Logic.appKey(app);
        deleteData = false;
        message = "";
        return true;
    }
    function keepApp() {
        confirmKey = "";
        deleteData = false;
    }
    function confirmRemove(focused) {
        const app = Logic.findApp(list, confirmKey);
        const data = deleteData;
        keepApp();
        if (!presentationActive || changing) return false;
        if (!Logic.changeable(app)) {
            message = qsTr("앱 목록이 바뀌었습니다. 다시 확인한 뒤 시도하세요.");
            return false;
        }
        current = app;
        queue = [];
        batchTotal = 1;
        batchDone = 0;
        cancelRequested = false;
        restoreFocus = focused === true;
        changeMode = "uninstall";
        const args = [daemon, "--helper", "flatpak-uninstall", app.ref, app.installation];
        if (changeRequest.start(data ? args.concat(["--delete-data"]) : args)) return true;
        finishChange(qsTr("요청을 시작하지 못했습니다. 다시 확인하세요."));
        return false;
    }
    function changeFinished(result) {
        const app = current;
        if (changeMode === "update") {
            if (cancelRequested) finishChange(Logic.updateResult(batchDone, batchTotal, null, "", true));
            else if (result.ok) {
                batchDone += 1;
                runNext();
            } else finishChange(Logic.updateResult(batchDone, batchTotal, app, Logic.changeFailure(result), false));
        } else if (changeMode === "uninstall") {
            finishChange(result.ok ? Logic.removeResult(app, result.value?.dataDeleted === true) : Logic.changeFailure(result));
        }
    }
    function finishChange(text) {
        changeMode = "";
        current = null;
        queue = [];
        cancelRequested = false;
        if (!presentationActive) {
            pendingResult = text;
            restoreFocus = false;
            return;
        }
        message = text;
        readList(false);
        // The button that started or cancelled the change may be gone now.
        if (restoreFocus && !focusInCard()) refreshButton.forceActiveFocus(Qt.OtherFocusReason);
        restoreFocus = false;
    }
    function focusInCard() {
        const focused = Window.activeFocusItem;
        if (!focused || !focused.visible || !focused.enabled) return false;
        for (let node = focused; node; node = node.parent)
            if (node === card) return true;
        return false;
    }
    BridgeProcess {
        id: changeRequest
        objectName: "appChangeRequest"
        // The daemon reads the list first and then allows 30 minutes for an
        // update, or 10 minutes for a removal and its checks.
        timeoutMs: card.changeMode === "uninstall" ? 660000 : 1860000
        onFinished: result => card.changeFinished(result)
    }

    // ---- permissions -----------------------------------------------------------
    function closePermissions() {
        permissionKey = "";
        permissions = null;
        permissionMessage = "";
    }
    function togglePermissions(app) {
        const key = Logic.appKey(app);
        if (permissionKey === key) {
            closePermissions();
            return true;
        }
        if (!presentationActive || permissionRequest.running) return false;
        permissionKey = key;
        permissions = null;
        permissionMessage = qsTr("권한을 확인하는 중…");
        permissionRequest.key = key;
        permissionRequest.appId = app.appId;
        const scope = app.installation === "user" || app.installation === "system" ? [app.installation] : [];
        if (permissionRequest.start([daemon, "--helper", "flatpak-permissions", app.appId].concat(scope))) return true;
        permissionMessage = qsTr("요청을 시작하지 못했습니다. 다시 시도하세요.");
        return false;
    }
    BridgeProcess {
        id: permissionRequest
        objectName: "appPermissionRequest"
        timeoutMs: 15000
        property string key: ""
        property string appId: ""
        onFinished: result => {
            if (!card.presentationActive || key !== card.permissionKey) return;
            const found = result.ok ? Logic.validPermissions(result.value, appId) : null;
            card.permissions = found ? Logic.permissionLines(found) : null;
            card.permissionMessage = found ? ""
                : !result.ok && result.message ? result.message : qsTr("권한을 확인하지 못했습니다. 다시 시도하세요.");
        }
    }

    ColumnLayout {
        Layout.fillWidth: true
        Layout.margins: 12
        spacing: 8
        ToolLabel {
            theme: card.theme
            heading: true
            text: qsTr("Flatpak 앱")
        }
        ToolLabel {
            objectName: "appManagementMissing"
            theme: card.theme
            visible: card.missing
            text: qsTr("Flatpak이 설치되어 있지 않아 앱 목록과 업데이트·제거를 표시하지 않습니다. 앱 설치와 제거는 배포판의 앱 관리자에서 진행하세요.")
        }
        ToolLabel {
            objectName: "appManagementSummary"
            theme: card.theme
            visible: !card.missing && card.list !== null
            color: card.theme.ink
            text: Logic.summaryText(card.list)
        }
        ToolLabel {
            objectName: "appManagementUpdates"
            theme: card.theme
            visible: !card.missing && card.list !== null && card.list.apps.length > 0
            text: Logic.updatesText(card.list)
        }
        ToolLabel {
            objectName: "appManagementLimits"
            theme: card.theme
            visible: !card.missing && text !== ""
            text: Logic.limitsText(card.list)
        }
        ToolLabel {
            objectName: "appManagementListMessage"
            theme: card.theme
            visible: !card.missing && text !== ""
            text: card.listMessage
        }
        ToolLabel {
            objectName: "appChangeProgress"
            theme: card.theme
            visible: card.changing
            color: card.theme.ink
            text: !card.current ? ""
                : card.changeMode === "update" ? (card.cancelRequested ? qsTr("업데이트를 취소하는 중…")
                    : Logic.progressText(card.current, card.batchDone, card.batchTotal))
                : qsTr("%1 제거 중…").arg(Logic.title(card.current))
            Accessible.role: Accessible.AlertMessage
        }
        ToolLabel {
            theme: card.theme
            visible: card.changing && text !== ""
            text: Logic.authText(card.current)
        }
        TouchButton {
            id: cancelButton
            objectName: "appChangeCancel"
            theme: card.theme
            Layout.fillWidth: true
            visible: card.changeMode === "update"
            enabled: !card.cancelRequested
            text: qsTr("업데이트 취소")
            disabledReason: qsTr("취소하는 중입니다.")
            onClicked: card.cancelUpdates()
        }
        TouchButton {
            id: updateAllButton
            objectName: "appUpdateAll"
            theme: card.theme
            Layout.fillWidth: true
            visible: !card.missing && card.pendingUpdates.length > 1 && !card.changing
            enabled: card.presentationActive
            text: qsTr("모두 업데이트 (%1개)").arg(card.pendingUpdates.length)
            onClicked: card.updateAll(activeFocus)
        }

        Repeater {
            model: !card.missing && card.list !== null ? card.list.apps : []
            ColumnLayout {
                id: row
                required property var modelData
                required property int index
                readonly property string key: Logic.appKey(row.modelData)
                readonly property bool confirming: card.confirmKey === row.key
                readonly property bool showingPermissions: card.permissionKey === row.key
                readonly property bool canChange: Logic.changeable(row.modelData)
                readonly property string name: Logic.title(row.modelData)
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                Layout.topMargin: 4
                spacing: 2
                ToolLabel {
                    objectName: "appName-" + row.index
                    theme: card.theme
                    heading: true
                    wrapMode: Text.WrapAnywhere
                    text: row.name
                }
                ToolLabel {
                    theme: card.theme
                    visible: row.modelData.name !== null
                    wrapMode: Text.WrapAnywhere
                    text: row.modelData.appId
                }
                ToolLabel {
                    objectName: "appDetail-" + row.index
                    theme: card.theme
                    wrapMode: Text.WrapAnywhere
                    text: Logic.detailText(row.modelData)
                }
                ToolLabel {
                    objectName: "appUpdateState-" + row.index
                    theme: card.theme
                    visible: text !== ""
                    color: card.theme.ink
                    font.weight: Font.DemiBold
                    text: Logic.updateText(row.modelData)
                }
                ToolLabel {
                    objectName: "appFixed-" + row.index
                    theme: card.theme
                    visible: text !== ""
                    text: Logic.unchangeableText(row.modelData)
                }
                RowLayout {
                    Layout.fillWidth: true
                    Layout.topMargin: 4
                    spacing: 8
                    TouchButton {
                        objectName: "appUpdate-" + row.index
                        theme: card.theme
                        Layout.fillWidth: true
                        visible: row.canChange && row.modelData.updateAvailable === true
                        enabled: card.presentationActive && !card.changing && card.confirmKey === ""
                        text: qsTr("업데이트")
                        label: qsTr("%1 업데이트").arg(row.name)
                        onClicked: card.updateApp(row.modelData, activeFocus)
                    }
                    TouchButton {
                        objectName: "appPermissions-" + row.index
                        theme: card.theme
                        Layout.fillWidth: true
                        plain: true
                        enabled: card.presentationActive && (row.showingPermissions || !permissionRequest.running)
                        text: row.showingPermissions ? qsTr("권한 닫기") : qsTr("권한")
                        label: qsTr("%1 권한 보기").arg(row.name)
                        Accessible.checkable: true
                        Accessible.checked: row.showingPermissions
                        onClicked: card.togglePermissions(row.modelData)
                    }
                    TouchButton {
                        id: removeOpener
                        objectName: "appRemove-" + row.index
                        theme: card.theme
                        Layout.fillWidth: true
                        plain: true
                        visible: row.canChange && !row.confirming
                        enabled: card.presentationActive && !card.changing && card.confirmKey === ""
                        text: qsTr("제거")
                        label: qsTr("%1 제거").arg(row.name)
                        onClicked: if (card.chooseRemove(row.modelData)) Qt.callLater(() => keepButton.forceActiveFocus(Qt.OtherFocusReason))
                    }
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    visible: row.showingPermissions
                    spacing: 2
                    ToolLabel {
                        objectName: "appPermissionMessage-" + row.index
                        theme: card.theme
                        visible: text !== ""
                        text: row.showingPermissions ? card.permissionMessage : ""
                    }
                    Repeater {
                        model: row.showingPermissions && card.permissions !== null ? card.permissions : []
                        ToolLabel {
                            required property var modelData
                            required property int index
                            objectName: "appPermission-" + index
                            theme: card.theme
                            color: modelData.caution ? card.theme.ink : card.theme.secondary
                            font.weight: modelData.caution ? Font.DemiBold : Font.Normal
                            text: (modelData.caution ? qsTr("주의 · ") : "· ") + modelData.text
                        }
                    }
                    ToolLabel {
                        theme: card.theme
                        visible: card.permissions !== null
                        text: qsTr("여기서는 볼 수만 있습니다. 앱이 실행 중에 따로 묻는 권한(파일 선택, 화면 공유 등)은 포함하지 않습니다.")
                    }
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    visible: row.confirming
                    spacing: 4
                    ToolLabel {
                        objectName: "appRemoveQuestion-" + row.index
                        theme: card.theme
                        color: card.theme.ink
                        wrapMode: Text.WrapAnywhere
                        text: row.confirming ? Logic.removeQuestion(row.modelData) : ""
                    }
                    ToolLabel {
                        objectName: "appRemoveData-" + row.index
                        theme: card.theme
                        wrapMode: Text.WrapAnywhere
                        text: row.confirming ? Logic.dataText(row.modelData, card.deleteData) : ""
                    }
                    ToolLabel {
                        theme: card.theme
                        visible: text !== ""
                        text: row.confirming ? Logic.authText(row.modelData) : ""
                    }
                    TouchButton {
                        id: keepButton
                        objectName: "appRemoveKeep-" + row.index
                        theme: card.theme
                        Layout.fillWidth: true
                        text: qsTr("그대로 두기")
                        onClicked: {
                            card.keepApp();
                            Qt.callLater(() => removeOpener.forceActiveFocus(Qt.OtherFocusReason));
                        }
                        Keys.onEscapePressed: click()
                    }
                    TouchButton {
                        objectName: "appRemoveDeleteData-" + row.index
                        theme: card.theme
                        Layout.fillWidth: true
                        plain: !card.deleteData
                        accent: card.deleteData
                        symbol: card.deleteData ? "check" : ""
                        text: qsTr("앱 데이터도 삭제")
                        Accessible.role: Accessible.CheckBox
                        Accessible.checkable: true
                        Accessible.checked: card.deleteData
                        Accessible.description: qsTr("기본값은 데이터를 남기는 것입니다.")
                        onClicked: card.deleteData = !card.deleteData
                        Keys.onEscapePressed: keepButton.click()
                    }
                    TouchButton {
                        objectName: "appRemoveConfirm-" + row.index
                        theme: card.theme
                        Layout.fillWidth: true
                        strong: true
                        enabled: !card.changing
                        text: card.deleteData ? qsTr("앱과 데이터 제거") : qsTr("앱 제거")
                        label: (card.deleteData ? qsTr("%1과(와) 데이터 제거") : qsTr("%1 제거 확인")).arg(row.name)
                        onClicked: card.confirmRemove(activeFocus)
                        Keys.onEscapePressed: keepButton.click()
                    }
                }
            }
        }

        TouchButton {
            id: refreshButton
            objectName: "appManagementRefresh"
            theme: card.theme
            Layout.fillWidth: true
            plain: true
            // Stays enabled while a list is read, so focus can rest here; a
            // press then asks once more when that read ends.
            enabled: card.presentationActive && !card.changing
            text: qsTr("다시 확인")
            label: qsTr("Flatpak 앱과 업데이트 다시 확인")
            disabledReason: qsTr("작업이 끝나면 다시 확인할 수 있습니다.")
            onClicked: card.refresh()
        }
        TouchButton {
            objectName: "appManagerOpen"
            theme: card.theme
            Layout.fillWidth: true
            plain: true
            visible: !!card.manager
            enabled: card.presentationActive && !!card.launcher
            text: qsTr("앱 관리자 열기")
            label: qsTr("앱 관리자 %1 열기").arg(Logic.managerName(card.manager))
            Accessible.description: qsTr("새 앱 설치는 앱 관리자에서 진행합니다.")
            disabledReason: qsTr("앱 관리자를 열 수 없습니다.")
            onClicked: card.openManager()
        }
        ToolLabel {
            objectName: "appManagerName"
            theme: card.theme
            visible: !!card.manager
            text: qsTr("새 앱 설치는 %1에서 할 수 있습니다.").arg(Logic.managerName(card.manager) || qsTr("앱 관리자"))
        }
        ToolLabel {
            objectName: "appManagerMissing"
            theme: card.theme
            visible: card.storeChecked && !card.manager
            text: qsTr("설치된 앱 관리자를 찾지 못했습니다. 새 앱 설치는 배포판의 설치 방법을 확인하세요.")
        }
        ToolLabel {
            objectName: "appManagementMessage"
            theme: card.theme
            visible: card.message !== ""
            text: card.message
            Accessible.role: Accessible.AlertMessage
        }
    }
}
