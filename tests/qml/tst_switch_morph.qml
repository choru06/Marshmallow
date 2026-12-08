// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 480
    height: 200
    TestTheme { id: theme }
    Shell.ListRow {
        id: row
        objectName: "jellySwitch"
        x: 20
        y: 20
        width: 400
        theme: theme
        text: "스위치"
        toggle: true
        onClicked: current = !current
    }
    SignalSpy { id: clicks; target: row; signalName: "clicked" }
    TestCase {
        name: "SwitchMorph"
        when: windowShown
        function init() {
            theme.animationsEnabled = false;
            theme.reducedMotion = false;
            theme.motionStrength = 1;
            theme.motionDistance = 12;
            theme.speed = 0.5;
            row.enabled = true;
            row.visible = true;
            row.current = false;
            root.forceActiveFocus(Qt.OtherFocusReason);
            clicks.clear();
            wait(0);
            theme.animationsEnabled = true;
        }
        function parts() {
            const track = findChild(row, "jellySwitchTrack");
            const knob = findChild(row, "jellySwitchKnob");
            const face = findChild(row, "jellySwitchKnobFace");
            verify(track !== null && knob !== null && face !== null);
            return {track: track, knob: knob, face: face};
        }
        function verifyBounds(p) {
            const topLeft = p.face.mapToItem(p.track, 0, 0);
            const bottomRight = p.face.mapToItem(p.track, p.face.width, p.face.height);
            verify(topLeft.x >= 1.99 && topLeft.y >= 0, "face stays inside the track");
            verify(bottomRight.x <= p.track.width - 1.99 && bottomRight.y <= p.track.height);
            fuzzyCompare(p.face.width * p.face.height, 24 * 24, 0.01, "area stays constant");
        }
        function test_pose_geometry_and_overshoot() {
            const p = parts();
            for (const strength of [0, 0.035, 0.16]) {
                for (let position = -12; position <= 40; position += 0.5) {
                    const pose = p.knob.paintPose(position, 52, 24, strength);
                    verify(pose.scaleX >= 1 && pose.scaleX <= 1.22);
                    fuzzyCompare(pose.scaleX * pose.scaleY, 1, 0.0001);
                    verify(pose.x + 12 - 12 * pose.scaleX >= 1.999);
                    verify(pose.x + 12 + 12 * pose.scaleX <= 50.001);
                }
            }
            compare(p.knob.paintPose(4, 52, 24, 0.16).scaleX, 1);
            verify(p.knob.paintPose(14, 52, 24, 0.16).scaleX > 1.2);
            compare(p.knob.paintPose(24, 52, 24, 0.16).scaleX, 1);
        }
        function test_actual_click_stretches_and_reversal_settles() {
            const p = parts();
            const origin = row.mapToItem(root, 0, 0);
            verify(p.knob.elastic);
            mouseClick(row, 40, row.height / 2);
            compare(row.current, true);
            compare(clicks.count, 1);
            tryVerify(() => p.face.width > 24.2, 1500, "the real spring stretches the painted face");
            verifyBounds(p);
            mouseClick(row, 40, row.height / 2);
            compare(row.current, false);
            compare(clicks.count, 2);
            verifyBounds(p);
            tryCompare(p.knob, "x", 4, 2000);
            fuzzyCompare(p.face.width, 24, 0.01);
            fuzzyCompare(p.face.height, 24, 0.01);
            compare(row.mapToItem(root, 0, 0), origin);
            compare(row.width, 400);
            verify(row.height >= 48);
        }
        function test_reduced_motion_and_disabled_face_are_round() {
            const p = parts();
            row.current = true;
            tryVerify(() => p.face.width > 24.2, 1500);
            theme.reducedMotion = true;
            tryCompare(p.knob, "x", 24);
            compare(p.face.width, 24);
            compare(p.face.height, 24);
            compare(p.knob.elastic, false);
            verifyBounds(p);
            theme.reducedMotion = false;
            row.enabled = false;
            row.current = false;
            compare(p.knob.elastic, false);
            compare(p.face.width, 24);
            compare(p.face.mapToItem(p.track, 0, 0).x, 4);
            compare(clicks.count, 0, "external state changes never emit a click");
        }
    }
}
