// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 500
    height: 550
    Shell.Config { id: config }
    QtObject { id: panel }
    QtObject {
        id: activeItem
        objectName: "active"
        property string title: "활성 앱"
        property string icon: ""
        property int status: 1
        property bool onlyMenu: false
        property bool hasMenu: true
        property int activations: 0
        property int menus: 0
        function activate() { activations++; }
        function display(window, x, y) { if (window === panel) menus++; }
    }
    QtObject {
        id: passiveItem
        objectName: "passive"
        property string title: "대기 앱"
        property string icon: ""
        property int status: 0
        property bool onlyMenu: true
        property bool hasMenu: true
        property int menus: 0
        function display(window, x, y) { if (window === panel) menus++; }
    }
    Component {
        id: component
        Shell.TrayCollectionContent {
            width: root.width
            theme: config
            panelWindow: panel
            entries: [activeItem, passiveItem]
            passiveStatus: 0
            attentionStatus: 2
        }
    }
    TestCase {
        name: "TrayCollection"
        when: windowShown
        function test_stable_rows_keep_keyboard_focus_during_status_and_membership_changes() {
            failOnWarning(/.*/);
            activeItem.status = 1;
            passiveItem.status = 0;
            const tray = createTemporaryObject(component, root);
            verify(tray !== null);
            const action = findChild(tray, "trayActivate-active");
            verify(action !== null);
            action.forceActiveFocus(Qt.TabFocusReason);
            verify(action.activeFocus);
            activeItem.status = 2;
            compare(findChild(tray, "trayActivate-active"), action);
            verify(action.activeFocus);
            compare(action.accent, true);

            // Reveal a newly active sibling ahead of the focused app.
            tray.entries = [passiveItem, activeItem];
            passiveItem.status = 1;
            tryVerify(() => findChild(tray, "trayActivate-passive") !== null);
            compare(findChild(tray, "trayActivate-active"), action);
            verify(action.activeFocus);
            // Moving the same app object does not replace its button.
            tray.entries = [activeItem, passiveItem];
            compare(findChild(tray, "trayActivate-active"), action);
            verify(action.activeFocus);
            passiveItem.status = 0;
            tryVerify(() => tray.shown.length === 1 && tray.shown[0] === activeItem);
            compare(findChild(tray, "trayActivate-active"), action);
            verify(action.activeFocus);
            const before = activeItem.activations;
            keyClick(Qt.Key_Return);
            compare(activeItem.activations, before + 1);

            // A hidden passive row must not be actionable by a stale reference.
            const menus = passiveItem.menus;
            tray.activate(passiveItem, tray);
            compare(passiveItem.menus, menus);
        }
        function test_passive_attention_and_menu() {
            failOnWarning(/.*/);
            const tray = createTemporaryObject(component, root);
            verify(tray !== null);
            compare(tray.shown.length, 1);
            compare(tray.attentionCount, 0);
            activeItem.status = 2;
            compare(tray.attentionCount, 1);
            const action = findChild(tray, "trayActivate-active");
            verify(action !== null);
            action.clicked();
            compare(activeItem.activations, 1);
            findChild(tray, "trayMenu-active").clicked();
            compare(activeItem.menus, 1);
            findChild(tray, "trayPassiveToggle").clicked();
            compare(tray.shown.length, 2);
            findChild(tray, "trayActivate-passive").clicked();
            compare(passiveItem.menus, 1);
            tray.entries = [passiveItem];
            tray.activate(activeItem, tray);
            compare(activeItem.activations, 1, "removed tray item cannot be activated");
        }
    }
}
