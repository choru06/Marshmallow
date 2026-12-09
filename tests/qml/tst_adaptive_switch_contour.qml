// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Layouts
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 480
    height: 240
    Shell.Config { id: theme }
    Shell.ListRow {
        id: row
        objectName: "adaptivePearl"
        width: 340
        theme: theme
        toggle: true
        text: "전환"
        onClicked: current = !current
    }
    TestCase {
        name: "AdaptiveSwitchContour"
        when: windowShown
        function test_constrained_track_and_fixed_row_activation() {
            failOnWarning(/.*/);
            theme.applyOptions(theme.normalized({animationsEnabled:false}));
            const track = findChild(row,"adaptivePearlTrack");
            const knob = findChild(row,"adaptivePearlKnob");
            const face = findChild(row,"adaptivePearlKnobFace");
            verify(track && knob && face);
            for (const mirrored of [false,true]) {
                row.LayoutMirroring.enabled = mirrored;
                for (const w of [52,32,16]) {
                    track.Layout.minimumWidth = 0;
                    track.Layout.maximumWidth = w;
                    track.Layout.preferredWidth = w;
                    track.Layout.minimumWidth = w;
                    tryCompare(track,"width",w);
                    for (const checked of [false,true]) {
                        row.current = checked;
                        wait(0);
                        const left=knob.x+face.x;
                        verify(left>=-0.01 && left+face.width<=track.width+0.01);
                        verify(face.height<=track.height+0.01);
                        fuzzyCompare(face.width,knob.width,0.01);
                        const prior=row.current;
                        mouseClick(row,Math.round(row.width/2),Math.round(row.height/2));
                        compare(row.current,!prior);
                    }
                }
            }
        }
    }
}
