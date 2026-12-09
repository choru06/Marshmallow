// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 480; height: 320
    Shell.Config { id: fixtureTheme }
    Shell.ListRow {
        id: row
        theme: fixtureTheme
        width: 360
        text: "설정"
        toggle: true
        onClicked: current=!current
    }
    Shell.Segmented {
        id: choices
        y: 90; width: 360
        theme: fixtureTheme
        options: [["a","가"],["b","나"],["c","다"]]
        current: "a"
        onChosen: value => current=value
    }
    Shell.TouchButton {
        id: action
        y: 180; width: 200
        theme: fixtureTheme
        text: "적용"
    }
    SignalSpy { id: actions; target: action; signalName: "clicked" }
    SignalSpy { id: clicks; target: row; signalName: "clicked" }
    SignalSpy { id: changes; target: choices; signalName: "chosen" }
    TestCase {
        name: "SemanticSelection"
        when: windowShown
        function init() {
            failOnWarning(/.*/);
            fixtureTheme.applyOptions(fixtureTheme.normalized({animationsEnabled:false}));
            row.enabled=true; row.current=false;
            choices.current="a";
            clicks.clear(); changes.clear(); actions.clear();
            root.forceActiveFocus(Qt.OtherFocusReason);
        }
        function option(name) {
            const walk=item=>{
                if(item.Accessible && item.Accessible.role===Accessible.RadioButton
                    && item.Accessible.name===name) return item;
                for(const child of item.children){const found=walk(child);if(found)return found;}
                return null;
            };
            const target=walk(choices);
            verify(!!target);
            return target;
        }
        function test_row_select_and_enter_toggle_once() {
            row.forceActiveFocus(Qt.TabFocusReason);
            for(const key of [Qt.Key_Select,Qt.Key_Return,Qt.Key_Enter]){
                const prior=row.current, count=clicks.count;
                keyClick(key);
                compare(row.current,!prior);
                compare(clicks.count,count+1);
                keyClick(key,Qt.ControlModifier);
                compare(clicks.count,count+1);
            }
            row.enabled=false;
            row.Accessible.toggleAction();
            compare(clicks.count,3);
        }
        function test_modified_semantic_keys_do_not_fall_through_to_native_button() {
            action.forceActiveFocus(Qt.TabFocusReason);
            for(const key of [Qt.Key_Select,Qt.Key_Return,Qt.Key_Enter]){
                const count=actions.count;
                for(const modifier of [Qt.ControlModifier,Qt.ShiftModifier,Qt.AltModifier])
                    keyClick(key,modifier);
                compare(actions.count,count);
                keyClick(key);
                compare(actions.count,count+1);
            }
            // Registered Qt shortcuts are still resolved before our handler.
            compare(actions.count,3);
        }
        function test_radio_select_changes_only_unselected_option() {
            const target=option("나");
            target.forceActiveFocus(Qt.OtherFocusReason);
            tryCompare(target,"activeFocus",true);
            keyClick(Qt.Key_Select,Qt.ControlModifier);
            compare(choices.current,"a");
            compare(changes.count,0);
            keyClick(Qt.Key_Select);
            compare(choices.current,"b");
            compare(changes.count,1);
            keyClick(Qt.Key_Select);
            compare(changes.count,1);
            keyClick(Qt.Key_Right);
            compare(choices.current,"c");
            compare(changes.count,2);
            keyClick(Qt.Key_Home);
            compare(choices.current,"a");
            compare(changes.count,3);
        }
    }
}
