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
