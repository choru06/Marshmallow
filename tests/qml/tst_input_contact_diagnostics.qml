// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 560
    height: 1100
    EverydayTheme { id: theme }
    Shell.InputCheckCard {
        id: card
        width: root.width
        theme: theme
        requested: true
    }
    TestCase {
        name: "InputContactDiagnostics"
        when: windowShown
        function part(name) {
            const item=findChild(card,name);
            verify(item!==null,name);
            return item;
        }
        function init() {
            card.stop();
            verify(card.start());
            wait(0);
        }
        function cleanup() { card.stop(); }
        function test_mouse_is_not_touch_and_touch_is_not_mouse() {
            const pad=part("inputCheckTouchPad");
            mouseClick(pad,30,30);
            compare(pad.contactCount,0);
            compare(card.touchObservation.seen.length,0);
            const mouse=part("inputCheckPointer");
            const touch=touchEvent(mouse);
            touch.press(0,mouse,30,30).commit();
            touch.release(0,mouse,30,30).commit();
            compare(card.observation.pointer.length,0);
            mouseClick(mouse,30,30,Qt.LeftButton);
            tryVerify(()=>card.observation.pointer.includes("left-click"));
        }
        function test_two_contacts_move_release_and_count_only_summary() {
            const pad=part("inputCheckTouchPad");
            const touch=touchEvent(pad);
            touch.press(0,pad,30,30).press(1,pad,110,60).commit();
            tryCompare(pad,"contactCount",2);
            touch.move(0,pad,60,40).stationary(1).commit();
            tryVerify(()=>card.touchObservation.seen.includes("motion"));
            touch.release(0,pad,60,40).stationary(1).commit();
            tryCompare(pad,"contactCount",1);
            touch.release(1,pad,110,60).commit();
            tryCompare(pad,"contactCount",0);
            compare(card.touchObservation.peak,2);
            verify(card.touchObservation.seen.includes("release"));
            verify(card.summaryReady);
            verify(card.buildSummary().includes("4/4"));
        }
        function test_reset_while_held_does_not_revive_stale_contact() {
            const pad=part("inputCheckTouchPad");
            const touch=touchEvent(pad);
            touch.press(0,pad,30,30).commit();
            tryCompare(pad,"contactCount",1);
            verify(card.start());
            compare(pad.contactCount,0);
            touch.move(0,pad,70,30).commit();
            touch.release(0,pad,70,30).commit();
            compare(card.touchObservation.seen.length,0);
            const next=touchEvent(pad);
            next.press(0,pad,30,30).commit();
            tryCompare(pad,"contactCount",1);
            next.release(0,pad,30,30).commit();
            tryCompare(pad,"contactCount",0);
        }
    }
}
