// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Controls
import QtTest
import "shell" as Shell
import "shell/gesture.js" as Gesture

Item {
    id: root
    width: 520
    height: 800
    property var terminal: null

    Item {
        id: area
        width: 480
        height: 200
        Button { id: button; anchors.fill: parent; text: "누르거나 옆으로 밀기" }
        Shell.SwipeGesture {
            id: swipe
            anchors.fill: parent
            z: 1
            axis: Qt.Horizontal
            onCommitted: direction => root.terminal = {direction: direction, active: active, translation: translation, progress: progress, visualVelocity: visualVelocity}
            onCanceled: root.terminal = {direction: 0, active: active, translation: translation, progress: progress, visualVelocity: visualVelocity}
        }
    }
    Item {
        id: viewport
        y: 240
        width: 480
        height: 400
        Flickable {
            id: list
            anchors.fill: parent
            contentWidth: width
            contentHeight: 1600
            boundsBehavior: Flickable.StopAtBounds
            flickableDirection: Flickable.VerticalFlick
            Rectangle { width: list.width; height: list.contentHeight; color: "#fff0f0" }
        }
        Shell.SwipeGesture { id: listSwipe; anchors.fill: parent; z: 1; axis: Qt.Horizontal }
    }
    SignalSpy { id: committed; target: swipe; signalName: "committed" }
    SignalSpy { id: canceled; target: swipe; signalName: "canceled" }
    SignalSpy { id: clicked; target: button; signalName: "clicked" }
    SignalSpy { id: listCommitted; target: listSwipe; signalName: "committed" }

    TestCase {
        name: "SwipeGestures"
        when: windowShown

        function init() {
            swipe.enabled = true;
            swipe.visible = true;
            swipe.axis = Qt.Horizontal;
            swipe.direction = 0;
            swipe.distanceSensitivity = 1;
            swipe.flickSensitivity = 1;
            swipe.deviceFactors = {};
            swipe.holdDuration = 0;
            swipe.commitDistance = 88;
            swipe.minimumFlickDistance = 28;
            swipe.flickVelocity = 650;
            swipe.dragThreshold = 12;
            swipe.acceptedDevices = PointerDevice.Mouse | PointerDevice.TouchScreen | PointerDevice.TouchPad;
            area.width = 480;
            area.height = 200;
            list.cancelFlick();
            list.contentY = 0;
            root.terminal = null;
            committed.clear();
            canceled.clear();
            clicked.clear();
            listCommitted.clear();
        }
        function dragTo(x) {
            mousePress(area, 100, 80);
            mouseMove(area, 125, 80, 30, Qt.LeftButton);
            mouseMove(area, x, 80, 30, Qt.LeftButton);
        }
        function test_hold_confirmation_is_compound_release_not_automatic_action() {
            swipe.holdDuration = 350;
            dragTo(220);
            verify(swipe.active && swipe.awaitingHold);
            compare(swipe.releaseCandidate, 0);
            mouseRelease(area, 220, 80);
            compare(canceled.count, 1);
            compare(committed.count, 0);
            dragTo(220);
            tryCompare(swipe, "releaseCandidate", 1, 1000);
            compare(committed.count, 0);
            mouseRelease(area, 220, 80);
            compare(committed.count, 1);
            dragTo(220);
            tryCompare(swipe, "releaseCandidate", 1, 1000);
            mouseMove(area, 145, 80, 30, Qt.LeftButton);
            compare(swipe.releaseCandidate, 0);
            mouseRelease(area, 145, 80);
            compare(committed.count, 1);
            compare(canceled.count, 2);
            dragTo(220);
            swipe.holdDuration = 0;
            mouseRelease(area, 220, 80);
            compare(committed.count, 1);
            compare(canceled.count, 3);
            compare(clicked.count, 0);
            mouseClick(area, 100, 80);
            compare(clicked.count, 1);
        }
        function test_tap_and_small_jitter_remain_a_button_click() {
            mouseClick(area, 100, 80);
            compare(clicked.count, 1);
            mousePress(area, 100, 80);
            mouseMove(area, 103, 82, 30, Qt.LeftButton);
            mouseRelease(area, 103, 82);
            compare(clicked.count, 2);
            compare(committed.count, 0);
        }
        function test_distance_commits_once_on_release_without_click() {
            dragTo(220);
            verify(swipe.pressed && swipe.active);
            compare(committed.count, 0, "crossing the threshold while held does not execute");
            verify(swipe.translation >= 110);
            wait(160);
            mouseRelease(area, 220, 80);
            compare(committed.count, 1);
            compare(committed.signalArguments[0][0], 1);
            compare(clicked.count, 0);
            compare(root.terminal.active, false);
            verify(root.terminal.translation >= 110, "the release handler can capture the final offset");
            compare(root.terminal.progress, 1);
            compare(root.terminal.visualVelocity, 0, "held release does not inherit old momentum");
            compare(swipe.translation, 0);
            compare(swipe.pressed, false);
        }
        function test_start_publication_cannot_revive_retired_contact_data() {
            return [{tag:"primary",property:"primary"},{tag:"origin",property:"origin"},
                {tag:"tracking",property:"tracking"}];
        }
        function test_start_publication_cannot_revive_retired_contact(data) {
            // The last press origin is retained between contacts. Ensure
            // this press really publishes a changed origin for this case.
            if (data.property === "origin") swipe.origin = Qt.point(-1,-1);
            const signal = data.property === "primary" ? swipe.primaryPointChanged
                : data.property === "origin" ? swipe.originChanged : swipe.trackingChanged;
            let changed=false;
            const change=()=>{
                if (changed) return;
                changed=true;
                swipe.direction=-1;
                swipe.direction=0;
            };
            signal.connect(change);
            try {
                dragTo(230);
                mouseRelease(area,230,80);
            } finally { signal.disconnect(change); }
            verify(changed);
            compare(committed.count,0);
            tryCompare(swipe,"tracking",false);
            compare(swipe.rejected,false);
            compare(swipe.primaryPoint,null);
            dragTo(230);
            mouseRelease(area,230,80);
            compare(committed.count,1);
        }
        function test_sample_publication_cannot_restart_retired_motion() {
            dragTo(230);
            verify(swipe.active);
            let changed=false;
            const change=()=>{
                if (changed) return;
                changed=true;
                swipe.direction=-1;
                swipe.direction=0;
            };
            swipe.speedChanged.connect(change);
            try {
                mouseMove(area,280,80,30,Qt.LeftButton);
                verify(changed);
                compare(swipe.speed,0);
                compare(swipe.visualSpeed,0);
                compare(swipe.displacement,0);
                compare(swipe.velocityFresh,false);
                mouseRelease(area,280,80);
            } finally { swipe.speedChanged.disconnect(change); }
            compare(committed.count,0);
            compare(canceled.count,1);
            tryCompare(swipe,"tracking",false);
            dragTo(230);
            mouseRelease(area,230,80);
            compare(committed.count,1);
        }
        function test_release_publication_cannot_reauthorize_changed_policy() {
            dragTo(230);
            verify(swipe.active);
            const change = () => {
                if (swipe.active) return;
                swipe.direction = -1;
                swipe.direction = 0;
            };
            swipe.activeChanged.connect(change);
            try {
                mouseRelease(area, 230, 80);
            } finally {
                swipe.activeChanged.disconnect(change);
            }
            compare(committed.count, 0);
            compare(canceled.count, 1);
            compare(root.terminal.visualVelocity, 0);
            compare(swipe.translation, 0);
            dragTo(230);
            mouseRelease(area, 230, 80);
            compare(committed.count, 1);
            compare(canceled.count, 1);
        }
        function test_terminal_velocity_notification_cannot_end_twice_data() {
            return [{tag:"release-visual"}, {tag:"release-raw"}, {tag:"cancel-visual"}];
        }
        function test_terminal_velocity_notification_cannot_end_twice(data) {
            dragTo(230);
            verify(swipe.active);
            // Fix the terminal sample to exercise expiration deterministically.
            // The real handler/grab/release and QML signal ordering still run.
            swipe.lastMoveTime = Date.now() - 1000;
            swipe.speed = 700;
            swipe.visualSpeed = 500;
            let reentered = false;
            const signal = data.tag === "release-raw" ? swipe.speedChanged : swipe.visualSpeedChanged;
            const change = () => {
                if (reentered) return;
                reentered = true;
                swipe.direction = -1;
                swipe.direction = 0;
            };
            signal.connect(change);
            try {
                if (data.tag === "cancel-visual") swipe.cancel();
                mouseRelease(area, 230, 80);
            } finally {
                signal.disconnect(change);
            }
            verify(reentered);
            compare(committed.count, 0);
            compare(canceled.count, 1);
            compare(root.terminal.visualVelocity, 0);
            compare(swipe.translation, 0);
            verify(!swipe.terminalPreparing && !swipe.finishing && !swipe.tracking);
            dragTo(230);
            mouseRelease(area, 230, 80);
            compare(committed.count, 1);
            compare(canceled.count, 1);
        }
        function test_short_held_drag_cancels_and_stale_velocity_does_not_fling() {
            dragTo(140);
            verify(swipe.active);
            wait(180);
            mouseRelease(area, 140, 80);
            compare(committed.count, 0);
            compare(canceled.count, 1);
            compare(clicked.count, 0);
            verify(root.terminal.translation > 0 && root.terminal.translation < swipe.commitDistance);
            compare(swipe.translation, 0);
        }
        function test_short_fast_finger_flick_completes_on_release() {
            const touch = touchEvent(area);
            touch.press(0, area, 100, 80).commit();
            wait(20);
            touch.move(0, area, 125, 80).commit();
            wait(20);
            touch.move(0, area, 165, 80).commit();
            wait(20);
            verify(swipe.active);
            verify(swipe.translation < swipe.commitDistance, "distance alone cannot complete this gesture");
            touch.release(0, area, 165, 80).commit();
            compare(committed.count, 1);
            compare(clicked.count, 0);
        }
        function test_touch_keeps_tracking_after_leaving_a_narrow_handle() {
            area.height = 48;
            swipe.axis = Qt.Vertical;
            swipe.direction = 1;
            const touch = touchEvent(area);
            touch.press(0, area, 100, 24).commit();
            wait(20);
            touch.move(0, area, 100, 64).commit();
            wait(20);
            touch.move(0, area, 100, 144).commit();
            wait(20);
            verify(swipe.active, "a finger leaving a 48px handle still owns the drag");
            verify(swipe.translation >= 110);
            touch.release(0, area, 100, 144).commit();
            compare(committed.count, 1);
            compare(clicked.count, 0);
        }
        function test_returning_towards_start_cancels() {
            dragTo(230);
            mouseMove(area, 120, 80, 50, Qt.LeftButton);
            wait(160);
            mouseRelease(area, 120, 80);
            compare(committed.count, 0);
            compare(canceled.count, 1);
            compare(clicked.count, 0);
        }
        function test_wrong_direction_stays_rejected_until_next_press() {
            swipe.direction = -1;
            dragTo(230);
            mouseMove(area, 20, 80, 30, Qt.LeftButton);
            mouseRelease(area, 20, 80);
            compare(committed.count, 0, "changing direction after rejection cannot revive a gesture");
            mousePress(area, 220, 80);
            mouseMove(area, 190, 80, 30, Qt.LeftButton);
            mouseMove(area, 80, 80, 50, Qt.LeftButton);
            wait(160);
            mouseRelease(area, 80, 80);
            compare(committed.count, 1);
            compare(committed.signalArguments[0][0], -1);
        }
        function test_orthogonal_touch_scroll_keeps_the_list() {
            const touch = touchEvent(viewport);
            touch.press(0, viewport, 200, 320).commit();
            wait(20);
            touch.move(0, viewport, 204, 280).commit();
            wait(20);
            touch.move(0, viewport, 208, 200).commit();
            wait(20);
            touch.move(0, viewport, 210, 100).commit();
            wait(20);
            touch.release(0, viewport, 210, 100).commit();
            tryVerify(() => list.contentY > 50);
            compare(listCommitted.count, 0);
            compare(listSwipe.translation, 0);
        }
        function test_disable_during_drag_never_commits_and_recovers() {
            dragTo(230);
            verify(swipe.active);
            swipe.enabled = false;
            compare(swipe.active, false);
            compare(canceled.count, 1);
            compare(root.terminal.visualVelocity, 0, "system cancel carries no fling");
            mouseRelease(area, 230, 80);
            compare(committed.count, 0);
            swipe.enabled = true;
            dragTo(240);
            wait(160);
            mouseRelease(area, 240, 80);
            compare(committed.count, 1);
        }
        function test_idle_cancel_or_disable_does_not_block_the_next_touch() {
            swipe.cancel();
            swipe.enabled = false;
            swipe.enabled = true;
            compare(swipe.rejected, false);
            const touch = touchEvent(area);
            touch.press(0, area, 100, 80).commit();
            wait(20);
            touch.move(0, area, 140, 80).commit();
            wait(20);
            touch.move(0, area, 230, 80).commit();
            wait(20);
            verify(swipe.active);
            touch.release(0, area, 230, 80).commit();
            compare(committed.count, 1);
        }

        function test_abnormal_passive_grab_retirement_preserves_next_press() {
            dragTo(230);
            verify(swipe.active);
            swipe.enabled = false;
            compare(committed.count, 0);
            mouseRelease(area, 230, 80);
            swipe.enabled = true;
            tryCompare(swipe, "tracking", false);
            compare(swipe.rejected, false);
            compare(swipe.primaryPoint, null);
            compare(canceled.count, 1);
            dragTo(230);
            verify(swipe.active);
            mouseRelease(area, 230, 80);
            compare(committed.count, 1);
            compare(canceled.count, 1);
        }

        function test_rejected_sequence_waits_for_all_observers() {
            const touch = touchEvent(area);
            touch.press(0, area, 100, 80).commit();
            wait(20);
            touch.move(0, area, 140, 80).commit();
            wait(20);
            touch.move(0, area, 230, 80).commit();
            wait(20);
            verify(swipe.active);
            touch.stationary(0).press(1, area, 180, 130).commit();
            wait(20);
            if (swipe.pressed) verify(swipe.rejected);
            touch.release(0, area, 230, 80).stationary(1).commit();
            wait(20);
            compare(committed.count, 0);
            if (swipe.pressed) verify(swipe.rejected, "the remaining observer is quarantined");
            touch.release(1, area, 180, 130).commit();
            wait(20);
            tryCompare(swipe, "tracking", false);
            compare(swipe.rejected, false);
            compare(committed.count, 0);
            compare(canceled.count, 1);
            const next = touchEvent(area);
            next.press(0, area, 100, 80).commit();
            wait(20);
            next.move(0, area, 140, 80).commit();
            wait(20);
            next.move(0, area, 230, 80).commit();
            wait(20);
            verify(swipe.active);
            next.release(0, area, 230, 80).commit();
            wait(20);
            compare(committed.count, 1);
        }

        function test_base_input_contract_changes_cancel_held_drag_data() {
            return [
                {tag:"distance", property:"commitDistance", value:160},
                {tag:"minimum-flick", property:"minimumFlickDistance", value:40},
                {tag:"flick-velocity", property:"flickVelocity", value:800},
                {tag:"drag-threshold", property:"dragThreshold", value:20},
                {tag:"accepted-devices", property:"acceptedDevices", value:PointerDevice.TouchScreen}
            ];
        }

        function test_base_input_contract_changes_cancel_held_drag(data) {
            dragTo(230);
            verify(swipe.active);
            swipe[data.property] = data.value;
            verify(!swipe.active);
            mouseRelease(area, 230, 80);
            compare(committed.count, 0);
            compare(canceled.count, 1);
            tryCompare(swipe, "tracking", false);
            compare(swipe.rejected, false);
        }

        function test_resize_cancels_an_active_drag() {
            dragTo(230);
            verify(swipe.active);
            area.width = 440;
            compare(swipe.active, false);
            mouseRelease(area, 230, 80);
            compare(committed.count, 0);
            compare(canceled.count, 1);
        }
        function test_second_finger_cancels_and_does_not_click() {
            const touch = touchEvent(area);
            touch.press(0, area, 100, 80).commit();
            wait(20);
            touch.move(0, area, 140, 80).commit();
            wait(20);
            touch.move(0, area, 230, 80).commit();
            wait(20);
            verify(swipe.active);
            touch.stationary(0).press(1, area, 180, 130).commit();
            wait(20);
            compare(swipe.active, false);
            touch.release(0, area, 230, 80).release(1, area, 180, 130).commit();
            compare(committed.count, 0);
            compare(canceled.count, 1);
            compare(clicked.count, 0);
        }
        function test_touch_swipe_never_activates_button_on_release() {
            const touch = touchEvent(area);
            touch.press(0, area, 100, 80).commit();
            tryCompare(swipe, "pressed", true);
            touch.move(0, area, 135, 80).commit();
            wait(20);
            touch.move(0, area, 240, 80).commit();
            wait(160);
            touch.release(0, area, 240, 80).commit();
            compare(committed.count, 1);
            compare(clicked.count, 0);
            compare(swipe.pressed, false);
        }
        function test_input_sensitivity_changes_detent_and_cancels_old_session() {
            compare(swipe.effectiveCommitDistance, 88);
            compare(swipe.effectiveFlickVelocity, 650);
            swipe.distanceSensitivity = 1.5;
            fuzzyCompare(swipe.effectiveCommitDistance, 88 / 1.5, 0.001);
            dragTo(165);
            verify(swipe.active && swipe.progress === 1);
            wait(180);
            compare(swipe.releaseCandidate, 1);
            mouseRelease(area, 165, 80);
            compare(committed.count, 1);
            swipe.distanceSensitivity = 0.75;
            swipe.flickSensitivity = 1.5;
            fuzzyCompare(swipe.effectiveFlickVelocity, 650 / 1.5, 0.001);
            dragTo(200);
            wait(180);
            verify(swipe.active && swipe.progress < 1);
            compare(swipe.releaseCandidate, 0);
            mouseRelease(area, 200, 80);
            compare(canceled.count, 1);
            dragTo(230);
            verify(swipe.active);
            swipe.distanceSensitivity = 1;
            compare(swipe.active, false);
            mouseRelease(area, 230, 80);
            compare(committed.count, 1);
            compare(canceled.count, 2);
            compare(clicked.count, 0);
        }
        function test_device_specific_policy_uses_actual_event_and_cancels_on_edit() {
            swipe.deviceFactors = {touchDistance: 1.5, touchFlick: 1.5,
                touchpadDistance: 0.75, touchpadFlick: 0.75};
            dragTo(165);
            wait(180);
            compare(swipe.inputDevice, "mouse");
            compare(swipe.effectiveCommitDistance, 88);
            compare(swipe.releaseCandidate, 0);
            mouseRelease(area, 165, 80);
            compare(committed.count, 0);
            const touch = touchEvent(area);
            touch.press(0, area, 100, 80).commit();
            touch.move(0, area, 128, 80).commit();
            wait(20);
            touch.move(0, area, 165, 80).commit();
            tryCompare(swipe, "active", true);
            compare(swipe.inputDevice, "touch");
            fuzzyCompare(swipe.effectiveCommitDistance, 88 / 1.5, 0.001);
            wait(180);
            compare(swipe.releaseCandidate, 1);
            swipe.deviceFactors = {touchDistance: 1.4};
            compare(swipe.active, false);
            touch.release(0, area, 165, 80).commit();
            compare(committed.count, 0);
            compare(canceled.count, 2);
            const next = touchEvent(area);
            next.press(0, area, 100, 80).commit();
            next.move(0, area, 130, 80).commit();
            wait(20);
            next.move(0, area, 180, 80).commit();
            tryCompare(swipe, "active", true);
            wait(180);
            next.release(0, area, 180, 80).commit();
            compare(committed.count, 1);
            compare(clicked.count, 0);
        }
        function test_device_sensitivity_clamps_invalid_values_and_keeps_mouse_neutral() {
            const factors = {touchDistance: 1.5, touchFlick: 0.75,
                touchpadDistance: 0.75, touchpadFlick: 1.5};
            compare(Gesture.deviceSensitivity(1, 1, "mouse", factors), {distance: 1, flick: 1});
            compare(Gesture.deviceSensitivity(1, 1, "touch", factors), {distance: 1.5, flick: 0.75});
            compare(Gesture.deviceSensitivity(1, 1, "touchpad", factors), {distance: 0.75, flick: 1.5});
            compare(Gesture.deviceSensitivity(1.5, 0.75, "touch", factors), {distance: 1.5, flick: 0.75});
            compare(Gesture.deviceSensitivity(NaN, Infinity, "touch", {touchDistance: NaN}), {distance: 1, flick: 1});
        }
        function test_local_sensitivity_changes_distance_not_contact_guards() {
            compare(Gesture.localDetents("pair",1,60).distance,24);
            compare(Gesture.localDetents("three",1).distance,40);
            compare(Gesture.localDetents("corner",1).distance,28);
            compare(Gesture.localSensitivity(NaN),1);
            compare(Gesture.localSensitivity(100),1.5);
            compare(Gesture.localSensitivity(0),0.75);
            const start=[{id:0,x:20,y:40},{id:1,x:80,y:40}];
            const moved=[{id:0,x:29,y:40},{id:1,x:71,y:40}];
            for(const factor of [0.75,1,1.5]){
                let p=Gesture.pairUpdate(Gesture.pairIdle(),start,factor);
                p=Gesture.pairUpdate(p,moved,factor);
                compare(p.candidate,factor===1.5?-1:0);
                compare(Gesture.pairUpdate(p,[],factor).action,p.candidate);
                compare(Gesture.pairUpdate(Gesture.pairUpdate(p,[...moved,{id:2,x:50,y:60}],factor),[],factor).action,0);
            }
        }
        function test_local_corner_requires_inward_diagonal_and_release() {
            const start={id:1,x:12,y:84},end={id:1,x:55,y:41};
            let state=Gesture.cornerUpdate(Gesture.pairIdle(),[start],1,96,96);
            state=Gesture.cornerUpdate(state,[end],1,96,96);
            compare(state.candidate,1);
            compare(state.action,0);
            compare(Gesture.cornerUpdate(state,[],1,96,96).action,1);
            compare(Gesture.cornerUpdate(Gesture.cornerUpdate(state,[start],1,96,96),[],1,96,96).action,0);
            compare(Gesture.cornerUpdate(Gesture.cornerUpdate(state,[end,{id:2,x:40,y:20}],1,96,96),[],1,96,96).action,0);
            compare(Gesture.cornerUpdate(Gesture.cornerUpdate(state,[{id:1,x:60,y:80}],1,96,96),[],1,96,96).action,0);
            compare(Gesture.cornerUpdate(Gesture.pairIdle(),[{id:1,x:60,y:84}],1,96,96).stage,"blocked");
            const g=Gesture.contactPadGeometry(1000,800,260,480,12,true);
            verify(g.available && g.x+g.width<=260-12 && g.y+g.height<=788);
            compare(Gesture.contactPadGeometry(400,800,12,376,12,true).available,false);
        }
        function test_triple_swipe_coherence_reversal_and_release_policy() {
            function points(dx,dy) { return [0,1,2].map(i=>({id:i,x:30+i*24+dx,y:40+dy})); }
            const start=points(0,0), right=points(50,0), left=points(-50,0);
            let s=Gesture.tripleUpdate(Gesture.pairIdle(),start.slice(0,1));
            s=Gesture.tripleUpdate(s,start.slice(0,2));
            s=Gesture.tripleUpdate(s,start);
            s=Gesture.tripleUpdate(s,right);
            compare(s.candidate,1);
            s=Gesture.tripleUpdate(s,points(5,0));
            compare(s.candidate,0);
            s=Gesture.tripleUpdate(s,left);
            compare(s.candidate,-1);
            let release=Gesture.tripleUpdate(s,left.slice(0,2));
            compare(release.action,0);
            release=Gesture.tripleUpdate(release,left.slice(0,1));
            compare(release.action,0);
            compare(Gesture.tripleUpdate(release,[]).action,-1);
            compare(Gesture.tripleUpdate(Gesture.tripleUpdate(release,left.slice(0,2)),[]).action,0);
            compare(Gesture.tripleUpdate(Gesture.tripleUpdate(s,left.concat([{id:9,x:0,y:0}])),[]).action,0);
            compare(Gesture.tripleUpdate(s,points(50,50)).candidate,0);
            let spread=points(50,0); spread[0].x-=45;
            compare(Gesture.tripleUpdate(s,spread).candidate,0);
        }
        function test_pair_policy_requires_both_releases_and_rejects_extra_contacts() {
            function point(id,x,y) { return {id:id,x:x,y:y}; }
            const a = point(1,0,0), b = point(2,60,0), c = point(3,30,30);
            let s = Gesture.pairUpdate(Gesture.pairIdle(), [a]);
            s = Gesture.pairUpdate(s, [a,b]);
            compare(s.candidate, 0);
            s = Gesture.pairUpdate(s, [point(1,-20,0),point(2,80,0)]);
            compare(s.candidate, 1);
            s = Gesture.pairUpdate(s, [b]);
            compare(s.action, 0);
            compare(Gesture.pairUpdate(s, []).action, 1);
            // A lifted original contact reappearing while the other is gone
            // is still replacement, even though its ID was initially valid.
            compare(Gesture.pairUpdate(Gesture.pairUpdate(s,[a]),[]).action,0);
            compare(Gesture.pairUpdate(Gesture.pairUpdate(s, [b,c]), []).action, 0);
            s = Gesture.pairUpdate(Gesture.pairIdle(), [a,b]);
            s = Gesture.pairUpdate(s, [point(1,20,0),point(2,40,0)]);
            compare(s.candidate, -1);
            compare(Gesture.pairUpdate(Gesture.pairUpdate(s, [a,b,c]), []).action, 0);
            compare(Gesture.pairUpdate(Gesture.pairUpdate(s, [a,b]), []).action, 0);
            compare(Gesture.pairUpdate(Gesture.pairBlocked(), []).action, 0);
        }
        function test_rapid_alternating_pointer_sessions_never_double_dispatch() {
            let seed = 317;
            let expectedCommit = 0, expectedCancel = 0;
            for (let n = 0; n < 20; ++n) {
                seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
                const sign = (seed & 1) ? -1 : 1;
                const x = 240;
                const target = x + sign * 130;
                mousePress(area, x, 80);
                mouseMove(area, x + sign * 40, 80, 10, Qt.LeftButton);
                mouseMove(area, target, 80, 10, Qt.LeftButton);
                verify(swipe.active);
                if (n % 3 === 0) {
                    swipe.enabled = false;
                    expectedCancel++;
                } else if (n % 3 === 1) {
                    swipe.cancel();
                    expectedCancel++;
                } else expectedCommit++;
                mouseRelease(area, target, 80);
                swipe.enabled = true;
                compare(committed.count, expectedCommit);
                compare(canceled.count, expectedCancel);
                compare(swipe.active, false);
                compare(swipe.translation, 0);
                compare(clicked.count, 0);
            }
            mouseClick(area, 240, 80);
            compare(clicked.count, 1);
        }
        function test_recorded_input_interpolates_and_preserves_held_pause() {
            const samples = [{time: 0, distance: 0}, {time: 20, distance: 40},
                {time: 40, distance: 80}, {time: 200, distance: 80}];
            compare(Gesture.recordedTranslation(samples, -5), 0);
            compare(Gesture.recordedTranslation(samples, 10), 20);
            compare(Gesture.recordedTranslation(samples, 30), 60);
            compare(Gesture.recordedTranslation(samples, 100), 80);
            compare(Gesture.recordedTranslation(samples, 400), 80);
            compare(Gesture.recordedVisualVelocity(samples, 32), 0);
            const fresh = [{time: 0, distance: 0}, {time: 20, distance: 10}, {time: 40, distance: 40}];
            verify(Gesture.recordedVisualVelocity(fresh, 8) > Gesture.recordedVisualVelocity(fresh, 80));
        }
        function test_visual_velocity_handles_bursts_reversals_and_pause() {
            compare(Gesture.visualVelocitySample(0, 16, 0), 2000);
            compare(Gesture.visualVelocitySample(2000, -16, 8), -2000);
            const quick = Gesture.visualVelocitySample(200, 16, 16, 8);
            const smooth = Gesture.visualVelocitySample(200, 16, 16, 80);
            verify(quick > smooth && smooth > 200);
            compare(Gesture.visualVelocitySample(2000, -16, 8, 80), -2000);
            compare(Gesture.visualVelocitySample(2000, 500, 1) <= 4000, true);
            compare(Gesture.visualVelocitySample(2000, 20, -1), 0);
            compare(Gesture.visualVelocitySample(2000, 20, 151), 0);
            compare(Gesture.releaseVisualVelocity(1200, 24), 1200);
            compare(Gesture.releaseVisualVelocity(1200, 62), 600);
            compare(Gesture.releaseVisualVelocity(-1200, 62), -600);
            compare(Gesture.releaseVisualVelocity(1200, 100), 0);
            let previous = 1200;
            for (let age = 0; age <= 100; age++) {
                const speed = Gesture.releaseVisualVelocity(1200, age);
                verify(speed <= previous && speed >= 0);
                previous = speed;
            }
        }
        function test_flick_policy_uses_direction_and_minimum_travel() {
            compare(Gesture.commitDirection(40, 900, 0, 88, 28, 650), 1, "a deliberate short flick completes");
            compare(Gesture.commitDirection(-40, -900, 0, 88, 28, 650), -1);
            compare(Gesture.commitDirection(10, 2000, 0, 88, 28, 650), 0, "jitter cannot become a flick");
            compare(Gesture.commitDirection(40, 0, 0, 88, 28, 650), 0, "a stopped short drag snaps back");
            compare(Gesture.commitDirection(120, -900, 0, 88, 28, 650), 0, "a strong reversal cancels");
            compare(Gesture.commitDirection(-120, 0, 1, 88, 28, 650), 0, "a forbidden direction cannot commit");
        }
    }
}
