// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell.Io
import "shell" as Shell

Item {
    id: root
    width: 640
    height: 440
    Shell.Config { id: theme }
    QtObject {
        id: windowState
        property var theme: root.themeObject
        property var windows: []
        property var shortcuts: ["Overview", "Grid View", "Edit Tiles"]
        property bool standaloneMode: false
        property var standaloneWindowCapabilities: []
        property bool pairingVerified: true
        property bool pairingRequested: false
        property string windowMessage: ""
        property string actionMessage: ""
        property var calls: []
        function runAction(action, argument) { calls = calls.concat([{action: action, argument: argument}]); }
    }
    readonly property var themeObject: theme
    Component { id: windowsComponent; Shell.Windows { anchors.fill: parent; stateModel: windowState } }

    TestCase {
        name: "WindowMotion"
        when: windowShown
        property var page: null
        function windowRow(id) { return {id: id, title: "열린 창 " + id, icon: "", appId: "test"}; }
        function init() {
            failOnWarning(/.?/);
            TestFileStore.reset();
            root.width = 640;
            root.height = 440;
            theme.applyOptions(theme.normalized({animationsEnabled: false}));
            windowState.windows = [windowRow("a"), windowRow("b"), windowRow("c"), windowRow("d")];
            windowState.calls = [];
            windowState.pairingRequested = false;
            windowState.pairingVerified = true;
            page = createTemporaryObject(windowsComponent, root);
            verify(page !== null);
            waitForRendering(page);
            theme.setOption("animationsEnabled", true);
            wait(20);
        }
        function cleanup() {
            if (page) page.destroy();
            page = null;
            wait(0);
        }
        function part(name) {
            const found = findChild(page, name);
            verify(found !== null, name);
            return found;
        }
        function saved() {
            tryVerify(() => !theme.savingSettings);
            wait(0);
        }
        function slowMotion() {
            theme.applyStyle("oneui");
            theme.applyDessert("mochi");
            theme.setMotionOption("speed", 0.5);
            theme.setMotionOption("sheetFactor", 2);
            theme.setMotionOption("entryStyle", "slide");
            saved();
            wait(20);
        }
        function addWindow(id) {
            windowState.windows = windowState.windows.concat([windowRow(id)]);
            part("windowGrid").forceLayout();
            wait(35);
            return part("windowCard-" + id);
        }
        function atRest(card) {
            compare(card.animating, false);
            compare(card.entranceProgress, 1);
            compare(card.entranceOpacity, 1);
            compare(card.offsetX, 0);
            compare(card.offsetY, 0);
            compare(card.visualScale, 1);
        }
        function test_filter_effect_is_monotone_even_with_a_spring() {
            theme.applyOptions(theme.normalized({animationsEnabled: true,
                motionOverrides: {entryStyle: "fade", curve: "spring", elasticity: 2, damping: 0}}));
            page.filterShown = true;
            const filter = findChild(page, "windowFilter");
            verify(filter !== null);
            verify(filter.popping, "legacy minimal motion still moves in space");
            let previous = filter.effectProgress;
            for (let i = 0; i < 40 && filter.effectProgress < 1; i++) {
                wait(10);
                verify(filter.effectProgress >= previous - 0.001);
                verify(filter.effectProgress <= 1);
                previous = filter.effectProgress;
            }
            tryCompare(filter, "effectProgress", 1);
            theme.applyOptions(theme.normalized({animationsEnabled: false}));
            page.filterShown = false;
            tryCompare(filter, "effectProgress", 0);
        }
        function test_recipe_change_stops_real_entry_and_stays_settled() {
            slowMotion();
            const card = addWindow("e");
            verify(card.animating);
            verify(card.visualX > 0);
            const button = part("windowActivate-e");
            const position = button.mapToItem(page, 0, 0);
            compare(button.contentItem.scale, 1, "window text is never stretched");
            theme.applyDessert("sorbet");
            saved();
            atRest(card);
            wait(120);
            atRest(card);
            compare(button.mapToItem(page, 0, 0), position, "the hit plane never follows the painted entrance");
        }
        function test_press_during_entry_activates_without_waiting() {
            slowMotion();
            const card = addWindow("e");
            verify(card.animating);
            mouseClick(part("windowActivate-e"), 70, 35);
            compare(windowState.calls.length, 1);
            compare(windowState.calls[0].action, "activate");
            compare(windowState.calls[0].argument, "e");
            atRest(card);
        }
        function test_touch_close_during_entry_does_not_activate_the_window() {
            slowMotion();
            const card = addWindow("e");
            verify(card.animating);
            const close = part("windowClose-e");
            const finger = touchEvent(close);
            finger.press(0, close, close.width / 2, close.height / 2).commit();
            wait(20);
            atRest(card);
            finger.release(0, close, close.width / 2, close.height / 2).commit();
            compare(windowState.calls.length, 1);
            compare(windowState.calls[0].action, "close");
            compare(windowState.calls[0].argument, "e");
        }
        function test_reduced_motion_and_disable_finish_inflight_entry() {
            slowMotion();
            const card = addWindow("e");
            verify(card.animating);
            theme.setOption("reducedMotion", true);
            saved();
            atRest(card);
            wait(100);
            atRest(card);
            theme.setOption("reducedMotion", false);
            saved();
            const second = addWindow("f");
            verify(second.animating);
            theme.setOption("animationsEnabled", false);
            saved();
            atRest(second);
            mouseClick(part("windowActivate-f"), 70, 35);
            compare(windowState.calls[0].argument, "f");
        }
        function test_reflow_keeps_logical_grid_positions_and_is_cancellable() {
            slowMotion();
            windowState.windows = [windowRow("d"), windowRow("a"), windowRow("b"), windowRow("c")];
            part("windowGrid").forceLayout();
            wait(25);
            const card = part("windowCard-d");
            compare(card.x, 0);
            compare(card.y, 0);
            verify(card.animating);
            verify(Math.abs(card.offsetX) <= 32 && Math.abs(card.offsetY) <= 32);
            verify(card.offsetX !== 0 || card.offsetY !== 0);
            theme.applyStyle("apple");
            saved();
            atRest(card);
            wait(120);
            atRest(card);
            mouseClick(part("windowActivate-d"), 70, 35);
            compare(windowState.calls[0].argument, "d");
        }
        function test_rotation_and_hiding_finish_visual_motion() {
            slowMotion();
            windowState.windows = [windowRow("e")].concat(windowState.windows);
            part("windowGrid").forceLayout();
            wait(35);
            const card = part("windowCard-e");
            root.width = 280;
            waitForRendering(page);
            atRest(card);
            for (const id of ["e", "a", "b"]) {
                const button = part("windowActivate-" + id);
                const position = button.mapToItem(page, 0, 0);
                verify(position.x >= 0 && position.x + button.width <= page.width);
            }
            root.width = 640;
            waitForRendering(page);
            const next = addWindow("f");
            verify(next.animating);
            page.visible = false;
            atRest(next);
            wait(120);
            page.visible = true;
            atRest(next);
        }
        function test_remove_updates_count_immediately_without_waiting_for_motion() {
            slowMotion();
            windowState.windows = [windowRow("b"), windowRow("c"), windowRow("d")];
            part("windowGrid").forceLayout();
            compare(part("windowGrid").count, 3);
            mouseClick(part("windowActivate-b"), 70, 35);
            compare(windowState.calls[0].argument, "b");
        }
        function test_pairing_route_remains_immediate_and_respects_busy_state() {
            slowMotion();
            addWindow("e");
            mouseClick(part("windowPairEntry"));
            compare(page.choosingPair, true);
            const loader = part("windowPairPanel");
            tryVerify(() => loader.item !== null);
            compare(loader.item.capability, true);
            compare(loader.item.refreshes, 1);
            atRest(part("windowCard-e"));
            theme.setOption("reducedMotion", true);
            saved();
            compare(page.slide, 1);
            loader.item.busy = true;
            compare(part("windowPairBack").enabled, false);
            loader.item.busy = false;
            mouseClick(part("windowPairBack"));
            compare(page.choosingPair, false);
            compare(page.slide, 0);
            tryCompare(loader, "item", null);
        }
        function test_pairing_respects_disabled_and_partial_fades() {
            slowMotion();
            theme.setOption("fades", false);
            saved();
            page.openPairing();
            const incoming = part("windowPairScene");
            const outgoing = part("windowListScene");
            wait(40);
            verify(page.slide > 0 && page.slide < 1);
            compare(incoming.opacity, 1);
            compare(outgoing.visible, false, "two opaque scenes never overlap");
            compare(incoming.enabled, true);
            compare(outgoing.enabled, false);
            page.choosingPair = false;
            wait(25);
            compare(outgoing.opacity, 1);
            compare(incoming.visible, false);
            theme.setOption("animationsEnabled", false);
            saved();
            compare(page.slide, 0);
            compare(page.pairFade, 0);
            tryCompare(part("windowPairPanel"), "item", null);

            theme.setOptions({animationsEnabled: true, fades: true});
            theme.setMotionOption("opacity", 0.25);
            saved();
            page.openPairing();
            verify(incoming.opacity >= 0.75 && incoming.opacity <= 1);
            wait(50);
            verify(incoming.opacity >= 0.75 && incoming.opacity <= 1);
            verify(outgoing.opacity >= 0.75 && outgoing.opacity <= 1);
            theme.setMotionOption("opacity", 0);
            saved();
            compare(incoming.opacity, 1);
            compare(outgoing.visible, false);
        }
        function test_pairing_spring_and_fade_have_independent_progress() {
            slowMotion();
            theme.setMotionOption("curve", "spring");
            theme.setMotionOption("elasticity", 2);
            theme.setMotionOption("damping", 0);
            saved();
            page.openPairing();
            const scene = part("windowPairScene");
            let maximum = page.slide;
            let opacity = scene.opacity;
            for (let i = 0; i < 55; ++i) {
                wait(20);
                maximum = Math.max(maximum, page.slide);
                verify(scene.opacity >= opacity - 0.001, "spring geometry does not reverse the fade");
                opacity = scene.opacity;
            }
            verify(maximum > 1.01, "the first enter uses the requested spring, not the previous exit curve");
            tryCompare(page, "slide", 1);
            compare(page.pairFade, 1);
            compare(scene.opacity, 1);
            const back = part("windowPairBack");
            mouseClick(back);
            wait(35);
            verify(page.slide < 1 && page.slide > 0);
            theme.setOption("reducedMotion", true);
            saved();
            compare(page.slide, 0);
            compare(page.pairFade, 0);
            wait(100);
            compare(page.slide, 0);
            tryCompare(part("windowPairPanel"), "item", null);
        }
    }
}
