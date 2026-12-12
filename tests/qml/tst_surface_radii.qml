// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell

Item {
    id: root
    width: 480
    height: 640

    Shell.Config { id: config }
    Component {
        id: segments
        Shell.Segmented {
            theme: config
            width: 360
            height: 48
            options: [["a", "낮"], ["b", "밤"], ["c", "자동"]]
            current: "a"
        }
    }
    Component {
        id: panel
        Shell.Group {
            theme: config
            width: 360
            Shell.ListRow { objectName: "mode"; theme: config; text: "화면"; toggle: true }
            Shell.ListRow { theme: config; text: "꾸미기"; divider: false }
        }
    }
    Component {
        id: row
        Shell.ListRow { theme: config; width: 360; text: "설정" }
    }
    Component {
        id: field
        Shell.ToolField { theme: config; width: 320; height: 52; label: "검색" }
    }
    Component {
        id: adjust
        Shell.AdjustRow {
            theme: config
            width: 420
            title: "둥글기"
            keyName: "curve"
            value: 16
            minimum: 8
            maximum: 40
            increment: 1
        }
    }
    Component {
        id: level
        Shell.LevelBar { theme: config; width: 400; adaptiveLabel: true; label: "음량"; level: 50 }
    }

    TestCase {
        name: "SurfaceRadii"
        when: windowShown

        function init() {
            failOnWarning(/.*/);
            config.applyOptions(config.normalized({animationsEnabled: false, surfaceRoundness: 24}));
        }
        function setRadii(panelRadius, controlRadius) {
            config.surfaceRadii = {panel: panelRadius, control: controlRadius, dock: -1, widget: -1};
        }
        function make(component) {
            const item = createTemporaryObject(component, root);
            verify(!!item, "Component exists");
            return item;
        }
        function part(item, name) {
            const child = findChild(item, name);
            verify(!!child, "Object exists");
            return child;
        }

        function test_segment_edges_follow_the_track_and_actual_insets() {
            const track = make(segments);
            const thumb = part(track, "segmentedIndicator");
            const edge = part(track, "segmentedIndicatorHairline");
            const last = part(track, "segmentOption_2");
            const face = part(last, "segmentFace");
            const focus = part(last, "segmentFocusRing");
            last.forceActiveFocus(Qt.TabFocusReason);
            tryCompare(focus, "visible", true);
            for (const [control, outer, inner, ring] of [[-1, 12, 8, 11], [8, 8, 4, 7],
                    [17, 17, 13, 16], [40, 24, 20, 23]]) {
                setRadii(9, control);
                compare(track.radius, outer);
                compare(thumb.radius, inner);
                compare(edge.radius, inner);
                compare(face.radius, inner);
                compare(focus.radius, ring);
            }
            track.width = 90;
            compare(thumb.radius, 11);
            compare(face.radius, 11);
            compare(focus.radius, 14);
            track.width = 0;
            compare(thumb.radius, 0);
            compare(focus.radius, 0);
        }

        function test_group_rows_use_the_actual_panel_edge_but_keep_the_switch_round() {
            const group = make(panel);
            const toggle = part(group, "mode");
            const face = part(toggle, "listRowFace");
            const focus = part(toggle, "listRowFocusRing");
            const track = part(toggle, "modeTrack");
            const knob = part(toggle, "modeKnobFace");
            tryVerify(() => toggle.width > 0 && track.width > 0 && group.height >= 112);
            setRadii(18, 8);
            compare(group.radius, 18);
            compare(face.radius, 14);
            compare(focus.radius, 17);
            setRadii(8, 40);
            compare(group.radius, 8);
            compare(face.radius, 4);
            compare(focus.radius, 7);
            compare(track.radius, 16);
            compare(knob.radius, 12);
            setRadii(40, 8);
            compare(group.radius, 40);
            compare(face.radius, face.height / 2);
            compare(focus.radius, focus.height / 2);
        }

        function test_ungrouped_row_and_field_follow_control_inheritance() {
            const face = part(make(row), "listRowFace");
            const well = make(field).background;
            const lip = part(well, "toolWellLip");
            for (const [global, control, expected] of [[8, -1, 8], [14, -1, 10],
                    [40, -1, 12], [40, 8, 8], [8, 19, 19]]) {
                config.surfaceRoundness = global;
                setRadii(32, control);
                compare(face.radius, expected);
                compare(well.radius, expected);
                compare(lip.radius, expected - 2);
            }
            setRadii(8, 40);
            compare(well.radius, 26);
            compare(lip.radius, 24);
        }

        function test_row_creates_only_the_graphics_for_its_current_action() {
            const action = make(row);
            action.objectName = "setting";
            verify(!!part(action, "shellGlyphImage").source);
            verify(!findChild(action, "settingKnob"));
            action.toggle = true;
            action.current = true;
            tryCompare(part(action, "settingKnob"), "x", 24);
            verify(!findChild(action, "shellGlyphImage"));
            action.symbol = "home";
            tryVerify(() => !!findChild(action, "shellGlyphImage"));
            action.toggle = false;
            tryVerify(() => !findChild(action, "settingKnob"));
        }

        function test_adjust_focus_follows_control_without_reshaping_the_rail() {
            const item = make(adjust);
            const slider = part(item, "curveSlider");
            const focus = part(item, "curveFocusRing");
            const rail = part(item, "curveRail");
            const knob = part(item, "curveFoamFace");
            tryVerify(() => rail.width > 48);
            slider.forceActiveFocus(Qt.TabFocusReason);
            setRadii(32, 9);
            compare(focus.radius, 9);
            compare(focus.border.width, 2);
            setRadii(8, 40);
            compare(focus.radius, 24);
            compare(rail.radius, 3);
            compare(knob.radius, 11);
        }

        function test_level_track_stays_round_with_a_separate_header() {
            setRadii(40, 8);
            const bar = make(level);
            const fill = part(bar, "levelFill");
            compare(bar.background.radius, 24);
            compare(fill.radius, 24);
            bar.width = 200;
            tryCompare(bar, "stackedLabel", true);
            compare(bar.background.radius, 8);
            compare(fill.radius, 24);
            setRadii(8, 17);
            compare(bar.background.radius, 17);
            bar.level = 1;
            compare(fill.radius, 1);
        }
    }
}
