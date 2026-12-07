// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell/weather" as Weather

Item {
    id: host
    width: 640
    height: 400
    Item {
        id: container
        anchors.fill: parent
        Weather.WeatherScene {
            id: scene
            anchors.fill: parent
            automaticTicks: false
        }
    }
    TestCase {
        name: "WeatherScene"
        when: windowShown
        function init() {
            host.width = 640;
            host.height = 400;
            container.visible = true;
            scene.visible = true;
            scene.automaticTicks = false;
            scene.active = true;
            scene.animated = true;
            scene.reducedMotion = false;
            scene.scene = "clear";
            scene.isDay = true;
            scene.daylight = Qt.binding(() => scene.isDay ? 1 : 0);
            scene.intensity = 0.55;
            scene.snowCover = 0;
            scene.elapsed = 0;
            wait(0);
        }
        function test_snow_accumulates_and_other_conditions_melt_it_gradually() {
            scene.scene = "snow";
            scene.intensity = 0.8;
            verify(scene.advance(10));
            compare(scene.elapsed, 10);
            verify(scene.snowCover > 0.10 && scene.snowCover < 0.12);
            scene.advance(60);
            verify(scene.snowCover > 0.70 && scene.snowCover < 0.80);
            const before = scene.snowCover;
            scene.scene = "clear";
            compare(scene.snowCover, before, "changing the condition never drops accumulated snow instantly");
            scene.advance(5);
            verify(scene.snowCover < before && scene.snowCover > 0);
            scene.scene = "rain";
            scene.advance(60);
            compare(scene.snowCover, 0);
        }
        function test_precipitation_is_bounded_and_static_scenes_still_draw() {
            for (const condition of ["clear", "cloudy", "rain", "snow", "storm", "fog"]) {
                scene.scene = condition;
                scene.intensity = 100;
                scene.animated = false;
                verify(scene.particleCount <= 64);
                compare(scene.clockRunning, false);
                if (condition === "rain" || condition === "storm") compare(scene.rainCount, 64);
                if (condition === "snow") {
                    compare(scene.snowCount, 64);
                    verify(scene.visibleSnow > 0, "a paused snow scene retains its illustrated ground cover");
                    verify(findChild(scene, "weatherSnowBank").visible);
                }
            }
            scene.scene = "rain";
            scene.intensity = 0;
            compare(scene.particleCount, 0);
            scene.intensity = Number.NaN;
            compare(scene.particleCount, 0);
            scene.scene = "unknown";
            compare(scene.effectiveScene, "clear");
            compare(scene.particleCount, 0);
        }
        function test_all_pause_controls_freeze_time_and_snow_simulation() {
            scene.scene = "snow";
            scene.snowCover = 0.4;
            for (const control of ["active", "animated", "reducedMotion", "visible"]) {
                scene[control] = control === "reducedMotion";
                compare(scene.motionRunning, false);
                compare(scene.advance(30), false);
                compare(scene.elapsed, 0);
                compare(scene.snowCover, 0.4);
                scene[control] = control !== "reducedMotion";
            }
            container.visible = false;
            compare(scene.motionRunning, false, "an invisible ancestor also stops the frame clock");
            compare(scene.advance(30), false);
            compare(scene.snowCover, 0.4);
            container.visible = true;
            verify(scene.advance(1));
        }
        function test_frame_clock_is_below_30fps_and_does_not_catch_up_after_pause() {
            compare(findChild(scene, "weatherClock").interval, 34);
            scene.automaticTicks = true;
            tryVerify(() => scene.elapsed > 0, 250);
            scene.active = false;
            const before = scene.elapsed;
            wait(110);
            compare(scene.elapsed, before);
            compare(scene.clockRunning, false);
            scene.active = true;
            tryVerify(() => scene.elapsed > before, 250);
            verify(scene.elapsed - before < 0.10, "resume advances one frame instead of simulating hidden time");
            scene.automaticTicks = false;
        }
        function test_advance_rejects_invalid_deltas_and_clamps_visual_state() {
            for (const value of [-2, 0, Number.NaN, Number.POSITIVE_INFINITY]) compare(scene.advance(value), false);
            compare(scene.elapsed, 0);
            verify(scene.advance(10000));
            compare(scene.elapsed, 60, "one simulation step has a bounded duration");
            scene.snowCover = 4;
            compare(scene.snowCover, 1);
            scene.snowCover = -3;
            compare(scene.snowCover, 0);
            scene.snowCover = Number.NaN;
            compare(scene.snowCover, 0);
        }
        function test_twilight_retains_day_night_endpoints_and_does_not_advance_time() {
            scene.animated = false;
            const day = scene.skyBottom.toString();
            scene.isDay = false;
            const night = scene.skyBottom.toString();
            scene.daylight = 0.5;
            compare(scene.light, 0.5);
            compare(scene.twilight, 1);
            compare(scene.warmLight, 0.24);
            verify(scene.skyBottom.toString() !== day && scene.skyBottom.toString() !== night);
            compare(findChild(scene, "weatherCelestial").opacity, 0);
            scene.scene = "storm";
            compare(scene.warmLight, 0.06);
            scene.daylight = 0;
            compare(scene.twilight, 0);
            compare(scene.warmLight, 0);
            scene.scene = "clear";
            compare(scene.skyBottom.toString(), night);
            scene.isDay = true;
            scene.daylight = 1;
            compare(scene.skyBottom.toString(), day);
            scene.daylight = Number.NaN;
            compare(scene.light, 1);
            scene.daylight = -5;
            compare(scene.light, 0);
            scene.daylight = 5;
            compare(scene.light, 1);
            compare(scene.clockRunning, false);
            compare(scene.elapsed, 0);
        }
        function test_day_night_and_portrait_geometry_remain_independent_of_services() {
            const day = scene.skyTop.toString();
            scene.isDay = false;
            verify(scene.skyTop.toString() !== day);
            host.width = 300;
            host.height = 640;
            wait(0);
            verify(findChild(scene, "weatherCelestial").width >= 48);
            host.width = 3840;
            host.height = 2160;
            wait(0);
            verify(findChild(scene, "weatherSnowBank").width <= 1440);
            verify(findChild(scene, "weatherSnowBank").height <= 180);
        }
    }
}
