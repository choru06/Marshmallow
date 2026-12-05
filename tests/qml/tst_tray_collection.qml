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
    QtObject {
        id: extraItem
        objectName: "extra"
        property string title: "Audio Player"
        property string tooltipTitle: "음악 재생"
        property string icon: ""
        property int status: 1
        property bool onlyMenu: false
        property bool hasMenu: false
        property int activations: 0
        function activate() { activations++; }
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
        function init() {
            activeItem.status = 1;
            activeItem.activations = 0;
            activeItem.menus = 0;
            passiveItem.status = 0;
            passiveItem.menus = 0;
            extraItem.status = 1;
            extraItem.activations = 0;
        }
        function test_search_includes_passive_and_preserves_toggle_preference() {
            failOnWarning(/.*/);
            const tray = createTemporaryObject(component, root, {entries: [activeItem, passiveItem, extraItem]});
            verify(tray !== null);
            const field = findChild(tray, "traySearch");
            const message = findChild(tray, "trayResultMessage");
            compare(tray.shown.length, 2);
            field.forceActiveFocus(Qt.TabFocusReason);
            field.text = "  ＰＬＡＹＥＲ audio  ";
            compare(tray.shown.length, 1);
            compare(tray.shown[0], extraItem);
            compare(message.text, "검색 결과 1개");
            keyClick(Qt.Key_Down);
            const action = findChild(tray, "trayActivate-extra");
            compare(action.activeFocus, true);
            keyClick(Qt.Key_Return);
            compare(extraItem.activations, 1);
            field.forceActiveFocus(Qt.TabFocusReason);
            field.text = "대기";
            compare(tray.shown.length, 1);
            compare(tray.shown[0], passiveItem);
            compare(tray.showPassive, false);
            field.text = "없는 앱";
            compare(tray.shown.length, 0);
            compare(message.text, "일치하는 앱이 없습니다.");
            keyClick(Qt.Key_Escape);
            compare(field.text, "");
            compare(tray.shown.length, 2);
            compare(tray.showPassive, false);
            findChild(tray, "trayPassiveToggle").clicked();
            field.text = "대기";
            findChild(tray, "traySearchClear").clicked();
            compare(field.text, "");
            compare(field.activeFocus, true);
            compare(tray.shown.length, 3);
            compare(tray.showPassive, true);
        }
        function test_attention_moves_existing_row_and_keeps_other_focus() {
            failOnWarning(/.*/);
            const tray = createTemporaryObject(component, root, {entries: [activeItem, extraItem]});
            verify(tray !== null);
            const action = findChild(tray, "trayActivate-active");
            const extra = findChild(tray, "trayActivate-extra");
            action.forceActiveFocus(Qt.TabFocusReason);
            extraItem.status = 2;
            compare(tray.shown[0], extraItem);
            compare(findChild(tray, "trayActivate-active"), action);
            compare(findChild(tray, "trayActivate-extra"), extra);
            compare(action.activeFocus, true);
            tray.entries = [activeItem, passiveItem, extraItem];
            compare(findChild(tray, "trayActivate-active"), action);
            compare(action.activeFocus, true);
            tray.entries = [extraItem];
            compare(findChild(tray, "traySearch").activeFocus, true);
            tray.activate(activeItem, tray);
            compare(activeItem.activations, 0);
            compare(findChild(tray, "trayActivate-extra"), extra);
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
