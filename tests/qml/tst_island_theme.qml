// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell

TestCase {
    id: test
    name: "IslandWithRealTheme"
    when: windowShown
    width: 640
    height: 640
    visible: true

    // Use Config's real FontLoaders and fontAxes(), not the no-op theme used by
    // service-independent interaction tests. Font subproperties share QFont
    // notifications, so reading font.weight from a font.variableAxes binding
    // can otherwise go unnoticed until the bundled fonts finish loading.
    Shell.Config { id: config }
    QtObject {
        id: countdown
        property bool running: true
        property bool paused: false
        property bool finished: false
        property bool focus: true
        property bool lastWasFocus: false
        property int remaining: 1294
        property real progress: 0.14
        function add(minutes) {}
        function togglePause() {}
        function cancel() {}
    }
    QtObject {
        id: sampleMedia
        property bool present: true
        property bool playing: true
        property string title: "번들 한글 글꼴 확인"
        property string artist: "마시멜로"
        property string identity: "테스트 재생기"
        property bool canToggle: true
        property bool canPrevious: true
        property bool canNext: true
        property bool positionSupported: true
        property int playerCount: 2
        property real position: 87
        property real duration: 245
        function toggle() {}
        function previous() {}
        function next() {}
        function cyclePlayer() {}
    }
    Component {
        id: islandComponent
        Shell.Island {
            theme: config
            timer: countdown
            media: sampleMedia
            notice: "충전 중 · 82%"
            level: 65
            availableWidth: 400
            availableHeight: 560
        }
    }
    function init() {
        failOnWarning(/.*/);
        config.applyOptions(config.normalized({appearanceMode: "light", animationsEnabled: false,
            islandAutoCollapseSeconds: 0}));
        tryCompare(config, "roundedFontReady", true, 3000);
    }
    function test_bundled_fonts_render_without_binding_loops_data() {
        return [{tag: "rounded", choice: "rounded", family: "NanumSquareRound"},
                {tag: "variable_suit", choice: "suit", family: "SUIT Variable"}];
    }
    function test_bundled_fonts_render_without_binding_loops(data) {
        config.setOption("fontChoice", data.choice);
        findChild(config, "settingsStore").finishSave();
        tryCompare(config, "fontFamily", data.family, 3000);
        if (data.choice === "suit") compare(config.fontAxes(Font.Bold).wght, Font.Bold);
        else compare(Object.keys(config.fontAxes(Font.Bold)).length, 0);
        const island = createTemporaryObject(islandComponent, test, {x: 24, y: 24});
        verify(island !== null);
        island.expand();
        verify(waitForRendering(island));
        tryVerify(() => island.targetHeight > 300 && island.targetHeight <= 560, 1000,
            "expanded height: " + island.targetHeight + ", timer: " + island.hasTimer + ", media: " + island.hasMedia);
        verify(island.hasTimer && island.hasMedia);
        // Exercise a live font change with the expanded labels still loaded.
        config.setOption("fontChoice", data.choice === "rounded" ? "suit" : "rounded");
        findChild(config, "settingsStore").finishSave();
        tryCompare(config, "fontFamily", data.choice === "rounded" ? "SUIT Variable" : "NanumSquareRound");
        verify(waitForRendering(island));
    }
}
