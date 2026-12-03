// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell

// C9: textured finishes and shadows are cached rasters. Colour fades, sheet
// resizes and press depth must not repaint them on every frame.
Item {
    id: root
    width: 600
    height: 400
    Shell.Config { id: config }
    Component {
        id: buttonComponent
        Shell.PressSurface { x: 40; y: 40; width: 200; height: 64; theme: config; raised: true }
    }
    SignalSpy { id: finishPaints; signalName: "paint" }
    SignalSpy { id: shadowPaints; signalName: "paint" }
    NumberAnimation { id: grow; property: "width"; from: 200; to: 420; duration: 400 }
    TestCase {
        name: "MaterialPaint"
        when: windowShown
        function init() {
            config.applyOptions(config.normalized({material: "pudding", animationsEnabled: true, reducedMotion: false,
                                                  motionStrength: 1, motionDistance: 12}));
        }
        function make() {
            const surface = createTemporaryObject(buttonComponent, root);
            verify(surface !== null);
            const finish = findChild(surface, "materialFinish");
            verify(finish !== null && finish.visible, "the textured finish is drawn");
            finishPaints.target = finish;
            tryVerify(() => finish.available);
            wait(200);
            finishPaints.clear();
            return surface;
        }
        function test_colour_fade_does_not_repaint_the_finish() {
            const surface = make();
            surface.hovered = true;
            wait(400);
            surface.hovered = false;
            wait(400);
            surface.pressed = true;
            wait(300);
            surface.pressed = false;
            wait(400);
            verify(finishPaints.count <= 1, "repainted " + finishPaints.count + " times for colour changes");
        }
        function test_resize_animation_repaints_a_few_times_and_ends_exact() {
            const surface = make();
            grow.target = surface;
            grow.restart();
            tryCompare(grow, "running", false, 2000);
            wait(200);
            verify(finishPaints.count >= 1, "the final size is painted");
            verify(finishPaints.count <= 8, "repainted " + finishPaints.count + " times in a 400 ms resize");
            const finish = findChild(surface, "materialFinish");
            compare(finish.width, 420);
        }
        function test_press_depth_repaints_the_shadow_in_steps() {
            const surface = make();
            let shadow = null;
            for (const child of surface.children)
                for (const inner of (child.item ? [child.item] : []))
                    if (inner.depth !== undefined) shadow = inner;
            verify(shadow !== null, "raised surfaces cast a shadow");
            shadowPaints.target = findChild(shadow, "shadowRaster");
            shadowPaints.clear();
            surface.pressed = true;
            wait(400);
            surface.pressed = false;
            wait(600);
            verify(shadowPaints.count <= 12, "shadow repainted " + shadowPaints.count + " times for one press");
        }
    }
}
