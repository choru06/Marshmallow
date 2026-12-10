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
        property int secondaryCalls: 0
        property var scrollCalls: []
        property int menus: 0
        function activate() { activations++; }
        function secondaryActivate() { secondaryCalls++; }
        function scroll(delta,horizontal) { scrollCalls=scrollCalls.concat([{delta:delta,horizontal:horizontal}]); }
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
            activeItem.secondaryCalls = 0;
            activeItem.scrollCalls = [];
            activeItem.menus = 0;
            passiveItem.status = 0;
            passiveItem.menus = 0;
            extraItem.status = 1;
            extraItem.title = "Audio Player";
            extraItem.activations = 0;
        }
        function test_explicit_tray_secondary_and_scroll_do_not_activate_or_replay() {
            failOnWarning(/.*/);
            const tray=createTemporaryObject(component,root,{entries:[activeItem,extraItem]});
            verify(tray!==null);
            const toggle=findChild(tray,"trayDetails-active");
            const secondary=findChild(tray,"traySecondary-active");
            verify(toggle.visible && !secondary.visible);
            toggle.clicked();
            verify(secondary.visible);
            const oldKey=tray.detailsKey;
            secondary.clicked();
            compare(activeItem.secondaryCalls,1);
            compare(activeItem.activations,0);
            compare(activeItem.menus,0);
            // Explicit controls forward just one wheel step each.
            verify(tray.scrollStep(oldKey,120,false));
            verify(tray.scrollStep(oldKey,-120,true));
            compare(activeItem.scrollCalls,[{delta:120,horizontal:false},{delta:-120,horizontal:true}]);
            verify(!tray.scrollStep(oldKey,0,false));
            verify(!tray.scrollStep(oldKey,120,"true"));
            activeItem.status=2;
            compare(tray.detailsKey,oldKey);
            compare(findChild(tray,"trayDetails-active"),toggle);
            secondary.forceActiveFocus(Qt.TabFocusReason);
            const search=findChild(tray,"traySearch");
            search.text="audio";
            compare(tray.detailsKey,"");
            verify(search.activeFocus);
            verify(!tray.secondary(oldKey));
            verify(!tray.scrollStep(oldKey,120,false));
            search.text="";
            const returned=findChild(tray,"trayDetails-active");
            verify(returned!==null);
            returned.clicked();
            verify(tray.detailsKey!==oldKey);
            verify(!tray.secondary(oldKey));
            tray.entries=[extraItem];
            compare(tray.detailsKey,"");
            compare(activeItem.secondaryCalls,1);
            compare(activeItem.scrollCalls.length,2);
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
        function test_long_titles_are_searchable_and_read_in_full() {
            failOnWarning(/.*/);
            const original = extraItem.title;
            extraItem.title = "Audio Player " + "x".repeat(90) + " 고유한이름";
            const tray = createTemporaryObject(component, root, {entries: [activeItem, extraItem]});
            verify(tray !== null);
            const field = findChild(tray, "traySearch");
            const action = findChild(tray, "trayActivate-extra");
            verify(action !== null);
            verify(action.text.length <= 80, "keep the existing display budget");
            compare(action.Accessible.name, extraItem.title);
            field.forceActiveFocus(Qt.TabFocusReason);
            field.text = "고유한이름 ＰＬＡＹＥＲ";
            compare(tray.shown.length, 1);
            compare(tray.shown[0], extraItem);
            compare(findChild(tray, "trayActivate-extra"), action);
            keyClick(Qt.Key_Down);
            verify(action.activeFocus);
            keyClick(Qt.Key_Return);
            compare(extraItem.activations, 1);
            extraItem.title = original;
            compare(tray.shown.length, 0, "live title changes update search");
            verify(field.activeFocus);
        }
        function test_elided_titles_keep_complete_graphemes() {
            failOnWarning(/.*/);
            const tray = createTemporaryObject(component, root, {entries: [extraItem]});
            verify(tray !== null);
            const action = findChild(tray, "trayActivate-extra");
            const prefix = "a".repeat(78);
            for (const cluster of ["한", "e\u0301", "👩🏻‍💻", "🇰🇷", "1️⃣"]) {
                extraItem.title = prefix + cluster + " 숨은제목";
                compare(action.text, prefix + "…");
                compare(action.Accessible.name, extraItem.title);
                compare(findChild(tray, "trayActivate-extra"), action);
            }
            extraItem.title = "한".repeat(79) + "글";
            compare(action.text, extraItem.title);
            extraItem.title += "끝";
            compare(action.text, "한".repeat(79) + "…");
        }
        function test_duplicate_entries_do_not_inflate_status_counts() {
            failOnWarning(/.*/);
            activeItem.status = 2;
            const tray = createTemporaryObject(component, root, {
                entries: [activeItem, passiveItem, activeItem, passiveItem, null, extraItem]
            });
            verify(tray !== null);
            compare(tray.attentionCount, 1);
            compare(tray.passiveCount, 1);
            compare(tray.shown.length, 2);
            compare(tray.shown[0], activeItem);
            const action = findChild(tray, "trayActivate-active");
            const toggle = findChild(tray, "trayPassiveToggle");
            compare(toggle.text, "대기 중인 앱 1개 표시");
            toggle.clicked();
            compare(tray.shown.length, 3);
            action.forceActiveFocus(Qt.TabFocusReason);
            tray.entries = [activeItem, extraItem, passiveItem];
            compare(findChild(tray, "trayActivate-active"), action);
            verify(action.activeFocus);
            keyClick(Qt.Key_Return);
            compare(activeItem.activations, 1);
        }
        function test_arrow_navigation_preserves_identity_and_never_activates() {
            failOnWarning(/.*/);
            const tray = createTemporaryObject(component, root, {entries: [activeItem, passiveItem, extraItem]});
            verify(tray !== null);
            const field = findChild(tray, "traySearch");
            const first = findChild(tray, "trayActivate-active");
            const menu = findChild(tray, "trayMenu-active");
            const extra = findChild(tray, "trayActivate-extra");
            field.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            tryVerify(() => first.activeFocus);
            keyClick(Qt.Key_Down);
            tryVerify(() => extra.activeFocus);
            keyClick(Qt.Key_Down);
            verify(extra.activeFocus, "end of list does not wrap");
            keyClick(Qt.Key_Up);
            tryVerify(() => first.activeFocus);
            keyClick(Qt.Key_Up);
            tryVerify(() => field.activeFocus);

            menu.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            tryVerify(() => extra.activeFocus, 1000, "fall back to the main button when no menu exists");
            extraItem.status = 2;
            tryVerify(() => tray.shown.length === 2 && tray.shown[0] === extraItem);
            verify(extra.activeFocus);
            keyClick(Qt.Key_Down);
            tryVerify(() => first.activeFocus, 1000, "use the current order after reordering");
            keyClick(Qt.Key_Escape);
            tryVerify(() => field.activeFocus);
            compare(activeItem.activations, 0);
            compare(activeItem.menus, 0);
            compare(extraItem.activations, 0);
        }
        function test_arrow_navigation_skips_disabled_menu_only_rows() {
            failOnWarning(/.*/);
            const tray = createTemporaryObject(component, root, {entries: [activeItem, passiveItem, extraItem],
                panelWindow: null, showPassive: true});
            verify(tray !== null);
            const field = findChild(tray, "traySearch");
            const first = findChild(tray, "trayActivate-active");
            const passive = findChild(tray, "trayActivate-passive");
            const extra = findChild(tray, "trayActivate-extra");
            verify(!passive.enabled);
            field.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            tryVerify(() => first.activeFocus);
            keyClick(Qt.Key_Down);
            tryVerify(() => extra.activeFocus);
            keyClick(Qt.Key_Up);
            tryVerify(() => first.activeFocus);
            field.forceActiveFocus(Qt.TabFocusReason);
            field.text = "대기";
            tryVerify(() => tray.shown.length === 1 && tray.shown[0] === passiveItem);
            keyClick(Qt.Key_Down);
            verify(field.activeFocus);
            compare(passiveItem.menus, 0);
            keyClick(Qt.Key_Escape);
            compare(field.text, "");
            compare(activeItem.activations, 0);
            compare(extraItem.activations, 0);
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
        function test_search_and_attention_never_retarget_actions() {
            failOnWarning(/.*/);
            const tray = createTemporaryObject(component, root, {entries: [activeItem, extraItem]});
            verify(tray !== null);
            const field = findChild(tray, "traySearch");
            const action = findChild(tray, "trayActivate-active");
            const extra = findChild(tray, "trayActivate-extra");

            // A press held across an attention reorder still lands on the
            // pressed app, not on whatever row now sits under that slot.
            tryVerify(() => action.width > 0 && extra.mapToItem(tray, 0, 0).y > action.mapToItem(tray, 0, 0).y);
            mousePress(action, action.width / 2, action.height / 2);
            verify(action.pressed);
            extraItem.status = 2;
            tryVerify(() => action.mapToItem(tray, 0, 0).y > extra.mapToItem(tray, 0, 0).y);
            verify(action.pressed);
            compare(tray.shown[0], extraItem);
            compare(findChild(tray, "trayActivate-active"), action);
            mouseRelease(action, action.width / 2, action.height / 2);
            compare(activeItem.activations, 1);
            compare(extraItem.activations, 0);

            // A press whose row is filtered away by search does nothing, even
            // though another app's row moves under the pointer.
            extraItem.status = 1;
            tryVerify(() => tray.shown[0] === activeItem && extra.mapToItem(tray, 0, 0).y > action.mapToItem(tray, 0, 0).y);
            const point = action.mapToItem(root, action.width / 2, action.height / 2);
            mousePress(root, point.x, point.y);
            field.text = "audio";
            compare(tray.shown.length, 1);
            compare(tray.shown[0], extraItem);
            compare(findChild(tray, "trayActivate-extra"), extra);
            tryVerify(() => extra.contains(extra.mapFromItem(root, point.x, point.y)));
            mouseRelease(root, point.x, point.y);
            compare(activeItem.activations, 1);
            compare(extraItem.activations, 0);

            // Keyboard focus on a row filtered away goes back to search; Return
            // there must not activate the remaining row.
            field.text = "";
            tryVerify(() => findChild(tray, "trayActivate-active") !== null);
            // The returning app gets a fresh row, never the old button.
            verify(findChild(tray, "trayActivate-active") !== action);
            extra.forceActiveFocus(Qt.TabFocusReason);
            field.text = "활성";
            compare(tray.shown.length, 1);
            compare(tray.shown[0], activeItem);
            compare(field.activeFocus, true);
            keyClick(Qt.Key_Return);
            compare(activeItem.activations, 1);
            compare(extraItem.activations, 0);

            // A row kept through every filter still activates its own app.
            field.text = "";
            const kept = findChild(tray, "trayActivate-extra");
            verify(kept !== null);
            kept.forceActiveFocus(Qt.TabFocusReason);
            activeItem.status = 2;
            compare(tray.shown[0], activeItem);
            compare(findChild(tray, "trayActivate-extra"), kept);
            verify(kept.activeFocus);
            keyClick(Qt.Key_Return);
            compare(extraItem.activations, 1);
            compare(activeItem.activations, 1);
            // Stale references to a filtered app are rejected.
            field.text = "audio";
            tray.activate(activeItem, tray);
            tray.menuFor(activeItem, kept);
            compare(activeItem.activations, 1);
            compare(activeItem.menus, 0);
        }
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
        function test_attention_seal_fallback_and_modified_keys_keep_the_same_row() {
            failOnWarning(/.*/);
            const tray = createTemporaryObject(component,root,{entries:[activeItem,extraItem]});
            verify(tray !== null);
            const first = findChild(tray,"trayActivate-active");
            const key = tray.rowRecords[0].key;
            const seal = findChild(tray,"trayAttention-" + key);
            const fallback = findChild(tray,"trayFallback-" + key);
            verify(seal && fallback && fallback.visible && !seal.visible);
            first.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down, Qt.ControlModifier);
            verify(first.activeFocus);
            keyClick(Qt.Key_Escape, Qt.ControlModifier);
            verify(first.activeFocus);
            activeItem.status = 2;
            compare(findChild(tray,"trayActivate-active"),first);
            verify(seal.visible && first.activeFocus);
            verify(first.Accessible.name.includes("확인 필요"));
            activeItem.status = 1;
            verify(!seal.visible);
            compare(activeItem.activations,0);
        }
        function test_scroll_controls_wrap_at_narrow_width_without_changing_targets() {
            failOnWarning(/.*/);
            const tray = createTemporaryObject(component,root,{width:184,entries:[activeItem]});
            verify(tray !== null);
            findChild(tray,"trayDetails-active").clicked();
            const grid = findChild(tray,"trayScrollControls");
            const primary = findChild(tray,"trayPrimaryControls");
            tryCompare(primary,"columns",2);
            for (const name of ["trayActivate-active","trayMenu-active","trayDetails-active"]) {
                const button = findChild(tray,name);
                verify(button.width >= 48 && button.height >= 48);
                verify(button.x + button.width <= primary.width + 1);
            }
            const down = findChild(tray,"trayScrollDown");
            const up = findChild(tray,"trayScrollUp");
            const left = findChild(tray,"trayScrollLeft");
            const right = findChild(tray,"trayScrollRight");
            tryCompare(grid,"columns",2);
            for (const button of [down,up,left,right]) {
                verify(button.width >= 48 && button.height >= 48);
                verify(button.x + button.width <= grid.width + 1);
            }
            left.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(activeItem.scrollCalls,[{delta:-120,horizontal:true}]);
            tray.width = 500;
            tryCompare(grid,"columns",4);
            tryCompare(primary,"columns",4);
            verify(left.activeFocus);
            compare(findChild(tray,"trayScrollLeft"),left);
            keyClick(Qt.Key_Return);
            compare(activeItem.scrollCalls.length,2);
            compare(activeItem.activations,0);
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
