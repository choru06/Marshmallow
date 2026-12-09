// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 320
    height: 240
    Component {
        id: specimen
        Shell.SquircleSurface {
            width: 168; height: 96; radius: 14
            color: "#fff6ee"; stroke: "#934358"; strokeWidth: 2
        }
    }
    TestCase {
        name: "Squircle"
        when: windowShown
        function test_geometry_survives_resize_and_collapse() {
            const surface = createTemporaryObject(specimen, root);
            verify(surface !== null);
            const shape = findChild(surface, "squircleShape");
            verify(shape !== null);
            compare(surface.r, 14);
            compare(surface.inset, 1);
            verify(waitForRendering(surface));
            surface.width = 18;
            compare(surface.r, 8);
            compare(surface.edgeRight, 17);
            surface.width = 0;
            compare(surface.effectiveStroke, 0);
            compare(surface.r, 0);
            compare(shape.visible, false);
            surface.width = 168;
            compare(shape.visible, true);
            surface.radius = 0;
            compare(surface.r, 0);
            surface.radius = 1000;
            compare(surface.r, 47);
            verify(waitForRendering(surface));
        }
    }
}
