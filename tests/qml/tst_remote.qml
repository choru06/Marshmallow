// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell
import "shell" as Shell

Item {
    id: root
    width: 900
    height: 900

    EverydayTheme { id: sampleTheme }

    QtObject {
        id: mockRemote
        property bool available: true
        property bool keyringAvailable: true
        property bool brightnessAvailable: true
        property bool loading: false
        property bool saving: false
        property bool probedOnce: true
        property string phase: "idle"
        readonly property bool active: phase !== "idle"
        readonly property bool connected: phase === "connected"
        property string activeServer: ""
        property string activeMonitor: ""
        property int activeDpi: 0
        property string activeCodec: ""
        property int activeBrightness: -1
        property string statusText: ""
        property string errorMessage: ""
        property var monitors: [
            {output: "eDP-2", label: "내장 화면", primary: true, width: 1920, height: 1200,
             logicalWidth: 1600, logicalHeight: 1000, scale: 1.2, hdr: "incapable",
             brightness: 100, sdlId: "3", recommendedDpi: 125},
            {output: "DP-1", label: "LG FHD", primary: false, width: 1920, height: 1080,
             logicalWidth: 1920, logicalHeight: 1080, scale: 1.0, hdr: "incapable",
             brightness: 100, sdlId: "4", recommendedDpi: 100}
        ]
        property var profiles: [
            {id: "rdp-home", name: "집 윈도우", server: "192.168.0.10:3389", username: "tester",
             monitor: "eDP-2", fullscreen: true, dpiScale: 0, codec: "rfx",
             hdrCompensate: true, hdrBrightness: 65, grabKeyboard: true,
             clipboard: true, audio: true, hasSecret: true}
        ]
        property var calls: []
        function refresh() { calls.push({fn: "refresh"}); }
        function saveProfile(profile, password, savePassword) {
            calls.push({fn: "save", profile: profile, password: password, savePassword: savePassword});
        }
        function deleteProfile(id) { calls.push({fn: "delete", id: id}); }
        function clearSecret(server) { calls.push({fn: "clearSecret", server: server}); }
        function connect(profile, password, savePassword) {
            calls.push({fn: "connect", profile: profile, password: password, savePassword: savePassword});
            phase = "connected";
            activeServer = profile.server;
            activeMonitor = "내장 화면";
            activeDpi = profile.dpiScale || 125;
            activeCodec = profile.codec;
            activeBrightness = profile.hdrCompensate ? profile.hdrBrightness : -1;
        }
        function disconnect() {
            calls.push({fn: "disconnect"});
            phase = "idle";
            activeBrightness = -1;
        }
    }

    EverydayState {
        id: sampleState
        theme: sampleTheme
        property var remoteTool: mockRemote
    }

    Component { id: panelComponent; Shell.RemotePanel { theme: sampleTheme; remoteState: mockRemote; width: 740; height: 640 } }
    Component { id: surfaceComponent; Shell.Surface { stateModel: sampleState; width: 840; height: 800 } }

    TestCase {
        id: suite
        name: "RemoteDesktop"
        when: windowShown
        property var widget: null

        function init() {
            mockRemote.phase = "idle";
            mockRemote.activeBrightness = -1;
            mockRemote.errorMessage = "";
            mockRemote.statusText = "";
            mockRemote.calls = [];
            sampleTheme.isDark = false;
            sampleState.page = "remote";
        }

        function create(component, options) {
            widget = createTemporaryObject(component, root, options || {});
            verify(widget !== null);
            waitForRendering(widget);
        }

        function child(name) {
            const item = findChild(widget, name);
            verify(item !== null, "Missing " + name);
            return item;
        }

        function test_loads_profile_adjusts_hdr_brightness_and_connects() {
            create(panelComponent);
            compare(child("remoteServerField").text, "192.168.0.10:3389");
            compare(child("remoteUserField").text, "tester");
            compare(widget.codec, "rfx");
            compare(widget.hdrCompensate, true);
            compare(widget.hdrBrightness, 65);

            // Switch to 50% HDR compensation preset
            child("remoteBrightness_50").clicked();
            compare(widget.hdrBrightness, 50);

            // Switch monitor to DP-1 -> auto DPI resolves to 100%
            child("remoteMonitor_DP-1").clicked();
            compare(widget.resolvedDpi, 100);

            // Switch back to eDP-2 -> auto DPI resolves to 125%
            child("remoteMonitor_eDP-2").clicked();
            compare(widget.resolvedDpi, 125);

            // Connect using saved secret
            child("remoteConnectButton").clicked();
            verify(mockRemote.connected);
            const connectCall = mockRemote.calls.find(c => c.fn === "connect");
            verify(!!connectCall);
            compare(connectCall.profile.hdrBrightness, 50);
            compare(connectCall.profile.codec, "rfx");
            compare(connectCall.profile.multitouch, true);
            compare(connectCall.profile.grabKeyboard, true);

            // Disconnect from hero card
            child("remoteHeroDisconnect").clicked();
            verify(!mockRemote.active);
        }

        function test_surface_opens_remote_page_with_title_and_dark_theme() {
            sampleTheme.isDark = true;
            create(surfaceComponent);
            compare(child("sheetTitle").text, "원격 데스크톱");
            verify(findChild(widget, "remoteConnectButton") !== null);
        }

        function test_narrow_single_column_layout_renders_cleanly() {
            create(panelComponent, {width: 360, height: 560});
            compare(widget.twoColumns, false);
            verify(child("remoteConnectButton").visible);
        }
    }
}
