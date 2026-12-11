// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell

Item {
    id: root
    width: 360
    height: 240

    Component {
        id: workspaceComponent
        Item {
            property alias config: config
            property alias preview: preview
            Shell.Config { id: config }
            Shell.ThemePreview {
                id: preview
                width: 320
                height: 200
                theme: config
                values: ({appearanceMode: "light", flavour: "Strawberry", material: "porcelain",
                    surfaceMaterials: {panel: "glass", dock: "translucent", widget: "glass", control: "glass"},
                    surfaceRadii: {panel: 11, dock: 10, widget: 9, control: 8},
                    opacityPercent: 96, highContrast: false, reduceTransparency: false})
            }
        }
    }

    TestCase {
        name: "PreviewBackdropPolicy"
        when: windowShown
        property var workspace
        property var preview

        function init() {
            failOnWarning(/.*/);
            workspace = createTemporaryObject(workspaceComponent, root);
            verify(workspace !== null);
            preview = workspace.preview;
        }

        function setValues(changes) {
            preview.values = Object.assign({}, preview.values, changes);
        }

        function surface(role) {
            const names = {panel: "previewPanel", dock: "previewDock", widget: "previewWidget", control: "previewControl"};
            const item = findChild(preview, names[role]);
            verify(item !== null, role + " specimen exists");
            return item;
        }

        function test_stored_96_uses_native_alpha_data() {
            const rows = [];
            for (const mode of ["light", "dark"])
                for (const backdrop of ["black", "white"])
                    for (const panel of ["glass", "translucent"])
                        rows.push({tag: mode + "_" + backdrop + "_" + panel, mode: mode, backdrop: backdrop, panel: panel});
            return rows;
        }

        function test_stored_96_uses_native_alpha(data) {
            setValues({appearanceMode: data.mode,
                surfaceMaterials: {panel: data.panel, dock: data.panel === "glass" ? "translucent" : "glass",
                    widget: "glass", control: "glass"}});
            preview.backdropSample = data.backdrop;
            for (const role of ["panel", "dock"])
                fuzzyCompare(surface(role).color.a, 0.84, 0.005, role + " mirrors bounded native acrylic");
            for (const role of ["widget", "control"])
                compare(surface(role).color.a, 1, role + " has no native backdrop");
        }

        function test_lower_opacity_stays_bounded_data() {
            return [{tag: "black_82", backdrop: "black", opacity: 82, panel: 0.82, dock: 0.82},
                {tag: "white_82", backdrop: "white", opacity: 82, panel: 0.82, dock: 0.82},
                {tag: "black_90", backdrop: "black", opacity: 90, panel: 0.82, dock: 0.84},
                {tag: "white_90", backdrop: "white", opacity: 90, panel: 0.82, dock: 0.84}];
        }

        function test_lower_opacity_stays_bounded(data) {
            setValues({opacityPercent: data.opacity});
            preview.backdropSample = data.backdrop;
            fuzzyCompare(surface("panel").color.a, data.panel, 0.005);
            fuzzyCompare(surface("dock").color.a, data.dock, 0.005);
        }

        function test_high_contrast_alone_is_opaque_data() {
            return [{tag: "black_draft", backdrop: "black", inherited: false},
                {tag: "white_draft", backdrop: "white", inherited: false},
                {tag: "black_inherited", backdrop: "black", inherited: true},
                {tag: "white_inherited", backdrop: "white", inherited: true}];
        }

        function test_high_contrast_alone_is_opaque(data) {
            preview.backdropSample = data.backdrop;
            if (data.inherited) {
                workspace.config.highContrast = true;
                const values = Object.assign({}, preview.values);
                delete values.highContrast;
                preview.values = values;
            } else {
                setValues({highContrast: true});
            }
            compare(preview.sampleTheme.reduceTransparency, false);
            for (const role of ["panel", "dock", "widget", "control"])
                compare(surface(role).color.a, 1, role + " respects high contrast alone");
        }

        function test_reduce_transparency_is_opaque_data() {
            return [{tag: "black", backdrop: "black"}, {tag: "white", backdrop: "white"}];
        }

        function test_reduce_transparency_is_opaque(data) {
            preview.backdropSample = data.backdrop;
            setValues({reduceTransparency: true});
            compare(preview.sampleTheme.highContrast, false);
            for (const role of ["panel", "dock", "widget", "control"])
                compare(surface(role).color.a, 1);
        }

        function test_missing_backdrop_and_opaque_material_stay_solid() {
            preview.backdropSample = "opaque";
            for (const role of ["panel", "dock", "widget", "control"])
                compare(surface(role).color.a, 1);
            preview.backdropSample = "black";
            for (const role of ["panel", "dock", "widget", "control"])
                compare(preview.sampleTheme.surfaceColor(false, role).a, 1);
            setValues({surfaceMaterials: {panel: "porcelain", dock: "milk", widget: "glass", control: "glass"}});
            compare(surface("panel").color.a, 1);
            compare(surface("dock").color.a, 1);
        }

        function test_styled_gallery_keeps_stored_alpha_materials_and_radii() {
            compare(preview.backdropSample, "styled");
            const snapshots = {};
            for (const role of ["panel", "dock", "widget", "control"]) {
                const item = surface(role);
                fuzzyCompare(item.color.a, 0.96, 0.005, role + " keeps gallery opacity");
                compare(item.finish, preview.values.surfaceMaterials[role]);
                compare(item.radius, preview.values.surfaceRadii[role]);
                snapshots[role] = {color: item.color, finish: item.finish, radius: item.radius};
            }
            preview.backdropSample = "white";
            for (const role of ["panel", "dock", "widget", "control"]) {
                const item = surface(role), before = snapshots[role];
                fuzzyCompare(item.color.r, before.color.r, 0.005);
                fuzzyCompare(item.color.g, before.color.g, 0.005);
                fuzzyCompare(item.color.b, before.color.b, 0.005);
                compare(item.finish, before.finish);
                compare(item.radius, before.radius);
            }
            preview.backdropSample = "styled";
            for (const role of ["panel", "dock", "widget", "control"])
                compare(surface(role).color, snapshots[role].color);
        }
    }
}
