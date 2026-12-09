// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 360; height: 240
    property bool sawOverlap: false
    EverydayTheme {
        id: fixtureTheme
        motionEnabled: true
        reducedMotion: false
        fades: true
        travel: 12
        property bool highContrast: false
        property bool reduceTransparency: false
        property string graphicsQuality: "balanced"
        property int glossStrength: 60
        property string mediaArtworkMode: "local"
    }
    Shell.MediaArtwork {
        id: artwork
        x: 40; y: 40; width: 64; height: 64
        theme: fixtureTheme
        title: "작은 하루"
        onArrivalPhaseChanged: {
            if (showingArtwork && arrivalPhase > 0 && arrivalPhase < 1)
                root.sawOverlap = true;
        }
    }
    TestCase {
        name: "MediaArtworkArrival"
        when: windowShown
        function init() {
            failOnWarning(/.*/);
            artwork.active = true;
            artwork.artworkUrl = "";
            fixtureTheme.highContrast = false;
            fixtureTheme.reduceTransparency = false;
            fixtureTheme.motionEnabled = true;
            fixtureTheme.reducedMotion = false;
            fixtureTheme.fades = true;
            root.sawOverlap = false;
            tryCompare(artwork, "showingArtwork", false);
        }
        function part(name) {
            const found = findChild(artwork, name);
            verify(!!found, name);
            return found;
        }
        function loadCover() {
            artwork.artworkUrl = Qt.resolvedUrl("shell/icons/play.svg").toString();
            tryCompare(artwork, "showingArtwork", true, 2000);
        }
        function test_arrival_is_continuous_and_restores_missing_state() {
            const placeholder = part("mediaArtworkPlaceholder");
            const image = part("mediaArtworkImage");
            verify(placeholder.visible);
            compare(placeholder.opacity, 1);
            loadCover();
            tryVerify(() => root.sawOverlap, 2000);
            tryCompare(artwork, "arrivalPhase", 1, 2000);
            compare(placeholder.visible, false);
            compare(image.opacity, 1);
            compare(artwork.Accessible.name, "작은 하루 앨범 표지");
            // Deterministically sample the shared live phase without a timer.
            artwork.settleCover();
            artwork.arrivalPhase = 0.5;
            compare(image.opacity, 0.5);
            compare(placeholder.opacity, 0.75);
            compare(placeholder.visible, true);
            artwork.active = false;
            compare(image.source.toString(), "");
            tryCompare(artwork, "showingArtwork", false);
            compare(placeholder.opacity, 1);
            compare(artwork.arrivalPhase, 1);
            compare(artwork.Accessible.name, "작은 하루 앨범 표지 없음");
        }
        function test_accessibility_retires_translucent_finish() {
            const placeholder = part("mediaArtworkPlaceholder");
            const image = part("mediaArtworkImage");
            const record = part("mediaArtworkRecord");
            compare(record.visible, true);
            fixtureTheme.reduceTransparency = true;
            compare(record.visible, false);
            loadCover();
            compare(artwork.fadeAllowed, false);
            compare(image.opacity, 1);
            compare(placeholder.visible, false);
            fixtureTheme.reduceTransparency = false;
            artwork.settleCover();
            artwork.arrivalPhase = 0.3;
            verify(placeholder.visible);
            fixtureTheme.highContrast = true;
            compare(artwork.arrivalPhase, 1);
            compare(image.opacity, 1);
            compare(placeholder.visible, false);
        }
        function test_disabled_motion_loads_without_an_artificial_hold() {
            fixtureTheme.motionEnabled = false;
            loadCover();
            compare(artwork.arrivalPhase, 1);
            compare(part("mediaArtworkImage").opacity, 1);
            compare(part("mediaArtworkPlaceholder").visible, false);
            compare(root.sawOverlap, false);
        }
    }
}
