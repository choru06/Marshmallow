// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Layouts
import QtTest
import "shell" as Shell
import "shell/RowCapsule.js" as Capsule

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
        function roundedArea(width, height, radius) {
            return width * height - (4 - Math.PI) * radius * radius;
        }
        function verifyBounds(p) {
            const topLeft = p.face.mapToItem(p.track, 0, 0);
            const bottomRight = p.face.mapToItem(p.track, p.face.width, p.face.height);
            verify(topLeft.x >= 1.99 && topLeft.y >= 0, "face stays inside the track");
            verify(bottomRight.x <= p.track.width - 1.99 && bottomRight.y <= p.track.height);
            compare(p.face.radius, p.face.height / 2);
            fuzzyCompare(roundedArea(p.face.width, p.face.height, p.face.radius),
                         Math.PI * 12 * 12, 0.01, "painted capsule area stays constant");
        }
        function test_pose_geometry_and_overshoot() {
            for (const strength of [0, 0.035, 0.16]) {
                for (let position = -12; position <= 40; position += 0.5) {
                    const pose = Capsule.pose(position, 52, 24, strength);
                    verify(pose.width >= 24 && pose.width <= 24 * 1.22);
                    verify(pose.height > 0 && pose.height <= 24);
                    fuzzyCompare(roundedArea(pose.width, pose.height, pose.height / 2),
                                 Math.PI * 12 * 12, 0.0001);
                    verify(pose.x >= 1.999);
                    verify(pose.x + pose.width <= 50.001);
                }
            }
            compare(Capsule.pose(4, 52, 24, 0.16).width, 24);
            verify(Capsule.pose(14, 52, 24, 0.16).width > 24 * 1.2);
            compare(Capsule.pose(24, 52, 24, 0.16).width, 24);
        }
        function test_interrupted_switch_snaps_to_its_target_data() {
            return [{tag: "hidden", propertyName: "visible"},
                    {tag: "disabled", propertyName: "enabled"}];
        }
        function test_interrupted_switch_snaps_to_its_target(data) {
            const p = parts();
            row.current = true;
            tryVerify(() => p.face.width > 24.2, 1500);
            failOnWarning(/setRunning\(\) cannot be used on non-root animation nodes/);
            row[data.propertyName] = false;
            compare(p.knob.x, 24);
            compare(p.face.width, 24);
            compare(p.face.height, 24);
            wait(64);
            compare(p.knob.x, 24, "the interrupted animation no longer writes to the knob");
            compare(clicks.count, 0);
        }
        function test_resize_reprojects_the_same_painted_phase_without_a_snap() {
            const p=parts();
            verify(p.knob.elastic);
            // Freeze a representative in-flight pose without clock jitter;
            // the real click/reversal tests below exercise the animation.
            p.knob.paintedPhase=0.37;
            try {
                for (const w of [52,32,16,80,52]) {
                    p.track.Layout.minimumWidth=0;
                    p.track.Layout.maximumWidth=w;
                    p.track.Layout.preferredWidth=w;
                    p.track.Layout.minimumWidth=w;
                    tryCompare(p.track,"width",w);
                    fuzzyCompare(p.knob.paintedPhase,0.37,0.00001);
                    fuzzyCompare(p.knob.x,Capsule.position(w,24,0.37,false,p.track.height),0.01);
                    const x=p.knob.x+p.face.x;
                    verify(x>=-0.01 && x+p.face.width<=w+0.01);
                    verify(p.face.height<=p.track.height+0.01);
                }
                compare(clicks.count,0);
                compare(row.current,false);
            } finally {
                p.track.Layout.minimumWidth=0;
                p.track.Layout.maximumWidth=Infinity;
                p.track.Layout.preferredWidth=52;
                p.knob.syncPhase(true);
            }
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
